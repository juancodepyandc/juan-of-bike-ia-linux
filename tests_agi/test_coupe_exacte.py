"""Coupe exacte dans `juge_3d.impression` : le test flottant propose, l'arithmétique exacte décide.

Paire réelle : deux triangles du solide du fauteuil (06/12/2026, `juge/imprimable/20261206/fauteuil/paires_signalees/`),
voisins en diagonale d'une même face plane, que le test flottant déclarait sécants sur 0,51 mm. Rouge/vert : sans la
confirmation exacte, l'instrument compte la paire ; avec, il ne la compte plus, et une vraie traversée reste comptée.
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "application" / "python-services"))

from juge_3d import impression  # noqa: E402
from juge_3d.coupe_exacte import coupe_exacte  # noqa: E402

A = np.array([[-475.26434326171875, 140.9086456298828, 124.07695770263672],
              [-472.7818298339844, 138.4261474609375, 123.98120880126953],
              [-475.26434326171875, 138.4261474609375, 124.06055450439453]])
B = np.array([[-472.7818298339844, 143.3911590576172, 124.0140151977539],
              [-470.2993469238281, 140.9086456298828, 123.91826629638672],
              [-472.7818298339844, 140.9086456298828, 123.99761199951172]])
TAILLE_FAUTEUIL = 1002.0817260742188  # plus grande dimension du solide, mm


def test_la_paire_du_fauteuil_est_un_faux_positif_flottant():
    coupe, longueur, _ = impression._coupes(A[None], B[None], impression.ECART * TAILLE_FAUTEUIL)
    assert coupe[0] and longueur[0] > 0.5      # le test flottant annonce une coupe de 0,51 mm
    assert coupe_exacte(A, B) is False         # elle n'existe pas


def test_cas_exacts_connus():
    T = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    assert coupe_exacte(T, np.array([[.2, .2, -1], [.2, .2, 1], [.3, .25, 1]]))          # traversée
    assert coupe_exacte(T, T.copy())                                                     # superposés
    assert coupe_exacte(T, np.array([[.1, .1, 0], [.5, .1, 0], [.3, .1, 1]]))            # arête posée dans la face
    assert not coupe_exacte(T, T + [0, 0, 1])                                            # parallèles
    assert not coupe_exacte(T, np.array([[1, 0, 0], [2, 0, 1], [2, 1, 0]], float))      # un seul point commun
    assert not coupe_exacte(T, np.array([[1, .5, 1e-9], [2, .5, -1e-9], [1.5, 1.5, 1e-9]]))  # voisins presque plans


def _maillage(*triangles: np.ndarray) -> trimesh.Trimesh:
    sommets = np.concatenate(triangles)
    return trimesh.Trimesh(sommets, np.arange(len(sommets)).reshape(-1, 3), process=False)


def _paires(chemin: Path) -> int:
    return impression.mesurer(chemin)["auto_intersections"]["paires_qui_se_coupent"]


def test_rouge_vert_sur_un_fichier(tmp_path):
    # un triangle loin en dessous (axe haut glTF +y) donne au fichier la taille du fauteuil, donc la même tolérance
    # flottante ; l'emprise au sol reste de quelques millimètres
    bas = float(A[:, 1].max() if A[:, 1].max() > B[:, 1].max() else B[:, 1].max()) - TAILLE_FAUTEUIL
    loin = np.array([[-475.0, bas, 124.0], [-470.0, bas, 124.0], [-472.0, bas + 9.0, 130.0]])
    paire = tmp_path / "paire.stl"
    _maillage(A, B, loin).export(str(paire))
    assert _paires(paire) == 0
    with patch.object(impression, "_confirmer_exactement",
                      side_effect=lambda inter, t: {**inter, "ecartees_par_le_test_exact": 0}):
        assert _paires(paire) == 1             # rouge : sans la confirmation exacte, la paire est comptée
    # une vraie traversée reste comptée
    b1 = trimesh.creation.box(extents=(100, 100, 100))
    b2 = trimesh.creation.box(extents=(100, 100, 100))
    b2.apply_translation((50, 30, 20))
    croisees = tmp_path / "croisees.stl"
    trimesh.util.concatenate([b1, b2]).export(str(croisees))
    assert _paires(croisees) > 0
