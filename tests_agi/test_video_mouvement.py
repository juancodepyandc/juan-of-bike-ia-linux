"""Vidéo → mouvement (video_mouvement.py) : faux extracteur et faux convertisseur injectés, aucun modèle chargé.

La vidéo d'entrée est fabriquée par ffmpeg (mire de test) : seule la préparation (coupe, 30 images/s) la lit.
"""
from __future__ import annotations

import math
import shutil
import subprocess

import numpy as np
import pytest

import video_mouvement as vm

from test_juge_3d_phrase_mouvement import FauxEvaluateur, _bvh_gabarit

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")


def _video(chemin, duree=2.0, cadence=50):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc=size=160x120:rate=%d:duration=%g" % (cadence, duree), "-pix_fmt", "yuv420p",
                    str(chemin)], check=True)
    return chemin


def _corps_tourne(n=60, lacet_deg=90.0, hauteur_sol=0.37):
    """22 articulations ordre SMPL, Y haut, face à +X (lacet 90°), pieds à `hauteur_sol`, bras qui oscillent."""
    p = np.zeros((n, 22, 3))
    base = np.zeros((22, 3))
    base[:, 1] = np.linspace(1.7, 0.0, 22)          # étendue verticale 1,7 m
    base[0, 1] = 0.95
    # face à +Z quand avant = haut × (D − G) pointe en +Z : hanche et épaule droites en −X, gauches en +X
    base[1], base[2] = (0.1, 0.9, 0.0), (-0.1, 0.9, 0.0)
    base[16], base[17] = (0.2, 1.4, 0.0), (-0.2, 1.4, 0.0)
    a = math.radians(lacet_deg)
    r = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    for k in range(n):
        q = base.copy()
        q[20:22, 1] += 0.2 * math.sin(2 * math.pi * k / 30.0)
        p[k] = q @ r.T + np.array([3.0, hauteur_sol, -2.0])
    return p


def test_convention_humanml3d_sol_origine_et_face_avant():
    pos, info = vm.convention_humanml3d(_corps_tourne())
    assert abs(pos[:, :, 1].min()) < 1e-9                      # au sol
    assert np.allclose(pos[0, 0, [0, 2]], 0.0, atol=1e-9)      # racine de la 1re image à l'origine du plan
    travers = (pos[0, 2] - pos[0, 1]) + (pos[0, 17] - pos[0, 16])
    avant = np.cross([0.0, 1.0, 0.0], travers)
    assert avant[2] > 0 and abs(avant[0]) < 1e-9               # face à +Z
    assert abs(abs(info["lacet_initial_deg"]) - 90.0) < 1e-6
    # aucune déformation : distances entre articulations gardées
    brut = _corps_tourne()[:, :22]
    assert np.allclose(np.linalg.norm(pos[:, 5] - pos[:, 9], axis=-1),
                       np.linalg.norm(brut[:, 5] - brut[:, 9], axis=-1))


def test_reechantillonnage_garde_la_duree():
    p = np.random.default_rng(0).normal(size=(91, 22, 3))       # 3 s à 30 images/s
    q = vm.reechantillonner(p, 30.0, 20.0)
    assert q.shape == (61, 22, 3)
    assert np.allclose(q[0], p[0]) and np.allclose(q[-1], p[-1])
    assert np.allclose(q[2], p[3])                              # t = 0,1 s


def test_chaine_complete_avec_faux_modeles(tmp_path):
    video = _video(tmp_path / "v.mp4", duree=2.0, cadence=50)
    vus = {}

    def faux_extracteur(v, dossier, *, appareil, camera):
        vus["extracteur"] = {"video": v, "appareil": appareil, "camera": camera}
        return {"ok": True, "articulations": _corps_tourne(n=60), "cadence": 30.0}

    def faux_convertisseur(positions, bvh):
        vus["positions"] = positions
        _bvh_gabarit(bvh, n=len(positions), pas=1.0 / 20.0)               # gabarit de MoMask, immobile
        return {"ok": True, "bvh": str(bvh)}

    ev = FauxEvaluateur({"ik": 0, "appuis": 0}, {"a person dances": 0, "a person walks": 1})
    r = vm.extraire(video, tmp_path / "sortie", appareil="cpu", debut_s=0.5, duree_s=1.0,
                    phrase="a person dances", temoins=["a person walks"],
                    extracteur=faux_extracteur, convertisseur=faux_convertisseur, evaluateur=ev)
    assert r["ok"], r.get("motif")
    prep = r["video_preparee"]["preparee"]
    assert prep["cadence"] == 30.0 and abs(prep["duree_s"] - 1.0) < 0.1     # coupe et cadence de GVHMR
    assert vus["extracteur"]["appareil"] == "cpu" and vus["extracteur"]["camera"] == "statique"
    assert vus["positions"].shape == (40, 22, 3)                             # 60 images à 30/s → 40 à 20/s
    assert abs(vus["positions"][:, :, 1].min()) < 1e-9
    assert r["appuis"]["avant"] is not None
    assert r["juge_final"]["utilisable"] is not None
    assert r["phrase"]["mesurable"] and r["phrase"]["rangs"]["ik"][0] == 1
    assert (tmp_path / "sortie" / "rapport.json").is_file()


def test_echec_d_extraction_rendu_sans_exception(tmp_path):
    video = _video(tmp_path / "v.mp4", duree=1.0, cadence=25)
    r = vm.extraire(video, tmp_path / "s", extracteur=lambda *a, **k: {"ok": False, "motif": "pas de personne"})
    assert not r["ok"] and r["motif"] == "pas de personne"
    assert (tmp_path / "s" / "rapport.json").is_file()


def test_camera_inconnue_refusee(tmp_path):
    with pytest.raises(ValueError):
        vm.extraire_gvhmr(tmp_path / "v.mp4", tmp_path, camera="drone")


def test_video_de_controle_demandee_a_l_extracteur(tmp_path):
    video = _video(tmp_path / "v.mp4", duree=1.0, cadence=25)
    vus = {}

    def faux(v, dossier, **options):
        vus.update(options)
        return {"ok": False, "motif": "arrêt du test"}

    vm.extraire(video, tmp_path / "s", controle=True, extracteur=faux)
    assert vus.get("controle") is True
