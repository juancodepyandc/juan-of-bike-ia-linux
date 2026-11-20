"""Solidité : volume, plaque ou coque — mesurée sur des formes dont la réponse est connue.

Aucune forme ne représente un sujet : ce sont des solides de géométrie élémentaire, construits ici, qui portent
chacun une propriété (fermé, ouvert, mince, embouti, fragmenté). Les mêmes mesures doivent tenir quel que soit
le découpage en triangles et l'indexation des sommets.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import maillage as lecture  # noqa: E402
from juge_3d import solidite  # noqa: E402


def _maillage(sommets, faces) -> lecture.Maillage:
    faces = np.asarray(faces, dtype=np.int64)
    return lecture.Maillage(np.asarray(sommets, dtype=np.float64), faces, np.zeros(len(faces), np.int64))


def _sphere(rayon=1.0, centre=(0.0, 0.0, 0.0), paralleles=24, meridiens=48, jusqu_a=np.pi):
    """Sphère en latitude-longitude, normales vers l'extérieur ; `jusqu_a` < pi laisse une calotte ouverte."""
    theta = np.linspace(0.0, jusqu_a, paralleles + 1)
    phi = np.linspace(0.0, 2 * np.pi, meridiens, endpoint=False)
    t, p = np.meshgrid(theta, phi, indexing="ij")
    sommets = np.stack([np.sin(t) * np.cos(p), np.cos(t), np.sin(t) * np.sin(p)], axis=-1).reshape(-1, 3)
    faces = []
    for i in range(paralleles):
        for j in range(meridiens):
            a, b = i * meridiens + j, i * meridiens + (j + 1) % meridiens
            c, d = a + meridiens, b + meridiens
            faces += [(a, b, d), (a, d, c)]
    return np.asarray(sommets) * rayon + np.asarray(centre), np.asarray(faces)


def _pave(dx, dy, dz, centre=(0.0, 0.0, 0.0)):
    x, y, z = dx / 2, dy / 2, dz / 2
    sommets = np.array([[-x, -y, -z], [x, -y, -z], [x, y, -z], [-x, y, -z],
                        [-x, -y, z], [x, -y, z], [x, y, z], [-x, y, z]]) + np.asarray(centre)
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return sommets, np.asarray(faces)


def _relief(n=96):
    """Hauteur d'un relief fait de bosses et de creux, sur le carré [-1, 1]²."""
    x, y = np.meshgrid(np.linspace(-1, 1, n), np.linspace(-1, 1, n), indexing="ij")
    h = 0.35 * np.exp(-((x - 0.2) ** 2 + (y + 0.1) ** 2) / 0.08) - 0.2 * np.exp(-((x + 0.4) ** 2 + (y - 0.3) ** 2) / 0.05)
    return x, y, h + 0.1 * np.sin(3 * x) * np.cos(2 * y)


def _nappe(x, y, z, vers_le_haut=True):
    n = x.shape[0]
    sommets = np.stack([x, y, z], axis=-1).reshape(-1, 3)
    faces = []
    for i in range(n - 1):
        for j in range(n - 1):
            a, b, c, d = i * n + j, (i + 1) * n + j, (i + 1) * n + j + 1, i * n + j + 1
            faces += [(a, b, c), (a, c, d)] if vers_le_haut else [(a, c, b), (a, d, c)]
    return sommets, np.asarray(faces)


def _fermer(x, y, dessus, dessous):
    """Solide fermé entre deux nappes de même contour (bord cousu)."""
    n = x.shape[0]
    s1, f1 = _nappe(x, y, dessus, True)
    s2, f2 = _nappe(x, y, dessous, False)
    sommets = np.concatenate([s1, s2])
    faces = [f1, f2 + len(s1)]
    contour = ([(0, j) for j in range(n)] + [(i, n - 1) for i in range(1, n)]
               + [(n - 1, j) for j in range(n - 2, -1, -1)] + [(i, 0) for i in range(n - 2, 0, -1)])
    couture = []
    for (i0, j0), (i1, j1) in zip(contour, contour[1:] + contour[:1]):
        a, b = i0 * n + j0, i1 * n + j1
        couture += [(a, b + len(s1), b), (a, a + len(s1), b + len(s1))]
    faces.append(np.asarray(couture))
    return sommets, np.concatenate(faces)


def test_une_sphere_est_un_volume_ferme():
    r = solidite.mesurer(_maillage(*_sphere()))
    assert r["forme"] == "volume"
    assert r["bords"]["aretes_libres"] == 0 and r["bords"]["ouverture"] == 0
    assert r["morceaux"]["nombre"] == 1 and r["morceaux"]["flottants"] == 0
    assert r["interieur_visible"]["part"] < 0.01
    assert 0.6 < r["epaisseur"]["epaisseur_sur_largeur"] < 0.9      # 0,75 pour une boule
    assert r["epaisseur"]["correlation_face_dos"] < -0.9             # le dos s'éloigne quand la face avance


def test_un_cube_de_douze_triangles_se_mesure_comme_un_maillage_dense():
    r = solidite.mesurer(_maillage(*_pave(1, 1, 1)))
    assert r["forme"] == "volume"
    assert r["bords"]["aretes_libres"] == 0
    assert r["interieur_visible"]["part"] < 0.01
    # Vu par un coin, un cube présente un hexagone dont la corde médiane vaut 0,39 fois la largeur : c'est
    # sa direction la plus « mince », très loin du seuil d'une plaque.
    assert r["epaisseur"]["epaisseur_sur_largeur_minimale"] > 0.3
    assert r["epaisseur"]["epaisseur_sur_largeur_maximale"] > 0.9


def test_une_calotte_ouverte_montre_son_interieur():
    r = solidite.mesurer(_maillage(*_sphere(jusqu_a=np.pi / 2)))
    assert r["bords"]["aretes_libres"] > 0
    assert 2.2 < r["bords"]["ouverture"] < 2.8                      # 2,5 pour une demi-sphère
    assert r["interieur_visible"]["pire_vue"]["part"] > 0.9
    assert r["interieur_visible"]["pire_vue"]["regard_depuis"][1] < -0.5   # vue du dessous, côté ouvert
    assert r["forme"] == "coque"


def test_une_feuille_emboutie_fermee_est_une_coque():
    """Le cas de la photo extrudée : surface fermée, sans bord libre, mais dont le dos recopie la face."""
    x, y, h = _relief()
    r = solidite.mesurer(_maillage(*_fermer(x, y, h, h - 0.004)))
    assert r["bords"]["aretes_libres"] == 0, "la coque de l'essai est bien fermée : seul son volume manque"
    assert r["forme"] == "coque"
    assert r["epaisseur"]["correlation_face_dos"] > 0.95
    assert r["epaisseur"]["relief_sur_epaisseur"] > 20
    assert r["epaisseur"]["epaisseur_sur_largeur"] < 0.01


def test_une_plaque_plane_n_est_pas_une_coque():
    r = solidite.mesurer(_maillage(*_pave(2, 2, 0.02)))
    assert r["forme"] == "plaque"
    assert r["epaisseur"]["relief_sur_epaisseur"] < 1


def test_un_bas_relief_sur_une_dalle_reste_un_volume():
    """Relief devant, dos plan, dalle plus épaisse que le relief : une sculpture légitime, pas une coque."""
    x, y, h = _relief()
    r = solidite.mesurer(_maillage(*_fermer(x, y, h, np.full_like(h, -0.8))))
    assert r["forme"] == "volume"
    le_long_du_relief = next(a for a in r["epaisseur"]["axes"] if a["direction"] == [0.0, 0.0, 1.0])
    assert abs(le_long_du_relief["correlation_face_dos"]) < 0.3      # un dos plan ne suit aucun relief
    assert le_long_du_relief["relief_sur_epaisseur"] < 1


def test_un_fragment_separe_par_du_vide_est_flottant_une_piece_posee_ne_l_est_pas():
    corps_s, corps_f = _pave(2, 0.2, 2)                                   # grande table de 12 triangles
    piece_s, piece_f = _sphere(rayon=0.15, centre=(0.3, 0.1 + 0.15, -0.2))   # posée au milieu d'une grande face
    eclat_s, eclat_f = _sphere(rayon=0.05, centre=(0.0, 1.2, 0.0))        # loin au-dessus
    sommets = np.concatenate([corps_s, piece_s, eclat_s])
    faces = np.concatenate([corps_f, piece_f + len(corps_s), eclat_f + len(corps_s) + len(piece_s)])
    r = solidite.mesurer(_maillage(sommets, faces))
    assert r["morceaux"]["nombre"] == 3
    assert r["morceaux"]["flottants"] == 1
    flottants = [m for m in r["morceaux"]["secondaires"] if m["flottant"]]
    assert len(flottants) == 1 and flottants[0]["ecart_relatif"] > 0.1


def test_un_fragment_enferme_dans_le_corps_est_une_inclusion_pas_un_debris():
    corps_s, corps_f = _sphere(rayon=1.0)                                  # volume fermé (un bloc d'ambre)
    dedans_s, dedans_f = _sphere(rayon=0.1, centre=(0.2, 0.1, -0.3))       # pris à l'intérieur
    dehors_s, dehors_f = _sphere(rayon=0.1, centre=(0.0, 1.6, 0.0))        # dans le vide, à côté
    sommets = np.concatenate([corps_s, dedans_s, dehors_s])
    faces = np.concatenate([corps_f, dedans_f + len(corps_s), dehors_f + len(corps_s) + len(dedans_s)])
    m = solidite.mesurer(_maillage(sommets, faces))["morceaux"]
    assert m["nombre"] == 3 and m["inclus"] == 1 and m["flottants"] == 1
    assert m["part_aire_incluse"] == pytest.approx(m["part_aire_flottante"], rel=0.05) and m["part_aire_incluse"] > 0
    # Pour nettoyer un sujet d'un seul tenant, les deux restent des pièces séparées du corps.
    soude = lecture.souder(_maillage(sommets, faces))
    du_corps = len(lecture.souder(_maillage(corps_s, corps_f)).faces)
    assert int(solidite.faces_flottantes(soude).sum()) == len(soude.faces) - du_corps > 0


def test_un_fragment_dans_un_creux_ouvert_reste_un_debris_flottant():
    cloche_s, cloche_f = _sphere(rayon=1.0, jusqu_a=0.5 * np.pi)           # demi-sphère ouverte vers le bas
    eclat_s, eclat_f = _sphere(rayon=0.08, centre=(0.0, 0.45, 0.0))        # sous la cloche, visible par l'ouverture
    sommets = np.concatenate([cloche_s, eclat_s])
    faces = np.concatenate([cloche_f, eclat_f + len(cloche_s)])
    m = solidite.mesurer(_maillage(sommets, faces))["morceaux"]
    assert m["flottants"] == 1 and m["inclus"] == 0


@pytest.mark.parametrize("paralleles,meridiens", [(8, 12), (64, 128)])
def test_la_mesure_ne_depend_pas_du_decoupage(paralleles, meridiens):
    r = solidite.mesurer(_maillage(*_sphere(paralleles=paralleles, meridiens=meridiens)))
    assert r["forme"] == "volume"
    assert r["interieur_visible"]["part"] < 0.01
    assert 0.6 < r["epaisseur"]["epaisseur_sur_largeur"] < 0.9


def test_la_mesure_ne_depend_pas_de_l_indexation():
    """Un maillage texturé dédouble ses sommets aux coutures : la soupe de triangles donne les mêmes mesures."""
    sommets, faces = _sphere()
    soupe = _maillage(sommets[faces].reshape(-1, 3), np.arange(len(faces) * 3).reshape(-1, 3))
    r = solidite.mesurer(soupe)
    assert r["sommets_fichier"] == len(faces) * 3 and r["sommets_soudes"] < len(sommets) + 1
    assert r["bords"]["aretes_libres"] == 0
    assert r["morceaux"]["nombre"] == 1
    assert r["forme"] == "volume"


def test_un_fichier_sans_triangle_n_est_jamais_un_succes():
    r = solidite.mesurer(_maillage(np.zeros((0, 3)), np.zeros((0, 3))))
    assert r["mesurable"] is False and r["forme"] == "vide"


def test_lecture_d_un_glb_avec_transformation_de_noeud(tmp_path):
    """Le fichier est mesuré tel qu'un viewer l'affiche : la mise à l'échelle du nœud est appliquée."""
    import trimesh

    sommets, faces = _pave(1, 1, 1)
    scene = trimesh.Scene()
    transformation = np.diag([2.0, 0.02, 2.0, 1.0])
    scene.add_geometry(trimesh.Trimesh(sommets, faces, process=False), transform=transformation)
    chemin = tmp_path / "plaque.glb"
    chemin.write_bytes(scene.export(file_type="glb"))
    r = solidite.mesurer(chemin)
    assert r["forme"] == "plaque"
    assert sorted(round(v, 2) for v in r["etendue"]) == [0.02, 2.0, 2.0]
