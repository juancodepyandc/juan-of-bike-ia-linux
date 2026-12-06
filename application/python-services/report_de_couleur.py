"""Reporter la couleur d'un GLB livré sur un autre maillage du même objet (solide imprimable, remaillage) : nouvel
atlas, chaque texel lu au point le plus proche de la surface livrée.

La loi, sans rien savoir du sujet :

1. Le maillage neuf est déplié (`atlas_8k.deplier`, xatlas, marge `atlas_8k.MARGE`) dans un atlas carré, d'abord
   de la résolution de la texture de couleur livrée, doublée tant que sa densité de texels (par unité de longueur)
   reste sous celle du fichier livré, jusqu'à `atlas_8k.RESOLUTION` : la couleur ne perd pas de finesse. Mesuré le
   06/12/2026 sur le solide de r1_tri : 4096² ne donne que 989 texels/m (64 294 îlots, marges comprises) contre
   2 246 pour l'atlas livré.
2. Chaque texel dont le centre tombe dans un triangle de l'atlas reçoit ce triangle et ses barycentriques
   (tramage exact des centres), donc son point 3D.
3. Ce point est porté au point le plus proche de la surface livrée : les `CANDIDATS` échantillons les plus proches
   d'un semis dense de la surface livrée désignent leurs triangles, le point exact le plus proche sur eux est
   pris (régions de Voronoï d'Ericson). Parmi les candidats à moins d'un `ECART_DE_FACE` du meilleur, celui dont la
   normale regarde du même côté que la surface neuve l'emporte : deux feuillets proches (un doigt contre l'autre,
   une lèvre) ne se volent pas leur couleur. La couleur de base y est lue comme la lit le juge
   (`juge_3d.rendu.couleur_de_base` : facteur, texture, COLOR_0), et le métal-rugosité dans sa texture quand le
   matériau en a une.
4. Les texels que ne couvre aucun centre (marges, îlots plus fins qu'un texel) reçoivent la valeur du texel couvert
   le plus proche : aucun texel non peint ne reste noir, ni aux mip-maps ni sur un triangle trop fin pour avoir un
   centre de texel.

Le fichier écrit porte les positions, normales lissées, UV, et un matériau aux facteurs de l'original.
"""
from __future__ import annotations

import json
import math
import os
import struct
import time
from pathlib import Path
from typing import Any

import numpy as np
from numba import njit

SCHEMA = "aurora.report-de-couleur.v1"
# Semis de la surface livrée pour trouver les triangles candidats : l'erreur sur le point le plus proche est
# majorée par l'espacement du semis (√(aire / nombre)) ; 8 millions sur 1,79 m² (personnage r1_tri) : 0,47 mm,
# sous le texel livré (atlas 4096² occupé à moitié : ~0,46 mm).
ECHANTILLONS = 8_000_000
CANDIDATS = 6
# Fraction de la taille : un candidat orienté comme la surface neuve l'emporte s'il est à moins de cet écart du
# plus proche. Définition : la surface neuve s'écarte de la livrée d'au plus un pas de grille (≈ 1e-3 à 2e-3 de la
# taille pour le solide imprimable) ; deux pas.
ECART_DE_FACE = 4e-3
LOT = 2_000_000


@njit(cache=True)
def _tramer(uv_px, faces, largeur, hauteur, face_de, l0_de, l1_de):
    """Centres de texels dans chaque triangle (coordonnées en pixels, centre du texel (c, r) en (c, r))."""
    for f in range(len(faces)):
        ax, ay = uv_px[faces[f, 0], 0], uv_px[faces[f, 0], 1]
        bx, by = uv_px[faces[f, 1], 0], uv_px[faces[f, 1], 1]
        cx, cy = uv_px[faces[f, 2], 0], uv_px[faces[f, 2], 1]
        det = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
        if det == 0.0:
            continue
        x0 = max(0, int(math.ceil(min(ax, bx, cx) - 1e-9)))
        x1 = min(largeur - 1, int(math.floor(max(ax, bx, cx) + 1e-9)))
        y0 = max(0, int(math.ceil(min(ay, by, cy) - 1e-9)))
        y1 = min(hauteur - 1, int(math.floor(max(ay, by, cy) + 1e-9)))
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                lb = ((x - ax) * (cy - ay) - (cx - ax) * (y - ay)) / det
                lc = ((bx - ax) * (y - ay) - (x - ax) * (by - ay)) / det
                la = 1.0 - lb - lc
                if la >= -1e-9 and lb >= -1e-9 and lc >= -1e-9:
                    face_de[y, x] = f
                    l0_de[y, x] = la
                    l1_de[y, x] = lb


def normales_lissees(sommets: np.ndarray, faces: np.ndarray) -> np.ndarray:
    t = sommets[faces]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    s = np.zeros_like(sommets)
    for k in range(3):
        np.add.at(s, faces[:, k], n)
    return s / np.maximum(np.linalg.norm(s, axis=1, keepdims=True), 1e-300)


def plus_proches(points: np.ndarray, normales: np.ndarray, modele: Any, taille: float
                 ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Face, barycentriques (l0, l1) et distance du point le plus proche de la surface du `modele`
    (`juge_3d.rendu.ModeleTexture`) pour chaque point ; préférence aux faces orientées comme `normales`."""
    from scipy.spatial import cKDTree

    from solide_imprimable import echantillonner, plus_proches_sur_triangles

    s, f = modele.sommets.astype(np.float64), modele.faces.astype(np.int64)
    ech, face_ech = echantillonner(s, f, ECHANTILLONS, graine=5)
    arbre = cKDTree(ech)
    t = s[f]
    n_face = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    face = np.empty(len(points), np.int64)
    dist = np.empty(len(points))
    q_retenu = np.empty((len(points), 3))
    ecart = ECART_DE_FACE * taille
    travailleurs = int(os.environ.get("OMP_NUM_THREADS", "0") or 0) or -1
    for debut in range(0, len(points), LOT):
        p = points[debut:debut + LOT]
        n = normales[debut:debut + LOT]
        _, voisins = arbre.query(p, k=CANDIDATS, workers=travailleurs)
        cand = face_ech[voisins]                                     # (m, K)
        d = np.empty(cand.shape)
        qs = np.empty(cand.shape + (3,))
        for k in range(CANDIDATS):
            tk = t[cand[:, k]]
            q = plus_proches_sur_triangles(p, tk[:, 0], tk[:, 1], tk[:, 2])
            qs[:, k] = q
            d[:, k] = np.linalg.norm(p - q, axis=1)
        meilleur = d.min(axis=1)
        accord = np.einsum("mkj,mj->mk", n_face[cand], n) > 0
        note = np.where(accord & (d <= meilleur[:, None] + ecart), d, d + 10.0 * taille)
        choix = np.argmin(note, axis=1)
        rang = np.arange(len(p))
        face[debut:debut + LOT] = cand[rang, choix]
        dist[debut:debut + LOT] = d[rang, choix]
        q_retenu[debut:debut + LOT] = qs[rang, choix]
    # Barycentriques du point retenu dans sa face.
    tf = t[face]
    v0, v1, v2 = tf[:, 1] - tf[:, 0], tf[:, 2] - tf[:, 0], q_retenu - tf[:, 0]
    d00, d01, d11 = (v0 * v0).sum(1), (v0 * v1).sum(1), (v1 * v1).sum(1)
    d20, d21 = (v2 * v0).sum(1), (v2 * v1).sum(1)
    den = d00 * d11 - d01 * d01
    with np.errstate(divide="ignore", invalid="ignore"):
        lb = np.where(den > 0, (d11 * d20 - d01 * d21) / den, 0.0)
        lc = np.where(den > 0, (d00 * d21 - d01 * d20) / den, 0.0)
    la = 1.0 - lb - lc
    return face, la, lb, dist


def _lineaire_vers_srgb8(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    s = np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1.0 / 2.4) - 0.055)
    return np.clip(np.rint(s * 255.0), 0, 255).astype(np.uint8)


def _remplir(image: np.ndarray, couvert: np.ndarray) -> np.ndarray:
    from scipy import ndimage

    if couvert.all() or not couvert.any():
        return image
    _, (iy, ix) = ndimage.distance_transform_edt(~couvert, return_indices=True)
    return image[iy, ix]


def _lire_gltf(chemin: Path) -> tuple[dict, bytes]:
    octets = chemin.read_bytes()
    n = struct.unpack("<I", octets[12:16])[0]
    gltf = json.loads(octets[20:20 + n])
    debut = 20 + n
    m = struct.unpack("<I", octets[debut:debut + 4])[0]
    return gltf, octets[debut + 8:debut + 8 + m]


def ecrire_glb(chemin: Path, sommets: np.ndarray, normales: np.ndarray, uv: np.ndarray, faces: np.ndarray,
               base_png: bytes, mr_png: bytes | None, materiau: dict[str, Any]) -> None:
    """GLB minimal : un maillage, un matériau, une ou deux textures PNG."""
    morceaux: list[bytes] = []
    vues: list[dict] = []
    acces: list[dict] = []

    def ajouter(donnees: bytes, cible: int | None = None) -> int:
        decalage = sum(len(m) for m in morceaux)
        morceaux.append(donnees + b"\0" * (-len(donnees) % 4))
        vue = {"buffer": 0, "byteOffset": decalage, "byteLength": len(donnees)}
        if cible is not None:
            vue["target"] = cible
        vues.append(vue)
        return len(vues) - 1

    def accesseur(tableau: np.ndarray, type_: str, composante: int, cible: int, bornes: bool = False) -> int:
        vue = ajouter(np.ascontiguousarray(tableau).tobytes(), cible)
        a = {"bufferView": vue, "componentType": composante, "count": int(len(tableau)), "type": type_}
        if bornes:
            a["min"] = [float(x) for x in tableau.min(axis=0)]
            a["max"] = [float(x) for x in tableau.max(axis=0)]
        acces.append(a)
        return len(acces) - 1

    i_pos = accesseur(sommets.astype(np.float32), "VEC3", 5126, 34962, bornes=True)
    i_nor = accesseur(normales.astype(np.float32), "VEC3", 5126, 34962)
    i_uv = accesseur(uv.astype(np.float32), "VEC2", 5126, 34962)
    i_ind = accesseur(faces.astype(np.uint32).reshape(-1), "SCALAR", 5125, 34963)
    images, textures = [], []
    for png in (base_png, mr_png):
        if png is None:
            continue
        images.append({"bufferView": ajouter(png), "mimeType": "image/png"})
        textures.append({"source": len(images) - 1, "sampler": 0})
    pbr = {"baseColorTexture": {"index": 0}, "baseColorFactor": materiau.get("baseColorFactor", [1, 1, 1, 1]),
           "metallicFactor": materiau.get("metallicFactor", 1.0), "roughnessFactor": materiau.get("roughnessFactor", 1.0)}
    if mr_png is not None:
        pbr["metallicRoughnessTexture"] = {"index": 1}
    gltf = {"asset": {"version": "2.0", "generator": "aurora report_de_couleur"},
            "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": i_pos, "NORMAL": i_nor, "TEXCOORD_0": i_uv},
                                        "indices": i_ind, "material": 0, "mode": 4}]}],
            "materials": [{"pbrMetallicRoughness": pbr, "alphaMode": "OPAQUE", "doubleSided": False}],
            "samplers": [{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}],
            "textures": textures, "images": images, "accessors": acces, "bufferViews": vues,
            "buffers": [{"byteLength": sum(len(m) for m in morceaux)}]}
    js = json.dumps(gltf, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    binaire = b"".join(morceaux)
    total = 12 + 8 + len(js) + 8 + len(binaire)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    provisoire = chemin.with_name(chemin.name + ".provisoire")
    with open(provisoire, "wb") as sortie:
        sortie.write(struct.pack("<III", 0x46546C67, 2, total))
        sortie.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        sortie.write(struct.pack("<II", len(binaire), 0x004E4942) + binaire)
    os.replace(provisoire, chemin)


def reporter(source_glb: str | Path, sommets: np.ndarray, faces: np.ndarray, sortie_glb: str | Path,
             resolution: int | None = None) -> dict[str, Any]:
    """Écrit `sortie_glb` : le maillage (sommets, faces), repère et unité de `source_glb`, coloré depuis lui.
    Rend le rapport (densités de texels, distances de report, couverture, durées)."""
    import atlas_8k
    from juge_3d import rendu
    from PIL import Image

    debut = time.monotonic()
    source_glb, sortie_glb = Path(source_glb), Path(sortie_glb)
    rapport: dict[str, Any] = {"schema": SCHEMA, "source": str(source_glb), "sortie": None}
    modele = rendu.charger(source_glb)
    sommets = np.asarray(sommets, np.float64)
    faces = np.asarray(faces, np.int64)
    taille = float(np.ptp(sommets, axis=0).max())
    gltf, binaire = _lire_gltf(source_glb)
    materiaux = gltf.get("materials") or [{}]
    mat0 = materiaux[0]
    pbr0 = mat0.get("pbrMetallicRoughness", {})
    if resolution is None:
        tailles = [max(im.shape[:2]) for im in modele.images.values()]
        resolution = int(max(tailles)) if tailles else 2048
    normales = normales_lissees(sommets, faces)
    densite_livree = densite_source(modele)
    t0 = time.monotonic()
    essais = []
    while True:
        depli, info = atlas_8k.deplier([(sommets, faces, normales)], resolution)
        essais.append({"resolution": resolution, "texels_par_unite": info["texels_par_unite"]})
        if densite_livree is None or info["texels_par_unite"] >= densite_livree or resolution >= atlas_8k.RESOLUTION:
            break
        resolution = min(2 * resolution, atlas_8k.RESOLUTION)
    d = depli[0]
    rapport["atlas"] = {"resolution": resolution, **{k: info[k] for k in ("iles", "texels_par_unite", "utilisation")},
                        "essais": essais, "duree_s": round(time.monotonic() - t0, 1)}
    s2, f2, uv2 = sommets[d["source"]], d["faces"], d["uv"]
    n2 = normales[d["source"]]
    face_de = np.full((resolution, resolution), -1, np.int32)
    l0 = np.zeros((resolution, resolution), np.float32)
    l1 = np.zeros((resolution, resolution), np.float32)
    t0 = time.monotonic()
    _tramer(uv2 * resolution - 0.5, f2, resolution, resolution, face_de, l0, l1)
    couvert = face_de >= 0
    lignes, colonnes = np.nonzero(couvert)
    fc = face_de[lignes, colonnes].astype(np.int64)
    a, b = l0[lignes, colonnes].astype(np.float64), l1[lignes, colonnes].astype(np.float64)
    del l0, l1, face_de
    tri = s2[f2[fc]]
    points = tri[:, 0] * a[:, None] + tri[:, 1] * b[:, None] + tri[:, 2] * (1 - a - b)[:, None]
    nt = n2[f2[fc]]
    npts = nt[:, 0] * a[:, None] + nt[:, 1] * b[:, None] + nt[:, 2] * (1 - a - b)[:, None]
    del tri, nt
    rapport["tramage"] = {"texels_couverts": int(len(points)), "part_couverte": round(float(couvert.mean()), 6),
                          "faces_sans_texel": int(len(f2) - len(np.unique(fc))), "duree_s": round(time.monotonic() - t0, 1)}
    t0 = time.monotonic()
    face_m, la, lb, dist = plus_proches(points, npts, modele, taille)
    del points, npts
    q = np.quantile(dist, [0.5, 0.95, 1.0])
    rapport["report"] = {"distance_mediane_relative": round(float(q[0]) / taille, 7),
                         "distance_p95_relative": round(float(q[1]) / taille, 7),
                         "distance_max_relative": round(float(q[2]) / taille, 7),
                         "duree_s": round(time.monotonic() - t0, 1)}
    rgba, connue, _ = rendu.couleur_de_base(modele, face_m, la, lb)
    # La couleur rendue par le juge inclut le facteur du matériau : on écrit la texture seule et le facteur à 1.
    facteur = np.asarray(pbr0.get("baseColorFactor", [1, 1, 1, 1]), np.float64)
    rgba = rgba / np.where(facteur > 0, facteur, 1.0)
    base = np.zeros((resolution, resolution, 4), np.uint8)
    base[lignes, colonnes, :3] = _lineaire_vers_srgb8(rgba[:, :3])
    base[lignes, colonnes, 3] = np.clip(np.rint(rgba[:, 3] * 255), 0, 255).astype(np.uint8)
    rapport["report"]["part_couleur_connue"] = round(float(connue.mean()), 6)
    mr = None
    mr_info = pbr0.get("metallicRoughnessTexture")
    if mr_info is not None and len(materiaux) == 1 and mr_info.get("texCoord", 0) == 0:
        image_mr = atlas_8k._image(gltf, binaire, gltf["textures"][mr_info["index"]]["source"])
        uvm = modele.uv[modele.faces[face_m]]
        uv_pts = uvm[:, 0] * la[:, None] + uvm[:, 1] * lb[:, None] + uvm[:, 2] * (1 - la - lb)[:, None]
        valeurs = atlas_8k._echantillonner(image_mr, uv_pts)
        canaux = image_mr.shape[2] if image_mr.ndim == 3 else 1
        mr = np.zeros((resolution, resolution, canaux), np.uint8)
        mr[lignes, colonnes] = np.clip(np.rint(valeurs), 0, 255).astype(np.uint8).reshape(len(lignes), canaux)
    base = _remplir(base, couvert)
    if mr is not None:
        mr = _remplir(mr, couvert)
    import io

    def png(im: np.ndarray) -> bytes:
        tampon = io.BytesIO()
        Image.fromarray(im if im.shape[2] > 1 else im[..., 0]).save(tampon, format="PNG", compress_level=6)
        return tampon.getvalue()

    materiau = {"baseColorFactor": [1.0, 1.0, 1.0, float(facteur[3])],
                "metallicFactor": pbr0.get("metallicFactor", 1.0), "roughnessFactor": pbr0.get("roughnessFactor", 1.0)}
    if mr is None:
        materiau["metallicFactor"] = 0.0 if "metallicFactor" not in pbr0 else pbr0["metallicFactor"]
    ecrire_glb(sortie_glb, s2, n2, uv2, f2, png(base), None if mr is None else png(mr), materiau)
    rapport["sortie"] = str(sortie_glb)
    rapport["texels_par_unite_source"] = densite_livree
    rapport["duree_s"] = round(time.monotonic() - debut, 1)
    return rapport


def densite_source(modele: Any) -> float | None:
    """Texels par unité de longueur de la texture de couleur livrée : √(aire UV en texels / aire 3D)."""
    if not modele.images:
        return None
    t = modele.sommets[modele.faces]
    uv = modele.uv[modele.faces]
    if not np.isfinite(uv).all():
        return None
    h, w = next(iter(modele.images.values())).shape[:2]
    a3 = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum()
    e1, e2 = (uv[:, 1] - uv[:, 0]) * [w, h], (uv[:, 2] - uv[:, 0]) * [w, h]
    a2 = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]).sum()
    return round(float(math.sqrt(a2 / a3)), 4) if a3 > 0 else None
