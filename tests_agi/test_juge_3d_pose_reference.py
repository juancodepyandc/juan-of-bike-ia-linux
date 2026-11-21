"""Recalage de pose par silhouette : retrouver d'où une référence regarde un maillage, quelle que soit la convention.

La silhouette de référence est tracée ici par remplissage de polygones (PIL), indépendamment du module testé.
L'objet d'essai est un assemblage de pavés sans symétrie gauche-droite : c'est sa géométrie, pas un sujet.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import maillage as lecture  # noqa: E402
from juge_3d import pose_reference  # noqa: E402


def _pave(dx, dy, dz, centre):
    x, y, z = dx / 2, dy / 2, dz / 2
    sommets = np.array([[-x, -y, -z], [x, -y, -z], [x, y, -z], [-x, y, -z],
                        [-x, -y, z], [x, -y, z], [x, y, z], [-x, y, z]]) + np.asarray(centre, dtype=np.float64)
    faces = np.array([(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
                      (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)])
    return sommets, faces


def _objet_asymetrique() -> lecture.Maillage:
    """Un corps debout (vertical = Y), un bras d'un seul côté, une tête décalée, un talon vers l'arrière.

    Aucun plan de symétrie : ni gauche-droite, ni avant-arrière. Sans cela deux caméras opposées verraient
    des silhouettes identiques et la pose serait réellement indécidable.
    """
    pieces = [_pave(1.0, 2.0, 0.6, (0, 0, 0)), _pave(0.9, 0.3, 0.3, (0.9, 0.4, 0.1)),
              _pave(0.5, 0.5, 0.5, (-0.15, 1.25, 0.2)), _pave(0.4, 0.3, 0.7, (0.2, -0.85, -0.6))]
    sommets, faces, decalage = [], [], 0
    for s, f in pieces:
        sommets.append(s)
        faces.append(f + decalage)
        decalage += len(s)
    faces = np.concatenate(faces)
    return lecture.Maillage(np.concatenate(sommets), faces, np.zeros(len(faces), np.int64))


def _photographier(m: lecture.Maillage, position, verticale, cote=256) -> np.ndarray:
    """Silhouette vue par une caméra orthographique, tracée triangle par triangle."""
    regard, droite, haut = pose_reference.camera(np.asarray(position, dtype=np.float64), np.asarray(verticale, dtype=np.float64))
    centre = 0.5 * (m.sommets.max(axis=0) + m.sommets.min(axis=0))
    relatif = m.sommets - centre
    rayon = np.linalg.norm(relatif, axis=1).max()
    x = relatif @ droite / rayon * 0.45 * cote + cote / 2
    y = -(relatif @ haut) / rayon * 0.45 * cote + cote / 2
    image = Image.new("L", (cote, cote), 0)
    trace = ImageDraw.Draw(image)
    for a, b, c in m.faces:
        trace.polygon([(x[a], y[a]), (x[b], y[b]), (x[c], y[c])], fill=255)
    return np.asarray(image) > 127


@pytest.mark.parametrize("azimut", [0.0, 90.0, 180.0, 270.0, 45.0])
def test_la_camera_est_retrouvee_autour_de_l_objet(azimut):
    m = _objet_asymetrique()
    a = np.radians(azimut)
    position = np.array([np.sin(a), 0.0, np.cos(a)])        # azimut 0 : caméra sur +Z ; 90 : sur +X
    r = pose_reference.retrouver(m, _photographier(m, position, (0, 1, 0)))
    assert r["verticale"] == "Y"
    assert r["azimut_deg"] == pytest.approx(azimut) and r["hauteur_deg"] == 0.0
    assert r["recouvrement"] > 0.9
    assert r["marge"] > 0.05, "la vue opposée, miroir de la bonne, ne doit pas être confondue avec elle"
    # La rotation rendue amène la caméra retrouvée sur +Z, sa verticale sur +Y : la convention glTF.
    rotation = np.array(r["rotation_vers_gltf"])
    assert rotation @ position == pytest.approx([0, 0, 1], abs=1e-6)
    assert rotation @ np.array([0.0, 1.0, 0.0]) == pytest.approx([0, 1, 0], abs=1e-6)
    assert np.linalg.det(rotation) == pytest.approx(1.0)


def test_un_objet_dont_la_verticale_est_z_est_reconnu():
    m = _objet_asymetrique()
    vers_z_haut = np.array([[1.0, 0, 0], [0, 0, -1.0], [0, 1.0, 0]])     # Y -> Z, Z -> -Y
    tourne = lecture.Maillage(m.sommets @ vers_z_haut.T, m.faces, m.piece)
    position = vers_z_haut @ np.array([0.0, 0.0, 1.0])                   # la caméra de face suit l'objet : -Y
    r = pose_reference.retrouver(tourne, _photographier(tourne, position, (0, 0, 1)))
    assert r["verticale"] == "Z" and r["azimut_deg"] == 0.0
    assert r["recouvrement"] > 0.9
    rotation = np.array(r["rotation_vers_gltf"])
    assert rotation @ position == pytest.approx([0, 0, 1], abs=1e-6)
    assert rotation @ np.array([0.0, 0.0, 1.0]) == pytest.approx([0, 1, 0], abs=1e-6)


def test_une_silhouette_symetrique_est_dite_ambigue():
    sommets, faces = _pave(1, 1, 1, (0, 0, 0))
    cube = lecture.Maillage(sommets, faces, np.zeros(len(faces), np.int64))
    r = pose_reference.retrouver(cube, _photographier(cube, (0, 0, 1), (0, 1, 0)))
    assert r["recouvrement"] > 0.9
    assert r["marge"] < 0.02, "un cube se ressemble sous quatre faces : le rapport doit le dire"


def test_une_reference_vide_n_est_pas_un_succes():
    m = _objet_asymetrique()
    r = pose_reference.retrouver(m, np.zeros((64, 64), dtype=bool))
    assert r["mesurable"] is False


def test_une_camera_a_la_verticale_exacte_garde_un_repere_valide():
    import warnings

    for position in ((0.0, 1.0, 0.0), (0.0, -3.0, 0.0)):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            regard, droite, haut = pose_reference.camera(np.array(position), np.array([0.0, 1.0, 0.0]))
        base = np.stack([regard, droite, haut])
        assert np.isfinite(base).all() and np.allclose(base @ base.T, np.eye(3), atol=1e-12)
