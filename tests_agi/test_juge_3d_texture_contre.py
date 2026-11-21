"""Contre-épreuve de juge_3d.texture : valeurs calculables à la main, invariances, entrées dégénérées, et les
défauts que l'auteur du module n'a pas prévus.

Les tests de la première moitié (valeurs exactes, invariances) doivent passer. Ceux de la seconde moitié
(« DÉFAUT ») échouent aujourd'hui : chacun reproduit un défaut mesuré, et ne passera que lorsque le module
cessera de donner, pour cette entrée, une valeur qui ressemble à un succès.

Aucun sujet : plans, cubes, sphères et motifs élémentaires écrits dans de vrais GLB.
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

from juge_3d import texture  # noqa: E402
from monde import glb_lecture  # noqa: E402


# ------------------------------------------------------------------------------------------ fabrication


def _png(pixels: np.ndarray) -> bytes:
    from PIL import Image

    tampon = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(pixels, dtype=np.uint8)).save(tampon, format="PNG")
    return tampon.getvalue()


def _ecrire(chemin: Path, gltf: dict, binaire: bytes) -> Path:
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    binaire = bytes(binaire) + b"\x00" * ((4 - len(binaire) % 4) % 4)
    total = 12 + 8 + len(texte) + 8 + len(binaire)
    chemin.write_bytes(struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(texte), 0x4E4F534A)
                       + texte + struct.pack("<II", len(binaire), 0x004E4942) + binaire)
    return chemin


def _glb(chemin: Path, primitives: list[dict], materiaux: list[dict] | None = None,
         images: list[np.ndarray] | None = None, matrice: np.ndarray | None = None) -> Path:
    binaire = bytearray()
    vues, accesseurs = [], []

    def ajouter(donnees: bytes) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        vues.append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(donnees)})
        binaire.extend(donnees)
        return len(vues) - 1

    def accesseur(valeurs: np.ndarray, type_: str, composante: int) -> int:
        vue = ajouter(valeurs.tobytes())
        acc = {"bufferView": vue, "componentType": composante, "count": int(len(valeurs)), "type": type_}
        if type_ == "VEC3":
            acc["min"] = [float(v) for v in np.nanmin(valeurs, axis=0)]
            acc["max"] = [float(v) for v in np.nanmax(valeurs, axis=0)]
        accesseurs.append(acc)
        return len(accesseurs) - 1

    maillages, noeuds = [], []
    for p in primitives:
        attributs = {"POSITION": accesseur(np.asarray(p["positions"], np.float32), "VEC3", 5126)}
        if p.get("uv") is not None:
            attributs["TEXCOORD_0"] = accesseur(np.asarray(p["uv"], np.float32), "VEC2", 5126)
        prim = {"attributes": attributs, "mode": 4}
        if p.get("indices") is not None:
            prim["indices"] = accesseur(np.asarray(p["indices"], np.uint32).reshape(-1), "SCALAR", 5125)
        if p.get("materiau") is not None:
            prim["material"] = p["materiau"]
        maillages.append({"primitives": [prim]})
        noeud = {"mesh": len(maillages) - 1}
        if matrice is not None:
            noeud["matrix"] = [float(v) for v in np.asarray(matrice, np.float64).T.reshape(-1)]
        noeuds.append(noeud)
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": list(range(len(noeuds)))}],
            "nodes": noeuds, "meshes": maillages, "accessors": accesseurs}
    if materiaux:
        gltf["materials"] = materiaux
    if images:
        gltf["images"] = [{"bufferView": ajouter(_png(im)), "mimeType": "image/png"} for im in images]
        gltf["textures"] = [{"source": i} for i in range(len(images))]
    gltf["bufferViews"] = vues
    gltf["buffers"] = [{"byteLength": len(binaire)}]
    return _ecrire(chemin, gltf, bytes(binaire))


def _modifier(chemin: Path, fonction) -> Path:
    """Copie du GLB dont le JSON est modifié par `fonction(gltf)` (le tampon binaire est conservé)."""
    gltf, binaire = glb_lecture.lire(chemin)
    fonction(gltf)
    return _ecrire(chemin.with_name(chemin.stem + "_mod.glb"), gltf, bytes(binaire))


def _plan(largeur=1.0, hauteur=1.0, u=(0.0, 1.0), v=(0.0, 1.0), n=1, origine=(0.0, 0.0, 0.0)):
    """Plan de n×n quadrilatères dans XY tourné vers +Z ; le haut du plan est v = v0 (v vers le bas de l'image)."""
    s = np.linspace(0.0, 1.0, n + 1)
    gx, gy = np.meshgrid(s, s, indexing="xy")
    positions = np.stack([gx * largeur, gy * hauteur, np.zeros_like(gx)], axis=-1).reshape(-1, 3) + np.asarray(origine)
    uv = np.stack([u[0] + gx * (u[1] - u[0]), v[1] - gy * (v[1] - v[0])], axis=-1).reshape(-1, 2)
    faces = []
    for i in range(n):
        for j in range(n):
            a, b, c, d = i * (n + 1) + j, i * (n + 1) + j + 1, (i + 1) * (n + 1) + j + 1, (i + 1) * (n + 1) + j
            faces += [(a, b, c), (a, c, d)]
    return positions, uv, np.asarray(faces)


def _prim(positions, uv, faces, materiau=0, soupe=False):
    if soupe:
        return {"positions": positions[faces].reshape(-1, 3), "uv": uv[faces].reshape(-1, 2),
                "indices": None, "materiau": materiau}
    return {"positions": positions, "uv": uv, "indices": faces, "materiau": materiau}


def _couleur(**pbr):
    return {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, **pbr}}


def _bruit(cote, graine=0, bas=0, haut=256):
    return np.random.default_rng(graine).integers(bas, haut, size=(cote, cote, 3), dtype=np.uint8)


def _sphere(paralleles=32, meridiens=64):
    theta = np.linspace(0.0, np.pi, paralleles + 1)
    phi = np.linspace(0.0, 2 * np.pi, meridiens + 1)
    t, p = np.meshgrid(theta, phi, indexing="ij")
    positions = np.stack([np.sin(t) * np.sin(p), np.cos(t), np.sin(t) * np.cos(p)], axis=-1).reshape(-1, 3)
    uv = np.stack([p / (2 * np.pi), t / np.pi], axis=-1).reshape(-1, 2)
    faces = []
    for i in range(paralleles):
        for j in range(meridiens):
            a, b = i * (meridiens + 1) + j, i * (meridiens + 1) + j + 1
            c, d = a + meridiens + 1, b + meridiens + 1
            faces += [(a, c, d), (a, d, b)]
    return positions, uv, np.asarray(faces)


# Chaque face du cube unité : (origine, axe u, axe v) ; la normale sortante est u × v.
_CUBE = {"+Z": ((0, 0, 1), (1, 0, 0), (0, 1, 0)), "-Z": ((1, 0, 0), (-1, 0, 0), (0, 1, 0)),
         "+X": ((1, 0, 1), (0, 0, -1), (0, 1, 0)), "-X": ((0, 0, 0), (0, 0, 1), (0, 1, 0)),
         "+Y": ((0, 1, 1), (1, 0, 0), (0, 0, -1)), "-Y": ((0, 0, 0), (1, 0, 0), (0, 0, 1))}


def _cube(rectangles: dict[str, tuple[float, float, float, float]], cote: float = 1.0):
    """Cube de côté `cote` dont chaque face occupe son rectangle (u0, u1, v0, v1) de l'atlas."""
    positions, uv, faces = [], [], []
    for nom, (o, u, v) in _CUBE.items():
        o, u, v = (np.asarray(x, float) for x in (o, u, v))
        u0, u1, v0, v1 = rectangles[nom]
        base = len(positions)
        positions += [o * cote, (o + u) * cote, (o + u + v) * cote, (o + v) * cote]
        uv += [(u0, v1), (u1, v1), (u1, v0), (u0, v0)]
        faces += [(base, base + 1, base + 2), (base, base + 2, base + 3)]
    return np.asarray(positions, float), np.asarray(uv, float), np.asarray(faces)


def _dilater(atlas: np.ndarray, utilise: np.ndarray) -> np.ndarray:
    """Remplit les texels libres avec le texel utilisé le plus proche (la dilatation d'un baker)."""
    from scipy import ndimage

    idx = ndimage.distance_transform_edt(~utilise, return_distances=False, return_indices=True)
    return atlas[idx[0], idx[1]]


# ------------------------------------------------------------------------------------------ valeurs exactes


def test_plan_rectangulaire_densite_et_anisotropie_calculees_a_la_main(tmp_path):
    """Plan 2 m × 0,5 m (1 m²) portant tout un atlas 128×64 : √(8192 texels / 1 m²) = 90,51 ; les texels
    valent 128/2 = 64 par mètre en X et 64/0,5 = 128 par mètre en Y : anisotropie 2."""
    p, uv, f = _plan(largeur=2.0, hauteur=0.5)
    atlas = np.random.default_rng(3).integers(0, 256, size=(64, 128, 3), dtype=np.uint8)
    r = texture.mesurer(_glb(tmp_path / "p.glb", [_prim(p, uv, f)], [_couleur()], [atlas]))
    assert r["aire"] == pytest.approx(1.0, rel=1e-6)
    assert r["densite_texels"]["mediane"] == pytest.approx(np.sqrt(128 * 64), rel=1e-4)
    assert r["etirement"]["anisotropie_mediane"] == pytest.approx(2.0, rel=1e-4)


def test_cube_six_directions_densites_et_rapports(tmp_path):
    """Atlas 192×128 en 3×2 cases de 64 texels. Chaque face du cube unité reçoit une case, sauf -Z qui n'en
    reçoit que le quart (32×32 : densité 32). Rapports attendus : dos/face 0,5 ; côtés/face 1."""
    case = lambda i, j, c=64: (i * 64 / 192, (i * 64 + c) / 192, j * 64 / 128, (j * 64 + c) / 128)  # noqa: E731
    rect = {"+Z": case(0, 0), "-Z": case(1, 0, 32), "+X": case(2, 0), "-X": case(0, 1), "+Y": case(1, 1), "-Y": case(2, 1)}
    p, uv, f = _cube(rect)
    atlas = np.random.default_rng(4).integers(0, 256, size=(128, 192, 3), dtype=np.uint8)
    r = texture.mesurer(_glb(tmp_path / "cube.glb", [_prim(p, uv, f)], [_couleur()], [atlas]))
    for d in texture.DIRECTIONS:
        assert r["directions_part_aire"][d] == pytest.approx(1 / 6, abs=1e-6), d
    par = r["densite_texels"]["par_direction"]
    for d in ("+Z", "+X", "-X", "+Y", "-Y"):
        assert par[d]["mediane"] == pytest.approx(64.0, rel=1e-4), d
    assert par["-Z"]["mediane"] == pytest.approx(32.0, rel=1e-4)
    assert r["densite_texels"]["rapport_dos_sur_face"] == pytest.approx(0.5, rel=1e-4)
    assert r["densite_texels"]["rapport_cotes_sur_face"] == pytest.approx(1.0, rel=1e-4)


def test_transformation_de_texture_scale_et_rotation(tmp_path):
    """KHR_texture_transform : échelle 2 → deux fois plus de texels par mètre ; rotation d'un quart de tour → rien."""
    p, uv, f = _plan()
    atlas = _bruit(256, 5)

    def mesure(transformation):
        m = {"pbrMetallicRoughness": {"baseColorTexture": {
            "index": 0, "extensions": {"KHR_texture_transform": transformation}}}}
        nom = "t%d.glb" % abs(hash(json.dumps(transformation)))
        return texture.mesurer(_glb(tmp_path / nom, [_prim(p, uv, f)], [m], [atlas]))

    assert mesure({"scale": [2, 2]})["densite_texels"]["mediane"] == pytest.approx(512.0, rel=1e-4)
    quart = mesure({"rotation": np.pi / 2})
    assert quart["densite_texels"]["mediane"] == pytest.approx(256.0, rel=1e-4)
    assert quart["etirement"]["anisotropie_mediane"] == pytest.approx(1.0, abs=1e-4)
    assert mesure({"scale": [1, 0.25]})["etirement"]["anisotropie_mediane"] == pytest.approx(4.0, rel=1e-4)


def test_couture_noir_contre_blanc_vaut_cent_en_cie76(tmp_path):
    """L* de (0,0,0) est 0 et celui de (255,255,255) est 100 : l'écart de couleur d'une couture entre un îlot
    noir et un îlot blanc vaut 100 (ΔE CIE76), celui des arêtes ordinaires dans un aplat 0."""
    gauche, droite = _plan(u=(0.05, 0.45)), _plan(u=(0.55, 0.95), origine=(1.0, 0.0, 0.0))
    p = np.concatenate([gauche[0], droite[0]])
    uv = np.concatenate([gauche[1], droite[1]])
    f = np.concatenate([gauche[2], droite[2] + 4])
    atlas = np.zeros((128, 128, 3), np.uint8)
    atlas[:, 64:] = 255
    c = texture.mesurer(_glb(tmp_path / "bw.glb", [_prim(p, uv, f)], [_couleur()], [atlas]))["coutures"]
    assert c["aretes_de_couture"] == 1
    assert c["couleur_delta_e"]["mediane"] == pytest.approx(100.0, abs=0.1)
    assert c["couleur_delta_e_temoin"]["mediane"] == pytest.approx(0.0, abs=1e-3)


def test_matiere_par_facteurs_deux_materiaux_d_aires_egales(tmp_path):
    """Deux plans de même aire, rugosité 0,2 puis 0,8, métal 0 puis 1 : moyenne 0,5, écart-type 0,3,
    part métallique 0,5 ; aucun atlas nécessaire."""
    a, b = _plan(), _plan(origine=(2.0, 0.0, 0.0))
    mats = [{"pbrMetallicRoughness": {"roughnessFactor": 0.2, "metallicFactor": 0.0}},
            {"pbrMetallicRoughness": {"roughnessFactor": 0.8, "metallicFactor": 1.0}}]
    r = texture.mesurer(_glb(tmp_path / "m.glb", [_prim(*a, materiau=0), _prim(*b, materiau=1)], mats))
    v = r["variation_matiere"]
    assert v["rugosite_moyenne"] == pytest.approx(0.5, abs=1e-4) and v["rugosite_ecart_type"] == pytest.approx(0.3, abs=1e-4)
    assert v["metal_moyen"] == pytest.approx(0.5, abs=1e-4) and v["part_aire_metallique"] == pytest.approx(0.5, abs=1e-4)
    assert r["materiaux"]["materiaux_utilises"] == 2 and r["materiaux"]["primitives"] == 2


def test_nettete_de_rayures_de_quatre_texels_vaut_cinquante_fois_la_densite(tmp_path):
    """Rayures noir/blanc de période 4 (2+2) : la différence centrée vaut ±50 de L* sur chaque texel ;
    plan de 1 m portant 256 texels : 12 800 ΔE/m."""
    p, uv, f = _plan()
    atlas = np.zeros((256, 256, 3), np.uint8)
    atlas[:, (np.arange(256) // 2) % 2 == 1] = 255
    r = texture.mesurer(_glb(tmp_path / "r4.glb", [_prim(p, uv, f)], [_couleur()], [atlas]))
    assert r["nettete"]["rms"] == pytest.approx(50.0 * 256.0, rel=0.01)


def test_densite_independante_du_decoupage_et_de_la_soupe_sur_une_sphere(tmp_path):
    atlas = _bruit(256, 12)
    p, uv, f = _sphere(16, 32)
    p2, uv2, f2 = _sphere(48, 96)
    a = texture.mesurer(_glb(tmp_path / "a.glb", [_prim(p, uv, f)], [_couleur()], [atlas]))
    b = texture.mesurer(_glb(tmp_path / "b.glb", [_prim(p2, uv2, f2)], [_couleur()], [atlas]))
    s = texture.mesurer(_glb(tmp_path / "s.glb", [_prim(p2, uv2, f2, soupe=True)], [_couleur()], [atlas]))
    assert b["densite_texels"]["mediane"] == pytest.approx(a["densite_texels"]["mediane"], rel=0.05)
    assert b["nettete"]["rms"] == pytest.approx(a["nettete"]["rms"], rel=0.05)
    assert s["densite_texels"]["mediane"] == pytest.approx(b["densite_texels"]["mediane"], rel=1e-3)
    assert s["nettete"]["rms"] == pytest.approx(b["nettete"]["rms"], rel=0.02)
    assert s["coutures"]["aretes_de_couture"] == b["coutures"]["aretes_de_couture"]


# ------------------------------------------------------------------------------------------ invariances


def _cube_bruit(tmp_path, nom="c.glb", cote=1.0, matrice=None):
    case = lambda i, j: (i * 64 / 192, (i * 64 + 64) / 192, j * 64 / 128, (j * 64 + 64) / 128)  # noqa: E731
    rect = {"+Z": case(0, 0), "-Z": case(1, 0), "+X": case(2, 0), "-X": case(0, 1), "+Y": case(1, 1), "-Y": case(2, 1)}
    p, uv, f = _cube(rect, cote)
    atlas = np.random.default_rng(8).integers(0, 256, size=(128, 192, 3), dtype=np.uint8)
    return _glb(tmp_path / nom, [_prim(p, uv, f)], [_couleur()], [atlas], matrice=matrice)


def _empreinte(r: dict, echelle: float = 1.0) -> dict:
    return {"aire": r["aire"] / echelle ** 2, "densite": r["densite_texels"]["mediane"] * echelle,
            "aniso": r["etirement"]["anisotropie_mediane"], "nettete": r["nettete"]["rms"] * echelle,
            "fine": r["resolution_effective"]["part_octave_la_plus_fine"],
            "couvert": r["etirement"]["recouvrement"]["couverture_de_l_atlas"],
            "noir": r["peinture"]["part_noire"], "coutures": r["coutures"]["aretes_de_couture"],
            "de": r["coutures"]["couleur_delta_e"]["mediane"], "metal": r["variation_matiere"]["rugosite_moyenne"]}


def _egal(a: dict, b: dict) -> None:
    for cle in a:
        assert b[cle] == pytest.approx(a[cle], rel=0.02, abs=0.01), cle


def test_unite_multipliee_par_mille(tmp_path):
    ref = _empreinte(texture.mesurer(_cube_bruit(tmp_path, "m.glb")))
    mm = texture.mesurer(_cube_bruit(tmp_path, "mm.glb", cote=1000.0))
    _egal(ref, _empreinte(mm, echelle=1000.0))
    assert mm["densite_texels"]["rapport_dos_sur_face"] == pytest.approx(1.0, rel=1e-3)


def test_rotation_et_translation_rigides_du_noeud(tmp_path):
    ref = texture.mesurer(_cube_bruit(tmp_path, "m.glb"))
    t = 0.9
    M = np.eye(4)
    M[:3, :3] = [[np.cos(t), -np.sin(t), 0], [np.sin(t), np.cos(t), 0], [0, 0, 1]]   # tour autour de Z : +Z reste +Z
    M[:3, 3] = [5.0, -3.0, 2.0]
    tourne = texture.mesurer(_cube_bruit(tmp_path, "r.glb", matrice=M))
    _egal(_empreinte(ref), _empreinte(tourne))
    assert tourne["directions_part_aire"]["+Z"] == pytest.approx(1 / 6, abs=1e-6)


@pytest.mark.parametrize("miroir", [[-1, 1, 1], [1, -1, 1], [-1, -1, -1]])
def test_noeud_en_miroir_ne_change_aucune_mesure(tmp_path, miroir):
    """Un déterminant négatif retourne le sens des faces : la surface vue est la même, les mesures aussi."""
    ref = texture.mesurer(_cube_bruit(tmp_path, "m.glb"))
    M = np.diag(miroir + [1.0])
    r = texture.mesurer(_cube_bruit(tmp_path, "x.glb", matrice=M))
    _egal(_empreinte(ref), _empreinte(r))
    assert r["aire"] == pytest.approx(ref["aire"], rel=1e-6)


def test_miroir_porte_par_un_noeud_parent(tmp_path):
    ref = texture.mesurer(_cube_bruit(tmp_path, "m.glb"))
    base = _cube_bruit(tmp_path, "b.glb")

    def parent(gltf):
        gltf["nodes"].append({"scale": [-2.0, 2.0, 2.0], "children": [0]})
        gltf["scenes"][0]["nodes"] = [len(gltf["nodes"]) - 1]

    r = texture.mesurer(_modifier(base, parent))
    assert r["aire"] == pytest.approx(4.0 * ref["aire"], rel=1e-6)
    assert r["densite_texels"]["mediane"] == pytest.approx(ref["densite_texels"]["mediane"] / 2.0, rel=1e-4)
    assert r["etirement"]["anisotropie_mediane"] == pytest.approx(ref["etirement"]["anisotropie_mediane"], abs=1e-4)
    assert r["nettete"]["rms"] == pytest.approx(ref["nettete"]["rms"] / 2.0, rel=0.02)


def test_echelle_non_uniforme_du_noeud_se_lit_dans_l_anisotropie(tmp_path):
    p, uv, f = _plan()
    atlas = _bruit(128, 6)
    sans = texture.mesurer(_glb(tmp_path / "a.glb", [_prim(p, uv, f)], [_couleur()], [atlas]))
    avec = texture.mesurer(_glb(tmp_path / "b.glb", [_prim(p, uv, f)], [_couleur()], [atlas],
                                matrice=np.diag([4.0, 1.0, 1.0, 1.0])))
    assert sans["etirement"]["anisotropie_mediane"] == pytest.approx(1.0, abs=1e-4)
    assert avec["etirement"]["anisotropie_mediane"] == pytest.approx(4.0, rel=1e-4)
    assert avec["densite_texels"]["mediane"] == pytest.approx(64.0, rel=1e-4)       # √(128 × 32)


# ------------------------------------------------------------------------------------------ entrées dégénérées


def test_fichier_absent_maillage_vide_et_zero_aire(tmp_path):
    assert texture.mesurer(tmp_path / "absent.glb")["mesurable"] is False
    assert texture.mesurer(_glb(tmp_path / "vide.glb", []))["mesurable"] is False
    p, uv, f = _plan()
    plat = np.zeros_like(p)
    r = texture.mesurer(_glb(tmp_path / "zero.glb", [_prim(plat, uv, f)], [_couleur()], [_bruit(32)]))
    assert r["mesurable"] is False and r["motif"]


def test_une_seule_face_texturee_est_mesuree_sans_inventer_de_couture(tmp_path):
    p, uv, f = _plan()
    r = texture.mesurer(_glb(tmp_path / "un.glb", [_prim(p, uv, f[:1])], [_couleur()], [_bruit(64)]))
    assert r["faces"] == 1
    # Demi-carré : 0,5 m² qui couvre la moitié d'un atlas 64×64 (2 048 texels) → √(2048 / 0,5) = 64 texels/m.
    assert r["densite_texels"]["mediane"] == pytest.approx(64.0, rel=1e-4)
    assert r["coutures"]["mesurable"] is False and r["coutures"]["motif"]
    assert r["etirement"]["recouvrement"]["part_de_l_espace_couvert"] == 0.0


def test_une_texture_d_un_seul_texel_ne_plante_pas(tmp_path):
    p, uv, f = _plan()
    r = texture.mesurer(_glb(tmp_path / "un_texel.glb", [_prim(p, uv, f)], [_couleur()],
                             [np.full((1, 1, 3), 200, np.uint8)]))
    assert r["densite_texels"]["mediane"] == pytest.approx(1.0, rel=1e-4)
    assert r["resolution_effective"]["mesurable"] is False and r["resolution_effective"]["motif"]


def test_un_maillage_sans_peau_est_mesure_normalement(tmp_path):
    p, uv, f = _plan()
    r = texture.mesurer(_glb(tmp_path / "sans_peau.glb", [_prim(p, uv, f)], [_couleur()], [_bruit(64)]))
    assert r["mesurable"] is True and r["densite_texels"]["mesurable"] is True


def test_sans_aucune_donnee_de_texture_le_fichier_n_est_pas_mesurable(tmp_path):
    """DÉFAUT : sans texture, ou sans UV, le rapport global dit `mesurable: True` alors que toutes les
    sections de texture sont `False`. Un lecteur qui teste le champ de tête lit un succès."""
    p, uv, f = _plan()
    nu = texture.mesurer(_glb(tmp_path / "nu.glb", [_prim(p, uv, f)], [{}]))
    sans_uv = texture.mesurer(_glb(tmp_path / "sans_uv.glb", [{"positions": p, "uv": None, "indices": f, "materiau": 0}],
                                   [_couleur()], [_bruit(64)]))
    for r in (nu, sans_uv):
        sections = [r[s]["mesurable"] for s in ("densite_texels", "etirement", "peinture", "nettete", "coutures")]
        assert not any(sections)
        assert r["mesurable"] is False, "aucune grandeur de texture n'est mesurable, le rapport global l'est"


def test_position_non_finie_est_un_echec_mesure_pas_une_exception(tmp_path):
    """DÉFAUT : un NaN dans les positions fait lever ValueError (« repeats may not contain negative values »)."""
    p, uv, f = _plan()
    p = p.copy()
    p[0, 0] = np.nan
    r = texture.mesurer(_glb(tmp_path / "nan.glb", [_prim(p, uv, f)], [_couleur()], [_bruit(64)]))
    assert r["mesurable"] is False


def test_indice_hors_limites_est_un_echec_mesure_pas_une_exception(tmp_path):
    """DÉFAUT : un indice de sommet inexistant fait lever IndexError au lieu de rendre `mesurable: False`."""
    p, uv, f = _plan()
    r = texture.mesurer(_glb(tmp_path / "oor.glb", [_prim(p, uv, np.array([[0, 1, 99]]))], [_couleur()], [_bruit(64)]))
    assert r["mesurable"] is False


def test_accesseur_plus_long_que_le_tampon_n_est_pas_lu_dans_la_memoire_voisine(tmp_path):
    """DÉFAUT : un accesseur qui déclare 4 000 sommets sur un tampon de 4 est lu hors tampon (as_strided) ;
    le rapport dit `mesurable: True` après des RuntimeWarning, sans aucune limite."""
    p, uv, f = _plan()
    base = _glb(tmp_path / "a.glb", [_prim(p, uv, f)], [_couleur()], [_bruit(64)])

    def gonfler(gltf):
        gltf["accessors"][0]["count"] = 4000

    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        r = texture.mesurer(_modifier(base, gonfler))
    assert r["mesurable"] is False or r["limites"], "lecture hors tampon rapportée comme un succès sans réserve"


# ------------------------------------------------------------------------------------------ défauts de mesure


def test_normales_a_la_couture_ne_mesurent_pas_la_geometrie(tmp_path):
    """DÉFAUT : une carte de normales parfaitement plate (aucune perturbation cuite) sur deux plans formant
    une charnière à 90°, un îlot par plan. La carte est continue ; le module rapporte 90° de discontinuité
    à la couture : c'est l'angle entre les normales géométriques des deux faces, pas un défaut de cuisson.
    Sur le volume réel mono-vue, la géométrie seule donne déjà 44° à la couture contre 23° « mesurés »."""
    g, d = _plan(u=(0.05, 0.45)), _plan(u=(0.55, 0.95))
    x = d[0][:, 0].copy()
    pd = d[0].copy()
    pd[:, 0], pd[:, 2] = 1.0 + x * np.cos(np.pi / 2), -x * np.sin(np.pi / 2)
    p = np.concatenate([g[0], pd])
    uv = np.concatenate([g[1], d[1]])
    f = np.concatenate([g[2], d[2] + 4])
    couleur = np.full((256, 256, 3), 105, np.uint8)
    plate = np.full((256, 256, 3), (128, 128, 255), np.uint8)
    m = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}, "normalTexture": {"index": 1}}
    c = texture.mesurer(_glb(tmp_path / "ch.glb", [_prim(p, uv, f)], [m], [couleur, plate]))["coutures"]
    assert c["aretes_de_couture"] == 1
    assert c["normales_angle_deg"]["mediane"] < 5.0, "carte plate = aucune discontinuité cuite"


def test_non_peint_ne_confond_pas_un_aplat_blanc_avec_le_fond_dilate(tmp_path):
    """DÉFAUT : atlas dilaté (les texels libres recopient le bord de l'îlot), îlot dont la moitié est un
    blanc peint réellement. La « couleur de remplissage » devient ce blanc et la moitié de la surface est
    déclarée non peinte, sans aucun doute exprimé (part des texels libres : 1,0)."""
    atlas = np.zeros((256, 256, 3), np.uint8)
    atlas[:, :64] = _bruit(256, 3)[:, :64]
    atlas[:, 64:128] = 255
    utilise = np.zeros((256, 256), bool)
    utilise[:, :128] = True
    p, uv, f = _plan(u=(0.0, 0.5))
    r = texture.mesurer(_glb(tmp_path / "dil.glb", [_prim(p, uv, f)], [_couleur()], [_dilater(atlas, utilise)]))
    assert r["peinture"]["mesurable"] is False or r["peinture"]["part_non_peinte"] < 0.05


def test_non_peint_sur_un_albedo_presque_blanc_dilate(tmp_path):
    """DÉFAUT : comme sur les fichiers réels (kitsune, buste : (254,254,254) est la couleur la plus fréquente
    des texels libres, 0,06 à 0,6 % d'entre eux, voisine de (253,253,253)...). Atlas entièrement peint dans
    des gris 250..255, dilaté : aucun texel n'est jamais resté non peint, le module en trouve plus de 10 %."""
    gris = np.random.default_rng(1).integers(250, 256, size=(256, 256), dtype=np.uint8)
    atlas = np.repeat(gris[..., None], 3, axis=2)
    utilise = np.zeros((256, 256), bool)
    utilise[:, :128] = True
    p, uv, f = _plan(u=(0.0, 0.5))
    r = texture.mesurer(_glb(tmp_path / "blanc.glb", [_prim(p, uv, f)], [_couleur()], [_dilater(atlas, utilise)]))
    assert r["peinture"]["mesurable"] is False or r["peinture"]["part_non_peinte"] < 0.02


def test_non_peint_sur_atlas_dilate_ne_rend_pas_zero_quand_un_tiers_est_reste_vierge(tmp_path):
    """DÉFAUT : un tiers de l'îlot est resté à la valeur initiale du baker (gris 128 uni), les texels libres
    ont été dilatés (aucune couleur dominante). Le module rapporte `mesurable: True` et une part de l'ordre
    de 1e-4 : un zéro optimiste, alors que la vérité est 0,3. Il devrait déclarer la mesure indéfinie."""
    atlas = np.zeros((256, 256, 3), np.uint8)
    atlas[:, :128] = _bruit(256, 7)[:, :128]
    atlas[:, :38] = 128
    utilise = np.zeros((256, 256), bool)
    utilise[:, :128] = True
    p, uv, f = _plan(u=(0.0, 0.5))
    r = texture.mesurer(_glb(tmp_path / "vierge.glb", [_prim(p, uv, f)], [_couleur()], [_dilater(atlas, utilise)]))
    assert r["peinture"]["mesurable"] is False or r["peinture"]["part_non_peinte"] > 0.2


def test_l_echantillonneur_clamp_est_respecte(tmp_path):
    """DÉFAUT : le sampler (wrapS/wrapT = CLAMP_TO_EDGE) est ignoré. Avec u ∈ [0, 2], le viewer étire la
    dernière colonne sur toute la seconde moitié ; le module lisait la texture répétée et rendait la même
    netteté que pour un sampler REPEAT.

    Correction de la contre-épreuve : la dernière colonne étirée n'est un aplat que si elle est uniforme. Sur
    du bruit, elle varie encore le long de v : la seconde moitié est rayée, pas plate, et la variation y perd
    seulement sa composante en u (rapport attendu √0,75 ≈ 0,87, pas moins de 0,75). Le cas « aplat » se
    construit donc avec une dernière colonne uniforme, et le cas rayé se vérifie à sa valeur."""

    def clamp(gltf):
        gltf["samplers"] = [{"wrapS": 33071, "wrapT": 33071}]
        gltf["textures"][0]["sampler"] = 0

    p, uv, f = _plan(u=(0.0, 2.0))
    bruit = _bruit(128, 5)
    raye = _glb(tmp_path / "raye.glb", [_prim(p, uv, f)], [_couleur()], [bruit])
    a = texture.mesurer(raye)["nettete"]["rms"]
    b = texture.mesurer(_modifier(raye, clamp))["nettete"]["rms"]
    assert b == pytest.approx(np.sqrt(0.75) * a, rel=0.05), "seconde moitié rayée : seule la variation en u disparaît"

    uni = bruit.copy()
    uni[:, -1] = 128
    plat = _glb(tmp_path / "plat.glb", [_prim(p, uv, f)], [_couleur()], [uni])
    a = texture.mesurer(plat)["nettete"]["rms"]
    b = texture.mesurer(_modifier(plat, clamp))["nettete"]["rms"]
    assert b < 0.75 * a, "la moitié de la surface est un aplat sous CLAMP_TO_EDGE"


def test_la_soudure_confond_les_sommets_plus_proches_qu_un_millionieme_de_la_diagonale(tmp_path):
    """DÉFAUT : le module annonce confondre deux sommets plus proches que 1e-6 de la diagonale, mais
    arrondit sur une grille : des sommets distants de 1e-7 tombent de part et d'autre d'une maille et leur
    couture disparaît (62 arêtes de couture exactes, 56 après un bruit de 1e-7 sur les positions)."""
    p, uv, f = _sphere(64, 128)
    atlas = _bruit(128, 2)
    exact = texture.mesurer(_glb(tmp_path / "e.glb", [_prim(p, uv, f)], [_couleur()], [atlas]))["coutures"]
    bruit = (np.random.default_rng(0).random(p.shape) - 0.5) * 2e-7
    proche = texture.mesurer(_glb(tmp_path / "b.glb", [_prim(p + bruit, uv, f)], [_couleur()], [atlas]))["coutures"]
    assert proche["aretes_de_couture"] >= 0.95 * exact["aretes_de_couture"]


def test_la_nettete_voit_la_plus_haute_frequence(tmp_path):
    """DÉFAUT : la différence centrée est aveugle à la période de 2 texels (le texel d'à côté vaut celui
    de l'autre côté). Des rayures d'un texel noir/blanc, la texture la plus fine possible, ont une netteté
    de 0, comme un aplat, alors que la décomposition de Haar du même fichier les place à 2 texels."""
    p, uv, f = _plan()
    fines = np.zeros((256, 256, 3), np.uint8)
    fines[:, ::2] = 255
    plat = np.full((256, 256, 3), 128, np.uint8)
    r = texture.mesurer(_glb(tmp_path / "fines.glb", [_prim(p, uv, f)], [_couleur()], [fines]))
    assert r["resolution_effective"]["longueur_d_onde_mediane_texels"] == 2
    q = texture.mesurer(_glb(tmp_path / "plat.glb", [_prim(p, uv, f)], [_couleur()], [plat]))
    assert q["nettete"]["rms"] == pytest.approx(0.0, abs=1e-6)
    assert r["nettete"]["rms"] > 1000.0, "des rayures de 1 texel noir/blanc sont lues comme un aplat"
