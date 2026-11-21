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

ANATOMIE = re.compile(r"\b(head|hair|limbs?|eyes?|pedestal|character|standing|chibi)\b", re.I)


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
