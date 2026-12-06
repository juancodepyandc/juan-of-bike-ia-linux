"""Tests à réponse connue de `solide_imprimable` : chaque maillage est construit ici, la réponse est calculée à part.

Les grilles sont petites (budget de quelques dizaines de mégaoctets) pour que le banc reste rapide ; les
tolérances viennent du pas que le module a choisi et rapporte, jamais d'un réglage sur le résultat.
"""
from __future__ import annotations

import math
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "application" / "python-services"))

import trimesh  # noqa: E402

import solide_imprimable as si  # noqa: E402

# 2 millions de nœuds : environ 120 pas sur la plus grande dimension d'un cube.
BUDGET = 2_000_000 * si.OCTETS_PAR_NOEUD


def _ecrire_glb(chemin: Path, sommets: np.ndarray, faces: np.ndarray) -> Path:
    trimesh.Trimesh(np.asarray(sommets, float), np.asarray(faces, np.int64), process=False).export(str(chemin))
    return chemin


def _boite_fine(cote: float, subdivisions: int = 4) -> trimesh.Trimesh:
    boite = trimesh.creation.box(extents=(cote, cote, cote))
    for _ in range(subdivisions):
        boite = boite.subdivide()
    return boite


def _lire_stl(chemin: Path) -> np.ndarray:
    octets = Path(chemin).read_bytes()
    n = struct.unpack("<I", octets[80:84])[0]
    donnees = np.frombuffer(octets[84:84 + 50 * n], dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)),
                                                                     ("a", "<u2")]))
    return donnees["v"].astype(np.float64)


def _pas_mm(rapport: dict) -> float:
    return rapport["etapes"]["grille"]["pas_mm"]


def _verifie(rapport: dict) -> None:
    assert rapport["imprimable"], rapport.get("motif")
    assert rapport["verification"]["solide_ferme_oriente"] is True
    v = rapport["verification"]
    assert v["auto_intersections_mesurables"] is True
    assert v["paires_qui_se_coupent_selon_l_instrument"] == 0 or v["contre_expertise_exacte"]["paires_confirmees"] == 0
    assert Path(rapport["sortie"]).is_file()


def _tolerance_de_volume(maillage: trimesh.Trimesh, h: float, rayon_de_courbure: float | None = None) -> float:
    """Écart de volume permis par une grille de pas `h` (mêmes unités que le maillage) : là où la distance au
    solide est linéaire (faces planes), l'isosurface est exacte ; une arête vive est rabotée d'au plus une cellule
    de section le long de sa longueur, un coin d'au plus une cellule ; une face courbe de rayon ρ s'écarte de la
    corde d'au plus h²/(8ρ) (interpolation linéaire le long d'une arête de cellule)."""
    angles = maillage.face_adjacency_angles
    vives = maillage.face_adjacency_edges[angles > np.radians(30.0)]
    longueur = float(np.linalg.norm(maillage.vertices[vives[:, 0]] - maillage.vertices[vives[:, 1]], axis=1).sum())
    coins = 8
    courbe = 0.0 if rayon_de_courbure is None else maillage.area * h ** 2 / (8.0 * rayon_de_courbure)
    return longueur * h ** 2 + coins * h ** 3 + courbe


def test_cube_en_coque_double_trouee_sort_plein(tmp_path):
    """Deux feuillets à 0,1 % de la taille l'un de l'autre, des triangles manquants dans chacun, une couche
    interne : la matière est le cube entier. Seules les arêtes et les coins (où la distance au cube n'est pas
    linéaire) s'écartent du cube, d'au plus une cellule le long des 12 arêtes et une cellule par coin."""
    cote = 0.1
    exterieur = _boite_fine(cote)
    interieur = _boite_fine(cote * 0.998)
    interieur.faces = interieur.faces[:, ::-1]
    couche = trimesh.creation.box(extents=(cote * 0.5, cote * 0.5, cote * 0.5))
    hasard = np.random.default_rng(0)
    trous_e = hasard.choice(len(exterieur.faces), 6, replace=False)
    trous_i = hasard.choice(len(interieur.faces), 6, replace=False)
    fe = np.delete(exterieur.faces, trous_e, axis=0)
    fi = np.delete(interieur.faces, trous_i, axis=0)
    n_e, n_i = len(exterieur.vertices), len(interieur.vertices)
    sommets = np.concatenate([exterieur.vertices, interieur.vertices, couche.vertices])
    faces = np.concatenate([fe, fi + n_e, couche.faces + n_e + n_i])
    source = _ecrire_glb(tmp_path / "cube_double.glb", sommets, faces)
    r = si.fabriquer(source, tmp_path / "cube.stl", budget_memoire_octets=BUDGET, tri_visible=False)
    _verifie(r)
    assert r["etapes"]["trous"]["bouchees"] >= 2
    h = _pas_mm(r) / 10.0                      # cm
    attendu = (cote * 100) ** 3                # cm³
    tolerance = 12 * (cote * 100) * h ** 2 + 8 * h ** 3
    assert abs(r["volume_cm3"] - attendu) <= tolerance, (r["volume_cm3"], attendu, tolerance)
    assert r["apres"]["coques"] == 1


def _vers_y_haut(m: trimesh.Trimesh) -> trimesh.Trimesh:
    """Un solide construit Z haut, tourné pour que son axe soit le Y haut de glTF."""
    m = m.copy()
    m.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2, [1, 0, 0]))
    return m


def test_recipient_a_paroi_epaisse_reste_creux(tmp_path):
    """Gobelet : paroi de 10 mm, fond de 12 mm, ouvert en haut. L'extérieur entre par l'ouverture : la cavité
    reste vide, la paroi garde son épaisseur."""
    R, r, H, fond = 0.04, 0.03, 0.1, 0.012
    exterieur = trimesh.creation.cylinder(radius=R, height=H, sections=96)
    cavite = trimesh.creation.cylinder(radius=r, height=H, sections=96)
    cavite.apply_translation([0, 0, fond])
    gobelet = _vers_y_haut(trimesh.boolean.difference([exterieur, cavite], engine="manifold"))
    source = _ecrire_glb(tmp_path / "gobelet.glb", gobelet.vertices, gobelet.faces)
    r_ = si.fabriquer(source, tmp_path / "gobelet.stl", budget_memoire_octets=BUDGET, tri_visible=False)
    _verifie(r_)
    h_m = r_["etapes"]["grille"]["pas_mm"] / 1000.0
    attendu = gobelet.volume * 1e6
    tolerance = _tolerance_de_volume(gobelet, h_m, rayon_de_courbure=r) * 1e6
    assert abs(r_["volume_cm3"] - attendu) <= tolerance, (r_["volume_cm3"], attendu, tolerance)
    plein = math.pi * R ** 2 * H * 1e6
    assert plein - attendu > 10 * tolerance              # la cavité pèse bien plus que la tolérance
    solide = trimesh.Trimesh(*_triangles_indexes(_lire_stl(r_["sortie"])))
    # STL Z haut, posé à z = 0 : la cavité est au centre à mi-hauteur, la paroi à 35 mm de l'axe.
    dedans = solide.contains([[0.0, 0.0, 60.0], [35.0, 0.0, 60.0]])
    assert not dedans[0] and dedans[1]
    assert abs(r_["apres"]["epaisseur_mm"]["mediane"] - 10.0) <= 2 * r_["etapes"]["grille"]["pas_mm"]


def _triangles_indexes(triangles: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    plats = triangles.reshape(-1, 3)
    uniques, inverse = np.unique(plats, axis=0, return_inverse=True)
    return uniques, inverse.reshape(-1, 3)


def test_deux_pieces_qui_se_traversent_font_un_seul_solide(tmp_path):
    boite = trimesh.creation.box(extents=(0.06, 0.06, 0.06))
    boule = trimesh.creation.icosphere(subdivisions=4, radius=0.035)
    boule.apply_translation([0.03, 0.03, 0.03])
    union = trimesh.boolean.union([boite, boule], engine="manifold")
    sommets = np.concatenate([boite.vertices, boule.vertices])
    faces = np.concatenate([boite.faces, boule.faces + len(boite.vertices)])
    source = _ecrire_glb(tmp_path / "deux.glb", sommets, faces)
    r = si.fabriquer(source, tmp_path / "deux.stl", budget_memoire_octets=BUDGET, tri_visible=False)
    assert r["avant"]["paires_qui_se_coupent"] > 0
    _verifie(r)
    assert r["apres"]["coques"] == 1
    h_m = r["etapes"]["grille"]["pas_mm"] / 1000.0
    attendu = union.volume * 1e6
    tolerance = _tolerance_de_volume(union, h_m, rayon_de_courbure=0.035) * 1e6
    assert abs(r["volume_cm3"] - attendu) <= tolerance, (r["volume_cm3"], attendu, tolerance)


def test_soupe_non_variete(tmp_path):
    """Cube dont 30 % des faces sont retournées, 200 faces en double, une ailette sans épaisseur sur une arête
    (arêtes portées par trois faces) et une couche flottante à l'intérieur : la matière est le cube. L'ailette
    ne s'imprime pas ; à son pied, la fermeture de rayon r ajoute au plus un congé de section (r + demi-diagonale)²
    le long de sa base."""
    cote = 0.08
    cube = _boite_fine(cote, subdivisions=3)
    hasard = np.random.default_rng(1)
    faces = cube.faces.copy()
    retournees = hasard.random(len(faces)) < 0.3
    faces[retournees] = faces[retournees][:, ::-1]
    doubles = faces[hasard.choice(len(faces), 200, replace=False)]
    sommets = np.asarray(cube.vertices)
    # Ailette : deux triangles plantés sur une arête du maillage de la face +x, perpendiculaires à elle.
    arete = cube.edges_unique[np.flatnonzero(np.isclose(sommets[cube.edges_unique].mean(axis=1)[:, 0], cote / 2)
                                             & np.isclose(sommets[cube.edges_unique][:, :, 1].std(axis=1), 0)
                                             & ~np.isclose(sommets[cube.edges_unique][:, :, 2].std(axis=1), 0))[0]]
    a, b = sommets[arete[0]], sommets[arete[1]]
    pointe = np.array([[cote / 2 + 0.01, a[1], a[2]], [cote / 2 + 0.01, b[1], b[2]]])
    n = len(sommets)
    couche = np.array([[-0.02, -0.02, 0.0], [0.02, -0.02, 0.0], [0.02, 0.02, 0.0], [-0.02, 0.02, 0.0]])
    sommets = np.concatenate([sommets, pointe, couche])
    ailette = np.array([[arete[0], arete[1], n], [arete[1], n + 1, n]])
    plan = np.array([[n + 2, n + 3, n + 4], [n + 2, n + 4, n + 5]])
    toutes = np.concatenate([faces, doubles, ailette, ailette[:, ::-1], plan])
    source = _ecrire_glb(tmp_path / "soupe.glb", sommets, toutes)
    r = si.fabriquer(source, tmp_path / "soupe.stl", budget_memoire_octets=BUDGET, tri_visible=False)
    assert r["avant"]["aretes_multiples"] > 0
    assert r["avant"]["solide_ferme_oriente"] is False
    _verifie(r)
    h = r["etapes"]["grille"]["pas_mm"] / 10.0                       # cm
    rayon = r["etapes"]["exterieur"]["rayon_de_blocage_pas"] * h
    attendu = (cote * 100) ** 3
    tolerance = 12 * cote * 100 * h ** 2 + 8 * h ** 3 + np.linalg.norm(a - b) * 100 * (rayon + 0.87 * h) ** 2
    assert abs(r["volume_cm3"] - attendu) <= tolerance, (r["volume_cm3"], attendu, tolerance)


@pytest.mark.parametrize("orientation", [0.0, math.pi / 7.0])
def test_coque_double_percee_a_levre_mince_sort_pleine(tmp_path, orientation):
    """Sphère en coque double (parois à 0,4 % du rayon l'une de l'autre, reliées au bord d'un trou) : le trou
    n'est bordé d'aucune arête libre, c'est une lèvre. Il est plus étroit qu'une facette : l'échelle de rayons de
    blocage le referme, et la sphère sort pleine. Tolérance : faces courbes (rayon R) et bord du trou."""
    R = 0.05
    coque = trimesh.boolean.difference([trimesh.creation.icosphere(subdivisions=3, radius=R),
                                        trimesh.creation.icosphere(subdivisions=3, radius=R * 0.996)],
                                       engine="manifold")
    trou = trimesh.creation.cylinder(radius=0.08 * R, height=R, sections=24)
    trou.apply_translation([0, 0, R])
    percee = trimesh.boolean.difference([coque, trou], engine="manifold")
    percee.apply_transform(trimesh.transformations.rotation_matrix(orientation, (1, 2, 3)))
    source = _ecrire_glb(tmp_path / "levre.glb", percee.vertices, percee.faces)
    r = si.fabriquer(source, tmp_path / "levre.stl", budget_memoire_octets=BUDGET, tri_visible=False)
    _verifie(r)
    assert r["etapes"]["trous"]["composantes_d_aretes_libres"] == 0
    assert r["etapes"]["exterieur"]["rayon_de_blocage_pas"] > si.RAYON_DE_BLOCAGE   # élargi sur fuite mesurée
    pleine = trimesh.creation.icosphere(subdivisions=3, radius=R)
    h_m = r["etapes"]["grille"]["pas_mm"] / 1000.0
    rayon_m = r["etapes"]["exterieur"]["rayon_de_blocage_pas"] * h_m
    tolerance = (_tolerance_de_volume(pleine, h_m, rayon_de_courbure=R)
                 + math.pi * (0.08 * R) ** 2 * (rayon_m + 0.87 * h_m)) * 1e6
    assert abs(r["volume_cm3"] - pleine.volume * 1e6) <= tolerance, (r["volume_cm3"], pleine.volume * 1e6, tolerance)


def test_feuille_ouverte_refusee(tmp_path):
    feuille = trimesh.creation.box(extents=(0.1, 0.1, 0.01)).subdivide().subdivide()
    garde = feuille.triangles_center[:, 2] > 0.004                     # la seule face du dessus : une feuille
    source = _ecrire_glb(tmp_path / "feuille.glb", feuille.vertices, feuille.faces[garde])
    r = si.fabriquer(source, tmp_path / "feuille.stl", budget_memoire_octets=BUDGET, tri_visible=False)
    assert r["imprimable"] is False
    assert r["sortie"] is None and not (tmp_path / "feuille.stl").exists()
    assert r["etapes"]["trous"]["laissees_ouvertes"] == 1
    assert "solide" in r["motif"] or "mince" in r["motif"]


def test_coque_mince_ouverte_epaissie(tmp_path):
    """Buste creux ouvert par-dessous : une demi-sphère de paroi 0,2 % du rayon, fermée sur elle-même (deux
    feuillets reliés au bord), ouverte sur l'intérieur. La paroi est plus mince que la grille ; elle borde de la
    matière (w ≈ 1 entre ses deux faces) : elle est épaissie à l'épaisseur résolue (2 pas), et le buste sort en
    une coque imprimable au lieu d'être perdu. (Jusqu'au 06/12/2026 le module la refusait.)"""
    R = 0.05
    coque = trimesh.boolean.difference([trimesh.creation.icosphere(subdivisions=4, radius=R),
                                        trimesh.creation.icosphere(subdivisions=4, radius=R * 0.998)],
                                       engine="manifold")
    dessous = trimesh.creation.box(extents=(3 * R, 3 * R, 2 * R))
    dessous.apply_translation([0, 0, -R])
    demi = _vers_y_haut(trimesh.boolean.difference([coque, dessous], engine="manifold"))
    source = _ecrire_glb(tmp_path / "buste.glb", demi.vertices, demi.faces)
    r = si.fabriquer(source, tmp_path / "buste.stl", budget_memoire_octets=BUDGET, tri_visible=False)
    _verifie(r)
    assert r["etapes"]["signe"]["noeuds_de_paroi_mince_epaissie"] > 0
    assert r["apres"]["coques"] == 1
    h = r["etapes"]["grille"]["pas_mm"]
    # Épaisseur : deux pas visés ; la mesure de l'instrument et l'interpolation de l'isosurface s'en écartent d'au
    # plus un pas.
    assert abs(r["apres"]["epaisseur_mm"]["mediane"] - si.EPAISSEUR_RESOLUE * h) <= h
    # Volume : aire de la demi-sphère × épaisseur visée, à un pas d'épaisseur près.
    aire_cm2 = 2 * math.pi * (R * 100) ** 2
    assert abs(r["volume_cm3"] - aire_cm2 * si.EPAISSEUR_RESOLUE * h / 10) <= aire_cm2 * h / 10


def test_echelle_en_millimetres(tmp_path):
    boite = trimesh.creation.box(extents=(0.1, 0.05, 0.02))
    source = _ecrire_glb(tmp_path / "boite.glb", boite.vertices, boite.faces)
    r = si.fabriquer(source, tmp_path / "boite_metres.stl", budget_memoire_octets=BUDGET, ecart=False,
                     tri_visible=False)
    _verifie(r)
    t = _lire_stl(r["sortie"]).reshape(-1, 3)
    etendue = np.sort(np.ptp(t, axis=0))
    h = _pas_mm(r)
    assert np.allclose(etendue, [20.0, 50.0, 100.0], atol=h)          # glTF en mètres → millimètres
    assert abs(t[:, 2].min()) < 1e-6                                   # posé sur le plateau
    # glTF Y haut → STL Z haut : la hauteur (0,05 m sur y) devient l'étendue en z.
    assert abs(np.ptp(t[:, 2]) - 50.0) <= h
    r = si.fabriquer(source, tmp_path / "boite_50.stl", plus_grande_dimension_mm=50, budget_memoire_octets=BUDGET,
                     ecart=False, tri_visible=False)
    _verifie(r)
    etendue = np.sort(np.ptp(_lire_stl(r["sortie"]).reshape(-1, 3), axis=0))
    assert np.allclose(etendue, [10.0, 25.0, 50.0], atol=_pas_mm(r))


def test_fichier_absent_ou_illisible(tmp_path):
    r = si.fabriquer(tmp_path / "absent.glb", tmp_path / "x.stl")
    assert r["imprimable"] is False and "absent" in r["motif"] and r["sortie"] is None
    faux = tmp_path / "faux.glb"
    faux.write_bytes(b"ceci n'est pas un glb" * 10)
    r = si.fabriquer(faux, tmp_path / "y.stl")
    assert r["imprimable"] is False and r["motif"] and r["sortie"] is None
    r = si.fabriquer(faux, tmp_path / "z.stl", plus_grande_dimension_mm=-3)
    assert r["imprimable"] is False and "invalide" in r["motif"]


def test_pas_impose_et_decimation_a_la_limite_verifiable(tmp_path, monkeypatch):
    """Grille imposée plus fine que ce que l'instrument vérifie : « decimer » garde la grille et réduit l'isosurface à
    la limite ; le fichier écrit (réduit) est vérifié et son volume reste celui de la boule. « elargir » refait la grille."""
    R = 0.04
    source = _ecrire_glb(tmp_path / "boule.glb", *(lambda b: (b.vertices, b.faces))(
        trimesh.creation.icosphere(subdivisions=5, radius=R)))
    limite = 20_000
    monkeypatch.setattr(si, "FACES_VERIFIABLES", limite)
    pas = 1.0  # mm : ~ 4·π·40² / 1² ≈ 2 × 10⁴ cellules de surface, soit davantage de faces que la limite
    r = si.fabriquer(source, tmp_path / "decime.stl", tri_visible=False, pas_mm=pas, depassement="decimer")
    _verifie(r)
    d = r["etapes"]["decimation"]
    assert d["faces_avant"] > limite >= d["faces_apres"] and r["apres"]["faces"] == d["faces_apres"]
    assert r["etapes"]["grille"]["pas_mm"] == pytest.approx(pas)
    volume = 4.0 / 3.0 * math.pi * (R * 1000) ** 3 / 1000.0
    assert r["volume_cm3"] == pytest.approx(volume, rel=3 * pas / (R * 1000))
    e = si.fabriquer(source, tmp_path / "elargi.stl", tri_visible=False, pas_mm=pas, mesurer_avant=False)
    _verifie(e)
    assert "decimation" not in e["etapes"] and e["etapes"]["grille"]["pas_mm"] > pas
    assert e["etapes"]["grille"]["premier_essai_trop_fin"]["faces"] > limite
