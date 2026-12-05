"""Instrument `juge_3d.normales` : réponses connues, sans carte graphique.

Un modèle identique à sa référence donne 0° ; une carte qui tourne la normale d'un angle connu le fait retrouver ;
une carte cuite depuis la surface fine rapproche de la surface ; sans référence, l'instrument ne conclut pas.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "application" / "python-services"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import normales_cuites as nc  # noqa: E402
from juge_3d import normales  # noqa: E402
from test_normales_cuites import AMPLITUDE as _AMPLITUDE  # noqa: E402
from test_normales_cuites import bosses_x as _bosses_x  # noqa: E402
from test_normales_cuites import glb_de_test as _glb  # noqa: E402
from test_normales_cuites import grille as _grille  # noqa: E402

RAPIDE = {"directions": 6, "resolution": 64, "sous": 2}


def _icosaedre_plat(niveaux: int = 2):
    import trimesh

    m = trimesh.creation.icosphere(subdivisions=niveaux, radius=1.0)
    s0, f0 = np.asarray(m.vertices, np.float64), np.asarray(m.faces, np.int64)
    s = s0[f0.reshape(-1)]
    f = np.arange(len(s)).reshape(-1, 3)
    nf, _ = nc.normales_de_faces(s, f)
    uv = np.column_stack([0.5 + 0.5 * np.arctan2(s[:, 1], s[:, 0]) / np.pi, 0.5 - np.arcsin(np.clip(s[:, 2], -1, 1)) / np.pi])
    return s0, f0, s, f, uv, np.repeat(nf, 3, axis=0)


def test_modele_identique_a_sa_reference_donne_zero(tmp_path):
    s0, f0, s, f, uv, n = _icosaedre_plat()
    livre = _glb(tmp_path / "livre.glb", s, f, uv, n)
    r = normales.mesurer(livre, (s0, f0), **RAPIDE)
    assert r["mesurable"], r.get("motif")
    assert r["sans_carte"]["pixels"] > 2000
    assert r["sans_carte"]["mediane_deg"] < 0.01 and r["sans_carte"]["p95_deg"] < 0.05
    assert r["sans_carte"]["part_au_dela_de_10_deg"] == 0.0
    assert r["carte_de_normales"]["presente"] is False
    assert len(r["par_direction"]) == RAPIDE["directions"]


def test_normale_tournee_d_un_angle_connu_le_retrouve(tmp_path):
    s, f = _grille(9)
    uv = np.column_stack([s[:, 0], 1.0 - s[:, 1]])
    n = np.tile([0.0, 0.0, 1.0], (len(s), 1))
    angle = 20.0
    a = np.radians(angle)
    carte = np.empty((32, 32, 3), dtype=np.uint8)
    carte[:] = nc.coder(np.array([np.sin(a), 0.0, np.cos(a)]))
    livre = _glb(tmp_path / "livre.glb", s, f, uv, n, carte=carte)
    r = normales.mesurer(livre, (s, f), **RAPIDE)
    assert r["mesurable"], r.get("motif")
    assert r["sans_carte"]["mediane_deg"] < 0.01
    # Le codage sur 8 bits arrondit la normale à 1/255 près : moins d'un demi-degré.
    assert abs(r["avec_carte"]["mediane_deg"] - angle) < 0.5
    assert abs(r["avec_carte"]["p95_deg"] - angle) < 0.5
    assert r["gain_de_la_carte_deg"]["mediane"] < -19.0
    assert r["carte_de_normales"]["repere_tangent"] == ["reconstruit (MikkTSpace approché)"]
    # Sur un plan aux UV orthonormées, le repère des dérivées d'écran est le même.
    assert r["ecart_entre_reperes"]["mediane_deg"] < 0.1


def test_echelle_nulle_annule_la_carte(tmp_path):
    s, f = _grille(5)
    uv = np.column_stack([s[:, 0], 1.0 - s[:, 1]])
    n = np.tile([0.0, 0.0, 1.0], (len(s), 1))
    carte = np.empty((16, 16, 3), dtype=np.uint8)
    carte[:] = nc.coder(np.array([np.sin(0.5), 0.0, np.cos(0.5)]))
    livre = _glb(tmp_path / "livre.glb", s, f, uv, n, carte=carte, echelle=0.0)
    r = normales.mesurer(livre, (s, f), **RAPIDE)
    assert r["avec_carte"]["mediane_deg"] < 0.01


def test_tangente_du_fichier_est_lue(tmp_path):
    s, f = _grille(5)
    uv = np.column_stack([s[:, 0], 1.0 - s[:, 1]])
    n = np.tile([0.0, 0.0, 1.0], (len(s), 1))
    carte = np.empty((16, 16, 3), dtype=np.uint8)
    carte[:] = nc.coder(np.array([np.sin(0.3), 0.0, np.cos(0.3)]))
    t = np.tile([0.0, 1.0, 0.0, 1.0], (len(s), 1))
    livre = _glb(tmp_path / "livre.glb", s, f, uv, n, carte=carte, tangentes=t)
    r = normales.mesurer(livre, (s, f), **RAPIDE)
    assert r["carte_de_normales"]["repere_tangent"] == ["TANGENT du fichier"]
    assert abs(r["avec_carte"]["mediane_deg"] - np.degrees(0.3)) < 0.5
    # La tangente du fichier (le long de y) n'est pas celle des dérivées (le long de x) : l'écart entre les deux
    # repères est celui de la rotation de la perturbation, 2 × 0,3 rad au plus.
    assert r["ecart_entre_reperes"]["mediane_deg"] > 10.0


def test_carte_cuite_rapproche_de_la_surface_fine(tmp_path):
    fin_s, fin_f = _grille(161, _bosses_x)
    s, f = _grille(5)
    uv = np.column_stack([s[:, 0], 1.0 - s[:, 1]])
    n = np.tile([0.0, 0.0, 1.0], (len(s), 1))
    cuisson = nc.cuire(s, f, uv, n, (fin_s, fin_f), 128, 128)
    livre = _glb(tmp_path / "cuit.glb", s, f, uv, n, carte=cuisson["carte"], tangentes=cuisson["tangentes"])
    r = normales.mesurer(livre, (fin_s, fin_f), directions=6, resolution=96, sous=2)
    assert r["mesurable"], r.get("motif")
    assert r["sans_carte"]["mediane_deg"] > 5.0
    assert r["avec_carte"]["mediane_deg"] < 0.25 * r["sans_carte"]["mediane_deg"]
    assert r["gain_de_la_carte_deg"]["mediane"] > 4.0
    # L'écart de surface mesuré est l'amplitude des bosses.
    assert abs(r["ecart_de_surface"]["max"] - _AMPLITUDE) < 0.2 * _AMPLITUDE


def test_sans_reference_ne_conclut_pas(tmp_path):
    s, f = _grille(5)
    uv = np.column_stack([s[:, 0], 1.0 - s[:, 1]])
    n = np.tile([0.0, 0.0, 1.0], (len(s), 1))
    livre = _glb(tmp_path / "livre.glb", s, f, uv, n)
    r = normales.mesurer(livre, None, **RAPIDE)
    assert r["mesurable"] is False and "référence" in r["motif"]


def test_reference_qui_ne_se_recale_pas_ne_conclut_pas(tmp_path):
    s, f = _grille(5)
    uv = np.column_stack([s[:, 0], 1.0 - s[:, 1]])
    n = np.tile([0.0, 0.0, 1.0], (len(s), 1))
    livre = _glb(tmp_path / "livre.glb", s, f, uv, n)
    np.savez(tmp_path / "decode.npz", vertices=(s + [0, 0, 3.0]).astype(np.float32), faces=f.astype(np.int32),
             voxel_size=0.01)
    r = normales.mesurer(livre, tmp_path / "decode.npz", **RAPIDE)
    assert r["mesurable"] is False and "pas la surface" in r["motif"]
