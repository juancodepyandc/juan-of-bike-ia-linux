#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lecture structurée d'une demande 3D : ce qu'il faut MONTRER et ce qui doit BOUGER.

Une image de référence décrit un objet, pas un film. Tant que la demande entière
(« coffre avec une animation d'ouverture ») servait à chercher, juger et synthétiser la
référence, une planche de six coffres à six stades d'ouverture était la réponse la plus
fidèle à la phrase — et le pipeline la reconstruisait telle quelle (run du 13/11/2026).

La lecture sépare donc trois choses, par compréhension de la phrase et non par liste de mots :
  - le sujet tel qu'il doit apparaître sur la référence, dans l'état où le mouvement commence ;
  - le mouvement demandé, qui ne concerne que l'étage d'animation ;
  - le nombre d'exemplaires du sujet que la demande attend réellement.

Aucune règle ici ne dépend d'un sujet particulier. Quand le modèle de langage ne répond pas
ou répond de travers, la lecture le dit (`source: "indisponible"`) et rend la demande
inchangée : l'appelant décide alors par prudence, il ne reçoit jamais une lecture inventée.
"""
from __future__ import annotations

import json
import re
import unicodedata
import urllib.request
from typing import Any, Callable

OLLAMA_URL = "http://127.0.0.1:11434"
SCHEMA = "aurora.lecture-demande.v2"
MODELE_SOUHAITE = "orcarouter/Qwen3.8-27B-Uncensored:latest"
MAX_EXEMPLAIRES = 64

_CONSIGNE = (
    "Tu lis une demande de création 3D et tu la sépares en informations. "
    "Réponds UNIQUEMENT par un objet JSON de cette forme exacte :\n"
    '{"sujet": "...", "sujet_en": "...", "mouvement": "...", "exemplaires": 1, "corps_articule": false, '
    '"conception": false, "conception_justification": "", '
    '"sujets": [{"nom": "...", "nomme": true, "nature": "...", "nature_en": "...", '
    '"clause": "...", "mouvement": "...", "mouvement_en": "...", "milieu": {"matiere": "solide", '
    '"relation": "sur", "justification": "..."}, "emission": {"type": null, "point": null, "justification": ""}, '
    '"contenu_liquide": null, "cadrage": null, "cadrage_justification": "", "modifications": null}], '
    '"style": {"texte": "...", "cible": null, "construction": null, '
    '"justification": "..."}, "lieu": {"type": null, "justification": "..."}, '
    '"cote": {"valeur": null, "unite": null, "axe": null, "justification": ""}, '
    '"usages": [{"usage": "impression", "justification": "..."}], '
    '"taille_usuelle": {"min": null, "max": null, "unite": null, "axe": null}, '
    '"voit_au_travers": {"present": false, "justification": ""}, '
    '"pieces": [{"nom": "...", "justification": "..."}]}\n'
    "- sujet : ce qu'une photo de référence doit montrer — l'objet, l'être ou la scène, nommés avec les "
    "mots de la demande, avec SEULEMENT les matières, couleurs et détails que la demande donne, dans "
    "l'état où le sujet se trouve AVANT que le mouvement commence. N'ajoute aucune apparence que la "
    "demande ne donne pas (vêtements, couleurs, coiffure, matière) : l'apparence d'un personnage, d'un "
    "produit ou d'une marque connus est retrouvée ensuite sur de vraies images, jamais de mémoire. "
    "Aucun mot de mouvement, d'action, de posture d'action, d'animation, de durée ou de caméra. "
    "Même langue que la demande.\n"
    "- sujet_en : la même description en anglais, courte, utilisable comme recherche d'image.\n"
    "- mouvement : ce qui doit bouger et comment, repris fidèlement de la demande ; chaîne vide "
    "si la demande ne décrit aucun mouvement.\n"
    "- exemplaires : combien d'objets physiques distincts du sujet la demande veut voir en même "
    "temps (un objet = 1 ; « une paire de… » = 2 ; « trois… » = 3). Les étapes successives d'un "
    "mouvement ne sont PAS des exemplaires : un objet qui s'anime reste 1.\n"
    "- corps_articule : true si le sujet, ou l'un des sujets, est un être — personne, personnage, animal, "
    "créature, robot humanoïde — dont le mouvement passe par son propre corps (membres, colonne, queue, "
    "nageoires, ailes) ; false pour un objet, un mécanisme, un véhicule, une plante, un liquide, un gaz "
    "ou un décor sans être.\n"
    "- conception : true si la demande porte sur la CONCEPTION d'un objet à fabriquer et assembler — elle parle "
    "de pièces, de fixations ou d'assemblage (vis, charnière, loquet, clips, collage, soudure), de fabrication, de "
    "cotes ou de fonctionnement mécanique ; false pour un personnage, un animal, une créature, une sculpture, une "
    "scène, ou un objet demandé seulement pour son apparence ou son animation. Nommer les parties d'un objet et "
    "leurs matières décrit son APPARENCE, pas sa fabrication : ce n'est pas une conception. "
    "conception_justification : les mots EXACTS de la demande qui parlent de fabrication, de fixation ou "
    "d'assemblage, de cotes ou de fonctionnement mécanique ; chaîne vide si conception vaut false. Sans de tels "
    "mots dans la demande, conception vaut false.\n"
    "- sujets : UN élément par sujet distinct de la demande, dans l'ordre où elle les nomme.\n"
    "  · nom : le nom propre du sujet, réel ou fictif, copié tel qu'écrit dans la demande, même tout "
    "en minuscules ou mal orthographié. Cela vaut aussi pour un monument ou bâtiment précis : "
    "dans « tour calydie entière », nom = « calydie », nature = « tour ». Le nom distingue le sujet "
    "d'autres exemplaires du même type. null seulement si le sujet est générique ; nomme : true si nom. Un "
    "métier, un rôle, une espèce, un type d'objet ou une description ne sont PAS des noms propres, même "
    "précis : ils désignent une catégorie dont il existe beaucoup d'exemplaires. Dans ce cas nom vaut null, "
    "nomme vaut false et ces mots vont dans nature.\n"
    "  · nature : ce qu'est le sujet en deux à quatre mots (espèce, type d'être ou d'objet), telle que la "
    "demande la dit, sinon ce que le nom désigne ; nature_en : la même chose en anglais.\n"
    "  · clause : le morceau EXACT de la demande qui parle de ce sujet (copié mot pour mot).\n"
    "  · mouvement : son action, reprise de la demande ; chaîne vide s'il n'en a pas. mouvement_en : "
    "cette action en une courte phrase anglaise de capture de mouvement, au présent, avec « a person » "
    "comme acteur (« a person runs forward », « a person swims ») ; chaîne vide sans mouvement.\n"
    "  · milieu : où se fait ce mouvement. matiere ∈ solide|liquide|gaz|null, relation ∈ "
    "sur|immerge|a_la_surface|dans_l_air|null ; justification : les mots de la demande qui l'impliquent. "
    "Le milieu peut être impliqué par le verbe (nager se fait dans un liquide, voler dans l'air) ; null "
    "s'il n'y a ni mouvement ni lieu.\n"
    "  · emission : la matière que ce sujet ÉMET, si la demande l'implique. type ∈ brume|fumee|vapeur|flamme|"
    "jet_liquide|gouttes|null : brume pour un vaporisateur, un parfum, un aérosol (« un coup de parfum ») ; "
    "fumee pour une cheminée, un feu, une locomotive à vapeur, une cigarette ; vapeur pour une boisson chaude, "
    "une bouilloire, une casserole ; flamme pour une bougie, une torche, un dragon qui crache du feu ; "
    "jet_liquide pour une fontaine, un robinet ouvert, un arrosoir ; gouttes pour une fuite, un robinet qui "
    "goutte. point ∈ haut|avant|bas|null : d'où part l'émission sur le sujet (le bec d'un vaporisateur : avant ; "
    "une cheminée, une bougie : haut). justification : les mots EXACTS de la demande qui l'impliquent ; "
    "type null et chaîne vide sinon.\n"
    "  · contenu_liquide : null par défaut. Si ce sujet est un récipient transparent contenant un liquide "
    "visible, explicitement ou par le fonctionnement demandé, donne {\"justification\": \"mots EXACTS de la "
    "clause\", \"remplissage\": null}. Remplissage entre 0 et 1 uniquement si le niveau est donné par la "
    "demande. Un récipient vide ou opaque, un liquide extérieur, une émission ou un lieu ne suffisent pas.\n"
    "  · cadrage : null par défaut ; \"entier\" uniquement si la demande mentionne explicitement un cadrage "
    "complet (« en entier », « en pied », « corps entier », « complet », « full body ») ; \"buste\" si un buste "
    "est demandé. cadrage_justification : les mots EXACTS de la demande qui impliquent ce cadrage (chaîne vide "
    "si cadrage est null).\n"
    "  · modifications : null par défaut. Uniquement si la demande modifie explicitement l'apparence canonique "
    "de ce sujet (vêtement ajouté/remplacé/retiré, accessoire, couleur inhabituelle, matière de corps, blessure, "
    "armure, chapeau — ex: « Bowser en smoking blanc », « Zig avec un chapeau de pirate », « Sharko en armure "
    "dorée »), donne {\"texte\": \"mots EXACTS de la clause décrivant la modification\", \"texte_en\": "
    "\"traduction anglaise concise et purement visuelle de cette seule modification (ex: wearing a tailored white "
    "tuxedo suit, wearing a pirate tricorne hat)\", \"remplace_tenue\": true|false}. N'invente jamais de mémoire "
    "une modification absente de la demande.\n"
    "- style : le rendu demandé, séparé des sujets. texte : les mots EXACTS de la demande qui le "
    "décrivent (« en version réaliste »), chaîne vide sinon ; cible ∈ photo|cel_2d|cgi_3d|figurine|autre|"
    "null ; justification : ces mêmes mots. construction ∈ facettes|blocs|null : facettes si le style demandé "
    "est fait de polygones plats visibles (low-poly) ; blocs s'il est fait de cubes empilés (voxel) ; null pour "
    "tout autre style ou sans style. Le style n'apparaît jamais dans un nom ni dans une nature. Une "
    "destination ou un usage (« à imprimer en 3D », « pour un jeu », « pour un film ») n'est PAS un style : il va "
    "dans usages, et style reste vide.\n"
    "- usages : à quoi le modèle doit servir, SI la demande le dit. Liste d'éléments {usage, justification} avec "
    "usage ∈ impression|jeu|film|web et justification : les mots EXACTS de la demande (« à imprimer en 3D »). "
    "Liste vide si la demande ne dit rien de l'usage : n'en devine aucun.\n"
    "- taille_usuelle : la taille habituelle, dans le monde réel, du sujet TEL QUE LA DEMANDE LE DÉCRIT (un buste "
    "n'est pas un corps entier ; un jouet ou une maquette n'a pas la taille de son modèle). C'est une ESTIMATION "
    "de ta part, à ne pas confondre avec cote : donne une fourchette min et max, unite ∈ mm|cm|m, axe ∈ "
    "hauteur|largeur|profondeur. Tout à null si le sujet n'a pas de taille réelle connue (être ou objet imaginaire "
    "sans indication de taille).\n"
    "- voit_au_travers : le sujet est-il fait, en tout ou en partie, d'une matière à travers laquelle on VOIT ce "
    "qu'il y a derrière ou dedans (verre, cristal, eau, glace, résine ou plastique transparent, voile, grillage) ? "
    "present : true ou false ; justification : les mots EXACTS de la demande qui l'impliquent (« en verre », « rempli "
    "de limonade », « aquarium ») ; false et chaîne vide si rien dans la demande ne l'implique.\n"
    "- lieu : quel est le périmètre spatial du sujet principal demandé ? type ∈ architecture|interieur|ville|"
    "nature|null. architecture : un bâtiment, monument ou ensemble architectural qui forme un seul sujet "
    "visuel, précis ou générique. Une construction demandée entière, avec ses ailes et dépendances, reste "
    "une architecture. Un bâtiment nommé garde son nom dans sujets[].nom et dans sujet. interieur : une demande "
    "centrée sur les espaces à l'intérieur, leur agencement ou leur aménagement. ville : un tissu urbain demandé "
    "comme sujet (ville, village, quartier, rues). nature : un paysage, une forêt, une plage, une montagne, une "
    "île comme sujet. null pour les autres objets, personnages et créatures, même situés dans un lieu. "
    "justification : les mots EXACTS de la demande qui désignent ce lieu, chaîne vide si null.\n"
    "- cote : la dimension réelle que la demande donne pour le sujet, si elle en donne une. valeur : le nombre ; "
    "unite ∈ mm|cm|m ; axe ∈ hauteur|largeur|profondeur|null (null si la demande ne dit pas dans quel sens) ; "
    "justification : les mots EXACTS de la demande qui donnent cette dimension (« 15 cm de haut »). Tout à null et "
    "chaîne vide si la demande ne donne aucune dimension : n'estime jamais une dimension qu'elle ne donne pas.\n"
    "- pieces : les parties du sujet que la demande NOMME et qui sont physiquement distinctes de sa masse "
    "principale, posées dessus ou faites d'une autre matière : vêtement ou tissu qui pend ou flotte, chevelure, "
    "accessoire porté ou tenu. nom : la partie, avec les mots de la demande ; justification : les mots EXACTS de "
    "la demande qui la nomment. Les parties qui forment une seule masse avec le sujet (un membre, un pied de "
    "meuble, une anse) ne sont pas des pièces. Liste vide si la demande n'en nomme aucune : n'en ajoute aucune "
    "de mémoire.\n"
    "N'ajoute rien que la demande ne dit pas. Pas de texte hors du JSON."
)

# Valeurs fermées et cohérence physique du milieu (contrat v2, 15/11/2026).
MATIERES = {"solide", "liquide", "gaz"}
RELATIONS = {"sur", "immerge", "a_la_surface", "dans_l_air"}
CIBLES_STYLE = {"photo", "cel_2d", "cgi_3d", "figurine", "autre"}
CONSTRUCTIONS_STYLE = {"facettes", "blocs"}
# Un lieu entier à construire (15/11/2026) : la demande part vers le moteur de scènes « monde » au lieu
# d'être découpée en objets isolés (un « intérieur complet » donnait trois pièces-objets posées en ligne).
LIEUX_MONDE = {"interieur", "ville", "nature"}
LIEUX = LIEUX_MONDE | {"architecture"}
# Matière émise par un sujet (15/11/2026, « un coup de parfum ») : les lois de monde.emetteurs.LOIS.
EMISSIONS = {"brume", "fumee", "vapeur", "flamme", "jet_liquide", "gouttes"}
POINTS_EMISSION = {"haut", "avant", "bas"}
CADRAGES = {"entier", "buste"}
_MATIERE_DE_RELATION = {"sur": "solide", "immerge": "liquide", "a_la_surface": "liquide", "dans_l_air": "gaz"}
MAX_SUJETS = 8

_cache: dict[tuple[str, str], dict[str, Any]] = {}


# Un modèle 27B chargé à froid pendant que FLUX occupe la mémoire a mis 47 s à répondre via le pont
# (15/11/2026) ; à 90 s par appel, la lecture tombait en « indisponible » au début d'un run chargé.
DELAI_S = 240.0


def _interroger_ollama_brut(demande: str, modele: str, timeout_s: float = DELAI_S) -> str:
    corps = json.dumps({
        "model": modele,
        "stream": False,
        "format": "json",
        "think": False,
        "options": {"temperature": 0.0, "num_predict": 1100},
        "messages": [
            {"role": "system", "content": _CONSIGNE},
            {"role": "user", "content": demande},
        ],
    }).encode("utf-8")
    requete = urllib.request.Request(f"{OLLAMA_URL}/api/chat", data=corps,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(requete, timeout=timeout_s) as reponse:
        msg = json.loads(reponse.read().decode("utf-8")).get("message") or {}
        return str(msg.get("content") or msg.get("thinking") or "")


def _interroger_ollama(demande: str, modele: str, timeout_s: float = DELAI_S) -> str:
    import urllib.error
    try:
        # Carte occupée par un autre programme (ComfyUI résident) : on rend la mémoire et on recharge LE MÊME
        # modèle. La qualité de la lecture en dépend : le repli sur un modèle plus petit ne vient qu'après.
        import memoire_gpu
        return memoire_gpu.avec_reprise(lambda: _interroger_ollama_brut(demande, modele, timeout_s=timeout_s),
                                        dire=lambda m: print("PROGRESS:memoire:%s" % m, flush=True))
    except urllib.error.HTTPError as exc:
        if exc.code < 500:
            raise
        # Toujours en panne après libération : repli sur un modèle 8B instruct installé.
        candidats_legers = ("qwen3-vl:8b-instruct", "qwen3-vl:8b", "qwen3:8b", "qwen3:14b")
        try:
            with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=5.0) as tags_rep:
                installes = {
                    str(m.get("name") or "")
                    for m in (json.loads(tags_rep.read().decode("utf-8")).get("models") or [])
                }
        except Exception:  # noqa: BLE001
            installes = set()
        for repli in candidats_legers:
            if repli != modele and (not installes or repli in installes):
                try:
                    return _interroger_ollama_brut(demande, repli, timeout_s=timeout_s)
                except Exception:  # noqa: BLE001
                    continue
        raise


def _extraire_json(texte: str) -> dict[str, Any] | None:
    debut, fin = texte.find("{"), texte.rfind("}")
    if debut < 0 or fin <= debut:
        return None
    try:
        valeur = json.loads(texte[debut:fin + 1])
    except ValueError:
        return None
    return valeur if isinstance(valeur, dict) else None


def _plat(texte: str) -> str:
    """Forme comparable d'un texte : sans accents, sans casse, espaces réduits."""
    import unicodedata
    sans = "".join(c for c in unicodedata.normalize("NFD", str(texte)) if unicodedata.category(c) != "Mn")
    return " ".join(sans.casefold().replace("’", "'").split())


def _dans(morceau: str, demande: str) -> bool:
    return bool(morceau) and _plat(morceau) in _plat(demande)


def _valider_sujets(brut: dict[str, Any], demande: str) -> tuple[list[dict[str, Any]] | None, dict[str, Any] | None, str]:
    """Contrat v2 : un élément par sujet, le style à part. Rend (sujets, style, "") ou la règle enfreinte."""
    bruts = brut.get("sujets")
    if not isinstance(bruts, list) or not bruts or len(bruts) > MAX_SUJETS:
        return None, None, f"sujets doit être une liste de 1 à {MAX_SUJETS} éléments"
    style_brut = brut.get("style") if isinstance(brut.get("style"), dict) else {}
    style_texte = " ".join(str(style_brut.get("texte") or "").split())
    if style_texte and not _dans(style_texte, demande):
        return None, None, "style.texte doit être copié mot pour mot de la demande"
    cible = style_brut.get("cible")
    if cible is not None and cible not in CIBLES_STYLE:
        return None, None, "style.cible doit être photo, cel_2d, cgi_3d, figurine, autre ou null"
    sujets = []
    for i, s in enumerate(bruts):
        if not isinstance(s, dict):
            return None, None, f"sujets[{i}] n'est pas un objet"
        nom = s.get("nom")
        nom = " ".join(nom.split()) if isinstance(nom, str) and nom.strip() else None
        if nom and not _dans(nom, demande):
            return None, None, f"sujets[{i}].nom doit être écrit tel quel dans la demande"
        clause = " ".join(str(s.get("clause") or "").split())
        if not _dans(clause, demande):
            return None, None, f"sujets[{i}].clause doit être un morceau exact de la demande"
        nature = " ".join(str(s.get("nature") or "").split())
        nature_en = " ".join(str(s.get("nature_en") or "").split())
        if not nature or not nature_en:
            return None, None, f"sujets[{i}] doit donner nature et nature_en"
        if style_texte and (_plat(style_texte) in _plat(nature) or (nom and _plat(style_texte) in _plat(nom))):
            return None, None, "le style ne doit apparaître ni dans un nom ni dans une nature"
        milieu_brut = s.get("milieu") if isinstance(s.get("milieu"), dict) else {}
        matiere, relation = milieu_brut.get("matiere"), milieu_brut.get("relation")
        if matiere is not None and matiere not in MATIERES:
            return None, None, f"sujets[{i}].milieu.matiere doit être solide, liquide, gaz ou null"
        if relation is not None and relation not in RELATIONS:
            return None, None, f"sujets[{i}].milieu.relation doit être sur, immerge, a_la_surface, dans_l_air ou null"
        if relation is not None and matiere != _MATIERE_DE_RELATION[relation]:
            return None, None, (f"sujets[{i}].milieu incohérent : {relation} implique la matière "
                                f"{_MATIERE_DE_RELATION[relation]}")
        emis = s.get("emission") if isinstance(s.get("emission"), dict) else {}
        type_emission = emis.get("type") if emis.get("type") not in ("", "null", "aucun") else None
        point = emis.get("point") if emis.get("point") not in ("", "null") else None
        justification_emission = " ".join(str(emis.get("justification") or "").split())
        if type_emission is not None and type_emission not in EMISSIONS:
            return None, None, f"sujets[{i}].emission.type doit valoir {', '.join(sorted(EMISSIONS))} ou null"
        if point is not None and point not in POINTS_EMISSION:
            return None, None, f"sujets[{i}].emission.point doit valoir haut, avant, bas ou null"
        if type_emission is not None and not (justification_emission and _dans(justification_emission, demande)):
            return None, None, f"sujets[{i}].emission.justification doit être un morceau exact de la demande"
        contenu = s.get("contenu_liquide")
        contenu_liquide = None
        if isinstance(contenu, dict):
            raison = " ".join(str(contenu.get("justification") or "").split())
            niveau = contenu.get("remplissage")
            niveau = float(niveau) if type(niveau) in (int, float) and 0 < niveau <= 1 else None
            if _dans(raison, clause):
                contenu_liquide = {"justification": raison, "remplissage": niveau}
        cadrage_brut = s.get("cadrage")
        cadrage = None if cadrage_brut in (None, "", "null", "aucun") else " ".join(str(cadrage_brut).split()).lower()
        if cadrage is not None and cadrage not in CADRAGES:
            return None, None, f"sujets[{i}].cadrage doit valoir entier, buste ou null"
        cadrage_justification = " ".join(str(s.get("cadrage_justification") or "").split())
        if cadrage_justification and not _dans(cadrage_justification, demande):
            return None, None, f"sujets[{i}].cadrage_justification doit être un morceau exact de la demande"
        if cadrage is None:
            cadrage_justification = ""
        mod_brut = s.get("modifications")
        modifications = None
        if mod_brut not in (None, "", "null", "aucun", "aucune"):
            if not isinstance(mod_brut, dict):
                return None, None, f"sujets[{i}].modifications doit être un objet ou null"
            mod_texte = " ".join(str(mod_brut.get("texte") or "").split())
            mod_texte_en = " ".join(str(mod_brut.get("texte_en") or "").split())
            remplace_tenue = mod_brut.get("remplace_tenue") is True
            if mod_texte or mod_texte_en or remplace_tenue:
                if not mod_texte or not (_dans(mod_texte, clause) or _dans(mod_texte, demande)):
                    return None, None, f"sujets[{i}].modifications.texte doit être un morceau exact de la demande"
                if not mod_texte_en:
                    return None, None, f"sujets[{i}].modifications.texte_en doit être non vide"
                modifications = {
                    "texte": mod_texte,
                    "texte_en": mod_texte_en,
                    "remplace_tenue": remplace_tenue,
                }
        sujets.append({
            "nom": nom, "nomme": bool(nom) and s.get("nomme") is not False,
            "nature": nature, "nature_en": nature_en, "clause": clause,
            "mouvement": " ".join(str(s.get("mouvement") or "").split()),
            "mouvement_en": " ".join(str(s.get("mouvement_en") or "").split()),
            "milieu": {"matiere": matiere, "relation": relation,
                       "justification": " ".join(str(milieu_brut.get("justification") or "").split())},
            "emission": {"type": type_emission, "point": point if type_emission else None,
                         "justification": justification_emission if type_emission else ""},
            **({"contenu_liquide": contenu_liquide} if contenu_liquide else {}),
            "cadrage": cadrage,
            **({"cadrage_justification": cadrage_justification} if cadrage_justification else {}),
            "modifications": modifications,
        })
    # La construction (facettes, blocs) est une propriété GÉOMÉTRIQUE du style : elle n'existe que si la demande
    # porte des mots de style, et elle commande un traitement de la forme, pas seulement de l'image.
    construction = style_brut.get("construction")
    construction = construction if construction in CONSTRUCTIONS_STYLE and style_texte else None
    style = {"texte": style_texte, "cible": cible, "construction": construction,
             "justification": " ".join(str(style_brut.get("justification") or "").split())}
    return sujets, style, ""


_CONCEPTION_NON_JUSTIFIEE = "conception_justification"


def _valider(brut: dict[str, Any] | None, demande: str) -> tuple[dict[str, Any] | None, str]:
    """Rend (lecture normalisée, "") ou (None, la règle du contrat qui n'est pas respectée)."""
    if not isinstance(brut, dict):
        return None, "la réponse n'est pas un objet JSON"
    sujet = brut.get("sujet")
    if not isinstance(sujet, str) or not sujet.strip():
        return None, "le champ sujet est vide"
    sujet = " ".join(sujet.split())
    # Une « lecture » plus longue que la demande n'en est pas une : le modèle a brodé (15/11/2026 :
    # « natsu Dragneel qui cours » est revenu avec une tenue rouge inventée et la posture de course).
    if len(sujet) > max(2 * len(demande), len(demande) + 80):
        return None, ("le sujet est bien plus long que la demande : il ajoute une apparence ou une "
                      "posture que la demande ne donne pas")
    exemplaires = brut.get("exemplaires")
    if type(exemplaires) is not int or not 1 <= exemplaires <= MAX_EXEMPLAIRES:
        return None, f"exemplaires doit être un entier entre 1 et {MAX_EXEMPLAIRES}"
    mouvement = brut.get("mouvement", "")
    if not isinstance(mouvement, str):
        return None, "mouvement doit être une chaîne"
    sujet_en = brut.get("sujet_en", "")
    if not isinstance(sujet_en, str):
        sujet_en = ""
    # L'aiguillage vers la conception d'ingénierie remplace la reconstruction visuelle par un assemblage de pièces
    # usinées, sans texture : il doit s'appuyer sur des mots de la demande, pas sur une impression du modèle
    # (banc du 21/11/2026 : un objet décrit par ses seules matières était lu comme une conception).
    conception = brut.get("conception") is True
    conception_justification = " ".join(str(brut.get("conception_justification") or "").split())
    if conception and not (conception_justification and _dans(conception_justification, demande)):
        return None, (_CONCEPTION_NON_JUSTIFIEE + " doit être un morceau exact de la demande qui parle de fabrication, "
                      "de fixation ou d'assemblage, de cotes ou de fonctionnement mécanique ; si la demande n'en "
                      "contient pas, conception vaut false")
    sujets, style, raison_v2 = _valider_sujets(brut, demande)
    if sujets is None:
        return None, raison_v2
    lieu, raison_lieu = _valider_lieu(brut.get("lieu"), demande)
    if lieu is None:
        return None, raison_lieu
    cote_m, raison_cote = _valider_cote(brut.get("cote"), demande)
    if raison_cote:
        return None, raison_cote
    if lieu["type"] == "architecture":
        for i, s in enumerate(sujets):
            if s["nom"] and not _dans(s["nom"], sujet):
                return None, f"sujet doit conserver le nom propre architectural de sujets[{i}].nom"
    return {
        "schema": SCHEMA,
        "source": "llm",
        "demande": demande,
        "sujet": sujet,
        "sujet_en": " ".join(sujet_en.split()),
        "mouvement": " ".join(mouvement.split()),
        "exemplaires": exemplaires,
        # champs ajoutés les 14 et 15/11/2026 : absent ou non booléen = faux
        "corps_articule": brut.get("corps_articule") is True,
        "conception": conception,
        "conception_justification": conception_justification if conception else "",
        # contrat v2 (15/11/2026) : un élément par sujet, le style à part
        "sujets": sujets,
        "style": style,
        "lieu": lieu,
        # cote réelle donnée par la demande (21/11/2026), en mètres ; None si elle n'en donne pas
        "cote_m": cote_m,
        # usages de livraison dits par la demande (21/11/2026) : impression, jeu, film, web
        "usages": _valider_usages(brut.get("usages"), demande),
        # taille réelle habituelle, ESTIMÉE par le modèle (pas un fait de la demande) : sert d'échelle par défaut
        "taille_usuelle_m": _valider_taille_usuelle(brut.get("taille_usuelle")),
        # matière à travers laquelle on voit (21/11/2026) : ce qu'elle laisse voir ne doit pas être retiré comme caché
        "voit_au_travers": _valider_voit_au_travers(brut.get("voit_au_travers"), demande),
        # pièces distinctes nommées par la demande (05/12/2026) : elles déclenchent la génération par pièces
        "pieces": _valider_pieces(brut.get("pieces"), demande),
    }, ""


def _valider_voit_au_travers(brut: Any, demande: str) -> dict[str, Any]:
    """Le sujet a-t-il une matière à travers laquelle on voit ? {"present": bool | None, "justification", "justifie"}.

    Ce fait protège ce qu'une paroi transparente laisse voir (le contenu d'un verre) d'être retiré comme caché.
    Se tromper vers « oui » ne coûte que de la matière gardée pour rien ; se tromper vers « non » efface un
    contenu visible. Un « oui » du modèle est donc gardé même si sa justification n'est pas un morceau exact de la
    demande (`justifie` le dit) ; seul un « non » explicite vaut non ; un champ absent ou illisible vaut inconnu.
    """
    if not isinstance(brut, dict) or not isinstance(brut.get("present"), bool):
        return {"present": None, "justification": "", "justifie": False}
    justification = " ".join(str(brut.get("justification") or "").split())
    if not brut["present"]:
        return {"present": False, "justification": "", "justifie": False}
    return {"present": True, "justification": justification,
            "justifie": bool(justification) and _dans(justification, demande)}


def _valider_lieu(brut: Any, demande: str) -> tuple[dict[str, Any] | None, str]:
    """Lieu entier demandé : type fermé, justifié par les mots exacts de la demande. Absent = aucun lieu
    (lectures antérieures au champ)."""
    if brut is None:
        return {"type": None, "justification": ""}, ""
    if not isinstance(brut, dict):
        return None, "lieu doit être un objet {type, justification}"
    type_ = brut.get("type")
    if type_ in ("", "null", "aucun"):
        type_ = None
    if type_ is not None and (not isinstance(type_, str) or type_ not in LIEUX):
        return None, "lieu.type doit valoir architecture, interieur, ville, nature ou null"
    justification = " ".join(str(brut.get("justification") or "").split())
    if type_ is not None and not (justification and _dans(justification, demande)):
        return None, "lieu.justification doit être un morceau exact de la demande qui désigne le lieu"
    return {"type": type_, "justification": justification if type_ else ""}, ""


def _valider_pieces(brut: Any, demande: str) -> list[dict[str, str]]:
    """Pièces distinctes que la demande nomme : [{"nom", "justification"}]. Comme pour les usages, une pièce sans
    mots de la demande pour l'appuyer est écartée sans invalider la lecture (une pièce devinée ne doit pas faire
    perdre le sujet, mais elle ne déclenche rien) ; deux noms identiques à la casse et aux accents près n'en font
    qu'une."""
    pieces, vues = [], set()
    for element in brut if isinstance(brut, list) else []:
        if not isinstance(element, dict):
            continue
        nom = " ".join(str(element.get("nom") or "").split())
        justification = " ".join(str(element.get("justification") or "").split())
        if nom and _plat(nom) not in vues and _dans(justification, demande):
            vues.add(_plat(nom))
            pieces.append({"nom": nom, "justification": justification})
    return pieces


USAGES = ("impression", "jeu", "film", "web")


def _valider_usages(brut: Any, demande: str) -> list[dict[str, str]]:
    """Usages que la demande dit explicitement. Un usage sans mots de la demande pour l'appuyer est écarté : il
    n'invalide pas la lecture (un usage deviné ne doit pas faire perdre le sujet), mais il ne compte pas."""
    usages, vus = [], set()
    for element in brut if isinstance(brut, list) else []:
        if not isinstance(element, dict):
            continue
        usage = str(element.get("usage") or "").strip().lower()
        justification = " ".join(str(element.get("justification") or "").split())
        if usage in USAGES and usage not in vus and _dans(justification, demande):
            vus.add(usage)
            usages.append({"usage": usage, "justification": justification})
    return usages


FOURCHETTE_MAXIMALE = 20.0      # au-delà d'un rapport de vingt entre min et max, la fourchette ne dit plus rien


def _valider_taille_usuelle(brut: Any) -> dict[str, Any] | None:
    """Fourchette de taille réelle ESTIMÉE par le modèle, en mètres : {"axe", "min", "max"} ou None.

    Ce n'est pas un fait de la demande : une estimation hors forme est écartée sans invalider la lecture, et
    l'appelant qui s'en sert doit dire que l'échelle est estimée.
    """
    if not isinstance(brut, dict):
        return None
    unite = unite_de_longueur(brut.get("unite"))
    try:
        mini = float(str(brut.get("min")).replace(",", "."))
        maxi = float(str(brut.get("max")).replace(",", "."))
    except (TypeError, ValueError):
        return None
    if unite is None or not 0 < mini <= maxi or maxi / mini > FOURCHETTE_MAXIMALE:
        return None
    axe = str(brut.get("axe") or "").strip().lower()
    facteur = UNITES_M[unite]
    return {"axe": axe if axe in ("hauteur", "largeur", "profondeur") else "plus_grande",
            "min": round(mini * facteur, 6), "max": round(maxi * facteur, 6)}


# Facteurs exacts, par définition : le mètre et ses sous-multiples (SI) ; le pouce et le pied internationaux (accord
# international de 1959 : 1 pouce = 0,0254 m, 1 pied = 0,3048 m).
UNITES_M = {"mm": 0.001, "cm": 0.01, "m": 1.0, "in": 0.0254, "ft": 0.3048}
# Noms d'une même unité de longueur, sans accents, au singulier : symbole, nom français, nom anglais (les deux
# orthographes anglaises du mètre). Le pluriel régulier en « s » est retiré avant la comparaison ; « feet » et
# « inches » sont des pluriels irréguliers. Une réponse « centimètres » au lieu de « cm » est la même unité : la
# rejeter faisait perdre l'échelle sans rien dire (mesuré le 21/11/2026 : deux cas du banc livrés sans échelle).
NOMS_DES_UNITES = {
    "mm": ("mm", "millimetre", "millimeter"),
    "cm": ("cm", "centimetre", "centimeter"),
    "m": ("m", "metre", "meter"),
    "in": ("in", "inch", "inche", "pouce"),
    "ft": ("ft", "foot", "feet", "pied"),
}
AXES_DE_COTE = ("hauteur", "largeur", "profondeur")


def unite_de_longueur(texte: Any) -> str | None:
    """Le symbole d'une unité de longueur écrite par son symbole ou par son nom (français ou anglais, singulier ou
    pluriel, avec ou sans accents), ou None si ce n'est pas une unité de longueur connue."""
    mot = unicodedata.normalize("NFKD", str(texte or "")).encode("ascii", "ignore").decode("ascii")
    mot = re.sub(r"[^a-z]", "", mot.strip().lower())
    if len(mot) > 2 and mot.endswith("s"):
        mot = mot[:-1]
    return next((symbole for symbole, noms in NOMS_DES_UNITES.items() if mot in noms), None)


def _valider_cote(brut: Any, demande: str) -> tuple[dict[str, float] | None, str]:
    """Cote réelle donnée par la demande, en mètres sur son axe : {"hauteur": 0.15}, ou {"plus_grande": x} quand
    la demande ne dit pas dans quel sens. None si la demande n'en donne pas. Une cote se prouve par ses mots :
    sa justification est un morceau exact de la demande et porte un chiffre."""
    if not isinstance(brut, dict):
        return None, ""
    valeur = brut.get("valeur")
    if valeur in (None, "", "null") or isinstance(valeur, bool):
        return None, ""
    try:
        valeur = float(str(valeur).replace(",", "."))
    except ValueError:
        return None, "cote.valeur doit être un nombre"
    unite = unite_de_longueur(brut.get("unite"))
    if not valeur > 0 or unite is None:
        return None, "cote.valeur doit être positive et cote.unite valoir mm, cm ou m"
    axe = brut.get("axe")
    axe = None if axe in (None, "", "null") else str(axe).strip().lower()
    if axe is not None and axe not in AXES_DE_COTE:
        return None, "cote.axe doit valoir hauteur, largeur, profondeur ou null"
    justification = " ".join(str(brut.get("justification") or "").split())
    if not (_dans(justification, demande) and any(c.isdigit() for c in justification)):
        return None, "cote.justification doit être un morceau exact de la demande qui donne la dimension"
    metres = valeur * UNITES_M[unite]
    ecrites = _quantites_ecrites(justification)
    if ecrites and not any(abs(metres - q) <= ECART_DE_CONVERSION * q for q in ecrites):
        return None, ("cote.valeur et cote.unite (%g %s) contredisent la dimension écrite dans la demande (%s)"
                      % (valeur, unite, justification))
    return {axe or "plus_grande": round(metres, 6)}, ""


# Une cote déclarée doit égaler une quantité écrite dans sa justification, convertie s'il le faut (« 120 mm » pour
# « 12 cm ») : l'écart toléré est celui d'un arrondi de conversion à trois chiffres significatifs (au plus 0,5 %).
ECART_DE_CONVERSION = 0.005


def _quantites_ecrites(texte: str) -> list[float]:
    """Les longueurs écrites dans un texte, en mètres : un nombre suivi d'une unité de longueur connue. Un nombre
    sans unité n'est pas une longueur et n'est pas rendu."""
    quantites = []
    for nombre, mot in re.findall(r"(\d+(?:[.,]\d+)?)\s*([^\W\d_]+\.?)", texte):
        unite = unite_de_longueur(mot)
        if unite is not None:
            quantites.append(float(nombre.replace(",", ".")) * UNITES_M[unite])
    return quantites


def _correction(demande: str, reponse: str, raison: str) -> str:
    """Deuxième tour : la même demande, la réponse refusée et la règle enfreinte, nommément."""
    return (f"{demande}\n\n---\nTa réponse précédente était : {reponse.strip()[:900]}\n"
            f"Elle ne respecte pas le contrat : {raison}. Rends le JSON corrigé, avec le sujet "
            "nommé par les seuls mots de la demande.")


def lecture_indisponible(demande: str, raison: str) -> dict[str, Any]:
    """La demande telle quelle, marquée comme non lue : l'appelant ne doit rien en déduire."""
    return {"schema": SCHEMA, "source": "indisponible", "raison": raison[:200], "demande": demande,
            "sujet": demande, "sujet_en": "", "mouvement": "", "exemplaires": None, "corps_articule": None,
            "conception": None, "sujets": [],
            "style": {"texte": "", "cible": None, "construction": None, "justification": ""},
            "lieu": {"type": None, "justification": ""},
            "voit_au_travers": {"present": None, "justification": "", "justifie": False}, "pieces": []}


def lire_demande(demande: str, *, interroger: Callable[[str], str] | None = None,
                 modele: str | None = None) -> dict[str, Any]:
    """Sépare apparence, mouvement et nombre d'exemplaires d'une demande.

    `interroger` reçoit la demande et rend le texte du modèle ; il est injectable pour les
    tests et pour un appelant qui dispose déjà de son accès au modèle.
    """
    demande = " ".join(str(demande or "").split())
    if not demande:
        return lecture_indisponible("", "demande vide")
    if interroger is None:
        if modele is None:
            try:
                from llm_disponible import resoudre_modele
                modele = resoudre_modele(MODELE_SOUHAITE, "texte", bavard=False)
            except Exception:  # noqa: BLE001 — sans résolveur, on tente le modèle souhaité
                modele = MODELE_SOUHAITE
        cle = (modele, demande)
        if cle in _cache:
            return dict(_cache[cle])
        modele_choisi = modele

        def interroger(texte: str) -> str:
            return _interroger_ollama(texte, modele_choisi)
    else:
        cle = None
    try:
        reponse = str(interroger(demande))
        lecture, raison = _valider(_extraire_json(reponse), demande)
        if lecture is None:
            # Une seule correction, la règle enfreinte nommée : un refus muet renvoyait toute la
            # phrase, mouvement compris, vers la référence (personnage reconstruit en pleine course).
            reponse = str(interroger(_correction(demande, reponse, raison)))
            brut = _extraire_json(reponse)
            lecture, raison = _valider(brut, demande)
            if lecture is None and isinstance(brut, dict) and raison.startswith(_CONCEPTION_NON_JUSTIFIEE):
                # Deux fois « conception » sans un mot de la demande pour l'appuyer : la conception est écartée,
                # le reste de la lecture (sujet, mouvement, style) reste valable.
                lecture, raison = _valider({**brut, "conception": False}, demande)
                if lecture is not None:
                    lecture["conception_ecartee"] = "aucun mot de la demande ne parle de fabrication ou d'assemblage"
    except Exception as exc:  # noqa: BLE001 — modèle injoignable : lecture non disponible, pas inventée
        return lecture_indisponible(demande, f"{type(exc).__name__}: {exc}")
    if lecture is None:
        indisponible = lecture_indisponible(demande, f"réponse du modèle hors contrat : {raison}")
        indisponible["reponse_modele"] = reponse[:REPONSE_GARDEE]
        return indisponible
    # La réponse telle que le modèle l'a écrite, pour le journal : un champ écarté par la validation (unité,
    # fourchette, justification) ne se diagnostique qu'avec elle (21/11/2026 : deux échelles perdues sans trace).
    lecture["reponse_modele"] = reponse[:REPONSE_GARDEE]
    if cle is not None:
        _cache[cle] = dict(lecture)
    return lecture


# Longueur gardée de la réponse brute : une réponse au contrat tient en 1 500 à 2 500 caractères (mesuré le
# 21/11/2026 sur les demandes du banc) ; au-delà, c'est du bavardage hors contrat que le journal n'a pas à porter.
REPONSE_GARDEE = 4000


def main() -> int:
    import argparse
    analyseur = argparse.ArgumentParser(description="Sépare apparence, mouvement et exemplaires d'une demande 3D")
    analyseur.add_argument("--prompt", required=True)
    analyseur.add_argument("--model", default=None)
    analyseur.add_argument("--sortie", default=None, help="écrit aussi le contrat dans ce fichier JSON")
    arguments = analyseur.parse_args()
    lecture = lire_demande(arguments.prompt, modele=arguments.model)
    if arguments.sortie:
        from pathlib import Path
        cible = Path(arguments.sortie)
        cible.parent.mkdir(parents=True, exist_ok=True)
        cible.write_text(json.dumps(lecture, ensure_ascii=False, indent=2), encoding="utf-8")
    # une seule ligne : les appelants (interface, pont) lisent la dernière ligne JSON de la sortie
    print(json.dumps(lecture, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
