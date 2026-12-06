"""Aptitude à l'impression 3D — mesurée sur des solides dont la réponse est connue.

Aucune forme ne représente un sujet : des pavés, des prismes et des pyramides, construits ici, portent chacun
une propriété (fermé, ouvert, arête multiple, nœud papillon, retourné, creux, chevauchant, en porte-à-faux,
instable, mince). Les mêmes mesures doivent tenir quel que soit le découpage en triangles, l'indexation, l'unité
du fichier et la rotation autour de la verticale.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import impression  # noqa: E402
from juge_3d import maillage as lecture  # noqa: E402


def _maillage(sommets, faces) -> lecture.Maillage:
    faces = np.asarray(faces, dtype=np.int64)
    return lecture.Maillage(np.asarray(sommets, dtype=np.float64), faces, np.zeros(len(faces), np.int64))


def _pave(dx, dy, dz, centre=(0.0, 0.0, 0.0)):
    """Pavé de douze triangles, normales vers l'extérieur."""
    x, y, z = dx / 2, dy / 2, dz / 2
    sommets = np.array([[-x, -y, -z], [x, -y, -z], [x, y, -z], [-x, y, -z],
                        [-x, -y, z], [x, -y, z], [x, y, z], [-x, y, z]]) + np.asarray(centre)
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return sommets, np.asarray(faces)


def _unir(*morceaux):
    sommets, faces, decalage = [], [], 0
    for s, f in morceaux:
        sommets.append(np.asarray(s, dtype=np.float64))
        faces.append(np.asarray(f, dtype=np.int64) + decalage)
        decalage += len(s)
    return np.concatenate(sommets), np.concatenate(faces)


def _depuis_manifold(m):
    maillage = m.to_mesh64()
    return np.asarray(maillage.vert_properties)[:, :3].astype(np.float64), np.asarray(maillage.tri_verts, np.int64)


def _prisme(polygone, profondeur=1.0):
    """Polygone du plan (x, y) extrudé le long de z, centré en z : y est la hauteur."""
    import manifold3d

    m = manifold3d.CrossSection([np.asarray(polygone, dtype=np.float64)]).extrude(profondeur)
    sommets, faces = _depuis_manifold(m)
    return sommets - np.array([0.0, 0.0, profondeur / 2]), faces


def _enveloppe(points):
    import manifold3d

    return _depuis_manifold(manifold3d.Manifold.hull_points(np.asarray(points, dtype=np.float64)))


# T posé sur son pied : pied 1 × 2, barre 3 × 1, profondeur 1. Aire 22 ; dessous de barre hors pied : 2.
T = [(-0.5, 0), (0.5, 0), (0.5, 2), (1.5, 2), (1.5, 3), (-1.5, 3), (-1.5, 2), (-0.5, 2)]


def _rotation_y(angle):
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


# --------------------------------------------------------------------------- cas connus

def test_un_cube_est_un_solide_ferme_d_epaisseur_et_de_volume_exacts():
    r = impression.mesurer(_maillage(*_pave(1, 1, 1)), plus_grande_dimension_mm=20)
    assert r["mesurable"] is True
    e = r["etancheite"]
    assert e["aretes_libres"] == e["aretes_multiples"] == e["sommets_non_varietes"] == 0
    assert e["part_aire_a_retourner"] == 0 and e["solide_ferme_oriente"] is True
    assert e["volume_signe_relatif"] == pytest.approx(1.0, abs=1e-12)
    v = r["matiere"]["volume"]
    assert v["volume_relatif"] == pytest.approx(1.0, abs=1e-12) and v["remplissage_de_la_boite"] == pytest.approx(1.0)
    assert v["volume_integre_relatif"] == pytest.approx(1.0, rel=0.02)
    assert v["cm3"]["valeur"] == pytest.approx(8.0)                    # 20 mm de côté
    assert r["matiere"]["aire_relative"] == pytest.approx(6.0)
    p = r["epaisseur_de_paroi"]
    assert p["mesurable"] and p["part_aire_mesuree"] == 1.0
    assert p["centile_1"] == pytest.approx(1.0, abs=1e-9) and p["mediane"] == pytest.approx(1.0, abs=1e-9)
    assert p["millimetres"]["centile_1"] == pytest.approx(20.0, abs=1e-6)
    vides = r["largeur_des_vides"]                                     # rien en face d'une paroi extérieure
    assert vides["mesurable"] is True and vides["part_aire_face_a_une_paroi"] == 0
    assert vides["mediane"] is None and vides["distribution"]["mesurable"] is False
    assert r["auto_intersections"]["paires_qui_se_coupent"] == 0
    assert r["auto_intersections"]["part_aire_enfouie"] == 0
    pf = r["porte_a_faux"]
    assert all(v == 0 for v in pf["part_aire"].values())               # la face du dessous est posée
    assert pf["ilots_suspendus"] == 0
    q = r["equilibre"]
    assert q["aire_contact_sur_emprise"] == pytest.approx(1.0)
    assert q["centre_de_masse"]["dans_l_appui"] is True
    assert q["centre_de_masse"]["marge_relative"] == pytest.approx(0.5)
    assert q["centre_de_masse"]["angle_de_basculement_deg"] == pytest.approx(45.0)
    assert r["cavites"]["nombre"] == 0 and r["coques"]["nombre"] == 1 and r["coques"]["fermees"] == 1


def test_un_cube_prive_d_une_face_est_ouvert_et_n_enferme_aucun_volume():
    sommets, faces = _pave(1, 1, 1)
    r = impression.mesurer(_maillage(sommets, faces[2:]))
    e = r["etancheite"]
    assert e["aretes_libres"] == 4 and e["longueur_libre_relative"] == pytest.approx(4.0)
    assert e["ferme"] is False and e["solide_ferme_oriente"] is False
    assert r["matiere"]["volume"]["mesurable"] is False and "ouverte" in r["matiere"]["volume"]["motif"]
    assert r["equilibre"]["centre_de_masse"]["mesurable"] is False
    assert r["cavites"]["mesurable"] is False and r["coques"]["emboitement"]["mesurable"] is False
    assert r["coques"]["part_aire_des_coques_fermees"] == 0
    # Les grandeurs de surface restent mesurées.
    assert r["matiere"]["aire_relative"] == pytest.approx(5.0)
    assert r["porte_a_faux"]["mesurable"] is True and r["finesse"]["arete_mediane_relative"] > 0


def test_deux_cubes_qui_partagent_une_arete_ont_une_arete_multiple():
    r = impression.mesurer(_maillage(*_unir(_pave(1, 1, 1), _pave(1, 1, 1, centre=(1, 1, 0)))))
    e = r["etancheite"]
    assert e["aretes_multiples"] == 1 and e["aretes_libres"] == 0
    assert e["solide_ferme_oriente"] is False
    assert r["matiere"]["volume"]["volume_relatif"] * 2 ** 3 == pytest.approx(2.0)     # taille 2


def test_deux_tetraedres_joints_par_un_sommet_forment_un_noeud_papillon():
    a = _enveloppe([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)])
    b = _enveloppe([(0, 0, 0), (-1, 0, 0), (0, -1, 0), (0, 0, -1)])
    r = impression.mesurer(_maillage(*_unir(a, b)))
    assert r["etancheite"]["sommets_non_varietes"] == 1
    assert r["etancheite"]["aretes_multiples"] == 0 and r["etancheite"]["aretes_libres"] == 0
    assert r["coques"]["nombre"] == 2 and r["coques"]["fermees"] == 2


def test_un_cube_retourne_a_un_volume_negatif():
    sommets, faces = _pave(1, 1, 1)
    r = impression.mesurer(_maillage(sommets, faces[:, ::-1]))
    assert r["etancheite"]["volume_signe_relatif"] == pytest.approx(-1.0)
    assert r["etancheite"]["part_aire_a_retourner"] == 0                 # cohérent, mais tout entier à l'envers
    assert r["etancheite"]["solide_ferme_oriente"] is False
    assert r["coques"]["emboitement"]["retournees_isolees"] == 1


def test_une_face_retournee_se_lit_dans_l_orientation():
    sommets, faces = _pave(1, 1, 1)
    faces = faces.copy()
    faces[0] = faces[0][::-1]
    e = impression.mesurer(_maillage(sommets, faces))["etancheite"]
    assert e["paires_voisines_incoherentes"] == 3
    assert e["part_aire_a_retourner"] == pytest.approx(0.5 / 6)


def test_un_cube_creux_a_une_paroi_et_une_cavite_exactes():
    exterieur = _pave(2, 2, 2)
    s, f = _pave(1.6, 1.6, 1.6)
    r = impression.mesurer(_maillage(*_unir(exterieur, (s, f[:, ::-1]))), plus_grande_dimension_mm=100)
    c = r["coques"]["emboitement"]
    assert r["coques"]["fermees"] == 2 and c["emboitees"] == 1 and c["cavites"] == 1
    assert c["matiere_redondante"] == 0
    cav = r["cavites"]
    assert cav["nombre"] == 1
    assert cav["volume_relatif"] * 8 == pytest.approx(1.6 ** 3)
    assert cav["part_du_volume_enveloppe"] == pytest.approx(1.6 ** 3 / 8)
    assert cav["cm3"]["valeur"] == pytest.approx((80 ** 3) / 1000)      # 2 unités = 100 mm : 1,6 = 80 mm
    assert r["matiere"]["volume"]["volume_relatif"] * 8 == pytest.approx(8 - 1.6 ** 3)
    p = r["epaisseur_de_paroi"]
    assert p["centile_1"] == pytest.approx(0.1) and p["centile_5"] == pytest.approx(0.1)
    assert p["mediane"] == pytest.approx(0.1)
    assert p["millimetres"]["mediane"] == pytest.approx(10.0)
    assert p["part_sous_fraction_de_taille"]["0.05"] == 0 and p["part_sous_fraction_de_taille"]["0.02"] == 0
    v = r["largeur_des_vides"]
    assert v["mediane"] == pytest.approx(0.8)                            # la cavité, d'une paroi à l'autre
    assert v["part_aire_face_a_une_paroi"] == pytest.approx(1.6 ** 2 / (4 + 1.6 ** 2), rel=0.03)
    # Le plafond de la cavité descend : c'est un porte-à-faux, le plancher n'est pas un îlot.
    assert r["porte_a_faux"]["part_aire"]["45"] == pytest.approx(1.6 ** 2 / (24 + 6 * 1.6 ** 2))
    assert r["porte_a_faux"]["ilots_suspendus"] == 0


def test_un_cube_dans_un_cube_est_de_la_matiere_redondante():
    r = impression.mesurer(_maillage(*_unir(_pave(2, 2, 2), _pave(1, 1, 1))))
    c = r["coques"]["emboitement"]
    assert c["matiere_redondante"] == 1 and c["cavites"] == 0
    assert c["volume_redondant_relatif"] * 8 == pytest.approx(1.0)
    assert r["matiere"]["volume"]["volume_relatif"] * 8 == pytest.approx(8.0)   # compté une fois
    assert r["etancheite"]["volume_signe_relatif"] * 8 == pytest.approx(9.0)    # le flux le compte deux fois
    assert r["porte_a_faux"]["ilots_suspendus"] == 0                  # le cube intérieur ne pend pas dans le vide


def test_deux_cubes_qui_se_chevauchent():
    r = impression.mesurer(_maillage(*_unir(_pave(1, 1, 1), _pave(1, 1, 1, centre=(0.4, 0.4, 0.4)))))
    a = r["auto_intersections"]
    assert a["paires_qui_se_coupent"] > 0 and a["entre_coques"] == a["paires_qui_se_coupent"]
    assert a["dans_une_meme_coque"] == 0
    assert a["longueur_de_coupe_relative"] * 1.4 == pytest.approx(6 * 0.6)       # six segments de 0,6
    # Faces de chaque cube prises dans l'autre : 2 × 3 × 0,6² sur une aire de 12.
    assert a["part_aire_enfouie"] == pytest.approx(2 * 3 * 0.36 / 12, abs=0.01)
    ch = r["coques"]["chevauchements"]
    assert ch["paires_de_coques_qui_se_coupent"] == 1 and ch["paires_fermees_mesurees"] == 1
    assert ch["volume_commun_relatif"] * 1.4 ** 3 == pytest.approx(0.216)
    v = r["matiere"]["volume"]
    assert v["volume_relatif"] * 1.4 ** 3 == pytest.approx(2 - 0.216)
    assert ch["part_du_volume_commun"] == pytest.approx(0.216 / (2 - 0.216))
    assert v["volume_integre_relatif"] * 1.4 ** 3 == pytest.approx(2 - 0.216, rel=0.02)
    assert v["part_comptee_plusieurs_fois_integree"] == pytest.approx(0.216 / (2 - 0.216), rel=0.05)


def test_une_coque_qui_se_traverse_est_mesuree_par_integration():
    """Un seul tenant : un cube et sa copie tournée de 45° autour d'une arête commune, qui le traverse."""
    s, f = _pave(1, 1, 1, centre=(0.5, 0.5, 0.5))
    c, si = np.cos(np.pi / 4), np.sin(np.pi / 4)
    tourne = s @ np.array([[c, -si, 0], [si, c, 0], [0, 0, 1]]).T
    r = impression.mesurer(_maillage(*_unir((s, f), (tourne, f))))
    a = r["auto_intersections"]
    assert r["coques"]["nombre"] == 1 and a["dans_une_meme_coque"] > 0
    assert r["etancheite"]["aretes_multiples"] == 1
    v = r["matiere"]["volume"]
    assert v["methode"].startswith("intégré")
    taille3 = r["dimensions"]["taille_fichier"] ** 3
    commun = np.sqrt(2) - 1                                              # carré ∩ carré tourné de 45°
    assert v["volume_relatif"] * taille3 == pytest.approx(2 - commun, rel=0.02)
    assert v["part_comptee_plusieurs_fois_integree"] == pytest.approx(commun / (2 - commun), rel=0.05)
    assert r["etancheite"]["volume_signe_relatif"] * taille3 == pytest.approx(2.0)   # le flux compte deux fois


def test_la_part_de_porte_a_faux_d_un_t_est_exacte():
    r = impression.mesurer(_maillage(*_prisme(T)))
    pf = r["porte_a_faux"]
    for angle in ("30", "45", "60"):
        assert pf["part_aire"][angle] == pytest.approx(2 / 22)
    assert pf["ilots_suspendus"] == 0                                    # la barre rejoint le pied dans sa couche
    axiales = {tuple(m["vertical"]): m for m in pf["orientations_axiales"]}
    assert axiales[(0.0, -1.0, 0.0)]["part_aire"]["45"] == 0              # renversé, la barre posée à plat
    assert pf["orientation_la_moins_en_porte_a_faux"]["part_aire"]["45"] == 0
    assert r["equilibre"]["centre_de_masse"]["dans_l_appui"] is True


def test_un_crochet_qui_pend_est_un_ilot_suspendu():
    crochet = [(0, 0), (1, 0), (1, 3), (2.5, 3), (2.5, 1.5), (3, 1.5), (3, 4), (0, 4)]
    r = impression.mesurer(_maillage(*_prisme(crochet)))
    pf = r["porte_a_faux"]
    assert pf["ilots_suspendus"] == 1
    ilot = pf["ilots_detail"][0]
    assert ilot["hauteur_relative"] == pytest.approx(1.5 / 4)
    assert ilot["persistance_relative"] == pytest.approx(1.5 / 4)        # du bas du crochet au dessous du bras


def test_un_fragment_au_dessus_du_plateau_est_un_ilot_jamais_rattache():
    r = impression.mesurer(_maillage(*_unir(_pave(1, 1, 1), _pave(0.2, 0.2, 0.2, centre=(2, 1, 0)))))
    pf = r["porte_a_faux"]
    assert pf["ilots_suspendus"] == 1 and pf["ilots_detail"][0]["jamais_rattache"] is True


def test_une_pyramide_sur_sa_pointe_tient_sur_un_point():
    pyramide = _enveloppe([(0, 0, 0), (0.5, 1, 0.5), (-0.5, 1, 0.5), (-0.5, 1, -0.5), (0.5, 1, -0.5)])
    r = impression.mesurer(_maillage(*pyramide))
    q = r["equilibre"]
    assert q["aire_contact_sur_emprise"] < 1e-4
    assert q["diametre_appui_relatif"] < 0.01
    assert q["centre_de_masse"]["hauteur_relative"] == pytest.approx(0.75)
    assert abs(q["centre_de_masse"]["angle_de_basculement_deg"]) < 0.5
    # Les faces latérales sont raides : leur normale ne descend que de atan(0,5) = 26,6° sous l'horizontale.
    assert r["porte_a_faux"]["part_aire"]["30"] == 0
    # Écrasée (hauteur 0,25), la normale descend de atan(2) = 63,4° : toute la surface latérale pend.
    plate = _enveloppe([(0, 0, 0), (0.5, 0.25, 0.5), (-0.5, 0.25, 0.5), (-0.5, 0.25, -0.5), (0.5, 0.25, -0.5)])
    laterale = 4 * 0.5 * np.hypot(0.25, 0.5)
    pf = impression.mesurer(_maillage(*plate))["porte_a_faux"]["part_aire"]
    assert pf["30"] == pf["60"] == pytest.approx(laterale / (laterale + 1))
    # Posée sur sa base, la même pyramide est stable.
    r = impression.mesurer(_maillage(*pyramide), vertical=(0, -1, 0))
    assert r["equilibre"]["aire_contact_sur_emprise"] == pytest.approx(1.0)
    assert r["equilibre"]["centre_de_masse"]["angle_de_basculement_deg"] > 30


def test_un_objet_dont_le_centre_de_masse_sort_de_l_appui_bascule():
    """Un L : pied étroit, long bras d'un seul côté."""
    l_ = [(0, 0), (0.2, 0), (0.2, 1), (2, 1), (2, 1.2), (0, 1.2)]
    q = impression.mesurer(_maillage(*_prisme(l_)))["equilibre"]["centre_de_masse"]
    assert q["dans_l_appui"] is False and q["angle_de_basculement_deg"] < 0


def test_une_plaque_mince_a_l_epaisseur_connue():
    r = impression.mesurer(_maillage(*_pave(2, 0.02, 2)), plus_grande_dimension_mm=100)
    p = r["epaisseur_de_paroi"]
    assert p["mediane"] == pytest.approx(0.01) and p["centile_1"] == pytest.approx(0.01)
    assert p["millimetres"]["mediane"] == pytest.approx(1.0)
    assert p["part_sous_fraction_de_taille"]["0.02"] == pytest.approx(8 / 8.16, abs=0.01)
    assert p["millimetres"]["part_sous"]["2"] == pytest.approx(8 / 8.16, abs=0.01)


def test_lecture_stl_binaire_et_texte_identiques(tmp_path):
    import trimesh

    maillage = trimesh.Trimesh(*_prisme(T), process=False)
    binaire, texte = tmp_path / "t_binaire.stl", tmp_path / "t_texte.stl"
    binaire.write_bytes(maillage.export(file_type="stl"))
    texte.write_text(maillage.export(file_type="stl_ascii"))
    assert texte.read_text(encoding="utf-8").startswith("solid")
    rb, rt = impression.mesurer(binaire), impression.mesurer(texte)
    assert rb["mesurable"] and rt["mesurable"]
    for r in (rb, rt):
        assert r["etancheite"]["solide_ferme_oriente"] is True
        assert r["porte_a_faux"]["part_aire"]["45"] == pytest.approx(2 / 22, rel=1e-5)
    assert rb["matiere"]["volume"]["volume_relatif"] == pytest.approx(rt["matiere"]["volume"]["volume_relatif"],
                                                                      rel=1e-6)
    assert rb["epaisseur_de_paroi"]["mediane"] == pytest.approx(rt["epaisseur_de_paroi"]["mediane"], rel=1e-5)


def test_lecture_d_un_glb_avec_transformation_de_noeud(tmp_path):
    import trimesh

    scene = trimesh.Scene()
    scene.add_geometry(trimesh.Trimesh(*_pave(1, 1, 1), process=False), transform=np.diag([2.0, 0.02, 2.0, 1.0]))
    chemin = tmp_path / "plaque.glb"
    chemin.write_bytes(scene.export(file_type="glb"))
    r = impression.mesurer(chemin)
    assert r["dimensions"]["hauteur_relative"] == pytest.approx(0.01)
    assert r["epaisseur_de_paroi"]["mediane"] == pytest.approx(0.01)


# --------------------------------------------------------------------------- invariances

def _essentiel(r):
    return {"volume": r["matiere"]["volume"]["volume_relatif"], "aire": r["matiere"]["aire_relative"],
            "epaisseur": r["epaisseur_de_paroi"]["mediane"], "epaisseur_1": r["epaisseur_de_paroi"]["centile_1"],
            "porte_a_faux": r["porte_a_faux"]["part_aire"]["45"],
            "angle": r["equilibre"]["centre_de_masse"]["angle_de_basculement_deg"],
            "contact": r["equilibre"]["aire_contact_sur_emprise"]}


def test_la_mesure_ne_depend_pas_du_decoupage():
    import trimesh

    grossier = impression.mesurer(_maillage(*_prisme(T)))
    fin = trimesh.Trimesh(*_prisme(T), process=False).subdivide().subdivide().subdivide()
    raffine = impression.mesurer(_maillage(fin.vertices, fin.faces))
    assert raffine["lecture"]["faces"] >= 50 * grossier["lecture"]["faces"]
    for cle, valeur in _essentiel(grossier).items():
        assert _essentiel(raffine)[cle] == pytest.approx(valeur, rel=0.05, abs=1e-9), cle
    # Les arêtes, elles, raccourcissent : c'est ce que la finesse mesure.
    assert raffine["finesse"]["arete_mediane_relative"] < grossier["finesse"]["arete_mediane_relative"] / 4


def test_un_ilot_reste_un_ilot_quand_on_raffine():
    import trimesh

    crochet = [(0, 0), (1, 0), (1, 3), (2.5, 3), (2.5, 1.5), (3, 1.5), (3, 4), (0, 4)]
    fin = trimesh.Trimesh(*_prisme(crochet), process=False).subdivide().subdivide().subdivide()
    pf = impression.mesurer(_maillage(fin.vertices, fin.faces))["porte_a_faux"]
    assert pf["ilots_suspendus"] == 1
    assert pf["ilots_detail"][0]["persistance_relative"] == pytest.approx(1.5 / 4)


def test_doubler_la_cadence_d_echantillonnage_ne_change_pas_la_mesure(monkeypatch):
    croise = _maillage(*_unir(_pave(1, 1, 1), _pave(1, 1, 1, centre=(0.4, 0.4, 0.4))))
    creux = _maillage(*_unir(_pave(2, 2, 2), (_pave(1.2, 1.2, 1.2)[0], _pave(1.2, 1.2, 1.2)[1][:, ::-1])))
    avant = [impression.mesurer(m) for m in (croise, creux)]
    monkeypatch.setattr(impression, "POINTS_DE_PAROI", 2 * impression.POINTS_DE_PAROI)
    monkeypatch.setattr(impression, "RESOLUTION_TRAME", 2 * impression.RESOLUTION_TRAME)
    apres = [impression.mesurer(m) for m in (croise, creux)]
    for r0, r1 in zip(avant, apres):
        assert r1["epaisseur_de_paroi"]["echantillons"] == 2 * r0["epaisseur_de_paroi"]["echantillons"]
        for section, cle in (("auto_intersections", "part_aire_enfouie"), ("epaisseur_de_paroi", "mediane"),
                             ("epaisseur_de_paroi", "centile_1"), ("largeur_des_vides", "part_aire_face_a_une_paroi")):
            if r0[section][cle]:
                assert r1[section][cle] == pytest.approx(r0[section][cle], rel=0.05), (section, cle)
        assert r1["matiere"]["volume"]["volume_integre_relatif"] == pytest.approx(
            r0["matiere"]["volume"]["volume_integre_relatif"], rel=0.05)


def test_des_surfaces_degenerees_se_mesurent_sans_erreur():
    """Un triangle ou une feuille ne décrivent aucun solide : l'aptitude n'est pas mesurable, mais les sections
    disent ce qu'est la surface, sans exception."""
    triangle = impression.mesurer(_maillage([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)]))
    assert triangle["mesurable"] is False and "aucun solide" in triangle["motif"]
    assert triangle["etancheite"]["aretes_libres"] == 3
    assert triangle["matiere"]["volume"]["mesurable"] is False
    assert triangle["equilibre"]["mesurable"] is False                  # emprise d'aire nulle, aucune masse
    carre = impression.mesurer(_maillage([(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)], [(0, 2, 1), (0, 3, 2)]))
    assert carre["mesurable"] is False and carre["dimensions"]["hauteur_relative"] == 0
    assert carre["epaisseur_de_paroi"]["mesurable"] is False            # une feuille n'a pas de paroi opposée
    assert carre["porte_a_faux"]["part_aire"]["45"] == 0                 # posée à plat
    # Ouvert mais épais : un cube privé d'une face reste une pièce dont les parois se mesurent.
    s, f = _pave(1, 1, 1)
    assert impression.mesurer(_maillage(s, f[2:]))["mesurable"] is True


def test_la_mesure_ne_depend_pas_de_l_indexation():
    sommets, faces = _prisme(T)
    soupe = _maillage(sommets[faces].reshape(-1, 3), np.arange(len(faces) * 3).reshape(-1, 3))
    r, ref = impression.mesurer(soupe), impression.mesurer(_maillage(sommets, faces))
    assert r["lecture"]["sommets_fichier"] == 3 * len(faces) and r["etancheite"]["aretes_libres"] == 0
    assert _essentiel(r) == pytest.approx(_essentiel(ref))


def test_la_mesure_ne_depend_pas_de_l_unite():
    sommets, faces = _prisme(T)
    metre = impression.mesurer(_maillage(sommets, faces), plus_grande_dimension_mm=60)
    milli = impression.mesurer(_maillage(sommets * 1000.0, faces), plus_grande_dimension_mm=60)
    assert _essentiel(milli) == pytest.approx(_essentiel(metre), rel=1e-6)
    assert milli["epaisseur_de_paroi"]["millimetres"]["mediane"] == pytest.approx(
        metre["epaisseur_de_paroi"]["millimetres"]["mediane"], rel=1e-6)
    assert milli["matiere"]["volume"]["cm3"]["valeur"] == pytest.approx(metre["matiere"]["volume"]["cm3"]["valeur"])
    # Barre de 3 = 60 mm : profondeur 20 mm, volume 5 × 20³ mm³ = 40 cm³.
    assert metre["matiere"]["volume"]["cm3"]["valeur"] == pytest.approx(40.0)
    sans = impression.mesurer(_maillage(sommets, faces))
    assert sans["epaisseur_de_paroi"]["millimetres"]["mesurable"] is False
    assert sans["matiere"]["volume"]["cm3"]["mesurable"] is False


def test_la_mesure_ne_depend_pas_d_une_rotation_autour_de_la_verticale():
    sommets, faces = _prisme(T)
    tourne = sommets @ _rotation_y(np.radians(30)).T + np.array([5.0, 0.0, -3.0])
    r, ref = impression.mesurer(_maillage(tourne, faces)), impression.mesurer(_maillage(sommets, faces))
    assert _essentiel(r) == pytest.approx(_essentiel(ref), rel=1e-4, abs=1e-9)
    assert r["dimensions"]["longueur_relative"] == pytest.approx(ref["dimensions"]["longueur_relative"])
    assert r["porte_a_faux"]["ilots_suspendus"] == ref["porte_a_faux"]["ilots_suspendus"]


# --------------------------------------------------------------------------- données absentes ou illisibles

def test_un_fichier_absent_vide_ou_corrompu_n_est_jamais_un_succes(tmp_path):
    vide = tmp_path / "vide.stl"
    vide.write_bytes(b"")
    corrompu = tmp_path / "corrompu.glb"
    corrompu.write_bytes(b"glTF\x02\x00\x00\x00" + b"\xff" * 40)
    bruit = tmp_path / "bruit.stl"
    bruit.write_bytes(bytes(range(256)) * 4)
    tronque = tmp_path / "tronque.glb"
    import trimesh
    tronque.write_bytes(trimesh.Scene(trimesh.Trimesh(*_pave(1, 1, 1))).export(file_type="glb")[:60])
    for chemin in (tmp_path / "absent.glb", vide, corrompu, bruit, tronque, tmp_path):
        r = impression.mesurer(chemin)
        assert r["mesurable"] is False and r["motif"], chemin


def test_des_valeurs_non_finies_sont_refusees():
    sommets, faces = _pave(1, 1, 1)
    sommets = sommets.copy()
    sommets[3, 1] = np.nan
    r = impression.mesurer(_maillage(sommets, faces))
    assert r["mesurable"] is False and "finies" in r["motif"]
    assert impression.mesurer(_maillage(np.zeros((0, 3)), np.zeros((0, 3))))["mesurable"] is False
    assert impression.mesurer(_maillage(*_pave(1, 1, 1)), vertical=(0, 0, 0))["mesurable"] is False
    r = impression.mesurer(_maillage(*_pave(1, 1, 1)), plus_grande_dimension_mm=float("nan"))
    assert r["mesurable"] is True and r["dimensions"]["millimetres"]["mesurable"] is False


def test_deux_cubes_accoles_par_une_face_commune_font_un_seul_solide():
    """La face commune est écrite deux fois, une par cube et en sens contraires : elle s'annule. Le solide est
    le pavé 2 × 1 × 1, mesuré exactement ; le fichier, lui, garde ses arêtes multiples."""
    s, f = _pave(1, 1, 1)
    miroir = (s * np.array([-1.0, 1.0, 1.0]) + np.array([1.0, 0.0, 0.0]), f[:, ::-1])
    r = impression.mesurer(_maillage(*_unir((s, f), miroir)))
    assert r["lecture"]["faces_confondues_retirees"] == 4
    v = r["matiere"]["volume"]
    assert v["methode"].startswith("exact") and v["volume_relatif"] * 8 == pytest.approx(2.0)
    assert r["matiere"]["aire_relative"] * 4 == pytest.approx(10.0)
    assert r["epaisseur_de_paroi"]["part_sous_fraction_de_taille"]["0.1"] == 0
    assert r["etancheite"]["aretes_multiples"] > 0 and r["etancheite"]["solide_ferme_oriente"] is False


def test_un_stl_binaire_tronque_dit_qu_il_est_tronque(tmp_path):
    import trimesh

    octets = trimesh.Trimesh(*_pave(1, 1, 1), process=False).export(file_type="stl")
    chemin = tmp_path / "coupe.stl"
    chemin.write_bytes(octets[:683])
    r = impression.mesurer(chemin)
    assert r["mesurable"] is False and "tronqué" in r["motif"]


def test_la_verticale_par_defaut_d_un_stl_est_declaree(tmp_path):
    import trimesh

    chemin = tmp_path / "t.stl"
    chemin.write_bytes(trimesh.Trimesh(*_prisme(T), process=False).export(file_type="stl"))
    par_defaut = impression.mesurer(chemin)
    assert par_defaut["dimensions"]["origine_de_la_verticale"].startswith("par défaut")
    assert any("STL" in l and "Z haut" in l for l in par_defaut["limites"])
    donnee = impression.mesurer(chemin, vertical=(0, 1, 0))
    assert donnee["dimensions"]["origine_de_la_verticale"] == "donnée par l'appelant"
    assert not any("Z haut" in l for l in donnee["limites"])
    assert donnee["porte_a_faux"]["part_aire"] == par_defaut["porte_a_faux"]["part_aire"]


def test_un_glb_dont_un_noeud_a_deux_parents_n_est_pas_mesure(tmp_path):
    import json
    import struct

    s, f = _pave(1, 1, 1)
    p = np.asarray(s, "<f4").tobytes()
    i = np.asarray(f, "<u4").tobytes()
    g = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0, 1]}],
         "nodes": [{"children": [2]}, {"children": [2]}, {"mesh": 0}],
         "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
         "accessors": [{"bufferView": 0, "componentType": 5126, "count": 8, "type": "VEC3"},
                       {"bufferView": 1, "componentType": 5125, "count": 36, "type": "SCALAR"}],
         "bufferViews": [{"buffer": 0, "byteLength": len(p)}, {"buffer": 0, "byteOffset": len(p), "byteLength": len(i)}],
         "buffers": [{"byteLength": len(p) + len(i)}]}
    js = json.dumps(g).encode()
    js += b" " * (-len(js) % 4)
    corps = struct.pack("<I4s", len(js), b"JSON") + js + struct.pack("<I4s", len(p + i), b"BIN\0") + p + i
    chemin = tmp_path / "deux_parents.glb"
    chemin.write_bytes(struct.pack("<4sII", b"glTF", 2, 12 + len(corps)) + corps)
    r = impression.mesurer(chemin)
    assert r["mesurable"] is False and "deux fois" in r["motif"]


def test_le_rapport_est_serialisable():
    import json

    r = impression.mesurer(_maillage(*_unir(_pave(2, 2, 2), _pave(1, 1, 1, centre=(0.3, 0.2, 0.1)))),
                           plus_grande_dimension_mm=50)
    json.dumps(r, allow_nan=False)
