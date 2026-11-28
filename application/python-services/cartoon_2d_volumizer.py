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
4. `reparer_texels_noirs_hors_grille_glb` : remplissage de la gouttière hors des îlots UV,
   repeint des texels suspects (quasi-noirs, « gris d'occlusion ») SEULEMENT sur preuve de la
   référence (une couleur que le sujet montre n'est pas un défaut), contrôle d'orientation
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
            nrm_uv /= np.maximum(np.linalg.norm(nrm_uv, axis=2, keepdims=True), 1e-8)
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
) -> tuple[np.ndarray, str | None]:
    """SUSPICION de zones grises d'occlusion en espace 6D `(p, 0.16·diag·n_p)` — ne décide rien.

    Signale un texel neutre (chroma < 20) de luminance moyenne dont la chroma tombe sous 0,24 × la chroma
    médiane de ses voisins 6D (médiane >= 52), en composantes UV de 4 texels à 3,5 % de l'aire. Ces constantes
    datent de 2026 et n'ont jamais été étalonnées sur des fichiers réels : elles désignent des SUSPECTS, rien de
    plus. Banc du 21/11/2026 : un vêtement noir entre peau, ceinture verte et pantalon rouge remplit tous ces
    critères (l'atlas du générateur découpe le vêtement en milliers de petits îlots). Depuis, un suspect n'est
    repeint que si la référence prouve qu'il n'est pas une matière du sujet (`_arbitrer_suspects`).

    Rend (suspects, motif) : le motif dit pourquoi le détecteur n'a pas pu juger (positions 3D inconnues, trop
    peu de texels, calcul impossible) ; None s'il a jugé. Un détecteur qui ne peut pas conclure ne passe jamais
    pour « aucun suspect » (contre-preuve du 21/11/2026 : une MemoryError avalée devenait un succès).
    """
    desat = np.zeros(rgb_tex.shape[:2], dtype=bool)
    if pos_uv is None:
        return desat, "positions 3D des texels inconnues : voisinages non mesurables"
    valid = uv_mask & (~is_qblack)
    if int(valid.sum()) < 256:
        return desat, "moins de 256 texels non noirs : voisinages non mesurables"

    rgb_f = rgb_tex.astype(np.float32)
    chroma = rgb_f.max(axis=2) - rgb_f.min(axis=2)
    luma = 0.2126 * rgb_f[..., 0] + 0.7152 * rgb_f[..., 1] + 0.0722 * rgb_f[..., 2]
    # Si l'atlas comporte >= 10 % de plages blanches/neutres claires (pelage blanc, pierre claire, vêtements blancs),
    # les zones gris moyen [70..142] sont de l'ombrage légitime sur blanc et JAMAIS de l'occlusion grise morte.
    white_or_pale_neutral_frac = float(((chroma < 32.0) & (luma >= 142.0))[valid].mean())
    occ_luma_ceil = 68.0 if white_or_pale_neutral_frac >= 0.08 else 98.0
    cand = valid & (chroma < 20.0) & (luma > 12.0) & (luma < occ_luma_ceil)
    if int(cand.sum()) < 8:
        return desat, None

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
            return desat, "une seule graine de voisinage : voisinages non mesurables"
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
    except Exception as exc:
        return np.zeros(rgb_tex.shape[:2], dtype=bool), f"calcul impossible ({type(exc).__name__}: {str(exc)[:120]})"
    return desat, None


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
    cibles: dict[str, np.ndarray] | None = None,
) -> np.ndarray:
    """Repeint les texels `black_fill_mask` des îlots depuis les texels gardés, puis remplit la gouttière.

    `cibles` (`_arbitrer_suspects`) : texels repeints sur preuve de la projection, la couleur que la référence
    montre à leur projection et la confiance du recalage ; chacun prend `poids × cible + (1 − poids) × voisinage`,
    avant l'adoucissement de couture et la gouttière.

    Seuls les texels désignés changent dans les îlots : chacun prend la moyenne des 6 graines les plus proches en
    espace 6D `(p, 0.28·diag·n)` (graines = `valid_keep_mask`, toutes couleurs confondues : un noir gardé est une
    matière, il nourrit le remplissage comme une autre), adoucie sur la bande de couture. Un texel hors des îlots
    (gouttière : aucun triangle ne le couvre, il n'est jamais vu) prend la couleur du texel d'îlot le plus
    proche, pour que le filtrage bilinéaire et les mipmaps ne ramènent pas de noir sur les bords.

    Ancienne loi retirée (banc du 21/11/2026) : les graines excluaient les texels de `max(R,G,B) <= 20` et le
    lissage de couture s'appliquait à TOUT l'atlas ; sur un atlas de générateur (îlots d'une dizaine de texels),
    la bande de couture couvrait 72 % des texels : la « réparation » floutait le sujet entier.
    """
    out = rgb_tex.copy()
    fill_inside = black_fill_mask & uv_mask
    seed_mask = valid_keep_mask & uv_mask & (~fill_inside)
    if fill_inside.any() and seed_mask.any():
        filled_ok = False
        if pos_uv is not None:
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
                filled_ok = True
            except Exception:
                filled_ok = False
        if not filled_ok:
            # Sans positions 3D : Voronoï 2D dans l'atlas, depuis les seules graines.
            vor = _voronoi_fill_rgb(out, seed_mask)
            out[fill_inside] = vor[fill_inside]
        if cibles is not None and len(cibles.get("indices", ())):
            plat = out.reshape(-1, 3)
            ic = cibles["indices"]
            w_c = np.clip(cibles["poids"].astype(np.float32), 0.0, 1.0)[:, None]
            plat[ic] = np.clip(np.rint(w_c * cibles["rgb"].astype(np.float32)
                                       + (1.0 - w_c) * plat[ic].astype(np.float32)), 0, 255).astype(np.uint8)
        lisse = _lisser_coutures_uv_doux(out, uv_mask)
        out[fill_inside] = lisse[fill_inside]
    if uv_mask.any() and not uv_mask.all():
        gutter = _voronoi_fill_rgb(out, uv_mask)
        out = np.where(uv_mask[..., None], out, gutter)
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


# Profondeur (en part de l'étendue du maillage) sous la surface la plus proche à laquelle un point compte encore
# comme vu : valeur de la projection de face depuis son écriture (2026, non étalonnée). L'arbitre des suspects la
# reprend pour juger exactement les texels que la projection peindrait.
PROFONDEUR_VISIBLE_PROJECTION = 0.03
# Recouvrement minimal des silhouettes (modèle rendu / référence recalée) pour qu'une vue soit tenue pour alignée :
# valeur de la projection de face depuis son écriture (2026, non étalonnée), reprise telle quelle.
RECOUVREMENT_MINIMAL_VUE = 0.84


def _maillage_de_la_texture(
    j: dict[str, Any], blob: bytes, target_tex_idx: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Sommets, faces et UV (convention trimesh, v vers le haut) des primitives qui portent cette texture.

    None si moins de 120 sommets ou faces : garde de la projection de face depuis son écriture (2026).
    """
    import glb_io

    mats = j.get("materials") or []
    matching_mats = {
        mi
        for mi, m in enumerate(mats)
        if ((m.get("pbrMetallicRoughness") or {}).get("baseColorTexture") or {}).get("index") == target_tex_idx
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
            all_v.append(pos_p)
            all_uv.append(np.column_stack([uv_p[:, 0], 1.0 - uv_p[:, 1]]).astype(np.float32))
            all_f.append(f_p + v_off)
            v_off += len(pos_p)
    if not all_v:
        return None
    verts = np.ascontiguousarray(np.vstack(all_v), dtype=np.float32)
    faces = np.ascontiguousarray(np.vstack(all_f), dtype=np.int32)
    uvs = np.ascontiguousarray(np.vstack(all_uv), dtype=np.float32)
    if len(verts) < 120 or len(faces) < 120:
        return None
    return verts, faces, uvs


def _vue_canonique(
    verts: np.ndarray, faces: np.ndarray, uvs: np.ndarray, rgb_tex: np.ndarray, fg_ref: np.ndarray
) -> int | None:
    """Orientation canonique (0°, ±90°, 180° autour de +Y) dont la silhouette recouvre le mieux la référence.

    Sonde 512 px sans écrasement anisotrope (rapport d'aspect au plus 1,48) ; None si aucune vue ne se lit.
    Constantes de la projection de face depuis son écriture (2026, non étalonnées).
    """
    import pbr_highres_refiner as phr

    yr0, xr0 = np.nonzero(fg_ref)
    if len(xr0) < 400:
        return None
    rw = float(xr0.max() - xr0.min())
    rh = float(yr0.max() - yr0.min())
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
            vr, faces, uvs, rgb_tex, R_probe, R_probe / span_p, float(ctr_p[0]), float(ctr_p[1])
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
        M_p = np.array([[s_iso, 0.0, mcx - s_iso * rcx], [0.0, s_iso, mcy - s_iso * rcy]], dtype=np.float32)
        m_wp = cv2.warpAffine(fg_ref.astype(np.uint8), M_p, (R_probe, R_probe), flags=cv2.INTER_NEAREST) > 0
        iou_p = float((mask_p & m_wp).sum()) / float((mask_p | m_wp).sum() + 1e-5)
        # Léger bonus à 0° si vue frontale équivalente (évite de préférer 180° à 0°)
        score_p = iou_p + (0.04 if deg == 0 else (-0.04 if deg == 180 else 0.0))
        if score_p > best_probe_iou:
            best_probe_iou = score_p
            best_deg = deg
    if best_probe_iou < 0.0:
        return None
    return int(best_deg)


def _aligner_vue(
    verts: np.ndarray,
    faces: np.ndarray,
    uvs: np.ndarray,
    v_norms_base: np.ndarray,
    rgb_tex: np.ndarray,
    fg_ref: np.ndarray,
    ref_rgb: np.ndarray,
    deg_v: float,
    flip_x: bool,
) -> tuple[dict[str, Any] | None, float]:
    """Rend le maillage tourné de `deg_v` (Z-buffer 1024 px) et y recale la référence (échelle isotrope puis
    affinement de la silhouette par Powell).

    Rend (alignement, recouvrement des silhouettes) ; l'alignement est None si la vue ne se lit pas ou si le
    recouvrement est sous `RECOUVREMENT_MINIMAL_VUE`. L'alignement porte le maillage tourné, le Z-buffer, le
    cadrage (`R`, `scale`, `center`, `span`), la référence et sa silhouette recalées dans le cadre du rendu, et
    `w_conf`, la confiance de 0 à 1 qui croît avec la distance aux deux silhouettes (nulle à moins de 2,5 px), et
    `px_reference_par_unite`, la résolution de la référence d'origine sur le modèle.
    """
    import pbr_highres_refiner as phr
    from scipy.optimize import minimize

    vr = _rot_y_arr(verts, deg_v)
    vn_r = _rot_y_arr(v_norms_base, deg_v)
    vmin, vmax = vr.min(axis=0), vr.max(axis=0)
    span = float(max(vmax[0] - vmin[0], vmax[1] - vmin[1])) * 1.08
    if span < 1e-6:
        return None, 0.0
    center = 0.5 * (vmin + vmax)
    R = 1024
    scale = R / span
    zbuf, _, mask_m = phr.rasterize_front_zbuf(vr, faces, uvs, rgb_tex, R, scale, float(center[0]), float(center[1]))
    ym, xm = np.nonzero(mask_m)
    fg_t = fg_ref[:, ::-1] if flip_x else fg_ref
    ref_t = ref_rgb[:, ::-1] if flip_x else ref_rgb
    yr, xr = np.nonzero(fg_t)
    if len(xm) < 400 or len(xr) < 400:
        return None, 0.0

    mx0, my0, mx1, my1 = int(xm.min()), int(ym.min()), int(xm.max()), int(ym.max())
    rx0, ry0, rx1, ry1 = int(xr.min()), int(yr.min()), int(xr.max()), int(yr.max())
    sx0 = float(mx1 - mx0) / max(1.0, float(rx1 - rx0))
    sy0 = float(my1 - my0) / max(1.0, float(ry1 - ry0))
    if max(sx0 / max(sy0, 1e-6), sy0 / max(sx0, 1e-6)) > 1.48:
        return None, 0.0
    s_iso = min(sx0, sy0)
    mcx, mcy = 0.5 * (mx0 + mx1), 0.5 * (my0 + my1)
    rcx, rcy = 0.5 * (rx0 + rx1), 0.5 * (ry0 + ry1)
    M0 = np.array([[s_iso, 0.0, mcx - s_iso * rcx], [0.0, s_iso, mcy - s_iso * rcy]], dtype=np.float32)
    ref_w0 = cv2.warpAffine(np.ascontiguousarray(ref_t), M0, (R, R), flags=cv2.INTER_LANCZOS4,
                            borderMode=cv2.BORDER_REPLICATE)
    mask_w0 = cv2.warpAffine(np.ascontiguousarray(fg_t).astype(np.uint8), M0, (R, R), flags=cv2.INTER_NEAREST)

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
        md = np.array([[dsx, 0.0, (1.0 - dsx) * c_s + dtx], [0.0, dsy, (1.0 - dsy) * c_s + dty]], dtype=np.float32)
        mw = cv2.warpAffine(mr_s, md, (S, S), flags=cv2.INTER_LINEAR)
        return -float((mm_s * mw).sum()) / float(np.maximum(mm_s, mw).sum() + 1e-5)

    opt = minimize(_sil_loss, [1.0, 1.0, 0.0, 0.0], method="Powell", options={"maxiter": 75, "ftol": 1e-4})
    dsx, dsy, dtx, dty = opt.x
    c_r = R * 0.5
    m_ref = np.array(
        [[dsx, 0.0, (1.0 - dsx) * c_r + dtx * (R / S)], [0.0, dsy, (1.0 - dsy) * c_r + dty * (R / S)]],
        dtype=np.float32,
    )
    ref_aligned = cv2.warpAffine(ref_w0, m_ref, (R, R), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
    mask_aligned = cv2.warpAffine(mask_w0, m_ref, (R, R), flags=cv2.INTER_NEAREST)
    sil_iou = float(((mask_m > 0) & (mask_aligned > 0)).sum()) / float(
        ((mask_m > 0) | (mask_aligned > 0)).sum() + 1e-5
    )
    if sil_iou < RECOUVREMENT_MINIMAL_VUE:
        return None, sil_iou
    both_fg = ((mask_m > 0) & (mask_aligned > 0)).astype(np.uint8)
    dist_in = cv2.distanceTransform(both_fg, cv2.DIST_L2, 5)
    w_conf = np.clip((dist_in - 2.5) / 4.5, 0.0, 1.0).astype(np.float32)
    return {
        "vr": vr, "vn_r": vn_r, "zbuf": zbuf, "mask_m": mask_m, "R": R, "scale": scale, "center": center,
        "span": span, "ref_aligned": ref_aligned, "mask_aligned": mask_aligned, "w_conf": w_conf,
        "sil_iou": sil_iou, "deg": float(deg_v), "flip_x": bool(flip_x),
        # pixels de la référence d'origine par unité du modèle : le rendu en a `scale`, un pixel de référence y
        # couvre `s_iso × ds` pixels (borne basse : le plus grand des deux facteurs d'affinement)
        "px_reference_par_unite": float(scale / max(1e-9, s_iso * max(float(dsx), float(dsy)))),
    }, sil_iou


def _align_and_project_cartoon_front_uv(
    j: dict[str, Any],
    blob: bytes,
    rgb_tex: np.ndarray,
    uv_mask: np.ndarray,
    ref_rgba_u8: np.ndarray,
    target_tex_idx: int,
    pos_uv: np.ndarray | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Recale la vue de face sur le maillage (orientation canonique `0°, ±90°, 180°`), aligne l'exposition de
    l'atlas sur la référence par un gain MESURÉ sur les texels vus, puis projette en Z-buffer les détails nets
    (yeux, dents, narines) de la référence détramée.

    Exposition : un gain de lumière linéaire (il préserve la chromaticité), mesuré par `_gain_par_correspondance`
    sur les texels que la vue voit (même point du modèle, même point de la référence), appliqué à tout l'atlas
    seulement s'il dépasse `PAS_GAIN_IL` et rapproche les texels vus de la référence. Sans recalage ni positions
    3D, rien n'est corrigé (motif rapporté). Ancienne loi retirée (contre-preuve du 21/11/2026) : un gamma global
    (0,48 à 0,90) décidé sur les luminances médianes de TOUT l'atlas contre la vue de face ; un atlas qui porte
    aussi un dos sombre paraissait sous-exposé, et sa cape noire cachée passait de (30, 30, 34) à ≈ (92, 92, 94).
    """
    info: dict[str, Any] = {"exposure_aligned": False, "front_projected": False, "sil_iou": 0.0,
                            "exposure_gain": None, "motif_exposition": None}
    fg_ref = ref_rgba_u8[..., 3] > 128
    if not fg_ref.any():
        fg_ref = ref_rgba_u8[..., :3].min(axis=2) < 248
    if not fg_ref.any():
        info["motif_exposition"] = "référence sans silhouette"
        return rgb_tex, info
    out_rgb = rgb_tex.copy()
    try:
        import pbr_highres_refiner as phr

        maillage = _maillage_de_la_texture(j, blob, target_tex_idx)
        if maillage is None:
            info["motif_exposition"] = "maillage de moins de 120 sommets ou faces : la vue ne se recale pas"
            return out_rgb, info
        verts, faces, uvs = maillage
        best_deg = _vue_canonique(verts, faces, uvs, out_rgb, fg_ref)
        if best_deg is None:
            info["motif_exposition"] = "aucune orientation canonique ne lit la silhouette de la référence"
            return out_rgb, info

        deink_rgba, _ = supprimer_contours_encre_2d(ref_rgba_u8)
        ref_rgb_clean = deink_rgba[..., :3]
        v_norms_base = phr.compute_welded_vertex_normals(verts, faces)

        def _project_view(al: dict[str, Any], cur_rgb: np.ndarray) -> np.ndarray:
            vr, vn_r, zbuf = al["vr"], al["vn_r"], al["zbuf"]
            R, scale, center, span = al["R"], al["scale"], al["center"], al["span"]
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
                al["ref_aligned"].astype(np.float32),
                al["w_conf"],
                R,
                scale,
                float(center[0]),
                float(center[1]),
                float(PROFONDEUR_VISIBLE_PROJECTION * span),
            )
            if not (uv_mask.all()):
                gutter = _voronoi_fill_rgb(bct_proj, uv_mask)
                bct_proj = np.where(uv_mask[..., None], bct_proj, gutter)
            return bct_proj

        al0, best_iou = _aligner_vue(verts, faces, uvs, v_norms_base, out_rgb, fg_ref, ref_rgb_clean,
                                     float(best_deg), False)
        info["sil_iou"] = round(best_iou, 4)
        info["canonical_deg"] = int(best_deg)
        if al0 is None:
            info["motif_exposition"] = (f"silhouettes non superposables (recouvrement {best_iou:.3f} < "
                                        f"{RECOUVREMENT_MINIMAL_VUE}) : exposition non mesurée")
            return out_rgb, info

        # 1. Exposition : gain mesuré sur les correspondances de la vue recalée.
        if pos_uv is None:
            info["motif_exposition"] = "positions 3D des texels inconnues : exposition non mesurée"
        else:
            gain, det_g = _gain_par_correspondance(al0, out_rgb, uv_mask, pos_uv, verifier=True)
            info["exposition"] = det_g
            info["motif_exposition"] = det_g.get("motif")
            if gain is not None:
                table = np.clip(np.rint(_linear_to_srgb(np.clip(_LUT_SRGB_VERS_LINEAIRE * gain, 0.0, 1.0))
                                        * 255.0), 0, 255).astype(np.uint8)
                out_rgb = table[out_rgb]
                info["exposure_aligned"] = True
                info["exposure_gain"] = round(float(gain), 4)

        # 2. Projection de la vue de face (et du flanc opposé si la référence est un profil).
        out_rgb = _project_view(al0, out_rgb)
        info["front_projected"] = True
        if abs(best_deg) == 90:
            al2, opp_iou = _aligner_vue(verts, faces, uvs, v_norms_base, out_rgb, fg_ref, ref_rgb_clean,
                                        float(-best_deg), True)
            info["opposite_sil_iou"] = round(opp_iou, 4)
            info["opposite_flank_projected"] = al2 is not None
            if al2 is not None:
                out_rgb = _project_view(al2, out_rgb)
    except Exception as exc:
        info["motif_projection"] = f"projection impossible ({type(exc).__name__}: {str(exc)[:120]})"
    return out_rgb, info


# ------------------------------------------------------------------------------ arbitre des texels suspects
#
# Loi (banc du 21/11/2026) : une couleur que le sujet montre n'est pas un défaut ; un texel n'est repeint que sur
# une preuve. Les seuils de couleur qui désignent des suspects (quasi-noir, « gris d'occlusion ») ne décident
# rien ; la référence décide, et sans référence lisible rien n'est repeint dans les îlots. L'arbitre lit la
# référence TELLE QUE LE SUJET LA MONTRE : jamais détramée (contre-preuve du 21/11/2026 : en style dessiné, la
# référence passée par `supprimer_contours_encre_2d` perdait une ceinture noire de 7 px, que l'arbitre faisait
# alors repeindre à 85 %).

# Deux couleurs à moins de ce ΔE2000 sont de la même famille : « au-delà d'environ 11, deux couleurs ne sont plus
# de la même famille » (échelle perceptive du contrôle fidelite.couleur, juge_3d/controles.py, 21/11/2026).
MEME_FAMILLE_DE2000 = 11.0
# Côté maximal de l'image où la palette de la référence est lue : budget de calcul (≈ 260 000 pixels par vue).
COTE_ANALYSE_PALETTE = 512
# Plus petit échantillon de texels vus pour mesurer un gain d'exposition : un carré de 8 × 8 texels, pour que la
# médiane ne dépende pas d'une poignée de texels de bord.
TEXELS_MINIMAUX_GAIN = 64
# Une couleur de suspect est départagée en ΔE2000 parmi ses 32 plus proches voisines de la palette en distance
# Lab euclidienne (ΔE76) : approximation de calcul, le ΔE2000 ne se range pas dans un arbre.
VOISINES_PALETTE = 32
# Deux aplats qui se touchent dans une vue sont séparés, entre leurs pixels « de surface », d'au plus 5 px à
# l'échelle d'analyse (définition) : une bande de mélange d'un à deux pixels (antialiasing, réduction INTER_AREA)
# et, de chaque côté, le pixel voisin de cette bande que la définition de surface (8 voisins de même famille)
# écarte. Une couleur « montrée à côté d'une autre » est une paire de pixels de surface à moins de ce rayon.
CONTACT_REFERENCE_PX = 5
# Deux texels sont au contact en 3D à moins de 3 pas de texel (définition ; un pas : distance 3D médiane entre
# texels voisins d'un même îlot, mesurée sur l'atlas traité) : le centre d'un texel rastérisé est à moins d'un pas
# de l'arête de son triangle, donc deux texels de part et d'autre d'une couture sont à moins de 2 pas, plus un pas
# pour l'anisotropie de la paramétrisation (un îlot étiré a, dans une direction, un pas plus long que la médiane).
CONTACT_ATLAS_PAS = 3.0
# Pas de quantification Lab des couleurs de suspects pour l'arbitrage par famille : 2 unités, soit un ΔE76 de
# 1 au plus entre une couleur et le centre de sa case, petit devant `MEME_FAMILLE_DE2000` (budget de calcul).
PAS_LAB_FAMILLES = 2.0
# Plus petit détail qu'une vue résout : 3 px de diamètre (définition). Un pixel n'est « de surface » que si ses
# 8 voisins sont de sa famille, donc un détail plus étroit que 3 px n'a aucun pixel de surface et n'entre pas dans
# la palette ; la projection n'y lit qu'un mélange avec l'entourage. Une vue ne juge donc pas un suspect plus
# petit que sa résolution (contre-preuve du 21/11/2026 : des pupilles de 1,4 px dans la référence, cuites sur
# 31 texels, étaient repeintes à 64 % par la peau voisine).
DETAIL_MINIMAL_PX = 3.0
# Pas d'un gain d'exposition : 1/8 d'IL (≈ 9 % de luminance, moins d'un ΔE2000 de 2 sur un gris moyen). Un gain
# mesuré plus petit que ce pas n'est pas distingué du bruit de la mesure : il n'est pas appliqué.
PAS_GAIN_IL = 0.125
# Points de bord d'îlot traités ensemble dans la recherche des voisins de couture (budget mémoire : ≈ 30 voisins
# par point à 3 pas, 24 octets par paire, soit ≈ 70 Mo par bloc).
BLOC_POINTS_COUTURES = 100_000

# sRGB (IEC 61966-2-1) → XYZ, blanc D65 : mêmes constantes que juge_3d/fidelite.py.
_RGB_VERS_XYZ = np.array(
    [[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]]
)
_BLANC_D65 = np.array([0.95047, 1.0, 1.08883])
# Lumière linéaire de chaque niveau sRGB 8 bits (table de la courbe IEC 61966-2-1 : même résultat que
# `_srgb_to_linear`, sans tableau flottant intermédiaire de la taille de l'atlas).
_LUT_SRGB_VERS_LINEAIRE = _srgb_to_linear(np.arange(256, dtype=np.float32) / 255.0).astype(np.float64)


def _lineaire_vers_lab(lin: np.ndarray) -> np.ndarray:
    """Lumière linéaire sRGB (…, 3) → CIE Lab D65 (même définition que juge_3d/fidelite.py)."""
    xyz = np.asarray(lin, dtype=np.float64) @ _RGB_VERS_XYZ.T / _BLANC_D65
    d = 6.0 / 29.0
    f = np.where(xyz > d ** 3, np.cbrt(np.maximum(xyz, 0.0)), xyz / (3 * d * d) + 4.0 / 29.0)
    return np.stack(
        [116.0 * f[..., 1] - 16.0, 500.0 * (f[..., 0] - f[..., 1]), 200.0 * (f[..., 1] - f[..., 2])], axis=-1
    )


def _u8_vers_lineaire(rgb_u8: np.ndarray) -> np.ndarray:
    a = np.asarray(rgb_u8)
    if a.dtype != np.uint8:
        a = np.clip(np.rint(a), 0, 255).astype(np.uint8)
    return _LUT_SRGB_VERS_LINEAIRE[a]


def _luminance_lineaire(lin: np.ndarray) -> np.ndarray:
    return np.asarray(lin, dtype=np.float64) @ _RGB_VERS_XYZ[1]


def _delta_e2000(lab_a: np.ndarray, lab_b: np.ndarray) -> np.ndarray:
    """ΔE2000 élément par élément ; par blocs de 500 000 couleurs au-delà (budget mémoire : skimage crée une
    trentaine de tableaux temporaires de la taille de l'entrée)."""
    from skimage.color import deltaE_ciede2000

    a, b = np.broadcast_arrays(np.asarray(lab_a, dtype=np.float64), np.asarray(lab_b, dtype=np.float64))
    forme = a.shape[:-1]
    a2, b2 = a.reshape(-1, 3), b.reshape(-1, 3)
    bloc = 500_000
    if len(a2) <= bloc:
        return np.asarray(deltaE_ciede2000(a2, b2), dtype=np.float64).reshape(forme)
    out = np.empty(len(a2), dtype=np.float64)
    for s in range(0, len(a2), bloc):
        out[s:s + bloc] = deltaE_ciede2000(a2[s:s + bloc], b2[s:s + bloc])
    return out.reshape(forme)


def _codes_rgb(rgb_u8: np.ndarray) -> np.ndarray:
    """Couleurs sRGB 8 bits (…, 3) → codes entiers 24 bits (R·2¹⁶ + G·2⁸ + B)."""
    a = np.asarray(rgb_u8).reshape(-1, 3).astype(np.int64)
    return (a[:, 0] << 16) | (a[:, 1] << 8) | a[:, 2]


def _lab_des_codes(codes: np.ndarray, gain: float = 1.0) -> np.ndarray:
    c = np.asarray(codes, dtype=np.int64).reshape(-1)
    rgb = np.stack([(c >> 16) & 255, (c >> 8) & 255, c & 255], axis=1).astype(np.uint8)
    return _lineaire_vers_lab(float(gain) * _u8_vers_lineaire(rgb))


def _de2000_entre_codes(ca: np.ndarray, cb: np.ndarray, ga: float = 1.0, gb: float = 1.0) -> np.ndarray:
    """ΔE2000 entre deux suites de couleurs codées (`_codes_rgb`), gains de lumière linéaire `ga`, `gb` appliqués.
    Calculé une fois par couple distinct : un atlas répète les mêmes couples des millions de fois."""
    ca = np.asarray(ca, dtype=np.int64).reshape(-1)
    cb = np.asarray(cb, dtype=np.int64).reshape(-1)
    if len(ca) == 0:
        return np.zeros(0, dtype=np.float64)
    u, inv = np.unique((ca << 24) | cb, return_inverse=True)
    de = _delta_e2000(_lab_des_codes(u >> 24, ga), _lab_des_codes(u & 0xFFFFFF, gb))
    return de[np.asarray(inv).reshape(-1)]


def _detourer_par_la_bordure(rgb_u8: np.ndarray) -> np.ndarray:
    """Détourage d'une image sans canal alpha utile : le fond est la région de la couleur de la bordure reliée à
    la bordure (`_to_rgba_uint8`). Si cette région couvre TOUT le cadre, il n'y a pas de fond : le sujet remplit le
    cadre (gros plan, sujet de la couleur de sa bordure), toute l'image est sa silhouette. Contre-preuve du
    21/11/2026 : une référence orange opaque sur tout le cadre était déclarée « silhouette vide » et la
    réparation perdue."""
    rgba = _to_rgba_uint8(np.ascontiguousarray(np.asarray(rgb_u8)[..., :3]))
    if not (rgba[..., 3] > 0).any():
        rgba[..., 3] = 255
    return rgba


def _vues_de_reference(ref_rgba: Any) -> list[np.ndarray]:
    """Une image ou une liste d'images (PIL, tableau, chemin) → liste de RGBA uint8 ; les illisibles sont omises.

    Une image sans canal alpha, ou dont l'alpha est opaque partout (rendu sur fond, export qui a aplati le canal),
    ne porte aucun détourage : elle est détourée depuis sa bordure (`_detourer_par_la_bordure`), sinon son fond
    compterait comme une couleur que le sujet montre (contre-preuve du 21/11/2026 : un fond gris opaque
    acquittait les plaques grises mortes).
    """
    if ref_rgba is None:
        return []
    sources = list(ref_rgba) if isinstance(ref_rgba, (list, tuple)) else [ref_rgba]
    vues: list[np.ndarray] = []
    for src in sources:
        try:
            if isinstance(src, (str, Path)):
                with Image.open(src) as im:
                    src = im.copy()
            if isinstance(src, Image.Image):
                avec_alpha = "A" in src.getbands() or "transparency" in src.info
                src = np.asarray(src.convert("RGBA" if avec_alpha else "RGB"), dtype=np.uint8)
            arr = np.asarray(src)
            rgba = _to_rgba_uint8(arr)
            alpha_utile = arr.ndim == 3 and arr.shape[2] == 4 and int(rgba[..., 3].min()) < 255
            if not alpha_utile:
                rgba = _detourer_par_la_bordure(rgba)
            vues.append(rgba)
        except Exception:
            continue
    return vues


def _paires_de_contact(lab: np.ndarray, surface: np.ndarray, fg: np.ndarray) -> np.ndarray:
    """Paires de couleurs (Lab, Lab) que la vue montre AU CONTACT : deux pixels de surface de familles différentes
    à moins de `CONTACT_REFERENCE_PX` l'un de l'autre. Rend un tableau (M, 6), les deux sens de chaque paire."""
    hh, ww = surface.shape
    bord = fg & ~surface
    if not bord.any() or not surface.any():
        return np.zeros((0, 6), dtype=np.float64)
    r = CONTACT_REFERENCE_PX
    noyau = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    cand = surface & (cv2.dilate(bord.astype(np.uint8), noyau) > 0)
    paires: list[np.ndarray] = []
    for dy in range(0, r + 1):
        for dx in range(-r, r + 1):
            if (dy == 0 and dx <= 0) or dy * dy + dx * dx > r * r:
                continue
            ys_p, ys_q = slice(0, hh - dy), slice(dy, hh)
            xs_p, xs_q = slice(max(0, -dx), ww - max(0, dx)), slice(max(0, dx), ww - max(0, -dx))
            m = (cand[ys_p, xs_p] | cand[ys_q, xs_q]) & surface[ys_p, xs_p] & surface[ys_q, xs_q]
            if not m.any():
                continue
            a, b = lab[ys_p, xs_p][m], lab[ys_q, xs_q][m]
            diff = _delta_e2000(a, b) > MEME_FAMILLE_DE2000
            if diff.any():
                paires.append(np.concatenate([a[diff], b[diff]], axis=1))
                paires.append(np.concatenate([b[diff], a[diff]], axis=1))
    if not paires:
        return np.zeros((0, 6), dtype=np.float64)
    return np.unique(np.round(np.concatenate(paires, axis=0) * 2.0) / 2.0, axis=0)


def _contextes_montres(lab_c: np.ndarray, lab_n: np.ndarray, paires: np.ndarray) -> np.ndarray:
    """Pour chaque couple (couleur C, voisine N) : la référence montre-t-elle C au contact de N ?
    (une paire de contact à ΔE2000 <= `MEME_FAMILLE_DE2000` sur ses deux couleurs)."""
    from scipy.spatial import cKDTree

    n = len(lab_c)
    if n == 0 or len(paires) == 0:
        return np.zeros(n, dtype=bool)
    q = np.round(np.concatenate([lab_c, lab_n], axis=1) * 2.0) / 2.0
    uq, inv = np.unique(q, axis=0, return_inverse=True)
    k = min(VOISINES_PALETTE, len(paires))
    _, idx = cKDTree(paires).query(uq, k=k)
    idx = np.asarray(idx).reshape(len(uq), k)
    cand = paires[idx]
    de_c = _delta_e2000(np.repeat(uq[:, None, :3], k, axis=1), cand[..., :3])
    de_n = _delta_e2000(np.repeat(uq[:, None, 3:], k, axis=1), cand[..., 3:])
    ok = ((de_c <= MEME_FAMILLE_DE2000) & (de_n <= MEME_FAMILLE_DE2000)).any(axis=1)
    return ok[np.asarray(inv).reshape(-1)]


def _couleurs_avec_contexte(lab_q: np.ndarray, paires: np.ndarray | None) -> np.ndarray:
    """La référence montre-t-elle chaque couleur au contact d'AU MOINS une autre famille ? Sinon (elle ne la
    montre que seule : une vue d'une seule couleur, une pièce isolée), elle ne dit pas à côté de quoi cette
    couleur se trouve, et un contact de l'atlas ne peut pas la contredire."""
    lab_q = np.asarray(lab_q, dtype=np.float64).reshape(-1, 3)
    if paires is None or len(paires) == 0 or len(lab_q) == 0:
        return np.zeros(len(lab_q), dtype=bool)
    premieres = np.unique(paires[:, :3], axis=0)
    return _ecart_a_la_palette(lab_q, premieres) <= MEME_FAMILLE_DE2000


def _palette_de_surface(vues: list[np.ndarray]) -> dict[str, Any]:
    """Couleurs que le sujet montre en SURFACE dans ses vues de référence, en CIE Lab.

    Un pixel de la silhouette (alpha > 0,5) est « de surface » si ses 8 voisins sont dans la silhouette et de la
    même famille que lui (ΔE2000 <= `MEME_FAMILLE_DE2000`) : une bande d'antialiasing entre deux aplats, un
    contour d'un ou deux pixels n'en est pas. La vue est lue telle quelle, encre comprise : un trait d'encre de
    3 px ou plus est une couleur que le dessin montre, et l'arbitre ne juge pas contre une autre image que celle du
    sujet. Le travail se fait en lumière linéaire réduite par moyenne de surface à `COTE_ANALYSE_PALETTE` px au
    plus.

    Rend `lab` (couleurs uniques au demi-point Lab), `paires` (couleurs montrées au contact l'une de l'autre,
    `_paires_de_contact`, (M, 6)), `luminance_mediane` de la silhouette (lumière linéaire), `cotes_silhouettes_px`
    (plus grand côté du cadre de chaque silhouette lue, à l'échelle d'analyse : la résolution de la vue), le
    nombre de vues lues et de pixels de surface, ou `lab = None` avec le motif.
    """
    labs: list[np.ndarray] = []
    lums: list[np.ndarray] = []
    paires_vues: list[np.ndarray] = []
    cotes: list[float] = []
    motifs: list[str] = []
    for i, rgba in enumerate(vues):
        alpha = rgba[..., 3].astype(np.float32) / 255.0
        if not (alpha > 0.5).any():
            motifs.append(f"vue {i} : silhouette vide (alpha nul partout)")
            continue
        lin = _u8_vers_lineaire(rgba[..., :3]).astype(np.float32)
        h, w = alpha.shape
        f = COTE_ANALYSE_PALETTE / float(max(h, w))
        if f < 1.0:
            taille = (max(3, int(round(w * f))), max(3, int(round(h * f))))
            lin = cv2.resize(lin, taille, interpolation=cv2.INTER_AREA)
            alpha = cv2.resize(alpha, taille, interpolation=cv2.INTER_AREA)
        fg = alpha > 0.5
        if not fg.any():
            motifs.append(f"vue {i} : silhouette plus petite qu'un pixel à l'échelle d'analyse")
            continue
        lab = _lineaire_vers_lab(lin)
        surface = fg.copy()
        surface[0, :] = surface[-1, :] = surface[:, 0] = surface[:, -1] = False
        hh, ww = fg.shape
        centre = lab[1:-1, 1:-1]
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                voisin = lab[1 + dy : hh - 1 + dy, 1 + dx : ww - 1 + dx]
                fg_v = fg[1 + dy : hh - 1 + dy, 1 + dx : ww - 1 + dx]
                meme = fg_v & (_delta_e2000(centre, voisin) <= MEME_FAMILLE_DE2000)
                surface[1:-1, 1:-1] &= meme
        lums.append(_luminance_lineaire(lin[fg]))
        ys, xs = np.nonzero(fg)
        cotes.append(float(max(xs.max() - xs.min() + 1, ys.max() - ys.min() + 1)))
        if surface.any():
            labs.append(lab[surface])
            paires_vues.append(_paires_de_contact(lab, surface, fg))
        else:
            motifs.append(f"vue {i} : aucun pixel de surface (silhouette trop petite ou toute en bords)")
    if not labs:
        return {"lab": None, "paires": None, "luminance_mediane": None, "vues": len(vues), "vues_lues": 0,
                "pixels_de_surface": 0, "cotes_silhouettes_px": cotes,
                "motif": "; ".join(motifs) or "aucune vue de référence"}
    pal = np.concatenate(labs, axis=0)
    pal_u = np.unique(np.round(pal * 2.0) / 2.0, axis=0)
    paires = np.unique(np.concatenate(paires_vues, axis=0), axis=0) if paires_vues else np.zeros((0, 6))
    lum_all = np.concatenate(lums)
    return {"lab": pal_u, "paires": paires, "luminance_mediane": float(np.median(lum_all)), "vues": len(vues),
            "vues_lues": len(labs), "pixels_de_surface": int(len(pal)), "couleurs": int(len(pal_u)),
            "paires_de_contact": int(len(paires)), "cotes_silhouettes_px": cotes,
            "motif": "; ".join(motifs) or None}


def _ecart_a_la_palette(lab_q: np.ndarray, palette_lab: np.ndarray) -> np.ndarray:
    """ΔE2000 de chaque couleur de `lab_q` (N, 3) à la plus proche couleur de la palette."""
    from scipy.spatial import cKDTree

    if len(lab_q) == 0:
        return np.zeros(0, dtype=np.float64)
    k = min(VOISINES_PALETTE, len(palette_lab))
    _, idx = cKDTree(palette_lab).query(lab_q, k=k)
    if k == 1:
        idx = np.asarray(idx).reshape(-1, 1)
    de = _delta_e2000(np.repeat(lab_q[:, None, :], k, axis=1), palette_lab[idx])
    return de.min(axis=1)


# Domaine de recherche du gain d'exposition par la palette : ±2 IL (un facteur 4 sur la lumière) par pas de
# `PAS_GAIN_IL`. Au-delà de ±2 IL, la vue et l'atlas ne montrent plus la même scène lumineuse : une borne atteinte
# est rapportée et le gain n'est pas appliqué.
GAIN_PALETTE_IL = np.arange(-2.0, 2.0 + 1e-9, PAS_GAIN_IL)
TEXELS_ECHANTILLON_GAIN = 20_000      # échantillon régulier : budget de calcul (33 gains × 20 000 × 32 voisines)


def _gain_par_la_palette(lin_surs: np.ndarray, palette_lab: np.ndarray) -> tuple[float | None, dict[str, Any]]:
    """Gain d'exposition sans correspondance : celui qui explique le mieux les texels non suspects par des
    couleurs que le sujet montre (médiane minimale de leur ΔE2000 à la palette).

    Un rapport de luminances médianes (vue / atlas) supposerait que la vue et l'atlas montrent les mêmes
    matières dans les mêmes proportions : faux pour plusieurs vues ou pour un atlas qui porte aussi le dos
    (écarté par la mesure, test « plusieurs vues » du 21/11/2026 : gain 0,38 au lieu de 1).
    """
    lin_surs = np.asarray(lin_surs, dtype=np.float64).reshape(-1, 3)
    if len(lin_surs) < TEXELS_MINIMAUX_GAIN:
        return None, {"gain": None, "motif": f"moins de {TEXELS_MINIMAUX_GAIN} texels non suspects"}
    ech = lin_surs[:: max(1, len(lin_surs) // TEXELS_ECHANTILLON_GAIN)]
    medianes = np.array(
        [float(np.median(_ecart_a_la_palette(_lineaire_vers_lab(ech * (2.0 ** il)), palette_lab)))
         for il in GAIN_PALETTE_IL]
    )
    i = int(np.argmin(medianes))
    if i in (0, len(GAIN_PALETTE_IL) - 1):
        return None, {"gain": None, "il": float(GAIN_PALETTE_IL[i]), "ecart_median": round(float(medianes[i]), 3),
                      "motif": "borne du domaine de recherche atteinte : gain non mesuré, couleurs comparées "
                               "telles quelles"}
    g = float(2.0 ** GAIN_PALETTE_IL[i])
    return g, {"gain": round(g, 4), "il": float(GAIN_PALETTE_IL[i]), "ecart_median": round(float(medianes[i]), 3),
               "motif": None}


def _gain_par_correspondance(
    al: dict[str, Any], rgb_tex: np.ndarray, texels: np.ndarray, pos_uv: np.ndarray, *, verifier: bool,
) -> tuple[float | None, dict[str, Any]]:
    """Gain de lumière linéaire qui amène les texels VUS vers la couleur que la référence recalée montre à leur
    projection (rapport des luminances médianes sur les mêmes points : mêmes matières, mêmes proportions).

    `texels` : masque des texels candidats (au plus 200 000 pris à pas régulier). Avec `verifier`, le gain n'est
    retenu que s'il dépasse `PAS_GAIN_IL` et s'il rapproche les texels vus de la référence (ΔE2000 médian plus
    petit après qu'avant) : c'est la preuve qu'il corrige une exposition et pas une matière.
    """
    flat = np.flatnonzero(texels.ravel())
    ech = flat[:: max(1, len(flat) // 200_000)]
    vus, _, ref_c = _texels_vus(al, pos_uv.reshape(-1, 3)[ech])
    det: dict[str, Any] = {"gain": None, "texels_vus": int(vus.sum()), "motif": None}
    if int(vus.sum()) < TEXELS_MINIMAUX_GAIN:
        det["motif"] = f"moins de {TEXELS_MINIMAUX_GAIN} texels vus : gain non mesuré"
        return None, det
    rgb_m = rgb_tex.reshape(-1, 3)[ech][vus]
    rgb_r = np.asarray(ref_c[vus])
    y_m = float(np.median(_luminance_lineaire(_u8_vers_lineaire(rgb_m))))
    y_r = float(np.median(_luminance_lineaire(_u8_vers_lineaire(rgb_r))))
    if not (y_m > 0.0 and y_r > 0.0):
        det["motif"] = "luminance médiane nulle : gain non mesuré"
        return None, det
    g = y_r / y_m
    det["gain_mesure"] = round(g, 4)
    det["il"] = round(float(np.log2(g)), 4)
    if not verifier:
        det["gain"] = round(g, 4)
        return g, det
    if abs(float(np.log2(g))) < PAS_GAIN_IL:
        det["motif"] = f"gain sous le pas de {PAS_GAIN_IL} IL : aucune exposition à corriger"
        return None, det
    cm, cr = _codes_rgb(rgb_m), _codes_rgb(rgb_r)
    avant = float(np.median(_de2000_entre_codes(cm, cr)))
    apres = float(np.median(_de2000_entre_codes(cm, cr, ga=g)))
    det.update(ecart_median_avant=round(avant, 3), ecart_median_apres=round(apres, 3))
    if not apres < avant:
        det["motif"] = "le gain n'approche pas les texels vus de la référence : rien n'est corrigé"
        return None, det
    det["gain"] = round(g, 4)
    return g, det


def _alignements_reference(
    j: dict[str, Any], blob: bytes, rgb_tex: np.ndarray, ref_rgba_u8: np.ndarray, target_tex_idx: int,
) -> tuple[list[dict[str, Any]], str | None]:
    """Vues où la référence (première vue, lue telle quelle) se recale sur le maillage, comme pour la projection
    de face : l'orientation canonique, et le flanc opposé (référence miroir) si cette orientation est un profil."""
    try:
        import pbr_highres_refiner as phr

        fg_ref = ref_rgba_u8[..., 3] > 128
        if not fg_ref.any():
            return [], "référence sans silhouette"
        maillage = _maillage_de_la_texture(j, blob, target_tex_idx)
        if maillage is None:
            return [], "maillage de moins de 120 sommets ou faces : la vue ne se recale pas"
        verts, faces, uvs = maillage
        deg = _vue_canonique(verts, faces, uvs, rgb_tex, fg_ref)
        if deg is None:
            return [], "aucune orientation canonique (0°, ±90°, 180°) ne lit la silhouette de la référence"
        ref_rgb = ref_rgba_u8[..., :3]
        v_norms = phr.compute_welded_vertex_normals(verts, faces)
        vues: list[dict[str, Any]] = []
        al, iou = _aligner_vue(verts, faces, uvs, v_norms, rgb_tex, fg_ref, ref_rgb, float(deg), False)
        if al is None:
            return [], (f"silhouettes non superposables à {deg}° (recouvrement {iou:.3f} < "
                        f"{RECOUVREMENT_MINIMAL_VUE})")
        vues.append(al)
        if abs(deg) == 90:
            al2, _ = _aligner_vue(verts, faces, uvs, v_norms, rgb_tex, fg_ref, ref_rgb, float(-deg), True)
            if al2 is not None:
                vues.append(al2)
        return vues, None
    except Exception as exc:
        return [], f"recalage impossible ({type(exc).__name__}: {str(exc)[:120]})"


def _texels_vus(al: dict[str, Any], pos: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Pour des positions 3D (N, 3) : (vus, poids de confiance, couleur sRGB de la référence recalée)."""
    vr = _rot_y_arr(np.ascontiguousarray(pos, dtype=np.float32), al["deg"])
    R, scale, center, span = al["R"], al["scale"], al["center"], al["span"]
    px = np.floor((vr[:, 0] - center[0]) * scale + R * 0.5).astype(np.int64)
    py = np.floor(-(vr[:, 1] - center[1]) * scale + R * 0.5).astype(np.int64)
    dedans = (px >= 0) & (px < R) & (py >= 0) & (py < R)
    pxc, pyc = np.clip(px, 0, R - 1), np.clip(py, 0, R - 1)
    devant = vr[:, 2] >= al["zbuf"][pyc, pxc] - PROFONDEUR_VISIBLE_PROJECTION * span
    poids = al["w_conf"][pyc, pxc] * (al["mask_aligned"][pyc, pxc] > 0)
    vus = dedans & devant & (poids > 0.0)
    return vus, np.where(vus, poids, 0.0), al["ref_aligned"][pyc, pxc]


def _pas_de_texel_3d(pos_uv: np.ndarray, uv_mask: np.ndarray) -> float | None:
    """Distance 3D médiane entre deux texels voisins (horizontaux ou verticaux) des îlots : le pas de texel.
    Mesurée sur au plus 1 000 000 de couples pris à pas régulier (budget mémoire)."""
    d: list[np.ndarray] = []
    pf = pos_uv.reshape(-1, 3)
    h, w = uv_mask.shape
    for m, off in ((uv_mask[:, :-1] & uv_mask[:, 1:], (0, 1)), (uv_mask[:-1] & uv_mask[1:], (1, 0))):
        ys, xs = np.nonzero(m)
        if not len(ys):
            continue
        pas_e = max(1, len(ys) // 1_000_000)
        ys, xs = ys[::pas_e], xs[::pas_e]
        a = pf[ys * w + xs].astype(np.float64)
        b = pf[(ys + off[0]) * w + xs + off[1]].astype(np.float64)
        d.append(np.linalg.norm(a - b, axis=1))
    if not d:
        return None
    v = np.concatenate(d)
    v = v[v > 0.0]
    return float(np.median(v)) if len(v) else None


def _diagonale_3d(pos_uv: np.ndarray, uv_mask: np.ndarray) -> float | None:
    """Diagonale du cadre 3D des texels d'îlots (par blocs de lignes : pas de copie de la taille de l'atlas)."""
    lo = np.full(3, np.inf)
    hi = np.full(3, -np.inf)
    for r0 in range(0, uv_mask.shape[0], 256):
        m = uv_mask[r0:r0 + 256]
        if m.any():
            p = pos_uv[r0:r0 + 256][m]
            lo = np.minimum(lo, p.min(axis=0))
            hi = np.maximum(hi, p.max(axis=0))
    if not np.isfinite(lo).all():
        return None
    dg = float(np.linalg.norm(hi - lo))
    return dg if dg > 0.0 else None


def _decalage(h: int, w: int, dy: int, dx: int) -> tuple[tuple[slice, slice], tuple[slice, slice]]:
    """Tranches (p, q) telles que q = p + (dy, dx), dy >= 0."""
    return ((slice(0, h - dy), slice(max(0, -dx), w - max(0, dx))),
            (slice(dy, h), slice(max(0, dx), w - max(0, -dx))))


class _Unions:
    """Composantes connexes construites arête par arête, par blocs (union-find vectorisé) : la mémoire ne croît
    pas avec le nombre total d'arêtes (contre-preuve du 21/11/2026 : 38 millions d'arêtes de couture
    matérialisées d'un coup sur un sujet entièrement sombre, 7,6 Go)."""

    def __init__(self, n: int) -> None:
        self.racine = np.arange(n, dtype=np.int64)

    def unir(self, i: np.ndarray, j: np.ndarray) -> None:
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components

        if len(i) == 0:
            return
        r = self.racine
        a, b = r[i], r[j]
        k = a != b
        if not k.any():
            return
        a, b = a[k], b[k]
        u, inv = np.unique(np.concatenate([a, b]), return_inverse=True)
        inv = np.asarray(inv).reshape(-1)
        m = len(u)
        g = coo_matrix((np.ones(len(a), dtype=np.int8), (inv[:len(a)], inv[len(a):])), shape=(m, m))
        n_c, cc = connected_components(g, directed=False)
        premier = np.unique(cc, return_index=True)[1]       # u est trié : le premier de chaque composante est
        rep = np.empty(n_c, dtype=np.int64)                  # sa plus petite racine, qui devient la racine
        rep[cc[premier]] = u[premier]
        r[u] = rep[cc]
        r[:] = r[r]

    def etiquettes(self) -> tuple[np.ndarray, int]:
        u, inv = np.unique(self.racine, return_inverse=True)
        return np.asarray(inv).reshape(-1).astype(np.int64), int(len(u))


def _plages_et_contacts(
    codes_s: np.ndarray,
    suspects: np.ndarray,
    uv_mask: np.ndarray,
    pos_uv: np.ndarray | None,
    nrm_uv: np.ndarray | None,
) -> tuple[np.ndarray, int, np.ndarray, np.ndarray, dict[str, Any]]:
    """Plages de suspects et contacts avec la matière non suspecte.

    Une PLAGE est un ensemble connexe de texels suspects où deux voisins sont de la même famille de couleur
    (ΔE2000 <= `MEME_FAMILLE_DE2000`) ; deux texels sont voisins s'ils le sont dans l'atlas (8-connexité) ou, de
    part et d'autre d'une couture, à moins de `CONTACT_ATLAS_PAS` pas de texel en 3D sur la même face (normales
    d'accord) : un vêtement découpé en milliers d'îlots par le générateur redevient une seule surface. Un CONTACT
    est un couple (suspect, texel non suspect) voisin au même sens. `codes_s` : couleurs des suspects
    (`_codes_rgb`), dans l'ordre de `np.flatnonzero(suspects)`.

    Les arêtes sont traitées par blocs et réunies au fur et à mesure (`_Unions`) : la mémoire suit le nombre de
    suspects, pas le nombre d'arêtes.

    Rend (plage de chaque suspect, nombre de plages, suspects des contacts, indices plats des voisins, détail).
    """
    from scipy.spatial import cKDTree

    h, w = suspects.shape
    n = int(suspects.sum())
    look = np.full((h, w), -1, dtype=np.int64)
    look[suspects] = np.arange(n, dtype=np.int64)
    ok = uv_mask & ~suspects
    unions = _Unions(n)
    ct_i: list[np.ndarray] = []
    ct_f: list[np.ndarray] = []
    aretes_atlas = 0

    def _unir_meme_famille(i: np.ndarray, j: np.ndarray) -> int:
        if len(i) == 0:
            return 0
        garde = _de2000_entre_codes(codes_s[i], codes_s[j]) <= MEME_FAMILLE_DE2000
        unions.unir(i[garde], j[garde])
        return int(garde.sum())

    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        (yp, xp), (yq, xq) = _decalage(h, w, dy, dx)
        sp, sq = suspects[yp, xp], suspects[yq, xq]
        m = sp & sq
        aretes_atlas += _unir_meme_famille(look[yp, xp][m], look[yq, xq][m])
        # (suspect en p, voisin non suspect en q) puis l'inverse ; indice plat du voisin : coordonnées dans la
        # tranche + origine de sa tranche.
        for m1, l_s, ys0, xs0 in ((sp & ok[yq, xq], look[yp, xp], yq, xq), (sq & ok[yp, xp], look[yq, xq], yp, xp)):
            if not m1.any():
                continue
            yy, xx = np.nonzero(m1)
            ct_i.append(l_s[m1])
            ct_f.append((yy + ys0.start) * w + (xx + xs0.start))

    detail: dict[str, Any] = {"pas_de_texel_3d": None, "rayon_contact_3d": None, "aretes_dans_l_atlas": aretes_atlas,
                              "aretes_entre_ilots": 0, "contacts_entre_ilots": 0}
    pas = _pas_de_texel_3d(pos_uv, uv_mask) if pos_uv is not None else None
    if pas:
        rayon = CONTACT_ATLAS_PAS * pas
        detail.update(pas_de_texel_3d=round(pas, 7), rayon_contact_3d=round(rayon, 7))
        interieur = cv2.erode(uv_mask.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        bord = uv_mask & ~interieur                       # seuls les texels de bord d'îlot touchent une couture
        sb, ob = suspects & bord, ok & bord
        del interieur, bord
        if sb.any():
            ps = pos_uv[sb].astype(np.float64)
            ids_s = look[sb]
            ns = nrm_uv[sb].astype(np.float32) if nrm_uv is not None else None
            arbre = cKDTree(ps)
            for c0 in range(0, len(ps), BLOC_POINTS_COUTURES):
                c1 = min(len(ps), c0 + BLOC_POINTS_COUTURES)
                sdm = cKDTree(ps[c0:c1]).sparse_distance_matrix(arbre, rayon, output_type="ndarray")
                gi = sdm["i"].astype(np.int64) + c0
                gj = sdm["j"].astype(np.int64)
                del sdm
                k = gi < gj
                gi, gj = gi[k], gj[k]
                if ns is not None and len(gi):
                    k = (ns[gi] * ns[gj]).sum(axis=1) > 0.0
                    gi, gj = gi[k], gj[k]
                detail["aretes_entre_ilots"] += _unir_meme_famille(ids_s[gi], ids_s[gj])
            del arbre
            if ob.any():
                fo = np.flatnonzero(ob.ravel())
                dist, k = cKDTree(pos_uv[ob].astype(np.float64)).query(ps, k=1, distance_upper_bound=rayon)
                hit = np.isfinite(dist)
                if ns is not None and hit.any():
                    n_o = nrm_uv.reshape(-1, 3)[fo[k[hit]]].astype(np.float32)
                    hit[hit] = (ns[hit] * n_o).sum(axis=1) > 0.0
                ct_i.append(ids_s[hit])
                ct_f.append(fo[k[hit]])
                detail["contacts_entre_ilots"] = int(hit.sum())

    plage, n_pl = unions.etiquettes()
    vide = np.zeros(0, dtype=np.int64)
    return (plage, n_pl, np.concatenate(ct_i).astype(np.int64) if ct_i else vide,
            np.concatenate(ct_f).astype(np.int64) if ct_f else vide, detail)


def _voisinage_de_famille(lab_fam: np.ndarray, plage_fam: np.ndarray) -> Any:
    """Matrice creuse A (familles × familles) : A[b, b'] = 1 si b et b' sont dans la même plage et de la même
    famille de couleur (ΔE2000 <= `MEME_FAMILLE_DE2000`), diagonale comprise. Un vote recueilli sur b' compte
    pour b : l'invisible suit le visible de sa plage, mais seulement pour une couleur de sa famille (pas de
    chaîne : un pont de mélange entre un noir et un gris rattache les deux à une plage, il ne mêle pas leurs
    votes)."""
    from scipy.sparse import csr_matrix

    n_fam = len(plage_fam)
    rows = [np.arange(n_fam, dtype=np.int64)]
    cols = [np.arange(n_fam, dtype=np.int64)]
    ordre = np.argsort(plage_fam, kind="stable")
    _, debut, compte = np.unique(plage_fam[ordre], return_index=True, return_counts=True)
    budget = 2_000_000                                  # couples évalués par bloc (budget mémoire)
    for d0, c in zip(debut, compte):
        if c < 2:
            continue
        ids = ordre[d0:d0 + c]
        pas_l = max(1, budget // int(c))
        for r0 in range(0, int(c), pas_l):
            ri = ids[r0:r0 + pas_l]
            de = _delta_e2000(lab_fam[ri][:, None, :], lab_fam[ids][None, :, :])
            a, b = np.nonzero(de <= MEME_FAMILLE_DE2000)
            garde = ri[a] != ids[b]
            rows.append(ri[a][garde])
            cols.append(ids[b][garde])
    r, c = np.concatenate(rows), np.concatenate(cols)
    return csr_matrix((np.ones(len(r), dtype=np.float64), (r, c)), shape=(n_fam, n_fam))


def _arbitrer_suspects(
    rgb_tex: np.ndarray,
    uv_mask: np.ndarray,
    suspects: np.ndarray,
    pos_uv: np.ndarray | None,
    nrm_uv: np.ndarray | None,
    palette: dict[str, Any] | None,
    alignements: list[dict[str, Any]],
) -> tuple[np.ndarray, dict[str, Any], dict[str, np.ndarray] | None]:
    """Décide quels texels suspects repeindre, FAMILLE DE COULEUR par famille dans chaque plage.

    Unité de décision. Les suspects sont groupés en plages (`_plages_et_contacts` : connexes dans l'atlas et à
    travers les coutures, de proche en proche dans la même famille de couleur), puis, dans chaque plage, en
    familles (cases Lab de `PAS_LAB_FAMILLES`). La décision d'une famille recueille les preuves de toutes les
    familles de sa plage à moins de `MEME_FAMILLE_DE2000` d'elle (`_voisinage_de_famille`). Écarté par la mesure
    (contre-preuve du 21/11/2026) : décider par composante UV entière repeignait 99,5 % d'un vêtement noir collé
    à une plaque morte plus grande, et gardait une plaque morte collée à un vêtement plus grand.

    Résolution. Une vue ne juge pas une plage plus petite que `DETAIL_MINIMAL_PX` de ses pixels (diamètre du
    disque de même aire, aire = texels × pas de texel 3D²) : elle ne peut ni la montrer en surface ni la lire
    sans mélange. L'échelle de la projection est celle du recalage ; celle de la palette, sans recalage, en est
    une borne basse (plus grand côté de la silhouette / diagonale 3D du sujet, que nulle vue ne dépasse).

    1. Projection (si la référence se recale sur le maillage) : chaque texel suspect VU depuis la vue de la
       référence vote « repeindre » si sa couleur n'est pas de la famille de celle que la référence montre à sa
       projection (ΔE2000 > `MEME_FAMILLE_DE2000`), « garder » sinon, pondéré par la confiance du recalage.
       L'exposition est corrigée par le gain de lumière linéaire mesuré sur les texels vus non suspects
       (`_gain_par_correspondance`). Une famille est repeinte si « repeindre » l'emporte strictement. Un texel
       repeint sur cette preuve prend la couleur que la référence montre à sa projection (ramenée à l'exposition
       de l'atlas), mêlée au remplissage du voisinage selon la confiance du recalage : repeindre ne l'éloigne
       jamais de ce que la référence montre (contre-preuve du 21/11/2026 : un trou noir que la référence montre
       gris sombre, rempli par l'orange voisin, passait de ΔE2000 19,3 à 38,8).
    2. Palette (famille qu'aucune vue ne juge), couleurs corrigées du gain mesuré par `_gain_par_la_palette` :
       (a) une couleur qu'aucune vue ne montre en surface est repeinte ;
       (b) une couleur montrée doit l'être DANS SON CONTEXTE : chaque contact de la famille avec la matière non
           suspecte voisine (couleur N) témoigne « montré » si la référence montre la couleur au contact de N
           (`_paires_de_contact`), « non montré » sinon. Un contact s'abstient : si N est de la même famille que
           le suspect (un contact avec soi n'est pas un contexte : la frange non suspecte d'un trou noir grainé
           l'acquittait, contre-preuve du 21/11/2026) ; si N n'est montrée par aucune vue (rien à comparer) ; si
           la référence ne montre la couleur du suspect au contact d'aucune autre famille (elle ne dit pas à côté
           de quoi elle se trouve). « Non montré » l'emportant strictement, la famille est repeinte. Sans contact
           mesurable, la couleur montrée suffit à garder.
    3. Ni l'une ni l'autre : gardée, sans preuve.

    Rend (texels à repeindre, rapport, cibles de la projection : `indices` plats, `rgb` (N, 3) uint8, `poids`).
    """
    n_uv = max(1, int(uv_mask.sum()))
    rapport: dict[str, Any] = {
        "suspects": int(suspects.sum()),
        "suspects_part_aire_uv": round(float(suspects.sum()) / n_uv, 6),
        "unite_de_decision": ("famille de couleur (ΔE2000 <= 11) d'une plage connexe de suspects (îlots UV et "
                              "coutures 3D)"),
        "composantes_suspectes": 0,
        "familles": 0,
        "jugees_par_projection": {"composantes": 0, "repeintes": 0, "texels_vus": 0, "familles": 0,
                                  "texels_peints_d_apres_la_reference": 0},
        "jugees_par_palette": {"composantes": 0, "repeintes": 0, "familles": 0, "couleur_absente": 0,
                               "contexte_absent": 0, "sans_contexte_mesurable": 0, "contacts_montres": 0,
                               "contacts_non_montres": 0, "contacts_sans_temoin": 0,
                               "contacts_avec_sa_propre_famille": 0, "contacts_couleur_sans_contexte_dans_les_vues": 0},
        "sous_la_resolution_de_la_palette": {"composantes": 0, "texels": 0, "px_par_unite": None,
                                             "diametre_minimal_px": DETAIL_MINIMAL_PX, "motif": None},
        "sans_preuve": {"composantes": 0, "texels": 0},
        "suspects_montres_par_la_reference": 0,
        "gain_exposition_palette": None,
        "gain_exposition_projection": [],
    }
    repeindre = np.zeros_like(suspects, dtype=bool)
    if not suspects.any():
        return repeindre, rapport, None

    rgb_flat = rgb_tex.reshape(-1, 3)
    sus_flat = np.flatnonzero(suspects.ravel())
    rgb_s = rgb_flat[sus_flat]
    codes_s = _codes_rgb(rgb_s)
    lin_s = _u8_vers_lineaire(rgb_s)
    del rgb_s

    plage, n_pl, ct_i, ct_f, det_pl = _plages_et_contacts(codes_s, suspects, uv_mask, pos_uv, nrm_uv)
    rapport.update(det_pl)
    rapport["composantes_suspectes"] = n_pl
    rapport["contacts"] = int(len(ct_i))

    # Familles : (plage, case Lab de la couleur), calculées une fois par couleur distincte.
    uc, inv_c = np.unique(codes_s, return_inverse=True)
    q_c = np.floor(_lab_des_codes(uc) / PAS_LAB_FAMILLES + 0.5).astype(np.int64)
    q_c[:, 1:] += 64                                     # a, b ∈ [-128, 128] → cases ∈ [0, 128]
    code_q = (q_c[:, 0] << 16) | (q_c[:, 1] << 8) | q_c[:, 2]
    _, fam = np.unique((plage << 24) | code_q[np.asarray(inv_c).reshape(-1)], return_inverse=True)
    fam = np.asarray(fam).reshape(-1)
    del uc, inv_c, q_c, code_q
    n_fam = int(fam.max()) + 1
    rapport["familles"] = n_fam
    compte = np.bincount(fam, minlength=n_fam).astype(np.float64)
    lin_fam = np.stack([np.bincount(fam, weights=lin_s[:, k], minlength=n_fam) for k in range(3)], axis=1)
    lin_fam /= np.maximum(compte, 1.0)[:, None]
    plage_fam = np.zeros(n_fam, dtype=np.int64)
    plage_fam[fam] = plage
    A = _voisinage_de_famille(_lineaire_vers_lab(lin_fam), plage_fam)

    # Taille de chaque plage : diamètre (unités du modèle) du disque de même aire.
    pas = det_pl.get("pas_de_texel_3d")
    texels_plage = np.bincount(plage, minlength=n_pl).astype(np.float64)
    diam_plage = 2.0 * np.sqrt(texels_plage * float(pas) ** 2 / np.pi) if pas else None

    # 1. Projection
    vote_rep = np.zeros(n_fam, dtype=np.float64)
    vote_garde = np.zeros(n_fam, dtype=np.float64)
    cible_rgb = np.zeros((len(sus_flat), 3), dtype=np.uint8)
    cible_w = np.zeros(len(sus_flat), dtype=np.float32)
    if alignements and pos_uv is not None:
        pos_flat = pos_uv.reshape(-1, 3)
        for al in alignements:
            gain, det_g = _gain_par_correspondance(al, rgb_tex, uv_mask & ~suspects, pos_uv, verifier=False)
            rapport["gain_exposition_projection"].append(det_g.get("gain"))
            g = 1.0 if gain is None else gain
            vus, poids, ref_c = _texels_vus(al, pos_flat[sus_flat])
            px_u = al.get("px_reference_par_unite")
            if diam_plage is not None and px_u:
                vus &= (diam_plage * float(px_u) >= DETAIL_MINIMAL_PX)[plage]
            if not vus.any():
                continue
            rapport["jugees_par_projection"]["texels_vus"] += int(vus.sum())
            iv = np.flatnonzero(vus)
            code_r = _codes_rgb(ref_c[iv])
            vote = _de2000_entre_codes(codes_s[iv], code_r, ga=g) > MEME_FAMILLE_DE2000
            np.add.at(vote_rep, fam[iv], poids[iv] * vote)
            np.add.at(vote_garde, fam[iv], poids[iv] * (~vote))
            # Cible : la couleur de la référence à la projection, ramenée à l'exposition de l'atlas (÷ g).
            meilleur = vote & (poids[iv] > cible_w[iv])
            if meilleur.any():
                im = iv[meilleur]
                lin_r = _u8_vers_lineaire(ref_c[im]) / g
                cible_rgb[im] = np.clip(np.rint(_linear_to_srgb(np.clip(lin_r, 0.0, 1.0)) * 255.0), 0, 255
                                        ).astype(np.uint8)
                cible_w[im] = poids[im].astype(np.float32)
    rep_t, garde_t = A @ vote_rep, A @ vote_garde
    juge_proj = (rep_t + garde_t) > 0.0
    rep_fam = juge_proj & (rep_t > garde_t)

    # 2. Palette et contexte
    reste = ~juge_proj
    juge_pal = np.zeros(n_fam, dtype=bool)
    rp = rapport["jugees_par_palette"]
    sr = rapport["sous_la_resolution_de_la_palette"]
    if reste.any() and palette is not None and palette.get("lab") is not None:
        pal_lab = palette["lab"]
        # Résolution de la palette (borne basse) : plus grand côté de silhouette / diagonale 3D du sujet.
        resolu = np.ones(n_fam, dtype=bool)
        diag = _diagonale_3d(pos_uv, uv_mask) if pos_uv is not None else None
        cotes = [c for c in (palette.get("cotes_silhouettes_px") or []) if c]
        if diam_plage is not None and diag and cotes:
            px_pal = max(cotes) / diag
            sr["px_par_unite"] = round(px_pal, 3)
            resolu = (diam_plage * px_pal >= DETAIL_MINIMAL_PX)[plage_fam]
        else:
            sr["motif"] = "résolution non mesurée (pas de texel 3D ou silhouette inconnus) : la palette juge tout"
        a_juger = reste & resolu
        sous_res = reste & ~resolu
        ok_flat = np.flatnonzero((uv_mask & ~suspects).ravel())
        ech_ok = ok_flat[:: max(1, len(ok_flat) // TEXELS_ECHANTILLON_GAIN)]
        g_mesure, detail_gain = _gain_par_la_palette(_u8_vers_lineaire(rgb_flat[ech_ok]), pal_lab)
        rapport["gain_exposition_palette"] = detail_gain
        g_pal = 1.0 if g_mesure is None else g_mesure
        lab_fam_g = _lineaire_vers_lab(g_pal * lin_fam)
        couleur_montree = _ecart_a_la_palette(lab_fam_g, pal_lab) <= MEME_FAMILLE_DE2000
        paires = palette.get("paires")
        contexte_fam = _couleurs_avec_contexte(lab_fam_g, paires)
        montre_t = np.zeros(n_fam, dtype=np.float64)
        non_montre_t = np.zeros(n_fam, dtype=np.float64)
        if paires is not None and len(ct_i):
            src = fam[ct_i]
            cle = (src << 24) | _codes_rgb(rgb_flat[ct_f])
            uk, inv_k = np.unique(cle, return_inverse=True)
            inv_k = np.asarray(inv_k).reshape(-1)
            u_src = uk >> 24
            lab_un = _lab_des_codes(uk & 0xFFFFFF, g_pal)
            lab_uc = lab_fam_g[u_src]
            meme_u = _delta_e2000(lab_uc, lab_un) <= MEME_FAMILLE_DE2000
            temoin_u = _ecart_a_la_palette(lab_un, pal_lab) <= MEME_FAMILLE_DE2000
            ctx_u = contexte_fam[u_src]
            eval_u = temoin_u & ~meme_u & ctx_u & couleur_montree[u_src]
            montre_u = np.zeros(len(uk), dtype=bool)
            if eval_u.any():
                montre_u[eval_u] = _contextes_montres(lab_uc[eval_u], lab_un[eval_u], paires)
            non_montre_u = eval_u & ~montre_u
            rp["contacts_montres"] = int(montre_u[inv_k].sum())
            rp["contacts_non_montres"] = int(non_montre_u[inv_k].sum())
            rp["contacts_sans_temoin"] = int((~temoin_u & ~meme_u)[inv_k].sum())
            rp["contacts_avec_sa_propre_famille"] = int(meme_u[inv_k].sum())
            rp["contacts_couleur_sans_contexte_dans_les_vues"] = int((temoin_u & ~meme_u & ~ctx_u)[inv_k].sum())
            montre_t = A @ np.bincount(src, weights=montre_u[inv_k].astype(np.float64), minlength=n_fam)
            non_montre_t = A @ np.bincount(src, weights=non_montre_u[inv_k].astype(np.float64), minlength=n_fam)
        mesure = (montre_t + non_montre_t) > 0.0
        contexte_absent = couleur_montree & mesure & (non_montre_t > montre_t)
        rep_pal = ~couleur_montree | contexte_absent
        juge_pal = a_juger
        rep_fam[a_juger] = rep_pal[a_juger]
        rp["couleur_absente"] = int((a_juger & ~couleur_montree).sum())
        rp["contexte_absent"] = int((a_juger & contexte_absent).sum())
        rp["sans_contexte_mesurable"] = int((a_juger & couleur_montree & ~mesure).sum())
        taille_f = np.bincount(fam, minlength=n_fam)
        sr["composantes"] = int((np.bincount(plage_fam, weights=sous_res.astype(np.float64), minlength=n_pl) > 0
                                 ).sum())
        sr["texels"] = int(taille_f[sous_res].sum())

    sans = reste & ~juge_pal
    rep_texel = rep_fam[fam]
    repeindre.ravel()[sus_flat[rep_texel]] = True
    # Frange : un texel non suspect au contact d'une famille repeinte et de la MÊME famille qu'elle est la même
    # matière, que le seuil de suspicion a seulement coupée (grain de cuisson) ; il partage le verdict. Sinon il
    # resterait en mouchetures et nourrirait le remplissage de la couleur du défaut (contre-preuve du 21/11/2026 :
    # trous noirs grainés repeints à 91 %, ΔE2000 médian 47,9 à la référence après remplissage).
    frange = 0
    if len(ct_i) and rep_fam.any():
        src = fam[ct_i]
        rf = rep_fam[src]
        if rf.any():
            src, f_n = src[rf], ct_f[rf]
            cle = (src << 24) | _codes_rgb(rgb_flat[f_n])
            uk, inv_k = np.unique(cle, return_inverse=True)
            meme = (_delta_e2000(_lineaire_vers_lab(lin_fam[uk >> 24]), _lab_des_codes(uk & 0xFFFFFF))
                    <= MEME_FAMILLE_DE2000)[np.asarray(inv_k).reshape(-1)]
            f_m = np.unique(f_n[meme])
            frange = int(len(f_m))
            repeindre.ravel()[f_m] = True
    rapport["frange_de_meme_famille_repeinte"] = frange

    def _plages_ayant(drapeau: np.ndarray) -> int:
        return int((np.bincount(plage_fam, weights=drapeau.astype(np.float64), minlength=n_pl) > 0).sum())

    taille_fam = np.bincount(fam, minlength=n_fam)
    sel = rep_texel & (cible_w > 0.0)
    rapport["jugees_par_projection"].update(
        composantes=_plages_ayant(juge_proj), repeintes=_plages_ayant(juge_proj & rep_fam),
        familles=int(juge_proj.sum()), texels_peints_d_apres_la_reference=int(sel.sum()))
    rp.update(composantes=_plages_ayant(juge_pal), repeintes=_plages_ayant(juge_pal & rep_fam),
              familles=int(juge_pal.sum()))
    rapport["sans_preuve"] = {"composantes": _plages_ayant(sans), "texels": int(taille_fam[sans].sum())}
    rapport["suspects_montres_par_la_reference"] = int(taille_fam[(juge_proj | juge_pal) & ~rep_fam].sum())
    cibles = None
    if sel.any():
        cibles = {"indices": sus_flat[sel], "rgb": cible_rgb[sel], "poids": cible_w[sel]}
    return repeindre, rapport, cibles


def reparer_texels_noirs_hors_grille_glb(
    glb_path: str | Path,
    ref_rgba: Any = None,
    *,
    cartoon_mode: bool | None = None,
    allow_front_projection: bool = True,
    heal_grey_occlusion: bool = True,
    ecrire: bool = True,
) -> dict[str, Any]:
    """Répare la texture de base d'un GLB sur preuve, puis vérifie normales / doubleSided / AO.

    `ecrire=False` : diagnostic, tout est mesuré et rapporté, le fichier n'est pas réécrit.

    `ref_rgba` : une vue de référence ou une liste de vues (la première est la vue de face, celle que la
    projection de face recale) ; images PIL, tableaux ou chemins.

    1. Gouttière : un texel hors des îlots UV n'est couvert par aucun triangle, il n'est jamais vu ; s'il est
       quasi noir près d'un îlot, toute la gouttière prend la couleur du texel d'îlot le plus proche (la
       couverture est la preuve, pas la couleur).
    2. Texels suspects dans les îlots : quasi-noirs (`max(R,G,B) <= 10`) et, si `heal_grey_occlusion`, « gris
       d'occlusion » (`_detecter_zones_grises_occlusion_6d`). Un suspect n'est repeint que si la référence le
       prouve faux (`_arbitrer_suspects` : projection sur la vue recalée, sinon palette de surface des vues).
       Sans référence lisible, rien n'est repeint dans les îlots : une couleur sombre ou neutre peut être une
       matière réelle (banc du 21/11/2026 : un haut noir repeint en peau). Loi : une couleur que le sujet
       montre n'est pas un défaut.
    3. Style dessiné avec référence (`cartoon_mode` et `allow_front_projection`) : gain d'exposition mesuré sur
       les texels que la vue recalée voit, puis projection de la vue de face (`_align_and_project_cartoon_front_uv`,
       rapportée dans `repeint.projection_de_face`).
    4. Orientation globale des normales sur l'enveloppe externe, `doubleSided = True` si une coque fine ou mixte
       est présente, `occlusionTexture.strength <= 0.35` et ORM mat en style dessiné.

    Le dictionnaire rendu porte `repeint` : texels repeints dans les îlots, leur part de l'aire UV, la preuve
    utilisée (`projection_de_la_reference`, `palette_de_la_reference`, les deux, ou None), le motif quand rien ne
    pouvait être prouvé, le détail de l'arbitrage et la gouttière remplie.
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

    vues_ref = _vues_de_reference(ref_rgba)
    ref_arr_rgba: np.ndarray | None = vues_ref[0] if vues_ref else None
    ref_mostly_black = False
    ref_black_ratio = 0.0
    if ref_arr_rgba is not None:
        fg_r = ref_arr_rgba[..., 3] > 64
        if fg_r.any():
            rgb_r = ref_arr_rgba[..., :3][fg_r]
        else:
            rgb_r = ref_arr_rgba[..., :3].reshape(-1, 3)
        if len(rgb_r) > 0:
            # Indicateur rapporté seulement (il ne décide plus rien) : part de pixels quasi noirs de la vue de face.
            ref_black_ratio = float((rgb_r.max(axis=1) < 18).mean())
            ref_mostly_black = ref_black_ratio >= 0.25

    replaced_images: dict[int, bytes] = {}
    repaired_black_texels = 0
    black_ratio_before = 0.0
    black_ratio_after = 0.0
    exposure_aligned = False
    exposure_gain = 1.0
    front_projected = False
    sil_iou = 0.0
    repeint: dict[str, Any] = {
        "texels": 0, "part_aire_uv": 0.0, "preuve": None, "motif": None, "gouttiere_remplie": 0,
        "vues_de_reference": len(vues_ref), "arbitrage": [],
    }
    palette: dict[str, Any] | None = None
    if vues_ref:
        palette = _palette_de_surface(vues_ref)
        repeint["palette"] = {k: v for k, v in palette.items() if k not in ("lab", "paires")}
    texels_uv_total = 0
    preuves_utilisees: set[str] = set()
    motifs_refus: list[str] = []

    mats = j.get("materials") or []
    texs = j.get("textures") or []
    imgs = j.get("images") or []

    # 1. Gouttière, texels suspects arbitrés par la référence, suppression alpha fantôme sur OPAQUE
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

            uv_mask, pos_uv, nrm_uv = _rasterize_uv_islands_and_pos(
                j, blob, th, tw, tex_idx, return_norms=True
            )
            if not uv_mask.any():
                uv_mask = np.ones((th, tw), dtype=bool)
            uv_dil = cv2.dilate(uv_mask.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
            n_uv = int(uv_mask.sum())
            texels_uv_total += n_uv

            is_qblack = rgb_tex.max(axis=2) <= 10
            # Indicateur rapporté (ne décide rien) : part des îlots en quasi-noir avant / après.
            if ref_arr_rgba is not None and ref_black_ratio >= 0.0004:
                black_metric = rgb_tex.max(axis=2) <= 2
            else:
                black_metric = is_qblack
            black_ratio_before = max(
                black_ratio_before, float((black_metric & uv_mask).sum()) / float(max(1, n_uv))
            )

            # Suspects : désignés par la couleur, jugés par la référence.
            suspects = is_qblack & uv_mask
            motif_gris = None
            if heal_grey_occlusion:
                gris, motif_gris = _detecter_zones_grises_occlusion_6d(rgb_tex, uv_mask, pos_uv, nrm_uv, is_qblack)
                suspects |= gris & uv_mask
                del gris
            arb: dict[str, Any] = {"image": img_idx, "suspects": int(suspects.sum()),
                                   "motif_detecteur_gris": motif_gris}
            if motif_gris:
                motifs_refus.append(f"détecteur de gris d'occlusion sans conclusion ({motif_gris})")
            a_repeindre = np.zeros_like(suspects)
            cibles = None
            if suspects.any():
                if not vues_ref:
                    arb["motif"] = ("aucune référence : une couleur sombre ou neutre peut être une matière "
                                    "réelle, rien n'est repeint dans les îlots")
                else:
                    alignements, motif_al = _alignements_reference(j, blob, rgb_tex, ref_arr_rgba, tex_idx)
                    try:
                        a_repeindre, detail, cibles = _arbitrer_suspects(
                            rgb_tex, uv_mask, suspects, pos_uv, nrm_uv, palette, alignements
                        )
                    except Exception as exc:
                        # L'arbitre n'a pas pu conclure : rien n'est repeint dans les îlots, et c'est DIT ; la
                        # gouttière (preuve de couverture, pas de couleur) reste remplie.
                        a_repeindre = np.zeros_like(suspects)
                        cibles = None
                        detail = {"jugees_par_projection": {"composantes": 0}, "jugees_par_palette": {"composantes": 0},
                                  "sans_preuve": {"composantes": 0},
                                  "erreur_arbitrage": f"{type(exc).__name__}: {str(exc)[:160]}"}
                        arb["motif"] = (f"arbitrage impossible ({type(exc).__name__}) : rien n'est repeint dans "
                                        "les îlots")
                    arb.update(detail)
                    arb["vues_alignees"] = [
                        {"orientation_deg": int(a["deg"]), "miroir": a["flip_x"],
                         "recouvrement": round(float(a["sil_iou"]), 4)} for a in alignements
                    ]
                    arb["motif_projection"] = motif_al
                    arb["motif_palette"] = None if palette is None else palette.get("motif")
                    if detail["jugees_par_projection"]["composantes"]:
                        preuves_utilisees.add("projection_de_la_reference")
                    if detail["jugees_par_palette"]["composantes"]:
                        preuves_utilisees.add("palette_de_la_reference")
                    n_sans = int(detail["sans_preuve"]["composantes"])
                    if n_sans:
                        sr = detail.get("sous_la_resolution_de_la_palette") or {}
                        n_sr = int(sr.get("composantes") or 0)
                        parties = []
                        if n_sr:
                            parties.append(f"{n_sr} plages ({sr.get('texels')} texels) plus petites que "
                                           f"{DETAIL_MINIMAL_PX:g} px de la vue : la référence ne peut pas les juger")
                        if n_sans > n_sr:
                            parties.append(f"{n_sans - n_sr} plages sans référence lisible : ni recalage "
                                           f"({motif_al}) ni palette "
                                           f"({None if palette is None else palette.get('motif')})")
                        arb["motif"] = " ; ".join(parties) + " ; gardées sans preuve"
                if arb.get("motif"):
                    motifs_refus.append(str(arb["motif"]))
            n_rep = int(a_repeindre.sum())
            gouttiere_noire = is_qblack & uv_dil & (~uv_mask)
            arb["repeints"] = n_rep
            repeint["arbitrage"].append(arb)

            if n_rep or gouttiere_noire.any():
                avant_g = rgb_tex
                rgb_tex = _inpaint_black_texels_3d(
                    rgb_tex, uv_mask, pos_uv, a_repeindre, uv_mask & (~a_repeindre), nrm_uv=nrm_uv, cibles=cibles
                )
                tex_changed = True
                repeint["texels"] += n_rep
                repeint["texels_peints_d_apres_la_reference"] = (
                    repeint.get("texels_peints_d_apres_la_reference", 0)
                    + (0 if cibles is None else int(len(cibles["indices"]))))
                repeint["gouttiere_remplie"] += int(((avant_g != rgb_tex).any(axis=2) & ~uv_mask).sum())
                repaired_black_texels += n_rep + int(gouttiere_noire.sum())
            black_after = (
                rgb_tex.max(axis=2) <= 2
                if (ref_arr_rgba is not None and ref_black_ratio >= 0.008)
                else rgb_tex.max(axis=2) <= 10
            ) & uv_mask
            black_ratio_after = max(black_ratio_after, float(black_after.sum()) / float(max(1, n_uv)))

            if allow_front_projection and is_cartoon_env and ref_arr_rgba is not None and not ref_mostly_black:
                rgb_aligned, proj_info = _align_and_project_cartoon_front_uv(
                    j, blob, rgb_tex, uv_mask, ref_arr_rgba, tex_idx, pos_uv=pos_uv
                )
                repeint["projection_de_face"] = {k: v for k, v in proj_info.items()}
                if "sil_iou" in proj_info:
                    sil_iou = max(sil_iou, float(proj_info.get("sil_iou", 0.0)))
                if proj_info.get("exposure_aligned") or proj_info.get("front_projected"):
                    rgb_tex = rgb_aligned
                    tex_changed = True
                    exposure_aligned = exposure_aligned or bool(proj_info.get("exposure_aligned"))
                    if proj_info.get("exposure_aligned"):
                        exposure_gain = float(proj_info.get("exposure_gain") or exposure_gain)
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

    if ecrire and (replaced_images or replaced_accessors or double_sided_set or occlusion_capped):
        _repack_glb_with_replaced_images(
            p, j, blob, replaced_images, replaced_accessors=replaced_accessors
        )

    out_norm_avg = float(np.mean(outward_fracs)) if outward_fracs else 1.0
    repeint["part_aire_uv"] = round(float(repeint["texels"]) / float(max(1, texels_uv_total)), 6)
    if len(preuves_utilisees) == 2:
        repeint["preuve"] = "projection_et_palette_de_la_reference"
    elif preuves_utilisees:
        repeint["preuve"] = next(iter(preuves_utilisees))
    if motifs_refus:
        repeint["motif"] = " | ".join(dict.fromkeys(motifs_refus))
    elif not any(a.get("suspects") for a in repeint["arbitrage"]):
        repeint["motif"] = "aucun texel suspect dans les îlots"
    return {
        "ok": True,
        "repeint": repeint,
        "repaired_black_texels": int(repaired_black_texels),
        "black_texel_ratio_before": round(black_ratio_before, 5),
        "black_texel_ratio_after": round(black_ratio_after, 5),
        "ref_mostly_black": ref_mostly_black,
        "ref_black_ratio": round(ref_black_ratio, 5),
        "exposure_aligned": exposure_aligned,
        "exposure_gain": round(exposure_gain, 4),
        "front_projected": front_projected,
        "sil_iou": round(sil_iou, 4),
        "outward_normal_fraction": round(out_norm_avg, 4),
        "flipped_winding": flipped_winding,
        "thin_shell_detected": thin_shell_detected,
        "double_sided_set": double_sided_set,
        "occlusion_capped": occlusion_capped,
        "orm_cartoon_sanitized": orm_cartoon_sanitized,
    }


def main(arguments: list[str] | None = None) -> int:
    """Diagnostic de la réparation de texture sur un GLB réel : `--glb`, `--reference` (une ou plusieurs vues),
    `--cartoon`, `--sortie` (JSON). Sans `--ecrire`, le GLB n'est pas modifié."""
    import argparse
    import json

    a = argparse.ArgumentParser(description="Réparation de texture sur preuve (diagnostic)")
    a.add_argument("--glb", required=True)
    a.add_argument("--reference", nargs="*", default=[])
    a.add_argument("--cartoon", action="store_true")
    a.add_argument("--sans-gris", action="store_true", help="ne pas désigner les gris d'occlusion comme suspects")
    a.add_argument("--ecrire", action="store_true")
    a.add_argument("--sortie", default=None)
    o = a.parse_args(arguments)
    rep = reparer_texels_noirs_hors_grille_glb(
        o.glb, ref_rgba=(o.reference or None), cartoon_mode=o.cartoon, allow_front_projection=False,
        heal_grey_occlusion=not o.sans_gris, ecrire=o.ecrire,
    )
    rep = {"glb": str(o.glb), "references": list(o.reference), "ecrit": bool(o.ecrire), **rep}
    vues = _vues_de_reference(o.reference or None)
    if vues:
        # Quels gris neutres (sRGB 0 à 255) le sujet montre-t-il en surface ? ΔE2000 à la palette, tels quels.
        pal = _palette_de_surface(vues)
        if pal.get("lab") is not None:
            niveaux = np.arange(256)
            ecarts = _ecart_a_la_palette(
                _lineaire_vers_lab(_u8_vers_lineaire(np.repeat(niveaux[:, None], 3, axis=1))), pal["lab"])
            montres = niveaux[ecarts <= MEME_FAMILLE_DE2000]
            rep["gris_neutres_montres"] = {
                "niveaux_srgb_montres": [int(montres.min()), int(montres.max())] if len(montres) else None,
                "part_des_niveaux_montres": round(float(len(montres)) / 256.0, 4),
                "ecart_par_niveau_tous_les_16": {int(n): round(float(e), 2) for n, e in
                                                 zip(niveaux[::16], ecarts[::16])},
            }
    texte = json.dumps(rep, indent=2, ensure_ascii=False, default=str)
    if o.sortie:
        Path(o.sortie).parent.mkdir(parents=True, exist_ok=True)
        Path(o.sortie).write_text(texte, encoding="utf-8")
    print(texte)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
