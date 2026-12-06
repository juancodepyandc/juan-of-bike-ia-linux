"""Tests à réponse connue du nombre d'enroulement généralisé (`enroulement`) et de son usage par `solide_imprimable`.

Preuve : une sphère fendue sur tout son équateur (deux calottes, une fente de 10 % du rayon, plusieurs pas de grille,
deux bords libres de périmètre π × la taille, trop grands pour être bouchés) — l'extérieur entre par la fente et vide l'objet pour la loi
de l'extérieur seule ; la loi d'enroulement en fait une boule pleine. Contre-preuves : la même sphère dont des faces
sont retournées (orientation incohérente : la loi ne s'applique pas, le fichier est refusé comme avant) ; un bol
(demi-sphère ouverte d'un seul feuillet) — l'enroulement ne sait en faire qu'une lentille dont la face plane est
inventée : refusé.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "application" / "python-services"))

import trimesh  # noqa: E402

import enroulement  # noqa: E402
import solide_imprimable as si  # noqa: E402

BUDGET = 2_000_000 * si.OCTETS_PAR_NOEUD


def _ecrire_glb(chemin: Path, sommets: np.ndarray, faces: np.ndarray) -> Path:
    trimesh.Trimesh(np.asarray(sommets, float), np.asarray(faces, np.int64), process=False).export(str(chemin))
    return chemin


def test_sphere_fermee_un_dedans_zero_dehors_et_approximation_bornee():
    s = trimesh.creation.icosphere(subdivisions=4, radius=1.0)
    q = np.random.default_rng(0).uniform(-1.5, 1.5, (5000, 3))
    r = np.linalg.norm(q, axis=1)
    arbre = enroulement.construire(s.vertices, s.faces)
    exact = enroulement.enroulements(arbre, q, beta=np.inf)
    assert np.allclose(exact[r < 0.98], 1.0, atol=1e-9)
    assert np.allclose(exact[r > 1.02], 0.0, atol=1e-9)
    approche = enroulement.enroulements(arbre, q)
    assert np.abs(approche - exact).max() <= si.ERREUR_D_APPROXIMATION
    # Retournée, la surface compte en négatif.
    assert np.allclose(enroulement.enroulements(arbre, q[r < 0.5], beta=np.inf),
                       -enroulement.enroulements_exacts(s.vertices, s.faces[:, ::-1], q[r < 0.5]))


def test_feuille_ouverte_reste_sous_un_demi():
    """Un disque plat : vu d'un côté, son angle solide est sous 2π, w reste sous 1/2 hors de lui."""
    disque = trimesh.creation.cylinder(radius=1.0, height=0.1, sections=64)
    dessus = disque.faces[disque.triangles_center[:, 2] > 0.049]
    q = np.column_stack([np.zeros(50), np.zeros(50), np.linspace(-0.5, 0.0499, 50)])
    w = enroulement.enroulements_exacts(disque.vertices, dessus, q)
    assert (w < 0.5).all() and (w > 0.0).all()


def test_coherence_d_orientation():
    s = trimesh.creation.icosphere(subdivisions=2)
    assert enroulement.coherence_d_orientation(s.faces)["part_coherente"] == 1.0
    f = s.faces.copy()
    f[:10] = f[:10, ::-1]
    assert enroulement.coherence_d_orientation(f)["part_coherente"] < 1.0


def _sphere_fendue(R: float, demi_fente: float) -> trimesh.Trimesh:
    s = trimesh.creation.icosphere(subdivisions=5, radius=R)
    garde = np.abs(s.triangles_center[:, 2]) > demi_fente
    m = trimesh.Trimesh(s.vertices, s.faces[garde], process=False)
    m.remove_unreferenced_vertices()
    return m


DEMI_FENTE = 0.05


def test_sphere_fendue_sort_pleine(tmp_path, monkeypatch):
    R = 0.05
    demi_fente = DEMI_FENTE * R
    m = _sphere_fendue(R, demi_fente)
    source = _ecrire_glb(tmp_path / "fendue.glb", m.vertices, m.faces)
    r = si.fabriquer(source, tmp_path / "fendue.stl", budget_memoire_octets=BUDGET, tri_visible=False)
    assert r["etapes"]["trous"]["laissees_ouvertes"] == 2               # la fente n'est pas bouchée
    assert r["etapes"]["loi_d_enroulement"]["appliquee"] is True
    assert r["imprimable"], r.get("motif")
    assert r["apres"]["coques"] == 1
    h_m = r["etapes"]["grille"]["pas_mm"] / 1000.0
    pleine = trimesh.creation.icosphere(subdivisions=5, radius=R)
    # Tolérance : face courbe (h²/8R sur l'aire) + la fente, au plus comblée ou creusée sur sa largeur plus une
    # cellule de part et d'autre, sur toute la profondeur de la boule.
    tolerance = (pleine.area * h_m ** 2 / (8 * R) + 2 * math.pi * R * (2 * demi_fente + 2 * h_m) * R) * 1e6
    assert abs(r["volume_cm3"] - pleine.volume * 1e6) <= tolerance, (r["volume_cm3"], pleine.volume * 1e6, tolerance)
    assert r["ecart"]["part_exterieure_perdue"] <= si.PART_PERDUE_MAX
    # Rouge : sans la loi d'enroulement, l'extérieur entre par la fente et le fichier est refusé.
    monkeypatch.setattr(si, "COHERENCE_REQUISE", 2.0)
    r = si.fabriquer(source, tmp_path / "fendue_sans.stl", budget_memoire_octets=BUDGET, tri_visible=False)
    assert r["etapes"]["loi_d_enroulement"]["appliquee"] is False
    assert r["imprimable"] is False and r["sortie"] is None


def test_sphere_fendue_mal_orientee_refusee(tmp_path):
    m = _sphere_fendue(0.05, DEMI_FENTE * 0.05)
    f = m.faces.copy()
    retournees = np.random.default_rng(3).random(len(f)) < 0.3
    f[retournees] = f[retournees][:, ::-1]
    source = _ecrire_glb(tmp_path / "fendue_retournee.glb", m.vertices, f)
    r = si.fabriquer(source, tmp_path / "fendue_retournee.stl", budget_memoire_octets=BUDGET, tri_visible=False)
    assert r["etapes"]["loi_d_enroulement"]["appliquee"] is False
    assert r["imprimable"] is False and r["sortie"] is None


def test_bol_ouvert_refuse(tmp_path):
    """Demi-sphère d'un seul feuillet, ouverte : w ≥ 1/2 n'y décrit qu'une lentille dont la face plane n'est sur
    aucune surface du fichier — matière inventée, refusée."""
    s = trimesh.creation.icosphere(subdivisions=4, radius=0.05)
    garde = s.triangles_center[:, 2] > 0.0
    source = _ecrire_glb(tmp_path / "bol.glb", s.vertices, s.faces[garde])
    r = si.fabriquer(source, tmp_path / "bol.stl", budget_memoire_octets=BUDGET, tri_visible=False)
    assert r["imprimable"] is False and r["sortie"] is None
    assert "solide" in r["motif"] or "mince" in r["motif"], r["motif"]
