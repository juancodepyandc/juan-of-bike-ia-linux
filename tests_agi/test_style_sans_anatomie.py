"""Un style dit comment le sujet est fabriqué, jamais ce qu'il est.

Banc du 21/11/2026 : « un camion de pompiers en low-poly » a reçu un gabarit de personnage voxel (tête, cheveux,
membres, socle) ; la référence dessinée était un personnage à corps de camion, et le contrat de fidélité, calculé
sur ce texte enrichi, obligeait en plus à dessiner de l'eau et un sujet « debout ».

Tout appel réseau est coupé : la consigne se construit ici sans modèle de langage ni recherche.
"""
from __future__ import annotations

import re
import sys
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "application" / "python-services"))
import aurora_3d_pipeline as pipeline  # noqa: E402

# « no pedestal » est une interdiction faite au générateur d'image : elle est voulue, seul un socle DEMANDÉ est une faute.
ANATOMIE = re.compile(r"\b(head|hair|limbs?|eyes?|(?<!no )pedestal|character|standing|chibi)\b", re.I)


@pytest.fixture(autouse=True)
def sans_reseau(monkeypatch):
    def coupe(*a, **k):
        raise OSError("réseau coupé pour le test")

    monkeypatch.setattr(urllib.request, "urlopen", coupe)
    monkeypatch.setenv("AURORA_DISABLE_PROMPT_LLM", "1")


@pytest.mark.parametrize("demande,genre", [
    ("un camion de pompiers en low-poly", "vehicle"),
    ("une theiere en style voxel", "product"),
    ("un phare en figurine", "architecture"),
])
def test_un_objet_stylise_ne_recoit_ni_tete_ni_membres_ni_socle(demande, genre):
    consigne = pipeline.enhance_flux_prompt(demande, subject_kind=genre, corps_articule=False)
    assert consigne.startswith(demande)
    assert ANATOMIE.search(consigne) is None, ANATOMIE.search(consigne)


def test_un_personnage_stylise_garde_les_reperes_de_son_corps():
    consigne = pipeline.enhance_flux_prompt("une guerriere en style voxel", subject_kind="character", corps_articule=True)
    assert "full body entirely visible" in consigne


def test_le_contrat_de_fidelite_se_calcule_sur_la_demande_pas_sur_le_texte_enrichi(monkeypatch):
    recu = {}

    def faux_contrat(texte, **options):
        recu["texte"] = texte
        return {"applied": True, "prompt": texte + "\n\nCONTRAT : chaque élément de la demande est rendu.", "analysis": {}}

    monkeypatch.setattr(pipeline, "compose_faithful_prompt", faux_contrat)
    demande = "un camion de pompiers en low-poly"
    consigne = pipeline.enhance_flux_prompt(demande, subject_kind="vehicle", corps_articule=False)
    assert recu["texte"] == demande                       # ni description dirigée, ni gabarit de style
    assert "CONTRAT : chaque élément de la demande est rendu." in consigne
    assert consigne.count(demande) == 1                   # le contrat s'ajoute, il ne recopie pas la demande


@pytest.mark.parametrize("demande", ["un camion de pompiers en low-poly", "une theiere en figurine",
                                     "un moulin a vent en voxel"])
def test_la_description_dirigee_d_un_style_ne_decrit_aucune_anatomie(demande):
    from agi_core.prompt_intelligence import analyze_and_direct_prompt

    decision = analyze_and_direct_prompt(demande, target_module="3d")
    for champ in ("directed_prompt_en", "english_subject"):
        texte = str(decision.get(champ) or "")
        assert ANATOMIE.search(texte) is None, (champ, texte)


def test_un_garde_fou_de_style_garde_le_medium_et_perd_la_figure():
    from universal_style_engine import garde_fous_sans_figure

    voxel = ("authentic 3D cubic voxel character, crisp 90-degree orthogonal block geometry, "
             "clean pixel-art block textures without organic rounding, standing full body on white background, no pedestal")
    assert garde_fous_sans_figure(voxel) == ("crisp 90-degree orthogonal block geometry, "
                                             "clean pixel-art block textures without organic rounding, no pedestal")
    verre = ("optically clear faceted crystal and refractive glass material, crisp caustics and specular highlights, "
             "clean outer silhouette on neutral studio background, isolated physical object only")
    assert garde_fous_sans_figure(verre) == verre          # rien n'y parle d'un corps : rien n'est retiré
    assert garde_fous_sans_figure("") == "" and garde_fous_sans_figure(None) == ""


def test_un_objet_stylise_garde_les_indications_de_medium_de_son_style():
    consigne = pipeline.enhance_flux_prompt("une theiere en style voxel", subject_kind="product", corps_articule=False)
    assert "block" in consigne.lower() and ANATOMIE.search(consigne) is None


def test_sans_mot_de_style_dans_la_demande_le_rendu_est_realiste_quoi_que_disent_les_detecteurs(monkeypatch):
    """Banc du 21/11/2026 : la consigne d'un personnage réaliste portait « authentic anime cel-shaded styling »."""
    import agi_core.prompt_intelligence as intelligence

    monkeypatch.setattr(intelligence, "analyze_and_direct_prompt", lambda texte, target_module="3d": {
        "effective_render_mode": "native_anime_stylized", "stylized_submode": None,
        "directed_prompt_en": "Full-body photorealistic 3D reconstruction of an explorer",
        "excluded_items_en": ["cartoon style", "anime style"]})
    demande = "une exploratrice polaire en parka fourree, mains nues ouvertes"
    consigne = pipeline.enhance_flux_prompt(demande, subject_kind="character", corps_articule=True,
                                            style_demande={"texte": "", "cible": None})
    positif = consigne.split("strictly exclude:")[0]
    assert "anime" not in positif.lower() and "cel-shaded" not in positif.lower()
    # Réécrit le 22/11/2026 (chantier prompt de référence) : l'assertion d'origine exigeait « detailed realistic
    # skin », clause retirée à la source par une contre-preuve du 21/11/2026 (elle donnait une peau à un robot de
    # métal rouillé : le revêtement d'un corps vient de sa description). Le rendu réaliste se prouve par la clause de
    # médium photographique du style demandé (aucun style = photo), dans la partie POSITIVE de la consigne.
    import universal_style_engine as styles

    assert styles.clause_de_medium(None)["texte"][:40] in positif, positif
    # la liste des exclusions ne fait pas naître un garde-fou de style
    assert "official anime character key visual" not in consigne
    # sans lecture de la demande (ancien appelant), l'ancien comportement demeure
    ancien = pipeline.enhance_flux_prompt(demande, subject_kind="character", corps_articule=True)
    assert "anime cel-shaded" in ancien


def test_un_style_demande_reste_applique_a_un_personnage(monkeypatch):
    import agi_core.prompt_intelligence as intelligence

    monkeypatch.setattr(intelligence, "analyze_and_direct_prompt", lambda texte, target_module="3d": {
        "effective_render_mode": "native_anime_stylized", "stylized_submode": "anime_cel"})
    consigne = pipeline.enhance_flux_prompt("une escrimeuse en style anime", subject_kind="character", corps_articule=True,
                                            style_demande={"texte": "en style anime", "cible": "cel_2d"})
    assert "anime" in consigne.lower().replace("une escrimeuse en style anime", "")


def test_l_identite_deja_lue_n_est_pas_redemandee_a_un_second_modele(monkeypatch):
    import faithful_scene_prompt

    appels = []
    monkeypatch.setattr(faithful_scene_prompt, "_detect_identity", lambda texte: appels.append(texte) or None)
    pipeline.enhance_flux_prompt("une lanterne de marine en laiton", subject_kind="product", corps_articule=False,
                                 sujets_nommes=[])
    assert appels == []                                   # la lecture a dit : aucun nom, rien n'est redemandé
    analyse = faithful_scene_prompt.detect_facets("Tavik le renard dans la neige", identite="Tavik")
    assert appels == [] and analyse["identity"] == {"name": "Tavik", "basis": "named_identity", "source": "contrat"}
    assert faithful_scene_prompt.detect_facets("un renard dans la neige", identite=None)["identity"] is None
    pipeline.enhance_flux_prompt("une lanterne de marine en laiton", subject_kind="product", corps_articule=False)
    assert len(appels) == 1                               # ancien appelant : la détection propre au module demeure
