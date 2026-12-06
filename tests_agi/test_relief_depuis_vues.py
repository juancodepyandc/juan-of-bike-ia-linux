# -*- coding: utf-8 -*-
"""Relief cuit dans la carte de normales depuis les vues (relief_depuis_vues) : estimateurs simulés, scène plane."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parents[0] / "application" / "python-services"))

import relief_depuis_vues as rv  # noqa: E402
import texture_reference_hd as hd  # noqa: E402

_spec = importlib.util.spec_from_file_location("_test_hd", ICI / "test_texture_reference_hd.py")
_t = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_t)


def _relief(forme, periode=7.0, amplitude=0.6, graine=None):
    """Normales (repère image : X droite, Y haut, Z observateur) d'un relief h = A sin sin, ou d'un relief
    aléatoire fin si `graine`."""
    from scipy import ndimage

    h, w = forme
    y, x = np.mgrid[0:h, 0:w].astype(np.float64)
    if graine is None:
        hauteur = amplitude * np.sin(2 * np.pi * x / periode) * np.sin(2 * np.pi * y / periode)
    else:
        hauteur = ndimage.gaussian_filter(np.random.default_rng(graine).normal(size=forme), 1.5) * 6.0
    gy, gx = np.gradient(hauteur)
    n = np.dstack([-gx, gy, np.ones_like(gx)])
    return n / np.linalg.norm(n, axis=2, keepdims=True)


def _estimateur(**k):
    def estimer(image):
        n = _relief(image.shape[:2], **k)
        return {"ok": True, "normales": n.astype(np.float32), "valide": image[..., 3] > 127, "methode": "simulé"}
    return estimer


def _incliner(estimer, degres):
    """Même relief, orientation d'ensemble fausse de `degres` autour de l'axe vertical de l'image."""
    a = np.radians(degres)
    rot = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])

    def e(image):
        r = estimer(image)
        r["normales"] = (r["normales"].reshape(-1, 3) @ rot.T).reshape(r["normales"].shape).astype(np.float32)
        return r
    return e


@pytest.fixture()
def scene(tmp_path):
    vrai = _t._motif()
    entree = _t._scene(tmp_path / "e.glb", _t._flou(vrai, 3.0), _t._motif(7))
    return entree, _t._rgba(vrai)


def _vue(image):
    return hd.Vue(image, dict(_t.CAMERA_FACE), "face")


def test_rotation_minimale():
    g = np.random.default_rng(0)
    a, b, v = (rv._unitaire(g.normal(size=(50, 3))) for _ in range(3))
    assert np.allclose(rv.tourner(a, a, b), b, atol=1e-9)
    assert np.allclose(rv.tourner(v, a, a), v, atol=1e-9)
    assert np.allclose(np.linalg.norm(rv.tourner(v, a, b), axis=1), 1.0)
    assert np.allclose(rv.tourner(a, a, -a), -a, atol=1e-9)


def test_le_relief_de_la_vue_est_cuit_et_le_juge_le_voit(scene, tmp_path):
    entree, image = scene
    r = rv.cuire(entree, [_vue(image)], tmp_path / "s.glb", estimateur=_estimateur())
    assert r["ecrit"], r
    m = [x for x in r["materiaux"] if x.get("cuit")]
    assert m and m[0]["part_des_texels_modifies"] > 0.3, r["materiaux"]
    from juge_3d import rendu

    juge = [rv.preparer_vue(rendu.charger(entree), _vue(image), _estimateur())]
    avant, apres = rv.juger(entree, juge), rv.juger(tmp_path / "s.glb", juge)
    assert avant["accord_du_detail"] == 0.0  # carte neutre : aucun détail livré
    assert apres["accord_du_detail"] > 0.5, apres


def test_l_orientation_d_ensemble_de_l_estimateur_n_est_pas_reportee(scene, tmp_path):
    """Un estimateur qui se trompe de 25° sur l'orientation d'ensemble ne fait pas tourner la surface : seul son
    détail plus fin que le maillage est reporté (la normale moyenne reste celle du plan)."""
    entree, image = scene
    r = rv.cuire(entree, [_vue(image)], tmp_path / "s.glb", estimateur=_incliner(_estimateur(), 25.0))
    assert r["ecrit"], r
    gltf, binaire, groupes = rv.groupes_de_materiaux(tmp_path / "s.glb")
    g = next(g for g in groupes if "motif" not in g and g["materiau"] == 0)
    tx = rv.texels(g)
    moyenne = rv._unitaire(tx["livree"].mean(axis=0, keepdims=True))[0]
    assert np.degrees(np.arccos(np.clip(moyenne @ tx["n"].mean(axis=0) / np.linalg.norm(tx["n"].mean(axis=0)),
                                        -1, 1))) < 3.0


@pytest.mark.parametrize("juge_accorde,adopte", [(True, True), (False, False)])
def test_affiner_n_adopte_que_si_l_autre_estimateur_confirme(scene, tmp_path, juge_accorde, adopte):
    entree, image = scene
    juge = _estimateur() if juge_accorde else _estimateur(graine=3)
    r = rv.affiner(entree, [_vue(image)], tmp_path / "s.glb", estimateur_cuisson=_estimateur(),
                   estimateur_juge=juge)
    assert r["adopte"] is adopte, r.get("motif")
    assert (tmp_path / "s.glb").exists() is adopte
    assert Path(r["glb"]) == ((tmp_path / "s.glb") if adopte else entree)


def test_une_vue_sans_estimation_ne_cuit_rien(scene, tmp_path):
    entree, image = scene
    r = rv.cuire(entree, [_vue(image)], tmp_path / "s.glb",
                 estimateur=lambda im: {"ok": False, "motif": "poids absents"})
    assert not r["ecrit"] and not (tmp_path / "s.glb").exists()
    assert "poids absents" in r["vues"][0]["panne"]
