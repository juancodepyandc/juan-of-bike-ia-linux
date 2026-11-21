"""Garder le meilleur de plusieurs essais refusés : rien n'est supprimé, le moins mauvais est livré."""
from __future__ import annotations

import json
import sys
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import essais_generation as eg  # noqa: E402


def _essai(run: Path, contenu: str, manques):
    """Un essai : un dossier de run avec un modèle, et le résultat que le pipeline en rend."""
    (run / "modele").mkdir(parents=True, exist_ok=True)
    (run / "modele" / "modele_couleurs.glb").write_text(contenu, encoding="utf-8")
    return {"ok": False, "error": "juge_mesure: refuse", "controles_manques": manques,
            "final_mesh": str(run / "modele" / "modele_couleurs.glb")}


def test_le_meilleur_essai_reprend_la_place_du_dernier_et_rien_n_est_supprime(tmp_path):
    run = tmp_path / "run"
    essais = []
    essais.append(eg.archiver(run, 1, _essai(run, "essai 1", 3)))
    essais.append(eg.archiver(run, 2, _essai(run, "essai 2", 1)))          # le meilleur
    dernier = _essai(run, "essai 3", 4)
    assert [e["controles_manques"] for e in essais] == [3, 1]
    rendu = eg.restaurer(run, 3, dernier, essais)
    assert rendu["controles_manques"] == 1 and rendu["essai_retenu"]["numero"] == 2
    assert rendu["essai_retenu"]["dernier_essai"] == {"numero": 3, "controles_manques": 4}
    # le dossier du run porte de nouveau l'essai 2, à son chemin d'origine : le résultat reste valide
    assert Path(rendu["final_mesh"]).read_text(encoding="utf-8") == "essai 2"
    assert not (run / eg.RESULTAT).exists()
    # les deux autres essais sont toujours là
    archives = sorted(p.name for p in (tmp_path / "essais_run").iterdir())
    assert archives == ["essai1_manques3", "essai3_manques4"]
    assert (tmp_path / "essais_run" / "essai3_manques4" / "modele" / "modele_couleurs.glb").read_text(encoding="utf-8") == "essai 3"
    assert json.loads((tmp_path / "essais_run" / "essai1_manques3" / eg.RESULTAT).read_text(encoding="utf-8"))["controles_manques"] == 3


def test_le_dernier_essai_reste_quand_il_est_le_meilleur_ou_a_egalite(tmp_path):
    run = tmp_path / "run"
    essais = [eg.archiver(run, 1, _essai(run, "essai 1", 2))]
    dernier = _essai(run, "essai 2", 2)                                     # égalité : pas d'échange
    assert eg.restaurer(run, 2, dernier, essais) is dernier
    assert (run / "modele" / "modele_couleurs.glb").read_text(encoding="utf-8") == "essai 2"
    dernier = _essai(run, "essai 2 bis", 0)
    assert eg.restaurer(run, 2, dernier, essais) is dernier


def test_un_essai_que_le_juge_n_a_pas_compte_ne_se_compare_pas(tmp_path):
    run = tmp_path / "run"
    essais = [eg.archiver(run, 1, _essai(run, "essai 1", None))]            # refus de l'ancienne porte, sans compte
    assert essais[0]["dossier"].endswith("essai1_manquesxx")
    dernier = _essai(run, "essai 2", 5)
    assert eg.restaurer(run, 2, dernier, essais) is dernier
    essais = [eg.archiver(run, 1, _essai(run, "essai 1", 1))]
    sans_compte = _essai(run, "essai 2", None)
    assert eg.restaurer(run, 2, sans_compte, essais) is sans_compte          # rien à comparer : le dernier reste


def test_archiver_un_dossier_absent_ne_fait_rien(tmp_path):
    assert eg.archiver(tmp_path / "absent", 1, {"controles_manques": 2}) is None
    assert eg.meilleur([], {"controles_manques": 1}) is None
