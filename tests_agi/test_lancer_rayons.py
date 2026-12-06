"""Lanceur de rayons borné en mémoire (`lancer_rayons`) : réponses connues, accord avec trimesh, mémoire.

1. Un plan à distance connue : la distance rendue est exacte, un rayon qui s'éloigne ne touche rien, un rayon
   dont l'origine est sur le plan ne se touche pas lui-même (strictement devant).
2. Une sphère fine et des rayons tirés depuis son centre : distance = rayon (à l'écart des facettes près).
3. Soupe aléatoire : même premier impact que `trimesh.ray` (test exact multiple_hits) sur des milliers de rayons.
4. Mémoire : 200 000 rayons sur 100 000 triangles tiennent sous 1 Go de plus (l'ancien chemin dépassait 10 Go).
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

resource = pytest.importorskip("resource", reason="mesure ru_maxrss POSIX (absente sous Windows)")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "application" / "python-services"))

import lancer_rayons as lr  # noqa: E402


def _plan(z, demi=1.0):
    a, b, c, d = [-demi, -demi, z], [demi, -demi, z], [demi, demi, z], [-demi, demi, z]
    return np.array([[a, b, c], [a, c, d]], float)


def test_plan_a_distance_connue():
    tri = _plan(2.0)
    o = np.array([[0.1, 0.2, 0.0], [0.1, 0.2, 0.0], [0.3, -0.4, 2.0], [5.0, 0.0, 0.0]])
    d = np.array([[0, 0, 1.0], [0, 0, -1.0], [0, 0, 1.0], [0, 0, 1.0]])
    t = lr.premier_impact(tri, o, d)
    assert abs(t[0] - 2.0) < 1e-12
    assert np.isinf(t[1])               # il s'éloigne
    assert np.isinf(t[2])               # origine sur le plan : rien strictement devant
    assert np.isinf(t[3])               # passe à côté
    # Direction non normalisée : la distance reste euclidienne.
    assert abs(lr.premier_impact(tri, o[:1], 7 * d[:1])[0] - 2.0) < 1e-12


def _sphere(n=64, r=0.5):
    th = np.linspace(0, np.pi, n + 1)
    ph = np.linspace(0, 2 * np.pi, 2 * n + 1)
    T, P = np.meshgrid(th, ph, indexing="ij")
    p = r * np.stack([np.sin(T) * np.cos(P), np.sin(T) * np.sin(P), np.cos(T)], -1)
    tri = []
    for i in range(n):
        for j in range(2 * n):
            a, b, c, d = p[i, j], p[i, j + 1], p[i + 1, j], p[i + 1, j + 1]
            tri += [[a, c, d], [a, d, b]]
    return np.array(tri)


def test_sphere_depuis_le_centre():
    r = 0.5
    tri = _sphere(96, r)
    rng = np.random.default_rng(1)
    d = rng.normal(size=(5000, 3))
    t = lr.premier_impact(tri, np.zeros((5000, 3)), d)
    assert np.isfinite(t).all()
    # Facettes inscrites : la surface est entre r·cos(π/96)² et r (écart relatif < 1,1e-3).
    assert np.all(t <= r + 1e-9) and np.all(t > r * np.cos(np.pi / 96) ** 2)


def test_accord_avec_trimesh_sur_une_soupe():
    import trimesh

    rng = np.random.default_rng(7)
    centres = rng.uniform(-1, 1, size=(3000, 1, 3))
    tri = centres + 0.15 * rng.normal(size=(3000, 3, 3))
    o = rng.uniform(-1.5, 1.5, size=(4000, 3))
    d = rng.normal(size=(4000, 3))
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    t = lr.premier_impact(tri, o, d)
    sommets = tri.reshape(-1, 3)
    m = trimesh.Trimesh(vertices=sommets, faces=np.arange(len(sommets)).reshape(-1, 3), process=False)
    loc, i_r, _ = m.ray.intersects_location(o, d, multiple_hits=True)
    ref = np.full(len(o), np.inf)
    tt = ((loc - o[i_r]) * d[i_r]).sum(axis=1)
    garde = tt > 0
    np.minimum.at(ref, i_r[garde], tt[garde])
    finis = np.isfinite(t) & np.isfinite(ref)
    ecart = np.abs(np.where(finis, t, 0.0) - np.where(finis, ref, 0.0))
    accord = (np.isinf(t) & np.isinf(ref)) | (finis & (ecart < 1e-9))
    # Les seuls désaccords tolérés sont des rayons rasant une arête (tolérance barycentrique de trimesh).
    assert accord.mean() > 0.999
    assert np.isfinite(t).sum() > 1000


def test_memoire_bornee():
    tri = _sphere(160, 0.5)                                   # 102 400 triangles
    rng = np.random.default_rng(3)
    o = rng.uniform(-0.2, 0.2, size=(200_000, 3))
    d = rng.normal(size=(200_000, 3))
    lr.premier_impact(tri[:10], o[:10], d[:10])                 # compilation hors mesure
    avant = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    t = lr.premier_impact(tri, o, d)
    apres = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    assert np.isfinite(t).all()                                 # origines dans une sphère fermée
    assert (apres - avant) / 1024.0 < 1024.0                    # Mo


def test_un_rayon_dans_la_fente_d_une_couture_touche():
    # Deux triangles d'une couture dédoublée, écartés d'un arrondi (1e-17) de part et d'autre du plan x = 0 ;
    # le rayon court exactement dans ce plan : il doit toucher (le défaut de la tête du test du visage).
    e = 1e-17
    tri = np.array([[[-1.0, -1.0, 2.0], [-e, -1.0, 2.0], [-e, 1.0, 2.0]],
                    [[e, -1.0, 2.0], [1.0, -1.0, 2.0], [e, 1.0, 2.0]]])
    t = lr.premier_impact(tri, np.array([[0.0, 0.3, 0.0]]), np.array([[-0.0, 0.0, 1.0]]))
    assert abs(t[0] - 2.0) < 1e-12
