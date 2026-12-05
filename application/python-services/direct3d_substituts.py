"""Substituts exacts des trois extensions natives de Direct3D-V3 (flash-attn, cudavoxelize, fillhole_cpp).

Direct3D-V3 (DreamTech, MIT, arXiv:2611.26511) importe FlashAttention 2 et deux extensions CUDA compilées à
l'installation. Sur la machine, aucune n'est construite pour la RTX 5070 Ti (Blackwell) et l'environnement de
l'application ne doit pas être modifié ; la compilation du code téléchargé n'est pas faite. Ce module en donne des
équivalents écrits ici, vérifiés contre leurs définitions (`tests_agi/test_direct3d_substituts.py`) :

1. Attention : `flash_attn_qkvpacked_func`, `flash_attn_varlen_qkvpacked_func`, `flash_attn_varlen_kvpacked_func`
   (non causale, sans abandon, échelle 1/√C) par `scaled_dot_product_attention`. Les séquences de longueurs variables
   sont regroupées par couple de longueurs identiques et traitées en un lot : même résultat qu'une boucle par
   séquence, sans des milliers d'appels pour les fenêtres de l'attention locale.
2. Voxelisation (`cudavoxelize.voxelize`) : un voxel est marqué si son cube coupe un triangle, test par axes
   séparateurs (Akenine-Möller 2001, 13 axes) ; port fidèle du noyau CUDA en float32, compilé par numba et réparti
   sur les cœurs. Le noyau d'origine balaie la boîte du triangle élargie de `threshold + 1` voxels (19³ cubes par
   triangle pour threshold = 8) alors que le test est exact : un cube qui coupe le triangle chevauche sa boîte. Le
   balayage est ici limité à la boîte élargie d'un voxel (marge d'arrondi) ; le test le prouve contre le balayage
   d'origine.
3. Bouche-trou (`fillhole_cpp.fill_hole_cuda1`) : boucles de bord construites comme dans `build_boundary_loops1`
   (parcours des sommets dans l'ordre croissant, choix alterné du voisin par `edge_stat`), puis découpage en oreilles
   de chaque boucle (angle intérieur le plus petit, pénalité de 10 si la diagonale existe déjà), port du noyau.
"""
from __future__ import annotations

import importlib
import importlib.machinery
import math
import sys
import types
from collections import defaultdict

import numpy as np
from numba import njit, prange


# --------------------------------------------------------------------------------------------- attention
JETONS_PAR_PAQUET = 16384
def _par_longueurs(q, k, v, cu_q, cu_k, echelle):
    import torch
    import torch.nn.functional as F

    cq = cu_q.tolist()
    ck = cu_k.tolist()
    sortie = torch.empty(q.shape[0], q.shape[1], v.shape[2], dtype=q.dtype, device=q.device)
    groupes: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i in range(len(cq) - 1):
        groupes[(cq[i + 1] - cq[i], ck[i + 1] - ck[i])].append(i)
    paquets = []
    for (lq, lk), membres in groupes.items():
        if lq == 0:
            continue
        # Paquets d'au plus JETONS_PAR_PAQUET jetons rassemblés : la copie de q, k, v de toutes les fenêtres d'un coup
        # (138 284 jetons à l'étage 1024) dépassait la carte (05/12/2026).
        par_paquet = max(1, JETONS_PAR_PAQUET // max(lq, lk))
        paquets += [((lq, lk), membres[i:i + par_paquet]) for i in range(0, len(membres), par_paquet)]
    for (lq, lk), membres in paquets:
        dq = torch.tensor([cq[i] for i in membres], device=q.device)
        dk = torch.tensor([ck[i] for i in membres], device=q.device)
        iq = (dq[:, None] + torch.arange(lq, device=q.device)[None]).reshape(-1)
        ik = (dk[:, None] + torch.arange(lk, device=q.device)[None]).reshape(-1)
        g = len(membres)
        qq = q[iq].reshape(g, lq, q.shape[1], -1).transpose(1, 2)
        kk = k[ik].reshape(g, lk, k.shape[1], -1).transpose(1, 2)
        vv = v[ik].reshape(g, lk, v.shape[1], -1).transpose(1, 2)
        o = F.scaled_dot_product_attention(qq, kk, vv, scale=echelle)
        sortie[iq] = o.transpose(1, 2).reshape(g * lq, q.shape[1], -1)
    return sortie


def flash_attn_varlen_kvpacked_func(q, kv, cu_seqlens_q, cu_seqlens_k, max_seqlen_q=None, max_seqlen_k=None,
                                    dropout_p=0.0, softmax_scale=None, causal=False, **_):
    if dropout_p or causal:
        raise NotImplementedError("substitut : attention non causale sans abandon seulement")
    return _par_longueurs(q, kv[:, 0], kv[:, 1], cu_seqlens_q, cu_seqlens_k, softmax_scale)


def flash_attn_varlen_qkvpacked_func(qkv, cu_seqlens, max_seqlen=None, dropout_p=0.0, softmax_scale=None,
                                     causal=False, **_):
    if dropout_p or causal:
        raise NotImplementedError("substitut : attention non causale sans abandon seulement")
    return _par_longueurs(qkv[:, 0], qkv[:, 1], qkv[:, 2], cu_seqlens, cu_seqlens, softmax_scale)


def flash_attn_qkvpacked_func(qkv, dropout_p=0.0, softmax_scale=None, causal=False, **_):
    import torch.nn.functional as F

    if dropout_p or causal:
        raise NotImplementedError("substitut : attention non causale sans abandon seulement")
    q, k, v = (qkv[:, :, i].transpose(1, 2) for i in range(3))           # [B, H, N, C]
    return F.scaled_dot_product_attention(q, k, v, scale=softmax_scale).transpose(1, 2)


# --------------------------------------------------------------------------------------------- voxelisation
@njit(cache=True, inline="always")
def _chevauche(t0, t1, t2, h, ax, ay, az):
    if ax == 0.0 and ay == 0.0 and az == 0.0:
        return True
    p0 = t0[0] * ax + t0[1] * ay + t0[2] * az
    p1 = t1[0] * ax + t1[1] * ay + t1[2] * az
    p2 = t2[0] * ax + t2[1] * ay + t2[2] * az
    lo = min(p0, min(p1, p2))
    hi = max(p0, max(p1, p2))
    r = h * abs(ax) + h * abs(ay) + h * abs(az)
    return not (lo > r or hi < -r)


@njit(cache=True)
def _coupe(v0, v1, v2, cx, cy, cz, h):
    """Triangle contre cube de centre (cx, cy, cz) et de demi-côté h : 13 axes séparateurs (float32)."""
    t0 = np.empty(3, np.float32)
    t1 = np.empty(3, np.float32)
    t2 = np.empty(3, np.float32)
    c = np.array((cx, cy, cz), np.float32)
    for d in range(3):
        t0[d] = v0[d] - c[d]
        t1[d] = v1[d] - c[d]
        t2[d] = v2[d] - c[d]
    e0 = t1 - t0
    e1 = t2 - t1
    e2 = t0 - t2
    z = np.float32(0.0)
    un = np.float32(1.0)
    n0 = e0[1] * e1[2] - e0[2] * e1[1]
    n1 = e0[2] * e1[0] - e0[0] * e1[2]
    n2 = e0[0] * e1[1] - e0[1] * e1[0]
    axes = ((un, z, z), (z, un, z), (z, z, un), (n0, n1, n2),
            (z, -e0[2], e0[1]), (z, -e1[2], e1[1]), (z, -e2[2], e2[1]),
            (e0[2], z, -e0[0]), (e1[2], z, -e1[0]), (e2[2], z, -e2[0]),
            (-e0[1], e0[0], z), (-e1[1], e1[0], z), (-e2[1], e2[0], z))
    for a in axes:
        if not _chevauche(t0, t1, t2, h, a[0], a[1], a[2]):
            return False
    return True


@njit(cache=True)
def _bornes(v0, v1, v2, dim, marge, bornes):
    for d in range(3):
        lo = min(v0[d], min(v1[d], v2[d]))
        hi = max(v0[d], max(v1[d], v2[d]))
        # Même conversion que le noyau : (x + 0,5) en double, × (dim − 1), arrondi par float.
        a = int(math.floor(np.float32((np.float64(lo) + 0.5) * (dim - 1))))
        b = int(math.floor(np.float32((np.float64(hi) + 0.5) * (dim - 1))))
        bornes[d, 0] = max(0, max(0, a) - marge)
        bornes[d, 1] = min(dim - 1, min(dim - 1, b) + marge)


@njit(cache=True)
def _coord(i, dim):
    """Coin bas du voxel i (le centre est à + h), même arrondi que le noyau."""
    return np.float32(np.float64(np.float32(i) / np.float32(dim - 1)) - 0.5)


@njit(cache=True, parallel=True)
def _voxeliser_boite(sommets, faces, grille, dim, marge):
    """Balayage de toute la boîte de chaque triangle (forme d'origine du noyau) : référence des tests."""
    h = np.float32(0.5) / np.float32(dim - 1)
    for t in prange(faces.shape[0]):
        v0 = sommets[faces[t, 0]]
        v1 = sommets[faces[t, 1]]
        v2 = sommets[faces[t, 2]]
        bornes = np.empty((3, 2), np.int64)
        _bornes(v0, v1, v2, dim, marge, bornes)
        for i in range(bornes[0, 0], bornes[0, 1] + 1):
            qx = _coord(i, dim)
            for j in range(bornes[1, 0], bornes[1, 1] + 1):
                qy = _coord(j, dim)
                for k in range(bornes[2, 0], bornes[2, 1] + 1):
                    if _coupe(v0, v1, v2, qx + h, qy + h, _coord(k, dim) + h, h):
                        grille[(i * dim + j) * dim + k] = True


@njit(cache=True, parallel=True)
def _voxeliser(sommets, faces, grille, dim, marge):
    """Même grille que `_voxeliser_boite`, sans parcourir toute la boîte d'un grand triangle.

    Un cube ne coupe le triangle que s'il coupe son plan (l'un des 13 axes séparateurs) : pour chaque colonne
    prise le long de l'axe où la normale est la plus forte, seuls les cubes de la bande que le plan traverse sont
    testés (élargie d'un voxel de chaque côté contre les arrondis), puis passés au test exact. Mesuré le 05/12/2026 :
    les grands triangles d'un trou refermé à l'étage 512 faisaient parcourir à un seul fil des boîtes de l'ordre
    de 1024³ voxels (plus de dix minutes sur un cœur avant l'étage 1024)."""
    h = np.float32(0.5) / np.float32(dim - 1)
    pas = np.float64(dim - 1)
    for t in prange(faces.shape[0]):
        v0 = sommets[faces[t, 0]]
        v1 = sommets[faces[t, 1]]
        v2 = sommets[faces[t, 2]]
        bornes = np.empty((3, 2), np.int64)
        _bornes(v0, v1, v2, dim, marge, bornes)
        ex0 = np.float64(v1[0]) - v0[0]
        ex1 = np.float64(v1[1]) - v0[1]
        ex2 = np.float64(v1[2]) - v0[2]
        fx0 = np.float64(v2[0]) - v0[0]
        fx1 = np.float64(v2[1]) - v0[1]
        fx2 = np.float64(v2[2]) - v0[2]
        n = np.empty(3, np.float64)
        n[0] = ex1 * fx2 - ex2 * fx1
        n[1] = ex2 * fx0 - ex0 * fx2
        n[2] = ex0 * fx1 - ex1 * fx0
        c = 0
        if abs(n[1]) > abs(n[c]):
            c = 1
        if abs(n[2]) > abs(n[c]):
            c = 2
        idx = np.empty(3, np.int64)
        if n[c] == 0.0:                                   # triangle dégénéré : la boîte entière, comme le noyau
            for i in range(bornes[0, 0], bornes[0, 1] + 1):
                for j in range(bornes[1, 0], bornes[1, 1] + 1):
                    for k in range(bornes[2, 0], bornes[2, 1] + 1):
                        if _coupe(v0, v1, v2, _coord(i, dim) + h, _coord(j, dim) + h, _coord(k, dim) + h, h):
                            grille[(i * dim + j) * dim + k] = True
            continue
        a = (c + 1) % 3
        b = (c + 2) % 3
        d0 = n[0] * v0[0] + n[1] * v0[1] + n[2] * v0[2]
        demi = np.float64(h) * (abs(n[a]) + abs(n[b])) / abs(n[c]) + np.float64(h)
        for ia in range(bornes[a, 0], bornes[a, 1] + 1):
            xa = np.float64(_coord(ia, dim)) + h
            for ib in range(bornes[b, 0], bornes[b, 1] + 1):
                xb = np.float64(_coord(ib, dim)) + h
                xc = (d0 - n[a] * xa - n[b] * xb) / n[c]          # le plan, au centre de la colonne
                lo = int(math.floor((xc - demi + 0.5) * pas - 0.5)) - 1
                hi = int(math.ceil((xc + demi + 0.5) * pas - 0.5)) + 1
                lo = max(lo, bornes[c, 0])
                hi = min(hi, bornes[c, 1])
                for ic in range(lo, hi + 1):
                    idx[a] = ia
                    idx[b] = ib
                    idx[c] = ic
                    if _coupe(v0, v1, v2, _coord(idx[0], dim) + h, _coord(idx[1], dim) + h,
                              _coord(idx[2], dim) + h, h):
                        grille[(idx[0] * dim + idx[1]) * dim + idx[2]] = True


def voxeliser(sommets: np.ndarray, faces: np.ndarray, dim: int, marge: int = 1, boite: bool = False) -> np.ndarray:
    """Grille (dim³,) des cubes coupés par la surface. `marge` = voxels ajoutés autour de la boîte de chaque
    triangle (1 suffit, le test étant exact ; le noyau d'origine prend threshold + 1)."""
    grille = np.zeros(dim ** 3, np.bool_)
    s = np.ascontiguousarray(sommets, dtype=np.float32)
    f = np.ascontiguousarray(faces, dtype=np.int64)
    if len(f):
        (_voxeliser_boite if boite else _voxeliser)(s, f, grille, int(dim), int(marge))
    return grille


def _cudavoxelize_voxelize(vertices, faces, voxel, n_faces, dim, threshold):
    """Signature de `cudavoxelize.voxelize` : remplit `voxel` (tenseur booléen dim³) en place."""
    import torch

    g = voxeliser(vertices.detach().float().cpu().numpy(), faces[:n_faces].detach().cpu().numpy(), int(dim))
    voxel.copy_(torch.from_numpy(g).to(voxel.device))


# --------------------------------------------------------------------------------------------- bouche-trou
def boucles_de_bord(aretes: np.ndarray) -> list[list[int]]:
    """Port de `build_boundary_loops1` (arêtes de bord orientées v0 → v1)."""
    voisins: dict[int, list[int]] = defaultdict(list)
    stat: dict[int, int] = defaultdict(int)
    for a, b in np.asarray(aretes, dtype=np.int64).tolist():
        voisins[a].append(b)
        stat[a] = 0
        stat[b] = 0
    vus: set[int] = set()
    boucles: list[list[int]] = []
    for depart in sorted(voisins):
        if depart in vus:
            continue
        boucle, tmp = [depart], {depart}
        courant, precedent, suivant = depart, -1, -1
        vus.add(courant)
        while True:
            vs = voisins.get(courant, [])
            if not vs:
                break
            suivant = vs[0] if (len(vs) == 1 or precedent == -1) else vs[stat[courant] % 2]
            if suivant in tmp:
                break
            boucle.append(suivant)
            tmp.add(suivant)
            precedent, courant = courant, suivant
        if suivant != boucle[0]:
            stat[suivant] += 1
            continue
        if len(boucle) >= 3:
            for s in boucle:
                stat[s] += 1
                vus.add(s)
            boucles.append(boucle)
    return boucles


@njit(cache=True)
def _angle(p, c, n, normale):
    v1 = c - p
    v2 = n - c
    l1 = np.float32(math.sqrt(v1[0] * v1[0] + v1[1] * v1[1] + v1[2] * v1[2])) + np.float32(1e-8)
    l2 = np.float32(math.sqrt(v2[0] * v2[0] + v2[1] * v2[1] + v2[2] * v2[2])) + np.float32(1e-8)
    d = -(v1[0] * v2[0] + v1[1] * v2[1] + v1[2] * v2[2]) / (l1 * l2)
    d = max(np.float32(-1.0), min(np.float32(1.0), d))
    theta = np.float32(math.acos(d))
    cx = v1[1] * v2[2] - v1[2] * v2[1]
    cy = v1[2] * v2[0] - v1[0] * v2[2]
    cz = v1[0] * v2[1] - v1[1] * v2[0]
    if cx * normale[0] + cy * normale[1] + cz * normale[2] < 0:
        theta = np.float32(2.0 * math.pi) - theta
    return theta


@njit(cache=True)
def _oreilles(boucle, sommets, cles):
    m = len(boucle)
    normale = np.zeros(3, np.float32)
    for i in range(m):
        a = sommets[boucle[i]]
        b = sommets[boucle[(i + 1) % m]]
        normale[0] += a[1] * b[2] - a[2] * b[1]
        normale[1] += a[2] * b[0] - a[0] * b[2]
        normale[2] += a[0] * b[1] - a[1] * b[0]
    lg = np.float32(math.sqrt(normale[0] ** 2 + normale[1] ** 2 + normale[2] ** 2)) + np.float32(1e-12)
    normale /= lg
    reste = boucle.copy()
    r = m
    tris = np.empty((m - 2, 3), np.int64)
    nt = 0
    while r > 2:
        meilleur = np.float32(1e9)
        im = -1
        for i in range(r):
            ip = reste[(i - 1 + r) % r]
            ic = reste[i]
            isv = reste[(i + 1) % r]
            ang = _angle(sommets[ip], sommets[ic], sommets[isv], normale)
            cle = (min(ip, isv) << 32) | max(ip, isv)
            j = np.searchsorted(cles, cle)
            if j < len(cles) and cles[j] == cle:
                ang += np.float32(10.0)
            if ang < meilleur:
                meilleur = ang
                im = i
        tris[nt, 0] = reste[(im - 1 + r) % r]
        tris[nt, 1] = reste[im]
        tris[nt, 2] = reste[(im + 1) % r]
        nt += 1
        for i in range(im, r - 1):
            reste[i] = reste[i + 1]
        r -= 1
    return tris


def boucher(sommets: np.ndarray, aretes_de_bord: np.ndarray, aretes_uniques: np.ndarray) -> np.ndarray:
    """Triangles qui bouchent les boucles de bord (forme de `fill_hole_cuda1`)."""
    boucles = boucles_de_bord(aretes_de_bord)
    if not boucles:
        return np.empty((0, 3), np.int32)
    u = np.asarray(aretes_uniques, dtype=np.int64)
    cles = np.sort((np.minimum(u[:, 0], u[:, 1]) << 32) | np.maximum(u[:, 0], u[:, 1]))
    s = np.ascontiguousarray(sommets, dtype=np.float32)
    return np.concatenate([_oreilles(np.asarray(b, np.int64), s, cles) for b in boucles]).astype(np.int32)


def _fill_hole_cuda1(vertices, faces, boundary_edges, unique_edges):
    import torch

    return torch.from_numpy(boucher(vertices.float().numpy(), boundary_edges.numpy(), unique_edges.numpy()))


# --------------------------------------------------------------------------------------------- installation
def installer(modules_a_importer: tuple[str, ...] = ("direct3d.models.sparse_atten",)) -> None:
    """Enregistre `cudavoxelize` et `fillhole_cpp`, puis importe les modules de Direct3D-V3 qui lisent `flash_attn`
    avec le substitut en place, et le retire aussitôt : transformers et diffusers interrogent
    `find_spec("flash_attn")` et, s'ils le trouvent, chargent des sous-modules qui n'existent pas ici (constaté avec
    UltraShape le 05/12/2026). Le substitut garde une spécification d'import le temps de ces imports."""
    import transformers  # noqa: F401 - leur sonde de flash_attn passe AVANT l'injection

    cv = types.ModuleType("cudavoxelize")
    cv.voxelize = _cudavoxelize_voxelize
    fh = types.ModuleType("fillhole_cpp")
    fh.fill_hole_cuda1 = _fill_hole_cuda1
    sys.modules.update({"cudavoxelize": cv, "fillhole_cpp": fh})
    fa = types.ModuleType("flash_attn")
    fa.__spec__ = importlib.machinery.ModuleSpec("flash_attn", None)
    fa.flash_attn_qkvpacked_func = flash_attn_qkvpacked_func
    fa.flash_attn_varlen_qkvpacked_func = flash_attn_varlen_qkvpacked_func
    fa.flash_attn_varlen_kvpacked_func = flash_attn_varlen_kvpacked_func
    sys.modules["flash_attn"] = fa
    try:
        for nom in modules_a_importer:
            importlib.import_module(nom)
    finally:
        sys.modules.pop("flash_attn", None)
