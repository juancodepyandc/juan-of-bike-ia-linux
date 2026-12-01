#!/usr/bin/env python
"""Prompt de référence d'une demande à sujets nommés : l'identité passe par les pixels du
dossier, le style et la pose par le texte du contrat (15/11/2026).

Ce qui a été mesuré. Run « Zig et Sharko en version réaliste : Zig la hyène qui court et Sharko le
requin qui nage » (`application/output/3d/conversations/zig_sharko_version_zig_168220a6-33de-4571/
juan_bike_1794717743024/`) : les six rendus FLUX venaient du texte seul (ni LoadImage ni
ReferenceLatent dans leurs métadonnées, graines toutes différentes) ; l'identité venait de deux
dictionnaires écrits en dur (`cognitivePromptDirector.ts` et `agi_core/prompt_intelligence.py`,
`CANONICAL_CHARACTER_LORE`) qui se contredisent et que les wikis de la série contredisent ;
« réaliste » a donné une hyène tachetée réelle et un requin générique portant le même short rayé.
§ 1.38 du document maître a observé que l'encodeur Mistral-3 de FLUX.2 dessine les mots du prompt
positif : un mot de vêtement écrit dans le positif, même pour l'interdire, devient un vêtement.

Lois appliquées, pour tout sujet (aucune entrée propre à un nom, aucune lecture de dictionnaire) :
1. Un sujet ancré est « le personnage de l'image de référence k ». Aucun nom ni aucune description
   d'identité n'est écrit : un nom réveille la mémoire de l'encodeur, pas les images du dossier.
2. Les seuls attributs écrits viennent du dossier `aurora.identite-visuelle.v1` (accord d'images
   réelles), formulés positivement. Une clause qui nomme une chose portée ou un nom propre n'est pas
   écrite : elle reste portée par les pixels de l'ancre, et l'écart est rapporté.
3. Le style vient du contrat `aurora.lecture-demande.v2` (`style.texte` + `style.cible`). Quand le
   médium visé diffère du médium d'origine des ancres, le négatif reçoit les marques du médium
   d'origine que la cible ne partage pas.
4. Le négatif est global à l'image : une absence (aucun vêtement) n'y entre que si elle est établie
   pour CHAQUE sujet ; sinon elle effacerait ce que porte un autre sujet.
5. Exactement N sujets entiers côte à côte, de gauche à droite dans l'ordre de la demande, séparés
   par un écart net, sans contact, sur la même ligne de sol, sur un fond neutre uni blanc : le fond
   que `trellis_multi_character.detect_and_crop_characters` sépare (min(RGB) ≥ 240) pour découper
   exactement les sujets que TRELLIS reconstruira.
6. Animation demandée : les repères de pose de repos du pipeline (`REST_POSE_CUES`, passés par
   l'appelant) sont ajoutés ; sans animation, chaque sujet garde l'action demandée, objets de
   l'action tenus (`pose_de_reference`, contrat partagé avec `anatomie_vues_3d`, 21/11/2026).
7. Une référence dessinée se VÉRIFIE contre les ancres par le juge d'identité existant
   (`verificateur_identite`, sujet par sujet) ; un écart refait le dessin ou est dit.

Ce module n'appelle aucun modèle et n'écrit aucun fichier : il compose du texte (seul le vérificateur
rendu par `verificateur_identite` appelle le juge, à la demande de l'appelant). Le rendu se fait
par `flux_reference_synth.synth(positif, run_id, reference_images=references, negative_prompt=negatif)`
(une liste `references` vide = rendu sans `reference_images`).
"""

from __future__ import annotations

import math
import os
import re
import unicodedata
from pathlib import Path
from typing import Iterable

from flux_reference_synth import NEGATIF_PAR_DEFAUT

SCHEMA = "aurora.reference-identite.v1"
SCHEMA_CONTRAT = "aurora.lecture-demande.v2"
SCHEMA_DOSSIER = "aurora.identite-visuelle.v1"

# Convention sur laquelle repose « sujet k = image k ». Lue le 15/11/2026, jamais mesurée ici.
CONVENTION_MULTI_REFERENCES = (
    "BFL, guide de prompt FLUX.2 (docs.bfl.ml/guides/prompting_guide_flux2, lu le 15/11/2026) : avec "
    "plusieurs images d'entrée, décrire le rôle de chacune (« subject from image 1, style from image 2 ») ; "
    "« image 1 » est la première image fournie ; [dev] : environ 6 références. Côté ComfyUI, chaque "
    "ReferenceLatent ajoute son latent en fin de liste (append=True) et FLUX.2 place la k-ième référence "
    "à l'indice 10·k de ses positions (model_detection : default_ref_method='index', ref_index_scale=10.0) : "
    "le premier maillon accroché au texte est l'image 1. NON MESURÉ sur FLUX.2 [dev] Q4_K_M local : la "
    "liaison image k → personnage k n'a été vérifiée par aucun rendu sur ce poste."
)

# Quatre images au plus, une par sujet : une référence d'environ 1 MP ajoute ≈ 4k jetons
# (estimation du vérificateur, plan du 15/11) ; BFL recommande environ 6 références pour [dev].
MAX_REFERENCES = 4
# Une ancre par sujet : « image k = sujet k » reste exact et chaque référence coûte des jetons au rendu.
MAX_ANCRES_PAR_SUJET = 1
# Un sujet dont l'identité vient d'être REFUSÉE par le juge reçoit une seconde ancre au rendu suivant
# (15/11/2026 : Zig sorti en hyène générique avec une seule ancre ; l'a priori de l'espèce l'emportait).
# Les rôles restent écrits image par image (« reference image 2 shows character 1 »), donc exacts.
MAX_ANCRES_RENFORCEES = 2

# Rendu demandé, par valeur de l'énumération fermée `style.cible` du contrat v2. « autre » et null
# n'ont pas de description : seul le texte de l'utilisateur est transmis.
# Chaque médium est visé À SON MEILLEUR (15/11/2026, « le plus réaliste à la demande ») : une demande
# « réaliste » veut la photographie haut de gamme ; une demande « animée » veut le haut de gamme de
# l'animation — jamais un réalisme de la vie réelle qui en retirerait le charme.
RENDU_PAR_CIBLE = {
    "photo": ("high-end photorealistic rendering with real-world physical materials, natural light and lifelike "
              "eyes, as if photographed"),
    "cel_2d": ("premium hand-drawn animation look: confident clean line art, crisp cel shading with soft "
               "gradients, vibrant harmonious colours, as in a high-end animated feature"),
    "cgi_3d": ("high-end 3D animated-feature look: appealing stylised forms, soft subsurface shading, rich "
               "saturated colours and cinematic soft lighting, as in a premium animation studio film"),
    "figurine": "premium collectible figurine, finely sculpted and hand-painted, photographed in a studio",
}

# Marques que chaque médium laisse sur une image ; elles vont au négatif quand le médium visé
# diffère du médium d'origine des ancres (`attributs.style_origine`, même énumération).
MARQUES_DU_MEDIUM = {
    "cel_2d": ("cartoon", "cel shading", "ink outlines", "flat 2D"),
    "cgi_3d": ("CGI look", "plastic CG shading"),
    "figurine": ("toy figurine", "moulded plastic", "display base"),
    "photo": ("photograph", "photographic realism"),
}

# Traits qu'une cible partage avec d'autres médiums : jamais niés vers elle (une figurine ou un
# rendu CGI d'un personnage dessiné reste « cartoon » de proportions).
TRAITS_PARTAGES_PAR_CIBLE = {
    "cgi_3d": frozenset({"cartoon"}),
    "figurine": frozenset({"cartoon"}),
}

# Absences écrites au négatif quand aucun sujet ne porte rien (plan, étape 3 : « clothing, shorts »).
ABSENCES_VETEMENT = ("clothing", "clothes", "outfit", "garments", "shorts", "trousers", "shirt", "swimwear")

# Choses portées : jamais écrites dans le positif (§ 1.38). Catégorie générale en anglais et en
# français (le modèle de vision peut répondre dans l'une ou l'autre), sans accents (texte
# normalisé), appliquée à tout sujet. « short » au singulier est exclu : en anglais c'est un
# adjectif (short tail). « coat » est gardé : une robe animale s'écrit aussi « coat », mais la
# clause écartée reste portée par les pixels de l'ancre.
_CHOSES_PORTEES = (
    "clothing", "clothes", "clothed", "unclothed", "outfit", "outfits", "garment", "garments",
    "apparel", "attire", "costume", "costumes", "wear", "wears", "wearing", "worn", "dressed",
    "dress", "dresses", "shorts", "trunks", "swimsuit", "swimsuits", "swimwear", "bikini", "pants",
    "trousers", "jeans", "skirt", "skirts", "shirt", "shirts", "t-shirt", "t-shirts", "tshirt",
    "jacket", "jackets", "coat", "coats", "vest", "vests", "waistcoat", "hoodie", "sweater",
    "uniform", "uniforms", "underwear", "suit", "suits", "tunic", "robe", "robes", "gown", "cape",
    "cloak", "scarf", "scarves", "glove", "gloves", "shoe", "shoes", "boot", "boots", "sandal",
    "sandals", "sneakers", "sock", "socks", "hat", "hats", "helmet", "helmets", "accessory",
    "accessories",
    "vetement", "vetements", "sous-vetement", "sous-vetements", "habit", "habits", "habille",
    "habillee", "habilles", "habillees", "tenue", "tenues", "maillot", "maillots", "calecon",
    "calecons", "pantalon", "pantalons", "jupe", "jupes", "chemise", "chemises", "tee-shirt",
    "tee-shirts", "veste", "vestes", "manteau", "manteaux", "gilet", "gilets", "uniforme",
    "uniformes", "echarpe", "echarpes", "gant", "gants", "chaussure", "chaussures", "botte", "bottes",
    "sandale", "sandales", "chaussette", "chaussettes", "chapeau", "chapeaux", "casque", "casques",
    "accessoire", "accessoires",
)
_RX_CHOSE_PORTEE = re.compile(
    r"(?<![\w-])(?:%s)(?![\w-])" % "|".join(sorted(map(re.escape, _CHOSES_PORTEES), key=len, reverse=True)))

# Lecture d'un `attributs.vetements` qui dit l'absence. Seule une réponse faite UNIQUEMENT de mots
# de négation, de mots génériques du vêtement et de mots vides vaut absence (« none », « aucun
# vêtement visible », « it wears nothing ») ; une réponse qui nomme une pièce (« no shorts »,
# « striped shorts ») ou qu'on ne sait pas lire n'affirme aucune absence : les pixels décident.
_NEGATIONS = frozenset({
    "none", "no", "nothing", "without", "naked", "nude", "bare", "unclothed", "undressed",
    "aucun", "aucune", "rien", "sans", "pas", "nu", "nue", "nus", "nues",
})
_VETEMENT_GENERIQUE = frozenset({
    "clothing", "clothes", "clothed", "outfit", "outfits", "garment", "garments", "apparel", "attire",
    "wear", "wears", "wearing", "worn", "vetement", "vetements", "habit", "habits", "tenue", "tenues",
    "porte", "portes", "portee", "portees", "habille", "habillee",
})
_MOTS_VIDES = frozenset({
    "a", "an", "the", "of", "at", "all", "any", "is", "it", "its", "body", "visible", "on",
    "de", "d", "du", "des", "le", "la", "les", "l", "un", "une", "il", "elle", "ne", "n", "est", "corps",
})

_NOMBRES = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
_ORDINAUX = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")


class IdentiteNonEtablie(ValueError):
    """Un sujet nommé n'a aucune ancre établie : l'appelant pose la question (joindre une image ou
    continuer en « identité non vérifiée »), jamais de repli sur un dictionnaire ni sur un nom.

    `sujets` : [{"index", "nom", "raison"}] pour chaque sujet concerné.
    """

    def __init__(self, sujets: list[dict]):
        self.sujets = sujets
        super().__init__("identite non etablie : " + "; ".join(
            "%s (%s)" % (s.get("nom") or "sujet %s" % s.get("index"), s.get("raison") or "raison inconnue")
            for s in sujets))


def _normaliser(texte) -> str:
    """Minuscules, sans accents, espaces réduits : la forme sur laquelle les lois lexicales portent."""
    decompose = unicodedata.normalize("NFD", str(texte or ""))
    sans_accent = "".join(c for c in decompose if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", sans_accent.casefold()).strip()


def nomme_une_chose_portee(texte) -> bool:
    """Le texte nomme-t-il une chose portée (vêtement, chaussure, couvre-chef, accessoire) ?"""
    return bool(_RX_CHOSE_PORTEE.search(_normaliser(texte)))


def dit_l_absence_de_vetement(vetements) -> bool:
    """Vrai seulement si `attributs.vetements` affirme sans ambiguïté que rien n'est porté."""
    mots = re.findall(r"[a-z]+", _normaliser(vetements))
    if not mots or not any(mot in _NEGATIONS for mot in mots):
        return False
    return all(mot in _NEGATIONS or mot in _VETEMENT_GENERIQUE or mot in _MOTS_VIDES for mot in mots)


def _contient_un_nom(texte, noms: list[str]) -> bool:
    forme = _normaliser(texte)
    return any(re.search(r"(?<!\w)%s(?!\w)" % re.escape(nom), forme) for nom in noms if nom)


def _clauses(texte) -> list[str]:
    return [c.strip(" .") for c in re.split(r"[;,\n]+", str(texte or "")) if c.strip(" .")]


def _filtrer(morceaux: list[str], *, noms: list[str], sujet, champ: str, ecartes: list[dict]) -> list[str]:
    """Garde les clauses écrivables ; une clause qui nomme une chose portée ou un nom propre est
    écartée (et rapportée) : elle reste portée par les pixels de l'ancre."""
    gardes = []
    for clause in morceaux:
        if nomme_une_chose_portee(clause):
            ecartes.append({"sujet": sujet, "champ": champ, "texte": clause,
                            "raison": "nomme une chose portee : jamais ecrite dans le positif"})
        elif _contient_un_nom(clause, noms):
            ecartes.append({"sujet": sujet, "champ": champ, "texte": clause,
                            "raison": "contient un nom propre : l'identite passe par les pixels"})
        else:
            gardes.append(clause)
    return gardes


def _retirer_noms(texte: str, noms: list[str]) -> str:
    """Retire les noms propres d'une modification utilisateur sans filtrer les vêtements demandés."""
    if not texte or not noms:
        return " ".join(str(texte or "").split())
    norm_chars: list[str] = []
    orig_idx: list[int] = []
    for idx, ch in enumerate(texte):
        for dec in unicodedata.normalize("NFD", ch):
            if unicodedata.category(dec) != "Mn":
                norm_chars.append(dec.casefold())
                orig_idx.append(idx)
    norm = "".join(norm_chars)
    suppr = [False] * len(texte)
    for nom in sorted(noms, key=len, reverse=True):
        if not nom:
            continue
        motif = r"(?<!\w)" + re.escape(nom) + r"(?:['’]s)?(?!\w)"
        for m in re.finditer(motif, norm):
            if m.start() < m.end():
                debut = orig_idx[m.start()]
                fin = orig_idx[m.end() - 1]
                for k in range(debut, fin + 1):
                    suppr[k] = True
    nettoye = "".join(ch for idx, ch in enumerate(texte) if not suppr[idx])
    return re.sub(r"\s+", " ", nettoye).strip(" ,;.")


def _medium(valeur) -> str | None:
    forme = re.sub(r"[\s-]+", "_", _normaliser(valeur))
    return forme if forme in MARQUES_DU_MEDIUM or forme == "autre" else None


def _verifier_contrat(contrat) -> list[dict]:
    if not isinstance(contrat, dict) or contrat.get("schema") != SCHEMA_CONTRAT:
        raise ValueError("contrat de demande : schema %r attendu" % SCHEMA_CONTRAT)
    if contrat.get("source") != "llm":
        raise ValueError("contrat de demande non lu (source %r) : aucun sujet n'est etabli" % contrat.get("source"))
    sujets = contrat.get("sujets")
    if not isinstance(sujets, list) or not sujets or not all(isinstance(s, dict) for s in sujets):
        raise ValueError("contrat de demande : liste de sujets vide ou invalide")
    return sujets


def _verifier_dossier(dossier) -> list[dict]:
    if not isinstance(dossier, dict) or dossier.get("schema") != SCHEMA_DOSSIER:
        raise ValueError("dossier d'identite : schema %r attendu" % SCHEMA_DOSSIER)
    entrees = dossier.get("sujets")
    if not isinstance(entrees, list) or not all(isinstance(e, dict) for e in entrees):
        raise ValueError("dossier d'identite : liste de sujets invalide")
    indices = []
    for entree in entrees:
        try:
            indices.append(int(entree.get("index")))
        except (TypeError, ValueError):
            raise ValueError("dossier d'identite : sujet sans index entier (%r)" % entree.get("nom")) from None
    if len(set(indices)) != len(indices):
        raise ValueError("dossier d'identite : deux sujets portent le meme index")
    return entrees


def _ancres_lisibles(entree: dict, ecartes: list[dict]) -> list[str]:
    """Ancres d'un sujet établi, dans l'ordre du dossier (médoïde d'abord), sans doublon, présentes
    sur le disque ; un sujet non établi n'en a aucune (pas d'accord entre images)."""
    if not entree.get("etabli"):
        return []
    vues, chemins = set(), []
    for chemin in entree.get("ancres") or []:
        texte = str(chemin or "").strip()
        if not texte:
            continue
        cle = os.path.normcase(os.path.abspath(texte))
        if cle in vues:
            continue
        vues.add(cle)
        if not Path(texte).is_file():
            ecartes.append({"sujet": int(entree["index"]), "champ": "ancres", "texte": texte,
                            "raison": "fichier absent : ancre ignoree"})
            continue
        chemins.append(texte)
    return chemins


def _repartir(candidats: list[tuple[int, list[str]]],
              renforces: Iterable[int] = ()) -> list[tuple[int, list[str]]]:
    """Une ancre par sujet d'abord ; les places restantes (4 au total) vont, dans l'ordre des sujets,
    aux sujets `renforces` (identité refusée au rendu précédent), jusqu'à MAX_ANCRES_RENFORCEES chacun.
    Règle déterministe : aucun autre critère de priorité n'a été mesuré."""
    renforces = {int(i) for i in renforces}
    if len(candidats) > MAX_REFERENCES:
        raise ValueError("%d sujets a ancrer pour %d images de reference au plus : impossible de donner "
                         "une image a chacun" % (len(candidats), MAX_REFERENCES))
    vus: dict[str, int] = {}
    for index, chemins in candidats:
        for chemin in chemins:
            cle = os.path.normcase(os.path.abspath(chemin))
            if vus.setdefault(cle, index) != index:
                raise ValueError("la meme ancre %s est attribuee aux sujets %d et %d" % (chemin, vus[cle], index))
    reste = MAX_REFERENCES - len(candidats)
    plan = []
    for index, chemins in candidats:
        plafond = MAX_ANCRES_RENFORCEES if index in renforces else MAX_ANCRES_PAR_SUJET
        nombre = 1
        while nombre < min(plafond, len(chemins)) and reste > 0:
            nombre += 1
            reste -= 1
        plan.append((index, chemins[:nombre]))
    return plan


def choisir_ancres(dossier: dict) -> list[str]:
    """Une ou deux ancres par sujet établi, dans l'ordre des sujets (index), quatre au total au plus.

    Le dossier met le médoïde du groupe d'accord en premier et la meilleure découpe d'un autre
    domaine ensuite : c'est cet ordre qui est gardé. Plus de quatre sujets établis lèvent ValueError
    (un sujet sans image serait décrit par le texte seul).
    """
    candidats = []
    for entree in sorted(_verifier_dossier(dossier), key=lambda e: int(e["index"])):
        chemins = _ancres_lisibles(entree, [])
        if chemins:
            candidats.append((int(entree["index"]), chemins))
    return [chemin for _, chemins in _repartir(candidats) for chemin in chemins]


def _entree_du_dossier(rang: int, sujet: dict, entrees: list[dict]) -> dict | None:
    """L'entrée du dossier qui décrit le sujet de rang `rang` du contrat : même index et même nom ;
    à défaut, la seule entrée de même nom (dossier numéroté autrement)."""
    nom = _normaliser(sujet.get("nom"))
    for entree in entrees:
        if int(entree["index"]) == rang:
            nom_entree = _normaliser(entree.get("nom"))
            if not nom or not nom_entree or nom_entree == nom:
                return entree
            break
    if nom:
        meme_nom = [e for e in entrees if _normaliser(e.get("nom")) == nom]
        if len(meme_nom) == 1:
            return meme_nom[0]
    return None


def _nombre(n: int) -> str:
    return "%s (%d)" % (_NOMBRES[n], n) if n < len(_NOMBRES) else str(n)


def _ordinal(k: int) -> str:
    return _ORDINAUX[k - 1] if k <= len(_ORDINAUX) else "number %d" % k


def _images(numeros: list[int]) -> str:
    if len(numeros) == 1:
        return "reference image %d" % numeros[0]
    return "reference images %s and %d" % (", ".join(str(n) for n in numeros[:-1]), numeros[-1])


SCHEMA_POSE = "aurora.pose-reference.v1"

# Acteur générique des phrases `mouvement_en` : convention écrite dans la consigne de `lecture_demande`
# (« avec « a person » comme acteur », lue le 21/11/2026). Sur une référence, l'acteur est le personnage dessiné.
_RX_ACTEUR_GENERIQUE = re.compile(r"^\s*(?:a|the|one)\s+person\b", re.I)

# Clause ajoutée à toute pose d'ACTION : un objet que l'action met en jeu fait partie de la pose. Elle ne
# nomme aucun objet (le nom vient de la phrase de l'action elle-même) et ne nomme aucune chose portée (§ 1.38).
CLAUSE_OBJETS_DE_L_ACTION = ("every object this action involves held as the action requires and fully visible "
                             "inside the frame")

# Cadrages du contrat de demande (`lecture_demande`, champ `cadrage` ; `juge_identite._sujets` lit les mêmes).
CADRAGES = ("entier", "buste")


def animation_appliquee(animation, sujets: Iterable[dict] = (), *, architecture: bool = False) -> bool:
    """Une animation sera-t-elle appliquée au livrable ? Une seule loi pour le pipeline et pour ses preuves.

    Recopie exacte de la règle `animer` de `aurora_3d_pipeline._reference_par_identite` (lue le 21/11/2026) :
    « on » anime, « auto » anime dès qu'un sujet porte un mouvement, « off » n'anime pas, une architecture
    n'est jamais animée. La preuve en ligne de commande (`anatomie_vues_3d.expliquer_consigne_run`) testait
    « on » seul et affirmait une pose d'action là où le pipeline posait le repos du rig (contre-preuve du
    21/11/2026). Le pipeline devrait appeler cette fonction plutôt que garder sa propre copie.
    """
    if architecture:
        return False
    mode = str(animation or "auto").strip().lower()
    if mode == "on":
        return True
    return mode == "auto" and any(isinstance(s, dict) and s.get("mouvement") for s in sujets or ())


def pose_de_reference(sujet: dict, *, animation: bool, noms: Iterable[str] = ()) -> dict:
    """Contrat de pose d'une référence dessinée, lu dans le contrat de demande (21/11/2026).

    Banc « Asterix qui brandit son glaive », animation désactivée : la référence montrait le personnage
    debout, bras le long du corps, sans glaive, parce que la synthèse canonique écrivait toujours une A-pose.
    Loi (la même pour tout sujet) :
      - une animation sera appliquée → `repos` : pose de repos de rig, l'action est portée par le rig ;
      - livraison statique avec une action → `action` : la pose de l'action demandée, objets de l'action tenus ;
      - livraison statique sans action → `neutre` : pose de repos lisible (rien n'est demandé d'autre).
    L'action vient de `mouvement` (mots exacts de la demande) et de `mouvement_en` (phrase anglaise du contrat,
    acteur « a person » remplacé par « the character ») ; les noms propres en sont retirés, une clause qui nomme
    une chose portée est écartée et rapportée (elle resterait dessinée, § 1.38).
    """
    noms_n = sorted({_normaliser(n) for n in noms if _normaliser(n)}
                    | ({_normaliser(sujet.get("nom"))} if _normaliser(sujet.get("nom")) else set()))
    ecartes: list[dict] = []
    # Le cadrage du contrat (`entier` | `buste`, `lecture_demande`) voyage avec la pose : la consigne et le
    # contrôle de pose l'appliquent (quatrième contre-preuve du 21/11/2026 : un buste demandé était dessiné et
    # exigé en pied). Absent ou illisible : rien n'est ajouté, la consigne garde le corps entier.
    cadrage = {"cadrage": sujet["cadrage"]} if sujet.get("cadrage") in CADRAGES else {}
    if animation:
        return {"schema": SCHEMA_POSE, "mode": "repos", "action": "", "action_en": "", "ecartes": ecartes,
                "raison": "une animation sera appliquée : pose de repos de rig, l'action est portée par le rig",
                **cadrage}
    action_fr = ", ".join(_filtrer(_clauses(_retirer_noms(str(sujet.get("mouvement") or ""), noms_n)),
                                   noms=noms_n, sujet=None, champ="mouvement", ecartes=ecartes))
    brut_en = _RX_ACTEUR_GENERIQUE.sub("the character", str(sujet.get("mouvement_en") or "").strip())
    action_en = ", ".join(_filtrer(_clauses(_retirer_noms(brut_en, noms_n)), noms=noms_n, sujet=None,
                                   champ="mouvement_en", ecartes=ecartes))
    if not action_fr and not action_en:
        demandee = bool(str(sujet.get("mouvement") or "").strip() or str(sujet.get("mouvement_en") or "").strip())
        pose = {"schema": SCHEMA_POSE, "mode": "neutre", "action": "", "action_en": "", "ecartes": ecartes,
                "raison": "livraison statique sans action écrivable : pose de repos lisible"}
        if demandee:
            # Une action DEMANDÉE dont chaque clause a été écartée n'est pas dessinée : c'est dit (contre-preuve
            # du 21/11/2026, « lance son chapeau en l'air » devenait une pose neutre acceptée en silence).
            motifs = " ; ".join(dict.fromkeys(e["raison"] for e in ecartes)) or "il ne restait que des noms propres"
            pose["action_ecartee"] = f"action demandée non écrivable ({motifs}) : pose neutre dessinée"
        return {**pose, **cadrage}
    return {"schema": SCHEMA_POSE, "mode": "action", "action": action_fr, "action_en": action_en,
            "objets_de_l_action": CLAUSE_OBJETS_DE_L_ACTION, "ecartes": ecartes,
            "raison": "livraison statique : la référence montre la pose de l'action demandée", **cadrage}


def pose_sans_noms(pose: dict, noms: Iterable[str] = ()) -> dict:
    """Le contrat de pose dont l'action ne contient plus aucun des noms propres `noms` (tous les sujets).

    Troisième contre-preuve du 21/11/2026 : `pose_de_reference(sujet, animation=...)` appelé sans `noms` ne
    retire que le nom du sujet lui-même ; une action qui nomme un AUTRE sujet (« frappe Obelix ») envoyait ce nom
    à FLUX, alors que `prompt_reference_identite` retire les noms de tous les sujets. Même loi que
    `pose_de_reference` (retrait du nom, clauses filtrées) : appliquée à un contrat déjà composé, elle est
    idempotente. Une action dont il ne reste rien devient une pose neutre, et l'écart est dit (`action_ecartee`).
    """
    if not isinstance(pose, dict) or pose.get("mode") != "action":
        return dict(pose) if isinstance(pose, dict) else pose
    noms_n = sorted({_normaliser(n) for n in noms if _normaliser(n)})
    if not noms_n:
        return dict(pose)
    ecartes = list(pose.get("ecartes") or [])
    action_fr = ", ".join(_filtrer(_clauses(_retirer_noms(str(pose.get("action") or ""), noms_n)),
                                   noms=noms_n, sujet=None, champ="mouvement", ecartes=ecartes))
    action_en = ", ".join(_filtrer(_clauses(_retirer_noms(str(pose.get("action_en") or ""), noms_n)),
                                   noms=noms_n, sujet=None, champ="mouvement_en", ecartes=ecartes))
    if action_fr or action_en:
        return {**pose, "action": action_fr, "action_en": action_en, "ecartes": ecartes}
    motifs = " ; ".join(dict.fromkeys(e["raison"] for e in ecartes)) or "il ne restait que des noms propres"
    return {"schema": SCHEMA_POSE, "mode": "neutre", "action": "", "action_en": "", "ecartes": ecartes,
            "raison": "livraison statique sans action écrivable : pose de repos lisible",
            "action_ecartee": f"action demandée non écrivable ({motifs}) : pose neutre dessinée",
            **({"cadrage": pose["cadrage"]} if pose.get("cadrage") in CADRAGES else {})}


def modification_demandee(sujet: dict, noms: Iterable[str] = ()) -> dict:
    """La modification d'apparence DEMANDÉE pour un sujet, telle qu'écrite pour FLUX (noms propres retirés).

    Une seule lecture pour les deux chemins de référence dessinée : `prompt_reference_identite` et la synthèse
    d'identité par l'image de `anatomie_vues_3d` (troisième contre-preuve du 21/11/2026 : celle-ci écrivait
    « nothing removed and nothing added » alors que le juge d'identité EXIGE la modification sur le candidat).
    La modification est un choix de l'utilisateur : elle n'est pas filtrée comme chose portée (une tenue demandée
    s'écrit). Retourne {"texte", "remplace_tenue"} ; `texte` est vide quand rien n'est demandé.
    """
    noms_n = sorted({_normaliser(n) for n in noms if _normaliser(n)})
    brut = sujet.get("modifications") if isinstance(sujet, dict) and isinstance(sujet.get("modifications"), dict) \
        else None
    if not brut:
        return {"texte": "", "remplace_tenue": False}
    brut_en = str(brut.get("texte_en") or "").strip()
    brut_fr = str(brut.get("texte") or "").strip()
    return {"texte": _retirer_noms(brut_en, noms_n) or _retirer_noms(brut_fr, noms_n),
            "remplace_tenue": brut.get("remplace_tenue") is True}


def rendu_demande(style, *, noms: Iterable[str] = ()) -> dict:
    """Le médium de rendu DEMANDÉ, lu dans `contrat["style"]` (`cible` + `texte`), tel qu'écrit pour FLUX.

    Règle « le style demandé fixe le médium » (15/11/2026) : réaliste OU animation selon la DEMANDE, jamais
    selon l'ancre. Une seule lecture pour les deux chemins de référence dessinée (`prompt_reference_identite`
    et la synthèse d'identité par l'image de `anatomie_vues_3d`, contre-preuve du 21/11/2026 : celle-ci écrivait
    « animated-feature » sur des ancres dessinées alors que le contrat demandait `photo`). Le texte de
    l'utilisateur est filtré comme ailleurs (nom propre ou chose portée écartés et rapportés).
    Retourne {"cible", "rendu", "texte", "phrase", "ecartes"} ; `phrase` est vide quand rien n'est demandé.
    """
    style = style if isinstance(style, dict) else {}
    noms_n = sorted({_normaliser(n) for n in noms if _normaliser(n)})
    ecartes: list[dict] = []
    cible = _medium(style.get("cible"))
    texte = ", ".join(_filtrer(_clauses(style.get("texte")), noms=noms_n, sujet=None, champ="style.texte",
                               ecartes=ecartes))
    rendu = RENDU_PAR_CIBLE.get(cible or "", "")
    demande = ("requested style « %s »" % texte) if texte else ""
    phrase = ("%s (%s)" % (rendu, demande)) if rendu and demande else (rendu or demande)
    return {"cible": cible, "rendu": rendu, "texte": texte, "phrase": phrase, "ecartes": ecartes}


def marques_a_nier(cible, origines: Iterable) -> list[str]:
    """Marques des médiums d'origine des ancres à écrire au négatif quand le médium visé diffère.

    Même loi que le négatif de `prompt_reference_identite` : les marques du médium visé et les traits qu'il
    partage (`TRAITS_PARTAGES_PAR_CIBLE`) ne sont jamais niés ; une origine inconnue n'ajoute rien."""
    cible = _medium(cible)
    if cible not in MARQUES_DU_MEDIUM:
        return []
    exclues = TRAITS_PARTAGES_PAR_CIBLE.get(cible, frozenset()) | set(MARQUES_DU_MEDIUM[cible])
    marques: list[str] = []
    for origine in origines:
        if origine not in MARQUES_DU_MEDIUM or origine == cible:
            continue
        for marque in MARQUES_DU_MEDIUM[origine]:
            if marque not in exclues and marque not in marques:
                marques.append(marque)
    return marques


def sous_contrat_et_dossier(contrat: dict, dossier: dict, rang: int) -> tuple[dict, dict]:
    """Le contrat et le dossier réduits au seul sujet de rang `rang` (index 0), pour juger un rendu solo."""
    sujets = _verifier_contrat(contrat)
    entrees = _verifier_dossier(dossier)
    if not 0 <= int(rang) < len(sujets):
        raise ValueError("rang %r hors du contrat (%d sujet(s))" % (rang, len(sujets)))
    sujet = sujets[int(rang)]
    entree = _entree_du_dossier(int(rang), sujet, entrees)
    sous_contrat = {**contrat, "sujets": [dict(sujet)]}
    sous_dossier = {**dossier, "sujets": ([{**entree, "index": 0}] if entree is not None else [])}
    return sous_contrat, sous_dossier


def contrat_du_juge(sous_contrat: dict, pose: dict | None) -> dict:
    """Le sous-contrat que lit le juge d'identité pour un dessin posé selon `pose` (`pose_de_reference`).

    Quatrième contre-preuve du 21/11/2026 : la question de l'axe `vetement` du juge EXISTANT est « le candidat
    porte-t-il un accessoire qu'AUCUNE ancre ne montre ? » et elle ne lit pas l'action ; seule la modification
    demandée (`modifications`) en est exemptée. Le glaive d'« Astérix brandit son glaive », que la consigne exige
    tenu (`CLAUSE_OBJETS_DE_L_ACTION`), devenait un ajout parasite à refuser. Loi : en pose d'ACTION, l'action et
    les objets qu'elle met en jeu sont une demande de l'utilisateur au même titre qu'une modification ; ils sont
    joints à `modifications` (canal que le juge lit déjà : « DOIT être présente », « ne compte jamais contre
    l'identité ni comme vêtement indésirable »), la modification d'apparence demandée restant en tête. En pose de
    repos ou neutre, rien n'est ajouté : l'objet de l'action n'est pas dessiné, il n'est pas exigé.
    Le sous-contrat de l'utilisateur n'est pas modifié (copie)."""
    pose = pose if isinstance(pose, dict) else {}
    action_fr = " ".join(str(pose.get("action") or "").split())
    action_en = " ".join(str(pose.get("action_en") or "").split())
    if pose.get("mode") != "action" or not (action_fr or action_en):
        return sous_contrat
    sujet = dict(sous_contrat["sujets"][0])
    mods = sujet.get("modifications") if isinstance(sujet.get("modifications"), dict) else {}
    phrase_fr = (f"pose de l'action demandée « {action_fr or action_en} », chaque objet que cette action met en "
                 "jeu tenu comme l'action l'exige et entièrement visible")
    phrase_en = f"{action_en or action_fr}, {CLAUSE_OBJETS_DE_L_ACTION}"
    texte = " ; ".join(t for t in (" ".join(str(mods.get("texte") or "").split()), phrase_fr) if t)
    texte_en = " ; ".join(t for t in (" ".join(str(mods.get("texte_en") or "").split()), phrase_en) if t)
    sujet["modifications"] = {**mods, "texte": texte, "texte_en": texte_en,
                              "remplace_tenue": mods.get("remplace_tenue") is True,
                              "action_demandee": {"action": action_fr, "action_en": action_en}}
    return {**sous_contrat, "sujets": [sujet]}


def verificateur_identite(contrat: dict, dossier: dict, rang: int, *, juger=None, pose: dict | None = None,
                          **options):
    """Rend `verifier(image) -> verdict aurora.juge-identite.v1` : le juge d'identité EXISTANT appliqué au
    sujet de rang `rang` contre ses ancres. `juger` remplace `juge_identite.juger_reference` (tests).

    `pose` : le contrat de pose DESSINÉ (`pose_de_reference`). Le juge le lit (`contrat_du_juge`) : en pose
    d'action, l'action et ses objets tenus sont exigés et exemptés de l'axe `vetement`. Sans `pose`, celle de la
    livraison statique (`pose_de_reference(sujet, animation=False)`) ; `verifier.pour_pose(p)` rend le même
    juge pour une autre pose, et `anatomie_vues_3d.synthetiser_face_3d_canonique` l'appelle toujours avec la
    pose qu'il dessine (le juge ne juge jamais contre une pose que le dessin ne porte pas)."""
    sous_contrat, sous_dossier = sous_contrat_et_dossier(contrat, dossier, rang)
    if juger is None:
        import juge_identite
        juger = juge_identite.juger_reference
    noms = [s.get("nom") for s in _verifier_contrat(contrat)] + [e.get("nom") for e in _verifier_dossier(dossier)]
    noms = [n for n in noms if n]
    pose_jugee = pose if isinstance(pose, dict) else pose_de_reference(sous_contrat["sujets"][0], animation=False,
                                                                       noms=noms)
    pose_jugee = pose_sans_noms(pose_jugee, noms)
    contrat_juge = contrat_du_juge(sous_contrat, pose_jugee)

    def verifier(image_path) -> dict:
        # Un rendu jugé = un sous-dossier de découpes et un identifiant à lui (troisième contre-preuve du
        # 21/11/2026) : avec un `dossier_decoupes` fixe, chaque essai écrasait les découpes du précédent et la
        # preuve de ce qui avait été jugé aux essais refusés disparaissait. Sans `dossier_decoupes`, le juge
        # écrit déjà à côté de l'image (`<nom>_juge_identite/`), donc par essai.
        opts = dict(options)
        tige = Path(str(image_path)).stem
        if opts.get("dossier_decoupes"):
            opts["dossier_decoupes"] = str(Path(str(opts["dossier_decoupes"])) / tige)
        if opts.get("run_id"):
            opts["run_id"] = f"{opts['run_id']}_{tige}"
        return juger(str(image_path), sous_dossier, contrat_juge, **opts)

    verifier.sous_contrat = sous_contrat  # type: ignore[attr-defined]
    verifier.sous_dossier = sous_dossier  # type: ignore[attr-defined]
    verifier.pose = pose_jugee  # type: ignore[attr-defined]
    verifier.contrat_juge = contrat_juge  # type: ignore[attr-defined]
    verifier.pour_pose = (lambda p: verificateur_identite(  # type: ignore[attr-defined]
        contrat, dossier, rang, juger=juger, pose=p, **options))
    # Le style demandé voyage avec le juge : le dessin vérifié contre ce contrat doit être écrit dans ce médium.
    verifier.style = sous_contrat.get("style") if isinstance(sous_contrat.get("style"), dict) else {}  # type: ignore[attr-defined]
    verifier.noms = [n for n in noms if n]  # type: ignore[attr-defined]
    # La modification demandée voyage aussi : le juge l'EXIGE sur le candidat (`juge_identite._question`), le
    # dessin doit donc l'écrire (même lecture que `prompt_reference_identite`).
    verifier.modification = modification_demandee(sous_contrat["sujets"][0], verifier.noms)  # type: ignore[attr-defined]
    return verifier


def prompt_reference_identite(contrat: dict, dossier: dict, *, animation: bool, rest_pose_cues: str,
                              accepter_non_etablis: bool = False, renforces: Iterable[int] = ()) -> dict:
    """Compose le prompt FLUX.2 d'une référence où chaque sujet ancré est « le personnage de l'image k ».

    Retourne {"positif", "negatif", "references", "roles", ...} : `references` = chemins des ancres
    dans l'ordre des sujets (image 1, image 2…), `roles[i]` = rôle de l'image i + 1 tel qu'écrit dans
    le positif. Clés de traçabilité : `sujets` (rang, images, état de l'identité), `ecartes` (clauses
    et ancres non écrites, avec la raison), `decisions` (absences et marques du négatif), `convention`.

    Un sujet nommé sans identité établie lève IdentiteNonEtablie, sauf `accepter_non_etablis=True`
    (choix explicite de l'utilisateur) : il est alors décrit par sa seule nature et marqué
    « non_verifiee ». Un sujet non nommé est décrit par sa nature. `animation=True` exige
    `rest_pose_cues` (l'appelant passe `aurora_3d_pipeline.REST_POSE_CUES`). `renforces` : rangs des
    sujets dont le juge vient de refuser l'identité ; ils reçoivent une seconde ancre si elle existe.
    """
    sujets = _verifier_contrat(contrat)
    entrees = _verifier_dossier(dossier)
    architecture = (contrat.get("lieu") or {}).get("type") == "architecture"
    if animation and not str(rest_pose_cues or "").strip():
        raise ValueError("animation demandee sans reperes de pose de repos : la reference montrerait l'action")

    noms = sorted({nom for nom in ([_normaliser(s.get("nom")) for s in sujets]
                                   + [_normaliser(e.get("nom")) for e in entrees]) if nom})
    ecartes: list[dict] = []
    utilisees: set[int] = set()
    lus = []
    for rang, sujet in enumerate(sujets):
        entree = _entree_du_dossier(rang, sujet, entrees)
        if entree is not None:
            if int(entree["index"]) in utilisees:
                raise ValueError("dossier d'identite : l'entree %s decrit deux sujets du contrat" % entree["index"])
            utilisees.add(int(entree["index"]))
        lus.append({"rang": rang, "sujet": sujet, "entree": entree,
                    "ancres": _ancres_lisibles(entree, ecartes) if entree else []})
    for entree in entrees:
        if int(entree["index"]) not in utilisees:
            ecartes.append({"sujet": int(entree["index"]), "champ": "dossier", "texte": str(entree.get("nom") or ""),
                            "raison": "sujet du dossier absent du contrat : ignore"})

    manquants = [{"index": lu["rang"], "nom": lu["sujet"].get("nom"),
                  "raison": (lu["entree"] or {}).get("raison")
                  or ("aucune ancre lisible" if lu["entree"] else "absent du dossier d'identite")}
                 for lu in lus if lu["sujet"].get("nomme") and not lu["ancres"]]
    if manquants and not accepter_non_etablis:
        raise IdentiteNonEtablie(manquants)

    renforts = {int(i) for i in renforces}
    vues_alternatives: dict[int, str] = {}
    if architecture:
        chemins_reserves = {Path(ancre).resolve() for lu in lus for ancre in lu["ancres"]}
        for lu in lus:
            if not lu["ancres"]:
                continue
            for vue in (lu["entree"] or {}).get("vues_alternatives") or []:
                if not isinstance(vue, dict) or vue.get("statut") != "verifiee":
                    continue
                chemin = vue.get("chemin")
                if not isinstance(chemin, str) or not Path(chemin).is_file():
                    continue
                canonique = Path(chemin).resolve()
                if canonique in chemins_reserves:
                    continue
                chemins_reserves.add(canonique)
                vues_alternatives[lu["rang"]] = chemin
                lu["ancres"] = [lu["ancres"][0], chemin, *lu["ancres"][1:]]
                break
    plan = dict(_repartir([(lu["rang"], lu["ancres"]) for lu in lus if lu["ancres"]],
                          renforts | vues_alternatives.keys()))
    references: list[str] = []
    roles: list[str] = []
    total = len(lus)
    descriptions = []
    traces = []
    modifications_ecrites: list[str] = []
    for position, lu in enumerate(lus, start=1):
        sujet, entree, rang = lu["sujet"], lu["entree"] or {}, lu["rang"]
        nature = (_filtrer(_clauses(sujet.get("nature_en")), noms=noms, sujet=rang, champ="nature_en", ecartes=ecartes)
                  or _filtrer(_clauses(sujet.get("nature")), noms=noms, sujet=rang, champ="nature", ecartes=ecartes))
        nature_txt = ", ".join(nature)
        chemins = plan.get(rang, [])
        numeros = list(range(len(references) + 1, len(references) + len(chemins) + 1))
        for numero, chemin in zip(numeros, chemins):
            references.append(chemin)
            roles.append("reference image %d shows %s %d%s" % (
                numero, "structure" if architecture else "character", position,
                " (%s)" % nature_txt if nature_txt else ""))
            if chemin == vues_alternatives.get(rang):
                roles[-1] += " from a complementary viewpoint; it is the same structure"
        attributs = entree.get("attributs") if isinstance(entree.get("attributs"), dict) else {}
        evalues = bool(chemins) and attributs.get("source") == "vision"
        # L'identité passe par les PIXELS des ancres, jamais par du texte (relecture du 15/11/2026) : décrire
        # couleurs ou vêtements faisait fuir un attribut d'un sujet à l'autre (le short sur les deux), et lire
        # « aucun vêtement visible » comme une absence pouvait dévêtir une personne réelle cadrée en buste.
        absent = False
        lu_mod = modification_demandee(sujet, noms)
        mod_txt = lu_mod["texte"]
        remplace_tenue = lu_mod["remplace_tenue"]
        if mod_txt:
            modifications_ecrites.append(mod_txt)
        sujet_visuel = "Structure" if architecture else "Character"
        tete = f"{sujet_visuel} {position}"
        if total > 1:
            tete += f", the {_ordinal(position)} from the left"
        if chemins:
            images = _images(numeros)
            traits = ("same architectural massing, footprint, height relationships, silhouette, roof profiles, "
                      "facade articulation, openings, materials and distinctive features" if architecture else
                      "same body plan, head and face, proportions, silhouette, colours and markings")
            qualificatif = f" ({nature_txt})" if nature_txt else ""
            if mod_txt:
                if remplace_tenue:
                    phrase = (
                        f"{tete}: the {sujet_visuel.lower()} of {images}{qualificatif}, keeping the exact "
                        f"head, face, hands/paws/claws, exposed skin/scales/fur, exact body build and proportions, "
                        f"dorsal/posterior anatomy and all unmodified features shown in {images}, "
                        f"applying the requested appearance modification fitted to its own body plan: {mod_txt}"
                    )
                else:
                    phrase = (
                        f"{tete}: the {sujet_visuel.lower()} of {images}{qualificatif}, with the exact "
                        f"identity and anatomy shown in {images} ({traits}), additionally applying: {mod_txt}"
                    )
            else:
                phrase = f"{tete}: the {sujet_visuel.lower()} of {images}{qualificatif}, with exactly the identity shown in {images}: {traits}"
        else:
            phrase = "%s: %s" % (tete, nature_txt or "the requested subject")
            if mod_txt:
                phrase += f", applying the requested appearance modification: {mod_txt}"
        if not animation:
            pose = pose_de_reference(sujet, animation=False, noms=noms)
            ecartes.extend({**e, "sujet": rang} for e in pose["ecartes"])
            if pose["mode"] == "action":
                if pose["action"]:
                    phrase += "; in the pose of its requested action « %s »" % pose["action"]
                    if pose["action_en"]:
                        phrase += " (%s)" % pose["action_en"]
                else:
                    phrase += "; in the pose of its requested action: %s" % pose["action_en"]
                phrase += ", " + pose["objets_de_l_action"]
        descriptions.append(phrase + ".")
        identite = "etablie" if chemins else ("non_verifiee" if sujet.get("nomme") else "non_nomme")
        traces.append({"index": rang, "position": position, "nom": sujet.get("nom"),
                       "nature_en": sujet.get("nature_en"), "images": numeros, "identite": identite,
                       "absence_de_vetement": absent,
                       "modifications_appliquees": mod_txt if mod_txt else None,
                       "style_origine": _medium(attributs.get("style_origine")) if evalues else None})

    if architecture:
        composition = (
            f"Exactly {_nombre(total)} complete architectural subject(s) as specified below, photographed "
            "in a single elevated three-quarter view. Frame every requested structure from its foundation to "
            "its highest roof, including attached wings and contiguous elements that define its silhouette. "
            "Show clear depth and coherent scale, on a seamless neutral background with empty space around "
            "the structures, no surrounding settlement or street scene.")
    elif total > 1:
        composition = (
            "Exactly %s separate full-body characters side by side in one single image, ordered from left to "
            "right as described below, each one complete from head to feet, separated from each other by a "
            "clear empty gap of background, not touching and not overlapping, all standing on the same ground "
            "line, on a plain seamless neutral white background, with nothing else in the image." % _nombre(total))
    else:
        composition = (
            "Exactly %s full-body character alone in one single image, complete from head to feet, centred, "
            "standing on a ground line, on a plain seamless neutral white background, with nothing else in "
            "the image." % _nombre(1))
    morceaux = [composition]
    if roles:
        morceaux.append("Reference roles: " + "; ".join(roles) + ".")
    morceaux.extend(descriptions)

    style = contrat.get("style") if isinstance(contrat.get("style"), dict) else {}
    lu_style = rendu_demande(style, noms=noms)
    ecartes.extend(lu_style["ecartes"])
    cible = lu_style["cible"]
    if lu_style["phrase"]:
        phrase_style = "Rendering: " + lu_style["phrase"]
        if references:
            if architecture:
                phrase_style += f"; only the rendering medium changes, every {sujet_visuel.lower()} keeps the identity of its reference image"
            else:
                phrase_style += (
                    f"; only the rendering medium changes, every {sujet_visuel.lower()} keeps the identity of its reference image, "
                    "preserving each character's exact stylized proportions, bipedal or quadrupedal stance, facial structure "
                    "and signature markings from its reference image — never substitute a generic wild animal"
                )
        morceaux.append(phrase_style + ".")
    elif references:
        if not architecture and any(_est_aplat_2d_encre_chemin(p) for p in references):
            morceaux.append(
                "Rendering: stylized 3D animated film CGI character sculpture of the exact characters from the "
                "reference images, giving smooth solid 3D volumes and soft even studio shading to every surface "
                "while preserving 100% of each character's exact cartoon proportions, face, snout, eyes, expression, "
                "colours and silhouette — never flat 2D cel-shading or ink outlines, never substitute generic wild animals."
            )
        else:
            morceaux.append("Rendering: the same rendering style as the reference images.")
    # Loi fibre/masse (TURNAROUND_CONTRACT, 27/07) formulée sans nommer de matière : la masse reste
    # géométrique, le grain fin appartient à la texture ; les mèches détachées vont au négatif.
    morceaux.append("Readable 3D volume and depth with soft even studio lighting; every surface rendered as solid "
                    "sculpted volumes with a clean readable contour, fine surface grain carried by texture only.")
    if animation and not architecture:
        morceaux.append(str(rest_pose_cues).strip().rstrip(".") + ".")
    positif = " ".join(morceaux)
    positif_hors_mods = positif
    for mod_clause in modifications_ecrites:
        positif_hors_mods = positif_hors_mods.replace(mod_clause, " ")
    if nomme_une_chose_portee(positif_hors_mods):
        # Filet de sécurité : les gabarits ci-dessus et les repères de repos n'en contiennent aucun.
        raise ValueError("le positif nomme une chose portee : %r" % _RX_CHOSE_PORTEE.search(_normaliser(positif_hors_mods)).group(0))

    negatif = [NEGATIF_PAR_DEFAUT]
    if total > 1 and not architecture:
        negatif.append("characters touching each other, overlapping characters, merged characters, extra characters")
    negatif.append("flyaway strands, wispy detached tufts")
    if references and not architecture and not cible and any(_est_aplat_2d_encre_chemin(p) for p in references):
        negatif.append("flat 2D cel-shading, 2D ink outlines, flat cardboard cutout, 2D vector illustration")
    if modifications_ecrites and not architecture:
        negatif.append("human hands on non-human creature, generic human mannequin proportions")
    absences = bool(traces) and all(t["absence_de_vetement"] for t in traces)
    if absences:
        negatif.append(", ".join(ABSENCES_VETEMENT))
    marques: list[str] = []
    if cible in MARQUES_DU_MEDIUM:
        marques = marques_a_nier(cible, [t["style_origine"] for t in traces])
        raison_marques = ("medium d'origine des ancres different du medium vise : ses marques sont niees" if marques
                          else "medium d'origine identique, inconnu ou non evalue : rien a nier")
    else:
        raison_marques = "medium vise absent ou hors enumeration (%r) : rien a nier" % style.get("cible")
    if marques:
        negatif.append(", ".join(marques))
    decisions = {
        "absences": absences,
        "raison_absences": ("chaque sujet est sans vetement selon le dossier : absences ecrites au negatif" if absences
                            else "non ecrites : le negatif est global et au moins un sujet porte quelque chose ou "
                                 "n'a pas d'absence etablie par le dossier"),
        "marques_origine": marques,
        "raison_marques": raison_marques,
    }

    return {
        "schema": SCHEMA,
        "positif": positif,
        "negatif": ", ".join(negatif),
        "references": references,
        "roles": roles,
        "sujets": traces,
        "renforces": sorted(renforts),
        "ecartes": ecartes,
        "decisions": decisions,
        "convention": CONVENTION_MULTI_REFERENCES,
    }


def _est_aplat_2d_encre_rgba(arr: "np.ndarray") -> bool:
    """Détecte un dessin 2D en aplats encrés (cel-shading / vecteur 2D à contours) avec filtrage
    bilatéral anti-bruit JPEG/WebP, en épargnant les mires monochromes uniformes de test."""
    import numpy as np

    if arr.ndim != 3 or arr.shape[2] < 4:
        return False
    alpha = arr[..., 3] > 200
    if int(alpha.sum()) < 2500:
        return False
    # Érosion rapide 7x7 pur NumPy pour isoler l'intérieur hors bord de découpe
    interieur = alpha.copy()
    for _ in range(3):
        interieur = (
            interieur
            & np.pad(interieur[1:, :], ((0, 1), (0, 0)), constant_values=False)
            & np.pad(interieur[:-1, :], ((1, 0), (0, 0)), constant_values=False)
            & np.pad(interieur[:, 1:], ((0, 0), (0, 1)), constant_values=False)
            & np.pad(interieur[:, :-1], ((0, 0), (1, 0)), constant_values=False)
        )
    if int(interieur.sum()) < 1200:
        return False

    rgb_u8 = arr[..., :3].astype(np.uint8)
    rgb_raw = rgb_u8.astype(np.float32)
    gris_raw = 0.299 * rgb_raw[..., 0] + 0.587 * rgb_raw[..., 1] + 0.114 * rgb_raw[..., 2]
    gx_r = np.zeros_like(gris_raw)
    gy_r = np.zeros_like(gris_raw)
    gx_r[:, 1:-1] = (gris_raw[:, 2:] - gris_raw[:, :-2]) * 2.0
    gy_r[1:-1, :] = (gris_raw[2:, :] - gris_raw[:-2, :]) * 2.0
    gmag_raw = np.hypot(gx_r, gy_r)[interieur]
    p90_raw = float(np.percentile(gmag_raw, 90))
    # Une mire monochrome pure sans traits internes (p90_raw < 15.0) n'est jamais un dessin encré
    if p90_raw < 15.0:
        return False

    try:
        import cv2

        rgb_filt_u8 = cv2.bilateralFilter(rgb_u8, d=5, sigmaColor=22, sigmaSpace=18)
    except Exception:  # noqa: BLE001 — repli bilatéral 5×5 pur NumPy
        h_r, w_r = rgb_raw.shape[:2]
        pad_r = np.pad(rgb_raw, ((2, 2), (2, 2), (0, 0)), mode="edge")
        acc = np.zeros_like(rgb_raw)
        wsum = np.zeros((h_r, w_r, 1), dtype=np.float32)
        inv_2sc = -1.0 / (2.0 * 22.0 * 22.0)
        inv_2ss = -1.0 / (2.0 * 18.0 * 18.0)
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                voisin = pad_r[2 + dy:2 + dy + h_r, 2 + dx:2 + dx + w_r]
                d2_col = np.sum((voisin - rgb_raw) ** 2, axis=2, keepdims=True)
                w = np.exp((dy * dy + dx * dx) * inv_2ss + d2_col * inv_2sc)
                acc += voisin * w
                wsum += w
        rgb_filt_u8 = np.clip(acc / np.maximum(wsum, 1e-6), 0, 255).astype(np.uint8)

    rgb_filt = rgb_filt_u8.astype(np.float32)
    gris_filt = 0.299 * rgb_filt[..., 0] + 0.587 * rgb_filt[..., 1] + 0.114 * rgb_filt[..., 2]
    gx_f = np.zeros_like(gris_filt)
    gy_f = np.zeros_like(gris_filt)
    gx_f[:, 1:-1] = (gris_filt[:, 2:] - gris_filt[:, :-2]) * 2.0
    gy_f[1:-1, :] = (gris_filt[2:, :] - gris_filt[:-2, :]) * 2.0
    gmag_filt = np.hypot(gx_f, gy_f)[interieur]
    flat_frac_filt = float((gmag_filt < 5.0).mean())
    p50_filt = float(np.percentile(gmag_filt, 50))

    # (a) Bimodalité aplats/contours
    if flat_frac_filt >= 0.48 and p50_filt < 6.5 and p90_raw >= 28.0:
        return True

    # (b) Compacité chromatique d'aplat : top 8 bins (16 niveaux/canal) >= 78 %
    q = (rgb_filt_u8[interieur] // 16).astype(np.int32)
    codes = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    _, counts = np.unique(codes, return_counts=True)
    top8_frac = float(np.sort(counts)[-8:].sum()) / float(max(1, len(codes)))
    return bool(top8_frac >= 0.78 and flat_frac_filt >= 0.45 and p90_raw >= 24.0)


def _est_aplat_2d_encre_chemin(chemin: str | Path) -> bool:
    import numpy as np
    from PIL import Image

    p = Path(str(chemin or ""))
    if not p.is_file():
        return False
    try:
        with Image.open(p) as im:
            return _est_aplat_2d_encre_rgba(np.asarray(im.convert("RGBA"), dtype=np.uint8))
    except Exception:  # noqa: BLE001
        return False


def _selectionner_asset_sujet(entree: dict, forcer_repli: bool) -> dict | None:
    """Sélectionne le meilleur asset RGBA détouré (>= 160 px) d'un sujet depuis `ancres` / `retenues`."""
    import numpy as np
    from PIL import Image

    if os.environ.get("AURORA_GALBE_2D", "0") == "1" and not forcer_repli:
        return None

    try:
        from identite_visuelle import evaluer_completude_decoupe
    except ImportError:
        evaluer_completude_decoupe = None

    retenues = [r for r in (entree.get("retenues") or []) if isinstance(r, dict) and r.get("chemin")]
    info_par_chemin = {os.path.normcase(os.path.abspath(str(r["chemin"]))): r for r in retenues}

    candidats: list[str] = []
    vus: set[str] = set()
    for p in list(entree.get("ancres") or []):
        texte = str(p or "").strip()
        if texte:
            cle = os.path.normcase(os.path.abspath(texte))
            if cle not in vus:
                vus.add(cle)
                candidats.append(texte)
    for r in sorted(retenues, key=lambda item: (not bool(item.get("corps_entier", True)), -float(item.get("score") or 0.0))):
        texte = str(r.get("chemin") or "").strip()
        if texte:
            cle = os.path.normcase(os.path.abspath(texte))
            if cle not in vus:
                vus.add(cle)
                candidats.append(texte)

    premier_valide_vu = False
    sujet_est_aplat_2d = False
    valides: list[dict] = []
    for chemin in candidats:
        p = Path(chemin)
        if not p.is_file():
            continue
        try:
            with Image.open(p) as im:
                rgba = im.convert("RGBA")
                arr = np.asarray(rgba, dtype=np.uint8)
        except Exception:  # noqa: BLE001
            continue
        alpha = arr[..., 3]
        if float((alpha < 16).mean()) < 0.05 or float((alpha > 200).mean()) < 0.08:
            continue
        ys, xs = np.nonzero(alpha > 24)
        if not len(ys):
            continue
        x0, x1 = int(xs.min()), int(xs.max())
        y0, y1 = int(ys.min()), int(ys.max())
        cw, ch = x1 - x0 + 1, y1 - y0 + 1
        if max(cw, ch) < 160 or min(cw, ch) < 96:
            continue

        cle = os.path.normcase(os.path.abspath(chemin))
        info = info_par_chemin.get(cle)
        entier_meta = bool(info.get("corps_entier", True)) if info is not None else True
        if evaluer_completude_decoupe is not None:
            comp = evaluer_completude_decoupe(rgba, bord=False)
            entier = bool(entier_meta and comp["corps_entier"])
        else:
            entier = entier_meta

        aire_utile = int((alpha > 24).sum())
        crop_arr = arr[y0:y1 + 1, x0:x1 + 1].copy()
        aplat_2d = _est_aplat_2d_encre_rgba(crop_arr)
        if not premier_valide_vu:
            premier_valide_vu = True
            if aplat_2d:
                sujet_est_aplat_2d = True
        crop_arr[crop_arr[..., 3] <= 8, :3] = 255
        crop_img = Image.fromarray(crop_arr, "RGBA")
        element = {
            "path": str(p),
            "crop": crop_img,
            "entier": entier,
            "aplat_2d": bool(aplat_2d or sujet_est_aplat_2d),
            "aire_utile": aire_utile,
        }
        if not forcer_repli:
            if sujet_est_aplat_2d:
                return None
            if entier and not aplat_2d:
                return element
        else:
            valides.append(element)

    if forcer_repli and valides:
        return max(valides, key=lambda el: (not el["aplat_2d"], bool(el["entier"]), int(el["aire_utile"])))
    return None


def _composer_crops_sur_toile(crops: list, destination: str | Path) -> str:
    """Dispose 1 à N découpes RGBA de gauche à droite sur un fond studio blanc pur avec couloir >= 10,5 %."""
    from PIL import Image

    n = len(crops)
    if n == 0:
        raise ValueError("aucune découpe à composer")
    if n == 1:
        crop = crops[0]
        cw, ch = crop.size
        w_tot = 1024
        h_tot = 1280 if ch > 1.25 * cw else 1024
        y_sol = int(0.90 * h_tot)
        max_w = int(0.80 * w_tot)
        max_h = y_sol - int(0.10 * h_tot)
        scale = min(max_w / float(cw), max_h / float(ch))
        nw = max(1, int(round(cw * scale)))
        nh = max(1, int(round(ch * scale)))
        resized = crop.resize((nw, nh), Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (w_tot, h_tot), (255, 255, 255))
        px = (w_tot - nw) // 2
        py = max(int(0.10 * h_tot), y_sol - nh)
        canvas.paste(resized, (px, py), mask=resized.getchannel("A"))
    else:
        w_tot = 1024 + 512 * (n - 1)
        h_tot = 1024
        y_sol = int(0.90 * h_tot)
        target_h = int(0.76 * h_tot)
        min_gap = math.ceil(0.105 * w_tot)
        margin_lr = int(0.05 * w_tot)
        avail_w = max(n, w_tot - 2 * margin_lr - (n - 1) * min_gap)
        dims = []
        for crop_item in crops:
            cw, ch = crop_item.size
            w_i = max(1, int(round(target_h * cw / float(ch))))
            dims.append([w_i, target_h, crop_item])
        sum_w = sum(d[0] for d in dims)
        if sum_w > avail_w:
            scale = avail_w / float(sum_w)
            for d in dims:
                d[0] = max(1, int(math.floor(d[0] * scale)))
                d[1] = max(1, int(round(d[1] * scale)))
        extra = max(0, avail_w - sum(d[0] for d in dims))
        pad_extra = extra // (n + 1)
        gap = min_gap + pad_extra
        rem = extra - pad_extra * (n + 1)
        x_cur = margin_lr + pad_extra + rem // 2
        canvas = Image.new("RGB", (w_tot, h_tot), (255, 255, 255))
        for w_i, h_i, crop_i in dims:
            resized = crop_i.resize((w_i, h_i), Image.Resampling.LANCZOS)
            py = max(0, y_sol - h_i)
            canvas.paste(resized, (x_cur, py), mask=resized.getchannel("A"))
            x_cur += w_i + gap

    dest = Path(destination)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest.with_suffix(".tmp.png")
    canvas.save(tmp_dest, format="PNG")
    os.replace(tmp_dest, dest)
    return str(dest)


def _extraire_decoupe_propre(chemin: str | Path):
    """Extrait une découpe RGBA serrée depuis une découpe RGBA du juge ou un rendu solo sur fond blanc."""
    import numpy as np
    from PIL import Image

    p = Path(str(chemin or ""))
    if not p.is_file():
        return None
    try:
        with Image.open(p) as im:
            rgba = im.convert("RGBA")
            arr = np.asarray(rgba, dtype=np.uint8).copy()
    except Exception:  # noqa: BLE001
        return None

    h_im, w_im = arr.shape[:2]
    alpha = arr[..., 3]
    if float((alpha < 128).mean()) > 0.05:
        fg = alpha > 24
    else:
        rgb_f = arr[..., :3].astype(np.float32)
        sat = rgb_f.max(axis=2) - rgb_f.min(axis=2)
        luma = 0.299 * rgb_f[..., 0] + 0.587 * rgb_f[..., 1] + 0.114 * rgb_f[..., 2]
        yy, _ = np.mgrid[0:h_im, 0:w_im]
        soft_floor_shadow = (yy > int(0.84 * h_im)) & (sat < 22.0) & (luma > 165.0)
        fg = (arr[..., :3].min(axis=2) < 240) & (~soft_floor_shadow)
        try:
            import cv2

            n_lbl, lbls, stats, _ = cv2.connectedComponentsWithStats(fg.astype(np.uint8), connectivity=8)
            tot_fg = int(fg.sum())
            if n_lbl > 2 and tot_fg > 0:
                keep_fg = np.zeros_like(fg, dtype=bool)
                seuil_aire = max(250, int(0.015 * tot_fg))
                for idx_l in range(1, n_lbl):
                    if int(stats[idx_l, cv2.CC_STAT_AREA]) >= seuil_aire:
                        keep_fg |= lbls == idx_l
                if keep_fg.any():
                    fg = keep_fg
        except Exception:  # noqa: BLE001
            pass
        arr[..., 3] = np.where(fg, 255, 0).astype(np.uint8)

    ys, xs = np.nonzero(fg)
    if len(ys) < 200:
        return None
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    if (x1 - x0 + 1) < 64 or (y1 - y0 + 1) < 64:
        return None
    crop_arr = arr[y0:y1 + 1, x0:x1 + 1].copy()
    crop_arr[crop_arr[..., 3] <= 8, :3] = 255
    return Image.fromarray(crop_arr, "RGBA")


def composer_reference_depuis_decoupes(chemins_decoupes: list[str | Path], destination: str | Path) -> dict:
    """Assemble des découpes individuelles déjà validées par `juge_identite` (dans l'ordre des sujets `0..N-1`)
    en une image de référence studio propre prête pour la reconstruction 3D."""
    if not chemins_decoupes or not (1 <= len(chemins_decoupes) <= MAX_REFERENCES):
        return {"ok": False, "raison": f"nombre de découpes invalide ({len(chemins_decoupes or [])})"}
    crops = []
    sources: list[str] = []
    for idx, ch in enumerate(chemins_decoupes):
        crop = _extraire_decoupe_propre(ch)
        if crop is None:
            return {"ok": False, "raison": f"découpe illisible ou vide pour le sujet {idx} ({ch})"}
        crops.append(crop)
        sources.append(str(ch))
    ref_path = _composer_crops_sur_toile(crops, destination)
    return {
        "ok": True,
        "reference_path": ref_path,
        "decoupes_utilisees": sources,
        "mode": "flux_juge_cumule",
    }


def extraire_reference_depuis_planche(contrat: dict, dossier: dict, destination: str | Path, *,
                                      animation: bool = False, forcer_repli: bool = False) -> dict:
    """Construit directement l'image de référence depuis les meilleurs assets RGBA vérifiés de la planche."""
    try:
        sujets = _verifier_contrat(contrat)
        entrees = _verifier_dossier(dossier)
    except ValueError as exc:
        return {"ok": False, "raison": str(exc)}

    if not (1 <= len(sujets) <= MAX_REFERENCES):
        return {"ok": False, "raison": f"nombre de sujets hors plage ({len(sujets)})"}
    if (contrat.get("lieu") or {}).get("type") == "architecture":
        return {"ok": False, "raison": "sujet architectural : extraction directe non applicable"}
    if any(bool(s.get("modifications")) for s in sujets):
        return {"ok": False, "raison": "modifications d'apparence demandées"}

    style = contrat.get("style") if isinstance(contrat.get("style"), dict) else {}
    if not forcer_repli and (str(style.get("cible") or "").strip() or str(style.get("texte") or "").strip()):
        return {"ok": False, "raison": "changement de style ou de médium demandé"}
    if not animation and not forcer_repli and any(str(s.get("mouvement") or "").strip() for s in sujets):
        return {"ok": False, "raison": "action spécifique demandée sans animation"}

    utilisees: set[int] = set()
    selection: list[dict] = []
    for rang, sujet in enumerate(sujets):
        if sujet.get("nomme") is not True:
            return {"ok": False, "raison": f"sujet {rang} non nommé"}
        entree = _entree_du_dossier(rang, sujet, entrees)
        if entree is None or entree.get("etabli") is not True:
            return {"ok": False, "raison": f"identité non établie pour le sujet {sujet.get('nom') or rang}"}
        idx_e = int(entree["index"])
        if idx_e in utilisees:
            return {"ok": False, "raison": f"entrée {idx_e} du dossier en doublon"}
        utilisees.add(idx_e)
        asset = _selectionner_asset_sujet(entree, forcer_repli=forcer_repli)
        if asset is None:
            return {"ok": False, "raison": f"aucun asset RGBA complet (>=160px) pour {sujet.get('nom') or rang}"}
        selection.append(asset)

    ref_path = _composer_crops_sur_toile([item["crop"] for item in selection], destination)
    return {
        "ok": True,
        "reference_path": ref_path,
        "assets_utilises": [item["path"] for item in selection],
        "aplat_2d_present": any(bool(item.get("aplat_2d")) for item in selection),
        "mode": "repli_planche" if forcer_repli else "direct_planche",
    }
