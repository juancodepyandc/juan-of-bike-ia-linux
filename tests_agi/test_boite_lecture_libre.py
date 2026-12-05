"""Boîte à charnière et loquet, lue dans le style libre du modèle local, sans modèle (rejeu de lectures écrites).

Lois générales exercées, sans valeur propre à la boîte :
- vocabulaire des fermetures sans outil (loquet, fermoir, verrou, crochet…) ;
- composant plat du commerce posé contre un flanc : appliqué contre la face ;
- pièce reliée à deux pièces qui se touchent : posée à cheval sur leur joint.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from application.engineering_assembly import (boite_englobante, decomposer_contenants, developper_motifs,  # noqa: E402
                                              normaliser, placer)
from application.engineering_assembly_pipeline import concevoir, verifier_fidele  # noqa: E402

DONNEES = json.loads((Path(__file__).parent / "fixtures" / "lecture_libre_boite_variantes.json").read_text())
DEMANDE, LECTURES = DONNEES["demande"], DONNEES["lectures"]


@pytest.mark.parametrize("nom", ["libre", "panneaux"])
def test_lecture_libre_acceptee(nom):
    assert verifier_fidele(DEMANDE)(copy.deepcopy(LECTURES[nom])) is None


def test_loquet_lu_comme_fermeture_sans_outil():
    g = normaliser(copy.deepcopy(LECTURES["libre"]))
    assert [l["type"] for l in g["liaisons"]] == ["charniere", "clip"]


def test_boite_libre_concue_conforme(tmp_path):
    rapport = concevoir(copy.deepcopy(LECTURES["libre"]), tmp_path, demande=DEMANDE, rendre_f3d=False)
    assert rapport["verdict"] == "conforme", {k: c for k, c in rapport["controles"].items() if not c["ok"]}
    decisions = json.dumps(rapport["decisions"], ensure_ascii=False)
    assert "charnière(s)" in decisions


def test_composants_achetes_a_cheval_sur_le_joint():
    """Charnières plates et loquet achetés, posés contre un flanc de la caisse : appliqués contre la face et
    centrés sur le joint caisse/couvercle, ils touchent les deux pièces qu'ils relient."""
    decisions: list = []
    g = decomposer_contenants(developper_motifs(normaliser(copy.deepcopy(LECTURES["achats"])), decisions), decisions)
    pieces = placer(g, decisions)
    joint = boite_englobante(pieces["couvercle"].solide)[0][2]
    for pid in ("charniere_1", "charniere_2", "loquet"):
        b = boite_englobante(pieces[pid].solide)
        assert b[0][2] < joint < b[1][2], pid
    for pid in ("charniere_1", "charniere_2"):
        b = boite_englobante(pieces[pid].solide)
        assert b[1][1] - b[0][1] == pytest.approx(2.0)          # épaisseur selon la normale de la face arrière
    texte = json.dumps(decisions, ensure_ascii=False)
    assert texte.count("à cheval sur le joint") == 3 and texte.count("appliquée contre la face") == 2
