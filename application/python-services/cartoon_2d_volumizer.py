#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cartoon_2d_volumizer.py — Volumisation 2D-Cartoon -> 3D générale (sans hardcoding).

Résout à la source les causes physiques d'échec de reconstruction 3D (TRELLIS.2 /
o_voxel Dual-Contouring) sur les dessins animés 2D, anime cel-shading, manga et BD :
1. `detecter_aplat_cartoon_2d` : détection déterministe (filtrage bilatéral anti-JPEG,
   bimodalité gradient plat / traits d'encre, compacité chromatique).
2. `supprimer_contours_encre_2d` : détection morphologique (bordure externe + traits
   internes fins `<= 9 px` préservant truffes, pupilles et grandes zones sombres) et
   inpainting chromatique Voronoï empêchant la prémultiplication sur fond noir de
   ronger la silhouette ou de détacher les membres/ailerons.
3. `gonfler_ombrage_lumo_3d` : inflation elliptique multi-échelle de type Disney *Lumo*
   / Screened Poisson ($h = \\sqrt{\\max(0, 2 R d_{\\text{eff}} - d_{\\text{eff}}^2)}$),
   sillons doux le long des plis internes, normales 3D unitaires et éclairage studio
   3-points linéaire préservant strictement teinte/saturation avec plancher diffus >= 0.58.
4. `reparer_texels_noirs_hors_grille_glb` : réparation Voronoï des texels quasi-noirs
   (`max(R,G,B) <= 10`) hors voxels dans `baseColorTexture`, contrôle d'orientation
   globale des normales, `doubleSided = True` sur coque fine et plafonnement de
   `occlusionTexture.strength <= 0.35` en style cartoon.
"""
from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image


def _to_rgba_uint8(img_or_arr: Image.Image | np.ndarray) -> np.ndarray:
    """Convertit une image PIL ou un tableau NumPy (RGB/RGBA, uint8/float) en RGBA uint8."""
    if isinstance(img_or_arr, Image.Image):
        arr = np.asarray(img_or_arr.convert("RGBA"), dtype=np.uint8)
        return arr.copy()

    raw = np.asarray(img_or_arr)
    if raw.ndim == 2:
        raw = np.stack([raw, raw, raw], axis=-1)
    if np.issubdtype(raw.dtype, np.floating):
        scale = 255.0 if float(np.nanmax(raw)) <= 1.05 else 1.0
        arr_u8 = np.clip(np.round(np.nan_to_num(raw) * scale), 0, 255).astype(np.uint8)
    else:
        arr_u8 = np.clip(raw, 0, 255).astype(np.uint8)

    if arr_u8.shape[2] == 4:
        return arr_u8.copy()

    # Image RGB sans canal alpha : détourage par floodfill depuis la bordure
    rgb = arr_u8[..., :3]
    h, w = rgb.shape[:2]
    border_px = np.concatenate(
        [rgb[0, :], rgb[-1, :], rgb[:, 0], rgb[:, -1]], axis=0
    ).astype(np.float32)
    bg_med = np.median(border_px, axis=0)
    dist_bg = np.linalg.norm(rgb.astype(np.float32) - bg_med[None, None, :], axis=2)
    bg_cand = (dist_bg < 22.0).astype(np.uint8)
    n_cc, lbl = cv2.connectedComponents(bg_cand, connectivity=8)
    border_lbls = set(
        np.unique(np.concatenate([lbl[0, :], lbl[-1, :], lbl[:, 0], lbl[:, -1]]))
    ) - {0}
    is_bg = np.isin(lbl, list(border_lbls))
    alpha = np.where(is_bg, 0, 255).astype(np.uint8)
    rgba = np.empty((h, w, 4), dtype=np.uint8)
    rgba[..., :3] = rgb
    rgba[..., 3] = alpha
    return rgba


def _srgb_to_linear(srgb_01: np.ndarray) -> np.ndarray:
    x = np.clip(np.asarray(srgb_01, dtype=np.float32), 0.0, 1.0)
    return np.where(
        x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4
    ).astype(np.float32)


def _linear_to_srgb(lin_01: np.ndarray) -> np.ndarray:
    x = np.clip(np.asarray(lin_01, dtype=np.float32), 0.0, 1.0)
    return np.where(
        x <= 0.0031308,
        x * 12.92,
        1.055 * (np.maximum(x, 1e-8) ** (1.0 / 2.4)) - 0.055,
    ).astype(np.float32)


def _voronoi_fill_rgb(rgb_u8: np.ndarray, valid_mask: np.ndarray) -> np.ndarray:
    """Remplit tout pixel hors `valid_mask` par le texel valide le plus proche (Voronoï L2)."""
    if not valid_mask.any() or valid_mask.all():
        return rgb_u8.copy()
    inv = (~valid_mask).astype(np.uint8)
    _, labels = cv2.distanceTransformWithLabels(
        inv, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
    )
    valid_flat = np.flatnonzero(valid_mask.ravel())
    lut = np.zeros(int(labels.max()) + 1, dtype=np.int64)
    lut[labels.ravel()[valid_flat]] = valid_flat
    nn_idx = lut[labels.ravel()]
    return rgb_u8.reshape(-1, 3)[nn_idx].reshape(rgb_u8.shape).copy()


def _voronoi_fill_scalar(field: np.ndarray, valid_mask: np.ndarray) -> np.ndarray:
    """Propage un champ scalaire 2D par Voronoï L2 depuis `valid_mask`."""
    if not valid_mask.any() or valid_mask.all():
        return field.copy()
    inv = (~valid_mask).astype(np.uint8)
    _, labels = cv2.distanceTransformWithLabels(
        inv, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
    )
    valid_flat = np.flatnonzero(valid_mask.ravel())
    lut = np.zeros(int(labels.max()) + 1, dtype=np.int64)
    lut[labels.ravel()[valid_flat]] = valid_flat
    nn_idx = lut[labels.ravel()]
    return field.ravel()[nn_idx].reshape(field.shape).copy()


def _compute_luma(rgb_u8: np.ndarray) -> np.ndarray:
    rgb_f = rgb_u8.astype(np.float32)
    return (0.299 * rgb_f[..., 0] + 0.587 * rgb_f[..., 1] + 0.114 * rgb_f[..., 2]).astype(
        np.float32
    )


def _gradient_mag(luma: np.ndarray) -> np.ndarray:
    gx = np.zeros_like(luma, dtype=np.float32)
    gy = np.zeros_like(luma, dtype=np.float32)
    gx[:, 1:-1] = (luma[:, 2:] - luma[:, :-2]) * 2.0
    gy[1:-1, :] = (luma[2:, :] - luma[:-2, :]) * 2.0
    return np.hypot(gx, gy)


def detecter_aplat_cartoon_2d(rgba_arr: np.ndarray | Image.Image) -> dict[str, Any]:
    """Détecte de façon déterministe si une découpe RGBA est un dessin 2D plat à contours d'encre.

    Combine :
    - filtrage bilatéral anti-bruit JPEG ;
    - bimodalité entre vastes plages d'aplat (`gmag_filt < 5.0`) et traits d'encre nets ;
    - compacité chromatique sur palette quantifiée (top 8 bins 16-niveaux) ;
    - détection morphologique black-hat de traits d'encre fins sombres.
    """
    rgba = _to_rgba_uint8(rgba_arr)
    alpha = rgba[..., 3]
    has_alpha = bool(int(alpha.min()) < 245)
    fg = (alpha > 128) if has_alpha else (rgba[..., :3].min(axis=2) < 248)
    fg_pixels = int(fg.sum())
    if fg_pixels < 64:
        return {
            "is_cartoon_2d": False,
            "confidence": 0.0,
            "flat_fraction": 0.0,
            "ink_fraction": 0.0,
            "top8_color_fraction": 0.0,
            "grad_p50": 0.0,
            "grad_p90_raw": 0.0,
            "grad_p95_raw": 0.0,
            "fg_pixels": fg_pixels,
            "has_alpha": has_alpha,
            "reason": "insufficient_foreground",
        }

    interieur = cv2.erode(fg.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    if int(interieur.sum()) < 32:
        interieur = fg

    rgb_u8 = rgba[..., :3]
    luma_raw = _compute_luma(rgb_u8)
    gmag_raw = _gradient_mag(luma_raw)[interieur]
    p90_raw = float(np.percentile(gmag_raw, 90))
    p95_raw = float(np.percentile(gmag_raw, 95))

    if p95_raw < 12.0:
        return {
            "is_cartoon_2d": False,
            "confidence": 0.0,
            "flat_fraction": 1.0,
            "ink_fraction": 0.0,
            "top8_color_fraction": 1.0,
            "grad_p50": 0.0,
            "grad_p90_raw": round(p90_raw, 3),
            "grad_p95_raw": round(p95_raw, 3),
            "fg_pixels": fg_pixels,
            "has_alpha": has_alpha,
            "reason": "uniform_featureless_mask",
        }

    rgb_filt = cv2.bilateralFilter(rgb_u8, d=5, sigmaColor=22, sigmaSpace=18)
    luma_filt = _compute_luma(rgb_filt)
    gmag_filt = _gradient_mag(luma_filt)[interieur]
    flat_frac = float((gmag_filt < 5.0).mean())
    p50_filt = float(np.percentile(gmag_filt, 50))

    quant = (rgb_filt[interieur] // 16).astype(np.int32)
    codes = quant[:, 0] * 256 + quant[:, 1] * 16 + quant[:, 2]
    _, counts = np.unique(codes, return_counts=True)
    top8_frac = float(np.sort(counts)[-8:].sum()) / float(max(1, len(codes)))

    # Taux de traits d'encre internes / périphériques (black-hat sur luminance étendue)
    luma_ext = _voronoi_fill_scalar(luma_raw, fg)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    closed = cv2.morphologyEx(luma_ext, cv2.MORPH_CLOSE, kernel)
    bh = closed - luma_raw
    ink_mask = fg & (bh >= 25.0) & (luma_raw < 120.0)
    ink_frac = float(ink_mask[fg].mean())

    bimodal = flat_frac >= 0.48 and p50_filt < 5.8 and (p90_raw >= 16.0 or p95_raw >= 24.0)
    compact_cel = top8_frac >= 0.72 and flat_frac >= 0.45 and p50_filt < 6.0 and p95_raw >= 16.0
    ink_cel = flat_frac >= 0.45 and p50_filt < 6.5 and ink_frac >= 0.008 and p95_raw >= 20.0
    is_cartoon = bool(bimodal or compact_cel or ink_cel)

    conf_flat = np.clip((flat_frac - 0.40) / 0.45, 0.0, 1.0)
    conf_p50 = np.clip((7.0 - p50_filt) / 6.0, 0.0, 1.0)
    conf_comp = np.clip((top8_frac - 0.35) / 0.50, 0.0, 1.0)
    confidence = float(np.clip(0.45 * conf_flat + 0.30 * conf_p50 + 0.25 * conf_comp, 0.0, 1.0))

    reasons = []
    if bimodal:
        reasons.append("bimodal_flat_ink")
    if compact_cel:
        reasons.append("chromatic_compact_cel")
    if ink_cel:
        reasons.append("morphological_ink_strokes")
    if not reasons:
        reasons.append("continuous_3d_or_natural_shading")

    return {
        "is_cartoon_2d": is_cartoon,
        "confidence": round(confidence, 4),
        "flat_fraction": round(flat_frac, 4),
        "ink_fraction": round(ink_frac, 4),
        "top8_color_fraction": round(top8_frac, 4),
        "grad_p50": round(p50_filt, 3),
        "grad_p90_raw": round(p90_raw, 3),
        "grad_p95_raw": round(p95_raw, 3),
        "fg_pixels": fg_pixels,
        "has_alpha": has_alpha,
        "reason": "+".join(reasons),
    }


def supprimer_contours_encre_2d(
    rgba_arr: np.ndarray | Image.Image,
) -> tuple[np.ndarray, np.ndarray]:
    """Supprime les contours d'encre externes et traits noirs fins internes par Voronoï.

    - Identifie la bordure sombre externe (`dist_alpha <= 6 px` à faible luminance).
    - Identifie les traits noirs fins internes (largeur `<= 9 px`, plus sombres d'au moins
      `28` niveaux que les plages colorées adjacentes ou contraste relatif fort sur corps sombre),
      tout en préservant les grandes zones sombres légitimes (truffe, bouche) et les taches
      compactes isolées (pupilles, narines).
    - Remplace la couleur de ces traits par inpainting chromatique Voronoï depuis les plages
      adjacentes pour empêcher l'érosion sur fond noir et les coupures topologiques.

    Retourne `(albedo_sans_encre_rgba, masque_creux_internes)` où `masque_creux_internes`
    est un masque booléen `(H, W)` localisant les plis internes légitimes à creuser en relief.
    """
    rgba = _to_rgba_uint8(rgba_arr)
    alpha = rgba[..., 3]
    fg_any = alpha > 0
    fg_core = alpha > 128
    if int(fg_core.sum()) < 32:
        fg_core = fg_any
    if not fg_core.any():
        return rgba, np.zeros(rgba.shape[:2], dtype=bool)

    rgb = rgba[..., :3].copy()
    luma = _compute_luma(rgb)
    dist_alpha = cv2.distanceTransform(fg_core.astype(np.uint8), cv2.DIST_L2, 5)

    # 1. Détection morphologique black-hat des traits sombres internes fins (<= 9 px)
    luma_ext = _voronoi_fill_scalar(luma, fg_core)
    k_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    closed_luma = cv2.morphologyEx(luma_ext, cv2.MORPH_CLOSE, k_close)
    bh = closed_luma - luma

    sat_rgb = rgb.max(axis=2).astype(np.float32) - rgb.min(axis=2).astype(np.float32)
    is_ink_hue = (
        (luma < 62.0)
        | ((luma < 88.0) & (sat_rgb <= 38.0))
        | ((luma < 116.0) & (sat_rgb <= 68.0) & (luma <= 0.68 * np.maximum(closed_luma, 1.0)))
    )

    cand_internal = fg_core & is_ink_hue & (
        (bh >= 26.0)
        | ((bh >= 14.0) & (bh / np.maximum(closed_luma, 30.0) >= 0.20) & (luma < 78.0))
    )

    # Garder uniquement les traits fins (demi-largeur <= 5.2 px => largeur <= 10.4 px)
    d_cand = cv2.distanceTransform(cand_internal.astype(np.uint8), cv2.DIST_L2, 5)
    thin_cand = cand_internal & (d_cand <= 5.2)

    # Exclure les taches sombres compactes légitimes (pupilles, narines, grains de beauté)
    internal_ink = np.zeros_like(thin_cand, dtype=bool)
    n_cc, c_lbl, stats, _ = cv2.connectedComponentsWithStats(
        thin_cand.astype(np.uint8), connectivity=8
    )
    for cid in range(1, n_cc):
        area = int(stats[cid, cv2.CC_STAT_AREA])
        if area < 4:
            continue
        x, y, bw, bh_box = (
            int(stats[cid, cv2.CC_STAT_LEFT]),
            int(stats[cid, cv2.CC_STAT_TOP]),
            int(stats[cid, cv2.CC_STAT_WIDTH]),
            int(stats[cid, cv2.CC_STAT_HEIGHT]),
        )
        sub = (c_lbl[y : y + bh_box, x : x + bw] == cid).astype(np.uint8)
        d_sub = d_cand[y : y + bh_box, x : x + bw][sub > 0]
        max_r = float(d_sub.max()) if d_sub.size else 1.0
        cnts, _ = cv2.findContours(sub, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        perim = sum(cv2.arcLength(c, True) for c in cnts)
        iso = (perim * perim) / max(4.0 * np.pi * float(area), 1.0)
        touches_outer = float(dist_alpha[y : y + bh_box, x : x + bw][sub > 0].min()) <= 6.0

        # Tache ronde/compacte interne (pupille, narine) -> préserver !
        is_compact_feature = (
            not touches_outer
            and iso < 2.2
            and max(bw, bh_box) <= 3.0 * max(1.5, 2.0 * max_r)
        )
        if not is_compact_feature:
            internal_ink[y : y + bh_box, x : x + bw] |= sub > 0

    # Nettoyer le léger halo anti-aliasé (1-2 px) et combler les pointillés contigus aux traits internes
    if internal_ink.any():
        k5 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        dil_int = cv2.dilate(internal_ink.astype(np.uint8), k5) > 0
        fringe = (
            dil_int
            & fg_core
            & (bh >= 8.0)
            & (luma < 138.0)
            & (sat_rgb <= 75.0)
            & (luma <= 0.80 * np.maximum(closed_luma, 1.0))
        )
        internal_ink |= fringe

    # 2. Détection de la bordure externe sombre (dist_alpha <= 6 px) + halo de découpe semi-transparent
    cutout_halo = np.zeros_like(fg_core, dtype=bool)
    inner_body = fg_core & (dist_alpha > 6.0)
    if inner_body.any():
        inner_rgb_ref = _voronoi_fill_rgb(rgb, inner_body).astype(np.float32)
        rgb_f_c = rgb.astype(np.float32)
        c_delta = np.abs(rgb_f_c - inner_rgb_ref).max(axis=2)
        rim_zone = fg_core & (dist_alpha <= 5.5)
        halo_seed = rim_zone & (alpha < 252) & (c_delta > 28.0) & (sat_rgb > 18.0)
        if halo_seed.any():
            dil_h = cv2.dilate(halo_seed.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
            inner_sat = inner_rgb_ref.max(axis=2) - inner_rgb_ref.min(axis=2)
            cutout_halo = halo_seed | (
                dil_h & rim_zone & (alpha < 254) & (c_delta > 32.0) & (sat_rgb > inner_sat + 18.0)
            )

    outer_ink = (
        (fg_core & (dist_alpha <= 3.5) & (luma < 56.0))
        | (fg_core & (dist_alpha <= 6.0) & (luma < 52.0) & (sat_rgb < 36.0))
        | (fg_core & (dist_alpha <= 5.0) & (bh >= 14.0) & (luma < 125.0) & (sat_rgb < 65.0))
        | cutout_halo
    )

    ink_total = outer_ink | internal_ink

    # 3. Garde par composante connexe : ne jamais effacer la totalité d'une pièce fine/sombre
    n_fg, fg_lbl, fg_stats, _ = cv2.connectedComponentsWithStats(
        fg_core.astype(np.uint8), connectivity=8
    )
    for fid in range(1, n_fg):
        f_area = int(fg_stats[fid, cv2.CC_STAT_AREA])
        if f_area == 0:
            continue
        x, y, bw, bh_box = (
            int(fg_stats[fid, cv2.CC_STAT_LEFT]),
            int(fg_stats[fid, cv2.CC_STAT_TOP]),
            int(fg_stats[fid, cv2.CC_STAT_WIDTH]),
            int(fg_stats[fid, cv2.CC_STAT_HEIGHT]),
        )
        comp_m = fg_lbl[y : y + bh_box, x : x + bw] == fid
        ink_sub = ink_total[y : y + bh_box, x : x + bw]
        if float(ink_sub[comp_m].mean()) > 0.72:
            comp_luma = luma[y : y + bh_box, x : x + bw][comp_m]
            keep_thresh = float(np.percentile(comp_luma, 70)) - 2.0
            keep_bright = comp_m & (luma[y : y + bh_box, x : x + bw] >= keep_thresh)
            ink_sub[keep_bright] = False
            internal_ink[y : y + bh_box, x : x + bw][keep_bright] = False

    # 4. Inpainting chromatique par composante connexe (évite tout saignement entre membres proches)
    rgb_out = rgb.copy()
    valid_global = fg_core & (~ink_total)
    if not valid_global.any():
        valid_global = fg_core

    if n_fg <= 2:
        filled = _voronoi_fill_rgb(rgb, valid_global)
        replace_mask = ink_total | ((~fg_core) & fg_any)
        rgb_out[replace_mask] = filled[replace_mask]
    else:
        # Remplissage par composante quand plusieurs parties existent
        filled_global = _voronoi_fill_rgb(rgb, valid_global)
        rgb_out = filled_global.copy()
        for fid in range(1, n_fg):
            x, y, bw, bh_box = (
                int(fg_stats[fid, cv2.CC_STAT_LEFT]),
                int(fg_stats[fid, cv2.CC_STAT_TOP]),
                int(fg_stats[fid, cv2.CC_STAT_WIDTH]),
                int(fg_stats[fid, cv2.CC_STAT_HEIGHT]),
            )
            pad = 6
            x0, y0 = max(0, x - pad), max(0, y - pad)
            x1, y1 = min(rgb.shape[1], x + bw + pad), min(rgb.shape[0], y + bh_box + pad)
            sub_comp = fg_lbl[y0:y1, x0:x1] == fid
            sub_valid = sub_comp & (~ink_total[y0:y1, x0:x1])
            if sub_valid.any():
                sub_filled = _voronoi_fill_rgb(rgb[y0:y1, x0:x1], sub_valid)
                sub_rep = sub_comp & ink_total[y0:y1, x0:x1]
                rgb_out[y0:y1, x0:x1][sub_rep] = sub_filled[sub_rep]
        # Garder les zones non-encre strictement intactes
        rgb_out[valid_global] = rgb[valid_global]

    # Lissage doux strictement sur la zone d'encre interne remplie pour éviter une arête dure
    if internal_ink.any():
        blur_soft = cv2.GaussianBlur(rgb_out, (3, 3), 0.75)
        rgb_out[internal_ink] = blur_soft[internal_ink]

    # Mettre à zéro RGB dans le fond totalement transparent
    rgb_out[~fg_any] = 0

    out_rgba = rgba.copy()
    out_rgba[..., :3] = rgb_out
    # `masque_creux_internes` exclut les pixels du contour externe et garde les vrais plis internes
    masque_creux_internes = (internal_ink & (dist_alpha > 4.0)).astype(bool)
    return out_rgba, masque_creux_internes


def _normalized_gaussian_in_domain(
    field: np.ndarray, domain_f: np.ndarray, sigma: float
) -> np.ndarray:
    """Convolution gaussienne normalisée strictement à l'intérieur du domaine `domain_f`."""
    if sigma <= 0.2:
        return field
    num = cv2.GaussianBlur(field * domain_f, (0, 0), float(sigma))
    den = cv2.GaussianBlur(domain_f, (0, 0), float(sigma))
    return np.where(domain_f > 0.5, num / np.maximum(den, 1e-5), 0.0).astype(np.float32)


def _screened_poisson_fft(field: np.ndarray, ell: float) -> np.ndarray:
    """Résout exactement $(I - \\ell^2 \\Delta) u = f$ en domaine fréquentiel FFT 2D."""
    h, w = field.shape
    if h < 4 or w < 4 or ell <= 0.1:
        return field
    fy = np.fft.fftfreq(h).astype(np.float32)[:, None] * (2.0 * np.pi)
    fx = np.fft.rfftfreq(w).astype(np.float32)[None, :] * (2.0 * np.pi)
    k2 = fx * fx + fy * fy
    denom = 1.0 + (float(ell) ** 2) * k2
    spec = np.fft.rfft2(field.astype(np.float32))
    return np.fft.irfft2(spec / denom, s=(h, w)).astype(np.float32)


def _compute_lumo_height_and_normals(
    omega: np.ndarray,
    masque_creux: np.ndarray,
    *,
    intensite_relief: float = 0.42,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Calcule la distance d(x,y), la hauteur Lumo h(x,y) et les normales 3D unitaires (nx, ny, nz)."""
    h_im, w_im = omega.shape
    omega_f = omega.astype(np.float32)
    dist = cv2.distanceTransform(omega.astype(np.uint8), cv2.DIST_L2, 5).astype(np.float32)

    # Reconstruction d'épaisseur locale R(x,y) via les crêtes médianes de d(x,y)
    k_ridge = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    d_dil = cv2.dilate(dist, k_ridge)
    ridges = omega & (dist >= 0.94 * d_dil) & (dist >= 1.5)
    if not ridges.any():
        ridges = omega
    r_vor = _voronoi_fill_scalar(dist, ridges)
    min_dim = float(min(h_im, w_im))
    r_s1 = _normalized_gaussian_in_domain(r_vor, omega_f, max(5.0, 0.025 * min_dim))
    r_s2 = _normalized_gaussian_in_domain(r_vor, omega_f, max(16.0, 0.085 * min_dim))
    r_local = np.maximum(dist, 0.45 * r_s1 + 0.55 * r_s2) * omega_f

    # Sillon doux le long des plis internes sans jamais scinder le volume à 0
    if masque_creux.any():
        d_int = cv2.distanceTransform((~masque_creux).astype(np.uint8), cv2.DIST_L2, 5).astype(
            np.float32
        )
        d_eff = np.minimum(dist, 0.56 * dist + 0.44 * d_int)
    else:
        d_eff = dist

    h_raw = np.sqrt(np.maximum(0.0, 2.0 * r_local * d_eff - d_eff * d_eff)) * omega_f

    # Préserver la pente sphérique près du bord et lisser largement (>= 0.08 * min_dim) pour supprimer toute crête médiane polygonale
    h_sp = _screened_poisson_fft(h_raw, ell=max(2.4, 0.008 * min_dim)) * omega_f
    h_edge = _normalized_gaussian_in_domain(h_raw, omega_f, max(2.8, 0.012 * min_dim))
    h_core_med = _normalized_gaussian_in_domain(h_raw, omega_f, max(10.0, 0.045 * min_dim))
    h_core_wide = _normalized_gaussian_in_domain(h_raw, omega_f, max(20.0, 0.090 * min_dim))
    w_thick = np.clip((r_local - 10.0) / 28.0, 0.0, 1.0)
    h_core = (1.0 - w_thick) * h_core_med + w_thick * (0.25 * h_core_med + 0.75 * h_core_wide)

    # Transition douce : bordure (0..22 % du rayon local) suit h_edge/h_sp, coeur lisse h_core
    core_blend = np.clip((dist / np.maximum(r_local, 2.0) - 0.12) / 0.44, 0.0, 1.0) * np.clip(
        (r_local - 4.0) / 8.0, 0.0, 1.0
    )
    h_smooth = ((1.0 - core_blend) * (0.55 * h_edge + 0.45 * h_sp) + core_blend * h_core) * omega_f

    dy_h, dx_h = np.gradient(h_smooth)
    slope_gain = float(np.clip(1.05 + 0.65 * float(intensite_relief), 0.25, 2.6))
    nx = -dx_h * slope_gain
    ny = dy_h * slope_gain  # dy_img > 0 en haut du dôme => +Y_3d (haut)
    nz = np.ones_like(h_smooth, dtype=np.float32)
    n_len = np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    nx /= n_len
    ny /= n_len
    nz /= n_len
    return dist, h_smooth, nx, ny, nz


def gonfler_ombrage_lumo_3d(
    rgba_arr: np.ndarray | Image.Image, *, intensite_relief: float = 0.42
) -> Image.Image:
    """Transforme un dessin cartoon 2D plat en référence volumisée de type Disney *Lumo*.

    Étapes :
    1. Suppression préalable des contours d'encre externes et internes (`supprimer_contours_encre_2d`)
       pour obtenir un albédo continu et le masque des plis internes `masque_creux_internes`.
    2. Calcul de la distance euclidienne $d(x,y)$ au bord $\\partial\\Omega$, reconstruction de
       l'épaisseur locale lissée $R(x,y)$ à partir des crêtes médianes, et creusement doux
       $d_{\\text{eff}}(x,y)$ le long des plis internes.
    3. Profil de hauteur pseudo-sphérique/cylindrique lisse
       $h(x,y) = \\sqrt{\\max(0, 2 R d_{\\text{eff}} - d_{\\text{eff}}^2)}$ régularisé par
       Screened Poisson + lissage coeur adaptatif à $R(x,y)$ préservant la pente de bordure,
       puis normales unitaires $\\mathbf{N}(x,y) = \\text{normalize}(-\\partial_x h, +\\partial_y h, 1)$.
    4. Éclairage studio 3-points doux (Key + Fill hémisphérique + Rim subtil + AO aux plis)
       en espace linéaire avec préservation stricte de la teinte/saturation et plancher
       diffus `>= 0.58`, puis adoucissement des 2 px externes de l'alpha avec couleur étendue.
    """
    albedo_rgba, masque_creux = supprimer_contours_encre_2d(rgba_arr)
    h_im, w_im = albedo_rgba.shape[:2]
    alpha_orig = albedo_rgba[..., 3]
    omega = alpha_orig > 127
    if int(omega.sum()) < 32:
        omega = alpha_orig > 0
    if not omega.any():
        return Image.fromarray(albedo_rgba, mode="RGBA")

    min_dim = float(min(h_im, w_im))
    dist, _, nx, ny, nz = _compute_lumo_height_and_normals(
        omega, masque_creux, intensite_relief=intensite_relief
    )

    # Éclairage studio 3-points doux en espace linéaire RGB (teinte & saturation strictes)
    alpha_rel = float(np.clip(float(intensite_relief) / 0.42, 0.0, 1.4))
    l_key = np.array([-0.62, 0.54, 0.57], dtype=np.float32)
    l_key /= float(np.linalg.norm(l_key))
    l_fill = np.array([0.58, -0.20, 0.79], dtype=np.float32)
    l_fill /= float(np.linalg.norm(l_fill))

    ndotl_key = nx * l_key[0] + ny * l_key[1] + nz * l_key[2]
    ndotl_fill = nx * l_fill[0] + ny * l_fill[1] + nz * l_fill[2]

    wrap_key = np.power(np.clip(0.65 * ndotl_key + 0.35, 0.0, 1.0), 1.65)
    wrap_fill = np.clip(0.5 * ndotl_fill + 0.5, 0.0, 1.0)
    hemi_up = np.clip(0.5 * ny + 0.5, 0.0, 1.0)

    # Plancher diffus >= 0.58 garanti en linéaire, contraste 3D net jusqu'à ~1.20
    diffuse_field = 0.58 + 0.62 * (0.78 * wrap_key + 0.12 * wrap_fill + 0.10 * hemi_up)

    # Occlusion ambiante douce aux plis internes
    if masque_creux.any():
        ao_crease = cv2.GaussianBlur(
            masque_creux.astype(np.float32), (0, 0), max(2.2, 0.005 * min_dim)
        )
        ao_factor = np.maximum(0.74, 1.0 - 0.28 * ao_crease)
    else:
        ao_factor = np.ones_like(diffuse_field, dtype=np.float32)

    diffuse_shaded = np.maximum(
        0.58, (1.0 - alpha_rel) * 1.0 + alpha_rel * (diffuse_field * ao_factor)
    )

    # Rim rasant subtil (préservant strictement le ratio chromatique linéaire)
    rim = np.power(np.clip(1.0 - nz, 0.0, 1.0), 1.8) * np.clip(0.45 + 0.55 * ny, 0.0, 1.0)
    shading_total = np.where(
        omega, np.maximum(0.58, diffuse_shaded + 0.16 * alpha_rel * rim), 1.0
    ).astype(np.float32)

    rgb_01 = albedo_rgba[..., :3].astype(np.float32) / 255.0
    lin = _srgb_to_linear(rgb_01)
    lin_shaded = np.clip(lin * shading_total[..., None], 0.0, 1.0)
    srgb_shaded = _linear_to_srgb(lin_shaded)
    rgb_shaded_u8 = np.clip(np.round(srgb_shaded * 255.0), 0, 255).astype(np.uint8)

    # Extension chromatique intérieure sur la bordure externe + adoucissement alpha sur 2 px
    dist_dil3 = cv2.dilate(dist, np.ones((3, 3), np.uint8))
    inner_color_mask = omega & ((dist > 3.5) | ((dist >= 0.92 * dist_dil3) & (dist >= 1.0)))
    if not inner_color_mask.any():
        inner_color_mask = omega
    rgb_extended = _voronoi_fill_rgb(rgb_shaded_u8, inner_color_mask)
    rgb_final = np.where(inner_color_mask[..., None], rgb_shaded_u8, rgb_extended)

    # Alpha doux sur les 2 px externes de la silhouette (évite les dents et bords noirs)
    alpha_f = alpha_orig.astype(np.float32)
    outer_2px = omega & (dist <= 2.0)
    ramp_2px = np.clip(dist / 2.0, 0.0, 1.0) * 255.0
    alpha_soft = np.where(outer_2px, np.minimum(alpha_f, np.maximum(alpha_f * 0.35, ramp_2px)), alpha_f)
    alpha_u8 = np.clip(np.round(alpha_soft), 0, 255).astype(np.uint8)

    rgb_final[alpha_u8 == 0] = 0
    out_rgba = np.empty((h_im, w_im, 4), dtype=np.uint8)
    out_rgba[..., :3] = rgb_final
    out_rgba[..., 3] = alpha_u8
    return Image.fromarray(out_rgba, mode="RGBA")


def construire_shape_image_lumo_3d(
    rgba_arr: np.ndarray | Image.Image, *, intensite_relief: float = 0.62
) -> Image.Image:
    """Construit une référence de géométrie `shape_image` dédiée à DINOv3 / TRELLIS.2 :
    rehausse les pigments très sombres (truffe/bouche/crinière) au-dessus de 0.18 linéaire
    pour éviter qu'ils ne fusionnent avec le fond noir [0,0,0] de `preprocess_image`, et
    applique un ombrage 3D sculpté type argile/vinyle sur le domaine complet."""
    albedo_rgba, masque_creux = supprimer_contours_encre_2d(rgba_arr)
    h_im, w_im = albedo_rgba.shape[:2]
    alpha_orig = albedo_rgba[..., 3]
    omega = alpha_orig > 127
    if int(omega.sum()) < 32:
        omega = alpha_orig > 0
    if not omega.any():
        return Image.fromarray(albedo_rgba, mode="RGBA")

    min_dim = float(min(h_im, w_im))
    dist, _, nx, ny, nz = _compute_lumo_height_and_normals(
        omega, masque_creux, intensite_relief=intensite_relief
    )

    l_key = np.array([-0.62, 0.56, 0.55], dtype=np.float32)
    l_key /= float(np.linalg.norm(l_key))
    l_fill = np.array([0.55, -0.25, 0.79], dtype=np.float32)
    l_fill /= float(np.linalg.norm(l_fill))
    h_vec = l_key + np.array([0.0, 0.0, 1.0], dtype=np.float32)
    h_vec /= float(np.linalg.norm(h_vec))

    ndotl_key = np.clip(nx * l_key[0] + ny * l_key[1] + nz * l_key[2], 0.0, 1.0)
    ndotl_fill = np.clip(nx * l_fill[0] + ny * l_fill[1] + nz * l_fill[2], 0.0, 1.0)
    spec = np.power(np.clip(nx * h_vec[0] + ny * h_vec[1] + nz * h_vec[2], 0.0, 1.0), 18.0) * 0.14
    rim = np.power(np.clip(1.0 - nz, 0.0, 1.0), 2.0) * 0.22

    ao_factor = np.ones((h_im, w_im), dtype=np.float32)
    if masque_creux.any():
        ao_c = cv2.GaussianBlur(masque_creux.astype(np.float32), (0, 0), max(2.2, 0.005 * min_dim))
        ao_factor = np.maximum(0.65, 1.0 - 0.35 * ao_c)

    shading = (0.34 + 0.72 * ndotl_key + 0.18 * ndotl_fill + rim) * ao_factor

    rgb_01 = albedo_rgba[..., :3].astype(np.float32) / 255.0
    lin = _srgb_to_linear(rgb_01)
    # Rehausser les zones très sombres (truffe, bouche, cheveux noirs) pour ne pas fondre dans le fond noir
    lin_lifted = 0.16 + 0.84 * lin
    lin_clay = np.clip(lin_lifted * shading[..., None] + spec[..., None], 0.0, 1.0)
    srgb_out = _linear_to_srgb(lin_clay)
    rgb_u8 = np.clip(np.round(srgb_out * 255.0), 0, 255).astype(np.uint8)

    dist_dil3 = cv2.dilate(dist, np.ones((3, 3), np.uint8))
    inner_color_mask = omega & ((dist > 3.5) | ((dist >= 0.92 * dist_dil3) & (dist >= 1.0)))
    if not inner_color_mask.any():
        inner_color_mask = omega
    rgb_ext = _voronoi_fill_rgb(rgb_u8, inner_color_mask)
    rgb_final = np.where(inner_color_mask[..., None], rgb_u8, rgb_ext)

    alpha_f = alpha_orig.astype(np.float32)
    outer_2px = omega & (dist <= 2.0)
    ramp_2px = np.clip(dist / 2.0, 0.0, 1.0) * 255.0
    alpha_soft = np.where(outer_2px, np.minimum(alpha_f, np.maximum(alpha_f * 0.35, ramp_2px)), alpha_f)
    alpha_u8 = np.clip(np.round(alpha_soft), 0, 255).astype(np.uint8)
    rgb_final[alpha_u8 == 0] = 0

    out = np.empty((h_im, w_im, 4), dtype=np.uint8)
    out[..., :3] = rgb_final
    out[..., 3] = alpha_u8
    return Image.fromarray(out, mode="RGBA")


def _rasterize_tris_to_mask(
    mask_uv: np.ndarray, uv: np.ndarray, idx: np.ndarray, tex_h: int, tex_w: int
) -> None:
    """Rastérise tous les triangles UV sans annulation XOR sur triangles chevauchants."""
    try:
        from numba import njit

        @njit(fastmath=True)
        def _rast_njit(mask, uv_arr, faces, th, tw):
            for f in range(faces.shape[0]):
                i0, i1, i2 = faces[f, 0], faces[f, 1], faces[f, 2]
                x0 = uv_arr[i0, 0] * (tw - 1)
                y0 = uv_arr[i0, 1] * (th - 1)
                x1 = uv_arr[i1, 0] * (tw - 1)
                y1 = uv_arr[i1, 1] * (th - 1)
                x2 = uv_arr[i2, 0] * (tw - 1)
                y2 = uv_arr[i2, 1] * (th - 1)
                xmin = max(0, int(min(x0, x1, x2)))
                xmax = min(tw - 1, int(max(x0, x1, x2)) + 1)
                ymin = max(0, int(min(y0, y1, y2)))
                ymax = min(th - 1, int(max(y0, y1, y2)) + 1)
                denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
                if abs(denom) < 1e-6:
                    mask[min(th - 1, max(0, int(y0 + 0.5))), min(tw - 1, max(0, int(x0 + 0.5)))] = 255
                    mask[min(th - 1, max(0, int(y1 + 0.5))), min(tw - 1, max(0, int(x1 + 0.5)))] = 255
                    mask[min(th - 1, max(0, int(y2 + 0.5))), min(tw - 1, max(0, int(x2 + 0.5)))] = 255
                    continue
                inv_d = 1.0 / denom
                for py in range(ymin, ymax + 1):
                    fy = float(py)
                    for px in range(xmin, xmax + 1):
                        fx = float(px)
                        w0 = ((y1 - y2) * (fx - x2) + (x2 - x1) * (fy - y2)) * inv_d
                        w1 = ((y2 - y0) * (fx - x2) + (x0 - x2) * (fy - y2)) * inv_d
                        w2 = 1.0 - w0 - w1
                        if w0 >= -1e-4 and w1 >= -1e-4 and w2 >= -1e-4:
                            mask[py, px] = 255

        _rast_njit(mask_uv, uv.astype(np.float32), idx.astype(np.int64), tex_h, tex_w)
        return
    except Exception:
        pass

    u_px = np.clip(np.round(uv[:, 0] * (tex_w - 1)).astype(np.int32), 0, tex_w - 1)
    v_px = np.clip(np.round(uv[:, 1] * (tex_h - 1)).astype(np.int32), 0, tex_h - 1)
    pts = np.stack([u_px[idx], v_px[idx]], axis=-1)
    for tri in pts:
        cv2.fillConvexPoly(mask_uv, tri, 255)


def _rasterize_uv_islands_and_pos(
    j: dict[str, Any],
    blob: bytes,
    tex_h: int,
    tex_w: int,
    target_tex_idx: int,
    *,
    return_norms: bool = False,
) -> tuple[np.ndarray, np.ndarray | None] | tuple[np.ndarray, np.ndarray | None, np.ndarray | None]:
    """Rastérise les îlots UV et interpole coordonnées 3D `(X,Y,Z)` et normales `(Nx,Ny,Nz)`."""
    import glb_io

    mask_uv = np.zeros((tex_h, tex_w), dtype=np.uint8)
    pos_uv = np.zeros((tex_h, tex_w, 3), dtype=np.float32)
    nrm_uv = np.zeros((tex_h, tex_w, 3), dtype=np.float32) if return_norms else None
    has_pos = False
    has_nrm = False
    mats = j.get("materials") or []
    matching_mats = set()
    for mi, m in enumerate(mats):
        bct = ((m.get("pbrMetallicRoughness") or {}).get("baseColorTexture") or {}).get("index")
        if bct == target_tex_idx:
            matching_mats.add(mi)
    if not matching_mats:
        matching_mats = set(range(len(mats)))

    rast_pos_njit = None
    rast_pos_nrm_njit = None
    try:
        from numba import njit

        @njit(fastmath=True)
        def _rast_pos_njit(mask, puv, uv_arr, pos_arr, faces, th, tw):
            for f in range(faces.shape[0]):
                i0, i1, i2 = faces[f, 0], faces[f, 1], faces[f, 2]
                x0 = uv_arr[i0, 0] * (tw - 1)
                y0 = uv_arr[i0, 1] * (th - 1)
                x1 = uv_arr[i1, 0] * (tw - 1)
                y1 = uv_arr[i1, 1] * (th - 1)
                x2 = uv_arr[i2, 0] * (tw - 1)
                y2 = uv_arr[i2, 1] * (th - 1)
                p0 = pos_arr[i0]
                p1 = pos_arr[i1]
                p2 = pos_arr[i2]
                xmin = max(0, int(min(x0, x1, x2)))
                xmax = min(tw - 1, int(max(x0, x1, x2)) + 1)
                ymin = max(0, int(min(y0, y1, y2)))
                ymax = min(th - 1, int(max(y0, y1, y2)) + 1)
                denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
                if abs(denom) < 1e-6:
                    for vx, vy, vp in ((x0, y0, p0), (x1, y1, p1), (x2, y2, p2)):
                        ix = min(tw - 1, max(0, int(vx + 0.5)))
                        iy = min(th - 1, max(0, int(vy + 0.5)))
                        mask[iy, ix] = 255
                        puv[iy, ix, 0] = vp[0]
                        puv[iy, ix, 1] = vp[1]
                        puv[iy, ix, 2] = vp[2]
                    continue
                inv_d = 1.0 / denom
                for py in range(ymin, ymax + 1):
                    fy = float(py)
                    for px in range(xmin, xmax + 1):
                        fx = float(px)
                        w0 = ((y1 - y2) * (fx - x2) + (x2 - x1) * (fy - y2)) * inv_d
                        w1 = ((y2 - y0) * (fx - x2) + (x0 - x2) * (fy - y2)) * inv_d
                        w2 = 1.0 - w0 - w1
                        if w0 >= -1e-4 and w1 >= -1e-4 and w2 >= -1e-4:
                            cw0 = max(0.0, w0)
                            cw1 = max(0.0, w1)
                            cw2 = max(0.0, w2)
                            s = cw0 + cw1 + cw2
                            if s > 1e-6:
                                cw0 /= s
                                cw1 /= s
                                cw2 /= s
                                mask[py, px] = 255
                                puv[py, px, 0] = cw0 * p0[0] + cw1 * p1[0] + cw2 * p2[0]
                                puv[py, px, 1] = cw0 * p0[1] + cw1 * p1[1] + cw2 * p2[1]
                                puv[py, px, 2] = cw0 * p0[2] + cw1 * p1[2] + cw2 * p2[2]

        @njit(fastmath=True)
        def _rast_pos_nrm_njit(mask, puv, nuv, uv_arr, pos_arr, nrm_arr, faces, th, tw):
            for f in range(faces.shape[0]):
                i0, i1, i2 = faces[f, 0], faces[f, 1], faces[f, 2]
                x0 = uv_arr[i0, 0] * (tw - 1)
                y0 = uv_arr[i0, 1] * (th - 1)
                x1 = uv_arr[i1, 0] * (tw - 1)
                y1 = uv_arr[i1, 1] * (th - 1)
                x2 = uv_arr[i2, 0] * (tw - 1)
                y2 = uv_arr[i2, 1] * (th - 1)
                p0, p1, p2 = pos_arr[i0], pos_arr[i1], pos_arr[i2]
                n0, n1, n2 = nrm_arr[i0], nrm_arr[i1], nrm_arr[i2]
                xmin = max(0, int(min(x0, x1, x2)))
                xmax = min(tw - 1, int(max(x0, x1, x2)) + 1)
                ymin = max(0, int(min(y0, y1, y2)))
                ymax = min(th - 1, int(max(y0, y1, y2)) + 1)
                denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
                if abs(denom) < 1e-6:
                    for vx, vy, vp, vn in ((x0, y0, p0, n0), (x1, y1, p1, n1), (x2, y2, p2, n2)):
                        ix = min(tw - 1, max(0, int(vx + 0.5)))
                        iy = min(th - 1, max(0, int(vy + 0.5)))
                        mask[iy, ix] = 255
                        puv[iy, ix, 0], puv[iy, ix, 1], puv[iy, ix, 2] = vp[0], vp[1], vp[2]
                        nuv[iy, ix, 0], nuv[iy, ix, 1], nuv[iy, ix, 2] = vn[0], vn[1], vn[2]
                    continue
                inv_d = 1.0 / denom
                for py in range(ymin, ymax + 1):
                    fy = float(py)
                    for px in range(xmin, xmax + 1):
                        fx = float(px)
                        w0 = ((y1 - y2) * (fx - x2) + (x2 - x1) * (fy - y2)) * inv_d
                        w1 = ((y2 - y0) * (fx - x2) + (x0 - x2) * (fy - y2)) * inv_d
                        w2 = 1.0 - w0 - w1
                        if w0 >= -1e-4 and w1 >= -1e-4 and w2 >= -1e-4:
                            cw0 = max(0.0, w0)
                            cw1 = max(0.0, w1)
                            cw2 = max(0.0, w2)
                            s = cw0 + cw1 + cw2
                            if s > 1e-6:
                                cw0 /= s
                                cw1 /= s
                                cw2 /= s
                                mask[py, px] = 255
                                puv[py, px, 0] = cw0 * p0[0] + cw1 * p1[0] + cw2 * p2[0]
                                puv[py, px, 1] = cw0 * p0[1] + cw1 * p1[1] + cw2 * p2[1]
                                puv[py, px, 2] = cw0 * p0[2] + cw1 * p1[2] + cw2 * p2[2]
                                nuv[py, px, 0] = cw0 * n0[0] + cw1 * n1[0] + cw2 * n2[0]
                                nuv[py, px, 1] = cw0 * n0[1] + cw1 * n1[1] + cw2 * n2[1]
                                nuv[py, px, 2] = cw0 * n0[2] + cw1 * n1[2] + cw2 * n2[2]

        rast_pos_njit = _rast_pos_njit
        rast_pos_nrm_njit = _rast_pos_nrm_njit
    except Exception:
        rast_pos_njit = None
        rast_pos_nrm_njit = None

    for mesh in j.get("meshes") or []:
        for prim in mesh.get("primitives") or []:
            mat_id = prim.get("material", 0)
            if mat_id not in matching_mats:
                continue
            attrs = prim.get("attributes") or {}
            uv_acc = attrs.get("TEXCOORD_0")
            if uv_acc is None:
                continue
            uv = np.asarray(glb_io.accessor(j, blob, uv_acc), dtype=np.float32)
            idx_acc = prim.get("indices")
            if idx_acc is not None:
                idx = np.asarray(glb_io.accessor(j, blob, idx_acc), dtype=np.int64).reshape(-1, 3)
            else:
                n_v = len(uv)
                idx = np.arange(n_v - (n_v % 3), dtype=np.int64).reshape(-1, 3)
            if len(idx) == 0:
                continue
            pos_acc = attrs.get("POSITION")
            if pos_acc is not None and rast_pos_njit is not None:
                pos = np.asarray(glb_io.accessor(j, blob, pos_acc), dtype=np.float32)
                u_px = np.clip(np.round(uv[:, 0] * (tex_w - 1)).astype(np.int32), 0, tex_w - 1)
                v_px = np.clip(np.round(uv[:, 1] * (tex_h - 1)).astype(np.int32), 0, tex_h - 1)
                if return_norms and nrm_uv is not None and rast_pos_nrm_njit is not None:
                    nrm_acc = attrs.get("NORMAL")
                    if nrm_acc is not None:
                        nrm = np.asarray(glb_io.accessor(j, blob, nrm_acc), dtype=np.float32)
                    else:
                        fn = np.cross(pos[idx[:, 1]] - pos[idx[:, 0]], pos[idx[:, 2]] - pos[idx[:, 0]])
                        nrm = np.zeros_like(pos)
                        np.add.at(nrm, idx[:, 0], fn)
                        np.add.at(nrm, idx[:, 1], fn)
                        np.add.at(nrm, idx[:, 2], fn)
                    nrm_len = np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-8)
                    nrm = (nrm / nrm_len).astype(np.float32)
                    rast_pos_nrm_njit(mask_uv, pos_uv, nrm_uv, uv, pos, nrm, idx, tex_h, tex_w)
                    mask_uv[v_px, u_px] = 255
                    pos_uv[v_px, u_px] = pos
                    nrm_uv[v_px, u_px] = nrm
                    has_nrm = True
                else:
                    rast_pos_njit(mask_uv, pos_uv, uv, pos, idx, tex_h, tex_w)
                    mask_uv[v_px, u_px] = 255
                    pos_uv[v_px, u_px] = pos
                has_pos = True
            else:
                _rasterize_tris_to_mask(mask_uv, uv, idx, tex_h, tex_w)
                u_px = np.clip(np.round(uv[:, 0] * (tex_w - 1)).astype(np.int32), 0, tex_w - 1)
                v_px = np.clip(np.round(uv[:, 1] * (tex_h - 1)).astype(np.int32), 0, tex_h - 1)
                mask_uv[v_px, u_px] = 255
    if return_norms:
        if has_nrm and nrm_uv is not None:
            nl = np.maximum(np.linalg.norm(nrm_uv, axis=2, keepdims=True), 1e-8)
            nrm_uv = nrm_uv / nl
        return mask_uv > 0, (pos_uv if has_pos else None), (nrm_uv if has_nrm else None)
    return mask_uv > 0, (pos_uv if has_pos else None)


def _rasterize_uv_islands_mask(
    j: dict[str, Any], blob: bytes, tex_h: int, tex_w: int, target_tex_idx: int
) -> np.ndarray:
    """Rastérise les îlots UV des primitives utilisant `target_tex_idx`."""
    mask_uv, _ = _rasterize_uv_islands_and_pos(j, blob, tex_h, tex_w, target_tex_idx)
    return mask_uv


def _detecter_zones_grises_occlusion_6d(
    rgb_tex: np.ndarray,
    uv_mask: np.ndarray,
    pos_uv: np.ndarray | None,
    nrm_uv: np.ndarray | None,
    is_qblack: np.ndarray,
) -> np.ndarray:
    """Détecte les îlots/zones grises décolorées d'occlusion en espace 6D `(p, 0.15*diag*n_p)`.

    Un texel est signalé uniquement si sa chroma (< 28) chute sous 0.30 × la chroma médiane
    de ses voisins 6D de même orientation normale (`chroma_nbr_med >= 32`), tout en préservant
    yeux blancs/dents (`luma >= 195`), pupilles/truffes noires (`luma <= 18`) et pattes/ventres
    légitimement neutres dont tout le voisinage 6D reste neutre.
    """
    desat = np.zeros(rgb_tex.shape[:2], dtype=bool)
    if pos_uv is None:
        return desat
    valid = uv_mask & (~is_qblack)
    if int(valid.sum()) < 256:
        return desat

    rgb_f = rgb_tex.astype(np.float32)
    chroma = rgb_f.max(axis=2) - rgb_f.min(axis=2)
    luma = 0.2126 * rgb_f[..., 0] + 0.7152 * rgb_f[..., 1] + 0.0722 * rgb_f[..., 2]
    # Si l'atlas comporte >= 10 % de plages blanches/neutres claires (pelage blanc, pierre claire, vêtements blancs),
    # les zones gris moyen [70..142] sont de l'ombrage légitime sur blanc et JAMAIS de l'occlusion grise morte.
    white_or_pale_neutral_frac = float(((chroma < 32.0) & (luma >= 142.0))[valid].mean())
    occ_luma_ceil = 68.0 if white_or_pale_neutral_frac >= 0.08 else 98.0
    cand = valid & (chroma < 20.0) & (luma > 12.0) & (luma < occ_luma_ceil)
    if int(cand.sum()) < 8:
        return desat

    try:
        from scipy.spatial import cKDTree

        v_pos = pos_uv[valid]
        diag = max(float(np.linalg.norm(v_pos.max(axis=0) - v_pos.min(axis=0))), 1e-4)
        lam_n = 0.16 * diag

        if nrm_uv is not None:
            feat_valid = np.concatenate([v_pos, lam_n * nrm_uv[valid]], axis=1).astype(np.float32)
            feat_cand = np.concatenate([pos_uv[cand], lam_n * nrm_uv[cand]], axis=1).astype(np.float32)
        else:
            feat_valid = v_pos.astype(np.float32)
            feat_cand = pos_uv[cand].astype(np.float32)
        v_chroma = chroma[valid]

        max_seeds = 2048
        step = max(1, len(feat_valid) // max_seeds)
        feat_sub = feat_valid[::step]
        v_chroma_sub = v_chroma[::step].copy()
        sub_mask_idx = np.flatnonzero(valid)[::step]
        cand_flat_idx = np.flatnonzero(cand)

        tree = cKDTree(feat_sub)
        k_nn = min(64, len(feat_sub))
        dists, nn_idx = tree.query(feat_cand, k=k_nn, workers=-1)
        if dists.ndim == 1:
            return desat
        local_ok = dists[:, -1] <= 0.35 * diag
        cand_chroma = chroma[cand]

        sub_lookup = np.full(rgb_tex.shape[0] * rgb_tex.shape[1], -1, dtype=np.int32)
        sub_lookup[sub_mask_idx] = np.arange(len(sub_mask_idx), dtype=np.int32)
        cand_sub_pos = sub_lookup[cand_flat_idx]

        cur_flagged = np.zeros(len(cand_flat_idx), dtype=bool)
        for _ in range(3):
            nbr_med = np.median(v_chroma_sub[nn_idx], axis=1)
            new_flag = local_ok & (nbr_med >= 52.0) & (cand_chroma < 0.24 * nbr_med)
            if not (new_flag & (~cur_flagged)).any():
                break
            cur_flagged |= new_flag
            upd_mask = cur_flagged & (cand_sub_pos >= 0)
            if upd_mask.any():
                v_chroma_sub[cand_sub_pos[upd_mask]] = nbr_med[upd_mask]
        desat_raw = np.zeros(rgb_tex.shape[:2], dtype=bool)
        if cur_flagged.any():
            desat_raw.ravel()[cand_flat_idx[cur_flagged]] = True

        # Ne retenir que les îlots isolés d'occlusion (<= 3.5 % de l'aire UV et >= 4 px) :
        # toute région grise macroscopique (mâchoire, ventre, avant-bras gris) est anatomique et préservée 100 %.
        if desat_raw.any():
            max_occ_area = max(64, int(0.035 * float(uv_mask.sum())))
            n_cc, cc_lbl, cc_st, _ = cv2.connectedComponentsWithStats(desat_raw.astype(np.uint8), connectivity=8)
            for ci in range(1, n_cc):
                area_ci = int(cc_st[ci, cv2.CC_STAT_AREA])
                if 4 <= area_ci <= max_occ_area:
                    desat[cc_lbl == ci] = True
    except Exception:
        return np.zeros(rgb_tex.shape[:2], dtype=bool)
    return desat


def _lisser_coutures_uv_doux(rgb_tex: np.ndarray, uv_mask: np.ndarray) -> np.ndarray:
    """Lissage harmonique doux (2 itérations) sur la bande frontière 2 px des coutures UV."""
    if uv_mask.all() or not uv_mask.any():
        return rgb_tex
    eroded = cv2.erode(uv_mask.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    seam_band = uv_mask & (~eroded)
    if not seam_band.any():
        return rgb_tex
    work = rgb_tex.astype(np.float32)
    mask_f = uv_mask.astype(np.float32)[..., None]
    for _ in range(2):
        # Somme 4-voisins uniquement sur texels valides intra-îlots
        acc = np.zeros_like(work)
        cnt = np.zeros(rgb_tex.shape[:2] + (1,), dtype=np.float32)
        acc[1:, :] += work[:-1, :] * mask_f[:-1, :]
        cnt[1:, :] += mask_f[:-1, :]
        acc[:-1, :] += work[1:, :] * mask_f[1:, :]
        cnt[:-1, :] += mask_f[1:, :]
        acc[:, 1:] += work[:, :-1] * mask_f[:, :-1]
        cnt[:, 1:] += mask_f[:, :-1]
        acc[:, :-1] += work[:, 1:] * mask_f[:, 1:]
        cnt[:, :-1] += mask_f[:, 1:]
        avg = np.where(cnt > 0.5, acc / np.maximum(cnt, 1.0), work)
        work[seam_band] = 0.65 * work[seam_band] + 0.35 * avg[seam_band]
    return np.clip(np.round(work), 0, 255).astype(np.uint8)


def _inpaint_black_texels_3d(
    rgb_tex: np.ndarray,
    uv_mask: np.ndarray,
    pos_uv: np.ndarray | None,
    black_fill_mask: np.ndarray,
    valid_keep_mask: np.ndarray,
    *,
    nrm_uv: np.ndarray | None = None,
) -> np.ndarray:
    """Remplit texels morts / occlusion en espace 6D `(p, 0.15*diag*n_p)` puis dilate et adoucit les coutures UV."""
    out = rgb_tex.copy()
    fill_inside = black_fill_mask & uv_mask
    if fill_inside.any() and pos_uv is not None:
        bright_seed = valid_keep_mask & (rgb_tex.max(axis=2) > 20)
        seed_mask = bright_seed if int(bright_seed.sum()) >= 128 else valid_keep_mask
        if seed_mask.any():
            try:
                from scipy.spatial import cKDTree

                s_pos = pos_uv[seed_mask]
                diag = max(float(np.linalg.norm(s_pos.max(axis=0) - s_pos.min(axis=0))), 1e-4)
                lam_n = 0.28 * diag
                if nrm_uv is not None:
                    s_pts = np.concatenate([s_pos, lam_n * nrm_uv[seed_mask]], axis=1).astype(np.float32)
                    q_pts = np.concatenate([pos_uv[fill_inside], lam_n * nrm_uv[fill_inside]], axis=1).astype(np.float32)
                else:
                    s_pts = s_pos.astype(np.float32)
                    q_pts = pos_uv[fill_inside].astype(np.float32)
                s_cols = rgb_tex[seed_mask].astype(np.float32)
                max_seeds = 450_000
                if len(s_pts) > max_seeds:
                    step = max(1, len(s_pts) // max_seeds)
                    s_pts = s_pts[::step]
                    s_cols = s_cols[::step]
                tree = cKDTree(s_pts)
                k_nn = min(6, len(s_pts))
                dists, nn_idx = tree.query(q_pts, k=k_nn, workers=-1)
                if dists.ndim == 1:
                    filled = s_cols[nn_idx]
                else:
                    w_nn = 1.0 / (np.maximum(dists, 1e-5) ** 2)
                    w_nn /= w_nn.sum(axis=1, keepdims=True)
                    filled = (s_cols[nn_idx] * w_nn[..., None]).sum(axis=1)
                out[fill_inside] = np.clip(np.round(filled), 0, 255).astype(np.uint8)
                out = _lisser_coutures_uv_doux(out, uv_mask)
                keep_after = uv_mask & (~(black_fill_mask & (out.max(axis=2) <= 10)))
                if keep_after.any():
                    gutter = _voronoi_fill_rgb(out, keep_after)
                    return np.where(keep_after[..., None], out, gutter)
            except Exception:
                pass
    # Fallback 2D Voronoï si pos_uv indisponible
    if valid_keep_mask.any():
        vor = _voronoi_fill_rgb(out, valid_keep_mask)
        res = np.where(valid_keep_mask[..., None], out, vor)
        return _lisser_coutures_uv_doux(res, uv_mask)
    return out


def _repack_glb_with_replaced_images(
    glb_path: str | Path,
    j: dict[str, Any],
    blob: bytes,
    replaced_images: dict[int, bytes],
    replaced_accessors: dict[int, bytes] | None = None,
) -> None:
    """Ré-empaquette un GLB proprement via `glb_io` sans charger ni ré-exporter via trimesh."""
    import glb_io

    replaced_accessors = replaced_accessors or {}
    bv_overrides: dict[int, bytearray] = {}

    def _get_bv_buf(bv_i: int) -> bytearray:
        if bv_i not in bv_overrides:
            bv = j["bufferViews"][bv_i]
            off0 = int(bv.get("byteOffset", 0))
            bv_overrides[bv_i] = bytearray(blob[off0 : off0 + int(bv["byteLength"])])
        return bv_overrides[bv_i]

    for img_idx, png_bytes in replaced_images.items():
        if 0 <= img_idx < len(j.get("images") or []):
            j["images"][img_idx]["mimeType"] = "image/png"
            bv_idx = j["images"][img_idx].get("bufferView")
            if bv_idx is not None:
                bv_overrides[int(bv_idx)] = bytearray(png_bytes)

    for acc_idx, acc_bytes in replaced_accessors.items():
        if 0 <= acc_idx < len(j.get("accessors") or []):
            acc = j["accessors"][acc_idx]
            bv_idx = acc.get("bufferView")
            if bv_idx is not None:
                buf = _get_bv_buf(int(bv_idx))
                acc_off = int(acc.get("byteOffset", 0))
                if acc_off + len(acc_bytes) <= len(buf):
                    buf[acc_off : acc_off + len(acc_bytes)] = acc_bytes

    old_bvs = j.get("bufferViews") or []
    new_blob = bytearray()
    new_bvs: list[dict[str, Any]] = []
    for bv_i, bv in enumerate(old_bvs):
        if bv_i in bv_overrides:
            data = bytes(bv_overrides[bv_i])
        else:
            off0 = int(bv.get("byteOffset", 0))
            data = blob[off0 : off0 + int(bv["byteLength"])]
        while len(new_blob) % 4:
            new_blob.append(0)
        off_new = len(new_blob)
        new_blob.extend(data)
        d_new: dict[str, Any] = {
            "buffer": 0,
            "byteOffset": off_new,
            "byteLength": len(data),
        }
        for k in ("byteStride", "target"):
            if k in bv:
                d_new[k] = bv[k]
        new_bvs.append(d_new)

    j["bufferViews"] = new_bvs
    j["buffers"] = [{"byteLength": len(new_blob)}]
    glb_io.save(str(glb_path), j, bytes(new_blob))


def _rot_y_arr(arr: np.ndarray, deg: float) -> np.ndarray:
    """Rotation autour de +Y en degrés sur un tableau `(N, 3)`."""
    if abs(deg) < 1e-3:
        return arr
    th = np.radians(deg)
    c, s = float(np.cos(th)), float(np.sin(th))
    out = arr.copy()
    out[:, 0] = arr[:, 0] * c + arr[:, 2] * s
    out[:, 2] = -arr[:, 0] * s + arr[:, 2] * c
    return np.ascontiguousarray(out, dtype=np.float32)


def _align_and_project_cartoon_front_uv(
    j: dict[str, Any],
    blob: bytes,
    rgb_tex: np.ndarray,
    uv_mask: np.ndarray,
    ref_rgba_u8: np.ndarray,
    target_tex_idx: int,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Aligne l'exposition sRGB de l'atlas sur la référence et projette en Z-buffer
    multi-vues canoniques (`0°, ±90°, 180°`) les détails nets (yeux, dents, narines)."""
    info: dict[str, Any] = {"exposure_aligned": False, "front_projected": False, "sil_iou": 0.0}
    fg_ref = ref_rgba_u8[..., 3] > 128
    if not fg_ref.any():
        fg_ref = ref_rgba_u8[..., :3].min(axis=2) < 248
    if not fg_ref.any():
        return rgb_tex, info

    # 1. Alignement gamma préservant la teinte si TRELLIS a sous-exposé l'albédo linéaire
    ref_luma = _compute_luma(ref_rgba_u8[..., :3])[fg_ref] / 255.0
    ref_p50 = float(np.median(ref_luma))
    ref_p75 = float(np.percentile(ref_luma, 75))
    tex_luma = _compute_luma(rgb_tex)[uv_mask] / 255.0
    tex_p50 = float(np.median(tex_luma)) if tex_luma.size else 0.0
    tex_p75 = float(np.percentile(tex_luma, 75)) if tex_luma.size else 0.0
    out_rgb = rgb_tex.copy()
    underexposed = (ref_p50 > 0.14 and 0.025 < tex_p50 < 0.84 * ref_p50) or (
        ref_p75 > 0.25 and 0.025 < tex_p75 < 0.78 * ref_p75
    )
    if underexposed:
        g_candidates = []
        if ref_p50 > 0.14 and 0.025 < tex_p50 < 0.95:
            g_candidates.append(np.log(0.90 * ref_p50) / np.log(tex_p50))
        if ref_p75 > 0.25 and 0.025 < tex_p75 < 0.95:
            g_candidates.append(np.log(0.90 * ref_p75) / np.log(tex_p75))
        if g_candidates:
            gamma = float(np.clip(min(g_candidates), 0.48, 0.90))
            out_rgb = np.clip(
                np.round(((out_rgb.astype(np.float32) / 255.0) ** gamma) * 255.0), 0, 255
            ).astype(np.uint8)
            info["exposure_aligned"] = True
            info["exposure_gamma"] = round(gamma, 4)

    # 2. Recherche de vue canonique (0°, +90°, -90°, 180°) avec garde d'isotropie puis projection Z-buffer
    try:
        import glb_io
        from scipy.optimize import minimize
        import pbr_highres_refiner as phr

        mats = j.get("materials") or []
        matching_mats = {
            mi
            for mi, m in enumerate(mats)
            if ((m.get("pbrMetallicRoughness") or {}).get("baseColorTexture") or {}).get("index")
            == target_tex_idx
        } or set(range(len(mats)))

        all_v, all_f, all_uv = [], [], []
        v_off = 0
        for mesh in j.get("meshes") or []:
            for prim in mesh.get("primitives") or []:
                if prim.get("material", 0) not in matching_mats:
                    continue
                attrs = prim.get("attributes") or {}
                if "POSITION" not in attrs or "TEXCOORD_0" not in attrs:
                    continue
                pos_p = np.asarray(glb_io.accessor(j, blob, attrs["POSITION"]), dtype=np.float32)
                uv_p = np.asarray(glb_io.accessor(j, blob, attrs["TEXCOORD_0"]), dtype=np.float32)
                idx_acc = prim.get("indices")
                if idx_acc is not None:
                    f_p = np.asarray(glb_io.accessor(j, blob, idx_acc), dtype=np.int32).reshape(-1, 3)
                else:
                    n_v = len(pos_p)
                    f_p = np.arange(n_v - (n_v % 3), dtype=np.int32).reshape(-1, 3)
                if len(pos_p) < 3 or len(f_p) < 1:
                    continue
                uv_tm = np.column_stack([uv_p[:, 0], 1.0 - uv_p[:, 1]]).astype(np.float32)
                all_v.append(pos_p)
                all_uv.append(uv_tm)
                all_f.append(f_p + v_off)
                v_off += len(pos_p)

        if not all_v:
            return out_rgb, info
        verts = np.ascontiguousarray(np.vstack(all_v), dtype=np.float32)
        faces = np.ascontiguousarray(np.vstack(all_f), dtype=np.int32)
        uvs = np.ascontiguousarray(np.vstack(all_uv), dtype=np.float32)
        if len(verts) < 120 or len(faces) < 120:
            return out_rgb, info

        yr0, xr0 = np.nonzero(fg_ref)
        if len(xr0) < 400:
            return out_rgb, info
        rw = float(xr0.max() - xr0.min())
        rh = float(yr0.max() - yr0.min())

        # Sonde rapide 512px sur les 4 orientations canoniques (sans écrasement anisotrope)
        R_probe = 512
        best_deg = 0
        best_probe_iou = -1.0
        for deg in (0, 90, -90, 180):
            vr = _rot_y_arr(verts, float(deg))
            vmin, vmax = vr.min(axis=0), vr.max(axis=0)
            span_p = float(max(vmax[0] - vmin[0], vmax[1] - vmin[1])) * 1.08
            if span_p < 1e-6:
                continue
            ctr_p = 0.5 * (vmin + vmax)
            _, _, mask_p = phr.rasterize_front_zbuf(
                vr, faces, uvs, out_rgb, R_probe, R_probe / span_p, float(ctr_p[0]), float(ctr_p[1])
            )
            ym, xm = np.nonzero(mask_p)
            if len(xm) < 200:
                continue
            mw, mh = float(xm.max() - xm.min()), float(ym.max() - ym.min())
            sx_iso = mw / max(1.0, rw)
            sy_iso = mh / max(1.0, rh)
            ar_ratio = max(sx_iso / max(sy_iso, 1e-6), sy_iso / max(sx_iso, 1e-6))
            if ar_ratio > 1.48:
                continue
            s_iso = min(sx_iso, sy_iso)
            mcx, mcy = 0.5 * (xm.min() + xm.max()), 0.5 * (ym.min() + ym.max())
            rcx, rcy = 0.5 * (xr0.min() + xr0.max()), 0.5 * (yr0.min() + yr0.max())
            M_p = np.array(
                [[s_iso, 0.0, mcx - s_iso * rcx], [0.0, s_iso, mcy - s_iso * rcy]], dtype=np.float32
            )
            m_wp = cv2.warpAffine(fg_ref.astype(np.uint8), M_p, (R_probe, R_probe), flags=cv2.INTER_NEAREST) > 0
            iou_p = float((mask_p & m_wp).sum()) / float((mask_p | m_wp).sum() + 1e-5)
            # Léger bonus à 0° si vue frontale équivalente (évite de préférer 180° à 0°)
            score_p = iou_p + (0.04 if deg == 0 else (-0.04 if deg == 180 else 0.0))
            if score_p > best_probe_iou:
                best_probe_iou = score_p
                best_deg = deg

        if best_probe_iou < 0.0:
            return out_rgb, info

        deink_rgba, _ = supprimer_contours_encre_2d(ref_rgba_u8)
        ref_rgb_clean = deink_rgba[..., :3]
        v_norms_base = phr.compute_welded_vertex_normals(verts, faces)

        def _project_view(deg_v: float, flip_x: bool, cur_rgb: np.ndarray) -> tuple[np.ndarray, float, bool]:
            vr = _rot_y_arr(verts, deg_v)
            vn_r = _rot_y_arr(v_norms_base, deg_v)
            vmin, vmax = vr.min(axis=0), vr.max(axis=0)
            span = float(max(vmax[0] - vmin[0], vmax[1] - vmin[1])) * 1.08
            if span < 1e-6:
                return cur_rgb, 0.0, False
            center = 0.5 * (vmin + vmax)
            R = 1024
            scale = R / span
            zbuf, _, mask_m = phr.rasterize_front_zbuf(
                vr, faces, uvs, cur_rgb, R, scale, float(center[0]), float(center[1])
            )
            ym, xm = np.nonzero(mask_m)
            fg_t = fg_ref[:, ::-1] if flip_x else fg_ref
            ref_t = ref_rgb_clean[:, ::-1] if flip_x else ref_rgb_clean
            yr, xr = np.nonzero(fg_t)
            if len(xm) < 400 or len(xr) < 400:
                return cur_rgb, 0.0, False

            mx0, my0, mx1, my1 = int(xm.min()), int(ym.min()), int(xm.max()), int(ym.max())
            rx0, ry0, rx1, ry1 = int(xr.min()), int(yr.min()), int(xr.max()), int(yr.max())
            sx0 = float(mx1 - mx0) / max(1.0, float(rx1 - rx0))
            sy0 = float(my1 - my0) / max(1.0, float(ry1 - ry0))
            if max(sx0 / max(sy0, 1e-6), sy0 / max(sx0, 1e-6)) > 1.48:
                return cur_rgb, 0.0, False
            s_iso = min(sx0, sy0)
            mcx, mcy = 0.5 * (mx0 + mx1), 0.5 * (my0 + my1)
            rcx, rcy = 0.5 * (rx0 + rx1), 0.5 * (ry0 + ry1)
            M0 = np.array(
                [[s_iso, 0.0, mcx - s_iso * rcx], [0.0, s_iso, mcy - s_iso * rcy]],
                dtype=np.float32,
            )
            ref_w0 = cv2.warpAffine(
                ref_t, M0, (R, R), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE
            )
            mask_w0 = cv2.warpAffine(fg_t.astype(np.uint8), M0, (R, R), flags=cv2.INTER_NEAREST)

            S = 256
            mm_s = cv2.resize(mask_m.astype(np.float32), (S, S), interpolation=cv2.INTER_AREA)
            mr_s = cv2.resize(mask_w0.astype(np.float32), (S, S), interpolation=cv2.INTER_AREA)
            c_s = S * 0.5

            def _sil_loss(p_vec: np.ndarray) -> float:
                dsx, dsy, dtx, dty = p_vec
                if (
                    abs(dsx - 1.0) > 0.22
                    or abs(dsy - 1.0) > 0.22
                    or abs(dsx / max(dsy, 1e-5) - 1.0) > 0.28
                    or abs(dtx) > 28.0
                    or abs(dty) > 28.0
                ):
                    return 1e6
                md = np.array(
                    [[dsx, 0.0, (1.0 - dsx) * c_s + dtx], [0.0, dsy, (1.0 - dsy) * c_s + dty]],
                    dtype=np.float32,
                )
                mw = cv2.warpAffine(mr_s, md, (S, S), flags=cv2.INTER_LINEAR)
                return -float((mm_s * mw).sum()) / float(np.maximum(mm_s, mw).sum() + 1e-5)

            opt = minimize(
                _sil_loss, [1.0, 1.0, 0.0, 0.0], method="Powell", options={"maxiter": 75, "ftol": 1e-4}
            )
            dsx, dsy, dtx, dty = opt.x
            c_r = R * 0.5
            m_ref = np.array(
                [
                    [dsx, 0.0, (1.0 - dsx) * c_r + dtx * (R / S)],
                    [0.0, dsy, (1.0 - dsy) * c_r + dty * (R / S)],
                ],
                dtype=np.float32,
            )
            ref_aligned = cv2.warpAffine(
                ref_w0, m_ref, (R, R), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE
            )
            mask_aligned = cv2.warpAffine(mask_w0, m_ref, (R, R), flags=cv2.INTER_NEAREST)
            sil_iou = float(((mask_m > 0) & (mask_aligned > 0)).sum()) / float(
                ((mask_m > 0) | (mask_aligned > 0)).sum() + 1e-5
            )
            if sil_iou < 0.84:
                return cur_rgb, sil_iou, False

            both_fg = ((mask_m > 0) & (mask_aligned > 0)).astype(np.uint8)
            dist_in = cv2.distanceTransform(both_fg, cv2.DIST_L2, 5)
            w_conf = np.clip((dist_in - 2.5) / 4.5, 0.0, 1.0).astype(np.float32)

            # Réorienter les normales localement inversées des sommets réellement visibles au front zbuf
            rx_v = np.clip(((vr[:, 0] - center[0]) * scale + R * 0.5 - 0.5).astype(np.int32), 0, R - 1)
            ry_v = np.clip((-(vr[:, 1] - center[1]) * scale + R * 0.5 - 0.5).astype(np.int32), 0, R - 1)
            front_flipped = (vn_r[:, 2] < 0.0) & (vr[:, 2] >= zbuf[ry_v, rx_v] - 0.015 * span)
            if front_flipped.any():
                vn_r = vn_r.copy()
                vn_r[front_flipped] = -vn_r[front_flipped]

            bct_proj = phr.bake_front_to_uv_numba(
                vr,
                vn_r,
                faces,
                uvs,
                cur_rgb,
                zbuf,
                ref_aligned.astype(np.float32),
                w_conf,
                R,
                scale,
                float(center[0]),
                float(center[1]),
                float(0.03 * span),
            )
            if not (uv_mask.all()):
                gutter = _voronoi_fill_rgb(bct_proj, uv_mask)
                bct_proj = np.where(uv_mask[..., None], bct_proj, gutter)
            return bct_proj, sil_iou, True

        out_rgb, best_iou, did_proj = _project_view(float(best_deg), False, out_rgb)
        info["sil_iou"] = round(best_iou, 4)
        info["canonical_deg"] = int(best_deg)
        if did_proj:
            info["front_projected"] = True
            # Si référence de profil (±90°), projeter symétriquement le flanc opposé (-best_deg)
            if abs(best_deg) == 90:
                out_rgb, opp_iou, did_opp = _project_view(float(-best_deg), True, out_rgb)
                info["opposite_flank_projected"] = bool(did_opp)
                info["opposite_sil_iou"] = round(opp_iou, 4)
    except Exception:
        pass
    return out_rgb, info


def reparer_texels_noirs_hors_grille_glb(
    glb_path: str | Path,
    ref_rgba: Image.Image | np.ndarray | None = None,
    *,
    cartoon_mode: bool | None = None,
    allow_front_projection: bool = True,
    heal_grey_occlusion: bool = True,
) -> dict[str, Any]:
    """Répare les texels noirs hors voxels et vérifie normales / doubleSided / AO d'un GLB.

    1. Si l'image de référence ne comporte pas majoritairement du noir pur (`< 25 %`
       de pixels `max(R,G,B) < 18`), détecte dans `baseColorTexture` tous les texels
       quasi-noirs (`max(R,G,B) <= 10`) dans ou au bord des îlots UV et les remplit
       par Voronoï (`cv2.distanceTransformWithLabels`) depuis les texels valides voisins.
    2. Vérifie l'orientation globale des normales sur l'enveloppe externe, active
       `doubleSided = True` si une coque fine ou mixte est présente, et plafonne
       `occlusionTexture.strength <= 0.35` sur les styles cartoon (`AURORA_GALBE_2D == "1"`).
    """
    import glb_io

    p = Path(glb_path)
    if not p.is_file():
        return {"ok": False, "error": f"missing_glb: {p}"}

    j, blob = glb_io.load(str(p))

    is_cartoon_env = (
        bool(cartoon_mode)
        if cartoon_mode is not None
        else (os.environ.get("AURORA_GALBE_2D", "0") == "1")
    )

    ref_arr_rgba: np.ndarray | None = None
    ref_mostly_black = False
    ref_black_ratio = 0.0
    if ref_rgba is not None:
        ref_arr_rgba = _to_rgba_uint8(ref_rgba)
        fg_r = ref_arr_rgba[..., 3] > 64
        if fg_r.any():
            rgb_r = ref_arr_rgba[..., :3][fg_r]
        else:
            rgb_r = ref_arr_rgba[..., :3].reshape(-1, 3)
        if len(rgb_r) > 0:
            ref_black_ratio = float((rgb_r.max(axis=1) < 18).mean())
            ref_mostly_black = ref_black_ratio >= 0.25

    replaced_images: dict[int, bytes] = {}
    repaired_black_texels = 0
    black_ratio_before = 0.0
    black_ratio_after = 0.0
    exposure_aligned = False
    exposure_gamma = 1.0
    front_projected = False
    sil_iou = 0.0

    mats = j.get("materials") or []
    texs = j.get("textures") or []
    imgs = j.get("images") or []

    # 1. Réparation 3D des texels quasi-noirs hors voxels & suppression alpha fantôme sur OPAQUE
    if mats and texs and imgs:
        processed_imgs: set[int] = set()
        for mat in mats:
            bct = (mat.get("pbrMetallicRoughness") or {}).get("baseColorTexture")
            if not isinstance(bct, dict) or "index" not in bct:
                continue
            tex_idx = int(bct["index"])
            if not (0 <= tex_idx < len(texs)):
                continue
            img_idx = texs[tex_idx].get("source")
            if img_idx is None or not (0 <= int(img_idx) < len(imgs)):
                continue
            img_idx = int(img_idx)
            if img_idx in processed_imgs:
                continue
            processed_imgs.add(img_idx)

            all_opaque = all(
                (m.get("alphaMode") or "OPAQUE") == "OPAQUE"
                for m in mats
                if (
                    ((m.get("pbrMetallicRoughness") or {}).get("baseColorTexture") or {}).get("index")
                    is not None
                    and 0
                    <= int(
                        ((m.get("pbrMetallicRoughness") or {}).get("baseColorTexture") or {})["index"]
                    )
                    < len(texs)
                    and texs[
                        int(((m.get("pbrMetallicRoughness") or {}).get("baseColorTexture") or {})["index"])
                    ].get("source")
                    == img_idx
                )
            )

            raw_bytes = glb_io.image_bytes(j, blob, img_idx)
            pil_tex = Image.open(io.BytesIO(raw_bytes))
            has_a = pil_tex.mode == "RGBA"
            tex_arr = np.asarray(pil_tex.convert("RGBA" if has_a else "RGB"), dtype=np.uint8).copy()
            th, tw = tex_arr.shape[:2]
            rgb_tex = tex_arr[..., :3]

            tex_changed = False
            if has_a and all_opaque:
                tex_changed = True

            if not ref_mostly_black:
                uv_mask, pos_uv, nrm_uv = _rasterize_uv_islands_and_pos(
                    j, blob, th, tw, tex_idx, return_norms=True
                )
                if not uv_mask.any():
                    uv_mask = np.ones((th, tw), dtype=bool)
                uv_dil = cv2.dilate(uv_mask.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0

                is_qblack = rgb_tex.max(axis=2) <= 10
                # Si la référence comporte une petite truffe/pupilles noires légitimes (>= 0.04%),
                # réparer uniquement les trous morts non initialisés [0..2] sans jamais effacer les pupilles.
                if ref_arr_rgba is not None and ref_black_ratio >= 0.0004:
                    black_target = rgb_tex.max(axis=2) <= 2
                else:
                    black_target = is_qblack

                desat_occ = (
                    _detecter_zones_grises_occlusion_6d(
                        rgb_tex, uv_mask, pos_uv, nrm_uv, is_qblack
                    )
                    if heal_grey_occlusion
                    else np.zeros_like(uv_mask)
                )
                fill_target = black_target | desat_occ
                black_in_uv = black_target & uv_dil
                black_ratio_before = max(
                    black_ratio_before,
                    float((black_target & uv_mask).sum()) / float(max(1, int(uv_mask.sum()))),
                )

                valid_color = (~fill_target) & (~is_qblack) & uv_mask
                if not valid_color.any():
                    valid_color = (~fill_target) & (~is_qblack)
                if valid_color.any() and (
                    black_in_uv.any() or (black_target & (~uv_mask)).any() or (desat_occ & uv_mask).any()
                ):
                    repaired_black_texels += int((fill_target & uv_dil).sum())
                    rgb_tex = _inpaint_black_texels_3d(
                        rgb_tex, uv_mask, pos_uv, fill_target, valid_color, nrm_uv=nrm_uv
                    )
                    tex_changed = True
                    black_after = (rgb_tex.max(axis=2) <= 2 if (ref_arr_rgba is not None and ref_black_ratio >= 0.008) else rgb_tex.max(axis=2) <= 10) & uv_mask
                    black_ratio_after = max(
                        black_ratio_after, float(black_after.sum()) / float(max(1, int(uv_mask.sum())))
                    )
                else:
                    black_ratio_after = black_ratio_before

                if allow_front_projection and is_cartoon_env and ref_arr_rgba is not None:
                    rgb_aligned, proj_info = _align_and_project_cartoon_front_uv(
                        j, blob, rgb_tex, uv_mask, ref_arr_rgba, tex_idx
                    )
                    if "sil_iou" in proj_info:
                        sil_iou = max(sil_iou, float(proj_info.get("sil_iou", 0.0)))
                    if proj_info.get("exposure_aligned") or proj_info.get("front_projected"):
                        rgb_tex = rgb_aligned
                        tex_changed = True
                        exposure_aligned = exposure_aligned or bool(proj_info.get("exposure_aligned"))
                        if proj_info.get("exposure_aligned"):
                            exposure_gamma = float(proj_info.get("exposure_gamma", exposure_gamma))
                        front_projected = front_projected or bool(proj_info.get("front_projected"))

            if tex_changed:
                buf = io.BytesIO()
                if has_a and not all_opaque:
                    tex_arr[..., :3] = rgb_tex
                    Image.fromarray(tex_arr, mode="RGBA").save(buf, format="PNG", compress_level=3)
                else:
                    Image.fromarray(rgb_tex, mode="RGB").save(buf, format="PNG", compress_level=3)
                replaced_images[img_idx] = buf.getvalue()

    # 2. Contrôle d'orientation globale des normales, coque fine & occlusion cartoon
    outward_fracs: list[float] = []
    thin_shell_detected = False
    flipped_winding = False
    replaced_accessors: dict[int, bytes] = {}

    for mesh in j.get("meshes") or []:
        for prim in mesh.get("primitives") or []:
            attrs = prim.get("attributes") or {}
            pos_acc = attrs.get("POSITION")
            if pos_acc is None:
                continue
            pos = np.asarray(glb_io.accessor(j, blob, pos_acc), dtype=np.float64)
            if len(pos) < 3:
                continue
            ext = pos.max(axis=0) - pos.min(axis=0)
            s_ext = np.sort(ext)
            if float(s_ext[1]) > 1e-6 and float(s_ext[0] / s_ext[1]) < 0.18:
                thin_shell_detected = True

            idx_acc = prim.get("indices")
            if idx_acc is None:
                continue
            idx_raw = glb_io.accessor(j, blob, idx_acc)
            idx_flat_shape = idx_raw.shape
            idx_tri = np.asarray(idx_raw, dtype=np.int64).reshape(-1, 3)
            if len(idx_tri) < 4:
                continue
            v0, v1, v2 = pos[idx_tri[:, 0]], pos[idx_tri[:, 1]], pos[idx_tri[:, 2]]
            fn = np.cross(v1 - v0, v2 - v0)
            areas = 0.5 * np.linalg.norm(fn, axis=1)
            fc = (v0 + v1 + v2) / 3.0
            cent = np.average(fc, axis=0, weights=np.maximum(areas, 1e-12))
            dots = ((fc - cent) * fn).sum(axis=1)
            out_frac = float((dots > 0.0).mean())
            outward_fracs.append(out_frac)

            # Si l'enveloppe est globalement retournée (< 35 % vers l'extérieur), inverser le winding
            if out_frac < 0.35:
                idx_flipped = idx_tri[:, [0, 2, 1]].astype(idx_raw.dtype).reshape(idx_flat_shape)
                bv_idx_acc = int(j["accessors"][idx_acc]["bufferView"])
                if int(j["bufferViews"][bv_idx_acc].get("byteStride") or 0) == 0:
                    replaced_accessors[int(idx_acc)] = idx_flipped.tobytes()
                    flipped_winding = True
                    nrm_acc = attrs.get("NORMAL")
                    if nrm_acc is not None:
                        nrm_raw = glb_io.accessor(j, blob, nrm_acc)
                        bv_n = int(j["accessors"][nrm_acc]["bufferView"])
                        if int(j["bufferViews"][bv_n].get("byteStride") or 0) == 0:
                            replaced_accessors[int(nrm_acc)] = (-nrm_raw).astype(
                                nrm_raw.dtype
                            ).tobytes()
            elif out_frac < 0.72:
                thin_shell_detected = True

    double_sided_set = False
    occlusion_capped = False
    orm_cartoon_sanitized = False
    for mat in mats:
        if thin_shell_detected and not mat.get("doubleSided", False):
            mat["doubleSided"] = True
            double_sided_set = True
        if is_cartoon_env and isinstance(mat.get("occlusionTexture"), dict):
            cur_s = float(mat["occlusionTexture"].get("strength", 1.0))
            if cur_s > 0.35:
                mat["occlusionTexture"]["strength"] = 0.35
                occlusion_capped = True
        if is_cartoon_env:
            mrt = (mat.get("pbrMetallicRoughness") or {}).get("metallicRoughnessTexture")
            if isinstance(mrt, dict) and "index" in mrt:
                mt_i = int(mrt["index"])
                if 0 <= mt_i < len(texs):
                    m_img_i = texs[mt_i].get("source")
                    if m_img_i is not None and 0 <= int(m_img_i) < len(imgs):
                        m_img_i = int(m_img_i)
                        bct_m = (mat.get("pbrMetallicRoughness") or {}).get("baseColorTexture") or {}
                        bct_src = texs[int(bct_m["index"])].get("source") if "index" in bct_m and 0 <= int(bct_m["index"]) < len(texs) else None
                        if m_img_i not in replaced_images and m_img_i != bct_src:
                            raw_orm = glb_io.image_bytes(j, blob, m_img_i)
                            orm_arr = np.asarray(
                                Image.open(io.BytesIO(raw_orm)).convert("RGB"), dtype=np.uint8
                            ).copy()
                            # Un dessin cartoon 2D mat ne doit pas garder des îlots métalliques miroir >= 12/255 ni une brillance plastique
                            if int((orm_arr[..., 2] > 12).sum()) > 0 or int((orm_arr[..., 1] < 208).sum()) > 0:
                                orm_arr[..., 2] = 0
                                orm_arr[..., 1] = np.maximum(orm_arr[..., 1], 208)
                                b_orm = io.BytesIO()
                                Image.fromarray(orm_arr, mode="RGB").save(b_orm, format="PNG", compress_level=3)
                                replaced_images[m_img_i] = b_orm.getvalue()
                                orm_cartoon_sanitized = True

    if replaced_images or replaced_accessors or double_sided_set or occlusion_capped:
        _repack_glb_with_replaced_images(
            p, j, blob, replaced_images, replaced_accessors=replaced_accessors
        )

    out_norm_avg = float(np.mean(outward_fracs)) if outward_fracs else 1.0
    return {
        "ok": True,
        "repaired_black_texels": int(repaired_black_texels),
        "black_texel_ratio_before": round(black_ratio_before, 5),
        "black_texel_ratio_after": round(black_ratio_after, 5),
        "ref_mostly_black": ref_mostly_black,
        "ref_black_ratio": round(ref_black_ratio, 5),
        "exposure_aligned": exposure_aligned,
        "exposure_gamma": round(exposure_gamma, 4),
        "front_projected": front_projected,
        "sil_iou": round(sil_iou, 4),
        "outward_normal_fraction": round(out_norm_avg, 4),
        "flipped_winding": flipped_winding,
        "thin_shell_detected": thin_shell_detected,
        "double_sided_set": double_sided_set,
        "occlusion_capped": occlusion_capped,
        "orm_cartoon_sanitized": orm_cartoon_sanitized,
    }
