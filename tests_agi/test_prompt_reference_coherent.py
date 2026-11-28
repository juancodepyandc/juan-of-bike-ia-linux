"""Le prompt de l'image de référence est composé d'UN chemin cohérent, piloté par la lecture de la demande.

Banc du 21/11/2026 : « une escrimeuse aux longs cheveux argentés et à la cape rouge, style anime, qui salue puis se met
en garde », animation activée, a reçu un gabarit d'OBJET (« optical crystal/glass … engraved calligraphy … no person,
no human, no body »), une traduction mot à mot (« a escrimeuse aux longs silver-white hair »), « detailed realistic
skin » et « physically based studio photography » : la référence fut un mannequin de verre gravé. Cause : le modèle de
langage a répondu HTTP 500 « CUDA error: out of memory » et la panne était avalée. Et « Asterix qui brandit son
glaive », animation désactivée, a dérivé un mouvement quand même.

Réponses connues, aucun appel réseau : le modèle de langage est un faux injecté, la libération de mémoire est un faux.
"""
from __future__ import annotations

import io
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
import universal_style_engine as styles  # noqa: E402

# Vocabulaire du défaut du banc : matière optique et gravure imposées, négation d'un être, photographie et peau réelle.
MATIERE_IMPOSEE = re.compile(r"\b(glass|crystal|caustics?|engraved|calligraphy|bas-relief|refraction)\b", re.I)
NEGATION_D_UN_ETRE = re.compile(r"\bno (person|human|man|woman|hands|body)\b", re.I)
PHOTOGRAPHIE = re.compile(r"\b(photo\w*|realistic skin|skin pores|live-action)\b", re.I)


def lecture(demande, sujet, sujet_en, *, mouvement="", corps=False, style=None, sujets=None):
    """Un contrat de lecture tel que lecture_demande le rend (source « llm »)."""
    return {
        "schema": "aurora.lecture-demande.v2", "source": "llm", "demande": demande, "sujet": sujet,
        "sujet_en": sujet_en, "mouvement": mouvement, "exemplaires": 1, "corps_articule": corps,
        "conception": False, "sujets": sujets or [{"nom": None, "nomme": False, "nature": sujet, "nature_en": sujet_en,
                                                    "clause": demande, "mouvement": mouvement, "mouvement_en": "",
                                                    "cadrage": None, "modifications": None}],
        "style": style or {"texte": "", "cible": None, "construction": None, "justification": ""},
        "lieu": {"type": None, "justification": ""}, "usages": [],
    }


ESCRIMEUSE = lecture(
    "une escrimeuse aux longs cheveux argentes et a la cape rouge, style anime, qui salue puis se met en garde",
    "une escrimeuse aux longs cheveux argentes et à la cape rouge", "a female fencer with long silver hair and a red cape",
    mouvement="salue puis se met en garde", corps=True,
    style={"texte": "style anime", "cible": "cel_2d", "construction": None, "justification": "style anime"})

ASTERIX = lecture(
    "Asterix qui brandit son glaive", "Asterix", "Asterix", mouvement="brandit son glaive", corps=True,
    sujets=[{"nom": "Asterix", "nomme": True, "nature": "guerrier gaulois", "nature_en": "Gaulish warrior",
             "clause": "Asterix qui brandit son glaive", "mouvement": "brandit son glaive",
             "mouvement_en": "a person brandishes a sword", "cadrage": None, "modifications": None}])


class FauxModele:
    """Faux modèle de langage : rend les réponses prévues dans l'ordre et garde chaque appel."""

    def __init__(self, *reponses):
        self.reponses = list(reponses)
        self.appels = []

    def __call__(self, systeme, message, modele):
        self.appels.append({"systeme": systeme, "message": message, "modele": modele})
        reponse = self.reponses.pop(0) if len(self.reponses) > 1 else self.reponses[0]
        if isinstance(reponse, BaseException):
            raise reponse
        return reponse


def panne_memoire():
    return urllib.error.HTTPError("http://127.0.0.1:11434/api/chat", 500, "Internal Server Error", {},
                                  io.BytesIO(b'{"error":"CUDA error: out of memory"}'))


@pytest.fixture(autouse=True)
def memoire_factice(monkeypatch):
    """La reprise mémoire est vraie (memoire_gpu.avec_reprise) ; seule la libération, qui parle aux serveurs, est
    remplacée et comptée."""
    liberations = []

    def faire_place(*a, **k):
        liberations.append(k)
        return {"apres_mo": 9000.0, "suffisant": True}

    monkeypatch.setattr(memoire_gpu, "faire_place", faire_place)
    monkeypatch.setenv("AURORA_DISABLE_PROMPT_LLM", "1")
    return liberations


def composer(lect, faux, *, animation, objet_isole=False, cadrage=None):
    return pipeline.enhance_flux_prompt(
        lect["sujet"] if animation else lect["demande"], motion_prompt=lect["mouvement"] if animation else None,
        corps_articule=lect["corps_articule"], style_demande=lect["style"], lecture=lect, objet_isole=objet_isole,
        framing_type=cadrage, interroger_modele=faux)


def test_personnage_anime_anime_au_repos_dans_son_style_sans_verre_ni_photographie():
    faux = FauxModele('{"sujet_en": "a young female fencer with long silver hair and a red cape", "pose_en": ""}')
    lect = dict(ESCRIMEUSE)
    prompt = composer(lect, faux, animation=True)
    assert prompt.startswith("A young female fencer with long silver hair and a red cape.")
    assert "neutral rigging pose" in prompt                         # une animation sera appliquée : repos du rig
    assert styles.CLAUSE_DE_MEDIUM_PAR_CIBLE["cel_2d"].lower() in prompt.lower()     # médium du style DEMANDÉ
    assert "« style anime »" in prompt
    for motif in (MATIERE_IMPOSEE, NEGATION_D_UN_ETRE, PHOTOGRAPHIE):
        assert motif.search(prompt) is None, motif.search(prompt)
    assert "silver-white hair" not in prompt and "crimson red" not in prompt   # plus de table mot à mot
    # le modèle a reçu la demande et sa lecture, et ne devait pas écrire de pose (elle appartient au rig)
    assert "salue puis se met en garde" in faux.appels[0]["message"]
    assert "chaîne vide." in faux.appels[0]["systeme"]
    audit = lect["prompt_reference"]
    assert audit["description"]["source"] == "llm" and audit["pose"] == "repos_de_rig"
    assert audit["medium"] == {"cible": "cel_2d", "source": "cible"}
    # « young » : la demande ne le dit pas. Le mot est renvoyé au modèle (une correction, la règle nommée), puis,
    # maintenu sans citation de la demande, DIT dans l'audit — jamais accepté en silence.
    assert audit["description"]["ajouts_non_fondes"] == ["young"]
    assert len(faux.appels) == 2 and "young" in faux.appels[1]["message"]
    assert len(audit["contradictions"]) == 1 and "young" in audit["contradictions"][0]


def test_personnage_statique_sculpte_l_action_avec_l_objet_tenu():
    faux = FauxModele('{"sujet_en": "Asterix", "pose_en": "brandishing his gladius high above his head in his right hand"}')
    lect = dict(ASTERIX)
    prompt = composer(lect, faux, animation=False)
    assert prompt.startswith("Asterix. Captured in the middle of the requested action: brandishing his gladius")
    assert "every object the action involves is held and fully visible" in prompt
    assert "neutral rigging pose" not in prompt and "no action" not in prompt
    assert "the whole body visible from head to feet" in prompt.lower()
    # aucun mot de style dans la demande : rendu réaliste, jamais déduit du sujet (une BD)
    assert styles.CLAUSE_DE_MEDIUM_PAR_CIBLE["photo"].lower() in prompt.lower()
    assert "l'action demandée figée" in faux.appels[0]["systeme"]
    assert "brandit son glaive" in faux.appels[0]["message"]
    assert lect["prompt_reference"]["pose"] == "action"


def test_animation_desactivee_ne_derive_aucun_mouvement():
    vu = []
    off = pipeline.mouvement_a_deriver("off", None, ASTERIX, "Asterix qui brandit son glaive",
                                       mouvement_demande=lambda t: vu.append(t) or True)
    assert off["motion_prompt"] is None and off["derive"] is False and vu == []
    assert off["audit"]["stage"] == "motion_derive" and off["audit"]["action_dans_la_pose"] == "brandit son glaive"
    for animation in ("on", "auto"):
        on = pipeline.mouvement_a_deriver(animation, None, ASTERIX, "Asterix", mouvement_demande=lambda t: False)
        # le mouvement dérivé est le mouvement LU, jamais la demande entière (apparence et style mêlés au geste)
        assert on == {"motion_prompt": "brandit son glaive", "derive": True, "audit": None}
    # animation désactivée : même un mouvement passé explicitement n'est pas animé (la référence sculpte l'action),
    # et l'audit dit le mouvement écarté
    ecarte = pipeline.mouvement_a_deriver("off", "salue", ASTERIX, "Asterix")
    assert ecarte["motion_prompt"] is None and ecarte["audit"]["mouvement_explicite_ecarte"] == "salue"
    assert pipeline.mouvement_a_deriver("on", "salue", ASTERIX, "Asterix") == {"motion_prompt": "salue",
                                                                              "derive": False, "audit": None}
    immobile = lecture("une pomme", "une pomme", "an apple")
    assert pipeline.mouvement_a_deriver("auto", None, immobile, "une pomme", mouvement_demande=lambda t: False)["derive"] is False


def test_objet_en_verre_garde_sa_matiere_et_n_a_ni_corps_ni_repos():
    demande = "un verre a pied rempli de limonade avec des glacons et une rondelle de citron"
    lect = lecture(demande, demande, "a stemmed glass filled with lemonade, ice cubes and a lemon slice")
    faux = FauxModele('{"sujet_en": "a clear stemmed glass filled with yellow lemonade, ice cubes and a round lemon '
                      'slice", "pose_en": ""}')
    prompt = composer(lect, faux, animation=False)
    assert prompt.startswith("A clear stemmed glass filled with yellow lemonade")
    assert "the whole subject visible and centered" in prompt.lower()
    assert "rigging" not in prompt and "head to feet" not in prompt and "limbs" not in prompt
    assert styles.CLAUSE_DE_MEDIUM_PAR_CIBLE["photo"].lower() in prompt.lower()
    # la matière vient de la description de la demande, aucune autre partie n'en ajoute
    reste = prompt.split(".", 1)[1]
    assert MATIERE_IMPOSEE.search(reste) is None


def test_un_adjectif_de_couleur_n_est_pas_une_matiere():
    # « argentés » est une couleur de cheveux : le médium ne dépend que du style demandé, jamais du sujet
    assert styles.clause_de_medium({"texte": "", "cible": None}) == styles.clause_de_medium(None)
    assert styles.clause_de_medium(None)["cible"] == "photo"
    demande = "une escrimeuse aux longs cheveux argentes"
    lect = lecture(demande, demande, "a female fencer with long silver hair", corps=True)
    faux = FauxModele('{"sujet_en": "a female fencer with long silver hair", "pose_en": ""}')
    prompt = composer(lect, faux, animation=False)
    reste = prompt.replace("A female fencer with long silver hair", "")
    assert re.search(r"\b(silver|metal\w*|chrome|glass|crystal|engraved)\b", reste, re.I) is None
    assert NEGATION_D_UN_ETRE.search(prompt) is None
    # la consigne du modèle nomme la loi
    assert "« argenté » sur des cheveux dit leur teinte, jamais une matière" in faux.appels[0]["systeme"]


def test_panne_du_modele_reprise_puis_composition_minimale_dite(memoire_factice, capsys):
    faux = FauxModele(panne_memoire())
    lect = dict(ESCRIMEUSE)
    prompt = composer(lect, faux, animation=True)
    # chaque modèle (souhaité puis replis légers) a été repris une fois après libération de la mémoire
    modeles = [a["modele"] for a in faux.appels]
    essayes = list(dict.fromkeys(modeles))
    assert essayes[1:] == list(fidele.MODELES_LEGERS)
    assert all(modeles.count(m) == 2 for m in essayes)              # un appel, une libération, un nouvel essai
    assert len(memoire_factice) == len(essayes)
    audit = lect["prompt_reference"]["description"]
    assert audit["source"] == "contrat_seul" and "indisponible après reprise" in audit["motif"]
    assert any("out of memory" in p for p in audit["pannes"])
    assert "composition minimale tirée du contrat" in capsys.readouterr().out
    # la composition minimale est faite des seuls champs du contrat, et reste cohérente
    assert prompt.startswith("A female fencer with long silver hair and a red cape.")
    assert "neutral rigging pose" in prompt and styles.CLAUSE_DE_MEDIUM_PAR_CIBLE["cel_2d"].lower() in prompt.lower()
    for motif in (MATIERE_IMPOSEE, NEGATION_D_UN_ETRE, PHOTOGRAPHIE):
        assert motif.search(prompt) is None


def test_panne_pour_une_action_statique_garde_l_action_du_contrat():
    lect = dict(ASTERIX)
    prompt = composer(lect, FauxModele(panne_memoire()), animation=False)
    assert "a person brandishes a sword (« brandit son glaive »)" in prompt
    assert lect["prompt_reference"]["pose"] == "action"


def test_style_impose_par_la_demande_et_reponse_contradictoire_corrigee():
    demande = "un camion de pompiers en low-poly"
    lect = lecture(demande, "un camion de pompiers", "a fire truck",
                   style={"texte": "en low-poly", "cible": "autre", "construction": "facettes", "justification": ""})
    prompt = composer(lect, FauxModele('{"sujet_en": "a red fire truck with a ladder", "pose_en": ""}'), animation=False)
    assert "in the requested style « en low-poly »" in prompt
    assert styles.CLAUSE_DE_CONSTRUCTION["facettes"] in prompt
    assert "photorealistic" not in prompt and "head to feet" not in prompt
    # un être dessiné : une réponse qui parle de photographie est refusée, la règle nommée, puis corrigée
    faux = FauxModele('{"sujet_en": "a photorealistic female fencer with realistic skin pores", "pose_en": ""}',
                      '{"sujet_en": "a female fencer with long silver hair and a red cape", "pose_en": ""}')
    lect = dict(ESCRIMEUSE)
    prompt = composer(lect, faux, animation=True)
    assert len(faux.appels) == 2 and "aucun mot de photographie" in faux.appels[1]["message"]
    assert PHOTOGRAPHIE.search(prompt) is None and lect["prompt_reference"]["description"]["source"] == "llm"


def test_une_description_brodee_ou_une_negation_d_etre_est_refusee():
    longue = "a fencer " + "with ornate golden armour " * 20
    faux = FauxModele('{"sujet_en": "%s", "pose_en": ""}' % longue)
    lect = dict(ESCRIMEUSE)
    composer(lect, faux, animation=True)
    assert lect["prompt_reference"]["description"]["source"] == "contrat_seul"
    assert "dépasse" in lect["prompt_reference"]["description"]["motif"]
    assert fidele.contradictions_du_prompt("a mannequin, no person, no body", corps_articule=True, cible="photo")


def test_le_pipeline_retrouve_la_lecture_par_son_style_comme_au_run(monkeypatch):
    """Appel du run réel : `style_demande=_lecture.get("style")`, sans `lecture=` — la voie du contrat est prise."""
    lect = dict(ESCRIMEUSE, style=dict(ESCRIMEUSE["style"]))
    monkeypatch.setitem(pipeline._LECTURES_DEMANDE, "run_test_style", lect)
    faux = FauxModele('{"sujet_en": "a female fencer with long silver hair and a red cape", "pose_en": ""}')
    prompt = pipeline.enhance_flux_prompt(lect["sujet"], motion_prompt=lect["mouvement"], subject_kind="generic",
                                          corps_articule=True, style_demande=lect["style"], sujets_nommes=[],
                                          interroger_modele=faux)
    assert lect["prompt_reference"]["chemin"] == "contrat_de_lecture" and MATIERE_IMPOSEE.search(prompt) is None
    # un style égal mais d'une autre lecture n'est pas confondu : l'ancienne voie reste celle des anciens appelants
    assert pipeline._lecture_pour_reference(None, dict(lect["style"])) is None


def test_apercu_hors_ligne_suit_le_chemin_du_run():
    faux = FauxModele('{"sujet_en": "Asterix", "pose_en": "brandishing his gladius overhead in his right hand"}')
    statique = pipeline.dry_run_prompt_preview("Asterix qui brandit son glaive", subject_kind_hint="character",
                                               lecture=dict(ASTERIX), animation="off", interroger_modele=faux)
    assert statique["motion_prompt"] is None and statique["prompt_reference_montre"] == "Asterix qui brandit son glaive"
    assert "brandishing his gladius" in statique["flux_prompt"] and statique["composition"]["pose"] == "action"
    faux = FauxModele('{"sujet_en": "Asterix", "pose_en": ""}')
    anime = pipeline.dry_run_prompt_preview("Asterix qui brandit son glaive", subject_kind_hint="character",
                                            lecture=dict(ASTERIX), animation="on", interroger_modele=faux)
    assert anime["motion_prompt"] == "brandit son glaive" and anime["prompt_reference_montre"] == "Asterix"
    assert "neutral rigging pose" in anime["flux_prompt"] and anime["composition"]["pose"] == "repos_de_rig"


def test_objet_seul_d_une_scene_est_isole_sans_ambiance_sombre():
    lect = lecture("un mug", "un mug", "a mug")
    prompt = composer(lect, FauxModele('{"sujet_en": "a mug", "pose_en": ""}'), animation=False, objet_isole=True)
    assert "the background is never dark" in prompt and "no prop, furniture or light source" in prompt


def test_cadrage_buste_lu_dans_la_demande():
    lect = lecture("le buste d'un vieux marin", "le buste d'un vieux marin", "the bust of an old sailor", corps=True)
    lect["sujets"][0]["cadrage"] = "buste"
    prompt = composer(lect, FauxModele('{"sujet_en": "the bust of an old sailor", "pose_en": ""}'), animation=False)
    assert "bust framing from the head to the upper torso" in prompt.lower() and "head to feet" not in prompt


def test_directeur_en_panne_le_dit_et_son_gabarit_n_impose_plus_de_verre(monkeypatch, memoire_factice):
    import agi_core.prompt_intelligence as intelligence

    monkeypatch.delenv("AURORA_DISABLE_PROMPT_LLM", raising=False)
    monkeypatch.setattr(intelligence, "_select_available_ollama_model", lambda: ("modele-27b", False))
    monkeypatch.setattr(intelligence, "_COGNITIVE_PROMPT_CACHE_FILE", Path("/nonexistent/aurora/cache.json"))
    monkeypatch.setattr(intelligence, "_MEMORY_COGNITIVE_CACHE", {})
    monkeypatch.setattr(intelligence, "_free_comfy_before_ollama", lambda: None)

    def reponse(req, *a, **k):
        raise panne_memoire()

    monkeypatch.setattr(intelligence.urllib.request, "urlopen", reponse)
    decision = intelligence.analyze_and_direct_prompt("une escrimeuse aux longs cheveux argentes et à la cape rouge",
                                                      target_module="3d", use_open_world=False)
    assert decision["llm_used"] is False and "out of memory" in decision["llm_panne"]
    assert len(memoire_factice) == 1                                  # repris une fois après libération
    texte = decision["directed_prompt_en"]
    assert MATIERE_IMPOSEE.search(texte) is None and NEGATION_D_UN_ETRE.search(texte) is None
    assert "silver-white" not in decision["english_subject"]          # plus de traduction mot à mot


def test_tables_de_mots_cles_et_noms_archivees_hors_du_moteur():
    import agi_core.prompt_intelligence as intelligence

    for nom in ("FR_TO_EN_PHRASES", "FR_STOPWORD_CLEANUP", "CANONICAL_CHARACTER_LORE"):
        assert not hasattr(intelligence, nom), nom
    assert not hasattr(fidele, "_KNOWN_ICONS") and not hasattr(pipeline, "BRAND_VISUAL_CUES")
    archives = ROOT / "archives" / "moteur_prompt_reference_20261121"
    for fichier, origine in (("prompt_intelligence_tables_et_noms.py", "agi_core/prompt_intelligence.py"),
                             ("faithful_scene_prompt_noms_connus.py", "faithful_scene_prompt.py"),
                             ("aurora_3d_pipeline_reperes_de_marque.py", "aurora_3d_pipeline.py")):
        texte = (archives / fichier).read_text(encoding="utf-8")
        assert texte.startswith("# Archivé le 21/11/2026 depuis") and origine in texte.splitlines()[0]


def test_une_citation_remplace_un_mot_du_rendu_lu_mais_n_en_ajoute_jamais_un_second():
    """Loi de conservation des citations (22/11/2026) : « un verre à pied » lu « a stemmed goblet » et décrit « a
    stemmed glass » — glass REMPLACE goblet, la citation de « verre » fonde ; « silver metal hair » garde tout le rendu
    lu et AJOUTE metal : la citation de « argentes » ne fonde rien. Un mot de la demande que la lecture n'a pas rendu
    fonde librement ce qu'il cite."""
    verre = lecture("un verre a pied", "un verre a pied", "a stemmed goblet")
    assert fidele.ajouts_non_fondes("a stemmed glass", verre, {"glass": "verre"}) == []
    assert fidele.ajouts_non_fondes("a stemmed glass", verre, {"glass": "bouteille"}) == ["glass"]   # citation inventée
    assert fidele.ajouts_non_fondes("a stemmed glass goblet", verre, {"glass": "verre"}) == ["glass"]  # ajout, pas remplacement
    assert fidele.ajouts_non_fondes("a female fencer with long silver metal hair and a red cape", ESCRIMEUSE,
                                    {"metal": "argentes"}) == ["metal"]
    hors_lecture = lecture("une chaise en bois verni", "une chaise", "a chair")
    assert fidele.ajouts_non_fondes("a varnished chair", hors_lecture, {"varnished": "verni"}) == []


def test_le_mouvement_porte_par_les_sujets_est_lu_en_un_seul_endroit():
    sans_tete = lecture("Asterix qui brandit son glaive", "Asterix", "Asterix", corps=True,
                        sujets=[dict(ASTERIX["sujets"][0])])
    assert sans_tete["mouvement"] == "" and fidele.mouvement_du_contrat(sans_tete) == "brandit son glaive"
    assert fidele.mouvement_du_contrat(ESCRIMEUSE) == "salue puis se met en garde"
    assert fidele.mouvement_du_contrat(lecture("une pomme", "une pomme", "an apple")) == ""
    assert pipeline.reference_selon_animation(sans_tete, "Asterix qui brandit son glaive", "on")[
        "mouvement_reference"] == "brandit son glaive"


def test_la_panne_des_axes_de_style_est_dans_le_profil(monkeypatch, capsys):
    import urllib.request

    liberations = []
    monkeypatch.setattr(memoire_gpu, "faire_place", lambda *a, **k: liberations.append(1) or {"apres_mo": 9000.0})
    monkeypatch.setenv("AURORA_STYLE_LLM_MODEL", "modele-de-test")

    def panne(*a, **k):
        raise urllib.error.HTTPError("http://127.0.0.1:11434/api/generate", 500, "x", {},
                                     io.BytesIO(b'{"error":"CUDA error: out of memory"}'))

    monkeypatch.setattr(urllib.request, "urlopen", panne)
    profil = styles.synthesize_dynamic_style_profile("une theiere en verre souffle irise facon vitrail gothique")
    assert liberations == [1]
    assert profil["axes_du_modele"]["ok"] is False and "out of memory" in profil["axes_du_modele"]["motif"]
    # La panne est DITE ; sans émetteur fourni par l'appelant, sur la sortie d'erreur, jamais sur la sortie standard
    # (28/11/2026, voir test_l_avancement_du_style_ne_pollue_jamais_la_sortie_standard_d_un_serveur_json_rpc).
    lu = capsys.readouterr()
    assert "PROGRESS:style:" in lu.err and "PROGRESS:" not in lu.out
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b'{"response": "{\\"ior\\": 1.5}"}'))
    assert styles.synthesize_dynamic_style_profile("une theiere facon vitrail gothique")["axes_du_modele"] == {"ok": True}


def _panne_memoire_du_modele(*a, **k):
    raise urllib.error.HTTPError("http://127.0.0.1:11434/api/generate", 500, "x", {},
                                 io.BytesIO(b'{"error":"CUDA error: out of memory"}'))


def test_l_avancement_du_style_ne_pollue_jamais_la_sortie_standard_d_un_serveur_json_rpc(monkeypatch, capsys):
    """application/aurora_native_mcp.py est un serveur JSON-RPC 2.0 ligne à ligne sur stdio ; son outil
    classify_and_direct_style appelle classify_style dans le même processus. Mesuré le 28/11/2026 sur copie propre
    (a728cc2 + ce chantier, avant correctif) : une panne mémoire du modèle des axes de style écrivait
    « PROGRESS:memoire:… » et « PROGRESS:style:… » sur la sortie du serveur, entre les réponses JSON. Loi : chaque
    ligne de la sortie standard du serveur est une réponse JSON ; la panne reste dite, sur la sortie d'erreur."""
    import json
    import urllib.request

    sys.path.insert(0, str(ROOT / "application"))
    import aurora_native_mcp

    monkeypatch.setattr(memoire_gpu, "faire_place", lambda *a, **k: {"apres_mo": 9000.0})
    monkeypatch.setenv("AURORA_STYLE_LLM_MODEL", "modele-de-test")
    monkeypatch.setenv("AURORA_STYLE_LLM_ENRICH", "1")
    monkeypatch.setattr(urllib.request, "urlopen", _panne_memoire_du_modele)
    requete = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
               "params": {"name": "classify_and_direct_style",
                          "arguments": {"prompt": "une theiere en verre souffle irise facon vitrail gothique"}}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(requete) + "\n"))
    aurora_native_mcp._run_jsonrpc_stdio()
    lu = capsys.readouterr()
    lignes = [ligne for ligne in lu.out.splitlines() if ligne.strip()]
    non_json = []
    for ligne in lignes:
        try:
            json.loads(ligne)
        except ValueError:
            non_json.append(ligne)
    assert not non_json, "lignes non JSON sur la sortie standard du serveur : %r" % non_json
    assert len(lignes) == 1 and json.loads(lignes[0])["id"] == 7
    assert "PROGRESS:style:axes optiques du modèle indisponibles" in lu.err, "la panne n'est plus dite"


def test_l_emetteur_fourni_par_l_appelant_recoit_l_avancement_du_style(monkeypatch, capsys):
    """Le pipeline, dont la sortie standard EST le canal d'avancement lu par le pont, fournit son émetteur pour la
    durée de son appel : les lignes lui vont, à lui seul ; hors du bloc, la sortie d'erreur reprend."""
    import urllib.request

    monkeypatch.setattr(memoire_gpu, "faire_place", lambda *a, **k: {"apres_mo": 9000.0})
    monkeypatch.setenv("AURORA_STYLE_LLM_MODEL", "modele-de-test")
    monkeypatch.setattr(urllib.request, "urlopen", _panne_memoire_du_modele)
    recues: list[str] = []
    with styles.avancement_vers(recues.append):
        assert styles._query_local_llm_style_axes("une theiere irisee", force_for_novel_style=True) is None
    assert [r.split(":", 2)[1] for r in recues] == ["memoire", "style"], recues
    lu = capsys.readouterr()
    assert lu.out == "" and lu.err == ""

    def emetteur_en_panne(_ligne):
        raise OSError("canal fermé")

    with styles.avancement_vers(emetteur_en_panne):
        styles._query_local_llm_style_axes("une theiere irisee", force_for_novel_style=True)
    lu = capsys.readouterr()
    assert lu.out == "" and "PROGRESS:style:" in lu.err      # un émetteur en panne ne fait pas taire la ligne
    styles._query_local_llm_style_axes("une theiere irisee", force_for_novel_style=True)
    assert "PROGRESS:style:" in capsys.readouterr().err
