"""Écart à la vérité terrain — mesuré sur des formes dont la réponse est connue.

Aucune forme ne représente un sujet : une « patate » (sphère déformée par des harmoniques de bas degré, sans
aucune symétrie, ni de rotation ni de miroir), une sphère et des cubes, construits ici. Chaque essai porte une
propriété dont la mesure est connue d'avance (même objet, objet transformé, épaisseur ajoutée, moitié manquante,
excroissance, miroir, quart de tour, couleurs permutées). Les GLB sont écrits octet par octet (JSON + tampon).
Les mesures doivent tenir quel que soit le découpage en triangles, l'indexation, l'unité de chacun des deux
fichiers et le nombre de points tirés.
"""
from __future__ import annotations

import io
import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import verite  # noqa: E402

POINTS_ESSAI = 20_000           # assez pour des centiles stables, assez peu pour un essai rapide


# ----------------------------------------------------------------------------------- écriture d'un GLB

def _png(image: np.ndarray) -> bytes:
    from PIL import Image

    tampon = io.BytesIO()
    Image.fromarray(np.asarray(image, dtype=np.uint8)).save(tampon, format="PNG")
    return tampon.getvalue()


def _ecrire_glb(chemin: Path, morceaux: list[dict], noeud: dict | None = None) -> Path:
    """GLB minimal : un nœud (transformation optionnelle), un maillage, une primitive par morceau.

    Morceau : positions (n, 3), faces (m, 3), et au choix facteur RGBA, uv (n, 2) et image (uint8 RGB).
    """
    binaire = bytearray()
    gltf: dict = {"asset": {"version": "2.0"}, "buffers": [{}], "bufferViews": [], "accessors": [],
                  "materials": [], "meshes": [{"primitives": []}], "nodes": [dict(noeud or {}, mesh=0)],
                  "scenes": [{"nodes": [0]}], "scene": 0}

    def vue(donnees: bytes) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(donnees)})
        binaire.extend(donnees)
        return len(gltf["bufferViews"]) - 1

    def accesseur(valeurs: np.ndarray, type_: str, composant: int) -> int:
        a = np.ascontiguousarray(valeurs, dtype=np.float32 if composant == 5126 else np.uint32)
        entree = {"bufferView": vue(a.tobytes()), "componentType": composant, "count": int(len(a)), "type": type_}
        if type_ == "VEC3":
            entree.update({"min": a.min(axis=0).tolist(), "max": a.max(axis=0).tolist()})
        gltf["accessors"].append(entree)
        return len(gltf["accessors"]) - 1

    for m in morceaux:
        attributs = {"POSITION": accesseur(m["positions"], "VEC3", 5126)}
        pbr: dict = {"baseColorFactor": list(m.get("facteur", [1.0, 1.0, 1.0, 1.0]))}
        if m.get("image") is not None:
            attributs["TEXCOORD_0"] = accesseur(m["uv"], "VEC2", 5126)
            gltf.setdefault("images", []).append({"bufferView": vue(_png(m["image"])), "mimeType": "image/png"})
            gltf.setdefault("textures", []).append({"source": len(gltf["images"]) - 1})
            pbr["baseColorTexture"] = {"index": len(gltf["textures"]) - 1}
        gltf["materials"].append({"pbrMetallicRoughness": pbr})
        gltf["meshes"][0]["primitives"].append({"attributes": attributs, "material": len(gltf["materials"]) - 1,
                                                "indices": accesseur(np.asarray(m["faces"]).reshape(-1), "SCALAR", 5125)})
    while len(binaire) % 4:
        binaire.append(0)
    gltf["buffers"][0]["byteLength"] = len(binaire)
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    total = 12 + 8 + len(texte) + 8 + len(binaire)
    chemin.write_bytes(struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(texte), 0x4E4F534A)
                       + texte + struct.pack("<II", len(binaire), 0x004E4942) + bytes(binaire))
    return chemin


def _glb(chemin: Path, sommets, faces, **morceau) -> Path:
    return _ecrire_glb(chemin, [dict(morceau, positions=sommets, faces=faces)])


# --------------------------------------------------------------------------------------------- formes

def _sphere_unite(subdivisions: int = 4):
    import trimesh

    s = trimesh.creation.icosphere(subdivisions=subdivisions)
    return np.asarray(s.vertices, dtype=np.float64), np.asarray(s.faces, dtype=np.int64)


COEFFICIENTS = (0.35, 0.2, 0.45, 0.35, -0.3, 0.6, 0.2)


def _patate(coefficients=COEFFICIENTS, subdivisions: int = 4):
    """Sphère déformée par des harmoniques de bas degré, étirée selon les axes : aucune symétrie."""
    u, f = _sphere_unite(subdivisions)
    x, y, z = u.T
    a, b, c, d, e, g, h = coefficients
    r = 1.0 + a * x + b * y + c * x * y + d * y * z + e * z * x + g * x * y * z + h * z ** 3
    return u * r[:, None] * np.array([1.3, 1.0, 0.8]), f


def _tordue():
    """La patate allongée puis tordue autour de son grand axe : une hélice, franchement chirale."""
    v, f = _patate()
    w = v * np.array([1.5 / 1.3, 1.0, 0.6 / 0.8])
    angle = 0.6 * w[:, 0]
    y, z = w[:, 1].copy(), w[:, 2].copy()
    w[:, 1], w[:, 2] = y * np.cos(angle) - z * np.sin(angle), y * np.sin(angle) + z * np.cos(angle)
    return w, f


def _rotation(angle_deg: float, axe) -> np.ndarray:
    from scipy.spatial.transform import Rotation

    axe = np.asarray(axe, dtype=np.float64)
    return Rotation.from_rotvec(np.radians(angle_deg) * axe / np.linalg.norm(axe)).as_matrix()


def _pave(cote: float = 1.0, centre=(0.0, 0.0, 0.0)):
    x = cote / 2
    sommets = np.array([[-x, -x, -x], [x, -x, -x], [x, x, -x], [-x, x, -x],
                        [-x, -x, x], [x, -x, x], [x, x, x], [-x, x, x]]) + np.asarray(centre)
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return sommets, np.asarray(faces)


def _aire(sommets, faces) -> np.ndarray:
    t = np.asarray(sommets)[np.asarray(faces)]
    return 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)


# ------------------------------------------------------------------------------------------- cas connus

@pytest.fixture(scope="module")
def dossier(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("verite")


@pytest.fixture(scope="module")
def vraie(dossier) -> Path:
    return _glb(dossier / "patate.glb", *_patate())


def test_un_maillage_compare_a_lui_meme_est_a_distance_nulle(vraie):
    r = verite.mesurer(vraie, vraie, points=POINTS_ESSAI)
    assert r["mesurable"] is True and r["schema"] == verite.SCHEMA
    for cle in ("justesse", "completude"):
        assert r[cle]["maximum"] < 1e-9
    assert r["chamfer"] < 1e-9
    for tau, f in r["f_score"].items():
        assert f["f"] == 1.0 and f["precision"] == 1.0 and f["rappel"] == 1.0 and f["indecis"] == 0.0, tau
    a = r["alignement"]
    assert a["angle_deg"] < 1e-6 and abs(a["echelle"] - 1.0) < 1e-9
    assert a["sur"] is True and a["marge"] >= verite.MARGE_CONFONDUE, "aucun recalage rival équivalent"
    assert a["miroir"]["s_ajuste_mieux"] is False
    assert r["normales"]["justesse"]["cos_moyen"] > 1 - 1e-9
    assert r["volumes"]["mesurable"] and abs(r["volumes"]["rapport_des_volumes"] - 1.0) < 1e-9
    assert r["volumes"]["intersection_sur_union"] == 1.0
    assert r["preuve"]["part_prouvee"] == 1.0
    assert r["sans_alignement"]["justesse"]["maximum"] < 1e-9


def test_le_meme_tourne_deplace_et_mis_a_l_echelle_est_retrouve(dossier, vraie):
    v, f = _patate()
    rotation = _rotation(37.0, (1.0, 2.0, 3.0))
    livre = _glb(dossier / "transforme.glb", 2.5 * v @ rotation.T + np.array([1.0, -2.0, 0.5]), f)
    r = verite.mesurer(livre, vraie, points=POINTS_ESSAI)
    a = r["alignement"]
    assert abs(a["angle_deg"] - 37.0) < 1e-3
    assert abs(a["taille_livree_sur_verite"] - 2.5) < 1e-5
    # La rotation qui ramène le livrable est l'inverse de celle qu'il a subie.
    assert np.allclose(np.asarray(a["rotation"]), rotation.T, atol=1e-5)
    assert r["justesse"]["maximum"] < 1e-5 and r["completude"]["maximum"] < 1e-5
    assert r["f_score"]["0.005"]["f"] == 1.0
    # Tel que livré, l'objet est tourné : l'utilisateur qui ouvre le fichier voit l'écart.
    assert r["sans_alignement"]["chamfer"] > 0.02


def test_un_quart_de_tour_est_rapporte_a_quatre_vingt_dix_degres(dossier, vraie):
    v, f = _patate()
    livre = _glb(dossier / "quart.glb", v @ _rotation(90.0, (0, 1, 0)).T, f)
    a = verite.mesurer(livre, vraie, points=POINTS_ESSAI)["alignement"]
    assert abs(a["angle_deg"] - 90.0) < 1e-3
    assert abs(abs(a["axe"][1]) - 1.0) < 1e-6


@pytest.fixture(scope="module")
def spheres(dossier):
    u, f = _sphere_unite()
    diagonale = 2.0 * np.sqrt(3.0)                       # boîte de la sphère de rayon 1
    d = 0.015 * diagonale
    return (_glb(dossier / "sphere_r.glb", u, f), _glb(dossier / "sphere_r_plus_d.glb", (1.0 + d) * u, f), d,
            diagonale)


def test_une_epaisseur_ajoutee_se_lit_en_distance_a_echelle_fixee(spheres):
    vraie, livre, d, diagonale = spheres
    r = verite.mesurer(livre, vraie, points=POINTS_ESSAI, echelle_libre=False)
    assert r["echelle"] == "fixée" and r["alignement"]["echelle"] == 1.0
    for cle in ("justesse", "completude"):
        assert r[cle]["moyenne"] == pytest.approx(d / diagonale, rel=0.02)
        assert r[cle]["mediane"] == pytest.approx(d / diagonale, rel=0.02)
    # La tolérance du F-score bascule à d = 1,5 % de la diagonale.
    assert r["f_score"]["0.005"]["f"] == 0.0 and r["f_score"]["0.01"]["f"] == 0.0
    assert r["f_score"]["0.02"]["f"] == 1.0 and r["f_score"]["0.05"]["f"] == 1.0
    assert r["volumes"]["rapport_des_volumes"] == pytest.approx((1.0 + d) ** 3, rel=1e-5)   # 6 chiffres
    assert r["volumes"]["intersection_sur_union"] == pytest.approx((1.0 + d) ** -3, abs=0.01)
    # Une sphère se recale sous n'importe quelle rotation : la marge est nulle et le rival est mesuré.
    assert r["alignement"]["sur"] is False and "sous_le_rival" in r
    assert r["sous_le_rival"]["justesse"]["mediane"] == pytest.approx(d / diagonale, rel=0.02)


def test_en_echelle_libre_la_meme_epaisseur_est_une_erreur_d_echelle(spheres):
    vraie, livre, d, _ = spheres
    r = verite.mesurer(livre, vraie, points=POINTS_ESSAI)
    assert r["alignement"]["taille_livree_sur_verite"] == pytest.approx(1.0 + d, rel=1e-5)
    assert r["justesse"]["maximum"] < 1e-3 and r["completude"]["maximum"] < 1e-3
    assert r["f_score"]["0.005"]["f"] == 1.0


def test_une_moitie_manquante_fait_chuter_la_completude_de_sa_part(dossier, vraie):
    v, f = _patate()
    garde = v[f].mean(axis=1)[:, 2] >= 0.0               # le dos (−Z) n'a pas été reconstruit
    part = _aire(v, f[garde]).sum() / _aire(v, f).sum()
    livre = _glb(dossier / "moitie.glb", v, f[garde])
    r = verite.mesurer(livre, vraie, points=POINTS_ESSAI)
    assert r["justesse"]["maximum"] < 1e-6, "ce qui reste est exact"
    rappel = r["f_score"]["0.005"]["rappel"]
    assert part <= rappel <= part + 0.03, (part, rappel)
    assert r["f_score"]["0.005"]["precision"] == 1.0
    assert r["volumes"]["mesurable"] is False and "ouverte" in r["volumes"]["motif"]
    # Où est l'erreur : c'est le dos qui manque. Le côté +Z n'est pas tout à fait complet : la patate a, sous
    # z < 0, des creux dont la normale remonte vers +Z, et qui manquent avec le reste du dos.
    attendu = {}
    for nom, axe in verite.DIRECTIONS.items():
        t = v[f]
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        poids = np.maximum(n @ np.asarray(axe, dtype=float), 0.0)
        attendu[nom] = poids[garde].sum() / poids.sum()
    for nom, bloc in r["directions"].items():
        lu = bloc["completude"]["dans_la_tolerance"]["0.005"]
        assert attendu[nom] - 0.01 <= lu <= attendu[nom] + 0.05, (nom, attendu[nom], lu)
    assert r["directions"]["-Z"]["completude"]["dans_la_tolerance"]["0.005"] < 0.1


def test_une_excroissance_se_voit_en_justesse_pas_en_completude(dossier, vraie):
    v, f = _patate()
    sommet = v[np.argmax(v[:, 0])]
    cube, faces_cube = _pave(0.4, sommet)
    livre = _ecrire_glb(dossier / "excroissance.glb", [{"positions": v, "faces": f},
                                                       {"positions": cube, "faces": faces_cube}])
    r = verite.mesurer(livre, vraie, points=POINTS_ESSAI)
    assert r["completude"]["maximum"] < 1e-6
    assert r["f_score"]["0.005"]["rappel"] == 1.0
    assert r["justesse"]["maximum"] > 0.03
    assert r["f_score"]["0.005"]["precision"] < 0.99
    assert r["alignement"]["angle_deg"] < 1e-4 and abs(r["alignement"]["echelle"] - 1.0) < 1e-6
    # Deux pièces fermées qui s'interpénètrent : le nombre d'enroulement compte leur union.
    assert r["volumes"]["mesurable"] and 1.0 < r["volumes"]["rapport_des_volumes_grille"] < 1.05


def test_un_objet_dissymetrique_en_miroir_est_signale(dossier):
    v, f = _tordue()
    vraie = _glb(dossier / "tordue.glb", v, f)
    # Un écrivain qui inverse x retourne aussi l'enroulement pour garder les normales vers l'extérieur.
    livre = _glb(dossier / "miroir.glb", v * np.array([-1.0, 1.0, 1.0]), f[:, ::-1])
    assert verite.mesurer(vraie, vraie, points=POINTS_ESSAI)["alignement"]["miroir"]["s_ajuste_mieux"] is False
    r = verite.mesurer(livre, vraie, points=POINTS_ESSAI)
    m = r["alignement"]["miroir"]
    assert m["s_ajuste_mieux"] is True and m["critere"] < 1e-6
    assert r["chamfer"] > 0.01, "les mesures principales restent celles de l'objet tel que livré"
    assert r["sous_le_miroir"]["justesse"]["maximum"] < 1e-5


def test_deux_cubes_decales_se_recouvrent_exactement_d_un_tiers():
    a, fa = _pave(1.0)
    b, fb = _pave(1.0, (0.5, 0.0, 0.0))
    g = verite.recouvrement_volumique(a[fa], b[fb])
    assert g["intersection_sur_union"] == pytest.approx(1.0 / 3.0, abs=0.01)
    assert g["volume_a"] == pytest.approx(1.0, rel=0.03) and g["volume_b"] == pytest.approx(1.0, rel=0.03)
    # Décalés en diagonale : intersection 0,5 × 0,5 × 1 sur union 1,75.
    c, fc = _pave(1.0, (0.5, 0.5, 0.0))
    assert verite.recouvrement_volumique(a[fa], c[fc])["intersection_sur_union"] == pytest.approx(0.25 / 1.75,
                                                                                                   abs=0.01)
    assert verite.recouvrement_volumique(a[fa], a[fa])["intersection_sur_union"] == 1.0


def _groupes_colores(dossier: Path, nom: str, couleurs: list) -> Path:
    """Patate en six primitives (faces groupées par l'axe dominant de leur normale), une couleur chacune."""
    v, f = _patate()
    t = v[f]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    groupe = np.argmax(np.abs(n), axis=1) * 2 + (n[np.arange(len(n)), np.argmax(np.abs(n), axis=1)] < 0)
    return _ecrire_glb(dossier / nom, [{"positions": v, "faces": f[groupe == k], "facteur": list(couleurs[k]) + [1]}
                                       for k in range(6)])


COULEURS = [(0.8, 0.1, 0.1), (0.1, 0.6, 0.1), (0.1, 0.1, 0.7), (0.7, 0.7, 0.1), (0.1, 0.6, 0.6), (0.6, 0.1, 0.6)]


def test_des_couleurs_permutees_sur_deux_faces_se_mesurent(dossier):
    from skimage.color import deltaE_ciede2000
    from juge_3d import fidelite

    vraie = _groupes_colores(dossier, "couleurs.glb", COULEURS)
    meme = verite.mesurer(vraie, vraie, points=POINTS_ESSAI)["couleur"]
    assert meme["mesurable"] and meme["ecart"]["centile_90"] < 1e-6
    assert meme["source_albedo"]["livrable"]["facteur_seul"] == 1.0
    permutees = list(COULEURS)
    permutees[0], permutees[2] = permutees[2], permutees[0]
    r = verite.mesurer(_groupes_colores(dossier, "permutees.glb", permutees), vraie, points=POINTS_ESSAI)
    attendu = float(deltaE_ciede2000(fidelite.lineaire_vers_lab(np.array(COULEURS[0])),
                                     fidelite.lineaire_vers_lab(np.array(COULEURS[2]))))
    c = r["couleur"]
    assert c["mesurable"] and c["ecart"]["mediane"] < 1e-6, "quatre faces sur six sont justes"
    assert c["ecart"]["centile_90"] == pytest.approx(attendu, rel=0.02)
    assert r["justesse"]["maximum"] < 1e-6, "la géométrie est intacte"


def test_une_texture_transformee_avec_son_objet_garde_ses_couleurs(dossier):
    v, f = _patate()
    u = v / np.linalg.norm(v, axis=1, keepdims=True)
    uv = np.stack([0.5 + np.arctan2(u[:, 2], u[:, 0]) / (2 * np.pi), np.arccos(np.clip(u[:, 1], -1, 1)) / np.pi], 1)
    i, j = np.meshgrid(np.arange(256), np.arange(256), indexing="ij")
    image = np.stack([128 + 100 * np.sin(i / 9.0), 128 + 100 * np.cos(j / 13.0), (i + j) % 256], -1)
    vraie = _glb(dossier / "texture.glb", v, f, uv=uv, image=image)
    livre = _glb(dossier / "texture_tournee.glb", 0.3 * v @ _rotation(120.0, (1, -1, 2)).T, f, uv=uv, image=image)
    c = verite.mesurer(livre, vraie, points=POINTS_ESSAI)["couleur"]
    assert c["mesurable"] and c["source_albedo"]["livrable"]["texture"] == 1.0
    assert c["ecart"]["mediane"] < 0.05 and c["ecart"]["centile_90"] < 0.5
    assert all(abs(g - 1.0) < 1e-3 for g in c["gain_de_lumiere"]["par_canal"])


# ------------------------------------------------------------------------------------------- invariances

LIVRE = (0.37, 0.18, 0.47, 0.32, -0.27, 0.63, 0.24)    # une autre patate, proche : des écarts de quelques %


def _resume(r: dict) -> dict[str, float]:
    sortie = {"angle": r["alignement"]["angle_deg"], "chamfer": r["chamfer"],
              "cos": r["normales"]["justesse"]["cos_moyen"]}
    for cle in ("justesse", "completude"):
        for stat in ("moyenne", "mediane", "centile_90"):
            sortie[cle + "_" + stat] = r[cle][stat]
    for tau, f in r["f_score"].items():
        sortie["f_" + tau] = f["f"]
    return sortie


def _proche(a: dict, b: dict, relatif: float = 0.05, absolu_f: float = 0.02) -> None:
    for cle in a:
        if cle.startswith("f_"):
            assert abs(a[cle] - b[cle]) <= absolu_f, (cle, a[cle], b[cle])
        elif cle == "angle":
            assert abs(a[cle] - b[cle]) <= 0.5, (cle, a[cle], b[cle])
        else:
            assert abs(a[cle] - b[cle]) <= relatif * abs(a[cle]) + 1e-9, (cle, a[cle], b[cle])


@pytest.fixture(scope="module")
def base(dossier, vraie):
    v, f = _patate(LIVRE)
    chemin = _glb(dossier / "livre.glb", v @ _rotation(20.0, (0, 1, 0)).T, f)
    r = verite.mesurer(chemin, vraie, points=POINTS_ESSAI)
    assert r["chamfer"] > 0.001 and r["f_score"]["0.005"]["f"] < 0.999, "l'essai porte des écarts mesurables"
    return r


def test_la_mesure_ne_depend_pas_du_decoupage(dossier, vraie, base):
    import trimesh

    v, f = _patate(LIVRE)
    fin, faces_fines = trimesh.remesh.subdivide(v @ _rotation(20.0, (0, 1, 0)).T, f)
    _proche(_resume(base), _resume(verite.mesurer(_glb(dossier / "livre_fin.glb", fin, faces_fines), vraie,
                                                  points=POINTS_ESSAI)))


def test_la_mesure_ne_depend_pas_de_l_indexation(dossier, vraie, base):
    v, f = _patate(LIVRE)
    soupe = (v @ _rotation(20.0, (0, 1, 0)).T)[f].reshape(-1, 3)
    r = verite.mesurer(_glb(dossier / "livre_soupe.glb", soupe, np.arange(len(soupe)).reshape(-1, 3)), vraie,
                       points=POINTS_ESSAI)
    _proche(_resume(base), _resume(r))
    assert r["volumes"]["livrable"]["fermee"] is True, "la soudure rend sa fermeture à une soupe de triangles"


def test_la_mesure_ne_depend_pas_de_l_unite_de_chaque_fichier(dossier, base):
    v, f = _patate(LIVRE)
    livre_cm = _glb(dossier / "livre_cm.glb", 100.0 * v @ _rotation(20.0, (0, 1, 0)).T, f)
    vraie_km = _glb(dossier / "patate_km.glb", 0.001 * _patate()[0], f)
    r = verite.mesurer(livre_cm, vraie_km, points=POINTS_ESSAI)
    _proche(_resume(base), _resume(r))
    assert r["alignement"]["taille_livree_sur_verite"] == pytest.approx(
        1e5 * base["alignement"]["taille_livree_sur_verite"], rel=1e-4)


def test_la_mesure_ne_depend_pas_du_nombre_de_points(dossier, vraie):
    v, f = _patate(LIVRE)
    chemin = _glb(dossier / "livre.glb", v @ _rotation(20.0, (0, 1, 0)).T, f)
    cent = verite.mesurer(chemin, vraie, points=100_000)
    deux_cents = verite.mesurer(chemin, vraie, points=200_000)
    _proche(_resume(cent), _resume(deux_cents))


# --------------------------------------------------------------------------------------- non mesurable

def test_un_fichier_absent_vide_corrompu_ou_non_fini_n_est_jamais_un_succes(dossier, vraie):
    vide = dossier / "vide.glb"
    vide.write_bytes(b"")
    corrompu = dossier / "corrompu.glb"
    corrompu.write_bytes(b"glTF" + bytes(range(64)))
    v, f = _patate()
    non_fini = _glb(dossier / "non_fini.glb", np.full_like(v, np.nan), f)
    for chemin in (dossier / "absent.glb", vide, corrompu, non_fini):
        r = verite.mesurer(chemin, vraie, points=POINTS_ESSAI)
        assert r["mesurable"] is False and r["motif"].startswith("livrable"), chemin
        json.dumps(r)
        r = verite.mesurer(vraie, chemin, points=POINTS_ESSAI)
        assert r["mesurable"] is False and r["motif"].startswith("vérité"), chemin
    r = verite.mesurer(vraie, vraie, points=10)
    assert r["mesurable"] is False and "points" in r["motif"]


def test_un_objet_sans_couleur_de_base_n_a_pas_d_ecart_de_couleur(dossier, vraie):
    import trimesh

    v, f = _patate()
    chemin = dossier / "patate.stl"
    trimesh.Trimesh(v, f, process=False).export(chemin)
    r = verite.mesurer(chemin, vraie, points=POINTS_ESSAI)
    assert r["mesurable"] is True and r["justesse"]["maximum"] < 1e-5
    assert r["couleur"]["mesurable"] is False and "livrable" in r["couleur"]["motif"]


def test_la_ligne_de_commande_rend_un_rapport_json(vraie, capsys):
    assert verite.main([str(vraie), str(vraie), "--points", str(POINTS_ESSAI)]) == 0
    assert json.loads(capsys.readouterr().out)["mesurable"] is True
    assert verite.main([str(vraie) + ".absent", str(vraie)]) == 1
