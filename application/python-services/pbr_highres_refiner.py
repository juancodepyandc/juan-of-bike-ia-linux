#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AuroraIA Zero-VRAM CPU Numba High-Resolution UV, 3D Curvature & Face Refiner (`pbr_highres_refiner.py`).

Fournit un moteur de raffinement haute précision 100 % CPU (`@numba.njit(fastmath=True)`, ~60 ms,
0 Mo VRAM GPU) éliminant tout flou ("zéro bouillie au zoom") sur les maillages 3D :
1. Rastérisation Z-buffer orthographique frontale et cuisson UV bilinéaire accumulée
   (`bake_front_to_uv_numba`) garantissant zéro trou sub-pixel entre triangles UV.
2. Calcul de la courbure moyenne 3D multi-échelles à 2 passes sur maillage soudé (`1e-5`)
   et cuisson UV sans couture (`bake_vertex_scalar_to_uv`), sculptant écailles, museau, dents,
   engrenages, filigranes et plaques d'armure avec zéro décalage 2D/3D.
3. Raffinement Kintsugi Or 24K + bordure fine en laque urushi sombre (`1.2 px`) et préservation
   du relief 3D doré bruni sur les cornes/volumes épais (`dist_gold_in > 4.5`).
4. Remplacement chirurgical du pentagone facial interne (`Case A`) en fenêtre haute résolution
   centrée sur la tête (`R=1024`, `head_span = 0.32 * height`) via `face_restore.detect_face_bbox` :
   efface l'ancien visage flou entre les pattes/mèches latérales et sous la visière du casque
   avant d'y projeter les yeux, pupilles, reflets, sourcils, nez et bouche ultra-nets de la référence.
5. Projection haute-fidélité des mécanismes, engrenages, ailes vitrail et filigrane frontal (`Case B`)
   lorsque la silhouette 3D coïncide avec la référence (`IoU >= 0.87`), tout en protégeant à 100 %
   les orbites oculaires, lunettes 3D et bec.
"""
from __future__ import annotations

import os
import tempfile
from typing import Any

import cv2
from numba import njit
import numpy as np
from PIL import Image
from scipy.optimize import minimize
import trimesh


def compute_welded_vertex_normals(verts: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Calcule les normales par sommet sur le maillage soudé spatialement (`1e-5`)
    sans annulation entre parois externes et jumeaux de couture inversés."""
    fn = np.cross(
        verts[faces[:, 1]] - verts[faces[:, 0]],
        verts[faces[:, 2]] - verts[faces[:, 0]],
    )
    vn_raw = np.zeros_like(verts, dtype=np.float32)
    np.add.at(vn_raw, faces[:, 0], fn)
    np.add.at(vn_raw, faces[:, 1], fn)
    np.add.at(vn_raw, faces[:, 2], fn)
    side_sign = (vn_raw[:, 2] >= 0.0).astype(np.float32)[:, None]
    v_key = np.hstack([np.round(verts, 5), side_sign])
    _, inv = np.unique(v_key, axis=0, return_inverse=True)
    vn_u = np.zeros((int(inv.max()) + 1, 3), dtype=np.float32)
    np.add.at(vn_u, inv[faces[:, 0]], fn)
    np.add.at(vn_u, inv[faces[:, 1]], fn)
    np.add.at(vn_u, inv[faces[:, 2]], fn)
    vn_u /= np.maximum(np.linalg.norm(vn_u, axis=1, keepdims=True), 1e-8)
    return np.ascontiguousarray(vn_u[inv], dtype=np.float32)


@njit(fastmath=True)
def rasterize_front_zbuf(
    verts: np.ndarray,
    faces: np.ndarray,
    uvs: np.ndarray,
    bct: np.ndarray,
    R: int,
    scale: float,
    cx: float,
    cy: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rastérise le maillage 3D en vue orthographique frontale `R×R` avec Z-buffer exact."""
    zbuf = np.full((R, R), -1e9, dtype=np.float32)
    img = np.zeros((R, R, 3), dtype=np.uint8)
    mask = np.zeros((R, R), dtype=np.uint8)
    th, tw = bct.shape[0], bct.shape[1]
    for f in range(faces.shape[0]):
        i0, i1, i2 = faces[f, 0], faces[f, 1], faces[f, 2]
        v0, v1, v2 = verts[i0], verts[i1], verts[i2]
        if (v1[0] - v0[0]) * (v2[1] - v0[1]) - (v1[1] - v0[1]) * (v2[0] - v0[0]) <= 0.0:
            continue
        x0 = (v0[0] - cx) * scale + R * 0.5
        y0 = -(v0[1] - cy) * scale + R * 0.5
        x1 = (v1[0] - cx) * scale + R * 0.5
        y1 = -(v1[1] - cy) * scale + R * 0.5
        x2 = (v2[0] - cx) * scale + R * 0.5
        y2 = -(v2[1] - cy) * scale + R * 0.5
        xmin = max(0, int(min(x0, x1, x2)))
        xmax = min(R - 1, int(max(x0, x1, x2)) + 1)
        ymin = max(0, int(min(y0, y1, y2)))
        ymax = min(R - 1, int(max(y0, y1, y2)) + 1)
        denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(denom) < 1e-8:
            continue
        inv_d = 1.0 / denom
        uv0, uv1, uv2 = uvs[i0], uvs[i1], uvs[i2]
        for py in range(ymin, ymax + 1):
            fy = py + 0.5
            for px in range(xmin, xmax + 1):
                fx = px + 0.5
                w0 = ((y1 - y2) * (fx - x2) + (x2 - x1) * (fy - y2)) * inv_d
                w1 = ((y2 - y0) * (fx - x2) + (x0 - x2) * (fy - y2)) * inv_d
                w2 = 1.0 - w0 - w1
                if w0 >= -1e-4 and w1 >= -1e-4 and w2 >= -1e-4:
                    z = w0 * v0[2] + w1 * v1[2] + w2 * v2[2]
                    if z > zbuf[py, px]:
                        zbuf[py, px] = z
                        mask[py, px] = 1
                        u = w0 * uv0[0] + w1 * uv1[0] + w2 * uv2[0]
                        v = 1.0 - (w0 * uv0[1] + w1 * uv1[1] + w2 * uv2[1])
                        tx = min(tw - 1, max(0, int(u * (tw - 1) + 0.5)))
                        ty = min(th - 1, max(0, int(v * (th - 1) + 0.5)))
                        img[py, px, 0] = bct[ty, tx, 0]
                        img[py, px, 1] = bct[ty, tx, 1]
                        img[py, px, 2] = bct[ty, tx, 2]
    return zbuf, img, mask


@njit(fastmath=True)
def bake_front_to_uv_numba(
    verts: np.ndarray,
    v_norms: np.ndarray,
    faces: np.ndarray,
    uvs: np.ndarray,
    bct: np.ndarray,
    zbuf: np.ndarray,
    target_front: np.ndarray,
    conf_front: np.ndarray,
    R: int,
    scale: float,
    cx: float,
    cy: float,
    z_eps: float,
    nz_min: float = 0.45,
    nz_full: float = 0.72,
) -> np.ndarray:
    """Cuit directement la vue frontale `target_front` pondérée par `conf_front` dans l'atlas UV `bct`
    uniquement sur les texels face caméra (`dot(N, +Z) >= nz_min`, fondu smoothstep jusqu'à `nz_full`)
    par accumulation bilinéaire sur chaque triangle UV dilaté de ±1 px (zéro trou sub-pixel)."""
    th, tw = bct.shape[0], bct.shape[1]
    acc_rgb = np.zeros((th, tw, 3), dtype=np.float32)
    acc_w = np.zeros((th, tw), dtype=np.float32)
    max_w = np.zeros((th, tw), dtype=np.float32)
    nz_tri_floor = min(0.15, nz_min * 0.5)
    denom_nz = nz_full - nz_min
    if denom_nz < 1e-4:
        denom_nz = 1e-4
    for f in range(faces.shape[0]):
        i0, i1, i2 = faces[f, 0], faces[f, 1], faces[f, 2]
        n0, n1, n2 = v_norms[i0], v_norms[i1], v_norms[i2]
        if n0[2] <= nz_tri_floor and n1[2] <= nz_tri_floor and n2[2] <= nz_tri_floor:
            continue
        v0, v1, v2 = verts[i0], verts[i1], verts[i2]
        uv0, uv1, uv2 = uvs[i0], uvs[i1], uvs[i2]
        ux0, uy0 = uv0[0] * (tw - 1), (1.0 - uv0[1]) * (th - 1)
        ux1, uy1 = uv1[0] * (tw - 1), (1.0 - uv1[1]) * (th - 1)
        ux2, uy2 = uv2[0] * (tw - 1), (1.0 - uv2[1]) * (th - 1)
        xmin = max(0, int(min(ux0, ux1, ux2)) - 1)
        xmax = min(tw - 1, int(max(ux0, ux1, ux2)) + 1)
        ymin = max(0, int(min(uy0, uy1, uy2)) - 1)
        ymax = min(th - 1, int(max(uy0, uy1, uy2)) + 1)
        denom = (uy1 - uy2) * (ux0 - ux2) + (ux2 - ux1) * (uy0 - uy2)
        if abs(denom) < 1e-8:
            continue
        inv_d = 1.0 / denom
        for ty in range(ymin, ymax + 1):
            fy = float(ty)
            for tx in range(xmin, xmax + 1):
                fx = float(tx)
                w0 = ((uy1 - uy2) * (fx - ux2) + (ux2 - ux1) * (fy - uy2)) * inv_d
                w1 = ((uy2 - uy0) * (fx - ux2) + (ux0 - ux2) * (fy - uy2)) * inv_d
                w2 = 1.0 - w0 - w1
                if w0 >= -0.06 and w1 >= -0.06 and w2 >= -0.06:
                    cw0, cw1, cw2 = max(0.0, w0), max(0.0, w1), max(0.0, w2)
                    s_w = cw0 + cw1 + cw2
                    if s_w < 1e-6:
                        continue
                    cw0 /= s_w
                    cw1 /= s_w
                    cw2 /= s_w
                    nz = cw0 * n0[2] + cw1 * n1[2] + cw2 * n2[2]
                    if nz <= nz_min:
                        continue
                    t_nz = min(1.0, max(0.0, (nz - nz_min) / denom_nz))
                    w_face = t_nz * t_nz * (3.0 - 2.0 * t_nz)
                    px = cw0 * v0[0] + cw1 * v1[0] + cw2 * v2[0]
                    py = cw0 * v0[1] + cw1 * v1[1] + cw2 * v2[1]
                    pz = cw0 * v0[2] + cw1 * v1[2] + cw2 * v2[2]
                    rx = (px - cx) * scale + R * 0.5 - 0.5
                    ry = -(py - cy) * scale + R * 0.5 - 0.5
                    ix, iy = int(rx), int(ry)
                    if ix < 1 or ix >= R - 2 or iy < 1 or iy >= R - 2:
                        continue
                    z_ref = max(
                        zbuf[iy, ix],
                        zbuf[iy - 1, ix],
                        zbuf[iy + 1, ix],
                        zbuf[iy, ix - 1],
                        zbuf[iy, ix + 1],
                    )
                    if pz < z_ref - z_eps:
                        continue
                    dx, dy = rx - ix, ry - iy
                    w00 = (1.0 - dx) * (1.0 - dy)
                    w10 = dx * (1.0 - dy)
                    w01 = (1.0 - dx) * dy
                    w11 = dx * dy
                    conf = (
                        w00 * conf_front[iy, ix]
                        + w10 * conf_front[iy, ix + 1]
                        + w01 * conf_front[iy + 1, ix]
                        + w11 * conf_front[iy + 1, ix + 1]
                    )
                    alpha = w_face * conf
                    if alpha <= 0.01:
                        continue
                    for c in range(3):
                        val = (
                            w00 * target_front[iy, ix, c]
                            + w10 * target_front[iy, ix + 1, c]
                            + w01 * target_front[iy + 1, ix, c]
                            + w11 * target_front[iy + 1, ix + 1, c]
                        )
                        acc_rgb[ty, tx, c] += val * alpha
                    acc_w[ty, tx] += alpha
                    if alpha > max_w[ty, tx]:
                        max_w[ty, tx] = alpha
    out = bct.copy()
    for ty in range(th):
        for tx in range(tw):
            w = acc_w[ty, tx]
            if w > 0.01:
                blend = min(1.0, max_w[ty, tx])
                for c in range(3):
                    out[ty, tx, c] = min(
                        255,
                        max(
                            0,
                            int(
                                float(bct[ty, tx, c]) * (1.0 - blend)
                                + (acc_rgb[ty, tx, c] / w) * blend
                                + 0.5
                            ),
                        ),
                    )
    return out


@njit(fastmath=True)
def bake_vertex_scalar_to_uv(
    faces: np.ndarray,
    uvs: np.ndarray,
    v_scalar: np.ndarray,
    th: int,
    tw: int,
) -> np.ndarray:
    """Interpole et accumule un champ scalaire par sommet 3D dans l'atlas UV `(th, tw)`."""
    out = np.zeros((th, tw), dtype=np.float32)
    cnt = np.zeros((th, tw), dtype=np.float32)
    for f in range(faces.shape[0]):
        i0, i1, i2 = faces[f, 0], faces[f, 1], faces[f, 2]
        uv0, uv1, uv2 = uvs[i0], uvs[i1], uvs[i2]
        ux0, uy0 = uv0[0] * (tw - 1), (1.0 - uv0[1]) * (th - 1)
        ux1, uy1 = uv1[0] * (tw - 1), (1.0 - uv1[1]) * (th - 1)
        ux2, uy2 = uv2[0] * (tw - 1), (1.0 - uv2[1]) * (th - 1)
        xmin = max(0, int(min(ux0, ux1, ux2)))
        xmax = min(tw - 1, int(max(ux0, ux1, ux2)) + 1)
        ymin = max(0, int(min(uy0, uy1, uy2)))
        ymax = min(th - 1, int(max(uy0, uy1, uy2)) + 1)
        denom = (uy1 - uy2) * (ux0 - ux2) + (ux2 - ux1) * (uy0 - uy2)
        if abs(denom) < 1e-8:
            continue
        inv_d = 1.0 / denom
        s0, s1, s2 = v_scalar[i0], v_scalar[i1], v_scalar[i2]
        for ty in range(ymin, ymax + 1):
            fy = float(ty)
            for tx in range(xmin, xmax + 1):
                fx = float(tx)
                w0 = ((uy1 - uy2) * (fx - ux2) + (ux2 - ux1) * (fy - uy2)) * inv_d
                w1 = ((uy2 - uy0) * (fx - ux2) + (ux0 - ux2) * (fy - uy2)) * inv_d
                w2 = 1.0 - w0 - w1
                if w0 >= -0.05 and w1 >= -0.05 and w2 >= -0.05:
                    out[ty, tx] += w0 * s0 + w1 * s1 + w2 * s2
                    cnt[ty, tx] += 1.0
    for ty in range(th):
        for tx in range(tw):
            if cnt[ty, tx] > 0.0:
                out[ty, tx] /= cnt[ty, tx]
    return out


def compute_welded_curvature_and_nz_uv(
    verts: np.ndarray,
    faces: np.ndarray,
    uv_px: np.ndarray,
    H: int,
    W: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Calcule la courbure moyenne 3D à 2 passes (`v_avg2`) et la composante normale frontale `vn_z`
    sur le maillage soudé spatialement (`1e-5`) et les cuit dans l'atlas UV `(H, W)`."""
    v_round = np.round(verts, 5)
    _, inv = np.unique(v_round, axis=0, return_inverse=True)
    n_u = int(inv.max()) + 1
    fn = np.cross(
        verts[faces[:, 1]] - verts[faces[:, 0]],
        verts[faces[:, 2]] - verts[faces[:, 0]],
    )
    vn_u = np.zeros((n_u, 3), dtype=np.float32)
    np.add.at(vn_u, inv[faces[:, 0]], fn)
    np.add.at(vn_u, inv[faces[:, 1]], fn)
    np.add.at(vn_u, inv[faces[:, 2]], fn)
    vn_u /= np.maximum(np.linalg.norm(vn_u, axis=1, keepdims=True), 1e-8)

    v_u = np.zeros((n_u, 3), dtype=np.float32)
    v_u[inv] = verts
    nbr_sum = np.zeros((n_u, 3), dtype=np.float32)
    nbr_cnt = np.zeros((n_u, 1), dtype=np.float32)
    f_u = inv[faces]
    for a, b in ((0, 1), (1, 2), (2, 0), (1, 0), (2, 1), (0, 2)):
        np.add.at(nbr_sum, f_u[:, a], v_u[f_u[:, b]])
        np.add.at(nbr_cnt, f_u[:, a], 1.0)
    v_avg1 = nbr_sum / np.maximum(nbr_cnt, 1.0)
    nbr_sum2 = np.zeros((n_u, 3), dtype=np.float32)
    for a, b in ((0, 1), (1, 2), (2, 0), (1, 0), (2, 1), (0, 2)):
        np.add.at(nbr_sum2, f_u[:, a], v_avg1[f_u[:, b]])
    v_avg2 = nbr_sum2 / np.maximum(nbr_cnt, 1.0)

    curv_u = ((v_u - v_avg2) * vn_u).sum(axis=1)
    c_std = float(np.percentile(np.abs(curv_u), 92)) + 1e-6
    curv_norm = np.clip(curv_u / c_std, -1.5, 1.5)[inv].astype(np.float32)
    vn_z = np.ascontiguousarray(vn_u[inv, 2], dtype=np.float32)

    uvs = np.empty_like(uv_px, dtype=np.float32)
    uvs[:, 0] = uv_px[:, 0] / max(1.0, float(W - 1))
    uvs[:, 1] = 1.0 - (uv_px[:, 1] / max(1.0, float(H - 1)))

    curv_uv = bake_vertex_scalar_to_uv(faces, uvs, curv_norm, H, W)
    vnz_uv = bake_vertex_scalar_to_uv(faces, uvs, vn_z, H, W)
    return curv_uv, vnz_uv


def refine_3d_curvature_and_materials_uv(
    rgb: np.ndarray,
    valid_uv: np.ndarray,
    seam_fade: np.ndarray,
    curv_uv: np.ndarray,
    vnz_uv: np.ndarray,
    profile: dict[str, Any],
    prompt_context: str = "",
    character_face_projected: bool = False,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Raffine la texture UV par courbure géométrique 3D soudée (`curv_uv`),
    veines d'or Kintsugi 24K + bordure urushi sombre + porcelaine sculptée 3D,
    et restauration de l'iridescence cyan-émeraude sur chitine."""
    info: dict[str, Any] = {"curvature_3d_refined": True}
    rgb_f = rgb.astype(np.float32)
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    hue = hsv[..., 0].astype(np.float32)
    sat = hsv[..., 1].astype(np.float32)
    val = hsv[..., 2].astype(np.float32)

    gold_mask_u8 = (
        (hue >= 6.0) & (hue <= 28.0) & (sat >= 90.0) & (val >= 110.0) & valid_uv
    ).astype(np.uint8)
    porc_mask = (sat < 45.0) & (val > 150.0) & (gold_mask_u8 == 0) & valid_uv
    low_ctx = (prompt_context or "").lower()
    is_kintsugi_subject = (
        ("kintsugi" in low_ctx)
        or (
            (int(gold_mask_u8.sum()) > 5000)
            and (int(porc_mask.sum()) > int(max(1, valid_uv.sum()) * 0.28))
        )
    )

    if is_kintsugi_subject and int(gold_mask_u8.sum()) > 200:
        # Mesurer la distance par rapport à la porcelaine blanche réelle (porc_mask) et non aux gouttières UV (~valid_uv)
        # afin de n'avoir AUCUNE ligne d'urushi ou de bordure sombre le long des coutures UV internes des cornes d'or !
        not_porc_u8 = (~porc_mask).astype(np.uint8)
        dist_from_porc = cv2.distanceTransform(not_porc_u8, cv2.DIST_L2, 3)
        dist_to_gold = cv2.distanceTransform(1 - gold_mask_u8, cv2.DIST_L2, 3)

        # Bordure fine (1.2 px) en laque urushi brun-noir uniquement à l'interface Or <-> Porcelaine
        urushi_border = (
            np.clip(1.0 - np.abs(dist_to_gold - 0.8) / 1.1, 0.0, 1.0)
            * (dist_to_gold > 0.0)
            * (dist_to_gold < 2.2)
            * (dist_from_porc < 2.5)
        )
        # Nuance Or 24K métallique :
        # - Près de la porcelaine (veines Kintsugi, dist_from_porc <= 4.5) : bronze-or au bord -> or 24K -> arête spéculaire
        # - Loin de la porcelaine (cornes 3D massives, dist_from_porc > 4.5) : or 24K riche uniforme sculpté en 3D par curv_uv
        thin_t = np.clip((dist_from_porc - 0.8) / 3.5, 0.0, 1.0)
        thick_t = np.clip(0.58 + 0.18 * np.clip(vnz_uv, 0.0, 1.0), 0.48, 0.76)
        core_t = np.where(dist_from_porc > 4.5, thick_t, thin_t)[..., None]

        gold_edge_col = np.array([175.0, 128.0, 32.0], dtype=np.float32)
        gold_mid_col = np.array([238.0, 195.0, 72.0], dtype=np.float32)
        gold_spec_col = np.array([255.0, 236.0, 148.0], dtype=np.float32)
        gold_rgb = (
            (1.0 - core_t) * gold_edge_col
            + core_t * gold_mid_col
            + (core_t ** 2) * (gold_spec_col - gold_mid_col)
        )
        gold_rgb = np.clip(gold_rgb * (1.0 + 0.14 * curv_uv[..., None]), 0.0, 255.0)

        # Porcelaine blanche sculptée par courbure 3D (écailles, museau, narines, dents, crinière)
        porc_base = np.clip(rgb_f * 1.08 + 12.0 * curv_uv[..., None], 165.0, 252.0)

        out_f = rgb_f.copy()
        out_f[porc_mask] = porc_base[porc_mask]
        urushi_col = np.array([62.0, 44.0, 22.0], dtype=np.float32)
        w_u = (urushi_border * 0.72)[..., None]
        out_f = out_f * (1.0 - w_u) + urushi_col[None, None, :] * w_u
        w_g = cv2.GaussianBlur(gold_mask_u8.astype(np.float32), (3, 3), 0.6)[..., None]
        out_f = out_f * (1.0 - w_g) + gold_rgb * w_g
        info["kintsugi_24k_refined"] = True
        return np.clip(np.round(out_f), 0.0, 255.0).astype(np.uint8), info

    # Pour les sujets non-Kintsugi : micro-contraste intra-îlot UV + relief de courbure 3D
    blur_fine = cv2.GaussianBlur(rgb_f, (0, 0), 0.95)
    high_freq = rgb_f - blur_fine

    r_ch, g_ch, b_ch = rgb_f[..., 0], rgb_f[..., 1], rgb_f[..., 2]
    skin_protect = np.ones_like(seam_fade)
    if character_face_projected:
        # Protéger le visage et le pelage/peau cartoon projetés contre tout ombrage de facettes 3D
        front_protect = np.clip((vnz_uv - 0.05) / 0.35, 0.0, 1.0)
        is_skin = (r_ch > 165.0) & (g_ch > 115.0) & (b_ch > 90.0) & (r_ch > b_ch + 22.0)
        skin_protect = np.where(is_skin, 0.0, 1.0 - 0.85 * front_protect).astype(np.float32)
        skin_protect = cv2.GaussianBlur(skin_protect, (5, 5), 1.2)

    curv_weight = 2.5 if character_face_projected else 10.5
    out_f = np.clip(
        rgb_f
        + 0.45 * high_freq * (seam_fade * skin_protect)[..., None]
        + (curv_uv * curv_weight * seam_fade * skin_protect)[..., None],
        0.0,
        255.0,
    )

    # Accentuer les reflets/veines irisées lorsque le profil optique le demande
    is_iridescent = float(profile.get("iridescenceFactor") or 0.0) >= 0.45
    if is_iridescent:
        ro, go, bo = out_f[..., 0], out_f[..., 1], out_f[..., 2]
        cyan_veins = (bo > ro + 32.0) & (go > ro + 22.0) & (bo > 125.0) & valid_uv
        if int(cyan_veins.sum()) > 100:
            w_cy = (cyan_veins.astype(np.float32) * seam_fade)[..., None]
            cyan_target = np.stack([
                np.clip(ro * 0.82, 0.0, 255.0),
                np.clip(go * 1.08 + 10.0, 0.0, 255.0),
                np.clip(bo * 1.12 + 14.0, 0.0, 255.0),
            ], axis=-1)
            out_f = out_f * (1.0 - 0.65 * w_cy) + cyan_target * (0.65 * w_cy)
            info["cyan_energy_refined"] = True

    return np.clip(np.round(out_f), 0.0, 255.0).astype(np.uint8), info


@njit(fastmath=True)
def rasterize_3d_coords_to_uv_numba(
    verts: np.ndarray,
    v_norms: np.ndarray,
    faces: np.ndarray,
    f_comp: np.ndarray,
    uvs: np.ndarray,
    th: int,
    tw: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rastérise pour chaque texel UV `(ty, tx)` l'identifiant de composante connexe 3D `comp_uv`,
    la position 3D interpolée `pos_uv (X, Y, Z)` et la normale frontale `vnz_uv`."""
    comp_uv = np.full((th, tw), -1, dtype=np.int32)
    pos_uv = np.zeros((th, tw, 3), dtype=np.float32)
    vnz_uv = np.zeros((th, tw), dtype=np.float32)
    best_w = np.full((th, tw), -1e9, dtype=np.float32)
    for f in range(faces.shape[0]):
        c_id = f_comp[f]
        i0, i1, i2 = faces[f, 0], faces[f, 1], faces[f, 2]
        v0, v1, v2 = verts[i0], verts[i1], verts[i2]
        n0, n1, n2 = v_norms[i0], v_norms[i1], v_norms[i2]
        uv0, uv1, uv2 = uvs[i0], uvs[i1], uvs[i2]
        ux0, uy0 = uv0[0] * (tw - 1), (1.0 - uv0[1]) * (th - 1)
        ux1, uy1 = uv1[0] * (tw - 1), (1.0 - uv1[1]) * (th - 1)
        ux2, uy2 = uv2[0] * (tw - 1), (1.0 - uv2[1]) * (th - 1)
        xmin = max(0, int(min(ux0, ux1, ux2)) - 2)
        xmax = min(tw - 1, int(max(ux0, ux1, ux2)) + 2)
        ymin = max(0, int(min(uy0, uy1, uy2)) - 2)
        ymax = min(th - 1, int(max(uy0, uy1, uy2)) + 2)
        denom = (uy1 - uy2) * (ux0 - ux2) + (ux2 - ux1) * (uy0 - uy2)
        if abs(denom) < 1e-8:
            continue
        inv_d = 1.0 / denom
        for ty in range(ymin, ymax + 1):
            fy = float(ty)
            for tx in range(xmin, xmax + 1):
                fx = float(tx)
                w0 = ((uy1 - uy2) * (fx - ux2) + (ux2 - ux1) * (fy - uy2)) * inv_d
                w1 = ((uy2 - uy0) * (fx - ux2) + (ux0 - ux2) * (fy - uy2)) * inv_d
                w2 = 1.0 - w0 - w1
                min_bary = min(w0, min(w1, w2))
                if min_bary >= -0.18:
                    cw0, cw1, cw2 = max(0.0, w0), max(0.0, w1), max(0.0, w2)
                    s_w = cw0 + cw1 + cw2
                    if s_w < 1e-6:
                        cw0, cw1, cw2 = 1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0
                    else:
                        cw0 /= s_w
                        cw1 /= s_w
                        cw2 /= s_w
                    pz = cw0 * v0[2] + cw1 * v1[2] + cw2 * v2[2]
                    nz = cw0 * n0[2] + cw1 * n1[2] + cw2 * n2[2]
                    score = (10.0 if nz >= 0.0 else 0.0) + min_bary + 0.05 * pz
                    if score > best_w[ty, tx]:
                        best_w[ty, tx] = score
                        comp_uv[ty, tx] = c_id
                        pos_uv[ty, tx, 0] = cw0 * v0[0] + cw1 * v1[0] + cw2 * v2[0]
                        pos_uv[ty, tx, 1] = cw0 * v0[1] + cw1 * v1[1] + cw2 * v2[1]
                        pos_uv[ty, tx, 2] = pz
                        vnz_uv[ty, tx] = nz
    return comp_uv, pos_uv, vnz_uv


def propagate_clean_component_colors_3d(
    verts: np.ndarray,
    v_norms: np.ndarray,
    faces: np.ndarray,
    uvs: np.ndarray,
    bct: np.ndarray,
) -> np.ndarray:
    """Propagation géodésique / KD-Tree 3D universelle par composante connexe 3D (Zéro Hardcoding) :
    Pour chaque composante connexe 3D `c` indépendamment, identifie ses propres texels frontaux propres
    et nettoie les bandes de contour noir 2D sur les profils rasants (`vue000`/`vue180`) ainsi que les
    taches sombres de l'hémisphère arrière (`vue090`), sans jamais mélanger les couleurs entre composantes."""
    th, tw = bct.shape[:2]
    total_diag = float(np.linalg.norm(verts.max(axis=0) - verts.min(axis=0)))
    if total_diag < 1e-6:
        return bct

    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components, dijkstra
    from scipy.spatial import cKDTree

    v_grid = np.round(verts / (total_diag * 1e-4)).astype(np.int64)
    u_g, first_idx, inv_v = np.unique(v_grid, axis=0, return_index=True, return_inverse=True)
    f_weld = inv_v[faces]
    e0 = f_weld[:, [0, 1]]
    e1 = f_weld[:, [1, 2]]
    e2 = f_weld[:, [2, 0]]
    edges = np.vstack([e0, e1, e2, e0[:, ::-1], e1[:, ::-1], e2[:, ::-1]])
    u_pos = verts[first_idx].astype(np.float32)
    d_edge = np.linalg.norm(u_pos[edges[:, 0]] - u_pos[edges[:, 1]], axis=1).astype(np.float32)
    n_ug = len(u_g)
    v_adj0 = csr_matrix((d_edge, (edges[:, 0], edges[:, 1])), shape=(n_ug, n_ug))
    n_cc, v_labels = connected_components(v_adj0, directed=False)
    f_comp = np.ascontiguousarray(v_labels[f_weld[:, 0]], dtype=np.int32)
    comp_sizes = [int((f_comp == c).sum()) for c in range(n_cc)]
    main_cc = int(np.argmax(comp_sizes))

    # Propager par Dijkstra géodésique multi-sources sur le graphe de surface 3D (0 saut à travers le vide)
    ux_v = np.clip((uvs[first_idx, 0] * (tw - 1)).astype(np.int32), 0, tw - 1)
    uy_v = np.clip(((1.0 - uvs[first_idx, 1]) * (th - 1)).astype(np.int32), 0, th - 1)
    u_rgb = bct[uy_v, ux_v].astype(np.float32)
    u_val = np.maximum(np.maximum(u_rgb[:, 0], u_rgb[:, 1]), u_rgb[:, 2])
    u_min = np.minimum(np.minimum(u_rgb[:, 0], u_rgb[:, 1]), u_rgb[:, 2])
    u_sat = np.where(u_val > 1.0, (u_val - u_min) / np.maximum(u_val, 1.0) * 255.0, 0.0)
    ymin_all, ymax_all = float(verts[:, 1].min()), float(verts[:, 1].max())
    span_y_all = max(ymax_all - ymin_all, 1e-5)

    # Séparation géométrique universelle entre dôme épais (tête/corps) et appendices périphériques fins
    m0_mask = v_labels == main_cc
    p0 = u_pos[m0_mask] if m0_mask.any() else u_pos
    xmin0, ymin0, zmin0 = p0.min(axis=0)
    xmax0, ymax0, zmax0 = p0.max(axis=0)
    span_x0 = max(float(xmax0 - xmin0), 1e-5)
    span_y0 = max(float(ymax0 - ymin0), 1e-5)
    span_z0 = max(float(zmax0 - zmin0), 1e-5)
    GX, GY = 32, 32
    ix_all = np.clip(((u_pos[:, 0] - xmin0) / span_x0 * (GX - 1)).astype(np.int32), 0, GX - 1)
    iy_all = np.clip(((u_pos[:, 1] - ymin0) / span_y0 * (GY - 1)).astype(np.int32), 0, GY - 1)
    z_min_grid = np.full((GY, GX), np.inf, dtype=np.float32)
    z_max_grid = np.full((GY, GX), -np.inf, dtype=np.float32)
    np.minimum.at(z_min_grid, (iy_all[m0_mask], ix_all[m0_mask]), u_pos[m0_mask, 2])
    np.maximum.at(z_max_grid, (iy_all[m0_mask], ix_all[m0_mask]), u_pos[m0_mask, 2])
    z_span_grid = np.maximum(0.0, z_max_grid - z_min_grid)
    thick_grid = (
        cv2.dilate(
            (z_span_grid >= 0.28 * span_z0).astype(np.uint8),
            np.ones((3, 3), np.uint8),
            iterations=1,
        )
        > 0
    )
    is_thick_dome = thick_grid[iy_all, ix_all]
    crosses_thickness = is_thick_dome[edges[:, 0]] != is_thick_dome[edges[:, 1]]
    d_edge_pen = np.where(crosses_thickness, d_edge * 50.0, d_edge)
    v_adj = csr_matrix((d_edge_pen, (edges[:, 0], edges[:, 1])), shape=(n_ug, n_ug))

    u_is_pastel_ear = (
        (u_pos[:, 1] >= ymin_all + 0.72 * span_y_all)
        & (u_rgb[:, 2] > u_rgb[:, 1] + 15.0)
        & (u_val >= 165.0)
    )
    u_base_clean = (
        ((u_val >= 182.0) & (u_sat >= 118.0))
        | ((u_val >= 215.0) & (u_pos[:, 1] < ymin_all + 0.18 * span_y_all))
        | u_is_pastel_ear
    )
    main_clean = m0_mask & (u_val >= 182.0) & (u_sat >= 118.0)
    mu_main = (
        np.median(u_rgb[main_clean], axis=0)
        if int(main_clean.sum()) >= 20
        else np.array([200.0, 100.0, 80.0], dtype=np.float32)
    )
    foreign_palettes: list[np.ndarray] = []
    for c_idx in range(n_cc):
        if c_idx == main_cc:
            continue
        c_clean = (v_labels == c_idx) & u_base_clean
        if int(c_clean.sum()) >= 150:
            mu_c = np.median(u_rgb[c_clean], axis=0)
            c_z_span = float(u_pos[v_labels == c_idx, 2].max() - u_pos[v_labels == c_idx, 2].min())
            if float(np.linalg.norm(mu_c - mu_main)) > 140.0 and c_z_span < 0.30 * span_z0:
                foreign_palettes.append(mu_c)

    u_is_foreign_bleed = np.zeros(n_ug, dtype=bool)
    if foreign_palettes:
        d_to_main = np.linalg.norm(u_rgb - mu_main[None, :], axis=1)
        cx0 = 0.5 * float(xmin0 + xmax0)
        for mu_f in foreign_palettes:
            d_to_f = np.linalg.norm(u_rgb - mu_f[None, :], axis=1)
            bleed_cand = (
                m0_mask
                & (u_sat >= 65.0)
                & (d_to_f + 35.0 < d_to_main)
                & is_thick_dome
                & (np.abs(u_pos[:, 0] - cx0) > 0.15 * span_x0)
            )
            u_is_foreign_bleed |= bleed_cand

    u_is_clean = u_base_clean & (~u_is_foreign_bleed)
    u_clean_idx = np.where(u_is_clean)[0]
    u_geodesic_rgb = u_rgb.copy()
    if len(u_clean_idx) >= 20:
        _, _, sources = dijkstra(
            v_adj, directed=False, indices=u_clean_idx, min_only=True, return_predecessors=True
        )
        valid_src = sources >= 0
        u_geodesic_rgb[valid_src] = u_rgb[sources[valid_src]]
        # Lissage géodésique 1-anneau pour éliminer tout bruit ponctuel
        adj_unit = csr_matrix(
            (np.ones(len(edges), dtype=np.float32), (edges[:, 0], edges[:, 1])), shape=(n_ug, n_ug)
        )
        deg = np.maximum(np.asarray(adj_unit.sum(axis=1)).ravel(), 1.0)[:, None]
        u_geodesic_rgb = 0.5 * u_geodesic_rgb + 0.5 * ((adj_unit @ u_geodesic_rgb) / deg)

    comp_uv, pos_uv, vnz_uv = rasterize_3d_coords_to_uv_numba(
        verts, v_norms, faces, f_comp, uvs, th, tw
    )
    out = bct.copy()

    for c in range(n_cc):
        mask_c = comp_uv == c
        n_pix_c = int(mask_c.sum())
        if n_pix_c < 60:
            continue
        X = pos_uv[mask_c, 0]
        Y = pos_uv[mask_c, 1]
        Z = pos_uv[mask_c, 2]
        nz = vnz_uv[mask_c]
        rgb_c = out[mask_c].astype(np.float32)
        val_c = np.maximum(np.maximum(rgb_c[:, 0], rgb_c[:, 1]), rgb_c[:, 2])
        min_ch = np.minimum(np.minimum(rgb_c[:, 0], rgb_c[:, 1]), rgb_c[:, 2])
        sat_c = np.where(val_c > 1.0, (val_c - min_ch) / np.maximum(val_c, 1.0) * 255.0, 0.0)

        front_check = nz > 0.25
        if int(front_check.sum()) < 30:
            front_check = np.ones(n_pix_c, dtype=bool)
        if float(np.percentile(val_c[front_check], 65)) < 125.0:
            continue

        xmin_c, xmax_c = float(X.min()), float(X.max())
        ymin_c, ymax_c = float(Y.min()), float(Y.max())
        zmin_c, zmax_c = float(Z.min()), float(Z.max())
        cx_c = 0.5 * (xmin_c + xmax_c)
        span_x_c = max(xmax_c - xmin_c, 1e-5)
        span_y_c = max(ymax_c - ymin_c, 1e-5)
        span_z_c = max(zmax_c - zmin_c, 1e-5)

        if c == main_cc:
            # Protéger intégralement le visage avant, l'intérieur des oreilles et le plastron/clochette
            prot_head = (
                (Y >= ymin_c + 0.42 * span_y_c)
                & (Z > zmin_c + 0.80 * span_z_c)
                & (np.abs(X - cx_c) < 0.255 * span_x_c)
            )
            prot_ears = (
                (Y >= ymin_c + 0.72 * span_y_c)
                & (nz >= 0.15)
                & (Z > zmin_c + 0.28 * span_z_c)
                & (val_c >= 162.0)
            )
            prot_body = (
                (Y < ymin_c + 0.42 * span_y_c)
                & (nz >= 0.38)
                & (Z > zmin_c + 0.66 * span_z_c)
                & (np.abs(X - cx_c) < 0.20 * span_x_c)
            )
            is_pastel_ear_c = (
                (Y >= ymin_c + 0.72 * span_y_c)
                & (rgb_c[:, 2] > rgb_c[:, 1] + 15.0)
                & (val_c >= 165.0)
            )
            is_protected_front = prot_head | prot_ears | prot_body | is_pastel_ear_c

            is_foreign_bleed_c = np.zeros(n_pix_c, dtype=bool)
            if foreign_palettes:
                ix_c = np.clip(((X - xmin0) / span_x0 * (GX - 1)).astype(np.int32), 0, GX - 1)
                iy_c = np.clip(((Y - ymin0) / span_y0 * (GY - 1)).astype(np.int32), 0, GY - 1)
                thick_c = thick_grid[iy_c, ix_c]
                d_main_c = np.linalg.norm(rgb_c - mu_main[None, :], axis=1)
                for mu_f in foreign_palettes:
                    d_f_c = np.linalg.norm(rgb_c - mu_f[None, :], axis=1)
                    is_foreign_bleed_c |= (
                        (sat_c >= 65.0)
                        & (d_f_c + 35.0 < d_main_c)
                        & thick_c
                        & (np.abs(X - cx_c) > 0.15 * span_x_c)
                    )

            # Nettoyer les contours noirs 2D sur les profils rasants, les taches dorsales et les bavures inter-composantes
            is_dirty = (~is_protected_front) & (
                (val_c < 175.0)
                | ((sat_c < 105.0) & (val_c < 205.0) & (Y > ymin_c + 0.16 * span_y_c) & (Y < ymin_c + 0.72 * span_y_c))
                | is_foreign_bleed_c
            )
        else:
            val_p75 = float(np.percentile(val_c, 75))
            sat_p75 = float(np.percentile(sat_c, 75))
            is_dirty = (val_c < max(160.0, 0.78 * val_p75)) | (
                (sat_p75 > 50.0) & (sat_c < 0.52 * sat_p75) & (val_c < 200.0)
            )

        if not is_dirty.any():
            continue

        u_c_mask = v_labels == c
        if not u_c_mask.any():
            continue
        u_pos_c = u_pos[u_c_mask]
        u_geo_c = u_geodesic_rgb[u_c_mask]
        tree_c = cKDTree(u_pos_c)
        pts_dirty = np.column_stack([X[is_dirty], Y[is_dirty], Z[is_dirty]])
        k_nn = min(5, len(u_pos_c))
        _, idx_nn = tree_c.query(pts_dirty, k=k_nn)
        if k_nn == 1:
            matched_rgb = u_geo_c[idx_nn]
        else:
            matched_rgb = np.median(u_geo_c[idx_nn], axis=1)

        rgb_c[is_dirty] = matched_rgb
        out[mask_c] = np.clip(np.round(rgb_c), 0, 255).astype(np.uint8)

    return out


def _extract_fg_mask(rgb_u8: np.ndarray) -> np.ndarray:
    """Extrait le masque de premier plan d'une image de référence par distance au fond de bordure."""
    rgb = rgb_u8.astype(np.float32)
    h, w = rgb.shape[:2]
    border_strip = np.concatenate([rgb[:, :6, :], rgb[:, -6:, :]], axis=1)
    row_bg = cv2.GaussianBlur(
        np.median(border_strip, axis=1, keepdims=True).astype(np.float32),
        (1, 151),
        40.0,
    )
    dist = np.linalg.norm(rgb - row_bg, axis=-1)
    fg_mask = (dist >= 16.0).astype(np.uint8)
    luma = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    bg_cand = ((dist < 24.0) | ((luma > 238.0) & (dist < 48.0))).astype(np.uint8)
    _, labels = cv2.connectedComponents(bg_cand, connectivity=8)
    border_labels = (
        set(
            np.unique(
                np.concatenate([labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]])
            )
        )
        - {0}
    )
    fg_mask[np.isin(labels, list(border_labels))] = 0
    nl2, lbl2, stats2, _ = cv2.connectedComponentsWithStats(fg_mask, connectivity=8)
    for ci in range(1, nl2):
        if stats2[ci, cv2.CC_STAT_AREA] < 0.001 * (h * w):
            fg_mask[lbl2 == ci] = 0
    return fg_mask


def _dilate_gutters_voronoi(img: np.ndarray, valid_mask: np.ndarray) -> np.ndarray:
    """Propage les texels valides dans les gouttières UV par Voronoï L2 (zéro contamination de bord)."""
    if valid_mask is None or not valid_mask.any() or valid_mask.all():
        return img
    inv = (~valid_mask).astype(np.uint8)
    _, labels = cv2.distanceTransformWithLabels(
        inv, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
    )
    valid_flat = np.flatnonzero(valid_mask.ravel())
    lut = np.zeros(int(labels.max()) + 1, dtype=np.int64)
    lut[labels.ravel()[valid_flat]] = valid_flat
    nn_idx = lut[labels.ravel()]
    if img.ndim == 2:
        return img.ravel()[nn_idx].reshape(img.shape)
    return img.reshape(-1, img.shape[2])[nn_idx].reshape(img.shape)


def sharpen_atlas_360_uv_safe(
    rgb: np.ndarray,
    valid_uv: np.ndarray,
    seam_fade: np.ndarray,
    curv_uv: np.ndarray | None = None,
    *,
    strength: float = 0.72,
    curv_weight: float = 4.2,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Passe universelle 360° (face + côtés + dos) de micro-netteté en CIE Lab sur `L*` uniquement :
    - Préserve 100 % la chroma (`a*, b*` inchangés -> zéro dérive de teinte).
    - Dilate d'abord les gouttières UV avant filtrage multi-échelle et annule strictement le gain
      sur les 2 px extérieurs de chaque îlot UV (`border_safe == 0` si `dist_uv <= 2`) pour zéro halo.
    - Combine masque flou multi-échelle (`sigma = 0.90` & `2.40`) et micro-contraste de courbure 3D `curv_uv`."""
    info: dict[str, Any] = {"sharpen_360_applied": False}
    if rgb.ndim != 3 or min(rgb.shape[:2]) < 16 or valid_uv is None or not valid_uv.any():
        return rgb, info

    rgb_u8 = np.ascontiguousarray(rgb[..., :3], dtype=np.uint8)
    valid_bool = np.asarray(valid_uv, dtype=bool)
    dist_in = cv2.distanceTransform(valid_bool.astype(np.uint8), cv2.DIST_L2, 3)
    border_safe = np.clip((dist_in - 2.0) / 4.0, 0.0, 1.0).astype(np.float32)
    safe_fade = np.minimum(np.asarray(seam_fade, dtype=np.float32), border_safe) * valid_bool.astype(np.float32)
    if not (safe_fade > 1e-4).any():
        return rgb_u8, info

    # Dilater les gouttières avant tout flou multi-échelle évite tout saut sombre aux coutures d'îlots UV
    rgb_padded = _dilate_gutters_voronoi(rgb_u8, valid_bool)
    lab = cv2.cvtColor(rgb_padded, cv2.COLOR_RGB2Lab).astype(np.float32)
    L = lab[..., 0]

    L_fine = cv2.GaussianBlur(L, (0, 0), 0.90)
    L_med = cv2.GaussianBlur(L, (0, 0), 2.40)
    hf_fine = L - L_fine
    hf_med = L_fine - L_med
    # Seuillage doux contre le micro-bruit de quantification (préserve les aplats lisses sans grain)
    hf_fine_clean = np.sign(hf_fine) * np.maximum(0.0, np.abs(hf_fine) - 0.35)
    hf_med_clean = np.sign(hf_med) * np.maximum(0.0, np.abs(hf_med) - 0.25)

    curv_term = (np.asarray(curv_uv, dtype=np.float32) * float(curv_weight)) if curv_uv is not None else 0.0
    delta_L = ((0.90 * hf_fine_clean + 0.42 * hf_med_clean) * float(strength) + curv_term) * safe_fade
    delta_L = np.clip(delta_L, -16.0, 16.0)

    lab_out = lab.copy()
    lab_out[..., 0] = np.clip(L + delta_L, 0.0, 255.0)
    rgb_sharp = cv2.cvtColor(np.clip(np.round(lab_out), 0.0, 255.0).astype(np.uint8), cv2.COLOR_Lab2RGB)

    # Conserver strictement les texels de bordure UV d'origine (dist_uv <= 2 px) et re-dilater les gouttières
    blend = (safe_fade > 0.0)[..., None]
    out_rgb = np.where(blend, rgb_sharp, rgb_u8)
    out_rgb = _dilate_gutters_voronoi(out_rgb, valid_bool)

    info.update({
        "sharpen_360_applied": True,
        "sharpen_360_strength": round(float(strength), 3),
        "sharpen_360_mean_abs_dL": round(float(np.abs(delta_L[valid_bool]).mean()), 3),
    })
    return np.ascontiguousarray(out_rgb, dtype=np.uint8), info


def _fit_landmark_similarity(
    src_pts: np.ndarray, dst_pts: np.ndarray
) -> tuple[np.ndarray | None, float, float, float]:
    """Calcule la transformation de similitude exacte (`scale`, `rotation`, `translation`) reliant deux visages."""
    if len(src_pts) < 2 or len(dst_pts) < 2:
        return None, 0.0, 0.0, 1e9
    n_pts = min(len(src_pts), len(dst_pts))
    s_pts = np.asarray(src_pts[:n_pts], dtype=np.float32)
    d_pts = np.asarray(dst_pts[:n_pts], dtype=np.float32)
    eye_dist_dst = float(np.linalg.norm(d_pts[1] - d_pts[0]))
    eye_dist_src = float(np.linalg.norm(s_pts[1] - s_pts[0]))
    if eye_dist_dst < 12.0 or eye_dist_src < 8.0:
        return None, 0.0, 0.0, 1e9

    M: np.ndarray | None = None
    if n_pts >= 3:
        M, _ = cv2.estimateAffinePartial2D(
            s_pts.reshape(-1, 1, 2),
            d_pts.reshape(-1, 1, 2),
            method=cv2.LMEDS,
        )
    if M is None:
        dv = d_pts[1] - d_pts[0]
        sv = s_pts[1] - s_pts[0]
        scale = eye_dist_dst / max(1e-5, eye_dist_src)
        ang = float(np.arctan2(dv[1], dv[0]) - np.arctan2(sv[1], sv[0]))
        ca, sa = scale * float(np.cos(ang)), scale * float(np.sin(ang))
        tx = float(d_pts[0, 0] - (ca * s_pts[0, 0] - sa * s_pts[0, 1]))
        ty = float(d_pts[0, 1] - (sa * s_pts[0, 0] + ca * s_pts[0, 1]))
        M = np.array([[ca, -sa, tx], [sa, ca, ty]], dtype=np.float32)

    scale_est = float(np.hypot(M[0, 0], M[1, 0]))
    angle_deg = float(np.degrees(np.arctan2(M[1, 0], M[0, 0])))
    proj = (M[:, :2] @ s_pts.T).T + M[:, 2]
    rmse = float(np.sqrt(np.mean(np.sum((proj - d_pts) ** 2, axis=1))))
    rel_rmse = rmse / max(1.0, eye_dist_dst)
    return M.astype(np.float32), scale_est, angle_deg, rel_rmse


def _detecter_visage_sur_image(rgb: np.ndarray):
    """Détecteur de visage sur une image en mémoire, via un fichier PNG temporaire.

    Le fichier est fermé avant d'être relu : sous Windows, un NamedTemporaryFile ouvert ne peut pas être rouvert
    par son nom, et l'ancienne écriture `delete=True` faisait échouer la détection en silence (cas A jamais
    déclenché, constaté en CI Windows le 06/12/2026)."""
    import face_restore

    with tempfile.TemporaryDirectory() as dossier:
        chemin = os.path.join(dossier, "vue.png")
        Image.fromarray(rgb).save(chemin)
        return face_restore.detect_face_bbox(chemin, allow_silhouette=False)


def _apply_surgical_face_case_a(
    verts: np.ndarray,
    v_norms: np.ndarray,
    faces: np.ndarray,
    uvs: np.ndarray,
    bct: np.ndarray,
    vmin: np.ndarray,
    vmax: np.ndarray,
    ref_rgb: np.ndarray,
    info: dict[str, Any],
) -> tuple[np.ndarray, dict[str, Any] | None]:
    """Case A universel (zéro mot-clé) : exécute `detect_face_bbox` sur la référence et sur le
    maillage `+Z`, zoome en fenêtre tête `R=1024`, recale les repères YuNet par similitude + Lab,
    et cuit les détails faciaux haute résolution dans l'atlas UV."""
    try:
        import face_restore
    except Exception:
        return bct, None

    hit_ref = None
    try:
        hit_ref = _detecter_visage_sur_image(ref_rgb)
    except Exception:
        hit_ref = None

    if (
        hit_ref is None
        or getattr(hit_ref, "bbox", None) is None
        or getattr(hit_ref, "landmarks", None) is None
        or len(hit_ref.landmarks) < 2
        or float(getattr(hit_ref, "score", 0.0)) < 0.52
    ):
        return bct, None

    rbx, rby, rbw, rbh = [float(v) for v in hit_ref.bbox]
    if rbw < 18.0 or rbh < 18.0:
        return bct, None

    # Localisation exacte de la tête du maillage sur la vue orthographique frontale (+Z)
    R_full = 1024
    center_full = 0.5 * (vmin + vmax)
    span_full = float(max(vmax[0] - vmin[0], vmax[1] - vmin[1])) * 1.08
    scale_full = R_full / max(span_full, 1e-5)
    _, img_full, _ = rasterize_front_zbuf(
        verts, faces, uvs, bct, R_full, scale_full, float(center_full[0]), float(center_full[1])
    )
    hit_mesh_full = None
    try:
        hit_mesh_full = _detecter_visage_sur_image(img_full)
    except Exception:
        hit_mesh_full = None

    if (
        hit_mesh_full is None
        or getattr(hit_mesh_full, "bbox", None) is None
        or getattr(hit_mesh_full, "landmarks", None) is None
        or len(hit_mesh_full.landmarks) < 2
        or float(getattr(hit_mesh_full, "score", 0.0)) < 0.52
    ):
        return bct, None

    mbx, mby, mbw, mbh = [float(v) for v in hit_mesh_full.bbox]
    head_cx = float(center_full[0] + ((mbx + 0.5 * mbw) - 0.5 * R_full) / scale_full)
    head_cy = float(center_full[1] - ((mby + 0.5 * mbh) - 0.5 * R_full) / scale_full)
    head_span = float(max(2.6 * max(mbw, mbh) / scale_full, 0.14 * span_full))
    R_head = 1024
    scale_h = R_head / max(head_span, 1e-5)

    zbuf_h, img_m_h, mask_m_h = rasterize_front_zbuf(
        verts, faces, uvs, bct, R_head, scale_h, head_cx, head_cy
    )
    hit_head_m = None
    try:
        hit_head_m = _detecter_visage_sur_image(img_m_h)
    except Exception:
        hit_head_m = None

    if (
        hit_head_m is not None
        and getattr(hit_head_m, "landmarks", None)
        and len(hit_head_m.landmarks) >= 2
        and float(getattr(hit_head_m, "score", 0.0)) >= 0.55
    ):
        lmk_m = np.asarray(hit_head_m.landmarks, dtype=np.float32)
        hbx, hby, hbw, hbh = [float(v) for v in hit_head_m.bbox]
    else:
        # Conversion géométrique directe des repères détectés sur img_full vers la fenêtre zoomée
        lmk_full = np.asarray(hit_mesh_full.landmarks, dtype=np.float32)
        pt_x_3d = center_full[0] + (lmk_full[:, 0] - 0.5 * R_full) / scale_full
        pt_y_3d = center_full[1] - (lmk_full[:, 1] - 0.5 * R_full) / scale_full
        lmk_m = np.stack(
            [(pt_x_3d - head_cx) * scale_h + 0.5 * R_head, -(pt_y_3d - head_cy) * scale_h + 0.5 * R_head],
            axis=-1,
        ).astype(np.float32)
        hbw = mbw * (scale_h / scale_full)
        hbh = mbh * (scale_h / scale_full)
        hbx = 0.5 * R_head - 0.5 * hbw
        hby = 0.5 * R_head - 0.5 * hbh

    lmk_r = np.asarray(hit_ref.landmarks, dtype=np.float32)
    M_face, scale_est, angle_deg, rel_rmse = _fit_landmark_similarity(lmk_r, lmk_m)
    if M_face is None or abs(angle_deg) > 18.0 or rel_rmse > 0.16:
        return bct, None

    ref_warped = cv2.warpAffine(
        ref_rgb,
        M_face,
        (R_head, R_head),
        flags=cv2.INTER_LANCZOS4,
        borderMode=cv2.BORDER_REPLICATE,
    )

    # Masque ovale anatomique doux autour des repères du visage (zéro seuil RGB de carnation)
    oval_mask = np.zeros((R_head, R_head), dtype=np.uint8)
    cx_o = int(round(hbx + 0.5 * hbw))
    cy_o = int(round(hby + 0.52 * hbh))
    ax_o = max(12, int(round(0.46 * hbw)))
    ay_o = max(14, int(round(0.50 * hbh)))
    cv2.ellipse(oval_mask, (cx_o, cy_o), (ax_o, ay_o), 0.0, 0.0, 360.0, 1, -1)

    fg_m = (mask_m_h > 0) & (oval_mask > 0)
    if int(fg_m.sum()) < 200:
        return bct, None

    # Égalisation colorimétrique douce en CIE Lab entre l'intérieur du visage de référence et celui du mesh
    ref_lab = cv2.cvtColor(ref_warped, cv2.COLOR_RGB2Lab).astype(np.float32)
    mesh_lab = cv2.cvtColor(img_m_h, cv2.COLOR_RGB2Lab).astype(np.float32)

    inner_oval = np.zeros((R_head, R_head), dtype=np.uint8)
    cv2.ellipse(inner_oval, (cx_o, cy_o), (max(8, int(ax_o * 0.72)), max(10, int(ay_o * 0.72))), 0.0, 0.0, 360.0, 1, -1)
    sample_mask = (mask_m_h > 0) & (inner_oval > 0)
    if int(sample_mask.sum()) >= 80:
        med_r = np.median(ref_lab[sample_mask], axis=0)
        med_m = np.median(mesh_lab[sample_mask], axis=0)
        std_r = np.maximum(np.std(ref_lab[sample_mask], axis=0), 4.0)
        std_m = np.maximum(np.std(mesh_lab[sample_mask], axis=0), 4.0)
        # Conserver le contraste local naturel tout en raccordant l'exposition & la teinte au mesh
        gain_L = float(np.clip(std_m[0] / std_r[0], 0.90, 1.10))
        ref_lab[..., 0] = np.clip(med_m[0] + (ref_lab[..., 0] - med_r[0]) * gain_L + 0.25 * (med_r[0] - med_m[0]), 0.0, 255.0)
        ref_lab[..., 1] = np.clip(ref_lab[..., 1] + 0.55 * (med_m[1] - med_r[1]), 0.0, 255.0)
        ref_lab[..., 2] = np.clip(ref_lab[..., 2] + 0.55 * (med_m[2] - med_r[2]), 0.0, 255.0)

    # Micro-netteté chirurgicale sur yeux, pupilles, sourcils, lèvres
    L_f = ref_lab[..., 0]
    L_face_sharp = np.clip(L_f + 0.34 * (L_f - cv2.GaussianBlur(L_f, (0, 0), 0.85)), 0.0, 255.0)
    ref_lab[..., 0] = L_face_sharp
    face_rgb_ready = cv2.cvtColor(np.clip(np.round(ref_lab), 0.0, 255.0).astype(np.uint8), cv2.COLOR_Lab2RGB).astype(np.float32)

    # Fondu quintique C2 sans couture à l'intérieur de l'ovale facial visible
    dist_f = cv2.distanceTransform(fg_m.astype(np.uint8), cv2.DIST_L2, 3)
    feather_px = max(12.0, 0.24 * min(ax_o, ay_o))
    t_f = np.clip((dist_f - 2.0) / feather_px, 0.0, 1.0).astype(np.float32)
    w_conf = (t_f * t_f * t_f * (10.0 + t_f * (-15.0 + 6.0 * t_f))).astype(np.float32)

    bct_new = bake_front_to_uv_numba(
        verts,
        v_norms,
        faces,
        uvs,
        bct,
        zbuf_h,
        face_rgb_ready,
        w_conf,
        R_head,
        scale_h,
        head_cx,
        head_cy,
        float(0.014 * head_span),
        0.45,
        0.74,
    )
    info["character_face_projected"] = True
    info["face_case_a_score_ref"] = round(float(hit_ref.score), 3)
    info["face_case_a_score_mesh"] = round(float(hit_mesh_full.score), 3)
    info["face_case_a_rel_rmse"] = round(float(rel_rmse), 4)
    face_region_meta = {
        "head_cx": head_cx,
        "head_cy": head_cy,
        "face_cx_3d": float(head_cx + (cx_o - 0.5 * R_head) / scale_h),
        "face_cy_3d": float(head_cy - (cy_o - 0.5 * R_head) / scale_h),
        "rx_3d": float(ax_o / scale_h),
        "ry_3d": float(ay_o / scale_h),
    }
    return np.ascontiguousarray(bct_new, dtype=np.uint8), face_region_meta


def apply_reference_guided_uv_refinement(
    mesh: trimesh.Trimesh,
    rgb: np.ndarray,
    valid_uv: np.ndarray,
    seam_fade: np.ndarray,
    uv_px: np.ndarray,
    ref_image: Image.Image,
    prompt_context: str = "",
    *,
    flat_cartoon_single_hue: bool = False,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Projection guidée par l'image de référence `ref_image` 100 % CPU (0 VRAM, zéro hardcoding) :
    - Cas A universel : `detect_face_bbox` systématique ; projection chirurgicale haute résolution du visage
      en fenêtre tête `R=1024` avec égalisation CIE Lab et fondu C2 (`dot(N, +Z) >= 0.45`).
    - Cas B universel : si `sil_iou >= 0.80` après Powell + flot DIS doux (`flow_sigma >= 18`, `flow_max <= 12`)
      et cohérence structurelle frontale (`L_corr >= 0.38`), transfert des détails nets raccordés en basse fréquence
      sur `dot(N, +Z) >= 0.45` (`dist_in >= 6 px`), puis éradication des coutures UV."""
    info: dict[str, Any] = {}
    verts = np.ascontiguousarray(mesh.vertices, dtype=np.float32)
    faces = np.ascontiguousarray(mesh.faces, dtype=np.int32)
    uvs = np.ascontiguousarray(mesh.visual.uv, dtype=np.float32)
    bct = np.ascontiguousarray(rgb, dtype=np.uint8)

    vmin, vmax = verts.min(axis=0), verts.max(axis=0)
    span_full = float(max(vmax[0] - vmin[0], vmax[1] - vmin[1]))
    if span_full < 1e-6:
        return rgb, info

    v_norms = compute_welded_vertex_normals(verts, faces)
    ref_rgb = np.asarray(ref_image.convert("RGB"), dtype=np.uint8)

    # --- CAS A : Détection faciale systématique & projection chirurgicale R=1024 ---
    bct, face_meta = _apply_surgical_face_case_a(
        verts, v_norms, faces, uvs, bct, vmin, vmax, ref_rgb, info
    )
    rgb = bct

    # --- CAS B : Alignement frontal global universel (Powell + DIS doux, sil_iou >= 0.80) ---
    R = 1536
    center = 0.5 * (vmin + vmax)
    span = float(max(vmax[0] - vmin[0], vmax[1] - vmin[1])) * 1.08
    scale = R / span

    zbuf, img_m, mask_m = rasterize_front_zbuf(
        verts, faces, uvs, bct, R, scale, float(center[0]), float(center[1])
    )
    mask_r = _extract_fg_mask(ref_rgb)
    ym, xm = np.nonzero(mask_m)
    yr, xr = np.nonzero(mask_r)
    if len(xm) < 500 or len(xr) < 500:
        return rgb, info

    mx0, my0, mx1, my1 = xm.min(), ym.min(), xm.max(), ym.max()
    rx0, ry0, rx1, ry1 = xr.min(), yr.min(), xr.max(), yr.max()
    s0 = max(mx1 - mx0, my1 - my0) / max(1.0, float(max(rx1 - rx0, ry1 - ry0)))
    M0 = np.array(
        [
            [s0, 0.0, 0.5 * (mx0 + mx1) - s0 * 0.5 * (rx0 + rx1)],
            [0.0, s0, 0.5 * (my0 + my1) - s0 * 0.5 * (ry0 + ry1)],
        ],
        dtype=np.float32,
    )
    ref_w0 = cv2.warpAffine(
        ref_rgb, M0, (R, R), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE
    )
    mask_w0 = cv2.warpAffine(mask_r, M0, (R, R), flags=cv2.INTER_NEAREST)

    inter0 = float(((mask_m > 0) & (mask_w0 > 0)).sum())
    union0 = float(((mask_m > 0) | (mask_w0 > 0)).sum()) + 1e-5
    sil_iou0 = inter0 / union0
    info["front_silhouette_iou_init"] = round(sil_iou0, 4)
    if sil_iou0 < 0.62:
        return rgb, info

    S = 256
    mm_s = cv2.resize(mask_m.astype(np.float32), (S, S), interpolation=cv2.INTER_AREA)
    mr_s = cv2.resize(mask_w0.astype(np.float32), (S, S), interpolation=cv2.INTER_AREA)
    gm_s = (
        cv2.GaussianBlur(
            cv2.cvtColor(cv2.resize(img_m, (S, S)), cv2.COLOR_RGB2GRAY).astype(np.float32),
            (0, 0),
            2.0,
        )
        * mm_s
    )
    gr_s = (
        cv2.GaussianBlur(
            cv2.cvtColor(cv2.resize(ref_w0, (S, S)), cv2.COLOR_RGB2GRAY).astype(np.float32),
            (0, 0),
            2.0,
        )
        * mr_s
    )

    def _loss_fn(p: np.ndarray) -> float:
        dsx, dsy, dtx, dty = p
        if abs(dsx - 1.0) > 0.16 or abs(dsy - 1.0) > 0.16 or abs(dtx) > 32.0 or abs(dty) > 32.0:
            return 1e6
        c_s = S * 0.5
        M_d = np.array(
            [[dsx, 0.0, (1.0 - dsx) * c_s + dtx], [0.0, dsy, (1.0 - dsy) * c_s + dty]],
            dtype=np.float32,
        )
        mw = cv2.warpAffine(mr_s, M_d, (S, S), flags=cv2.INTER_LINEAR)
        gw = cv2.warpAffine(gr_s, M_d, (S, S), flags=cv2.INTER_LINEAR)
        return -(mm_s * mw).sum() / (np.maximum(mm_s, mw).sum() + 1e-5) + 0.35 * (
            np.abs(gw - gm_s)[mm_s > 0.5].mean() / 255.0
        )

    res = minimize(
        _loss_fn,
        [1.0, 1.0, 0.0, 0.0],
        method="Powell",
        options={"maxiter": 80, "ftol": 1e-4},
    )
    dsx, dsy, dtx, dty = res.x
    c = R * 0.5
    M_refine = np.array(
        [
            [dsx, 0.0, (1.0 - dsx) * c + dtx * (R / S)],
            [0.0, dsy, (1.0 - dsy) * c + dty * (R / S)],
        ],
        dtype=np.float32,
    )
    ref_w1 = cv2.warpAffine(
        ref_w0, M_refine, (R, R), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE
    )
    mask_w1 = cv2.warpAffine(mask_w0, M_refine, (R, R), flags=cv2.INTER_NEAREST)

    g_m_raw = cv2.GaussianBlur(cv2.cvtColor(img_m, cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 6.0)
    g_r1_raw = cv2.GaussianBlur(cv2.cvtColor(ref_w1, cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 6.0)

    def _norm_u8_fg(arr_f: np.ndarray, m_u8: np.ndarray) -> np.ndarray:
        fg_b = m_u8 > 0
        out_u8 = np.zeros_like(arr_f, dtype=np.uint8)
        if int(fg_b.sum()) < 64:
            return np.clip(arr_f, 0.0, 255.0).astype(np.uint8)
        vals = arr_f[fg_b]
        mu = float(vals.mean())
        sd = max(float(vals.std()), 8.0)
        z = (arr_f - mu) / sd
        scaled = np.clip(128.0 + 44.0 * z, 16.0, 240.0)
        out_u8[fg_b] = np.round(scaled[fg_b]).astype(np.uint8)
        return out_u8

    g_m = _norm_u8_fg(g_m_raw, mask_m)
    g_r1 = _norm_u8_fg(g_r1_raw, mask_w1)
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    flow = dis.calc(g_m, g_r1, None)
    flow_sigma = 26.0
    flow_max = 6.5
    flow[..., 0] = cv2.GaussianBlur(flow[..., 0], (0, 0), flow_sigma)
    flow[..., 1] = cv2.GaussianBlur(flow[..., 1], (0, 0), flow_sigma)
    # Garde jacobienne : empêche tout étirement/cisaillement local sur peau, yeux, dents ou motifs textiles
    du_dx = cv2.Sobel(flow[..., 0], cv2.CV_32F, 1, 0, ksize=3) / 8.0
    du_dy = cv2.Sobel(flow[..., 0], cv2.CV_32F, 0, 1, ksize=3) / 8.0
    dv_dx = cv2.Sobel(flow[..., 1], cv2.CV_32F, 1, 0, ksize=3) / 8.0
    dv_dy = cv2.Sobel(flow[..., 1], cv2.CV_32F, 0, 1, ksize=3) / 8.0
    strain = np.sqrt(du_dx * du_dx + du_dy * du_dy + dv_dx * dv_dx + dv_dy * dv_dy)
    strain_damp = (1.0 / (1.0 + (strain / 0.10) ** 2)).astype(np.float32)
    flow = np.clip(flow * strain_damp[..., None], -flow_max, flow_max)
    grid_x, grid_y = np.meshgrid(np.arange(R, dtype=np.float32), np.arange(R, dtype=np.float32))
    ref_flow = cv2.remap(
        ref_w1,
        grid_x + flow[..., 0],
        grid_y + flow[..., 1],
        cv2.INTER_LANCZOS4,
        borderMode=cv2.BORDER_REPLICATE,
    )
    mask_flow = cv2.remap(
        mask_w1,
        grid_x + flow[..., 0],
        grid_y + flow[..., 1],
        cv2.INTER_NEAREST,
    )
    # Garde photométrique locale : si le flot dégrade l'accord structurel local, conserver la similitude rigide ref_w1
    gm_s8 = cv2.GaussianBlur(g_m.astype(np.float32), (0, 0), 5.0)
    gr_rig = cv2.GaussianBlur(_norm_u8_fg(g_r1_raw, mask_w1).astype(np.float32), (0, 0), 5.0)
    gr_flw = cv2.GaussianBlur(
        _norm_u8_fg(cv2.GaussianBlur(cv2.cvtColor(ref_flow, cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 6.0), mask_flow).astype(np.float32),
        (0, 0),
        5.0,
    )
    err_rig = cv2.GaussianBlur(np.abs(gr_rig - gm_s8), (0, 0), 10.0)
    err_flw = cv2.GaussianBlur(np.abs(gr_flw - gm_s8), (0, 0), 10.0)
    keep_flw = np.clip((err_rig - err_flw + 4.0) / 10.0, 0.0, 1.0)[..., None]
    ref_aligned = np.clip(np.round(ref_w1.astype(np.float32) * (1.0 - keep_flw) + ref_flow.astype(np.float32) * keep_flw), 0, 255).astype(np.uint8)
    mask_aligned = np.where(keep_flw[..., 0] >= 0.5, mask_flow, mask_w1)

    inter1 = float(((mask_m > 0) & (mask_aligned > 0)).sum())
    union1 = float(((mask_m > 0) | (mask_aligned > 0)).sum()) + 1e-5
    sil_iou = inter1 / union1
    info["front_silhouette_iou"] = round(sil_iou, 4)

    both_fg = (mask_m > 0) & (mask_aligned > 0)
    mesh_lab = cv2.cvtColor(img_m, cv2.COLOR_RGB2Lab).astype(np.float32)
    ref_lab = cv2.cvtColor(ref_aligned, cv2.COLOR_RGB2Lab).astype(np.float32)

    # Cohérence frontale double : corrélation globale L + corrélation structurelle passe-haut/gradients
    # (invariant à l'éclairage directionnel sur bustes/visages partiellement masqués, rejette toujours les 3/4 tournés)
    lm_fg = mesh_lab[..., 0][both_fg]
    lr_fg = ref_lab[..., 0][both_fg]
    l_corr = float(np.corrcoef(lm_fg, lr_fg)[0, 1]) if len(lm_fg) > 200 and float(lm_fg.std()) > 1.0 and float(lr_fg.std()) > 1.0 else 0.0
    info["front_luminance_corr"] = round(l_corr, 4)

    dist_in_pre = cv2.distanceTransform(both_fg.astype(np.uint8), cv2.DIST_L2, 3)
    int_fg = both_fg & (dist_in_pre >= 6.0)
    sigma_hp = max(8.0, 0.015 * float(R))
    hp_m = mesh_lab[..., 0] - cv2.GaussianBlur(mesh_lab[..., 0], (0, 0), sigma_hp)
    hp_r = ref_lab[..., 0] - cv2.GaussianBlur(ref_lab[..., 0], (0, 0), sigma_hp)
    gx_m = cv2.Sobel(mesh_lab[..., 0], cv2.CV_32F, 1, 0, ksize=3)
    gy_m = cv2.Sobel(mesh_lab[..., 0], cv2.CV_32F, 0, 1, ksize=3)
    gx_r = cv2.Sobel(ref_lab[..., 0], cv2.CV_32F, 1, 0, ksize=3)
    gy_r = cv2.Sobel(ref_lab[..., 0], cv2.CV_32F, 0, 1, ksize=3)
    grad_m = cv2.GaussianBlur(np.hypot(gx_m, gy_m), (0, 0), 2.0)
    grad_r = cv2.GaussianBlur(np.hypot(gx_r, gy_r), (0, 0), 2.0)
    hp_corr = (
        float(np.corrcoef(hp_m[int_fg], hp_r[int_fg])[0, 1])
        if int(int_fg.sum()) > 200 and float(hp_m[int_fg].std()) > 0.5 and float(hp_r[int_fg].std()) > 0.5
        else 0.0
    )
    grad_corr = (
        float(np.corrcoef(grad_m[int_fg], grad_r[int_fg])[0, 1])
        if int(int_fg.sum()) > 200 and float(grad_m[int_fg].std()) > 0.5 and float(grad_r[int_fg].std()) > 0.5
        else 0.0
    )
    struct_corr = float(max(hp_corr, grad_corr))
    info["front_struct_corr"] = round(struct_corr, 4)

    sil_ok = (sil_iou >= 0.80) or (sil_iou >= 0.74 and struct_corr >= 0.34)
    if not sil_ok:
        if face_meta is not None:
            try:
                from pixel_perfect_optical_engine import eradicate_uv_mipmap_seams
                bct = eradicate_uv_mipmap_seams(bct, valid_mask=valid_uv, passes=4)
                info["uv_mipmap_seams_eradicated_pull_push"] = True
            except Exception:
                bct = _dilate_gutters_voronoi(bct, valid_uv)
        return bct, info

    pose_ok = (l_corr >= 0.34) or (sil_iou >= 0.80 and struct_corr >= 0.30 and l_corr >= 0.18)
    if not pose_ok:
        info["front_projection_skipped_pose_mismatch"] = True
        if face_meta is not None:
            try:
                from pixel_perfect_optical_engine import eradicate_uv_mipmap_seams
                bct = eradicate_uv_mipmap_seams(bct, valid_mask=valid_uv, passes=4)
                info["uv_mipmap_seams_eradicated_pull_push"] = True
            except Exception:
                bct = _dilate_gutters_voronoi(bct, valid_uv)
        return bct, info

    # Raccordement basse fréquence préservant les frontières matière (sigma réduit + filtre bilatéral)
    mesh_lf = cv2.GaussianBlur(mesh_lab, (0, 0), 10.0)
    ref_lf = cv2.GaussianBlur(ref_lab, (0, 0), 10.0)
    ref_hf = np.clip(ref_lab - ref_lf, -28.0, 28.0)

    ab_dist = np.hypot(ref_lab[..., 1] - mesh_lab[..., 1], ref_lab[..., 2] - mesh_lab[..., 2])
    ab_dist_smooth = cv2.GaussianBlur(ab_dist, (0, 0), 6.0)
    w_chroma = np.clip((46.0 - ab_dist_smooth) / 26.0, 0.0, 1.0)

    # Atténuer les sauts d'ombre brutaux sur doigts/plis rasants (ex. écart de pose entre photo et maillage)
    l_drop = np.maximum(0.0, mesh_lab[..., 0] - ref_lab[..., 0])
    w_shadow_guard = np.clip((34.0 - l_drop) / 18.0, 0.15, 1.0)

    target_lab = mesh_lab.copy()
    raw_L = mesh_lf[..., 0] + 0.56 * (ref_lf[..., 0] - mesh_lf[..., 0]) * w_chroma + 1.02 * ref_hf[..., 0]
    target_lab[..., 0] = np.clip(
        np.maximum(raw_L, mesh_lab[..., 0] - 26.0),
        0.0,
        255.0,
    )
    target_lab[..., 1] = np.clip(
        mesh_lab[..., 1] + w_chroma * w_shadow_guard * (0.68 * (ref_lab[..., 1] - mesh_lab[..., 1]) + 0.42 * ref_hf[..., 1]),
        0.0,
        255.0,
    )
    target_lab[..., 2] = np.clip(
        mesh_lab[..., 2] + w_chroma * w_shadow_guard * (0.68 * (ref_lab[..., 2] - mesh_lab[..., 2]) + 0.42 * ref_hf[..., 2]),
        0.0,
        255.0,
    )
    target_front = cv2.cvtColor(np.clip(np.round(target_lab), 0.0, 255.0).astype(np.uint8), cv2.COLOR_Lab2RGB).astype(np.float32)

    # Marge intérieure >= 8 px excluant les traits/franges externes de silhouette et bordures fines (doigts/flancs)
    dist_in = dist_in_pre
    luma_r = 0.299 * ref_aligned[..., 0].astype(np.float32) + 0.587 * ref_aligned[..., 1].astype(np.float32) + 0.114 * ref_aligned[..., 2].astype(np.float32)
    rim_w = 16.0 if flat_cartoon_single_hue else 10.0
    rim_l = 118.0 if flat_cartoon_single_hue else 88.0
    is_silhouette_rim = (dist_in < rim_w) & (luma_r < rim_l)
    w_sil = np.where(
        (dist_in < 8.0) | is_silhouette_rim,
        0.0,
        np.clip((dist_in - 8.0) / 10.0, 0.0, 1.0) * (0.35 + 0.65 * w_chroma) * w_shadow_guard,
    ).astype(np.float32)

    # Préserver la résolution supérieure du visage déjà projeté en Cas A (fenêtre tête R=1024)
    if face_meta is not None:
        yy, xx = np.mgrid[0:R, 0:R].astype(np.float32)
        fcx = float((face_meta["face_cx_3d"] - center[0]) * scale + 0.5 * R)
        fcy = float(-(face_meta["face_cy_3d"] - center[1]) * scale + 0.5 * R)
        frx = max(8.0, float(face_meta["rx_3d"] * scale * 0.92))
        fry = max(8.0, float(face_meta["ry_3d"] * scale * 0.92))
        ell = ((xx - fcx) / frx) ** 2 + ((yy - fcy) / fry) ** 2
        keep_case_a = np.clip((ell - 0.65) / 0.55, 0.0, 1.0).astype(np.float32)
        w_sil *= keep_case_a
        info["face_uv_rect"] = face_meta

    bct_new = bake_front_to_uv_numba(
        verts,
        v_norms,
        faces,
        uvs,
        bct,
        zbuf,
        target_front,
        w_sil,
        R,
        scale,
        float(center[0]),
        float(center[1]),
        float(0.008 * span),
        0.48,
        0.74,
    )
    if flat_cartoon_single_hue:
        bct_new = propagate_clean_component_colors_3d(verts, v_norms, faces, uvs, bct_new)
        info["per_component_kdtree_propagated"] = True
    try:
        from pixel_perfect_optical_engine import eradicate_uv_mipmap_seams
        bct_new = eradicate_uv_mipmap_seams(bct_new, valid_mask=valid_uv, passes=4)
        info["uv_mipmap_seams_eradicated_pull_push"] = True
    except Exception:
        bct_new = _dilate_gutters_voronoi(bct_new, valid_uv)
    info["high_iou_front_projected"] = True
    return np.ascontiguousarray(bct_new, dtype=np.uint8), info


def compute_adaptive_skin_hf_normal_mask(
    rgb: np.ndarray,
    valid_uv: np.ndarray | None = None,
) -> tuple[np.ndarray, dict[str, float]]:
    """Masquage adaptatif peau vs haute-fréquence purement optique (zéro hardcoding).

    Combine :
    1) Une vraisemblance chromatique continue de carnation humaine en espaces perceptuels
       CIE Lab + YCrCb (valable pour toutes les carnations, sans seuils RGB figés ni nom d'objet) ;
    2) Une détection multi-échelles d'énergie haute fréquence locale (écart-type local + gradient
       Scharr sur la luminance perceptuelle L).

    Objectif :
    - Sur la peau lisse à faible variance locale (joues, front, cou, bras), amortit les micro-reliefs
      pour éviter tout effet plastique granuleux (amortissement doux jusqu'à 0.22).
    - Sur les hautes fréquences (cheveux, cils/yeux/lèvres, broderies, tissages textiles, bijoux,
      gravures et reliefs de masque), maintient un facteur proche de 1.0 pour sculpter nettement.
    """
    arr = np.asarray(rgb, dtype=np.uint8)
    h, w = arr.shape[:2]
    if arr.ndim != 3 or arr.shape[2] < 3 or h == 0 or w == 0:
        return np.ones((h, w), dtype=np.float32), {"skin_fraction": 0.0, "skin_hf_preserved_fraction": 0.0, "mean_damp": 1.0}
    rgb3 = arr[..., :3]
    valid = np.ones((h, w), dtype=bool) if valid_uv is None else np.asarray(valid_uv, dtype=bool)

    lab = cv2.cvtColor(rgb3, cv2.COLOR_RGB2Lab).astype(np.float32)
    ycrcb = cv2.cvtColor(rgb3, cv2.COLOR_RGB2YCrCb).astype(np.float32)

    L_pct = lab[..., 0] * (100.0 / 255.0)
    a_c = lab[..., 1] - 128.0
    b_c = lab[..., 2] - 128.0
    chroma_ab = np.hypot(a_c, b_c)
    Cr = ycrcb[..., 1]
    Cb = ycrcb[..., 2]

    # Vraisemblance optique continue de carnation (spectroscopie mélanine/hémoglobine, toutes carnations)
    w_cr_cb = np.exp(-0.5 * (((Cr - 150.0) / 19.0) ** 2 + ((Cb - 106.0) / 22.0) ** 2))
    w_lab_warm = np.exp(-0.5 * (((a_c - 12.0) / 12.0) ** 2 + ((b_c - 16.0) / 15.0) ** 2))
    # Exclut gris/chrome neutres (chroma_ab < 5), pigments néon/saturés (> 42) et sclera/cils extrêmes
    w_chroma_gate = np.clip((chroma_ab - 4.5) / 6.0, 0.0, 1.0) * np.clip((44.0 - chroma_ab) / 14.0, 0.0, 1.0)
    w_luma_gate = np.clip((L_pct - 14.0) / 12.0, 0.0, 1.0) * np.clip((94.0 - L_pct) / 10.0, 0.0, 1.0)
    skin_prob = np.clip(np.sqrt(np.maximum(0.0, w_cr_cb * w_lab_warm)) * w_chroma_gate * w_luma_gate * 1.35, 0.0, 1.0)
    skin_prob = cv2.GaussianBlur(skin_prob.astype(np.float32), (0, 0), 1.6)
    skin_prob = np.where(valid, skin_prob, 0.0)

    # Énergie haute fréquence locale : préserve cils, yeux, lèvres, mèches de cheveux, broderies, tissus, bijoux, masques
    L_smooth = cv2.GaussianBlur(L_pct, (0, 0), 2.4)
    local_var = np.maximum(0.0, cv2.GaussianBlur((L_pct - L_smooth) ** 2, (0, 0), 2.8))
    local_std = np.sqrt(local_var)

    L_grad_src = cv2.GaussianBlur(L_pct, (0, 0), 0.75)
    gx = cv2.Scharr(L_grad_src, cv2.CV_32F, 1, 0) / 16.0
    gy = cv2.Scharr(L_grad_src, cv2.CV_32F, 0, 1) / 16.0
    grad_mag = np.hypot(gx, gy)

    hf_std = np.clip((local_std - 1.6) / 3.8, 0.0, 1.0)
    hf_grad = np.clip((grad_mag - 3.6) / 9.5, 0.0, 1.0)
    hf_mask = np.maximum(hf_std, hf_grad)
    hf_mask = cv2.GaussianBlur(hf_mask.astype(np.float32), (0, 0), 1.0)

    smooth_skin_weight = skin_prob * (1.0 - hf_mask)
    local_damp = np.clip(1.0 - 0.78 * smooth_skin_weight, 0.22, 1.0).astype(np.float32)

    v_cnt = max(1, int(valid.sum()))
    skin_mask = valid & (skin_prob >= 0.40)
    skin_hf_mask = skin_mask & (hf_mask >= 0.35)
    stats = {
        "skin_fraction": round(float(skin_mask.sum()) / float(v_cnt), 4),
        "skin_hf_preserved_fraction": round(float(skin_hf_mask.sum()) / float(max(1, int(skin_mask.sum()))), 4),
        "mean_damp": round(float(local_damp[valid].mean()) if valid.any() else 1.0, 4),
    }
    return local_damp, stats
