"""Cuisson de la carte de normales depuis une surface fine : réponses connues, sans carte graphique.

Chaque test construit une surface fine dont la normale est connue en tout point (plan bosselé, sphère), un maillage
livré grossier qui la porte (plan, icosaèdre), cuit, puis relit la carte dans le repère tangent glTF et compare à
la normale vraie.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "application" / "python-services"))

import normales_cuites as nc  # noqa: E402


# ------------------------------------------------------------------------------------------- surfaces

def grille(n: int, hauteur=None, x0=0.0, x1=1.0):
    """Grille n × n de [x0, x1] × [0, 1], z = hauteur(x, y)."""
    xs, ys = np.meshgrid(np.linspace(x0, x1, n), np.linspace(0, 1, n), indexing="xy")
    zs = np.zeros_like(xs) if hauteur is None else hauteur(xs, ys)
    s = np.column_stack([xs.ravel(), ys.ravel(), zs.ravel()])
    i = np.arange(n * n).reshape(n, n)
    a, b, c, d = i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, 1:].ravel(), i[1:, :-1].ravel()
    f = np.concatenate([np.column_stack([a, b, c]), np.column_stack([a, c, d])])
    return s, f


AMPLITUDE, ONDE = 0.01, 2 * np.pi * 3


def bosses_x(x, y):
    return AMPLITUDE * np.sin(ONDE * x)


def bosses_y(x, y):
    return AMPLITUDE * np.sin(ONDE * y)


def normale_bosses_x(x):
    n = np.column_stack([-AMPLITUDE * ONDE * np.cos(ONDE * x), np.zeros_like(x), np.ones_like(x)])
    return n / np.linalg.norm(n, axis=1, keepdims=True)


def normale_monde(carte, uv, normales, tangentes, faces, face, bary):
    """Ce que fait un lecteur glTF : valeur de la carte au texel → normale monde dans le repère interpolé."""
    h, w = carte.shape[:2]
    x = np.clip(np.floor(uv[:, 0] * w).astype(int), 0, w - 1)
    y = np.clip(np.floor(uv[:, 1] * h).astype(int), 0, h - 1)
    n_ts = nc.decoder(carte[y, x])
    n, t, b = nc.repere_au_point(normales, tangentes, faces, face, bary)
    m = n_ts[:, 0:1] * t + n_ts[:, 1:2] * b + n_ts[:, 2:3] * n
    return m / np.linalg.norm(m, axis=1, keepdims=True)


def angle(a, b):
    return np.degrees(np.arccos(np.clip((a * b).sum(axis=1), -1, 1)))


def echantillons(sommets, faces, uv, nombre, graine=3):
    p, face, bary = nc.points_sur_la_surface(sommets, faces, nombre, graine)
    uvp = (bary[:, :, None] * uv[faces[face]]).sum(axis=1)
    return p, face, bary, uvp


# ------------------------------------------------------------------------------------------- tests

def test_plan_bossele_contre_plan_retrouve_la_pente():
    fin_s, fin_f = grille(241, bosses_x)
    s, f = grille(5)
    uv = np.column_stack([s[:, 0], 1.0 - s[:, 1]])          # u = x, v glTF = 1 − y : T = +x, B = +y
    n = np.tile([0.0, 0.0, 1.0], (len(s), 1))
    r = nc.cuire(s, f, uv, n, (fin_s, fin_f), 256, 256)
    rap = r["rapport"]
    assert rap["part_dans_la_cage"] > 0.97
    assert abs(rap["cage"] - AMPLITUDE) < 0.15 * AMPLITUDE      # le 99e centile de l'écart mesuré
    t = r["tangentes"]
    assert np.allclose(t[:, :3], [1, 0, 0], atol=1e-9) and (t[:, 3] == 1).all()
    p, face, bary, uvp = echantillons(s, f, uv, 4000)
    interieur = (uvp > 0.01).all(axis=1) & (uvp < 0.99).all(axis=1)
    m = normale_monde(r["carte"], uvp, n, t, f, face, bary)[interieur]
    vraie = normale_bosses_x(p[interieur, 0])
    e = angle(m, vraie)
    pente = np.degrees(np.arctan(AMPLITUDE * ONDE))
    assert np.median(e) < 0.6 and np.percentile(e, 99) < 2.0
    # La carte porte bien la pente connue (et pas une surface plate).
    assert abs(np.percentile(angle(m, np.array([[0, 0, 1.0]])), 99) - pente) < 1.5


def icosphere(niveaux):
    import trimesh

    m = trimesh.creation.icosphere(subdivisions=niveaux, radius=1.0)
    return np.asarray(m.vertices, np.float64), np.asarray(m.faces, np.int64)


def icosaedre_deplie():
    """Icosaèdre aux faces séparées, chaque face posée dans sa propre case de l'atlas, ombrage plat (normale de la
    face sur ses trois sommets). Des normales radiales interpolées seraient déjà celles de la sphère le long du
    rayon (Σλᵢvᵢ est colinéaire au point) : la carte n'aurait rien à ajouter."""
    s0, f0 = icosphere(0)
    s = s0[f0.reshape(-1)]
    f = np.arange(len(s)).reshape(-1, 3)
    cases = int(np.ceil(np.sqrt(len(f0))))
    uv = np.zeros((len(s), 2))
    for i in range(len(f0)):
        cx, cy = (i % cases) / cases, (i // cases) / cases
        marge = 0.08 / cases
        uv[3 * i] = [cx + marge, cy + marge]
        uv[3 * i + 1] = [cx + 1.0 / cases - marge, cy + marge]
        uv[3 * i + 2] = [cx + marge, cy + 1.0 / cases - marge]
    nf, _ = nc.normales_de_faces(s, f)
    return s, f, uv, np.repeat(nf, 3, axis=0)


def test_sphere_fine_contre_icosaedre_grossier():
    fin_s, fin_f = icosphere(6)
    s, f, uv, n = icosaedre_deplie()
    r = nc.cuire(s, f, uv, n, (fin_s, fin_f), 512, 512)
    assert r["rapport"]["part_dans_la_cage"] > 0.97
    p, face, bary, uvp = echantillons(s, f, uv, 3000)
    m = normale_monde(r["carte"], uvp, n, r["tangentes"], f, face, bary)
    # Normale vraie : celle de la sphère unité là où la normale interpolée du livré la rencontre.
    ni, _, _ = nc.repere_au_point(n, r["tangentes"], f, face, bary)
    pb = (p * ni).sum(axis=1)
    t = -pb + np.sqrt(pb ** 2 - (p * p).sum(axis=1) + 1.0)
    q = p + t[:, None] * ni
    vraie = q / np.linalg.norm(q, axis=1, keepdims=True)
    e = angle(m, vraie)
    assert np.median(e) < 0.8 and np.percentile(e, 99) < 2.5
    # Sans la carte, l'icosaèdre s'écarte nettement plus de la sphère.
    assert np.median(angle(ni, vraie)) > 3 * np.median(e)


def test_coutures_uv_sans_saut():
    """Deux îlots, le second tourné de 90° dans l'atlas : les octets diffèrent, la normale monde est la même."""
    fin_s, fin_f = grille(241, bosses_y)
    s_g, f_g = grille(5, x0=0.0, x1=0.5)
    s_d, f_d = grille(5, x0=0.5, x1=1.0)
    uv_g = np.column_stack([s_g[:, 0] * 0.9, 1.0 - s_g[:, 1] * 0.45])               # îlot du haut
    uv_d = np.column_stack([0.5 + s_d[:, 1] * 0.45, 0.05 + (s_d[:, 0] - 0.5) * 0.9])  # tourné de 90°
    s = np.concatenate([s_g, s_d])
    f = np.concatenate([f_g, f_d + len(s_g)])
    uv = np.concatenate([uv_g, uv_d])
    n = np.tile([0.0, 0.0, 1.0], (len(s), 1))
    r = nc.cuire(s, f, uv, n, (fin_s, fin_f), 512, 512)
    t = r["tangentes"]
    assert not np.allclose(t[: len(s_g), :3].mean(axis=0), t[len(s_g):, :3].mean(axis=0))
    # Points de la couture x = 0,5 lus dans chaque îlot.
    y = np.linspace(0.05, 0.95, 200)
    cote = []
    for decal, nf, ss in ((0, len(f_g), s_g), (len(f_g), len(f_d), s_d)):
        fl = f[decal:decal + nf]
        tri = s[fl]
        pts = np.column_stack([np.full_like(y, 0.5), y, np.zeros_like(y)])
        # face et barycentriques de chaque point dans l'îlot (plan z = 0 : géométrie 2D exacte)
        a, b, c = tri[:, 0, :2], tri[:, 1, :2], tri[:, 2, :2]
        trouve_f, trouve_b = [], []
        for q in pts[:, :2]:
            v0, v1, v2 = b - a, c - a, q - a
            d00, d01, d11 = (v0 * v0).sum(1), (v0 * v1).sum(1), (v1 * v1).sum(1)
            d20, d21 = (v2 * v0).sum(1), (v2 * v1).sum(1)
            den = d00 * d11 - d01 * d01
            bv = (d11 * d20 - d01 * d21) / den
            bw = (d00 * d21 - d01 * d20) / den
            ok = np.flatnonzero((bv >= -1e-9) & (bw >= -1e-9) & (bv + bw <= 1 + 1e-9))[0]
            trouve_f.append(decal + ok)
            trouve_b.append([1 - bv[ok] - bw[ok], bv[ok], bw[ok]])
        face, bary = np.array(trouve_f), np.array(trouve_b)
        uvp = (bary[:, :, None] * uv[f[face]]).sum(axis=1)
        cote.append(normale_monde(r["carte"], uvp, n, t, f, face, bary))
    e = angle(cote[0], cote[1])
    assert np.median(e) < 0.5 and e.max() < 1.5
    vraie_pente = np.degrees(np.arctan(AMPLITUDE * ONDE * np.abs(np.cos(ONDE * y))))
    assert np.percentile(angle(cote[0], np.array([[0, 0, 1.0]])), 99) > 0.8 * vraie_pente.max()


def test_repere_en_miroir_w_negatif():
    fin_s, fin_f = grille(241, bosses_x)
    s, f = grille(5)
    uv = np.column_stack([1.0 - s[:, 0], 1.0 - s[:, 1]])     # u = 1 − x : îlot en miroir
    n = np.tile([0.0, 0.0, 1.0], (len(s), 1))
    r = nc.cuire(s, f, uv, n, (fin_s, fin_f), 256, 256)
    t = r["tangentes"]
    assert (t[:, 3] == -1).all() and np.allclose(t[:, :3], [-1, 0, 0], atol=1e-9)
    assert r["rapport"]["repere_tangent"]["part_en_miroir"] == 1.0
    p, face, bary, uvp = echantillons(s, f, uv, 3000)
    interieur = (uvp > 0.01).all(axis=1) & (uvp < 0.99).all(axis=1)
    m = normale_monde(r["carte"], uvp, n, t, f, face, bary)[interieur]
    e = angle(m, normale_bosses_x(p[interieur, 0]))
    assert np.median(e) < 0.6 and np.percentile(e, 99) < 2.0


def test_surface_fine_absente_dans_la_cage_repli_dit():
    """La moitié droite du livré n'a pas de surface fine dans la cage : repli au plus proche, compté et dit."""
    fin_s, fin_f = grille(121, bosses_x, x0=0.0, x1=0.5)
    s, f = grille(9)
    uv = np.column_stack([s[:, 0], 1.0 - s[:, 1]])
    n = np.tile([0.0, 0.0, 1.0], (len(s), 1))
    r = nc.cuire(s, f, uv, n, (fin_s, fin_f), 128, 128, cage=2 * AMPLITUDE)
    rap = r["rapport"]
    assert 0.4 < rap["part_repli_au_plus_proche"] < 0.6
    assert abs(rap["part_dans_la_cage"] + rap["part_repli_au_plus_proche"] - 1.0) < 1e-9
    assert "motif_repli" in rap and rap["distance_mediane_du_repli"] > 2 * AMPLITUDE


def test_dilatation_des_marges_et_valeurs_hors_ilots():
    couvert = np.zeros((8, 8), dtype=bool)
    couvert[2:4, 2:4] = True
    carte = np.zeros((8, 8, 3), dtype=np.uint8)
    carte[2:4, 2:4] = [10, 20, 250]
    d = nc.dilater(carte, couvert)
    assert (d == [10, 20, 250]).all()


def test_point_triangle_regions():
    a, b, c = np.array([0.0, 0, 0]), np.array([1.0, 0, 0]), np.array([0.0, 1, 0])
    cas = {(0.2, 0.2, 1.0): (0.2, 0.2, 0.0), (-1.0, -1.0, 0.0): (0, 0, 0), (2.0, -0.5, 0.0): (1, 0, 0),
           (0.5, -1.0, 0.0): (0.5, 0, 0), (1.0, 1.0, 0.0): (0.5, 0.5, 0), (-1.0, 0.5, 0.0): (0, 0.5, 0),
           (-0.5, 3.0, 0.0): (0, 1, 0)}
    p = np.array(list(cas))
    q, _ = nc._point_triangle(p, np.tile(a, (len(p), 1)), np.tile(b, (len(p), 1)), np.tile(c, (len(p), 1)))
    assert np.allclose(q, np.array(list(cas.values())), atol=1e-12)


def test_premier_contact_exact_contre_force_brute():
    rng = np.random.default_rng(0)
    fin_s, fin_f = icosphere(3)
    surf = nc.SurfaceFine(fin_s, fin_f)
    o = rng.normal(size=(500, 3)) * 0.3
    d = rng.normal(size=(500, 3))
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    t, face, _ = surf.premier_contact(o, d, 2.0)
    tri = fin_s[fin_f]
    brute = nc._rayon_triangle(o[:, None], d[:, None], tri[None, :, 0], tri[None, :, 1], tri[None, :, 2])
    tb = brute.min(axis=1)
    tb = np.where(tb <= 2.0, tb, np.inf)
    assert np.allclose(t, tb)


def test_simplification_garde_les_uv():
    s, f = grille(41, bosses_x)
    uv = np.column_stack([0.1 + 0.8 * s[:, 0], 0.95 - 0.9 * s[:, 1]])
    r = nc.simplifier_en_gardant_les_uv(s, f, uv, 300)
    assert r["faces_apres"] <= 320
    attendu = np.column_stack([0.1 + 0.8 * r["sommets"][:, 0], 0.95 - 0.9 * r["sommets"][:, 1]])
    assert np.abs(r["uv"] - attendu).max() < 1e-4


# ------------------------------------------------------------------------------------------- fichier

def glb_de_test(chemin: Path, sommets, faces, uv, normales, *, carte=None, couleur=None, tangentes=None,
                double=True, echelle=1.0):
    """GLB minimal : une primitive, un matériau (couleur de base et, au besoin, carte de normales)."""
    vues: dict[int, bytes] = {}
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
            "bufferViews": [], "accessors": [], "buffers": [{}]}
    attributs = {"POSITION": nc.ajouter_accesseur(gltf, vues, sommets, "VEC3", bornes=True),
                 "NORMAL": nc.ajouter_accesseur(gltf, vues, normales, "VEC3"),
                 "TEXCOORD_0": nc.ajouter_accesseur(gltf, vues, uv, "VEC2")}
    if tangentes is not None:
        attributs["TANGENT"] = nc.ajouter_accesseur(gltf, vues, tangentes, "VEC4")
    indices = nc.ajouter_accesseur(gltf, vues, np.asarray(faces).reshape(-1), "SCALAR", entier=True)
    mat = {"pbrMetallicRoughness": {"metallicFactor": 0.0}, "doubleSided": double}
    gltf["images"], gltf["textures"] = [], []
    for cle, image in (("couleur", couleur), ("carte", carte)):
        if image is None:
            continue
        vue = nc._nouvelle_vue(gltf, vues, nc._png(image))
        gltf["images"].append({"bufferView": vue, "mimeType": "image/png"})
        gltf["textures"].append({"source": len(gltf["images"]) - 1})
        if cle == "couleur":
            mat["pbrMetallicRoughness"]["baseColorTexture"] = {"index": len(gltf["textures"]) - 1}
        else:
            mat["normalTexture"] = {"index": len(gltf["textures"]) - 1, "scale": echelle}
    gltf["materials"] = [mat]
    gltf["meshes"] = [{"primitives": [{"attributes": attributs, "indices": indices, "material": 0, "mode": 4}]}]
    nc.ecrire_glb(chemin, gltf, b"", vues)
    return chemin


def test_cuire_glb_ecrit_tangentes_et_ne_touche_qu_a_la_carte(tmp_path):
    from monde import glb_lecture

    fin_s, fin_f = grille(121, bosses_x)
    s, f = grille(5)
    uv = np.column_stack([s[:, 0], 1.0 - s[:, 1]])
    n = np.tile([0.0, 0.0, 1.0], (len(s), 1))
    couleur = (np.random.default_rng(1).random((64, 64, 3)) * 255).astype(np.uint8)
    inventee = np.full((64, 64, 3), [140, 120, 240], dtype=np.uint8)
    entree = glb_de_test(tmp_path / "livre.glb", s, f, uv, n, carte=inventee, couleur=couleur, echelle=0.38)
    np.savez(tmp_path / "decode.npz", vertices=fin_s.astype(np.float32), faces=fin_f.astype(np.int32),
             voxel_size=1.0 / 120)
    r = nc.cuire_glb(entree, tmp_path / "decode.npz", tmp_path / "cuit.glb", trier=None)
    assert r["ecrit"], r
    assert r["recalage"]["transformation"] == "tel quel"
    gltf, binaire = glb_lecture.lire(tmp_path / "cuit.glb")
    prim = gltf["meshes"][0]["primitives"][0]
    assert "TANGENT" in prim["attributes"]
    t = glb_lecture.accesseur(gltf, binaire, prim["attributes"]["TANGENT"])
    assert t.shape[1] == 4 and np.allclose(np.abs(t[:, 3]), 1)
    mat = gltf["materials"][0]
    assert mat["normalTexture"]["scale"] == 1.0
    assert np.array_equal(nc.image_de_texture(gltf, binaire, mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]),
                          couleur)
    cuite = nc.image_de_texture(gltf, binaire, mat["normalTexture"]["index"])
    assert cuite.shape == (64, 64, 3) and not np.array_equal(cuite, inventee)
    # Aucune image orpheline : la carte inventée a été remplacée, pas ajoutée à côté.
    assert len(gltf["images"]) == 2
    json.dumps(r)


def test_cuire_glb_ne_conclut_pas_si_le_decode_n_est_pas_la_surface(tmp_path):
    fin_s, fin_f = grille(61, bosses_x)
    s, f = grille(5)
    uv = np.column_stack([s[:, 0], 1.0 - s[:, 1]])
    n = np.tile([0.0, 0.0, 1.0], (len(s), 1))
    entree = glb_de_test(tmp_path / "livre.glb", s, f, uv, n)
    np.savez(tmp_path / "decode.npz", vertices=(fin_s + [0, 0, 5.0]).astype(np.float32),
             faces=fin_f.astype(np.int32), voxel_size=1.0 / 60)
    r = nc.cuire_glb(entree, tmp_path / "decode.npz", tmp_path / "cuit.glb", trier=None)
    assert not r["ecrit"] and "pas la surface" in r["motif"]
    assert not (tmp_path / "cuit.glb").exists()
