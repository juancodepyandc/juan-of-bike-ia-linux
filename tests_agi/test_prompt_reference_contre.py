"""Contre-preuves du chantier « prompt de l'image de référence » (21/11/2026).

Chaque test affirme une loi que le chantier d'origine demandait et que la correction de l'écrivain n'applique pas
(ou applique à moitié). Un test qui échoue aujourd'hui est un défaut prouvé ; un test qui passe borne ce que
l'écrivain a réellement réglé. Aucun appel réseau : le modèle de langage est un faux injecté, la libération de
mémoire est un faux, les ports des modèles sont coupés par conftest.

Les mesures citées dans le compte rendu sont écrites par ce fichier sous
application/output/3d/juge/prompt_reference_contre/20261121/ quand AURORA_ECRIRE_PREUVES=1.
"""
from __future__ import annotations

import ast
import io
import json
import os
import re
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "application" / "python-services"))
import aurora_3d_pipeline as pipeline  # noqa: E402
import faithful_scene_prompt as fidele  # noqa: E402
import memoire_gpu  # noqa: E402

PREUVES = ROOT / "application" / "output" / "3d" / "juge" / "prompt_reference_contre" / "20261121"
MATIERE_IMPOSEE = re.compile(r"\b(glass|crystal|caustics?|engraved|calligraphy|bas-relief|refraction)\b", re.I)
PHOTOGRAPHIE = re.compile(r"\b(photo\w*|realistic skin|skin pores|live-action)\b", re.I)

STYLE_ANIME = {"texte": "style anime", "cible": "cel_2d", "construction": None, "justification": "style anime"}
DEMANDE_ESCRIMEUSE = "une escrimeuse aux longs cheveux argentes et a la cape rouge, style anime, qui salue puis se met en garde"


def lecture(demande, sujet, sujet_en, *, mouvement="", corps=False, style=None):
    return {
        "schema": "aurora.lecture-demande.v2", "source": "llm", "demande": demande, "sujet": sujet,
        "sujet_en": sujet_en, "mouvement": mouvement, "exemplaires": 1, "corps_articule": corps,
        "conception": False, "sujets": [{"nom": None, "nomme": False, "nature": sujet, "nature_en": sujet_en,
                                         "clause": demande, "mouvement": mouvement, "mouvement_en": "",
                                         "cadrage": None, "modifications": None}],
        "style": style or {"texte": "", "cible": None, "construction": None, "justification": ""},
        "lieu": {"type": None, "justification": ""}, "usages": [],
    }


def escrimeuse():
    return lecture(DEMANDE_ESCRIMEUSE, "une escrimeuse aux longs cheveux argentes et à la cape rouge",
                   "a female fencer with long silver hair and a red cape", mouvement="salue puis se met en garde",
                   corps=True, style=dict(STYLE_ANIME))


class FauxModele:
    def __init__(self, *reponses):
        self.reponses = list(reponses)
        self.appels = []

    def __call__(self, systeme, message, modele):
        self.appels.append({"systeme": systeme, "message": message, "modele": modele})
        reponse = self.reponses.pop(0) if len(self.reponses) > 1 else self.reponses[0]
        if isinstance(reponse, BaseException):
            raise reponse
        return reponse


@pytest.fixture(autouse=True)
def memoire_factice(monkeypatch):
    monkeypatch.setattr(memoire_gpu, "faire_place", lambda *a, **k: {"apres_mo": 9000.0, "suffisant": True})
    monkeypatch.setenv("AURORA_DISABLE_PROMPT_LLM", "1")


def _ecrire_preuve(nom: str, contenu: dict) -> None:
    if os.environ.get("AURORA_ECRIRE_PREUVES") == "1":
        PREUVES.mkdir(parents=True, exist_ok=True)
        (PREUVES / nom).write_text(json.dumps(contenu, ensure_ascii=False, indent=2), encoding="utf-8")


# ── 1. L'ancienne voie reste atteignable et reproduit le défaut (d) du banc ─────────────────────────────────────
def test_style_anime_demande_sans_lecture_ne_recoit_ni_peau_reelle_ni_photographie():
    """Cause (d) du banc : « physically based studio photography » + « detailed realistic skin » ajoutés à un style
    cel_2d. L'écrivain a LAISSÉ ce défaut (compte rendu, limites) dans la voie sans lecture ; or `style_demande` dit
    le style à cette voie aussi. Un appelant qui passe le style mais pas la lecture (copie du dict, tunnel, CLI)
    reçoit le prompt incohérent d'origine."""
    prompt = pipeline.enhance_flux_prompt(
        "une escrimeuse aux longs cheveux argentes et à la cape rouge", motion_prompt="salue", corps_articule=True,
        style_demande=dict(STYLE_ANIME))
    _ecrire_preuve("voie_sans_lecture_style_anime.json", {"prompt": prompt, "motifs": PHOTOGRAPHIE.findall(prompt)})
    assert PHOTOGRAPHIE.search(prompt) is None, PHOTOGRAPHIE.findall(prompt)


def _appels_de(nom_fonction: str, chemin: Path):
    arbre = ast.parse(chemin.read_text(encoding="utf-8"))
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Call) and getattr(noeud.func, "id", None) == nom_fonction:
            yield noeud


def test_chaque_appel_du_pipeline_a_enhance_flux_prompt_passe_la_lecture_ou_le_style():
    """« UN seul chemin cohérent » : tout site d'appel du pipeline doit dire le style demandé. Deux sites (la
    régénération de la référence refusée, la référence PCB) retombent sur l'ancienne voie photographique."""
    source = ROOT / "application" / "python-services" / "aurora_3d_pipeline.py"
    sans = []
    for appel in _appels_de("enhance_flux_prompt", source):
        mots = {k.arg for k in appel.keywords}
        if not ({"style_demande", "lecture"} & mots):
            sans.append(appel.lineno)
    _ecrire_preuve("sites_d_appel_sans_style.json", {"lignes": sans})
    assert sans == [], "appels sans style ni lecture, ligne(s) %s" % sans


# ── 2. Les noms et mots-clés ne sont pas tous sortis du moteur ──────────────────────────────────────────────────
def test_aucun_nom_de_personnage_ne_reste_dans_le_moteur():
    """Le chantier : « dictionnaire de personnages nommés codé en dur (kakashi, mikasa, frieren, killua…) » à retirer
    du moteur. Ils sont encore dans ANIME_UNIVERSE_AND_CHARACTER_PATTERNS (agi_core/prompt_intelligence.py)."""
    source = (ROOT / "agi_core" / "prompt_intelligence.py").read_text(encoding="utf-8").lower()
    restes = [n for n in ("kakashi", "mikasa", "frieren", "killua") if re.search(r"\b%s\b" % n, source)]
    _ecrire_preuve("noms_restants.json", {"noms": restes})
    assert restes == []


@pytest.mark.parametrize("demande", ["a power drill", "un pain aux raisins", "a titan crane", "un ace de pique"])
def test_un_objet_courant_n_est_pas_pris_pour_un_personnage_d_anime_sans_modele(demande):
    """Sans modèle de langage (panne), la table de noms (power, pain, titan, ace…) classe un objet courant en
    « anime_manga_character » : gabarit « Full-body 3D character reference … anime facial proportions » pour une
    perceuse. Même famille de défaut que l'escrimeuse : un gabarit contradictoire avec le sujet."""
    import agi_core.prompt_intelligence as intelligence

    decision = intelligence.analyze_and_direct_prompt(demande, target_module="3d", use_open_world=False)
    _ecrire_preuve("objet_pris_pour_personnage_%s.json" % re.sub(r"\W+", "_", demande),
                   {"demande": demande, "ontologie": decision.get("subject_ontology"),
                    "prompt": decision.get("directed_prompt_en")})
    assert decision.get("subject_ontology") != "anime_manga_character", decision.get("directed_prompt_en")[:120]


# ── 3. La description du modèle est mal validée ─────────────────────────────────────────────────────────────────
def test_une_description_qui_invente_verre_et_gravure_est_refusee_ou_signalee():
    """Chantier (2) : « jamais de verre ou de gravure si la demande n'en parle pas ». La validation ne contrôle que
    la longueur, la négation d'un être et la photographie : un modèle qui hallucine une matière passe en source=llm,
    contradictions=[]."""
    faux = FauxModele('{"sujet_en": "a female fencer made of clear crystal glass with engraved calligraphy on '
                      'her cape", "pose_en": ""}')
    lect = escrimeuse()
    prompt = pipeline.enhance_flux_prompt(lect["sujet"], motion_prompt=lect["mouvement"], corps_articule=True,
                                          style_demande=lect["style"], lecture=lect, interroger_modele=faux)
    audit = lect["prompt_reference"]
    _ecrire_preuve("description_inventee.json", {"prompt": prompt, "source": audit["description"]["source"],
                                                 "contradictions": audit["contradictions"]})
    assert (MATIERE_IMPOSEE.search(prompt) is None or audit["contradictions"]
            or audit["description"]["source"] != "llm"), "matière inventée acceptée sans un mot dans l'audit"


def test_une_description_non_textuelle_n_est_pas_stringifiee_dans_le_prompt():
    faux = FauxModele('{"sujet_en": ["a female fencer", "a red cape"], "pose_en": ""}')
    lect = escrimeuse()
    prompt = pipeline.enhance_flux_prompt(lect["sujet"], motion_prompt=lect["mouvement"], corps_articule=True,
                                          style_demande=lect["style"], lecture=lect, interroger_modele=faux)
    assert "[" not in prompt and "'" not in prompt.split(".")[0], prompt[:120]


def test_la_memoire_des_descriptions_ne_contourne_pas_la_validation_de_la_cible(monkeypatch):
    """`_MEMO_DESCRIPTIONS` est indexée par (modèle, consigne, message) sans la cible de style : une description
    validée pour un rendu photo (mots de photographie permis) est resservie telle quelle à un rendu cel_2d."""
    appels = []

    def brut(systeme, message, modele):
        appels.append(modele)
        return '{"sujet_en": "a photorealistic female fencer with realistic skin pores", "pose_en": ""}'

    import llm_disponible
    monkeypatch.setattr(fidele, "_interroger_ollama", brut)
    monkeypatch.setattr(llm_disponible, "resoudre_modele", lambda souhaite, role="texte", bavard=True: souhaite)
    monkeypatch.setattr(llm_disponible, "modeles_installes", lambda force=False: [])
    monkeypatch.setattr(fidele, "_MEMO_DESCRIPTIONS", {})
    lect = escrimeuse()
    premier = fidele.decrire_sujet(lect, pose_voulue=False, cible="photo")
    assert premier["ok"] is True
    second = fidele.decrire_sujet(lect, pose_voulue=False, cible="cel_2d")
    _ecrire_preuve("memo_ignore_la_cible.json", {"premier": premier, "second": second})
    assert not (second["ok"] and PHOTOGRAPHIE.search(second["sujet_en"])), second


# ── 4. Dérivation du mouvement ─────────────────────────────────────────────────────────────────────────────────
def test_le_detecteur_de_mots_ne_contredit_pas_une_lecture_sans_mouvement():
    """La lecture (modèle de langage, contrat v2) dit mouvement = « » pour « un volant de voiture ». Le détecteur
    par expressions régulières (mesh_acceptance_gate.motion_requested) y lit un verbe de vol (« volant ») et le
    mouvement est dérivé de toute la demande : un volant de voiture part au moteur d'animation. Le contrat est
    l'autorité quand il est lu."""
    from mesh_acceptance_gate import motion_requested

    assert motion_requested("un volant de voiture") is True          # la mesure du détecteur, reproductible
    lect = lecture("un volant de voiture", "un volant de voiture", "a car steering wheel")
    derive = pipeline.mouvement_a_deriver("auto", None, lect, "un volant de voiture")
    _ecrire_preuve("volant_de_voiture.json", derive)
    assert derive["derive"] is False and derive["motion_prompt"] is None, derive


def test_animation_activee_sans_mouvement_derive_le_dit():
    """Animation « on » mais rien à animer (lecture sans mouvement, détecteur muet) : aucun mouvement n'est dérivé,
    la référence a pourtant été posée en repos de rig, et l'audit ne dit rien. Un étage qui ne peut pas conclure le
    DIT (règle du projet)."""
    lect = lecture("un homme", "un homme", "a man", corps=True)
    derive = pipeline.mouvement_a_deriver("on", None, lect, "un homme", mouvement_demande=lambda t: False)
    assert derive["derive"] is False
    assert derive["audit"] is not None, "animation activée, aucune animation dérivée, et aucune trace"


# ── 4 bis. Validation de la description : faux refus et faux accords ─────────────────────────────────────────────
def _decrire(lect, reponse, **kw):
    faux = FauxModele(reponse)
    prompt = pipeline.enhance_flux_prompt(lect["sujet"], motion_prompt=kw.pop("motion", None),
                                          corps_articule=lect["corps_articule"], style_demande=lect["style"],
                                          lecture=lect, interroger_modele=faux, **kw)
    return prompt, lect["prompt_reference"], faux


def test_un_sujet_qui_est_un_photographe_n_est_pas_refuse_en_style_dessine():
    """Le garde « aucun mot de photographie » (`photo\\w*`) est appliqué à la réponse SANS exemption du fondement du
    contrat (contrairement aux matières) : « un photographe » en style anime est refusé deux fois, le contrat seul
    prend le relais, et l'audit déclare le prompt « incohérent » à cause d'un mot que l'utilisateur a écrit."""
    lect = lecture("un photographe, style anime", "un photographe", "a photographer", corps=True,
                   style=dict(STYLE_ANIME))
    prompt, audit, faux = _decrire(lect, '{"sujet_en": "a photographer holding a camera", "pose_en": ""}')
    _ecrire_preuve("photographe_anime.json", {"source": audit["description"]["source"],
                                              "motif": audit["description"].get("motif"),
                                              "contradictions": audit["contradictions"], "appels": len(faux.appels)})
    assert audit["description"]["source"] == "llm", audit["description"]
    # CONTESTÉ par l'écrivain (21/11/2026, 2e passe) : l'assertion d'origine était `contradictions == []`. Depuis la
    # loi générale « la description n'ajoute rien que la demande ne dise » (exigée par
    # test_une_matiere_inventee_hors_de_la_liste_fermee…), « holding a camera » est un ajout réel — la demande dit
    # « un photographe », ni appareil ni geste — et il est DIT. Ce que ce test prouve est gardé : aucune règle de
    # photographie n'est opposée au mot que l'utilisateur a écrit.
    assert not [c for c in audit["contradictions"] if "photographie" in c], audit["contradictions"]


@pytest.mark.parametrize("demande, sujet_en, reponse", [
    ("un verre a pied", "a stemmed goblet", "a stemmed glass"),
    ("un homme avec des lunettes rondes", "a man with round spectacles", "a man wearing round glasses"),
    ("une chaise en bois", "a chair", "a wooden chair"),
])
def test_un_mot_de_la_demande_traduit_fidelement_n_est_pas_une_matiere_inventee(demande, sujet_en, reponse):
    """Le fondement ne contient que la demande française et le contrat anglais : « verre », « lunettes », « bois »
    ne fondent ni `glass`, ni `wooden`. La description fidèle de l'utilisateur est refusée comme « matière que la
    demande ne nomme pas » alors que la demande la nomme (en français) : le modèle est puni d'avoir traduit."""
    lect = lecture(demande, demande, sujet_en, corps="homme" in demande)
    prompt, audit, _faux = _decrire(lect, '{"sujet_en": "%s", "pose_en": ""}' % reponse)
    _ecrire_preuve("matiere_traduite_%s.json" % re.sub(r"\W+", "_", demande),
                   {"source": audit["description"]["source"], "motif": audit["description"].get("motif")})
    assert audit["description"]["source"] == "llm", audit["description"].get("motif")


@pytest.mark.parametrize("style", [
    {"texte": "en aquarelle", "cible": "autre", "construction": None, "justification": ""},
    {"texte": "style Tim Burton", "cible": None, "construction": None, "justification": ""},
])
def test_un_style_dessine_hors_cel_et_cgi_refuse_aussi_les_mots_de_photographie(style):
    """`CIBLES_NON_PHOTOGRAPHIQUES` = {cel_2d, cgi_3d} : une aquarelle (cible « autre ») ou un style libre (cible
    nulle, mots exacts) accepte une description « photorealistic fox … photographed » avec `contradictions = []`.
    Le chantier : « jamais de mots de photographie réaliste dans un style dessiné »."""
    lect = lecture("un renard " + style["texte"], "un renard", "a fox", style=style)
    prompt, audit, _faux = _decrire(lect, '{"sujet_en": "a photorealistic fox, photographed", "pose_en": ""}')
    _ecrire_preuve("style_libre_%s.json" % (style["cible"] or "nul"),
                   {"source": audit["description"]["source"], "prompt": prompt[:160],
                    "contradictions": audit["contradictions"]})
    assert PHOTOGRAPHIE.search(prompt.split(".")[0]) is None or audit["description"]["source"] != "llm", prompt[:120]


# ── 4 ter. Pose et cadrage ──────────────────────────────────────────────────────────────────────────────────────
def test_un_buste_ne_demande_pas_des_membres_lisibles():
    """La pose « naturelle » dit « the limbs readable and clearly separated from the body » même quand le cadrage
    lu est un buste « sans inventer de jambes » : consigne contradictoire envoyée au générateur d'image."""
    lect = lecture("le buste d'un vieux marin", "le buste d'un vieux marin", "the bust of an old sailor", corps=True)
    lect["sujets"][0]["cadrage"] = "buste"
    prompt, audit, _faux = _decrire(lect, '{"sujet_en": "the bust of an old sailor", "pose_en": ""}')
    _ecrire_preuve("buste_membres.json", {"prompt": prompt[:260]})
    assert "bust framing" in prompt.lower() and "limbs" not in prompt.lower(), prompt[:260]


def test_une_action_statique_ne_se_combine_pas_avec_un_gros_plan_de_la_tete():
    """Référence photo recadrée sur la tête (`framing_type = head_closeup`) + action statique « brandit son glaive » :
    la branche « action » ne regarde pas le cadrage (contrairement au repos de rig) et le prompt demande à la fois
    « every object … fully visible, the limbs readable » et « close-up framing of the head and shoulders »."""
    lect = lecture("Asterix qui brandit son glaive", "Asterix", "Asterix", mouvement="brandit son glaive", corps=True)
    prompt, audit, _faux = _decrire(lect, '{"sujet_en": "Asterix", "pose_en": "brandishing his gladius overhead"}',
                                    framing_type="head_closeup")
    _ecrire_preuve("action_gros_plan.json", {"prompt": prompt[:420], "pose": audit["pose"]})
    assert not ("close-up framing" in prompt.lower() and "limbs readable" in prompt.lower()), prompt[:420]


# ── 4 quater. Appels au modèle hors de la description : reprise et panne dite ───────────────────────────────────
def _panne_de_memoire():
    return urllib.error.HTTPError("http://127.0.0.1:11434/api/generate", 500, "x", {},
                                  io.BytesIO(b'{"error":"CUDA error: out of memory"}'))


@pytest.mark.parametrize("appel", ["_identifier_via_llm", "_confirm_named_via_llm"])
def test_la_lecture_d_identite_passe_par_la_reprise_et_dit_sa_panne(appel, monkeypatch, capsys):
    """Chantier (2) : « tout appel passe par memoire_gpu.avec_reprise ; une panne est DITE ». Les deux appels du
    modèle de faithful_scene_prompt (identité d'un nom propre) sont des `urlopen` nus dans un `except Exception:
    return None` : un manque de mémoire se lit « personne n'est nommé », sans reprise et sans un mot."""
    liberations = []
    monkeypatch.setattr(memoire_gpu, "faire_place", lambda *a, **k: liberations.append(k) or {"apres_mo": 9000.0})
    monkeypatch.setattr(fidele, "_MEMO_IDENTITE", {})

    def refuse(*a, **k):
        raise _panne_de_memoire()

    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    resultat = getattr(fidele, appel)("Asterix qui brandit son glaive" if appel == "_identifier_via_llm" else "Asterix")
    dit = capsys.readouterr().out
    _ecrire_preuve("identite_%s.json" % appel, {"resultat": resultat, "reprises": len(liberations), "dit": dit})
    assert resultat is None
    assert len(liberations) >= 1, "aucune reprise après libération de la mémoire"
    assert "out of memory" in dit or "mémoire" in dit, "la panne n'est écrite nulle part"


# ── 4 quinquies. Noms et mots-clés restés dans le moteur (les propres fichiers de l'écrivain) ────────────────────
def test_la_regle_des_noms_propres_ne_contient_aucune_franchise():
    """`_FICTION_CONTEXT_RE` (faithful_scene_prompt) liste « pokemon | zelda | final fantasy | star wars | marvel ».
    Une liste de franchises décide `basis = fiction_context` : c'est la table de noms que le chantier retirait."""
    for mot in ("pokemon", "zelda", "star wars", "marvel", "final fantasy"):
        assert fidele._FICTION_CONTEXT_RE.search("un %s" % mot) is None, mot


@pytest.mark.parametrize("demande", [
    "Zig et Sharko en version realiste photographique", "un pokemon en vrai humain photorealiste",
    "Naruto en vrai humain photorealiste"])
def test_le_style_ne_se_deduit_pas_d_un_nom_de_personnage(demande):
    """`STYLE_PROFILES[...]["triggers"]` (universal_style_engine, fichier de l'écrivain) reconnaît « zig et sharko »,
    « oggy », « simpsons », « naruto », « pokemon »… : le classeur rend « cartoon_2d_flat » / « anime_cel » pour un
    personnage dont la demande exige le rendu réaliste. Règle du 15/11/2026 : le style vient de la demande, jamais
    du sujet."""
    import universal_style_engine as styles

    style = styles.classify_style(demande)["style_id"]
    _ecrire_preuve("style_par_nom_%s.json" % re.sub(r"\W+", "_", demande), {"demande": demande, "style_id": style})
    assert style not in ("cartoon_2d_flat", "anime_cel"), style


@pytest.mark.parametrize("demande, trace", [
    ("un moine zen en mode ermite", "Toad Sage Mode"),
    ("Goku en super saiyan blue", "golden-yellow"),
])
def test_une_transformation_nommee_n_est_pas_ecrite_de_memoire(demande, trace):
    """`CANONICAL_TRANSFORMATION_LORE` (agi_core/prompt_intelligence.py) : « mode ermite » = « Toad Sage Mode with
    horizontal toad pupils » pour un moine zen, et « super saiyan blue » déclenche aussi la règle « super saiyan »
    (cheveux bleu-cyan ET jaune doré dans le même prompt). Apparence écrite de mémoire pour des noms : interdite."""
    import agi_core.prompt_intelligence as intelligence

    decision = intelligence.analyze_and_direct_prompt(demande, target_module="3d", use_open_world=False)
    texte = decision.get("directed_prompt_en") or ""
    _ecrire_preuve("lore_%s.json" % re.sub(r"\W+", "_", demande), {"prompt": texte})
    assert trace not in texte, texte[:300]


def test_une_negation_n_ajoute_pas_une_chevelure_a_un_robot():
    """`NEGATIVE_CLAUSE_RULES` réécrit « sans chapeau » en « bareheaded with full hair and head clearly visible »
    pour n'importe quel sujet : un robot reçoit une chevelure. Règle par mot-clé, sans lecture du sujet."""
    import agi_core.prompt_intelligence as intelligence

    texte = intelligence.analyze_and_direct_prompt("un robot en bois sans chapeau", target_module="3d",
                                                   use_open_world=False).get("directed_prompt_en") or ""
    _ecrire_preuve("robot_sans_chapeau.json", {"prompt": texte})
    assert "hair" not in texte.lower(), texte[:300]


# ── 4 sexies. Animation désactivée : la référence et le mouvement disent la même chose ──────────────────────────
def test_animation_desactivee_avec_mouvement_explicite_reference_et_bake_concordent():
    """`mouvement_a_deriver("off", "salue", …)` GARDE le mouvement explicite (il sera animé), mais
    `reference_selon_animation(…, "off", "salue")` rend `mouvement_reference = None` : la référence sculpte alors
    l'ACTION (pas de repos de rig) pendant que le rig l'anime. Soit aucune animation, soit une référence au repos."""
    lect = lecture("Asterix qui brandit son glaive", "Asterix", "Asterix", mouvement="brandit son glaive", corps=True)
    reference = pipeline.reference_selon_animation(lect, "Asterix qui brandit son glaive", "off", "salue")
    derive = pipeline.mouvement_a_deriver("off", "salue", lect, "Asterix qui brandit son glaive")
    _ecrire_preuve("off_mouvement_explicite.json", {"reference": reference["mouvement_reference"],
                                                    "bake": derive["motion_prompt"]})
    assert bool(reference["mouvement_reference"]) == bool(derive["motion_prompt"]), (reference, derive)


# ── 5. Bornes : ce que l'écrivain a bien réglé (doivent passer) ─────────────────────────────────────────────────
def test_borne_voie_du_contrat_escrimeuse_sans_defaut_du_banc():
    faux = FauxModele('{"sujet_en": "a female fencer with long silver hair and a red cape", "pose_en": ""}')
    lect = escrimeuse()
    prompt = pipeline.enhance_flux_prompt(lect["sujet"], motion_prompt=lect["mouvement"], corps_articule=True,
                                          style_demande=lect["style"], lecture=lect, interroger_modele=faux)
    assert MATIERE_IMPOSEE.search(prompt) is None and PHOTOGRAPHIE.search(prompt) is None
    assert not re.search(r"\bno (person|human|body)\b", prompt, re.I)


def test_borne_panne_complete_ne_retombe_pas_sur_le_gabarit_de_verre():
    panne = urllib.error.HTTPError("http://127.0.0.1:11434/api/chat", 500, "x", {},
                                   io.BytesIO(b'{"error":"CUDA error: out of memory"}'))
    lect = escrimeuse()
    prompt = pipeline.enhance_flux_prompt(lect["sujet"], motion_prompt=lect["mouvement"], corps_articule=True,
                                          style_demande=lect["style"], lecture=lect,
                                          interroger_modele=FauxModele(panne))
    assert MATIERE_IMPOSEE.search(prompt) is None and lect["prompt_reference"]["description"]["source"] == "contrat_seul"


# ── 6. Deuxième passe (21/11/2026, soir) : ce qui reste après les corrections de l'écrivain ──────────────────────
def test_les_exemplaires_du_contrat_ne_sont_pas_perdus_quand_le_modele_est_en_panne():
    """`exemplaires` est un champ du contrat (« trois chaises » = 3 objets distincts, lecture_demande.py). La
    composition minimale (modèle indisponible) ne lit que `sujet_en` : « a wooden chair » pour trois chaises ; et la
    consigne envoyée au modèle ne porte pas non plus le nombre. L'ancienne voie, elle, rendait obligatoire le
    nombre d'éléments demandés."""
    lect = lecture("trois chaises en bois", "une chaise en bois", "a wooden chair")
    lect["exemplaires"] = 3
    panne = urllib.error.HTTPError("http://127.0.0.1:11434/api/chat", 500, "x", {},
                                   io.BytesIO(b'{"error":"CUDA error: out of memory"}'))
    prompt = pipeline.enhance_flux_prompt(lect["sujet"], lecture=lect, style_demande=lect["style"],
                                          interroger_modele=FauxModele(panne))
    _ecrire_preuve("exemplaires_perdus.json", {"prompt": prompt[:200], "exemplaires": lect["exemplaires"]})
    assert re.search(r"\b(3|three)\b", prompt.split(".")[0] + prompt.split(".")[1], re.I), prompt[:200]
    faux = FauxModele('{"sujet_en": "three wooden chairs", "pose_en": ""}')
    lect2 = lecture("trois chaises en bois", "une chaise en bois", "a wooden chair")
    lect2["exemplaires"] = 3
    pipeline.enhance_flux_prompt(lect2["sujet"], lecture=lect2, style_demande=lect2["style"], interroger_modele=faux)
    assert re.search(r"\b3\b|exemplaires|three|trois", faux.appels[0]["message"], re.I), faux.appels[0]["message"]


@pytest.mark.parametrize("reponse", [
    "a female fencer sculpted from solid ice with a holographic cape",
    "a female fencer in diamond armour with a mirror-polished body",
    "a female fencer made of jade, her cape of liquid gold",
])
def test_une_matiere_inventee_hors_de_la_liste_fermee_n_est_pas_acceptee_en_silence(reponse):
    """Le garde des matières est une liste fermée de racines (`_RACINES_DE_MATIERE`) : verre, cristal, gravure y sont,
    pas glace, diamant, miroir, hologramme, jade, or liquide. La loi du chantier (« jamais de verre ou de gravure si la
    demande n'en parle pas ») est une loi sur toute matière inventée ; le défaut du banc revient par n'importe quel
    autre mot : source=llm, contradictions=[] et aucune matière non fondée dite."""
    lect = lecture("une escrimeuse aux cheveux argentes, style anime", "une escrimeuse aux cheveux argentes",
                   "a female fencer with silver hair", corps=True, style=dict(STYLE_ANIME))
    prompt, audit, _faux = _decrire(lect, '{"sujet_en": "%s", "pose_en": ""}' % reponse)
    assert audit["description"]["source"] != "contrat_seul" or "dépasse" not in audit["description"]["motif"], audit
    _ecrire_preuve("matiere_hors_liste_%s.json" % re.sub(r"\W+", "_", reponse)[:30],
                   {"source": audit["description"]["source"], "contradictions": audit["contradictions"],
                    "non_fondees": audit["description"].get("matieres_non_fondees")})
    assert (audit["description"]["source"] != "llm" or audit["contradictions"]
            or audit["description"].get("matieres_non_fondees")), "matière inventée acceptée sans un mot dans l'audit"


def test_un_style_dessine_dans_la_description_d_un_rendu_photographique_est_une_contradiction():
    """Aucun style demandé = photographie. Une description qui dit « anime-style, cel-shaded » est acceptée telle
    quelle : le prompt porte alors « cel-shaded » ET « as if photographed ». Le chantier : « aucune contradiction »
    entre la clause de médium et le sujet. Le garde ne connaît que le sens photographie → dessiné, pas l'inverse."""
    lect = lecture("une escrimeuse aux cheveux argentes", "une escrimeuse aux cheveux argentes",
                   "a female fencer with silver hair", corps=True)
    prompt, audit, _faux = _decrire(lect, '{"sujet_en": "an anime-style cel-shaded female fencer with silver hair", '
                                          '"pose_en": ""}')
    _ecrire_preuve("dessin_dans_photo.json", {"prompt": prompt[:200], "source": audit["description"]["source"],
                                              "contradictions": audit["contradictions"]})
    assert (audit["description"]["source"] != "llm" or audit["contradictions"]), prompt[:200]


def test_une_description_qui_joue_l_action_ne_se_combine_pas_avec_la_pose_de_repos():
    """Animation appliquée : la pose est « at rest … no action » (le rig porte l'action). La consigne dit au modèle de
    ne décrire aucune action, mais rien ne le vérifie : « saluting with her sword raised high » passe en source=llm,
    contradictions=[] et le prompt dit à la fois « saluting » et « no action »."""
    lect = lecture("une escrimeuse, style anime, qui salue", "une escrimeuse", "a female fencer", mouvement="salue",
                   corps=True, style=dict(STYLE_ANIME))
    lect["sujets"][0]["mouvement_en"] = "a person salutes"
    prompt, audit, _faux = _decrire(
        lect, '{"sujet_en": "a female fencer saluting with her sword raised high", "pose_en": ""}', motion="salue")
    _ecrire_preuve("action_dans_la_description.json", {"prompt": prompt[:260], "pose": audit["pose"],
                                                       "contradictions": audit["contradictions"]})
    assert audit["pose"] == "repos_de_rig"
    assert (audit["description"]["source"] != "llm" or audit["contradictions"]), prompt[:260]


def test_le_mouvement_derive_ne_porte_pas_l_apparence_du_sujet():
    """Animation activée : `mouvement_a_deriver` rend la demande ENTIÈRE (« … cheveux argentés et cape rouge, style
    anime, qui salue … ») alors que le contrat sépare `mouvement`. Au banc cette phrase a donné 0 piste corps et une
    piste tissu (le mot « cape ») : la même phrase mélange apparence, style et geste. `reference_selon_animation`,
    elle, ne garde que le mouvement lu ; les deux étages doivent dire la même chose."""
    lect = escrimeuse()
    derive = pipeline.mouvement_a_deriver("on", None, lect, DEMANDE_ESCRIMEUSE)
    _ecrire_preuve("mouvement_derive.json", derive)
    texte = (derive["motion_prompt"] or "").lower()
    assert derive["derive"] is True and "salue" in texte
    assert "cape" not in texte and "cheveux" not in texte and "anime" not in texte, derive["motion_prompt"]


@pytest.mark.parametrize("demande, intrus", [
    ("une escrimeuse aux longs cheveux argentes, style anime, qui salue puis se met en garde", "salue"),
    ("un dragon en style low-poly, il crache du feu", "crache"),
    ("un renard style aquarelle qui court dans la neige", "court"),
])
def test_le_classeur_de_style_ne_prend_pas_le_mouvement_pour_du_style(demande, intrus):
    """`synthesize_dynamic_style_profile` capte « style X » jusqu'à 45 caractères, virgules comprises : le geste suit
    le style dans la phrase et finit dans les garde-fous (« authentic anime, qui salue puis se met en garde artistic
    and material style ») et dans l'identifiant du style (« dynamic_custom_low_poly_il_crache_du_fe »). La référence
    est posée au repos pendant que son style dit l'action."""
    import universal_style_engine as styles

    profil = styles.classify_style(demande)
    texte = " ".join(str(profil.get(k) or "") for k in ("style_id", "2d_positive_guardrails", "label", "name")).lower()
    _ecrire_preuve("style_capte_le_mouvement_%s.json" % intrus, {"style_id": profil.get("style_id"),
                                                                 "garde_fous": profil.get("2d_positive_guardrails")})
    assert intrus not in texte and intrus not in profil["style_id"], profil["style_id"]


def _fonction(chemin: Path, nom: str):
    for noeud in ast.walk(ast.parse(chemin.read_text(encoding="utf-8"))):
        if isinstance(noeud, ast.FunctionDef) and noeud.name == nom:
            return noeud
    raise AssertionError(nom)


def test_enhance_flux_prompt_ne_porte_aucun_identifiant_de_produit():
    """Règle du projet : aucune règle par sujet. `enhance_flux_prompt` garde `is_hardware`, une expression régulière
    de références de cartes mères (x870e, x670, z890, b650…) : un modèle de produit décide du corps ou non du sujet.
    Et la voie sans lecture (lecture « indisponible » — le cas de la panne mémoire) porte aussi `_creature_re`,
    `_animal_re`, des listes de métiers et d'espèces qui décident du corps d'après les mots du sujet."""
    source = ROOT / "application" / "python-services" / "aurora_3d_pipeline.py"
    texte = ast.get_source_segment(source.read_text(encoding="utf-8"), _fonction(source, "enhance_flux_prompt"))
    trouves = sorted(set(re.findall(r"x870e|x670e?|z890|z790|b850|b650|carte\\s\+m", texte, re.I)))
    _ecrire_preuve("identifiants_de_produit.json", {"trouves": trouves,
                                                    "listes_de_mots": [n for n in ("_creature_re", "_animal_re")
                                                                       if n in texte]})
    assert trouves == [], trouves


def test_le_second_appel_du_directeur_n_interroge_plus_le_modele_quand_la_demande_est_lue():
    """Banc du 21/11 : le second 500 « CUDA out of memory » vient d'un deuxième `analyze_and_direct_prompt` du
    pipeline (référence web vérifiée, débruitage), qui relance le 27B alors que la lecture et la composition n'en ont
    plus besoin. Le seul autre appel du pipeline (use_llm=False, use_open_world=True) montre que la voie existe."""
    source = ROOT / "application" / "python-services" / "aurora_3d_pipeline.py"
    arbre = ast.parse(source.read_text(encoding="utf-8"))
    sans_regle = []
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Call) and getattr(noeud.func, "id", None) == "analyze_and_direct_prompt":
            mots = {k.arg: k.value for k in noeud.keywords}
            if "use_llm" not in mots:
                sans_regle.append(noeud.lineno)
    # le seul site légitime sans use_llm est celui de la voie sans lecture, dans enhance_flux_prompt
    interne = _fonction(source, "enhance_flux_prompt")
    hors = [n for n in sans_regle if not (interne.lineno <= n <= interne.end_lineno)]
    _ecrire_preuve("second_appel_directeur.json", {"lignes": hors})
    assert hors == [], "appel(s) du directeur cognitif sans use_llm, ligne(s) %s" % hors


def test_l_audit_de_composition_est_ecrit_avec_l_etape_flux_prompt_enhanced():
    """L'audit « prompt_reference » n'est ajouté qu'au bloc Stage 4 (après la reconstruction). Un run qui s'arrête
    avant — l'échec mémoire du banc — n'a aucune trace de la composition ni de la panne du modèle. L'étape
    `flux_prompt_enhanced`, écrite juste après la composition, ne la porte pas."""
    source = ROOT / "application" / "python-services" / "aurora_3d_pipeline.py"
    texte = source.read_text(encoding="utf-8")
    debut = texte.index('"stage": "flux_prompt_enhanced"')
    voisinage = texte[debut - 200: debut + 900]
    _ecrire_preuve("flux_prompt_enhanced_sans_composition.json", {"extrait": voisinage[:600]})
    assert "prompt_reference" in voisinage, "la composition n'est pas rapportée avec l'étape qui la produit"


# ── 7. Troisième passe (22/11/2026) : ce qui reste après la deuxième série de corrections ─────────────────────────
def _lecture_mouvement_par_sujet():
    """Un contrat dont le mouvement est porté par le sujet (`sujets[0].mouvement`, contrat v2) et dont le champ de
    tête `mouvement` est vide : lecture_demande._valider ne vérifie aucune cohérence entre les deux (le champ de tête
    est seulement « une chaîne »), et le modèle de lecture peut très bien ne remplir que l'un des deux."""
    lect = lecture("Asterix qui brandit son glaive", "Asterix", "Asterix", mouvement="", corps=True)
    lect["sujets"][0].update({"nom": "Asterix", "nomme": True, "nature": "guerrier gaulois",
                              "nature_en": "Gaulish warrior", "mouvement": "brandit son glaive",
                              "mouvement_en": "a person brandishes a sword"})
    return lect


def test_un_mouvement_porte_par_le_sujet_seul_n_est_pas_perdu_en_livraison_statique():
    """Défaut : `composer_prompt_reference` ne lit que `lecture["mouvement"]` (champ de tête) pour décider de la pose
    d'action, alors que `_action_du_contrat` et `action_jouee` lisent déjà `sujets[].mouvement[_en]`. Le contrat v2
    place le mouvement PAR SUJET ; quand le champ de tête est vide, la livraison statique « Asterix qui brandit son
    glaive » ressort debout, sans glaive : le défaut du banc, par une autre porte."""
    lect = _lecture_mouvement_par_sujet()
    faux = FauxModele('{"sujet_en": "Asterix", "pose_en": "brandishing his gladius overhead in his right hand"}')
    prompt = pipeline.enhance_flux_prompt(lect["demande"], motion_prompt=None, corps_articule=True,
                                          style_demande=lect["style"], lecture=lect, interroger_modele=faux)
    _ecrire_preuve("mouvement_par_sujet_statique.json", {"prompt": prompt, "pose": lect["prompt_reference"]["pose"]})
    assert lect["prompt_reference"]["pose"] == "action", lect["prompt_reference"]["pose"]
    assert "gladius" in prompt


def test_un_mouvement_porte_par_le_sujet_seul_est_derive_quand_l_animation_est_activee():
    """Même cause, côté animation : `mouvement_a_deriver` lit `lecture["mouvement"]` seul. Animation activée, la
    référence est posée au repos (reference_selon_animation lit le même champ : « animation demandee ») et le
    résultat n'est PAS animé, avec l'audit « la demande ne décrit aucun mouvement » — faux, la demande en décrit un."""
    lect = _lecture_mouvement_par_sujet()
    derive = pipeline.mouvement_a_deriver("on", None, lect, lect["demande"])
    _ecrire_preuve("mouvement_par_sujet_derive.json", derive)
    assert derive["derive"] is True and "glaive" in (derive["motion_prompt"] or ""), derive


def test_la_requete_de_style_au_modele_passe_par_la_reprise_et_dit_sa_panne(monkeypatch, capsys):
    """Défaut : `universal_style_engine._query_local_llm_style_axes` (appelée par synthesize_dynamic_style_profile,
    donc par classify_style de l'étape style_classification, active par défaut) fait un `urlopen` nu dans
    `except Exception: pass ; return None`. C'est le motif exact du banc (500 « CUDA out of memory » avalé) : ni
    reprise (`memoire_gpu.avec_reprise`), ni mot dans la sortie. Le chantier exigeait « tout appel passe par
    memoire_gpu.avec_reprise et une panne est DITE »."""
    import urllib.request

    import universal_style_engine as moteur

    liberations = []
    monkeypatch.setattr(memoire_gpu, "faire_place",
                        lambda *a, **k: liberations.append(k) or {"apres_mo": 9000.0, "suffisant": True})
    monkeypatch.setenv("AURORA_STYLE_LLM_MODEL", "modele-de-test")
    monkeypatch.setenv("AURORA_STYLE_LLM_ENRICH", "1")

    def panne(*a, **k):
        raise urllib.error.HTTPError("http://127.0.0.1:11434/api/generate", 500, "Internal Server Error", {},
                                     io.BytesIO(b'{"error":"CUDA error: out of memory"}'))

    monkeypatch.setattr(urllib.request, "urlopen", panne)
    resultat = moteur._query_local_llm_style_axes("une theiere en verre soufflé irisé", force_for_novel_style=True)
    # « Dite » se lit sur les deux canaux : depuis le 28/11/2026, sans émetteur fourni par l'appelant, l'avancement
    # du moteur de styles part sur la sortie d'erreur (la sortie standard appartient à l'appelant : serveur JSON-RPC).
    _lu = capsys.readouterr()
    sortie = _lu.out + _lu.err
    _ecrire_preuve("requete_de_style_sans_reprise.json", {"resultat": resultat, "liberations": len(liberations),
                                                           "sortie": sortie[:300]})
    assert resultat is None
    assert len(liberations) >= 1, "la panne mémoire n'a pas été reprise (aucune libération de la carte)"
    assert "out of memory" in sortie or "mémoire" in sortie, "la panne n'est dite nulle part : %r" % sortie


@pytest.mark.parametrize("ajout, mot_cite", [("metal", "argentes"), ("glass", "cheveux")])
def test_une_citation_de_fondement_n_est_pas_un_mot_quelconque_de_la_demande(ajout, mot_cite):
    """Défaut : `ajouts_non_fondes` accepte une citation dès que le mot français cité figure LITTÉRALEMENT dans la
    demande ; elle ne vérifie pas que le mot anglais le traduit. Un modèle qui brode (« silver METAL hair » : la
    couleur d'argent devenue matière, la cause même du défaut du banc) se justifie en citant « argentes » et passe :
    l'audit est vide, `ajouts_non_fondes` absent, le prompt n'est pas déclaré incohérent. La garde ne protège donc
    que contre un modèle qui ne cite rien. Réponse connue : l'ajout d'une matière que la demande ne dit pas est
    signalé, quelle que soit la citation (un même mot de la demande ne peut pas fonder une matière sans rapport)."""
    lect = escrimeuse()
    reponse = ('{"sujet_en": "a female fencer with long silver %s hair and a red cape", "pose_en": "", '
               '"fondements": {"%s": "%s"}}' % (ajout, ajout, mot_cite))
    faux = FauxModele(reponse)
    pipeline.enhance_flux_prompt(lect["demande"], motion_prompt=lect["mouvement"], corps_articule=True,
                                 style_demande=lect["style"], lecture=lect, interroger_modele=faux)
    audit = lect["prompt_reference"]
    _ecrire_preuve("citation_quelconque_%s.json" % ajout, {"description": audit["description"],
                                                          "contradictions": audit["contradictions"],
                                                          "appels": len(faux.appels)})
    signale = ajout in (audit["description"].get("ajouts_non_fondes") or []) or any(
        ajout in c for c in audit["contradictions"])
    assert signale, "« %s » (cité par « %s ») est accepté en silence : %s" % (ajout, mot_cite, audit["description"])
