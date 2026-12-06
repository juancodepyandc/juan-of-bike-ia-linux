"""parite_epreuve : décision, codes de raisons et mesures à la tolérance de l'arrondi du juge."""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "application" / "python-services"))
import parite_epreuve as pe  # noqa: E402

# Forme de raffinage_ultrashape.epreuve (lion, ultrashape, poste, 05/12/2026), réduite à trois contrôles.
POSTE = {
    "adopte": False,
    "raisons": ["fidelite.couleur : recule (2.0656 → 2.0991)", "impression.cavites : tenu avant, avis après"],
    "controles": [
        {"cle": "fidelite.couleur", "avant": 2.0656, "apres": 2.0991, "evolution": "recul"},
        {"cle": "fidelite.recouvrement", "avant": 0.924669, "apres": 0.924721, "evolution": "progres"},
        {"cle": "impression.cavites", "avant": 0.0, "apres": None, "evolution": None},
    ],
}


def _distant(**changements):
    e = copy.deepcopy(POSTE)
    for cle, valeur in changements.items():
        e[cle] = valeur
    return e


def test_codes_des_formats_du_juge():
    assert pe.code_de_raison("fidelite.couleur : recule (2.0656 → 2.0991)") == "fidelite.couleur:recule"
    assert pe.code_de_raison("impression.cavites : tenu avant, avis après") == "impression.cavites:tenu→avis"
    assert pe.code_de_raison("impression.cavites : mesure décisive absente ou non comparable") == \
        "impression.cavites:non_comparable"
    assert pe.code_de_raison("exigence imprimable : tenue avant, manquee après") == "exigence.imprimable:tenue→manquee"
    assert pe.code_de_raison("aucune mesure décisive ne progresse") == "aucun_progres"


def test_une_raison_hors_format_n_est_jamais_comparee_a_moitie():
    with pytest.raises(ValueError):
        pe.code_de_raison("le modèle est moche")


def test_la_tolerance_de_l_ecart_de_couleur_vient_de_l_arrondi_du_juge():
    t = pe.tolerance("fidelite.couleur")
    assert t["tolerance"] == pytest.approx(1e-4)
    assert "round(·, 4)" in t["origine"] and "juge_3d/fidelite.py:" in t["origine"]


def test_une_mesure_sans_arrondi_declare_se_compare_exactement():
    t = pe.tolerance("impression.cavites")
    assert t["tolerance"] == 0.0 and "comparaison exacte" in t["origine"]


def test_un_ecart_de_couleur_de_0_0001_avec_la_meme_decision_est_identique():
    d = _distant(raisons=["fidelite.couleur : recule (2.0656 → 2.0992)", "impression.cavites : tenu avant, avis après"])
    d["controles"][0]["apres"] = 2.0992
    r = pe.comparer(POSTE, d)
    assert r["identiques"] is True and r["mesures_hors_tolerance"] == []


def test_un_ecart_de_deux_pas_d_arrondi_n_est_pas_identique():
    d = copy.deepcopy(POSTE)
    d["controles"][0]["apres"] = 2.0993
    r = pe.comparer(POSTE, d)
    assert r["identiques"] is False and r["mesures_hors_tolerance"] == ["fidelite.couleur"]


def test_une_decision_differente_n_est_pas_identique():
    r = pe.comparer(POSTE, _distant(adopte=True))
    assert r["identiques"] is False and r["decision"]["concorde"] is False


def test_un_code_de_raison_different_n_est_pas_identique():
    r = pe.comparer(POSTE, _distant(raisons=["fidelite.couleur : recule (2.0656 → 2.0991)",
                                             "impression.cavites : mesure décisive absente ou non comparable"]))
    assert r["identiques"] is False and r["codes"]["concordent"] is False


def test_une_mesure_absente_d_un_cote_n_est_pas_identique():
    d = copy.deepcopy(POSTE)
    d["controles"][2]["apres"] = 0.0
    assert pe.comparer(POSTE, d)["identiques"] is False
