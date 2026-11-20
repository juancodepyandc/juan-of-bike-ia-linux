#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AuroraIA Photo Rectifier — préparation & canonisation d'une VRAIE photo pour la 3D.

Prend une photo brute (selfie smartphone, sous-exposée, contre-plongée, reflets
sur les lunettes) et produit une référence conforme pour la reconstruction 3D
**en conservant l'identité réelle**: le teint, les imperfections (boutons,
cicatrices, pilosité irrégulière), la mèche bouclée, le motif du vêtement.

DOCTRINE — CORRIGER, JAMAIS TRANSFORMER
---------------------------------------
Une photo sous-exposée n'est pas un "mauvais visage": c'est la MÊME scène
multipliée par un facteur < 1. La corriger, c'est diviser par ce facteur —
mesuré sur l'image, jamais choisi. Les rapports entre peau, cheveux et fond
sont alors rigoureusement préservés: le teint réel ressort tel quel.

C'est pourquoi ce module ne vise JAMAIS une luminance cible absolue: viser
"médiane = 128" éclaircirait une peau mate jusqu'à en changer l'identité (et
assombrirait une peau claire). On estime le POINT BLANC de la scène et on
ramène ce point blanc à un blanc non écrêté. Une photo déjà bien exposée
ressort quasi inchangée (gain ~1.0) — le module est un no-op sur une bonne
photo, sans qu'aucun seuil n'ait à le décider.

Opérations, toutes pilotées par des mesures faites sur l'image reçue:
  1. Exposition: gain calculé en lumière LINÉAIRE (dé-gamma → gain → re-gamma),
     seule façon physiquement juste de compenser une sous-exposition.
  2. Ombres: micro-contraste local (CLAHE) borné par la profondeur d'ombre
     réellement mesurée — révèle la boucle de cheveux et le grain de peau que
     le noir écrasait, sans "lisser" quoi que ce soit.
  3. Bruit: débruitage CHROMA seulement (le bruit ISO coloré est amplifié par
     le gain). La LUMINANCE — qui porte les poils, la barbe naissante et les
     imperfections — n'est quasiment pas touchée: un débruitage luma agressif
     transformerait la chevelure en bloc, exactement ce qu'on veut éviter.
  4. Reflets de lunettes: éteints UNIQUEMENT sur les composantes qui touchent
     la région oculaire RÉELLE (5 points du visage détectés). Aucun rectangle
     codé en dur: sur un visage décentré, penché ou hors-cadre, une zone figée
     inpeindrait la joue. Sans visage détecté, l'étape est sautée — ne rien
     faire vaut mieux qu'abîmer.
  5. Détourage BiRefNet-portrait (cheveux bouclés, mèches, motifs conservés).

Générique par construction: aucune valeur propre à un sujet, une morphologie ou
une carnation. Tout paramètre sort d'une mesure de l'image courante.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

_SRGB_A = 0.055
_UPSCALER_PATH = Path(__file__).resolve().parents[2] / "modele" / "comfyui" / "models" / "upscale_models" / "RealESRGAN_x4plus.pth"
_ESRGAN_CACHE: dict[str, Any] = {}
_REMBG_SESSIONS_CACHE: dict[str, Any] = {}


def _to_linear(x: np.ndarray) -> np.ndarray:
    """sRGB [0,1] -> lumière linéaire (la sous-exposition est un facteur LINÉAIRE)."""
    return np.where(x <= 0.04045, x / 12.92, ((x + _SRGB_A) / (1 + _SRGB_A)) ** 2.4)


def _to_srgb(x: np.ndarray) -> np.ndarray:
    """Lumière linéaire -> sRGB [0,1]."""
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.0031308, x * 12.92,
                    (1 + _SRGB_A) * np.power(x, 1 / 2.4) - _SRGB_A)


def mesurer(bgr: np.ndarray, mask: np.ndarray | None = None) -> dict:
    """Diagnostic photométrique de l'image ou du sujet détouré (tout le reste en découle)."""
    lum = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    vals = lum[mask > 180] if (mask is not None and int((mask > 180).sum()) > 200) else lum.ravel()
    return {
        "luma_moyenne": float(vals.mean()),
        "luma_mediane": float(np.median(vals)),
        "point_blanc": float(np.percentile(vals, 99.0)),
        "part_ombre": float((vals < 40).mean()),
        "nettete": float(cv2.Laplacian(lum, cv2.CV_32F).var()),
    }


def corriger_exposition(bgr: np.ndarray, mes: dict) -> tuple[np.ndarray, dict]:
    """Ramène le point blanc mesuré à un blanc non écrêté, en lumière linéaire.

    Le gain s'applique à TOUS les canaux identiquement: aucune balance des
    blancs, aucune saturation ajoutée — la couleur de peau reste celle de la
    photo. Une image déjà exposée a un point blanc proche de la cible: le gain
    tend vers 1 et la fonction ne fait rien.
    """
    # cible: blanc franc mais NON écrêté (on garde de la marge pour ne pas
    # brûler un reflet spéculaire légitime en aplat blanc).
    cible = 245.0
    pb = max(float(mes["point_blanc"]), 1.0)
    gain = cible / pb
    if gain <= 1.02:  # déjà exposée: on ne touche à rien
        return bgr, {"gain": 1.0, "applique": False}
    lin = _to_linear(bgr.astype(np.float32) / 255.0)
    out = _to_srgb(lin * gain) * 255.0
    return np.clip(out, 0, 255).astype(np.uint8), {
        "gain": round(float(gain), 3), "applique": True,
        "point_blanc_avant": round(pb, 1)}


def rehausser_ombres(bgr: np.ndarray, mes: dict) -> tuple[np.ndarray, dict]:
    """Micro-contraste local dans les zones que l'ombre écrasait.

    La force suit la profondeur d'ombre MESURÉE: une image sans ombre profonde
    n'est pas touchée. CLAHE agit sur la luminance uniquement (les canaux a/b
    de LAB restent intacts) — la teinte de peau ne bouge pas.
    Les noirs profonds (L < 20, racines de cheveux sombres) sont protégés
    contre le soulèvement de blocs de bruit gris.
    """
    part = float(mes["part_ombre"])
    if part < 0.10:
        return bgr, {"applique": False}
    # clip 1.2 (ombre légère) -> 2.6 (image très bouchée). Continu: aucun palier
    # arbitraire, et l'effet s'annule de lui-même quand l'ombre disparaît.
    clip = 1.2 + 1.4 * min(1.0, (part - 0.10) / 0.60)
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    l_orig = lab[:, :, 0].astype(np.float32)
    l_clahe = cv2.createCLAHE(clipLimit=clip, tileGridSize=(8, 8)).apply(lab[:, :, 0]).astype(np.float32)
    w_shadow_guard = np.clip((l_orig - 8.0) / 28.0, 0.0, 1.0)
    lab[:, :, 0] = np.clip(np.round(l_orig + w_shadow_guard * (l_clahe - l_orig)), 0, 255).astype(np.uint8)
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR), {
        "applique": True, "clip": round(clip, 2), "part_ombre": round(part, 3)}


def debruiter_chroma(bgr: np.ndarray, gain: float) -> tuple[np.ndarray, dict]:
    """Retire le bruit ISO COLORÉ amplifié par le gain, garde le détail luma.

    Le bruit chroma (pixels violets/verts) se reconstruit en 3D comme des
    mouchetures de couleur; la luminance, elle, porte les poils, la barbe
    naissante et les boutons — on n'y touche presque pas (h=1), sous peine de
    livrer une chevelure en bloc lisse.
    """
    if gain <= 1.02:
        return bgr, {"applique": False}
    # la puissance suit le gain: c'est LUI qui a amplifié le bruit.
    h_color = float(np.clip(3.0 * (gain - 1.0), 3.0, 12.0))
    out = cv2.fastNlMeansDenoisingColored(bgr, None, h=1, hColor=h_color,
                                          templateWindowSize=7, searchWindowSize=21)
    return out, {"applique": True, "h_luma": 1, "h_chroma": round(h_color, 1)}


def _region_oculaire(landmarks, shape, bbox=None) -> np.ndarray | None:
    """Masque de la région des yeux/lunettes, dérivé du visage DÉTECTÉ.

    Largeur: celle du VISAGE, pas l'écart inter-pupillaire. Mesuré sur un
    selfie rapproché: le reflet occupait x 352-486 alors que les pupilles
    étaient à x 719 et 1010 — une zone bâtie sur le seul écart des yeux
    (±1.15x) démarrait à x 529 et ratait entièrement le verre. Une monture
    couvre la largeur du visage; sa hauteur, elle, reste proportionnée à
    l'écart des yeux (seule échelle verticale fiable du regard).
    """
    if not landmarks or len(landmarks) < 2:
        return None
    h, w = shape[:2]
    oeil_g = np.asarray(landmarks[0], dtype=np.float32)
    oeil_d = np.asarray(landmarks[1], dtype=np.float32)
    ecart = float(np.linalg.norm(oeil_d - oeil_g))
    if ecart < 4.0:
        return None
    centre = (oeil_g + oeil_d) / 2.0
    if bbox is not None and len(bbox) == 4 and bbox[2] > 0:
        bx, _by, bw, _bh = bbox
        demi_l = max(float(bw) * 0.5, ecart * 1.15)
        centre_x = float(bx) + float(bw) * 0.5
    else:  # sans boîte du visage, on retombe sur l'échelle des yeux
        demi_l = ecart * 1.6
        centre_x = float(centre[0])
    demi_h = ecart * 0.55
    masque = np.zeros((h, w), np.uint8)
    cv2.ellipse(masque, (int(centre_x), int(centre[1])),
                (int(demi_l), int(demi_h)), 0, 0, 360, 255, -1)
    return masque


def eteindre_reflets_lunettes(bgr: np.ndarray, landmarks, bbox=None, log=print
                              ) -> tuple[np.ndarray, dict]:
    """Éteint le reflet d'écran/spéculaire sur les VERRES, repérés par le visage.

    Un reflet d'écran est cuit tel quel dans la texture 3D (un rectangle bleu
    sur l'œil). On ne l'efface QUE là où le visage réel place les yeux: la
    zone vient des 5 points détectés, pas d'un rectangle en fraction d'image
    (qui, sur ce selfie penché, tomberait sur la joue).

    À APPELER AVANT la correction d'exposition (mesuré): le gain sature les
    pixels du reflet à 255 sur les trois canaux, ce qui EFFACE sa signature
    bleue (B-R passe de +158 à -13) et le rend indétectable. Sur l'image
    d'origine, la signature est intacte.
    """
    zone = _region_oculaire(landmarks, bgr.shape, bbox=bbox)
    if zone is None:
        # SANS visage repéré, toute zone serait inventée: on s'abstient.
        return bgr, {"applique": False, "raison": "aucun repere oculaire detecte"}

    b, g, r = (bgr[:, :, 0].astype(np.int16), bgr[:, :, 1].astype(np.int16),
               bgr[:, :, 2].astype(np.int16))
    lum = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.int16)
    sel = zone > 0
    ref = float(np.median(lum[sel]))
    bmr_peau = float(np.median((b - r)[sel]))
    # Un écran émet du bleu/cyan: la PEAU ne le fait jamais (son B-R est
    # franchement négatif). Le critère est donc l'inversion de teinte par
    # rapport à la peau environnante MESURÉE, plus un net surcroît de
    # luminance — aucun seuil absolu, une photo claire ou sombre se comporte
    # pareil. Le reflet de fenêtre/lampe (blanc, non bleu) est pris par le
    # second critère, spéculaire.
    # Correction NON-DESTRUCTIVE du reflet d'écran bleu sur le verre :
    # Au lieu d'un inpainting destructif (Telea) qui noie l'œil dans un flou laiteux,
    # on soustrait l'excédent chromatique bleu du reflet pour retrouver la carnation
    # et la transparence réelle. Les cils, l'iris, la pupille et les détails restent 100% NETS.
    bright_eye_mask = (lum >= max(0.85 * ref, 65.0)) & sel
    blue_excess = np.clip((b - np.maximum(g, r)) / 255.0, 0.0, 1.0) * bright_eye_mask.astype(np.float32)
    b_fixed = b.astype(np.float32) - blue_excess * (b.astype(np.float32) - g.astype(np.float32))
    
    # Inpainting subtil uniquement sur de vrais reflets spéculaires étendus sur verres
    # (jamais sur de minuscules éclats naturels d'iris sans lunettes).
    reflet_spec = (lum > np.percentile(lum[sel], 99.2)).astype(np.uint8) * 255 & zone
    bgr_corr = np.stack([b_fixed, g.astype(np.float32), r.astype(np.float32)], axis=2).clip(0, 255).astype(np.uint8)
    blue_px = int(np.count_nonzero(blue_excess > 0.05))
    spec_px = int(np.count_nonzero(reflet_spec))

    if spec_px >= 120 and (blue_px >= 60 or int(lum[sel].max()) >= 242):
        masque_spec = cv2.dilate(reflet_spec, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        out = cv2.inpaint(bgr_corr, masque_spec, inpaintRadius=2, flags=cv2.INPAINT_TELEA)
    else:
        out = bgr_corr

    return out, {"applique": bool(blue_px >= 60 or (spec_px >= 120 and int(lum[sel].max()) >= 242)),
                 "px_reflet": blue_px, "bmr_peau": round(bmr_peau, 1), "luma_zone": round(ref, 1)}


# Part minimale de la surface détourée pour qu'une composante compte comme un objet à part
# entière (les chiffres, légendes et éclats de détourage sont bien en dessous).
PART_COMPOSANTE_MAJEURE = 0.04
# Recouvrement (IoU) de deux silhouettes ramenées à la même grille à partir duquel elles sont
# deux exemplaires de la même forme. Deux poses voisines d'un même objet dépassent ce seuil ;
# deux objets différents d'un même sujet (un anneau et son socle) restent en dessous.
IOU_MEME_FORME = 0.60
_GRILLE_FORME = 48


def _forme_normalisee(masque: np.ndarray) -> np.ndarray:
    """Silhouette recadrée, centrée dans un carré et ramenée à une grille fixe (proportions gardées)."""
    ys, xs = np.nonzero(masque)
    decoupe = masque[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8)
    h, w = decoupe.shape
    cote = max(h, w)
    carre = np.zeros((cote, cote), dtype=np.uint8)
    y0, x0 = (cote - h) // 2, (cote - w) // 2
    carre[y0:y0 + h, x0:x0 + w] = decoupe
    return cv2.resize(carre, (_GRILLE_FORME, _GRILLE_FORME), interpolation=cv2.INTER_AREA) > 0


def mesurer_instances(alpha: np.ndarray) -> dict[str, Any]:
    """Combien d'exemplaires de la même forme le détourage contient-il ?

    Loi générale, sans connaissance du sujet : une planche d'animation, une grille de produits
    ou une feuille de poses répète une silhouette ; un objet unique, même fait de plusieurs
    morceaux détachés, ne se répète pas. On compte donc les composantes majeures du masque et
    on regroupe celles dont les silhouettes normalisées se recouvrent (aussi en miroir, pour une
    paire gauche/droite). `exemplaires` est la taille du plus grand groupe.
    """
    masque = np.asarray(alpha) > 127
    surface = int(masque.sum())
    if surface == 0:
        return {"composantes_majeures": 0, "exemplaires": 0, "part_repetee": 0.0, "iou_max": 0.0}
    nombre, etiquettes, stats, _ = cv2.connectedComponentsWithStats(masque.astype(np.uint8), connectivity=8)
    majeures = [i for i in range(1, nombre)
                if stats[i, cv2.CC_STAT_AREA] >= PART_COMPOSANTE_MAJEURE * surface]
    if len(majeures) < 2:
        return {"composantes_majeures": len(majeures), "exemplaires": min(len(majeures), 1) or 1,
                "part_repetee": 0.0, "iou_max": 0.0}
    formes = [_forme_normalisee(etiquettes == i) for i in majeures]
    n = len(majeures)
    parent = list(range(n))

    def racine(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    iou_max = 0.0
    for a in range(n):
        for b in range(a + 1, n):
            meilleure = 0.0
            for candidate in (formes[b], formes[b][:, ::-1]):
                union = np.logical_or(formes[a], candidate).sum()
                if union:
                    meilleure = max(meilleure, float(np.logical_and(formes[a], candidate).sum()) / float(union))
            iou_max = max(iou_max, meilleure)
            if meilleure >= IOU_MEME_FORME:
                parent[racine(a)] = racine(b)
    groupes: dict[int, list[int]] = {}
    for i in range(n):
        groupes.setdefault(racine(i), []).append(i)
    plus_grand = max(groupes.values(), key=len)
    part = float(sum(stats[majeures[i], cv2.CC_STAT_AREA] for i in plus_grand)) / float(surface) if len(plus_grand) > 1 else 0.0
    return {"composantes_majeures": n, "exemplaires": len(plus_grand),
            "part_repetee": round(part, 4), "iou_max": round(iou_max, 4)}


def reference_trop_d_exemplaires(instances: dict[str, Any], exemplaires_attendus: int | None) -> bool:
    """La référence montre-t-elle plus d'exemplaires du sujet que la demande n'en attend ?

    Quand la demande n'a pas pu être lue (`None`), on retient un seul exemplaire : une image qui
    répète une forme est refusée par prudence, la synthèse d'une référence propre vaut mieux
    qu'une planche reconstruite telle quelle.
    """
    attendus = exemplaires_attendus if isinstance(exemplaires_attendus, int) and exemplaires_attendus >= 1 else 1
    return int(instances.get("exemplaires", 0)) > attendus


def _derive_fg_mask_and_bbox(
    rgb: np.ndarray,
    alpha: np.ndarray | None = None,
) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """Extrait le masque du sujet et sa boîte englobante `(x0, y0, x1, y1)`."""
    h, w = rgb.shape[:2]
    if alpha is not None:
        a = np.asarray(alpha)
        if a.shape[:2] == (h, w) and int((a > 64).sum()) >= 32:
            fg = a > 64
            ys, xs = np.nonzero(fg)
            return fg, (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))

    rgbf = rgb.astype(np.float32)
    p = max(4, min(8, h // 12, w // 12))
    corners = np.concatenate(
        [
            rgbf[:p, :p].reshape(-1, 3),
            rgbf[:p, -p:].reshape(-1, 3),
            rgbf[-p:, :p].reshape(-1, 3),
            rgbf[-p:, -p:].reshape(-1, 3),
        ],
        axis=0,
    )
    bg_med = np.median(corners, axis=0)
    corner_std = float(np.std(corners, axis=0).mean())
    if corner_std < 18.0:
        bg_cand = (np.max(np.abs(rgbf - bg_med[None, None, :]), axis=2) <= 22.0).astype(np.uint8)
        _, lbl = cv2.connectedComponents(bg_cand, connectivity=8)
        border_lbls = set(
            np.unique(np.concatenate([lbl[0, :], lbl[-1, :], lbl[:, 0], lbl[:, -1]]))
        ) - {0}
        fg = ~np.isin(lbl, list(border_lbls))
        if 64 <= int(fg.sum()) <= int(0.96 * h * w):
            ys, xs = np.nonzero(fg)
            return fg, (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))

    return np.ones((h, w), dtype=bool), (0, 0, w - 1, h - 1)


def _mesurer_blockiness_jpeg(lum: np.ndarray, roi_box: tuple[int, int, int, int]) -> float:
    """Ratio d'énergie des sauts sur grille 8×8 DCT par rapport aux pixels internes."""
    h, w = lum.shape[:2]
    x0, y0, x1, y1 = roi_box
    x0_p, y0_p = max(0, x0 - 8), max(0, y0 - 8)
    x1_p, y1_p = min(w - 1, x1 + 8), min(h - 1, y1 + 8)
    if (x1_p - x0_p) < 24 or (y1_p - y0_p) < 24:
        return 1.0

    # Aligner sur la grille absolue 8x8 de l'image
    dh = np.abs(lum[:, 1:] - lum[:, :-1])
    dv = np.abs(lum[1:, :] - lum[:-1, :])
    gx_idx = np.arange(1, w)
    gy_idx = np.arange(1, h)
    bx = (gx_idx % 8) == 0
    ix = np.isin(gx_idx % 8, (3, 4, 5))
    by = (gy_idx % 8) == 0
    iy = np.isin(gy_idx % 8, (3, 4, 5))

    dh_roi = dh[y0_p:y1_p + 1, max(0, x0_p):min(w - 1, x1_p)]
    bx_roi = bx[max(0, x0_p):min(w - 1, x1_p)]
    ix_roi = ix[max(0, x0_p):min(w - 1, x1_p)]

    dv_roi = dv[max(0, y0_p):min(h - 1, y1_p), x0_p:x1_p + 1]
    by_roi = by[max(0, y0_p):min(h - 1, y1_p)]
    iy_roi = iy[max(0, y0_p):min(h - 1, y1_p)]

    # Exclure les vrais contours nets (> 38) pour isoler les marches DCT 8x8 sans biais d'encre
    def _ratio_axis(arr2d: np.ndarray, mask_b: np.ndarray, mask_i: np.ndarray, axis: int) -> float:
        sl_b = arr2d[:, mask_b] if axis == 1 else arr2d[mask_b, :]
        sl_i = arr2d[:, mask_i] if axis == 1 else arr2d[mask_i, :]
        if sl_b.size == 0 or sl_i.size == 0:
            return 1.0
        vb = sl_b[sl_b <= 38.0]
        vi = sl_i[sl_i <= 38.0]
        mb = float(vb.mean()) if vb.size else 0.0
        mi = float(vi.mean()) if vi.size else 0.0
        if mb < 0.12 and mi < 0.12:
            return 1.0
        return (mb + 0.18) / (mi + 0.18)

    rh = _ratio_axis(dh_roi, bx_roi, ix_roi, axis=1)
    rv = _ratio_axis(dv_roi, by_roi, iy_roi, axis=0)
    return 0.5 * (rh + rv)


def _mesurer_largeur_contours_et_anisotropie(
    lum: np.ndarray,
    fg_mask: np.ndarray,
    roi_box: tuple[int, int, int, int],
) -> tuple[float, float, float]:
    """Mesure la largeur 10%-90% des contours Scharr, l'anisotropie directionnelle et l'angle."""
    h, w = lum.shape[:2]
    gx = cv2.Scharr(lum, cv2.CV_32F, 1, 0) / 16.0
    gy = cv2.Scharr(lum, cv2.CV_32F, 0, 1) / 16.0
    gmag = np.hypot(gx, gy)

    x0, y0, x1, y1 = roi_box
    fg_dil = cv2.dilate(fg_mask.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    margin = 9
    valid_dom = np.zeros((h, w), dtype=bool)
    if h > 2 * margin and w > 2 * margin:
        valid_dom[margin:h - margin, margin:w - margin] = True
    valid_dom &= fg_dil

    g_vals = gmag[valid_dom]
    if g_vals.size < 32:
        return 1.5, 0.0, 0.0

    # Suppression non-maximale le long de la normale au gradient pour centrer s=0 sur la crête
    nx_all = np.where(gmag > 1e-4, gx / np.maximum(gmag, 1e-4), 0.0)
    ny_all = np.where(gmag > 1e-4, gy / np.maximum(gmag, 1e-4), 0.0)
    g_thresh = max(6.0, float(np.percentile(g_vals, 90)))
    cand_ys, cand_xs = np.nonzero(valid_dom & (gmag >= g_thresh))
    if len(cand_ys) == 0:
        return 1.5, 0.0, 0.0

    step_stride = max(1, len(cand_ys) // 2500)
    cy = cand_ys[::step_stride]
    cx = cand_xs[::step_stride]
    nxs = nx_all[cy, cx]
    nys = ny_all[cy, cx]
    dx_i = np.rint(nxs).astype(np.int32)
    dy_i = np.rint(nys).astype(np.int32)
    g_c = gmag[cy, cx]
    g_p = gmag[np.clip(cy + dy_i, 0, h - 1), np.clip(cx + dx_i, 0, w - 1)]
    g_m = gmag[np.clip(cy - dy_i, 0, h - 1), np.clip(cx - dx_i, 0, w - 1)]
    ridge = (g_c >= g_p - 1e-3) & (g_c >= g_m - 1e-3)
    if int(ridge.sum()) >= 12:
        cy, cx, nxs, nys = cy[ridge], cx[ridge], nxs[ridge], nys[ridge]

    s_grid = np.linspace(-8.0, 8.0, 33, dtype=np.float32)  # pas 0.5 px
    map_x = (cx[:, None].astype(np.float32) + nxs[:, None] * s_grid[None, :]).astype(np.float32)
    map_y = (cy[:, None].astype(np.float32) + nys[:, None] * s_grid[None, :]).astype(np.float32)
    profs = cv2.remap(lum, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    mid = 16
    widths: list[float] = []
    angles_rad: list[float] = []
    for k in range(profs.shape[0]):
        pr = profs[k]
        i_lo = mid
        min_v = float(pr[mid])
        for idx in range(mid - 1, -1, -1):
            v = float(pr[idx])
            if v < min_v:
                min_v = v
                i_lo = idx
            elif v > min_v + 2.5 and idx < mid - 2:
                break
        i_hi = mid
        max_v = float(pr[mid])
        for idx in range(mid + 1, len(s_grid)):
            v = float(pr[idx])
            if v > max_v:
                max_v = v
                i_hi = idx
            elif v < max_v - 2.5 and idx > mid + 2:
                break
        amp = max_v - min_v
        if amp < 12.0 or i_hi <= i_lo:
            continue
        seg = pr[i_lo:i_hi + 1]
        v10 = min_v + 0.10 * amp
        v90 = min_v + 0.90 * amp
        s_seg = s_grid[i_lo:i_hi + 1]
        # Interpolation monotone par rapport à la traversée 10%-90%
        idx10 = int(np.argmax(seg >= v10))
        if idx10 > 0 and seg[idx10] > seg[idx10 - 1]:
            f10 = (v10 - seg[idx10 - 1]) / float(seg[idx10] - seg[idx10 - 1])
            s10 = float(s_seg[idx10 - 1] + f10 * (s_seg[idx10] - s_seg[idx10 - 1]))
        else:
            s10 = float(s_seg[idx10])
        idx90 = int(np.argmax(seg >= v90))
        if idx90 > 0 and seg[idx90] > seg[idx90 - 1]:
            f90 = (v90 - seg[idx90 - 1]) / float(seg[idx90] - seg[idx90 - 1])
            s90 = float(s_seg[idx90 - 1] + f90 * (s_seg[idx90] - s_seg[idx90 - 1]))
        else:
            s90 = float(s_seg[idx90])
        w_e = max(0.5, s90 - s10)
        widths.append(w_e)
        angles_rad.append(math.atan2(float(nys[k]), float(nxs[k])) % math.pi)

    edge_w_p50 = float(np.median(widths)) if widths else 1.5

    # Anisotropie spectrale FFT à résolution native (insensible au ratio de forme du sujet)
    cx_roi = (x0 + x1) // 2
    cy_roi = (y0 + y1) // 2
    side = max(64, min(512, max(x1 - x0 + 1, y1 - y0 + 1)))
    half = side // 2
    py0 = max(0, min(h - side, cy_roi - half)) if h >= side else 0
    px0 = max(0, min(w - side, cx_roi - half)) if w >= side else 0
    patch = lum[py0:min(h, py0 + side), px0:min(w, px0 + side)].astype(np.float32)
    ph, pw = patch.shape[:2]
    if min(ph, pw) >= 32:
        patch = patch - float(patch.mean())
        win = np.outer(np.hanning(ph), np.hanning(pw)).astype(np.float32)
        fshift = np.fft.fftshift(np.fft.fft2(patch * win))
        pwr = (np.abs(fshift) ** 2).astype(np.float64)
        fy, fx = np.mgrid[-(ph // 2):ph - (ph // 2), -(pw // 2):pw - (pw // 2)]
        rad = np.hypot(fx, fy) / max(float(min(ph, pw)) * 0.5, 1.0)
        n_bins = 12
        phi = np.mod(np.arctan2(fy, fx), math.pi)
        hi_mask = (rad >= 0.12) & (rad <= 0.42)
        lo_mask = (rad >= 0.03) & (rad < 0.09)
        bin_ratios = np.zeros(n_bins, dtype=np.float64)
        bin_angles = (np.arange(n_bins, dtype=np.float64) + 0.5) * (math.pi / n_bins)
        for bi in range(n_bins):
            a0 = bi * (math.pi / n_bins)
            a1 = (bi + 1) * (math.pi / n_bins)
            ang_m = (phi >= a0) & (phi < a1)
            eh = float(pwr[hi_mask & ang_m].mean()) if (hi_mask & ang_m).any() else 0.0
            el = float(pwr[lo_mask & ang_m].mean()) if (lo_mask & ang_m).any() else 1.0
            bin_ratios[bi] = eh / max(el, 1e-6)
        c2 = float(np.sum(bin_ratios * np.cos(2.0 * bin_angles)))
        s2 = float(np.sum(bin_ratios * np.sin(2.0 * bin_angles)))
        w_sum = max(float(np.sum(bin_ratios)), 1e-9)
        spec_aniso = float(np.clip(math.hypot(c2, s2) / w_sum, 0.0, 1.0))
        spec_angle_deg = float(math.degrees(0.5 * math.atan2(-s2, -c2)) % 180.0)
    else:
        spec_aniso, spec_angle_deg = 0.0, 0.0

    # Anisotropie de largeur de contour uniquement si les secteurs orthogonaux sont peuplés (0 biais de silhouette)
    edge_aniso = 0.0
    edge_angle_deg = spec_angle_deg
    if len(widths) >= 24:
        arr_w = np.asarray(widths, dtype=np.float64)
        arr_a = np.asarray(angles_rad, dtype=np.float64)
        bin_w = []
        bin_phi = []
        for bi in range(6):
            a0 = bi * (math.pi / 6.0)
            a1 = (bi + 1) * (math.pi / 6.0)
            sel = (arr_a >= a0) & (arr_a < a1)
            if int(sel.sum()) >= 3:
                bin_w.append(float(np.median(arr_w[sel])))
                bin_phi.append(0.5 * (a0 + a1))
        if len(bin_w) >= 4:
            # Ne comparer que les vraies variations de largeur directionnelle (max vs min des largeurs médianes)
            w_arr_b = np.asarray(bin_w, dtype=np.float64)
            edge_aniso = float((w_arr_b.max() - w_arr_b.min()) / max(w_arr_b.max() + w_arr_b.min(), 1e-6))
            edge_angle_deg = float(math.degrees(bin_phi[int(np.argmax(w_arr_b))]) % 180.0)

    motion_aniso = 0.65 * spec_aniso + 0.35 * edge_aniso if edge_aniso > 0.0 else spec_aniso
    motion_angle = spec_angle_deg if spec_aniso >= 0.30 else edge_angle_deg
    return edge_w_p50, float(np.clip(motion_aniso, 0.0, 1.0)), float(motion_angle)


def diagnostiquer_flou_et_degradation(
    rgb: np.ndarray,
    alpha: np.ndarray | None = None,
) -> dict[str, Any]:
    """Diagnostic physique multi-spectral du flou, de la basse résolution et des blocs JPEG."""
    arr = np.asarray(rgb, dtype=np.uint8)
    if arr.ndim == 2:
        arr = np.stack([arr, arr, arr], axis=-1)
    elif arr.shape[2] == 4:
        alpha = alpha if alpha is not None else arr[..., 3]
        arr = arr[..., :3]

    fg_mask, roi_box = _derive_fg_mask_and_bbox(arr, alpha)
    x0, y0, x1, y1 = roi_box
    subject_max_dim_px = int(max(x1 - x0 + 1, y1 - y0 + 1))
    basse_resolution = bool(subject_max_dim_px < 850)

    lum = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY).astype(np.float32)
    jpeg_blockiness = _mesurer_blockiness_jpeg(lum, roi_box)
    compression_jpeg_forte = bool(jpeg_blockiness > 1.22)

    edge_width_p50_px, motion_anisotropy, motion_angle_deg = _mesurer_largeur_contours_et_anisotropie(
        lum, fg_mask, roi_box
    )
    flou_mouvement = bool(motion_anisotropy > 0.42 and edge_width_p50_px > 2.3)
    flou_optique_defocus = bool(edge_width_p50_px > 2.6 and not flou_mouvement)

    causes = [
        nom
        for flag, nom in (
            (flou_mouvement, "mouvement"),
            (flou_optique_defocus, "defocus"),
            (compression_jpeg_forte, "compression_jpeg"),
            (basse_resolution, "basse_resolution"),
        )
        if flag
    ]
    if not causes:
        type_flou = "aucun"
    elif len(causes) == 1:
        type_flou = causes[0]
    else:
        type_flou = "mixte"

    return {
        "est_floue": bool(causes),
        "type_flou": type_flou,
        "subject_max_dim_px": int(subject_max_dim_px),
        "basse_resolution": basse_resolution,
        "jpeg_blockiness": round(float(jpeg_blockiness), 4),
        "compression_jpeg_forte": compression_jpeg_forte,
        "edge_width_p50_px": round(float(edge_width_p50_px), 4),
        "flou_optique_defocus": flou_optique_defocus,
        "motion_anisotropy": round(float(motion_anisotropy), 4),
        "motion_angle_deg": round(float(motion_angle_deg), 2),
        "flou_mouvement": flou_mouvement,
    }


def _build_psf_kernel(
    *,
    motion: bool,
    edge_width_p50_px: float,
    angle_deg: float,
) -> np.ndarray:
    """Construit une PSF normalisée (gaussienne defocus ou segment directionnel de mouvement)."""
    if motion:
        length = int(np.clip(round(1.25 * edge_width_p50_px), 5, 17))
        if length % 2 == 0:
            length += 1
        ksize = max(5, length + 4)
        if ksize % 2 == 0:
            ksize += 1
        psf = np.zeros((ksize, ksize), dtype=np.float32)
        c = ksize // 2
        rad = math.radians(float(angle_deg))
        dx = 0.5 * (length - 1) * math.cos(rad)
        dy = 0.5 * (length - 1) * math.sin(rad)
        p0 = (int(round(c - dx)), int(round(c - dy)))
        p1 = (int(round(c + dx)), int(round(c + dy)))
        cv2.line(psf, p0, p1, 1.0, 1, lineType=cv2.LINE_AA)
        s = float(psf.sum())
        if s <= 1e-6:
            psf[c, c] = 1.0
        else:
            psf /= s
        return psf

    sigma = float(np.clip(edge_width_p50_px / 2.56, 0.9, 3.8))
    rad_k = max(2, int(math.ceil(2.5 * sigma)))
    ksize = 2 * rad_k + 1
    ax = np.arange(-rad_k, rad_k + 1, dtype=np.float32)
    xx, yy = np.meshgrid(ax, ax)
    psf = np.exp(-(xx * xx + yy * yy) / (2.0 * sigma * sigma)).astype(np.float32)
    psf /= float(psf.sum())
    return psf


def _load_realesrgan_upscaler() -> tuple[Any | None, str]:
    """Charge paresseusement RealESRGAN_x4plus.pth via spandrel (CPU/GPU contrôlé)."""
    if not _UPSCALER_PATH.is_file() or os.environ.get("AURORA_REAL_ESRGAN", "1") == "0":
        return None, "disabled_or_missing"
    dev_pref = os.environ.get("AURORA_RECTIFIER_DEVICE", "auto").strip().lower()
    if "model" in _ESRGAN_CACHE and _ESRGAN_CACHE.get("pref") == dev_pref:
        return _ESRGAN_CACHE["model"], _ESRGAN_CACHE["device"]
    try:
        import spandrel
        import torch

        device = "cpu"
        if dev_pref == "cuda" and torch.cuda.is_available():
            device = "cuda"
        elif dev_pref == "auto" and torch.cuda.is_available():
            try:
                free_b, _ = torch.cuda.mem_get_info()
                if free_b > 3 * 1024 ** 3:
                    device = "cuda"
            except Exception:
                device = "cpu"
        model = spandrel.ModelLoader().load_from_file(str(_UPSCALER_PATH))
        model.eval().to(device)
        _ESRGAN_CACHE["model"] = model
        _ESRGAN_CACHE["device"] = device
        _ESRGAN_CACHE["pref"] = dev_pref
        return model, device
    except Exception:
        return None, "unavailable"


def _get_frontier_engine():
    """Importe paresseusement ``frontier_vision_engine`` (fallback sûr si absent)."""
    try:
        import frontier_vision_engine as fve

        return fve
    except Exception:
        svc_dir = str(Path(__file__).resolve().parent)
        if svc_dir not in sys.path:
            sys.path.insert(0, svc_dir)
        try:
            import frontier_vision_engine as fve

            return fve
        except Exception:
            return None


def release_rectifier_vram() -> dict[str, Any]:
    """Libère explicitement RealESRGAN, les sessions rembg et le moteur Frontier Vision du GPU."""
    import gc

    freed: list[str] = []
    model = _ESRGAN_CACHE.pop("model", None)
    dev_prev = _ESRGAN_CACHE.pop("device", None)
    _ESRGAN_CACHE.pop("pref", None)
    if model is not None:
        try:
            model.to("cpu")
        except Exception:
            pass
        del model
        freed.append(f"realesrgan:{dev_prev or 'unknown'}")

    if _REMBG_SESSIONS_CACHE:
        freed.extend(f"rembg:{k}" for k in list(_REMBG_SESSIONS_CACHE.keys()))
        _REMBG_SESSIONS_CACHE.clear()

    fve = _get_frontier_engine()
    if fve is not None:
        try:
            f_rel = fve.release_frontier_vision_vram()
            freed.extend(f_rel.get("freed") or [])
        except Exception:
            pass

    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass
    return {"ok": True, "freed": freed}


def _upscale_with_realesrgan(rgb: np.ndarray, scale_needed: float) -> tuple[np.ndarray | None, str]:
    """Super-résolution tuilée via RealESRGAN_x4plus sans explosion mémoire ni artefact de bord."""
    model, device = _load_realesrgan_upscaler()
    if model is None:
        return None, device
    try:
        import torch

        h, w = rgb.shape[:2]
        # Éviter d'inférer 4x sur CPU si l'image est déjà très grande (> 1024px)
        if device == "cpu" and max(h, w) > 896 and os.environ.get("AURORA_ESRGAN_CPU_FORCE", "0") != "1":
            return None, "cpu_size_skip"

        scale = int(getattr(model, "scale", 4) or 4)
        tile = int(os.environ.get("AURORA_REAL_ESRGAN_TILE", str(max(h, w)) if (device == "cpu" and max(h, w) <= 512) else ("384" if device == "cpu" else "512")))
        overlap = 16
        out_h, out_w = h * scale, w * scale
        accum = np.zeros((out_h, out_w, 3), dtype=np.float32)
        weight = np.zeros((out_h, out_w, 1), dtype=np.float32)

        with torch.inference_mode():
            for y0 in range(0, h, max(1, tile - overlap)):
                y1 = min(h, y0 + tile)
                ys = max(0, y1 - tile)
                for x0 in range(0, w, max(1, tile - overlap)):
                    x1 = min(w, x0 + tile)
                    xs = max(0, x1 - tile)
                    patch = rgb[ys:y1, xs:x1].astype(np.float32) / 255.0
                    ten = torch.from_numpy(patch.transpose(2, 0, 1)).unsqueeze(0).to(device)
                    pred = model(ten).clamp(0.0, 1.0)[0].detach().cpu().numpy().transpose(1, 2, 0)
                    oy0, oy1 = ys * scale, y1 * scale
                    ox0, ox1 = xs * scale, x1 * scale
                    accum[oy0:oy1, ox0:ox1] += pred
                    weight[oy0:oy1, ox0:ox1] += 1.0
        sr = np.clip(np.round((accum / np.maximum(weight, 1.0)) * 255.0), 0, 255).astype(np.uint8)
        target_max = int(round(max(h, w) * scale_needed))
        if target_max > 0 and max(out_h, out_w) != target_max:
            r = target_max / float(max(out_h, out_w))
            nw = max(1, int(round(out_w * r)))
            nh = max(1, int(round(out_h * r)))
            interp = cv2.INTER_AREA if max(out_h, out_w) > target_max else cv2.INTER_LANCZOS4
            sr = cv2.resize(sr, (nw, nh), interpolation=interp)
        return sr, f"RealESRGAN_x4plus:{device}"
    except Exception:
        return None, "error"


def restaurer_nettete_photo(
    rgb: np.ndarray,
    diagnostic: dict[str, Any] | None = None,
    medium: str = "auto",
    *,
    nature_sujet: str = "auto",
    has_partial_mask_or_occlusion: bool = False,
    use_frontier_deblur: bool | None = None,
    restore_face: bool = True,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Restauration adaptative : NAFNet-SIDD/REDS, GFPGANv1.4 verrouillé en identité, RL et super-résolution."""
    work = np.asarray(rgb, dtype=np.uint8)
    if work.ndim == 2:
        work = np.stack([work, work, work], axis=-1)
    elif work.shape[2] == 4:
        work = work[..., :3]
    h0, w0 = work.shape[:2]

    if diagnostic is None:
        diagnostic = diagnostiquer_flou_et_degradation(work)

    fve = _get_frontier_engine()
    avail = fve.frontier_models_available() if fve is not None else {}
    noise_info = fve.measure_sensor_noise(work) if fve is not None else {"is_noisy": False}
    is_noisy = bool(noise_info.get("is_noisy"))

    needs_deblock = bool(diagnostic.get("compression_jpeg_forte"))
    needs_deconv = bool(diagnostic.get("flou_mouvement") or diagnostic.get("flou_optique_defocus"))
    needs_upscale = bool(
        int(diagnostic.get("subject_max_dim_px", max(h0, w0))) < 1024
        or diagnostic.get("est_floue")
    ) and max(h0, w0) < 1408

    if not (needs_deblock or needs_deconv or needs_upscale or is_noisy):
        return work.copy(), {
            "applique": False,
            "taille_avant": [w0, h0],
            "taille_apres": [w0, h0],
            "edge_width_avant_px": diagnostic.get("edge_width_p50_px"),
            "edge_width_apres_px": diagnostic.get("edge_width_p50_px"),
            "noise_info": noise_info,
            "nafnet": {"applied": False},
            "face_restore": {"applied": False},
        }

    etapes: list[str] = []
    cur = work.copy()
    nafnet_info: dict[str, Any] = {"applied": False}
    face_info: dict[str, Any] = {"applied": False}

    dev_pref = os.environ.get("AURORA_RECTIFIER_DEVICE", "auto").strip().lower()
    if use_frontier_deblur is None:
        can_frontier = (
            fve is not None
            and medium != "dessin_2d_plat"
            and (needs_deconv or is_noisy)
            and bool(avail.get("nafnet_reds") or (is_noisy and avail.get("nafnet_sidd")))
            and (dev_pref != "cpu" or os.environ.get("AURORA_NAFNET_CPU_FORCE", "0") == "1")
        )
    else:
        can_frontier = bool(use_frontier_deblur and fve is not None)

    if can_frontier and fve is not None:
        cur, nafnet_info = fve.deblur_and_denoise_nafnet(
            cur,
            do_denoise=is_noisy,
            do_deblur=needs_deconv,
        )
        if nafnet_info.get("applied"):
            etapes.extend(nafnet_info.get("stages") or [])

    if not nafnet_info.get("applied"):
        if needs_deblock:
            cur = cv2.bilateralFilter(cur, d=5, sigmaColor=22, sigmaSpace=22)
            etapes.append("bilateral_deblock")

        if needs_deconv:
            from skimage.restoration import richardson_lucy

            lab = cv2.cvtColor(cur, cv2.COLOR_RGB2LAB)
            l_u8 = lab[:, :, 0]
            l_01 = np.maximum(l_u8.astype(np.float32) / 255.0, 1e-4)
            ew_val = float(diagnostic.get("edge_width_p50_px", 3.5))
            psf = _build_psf_kernel(
                motion=bool(diagnostic.get("flou_mouvement")),
                edge_width_p50_px=ew_val,
                angle_deg=float(diagnostic.get("motion_angle_deg", 0.0)),
            )
            pad = 14
            l_pad = np.pad(l_01, pad, mode="reflect")
            n_iter = 10 if diagnostic.get("flou_mouvement") else 12
            deconv_pad = richardson_lucy(l_pad, psf, num_iter=n_iter, clip=True)
            l_rec = deconv_pad[pad:-pad, pad:-pad]
            # Clamp sur la plage de la PSF (évite tout blocage de rampe tout en éliminant le ringing hors plateau)
            k_r = max(3, min(11, int(round(0.65 * ew_val)) * 2 + 1))
            k_clamp = np.ones((k_r, k_r), np.uint8)
            l_min = cv2.erode(l_01, k_clamp) - 0.02
            l_max = cv2.dilate(l_01, k_clamp) + 0.02
            l_clamped = np.clip(l_rec, np.maximum(0.0, l_min), np.minimum(1.0, l_max))
            lab[:, :, 0] = np.clip(np.round(l_clamped * 255.0), 0, 255).astype(np.uint8)
            cur = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
            etapes.append("rl_deconv_lab")

    sr_tag = "none"
    if needs_upscale or max(h0, w0) < 1472:
        target_max = int(os.environ.get("AURORA_RECTIFIER_TARGET_PX", "1472"))
        target_max = max(max(h0, w0), min(1536, max(1408, target_max)))
        scale_needed = target_max / float(max(h0, w0))
        sr_rgb, sr_tag = _upscale_with_realesrgan(cur, scale_needed)
        if sr_rgb is None:
            nw = max(1, int(round(w0 * scale_needed)))
            nh = max(1, int(round(h0 * scale_needed)))
            sr_rgb = cv2.resize(cur, (nw, nh), interpolation=cv2.INTER_LANCZOS4)
            # Renforcement doux guidé sur luminance sans overshoot
            lab_u = cv2.cvtColor(sr_rgb, cv2.COLOR_RGB2LAB)
            l_f = lab_u[:, :, 0].astype(np.float32)
            l_blur = cv2.GaussianBlur(l_f, (0, 0), 1.65)
            gain_u = 1.45 if (needs_deconv or diagnostic.get("basse_resolution")) else 0.75
            l_sharp = np.clip(l_f + gain_u * (l_f - l_blur), 0.0, 255.0)
            k_sh = np.ones((5, 5), np.uint8)
            l_sharp = np.clip(l_sharp, cv2.erode(l_f, k_sh) - 8.0, cv2.dilate(l_f, k_sh) + 8.0)
            lab_u[:, :, 0] = np.round(l_sharp).astype(np.uint8)
            sr_rgb = cv2.cvtColor(lab_u, cv2.COLOR_LAB2RGB)
        cur = sr_rgb
        etapes.append(f"upscale:{sr_tag}")
    elif needs_deconv and not nafnet_info.get("applied"):
        lab_u = cv2.cvtColor(cur, cv2.COLOR_RGB2LAB)
        l_f = lab_u[:, :, 0].astype(np.float32)
        l_blur = cv2.GaussianBlur(l_f, (0, 0), 1.2)
        l_sharp = np.clip(l_f + 1.0 * (l_f - l_blur), 0.0, 255.0)
        lab_u[:, :, 0] = np.round(l_sharp).astype(np.uint8)
        cur = cv2.cvtColor(lab_u, cv2.COLOR_LAB2RGB)
        etapes.append("edge_refine")

    # Restauration faciale haute fidélité GFPGANv1.4 sur vrai visage humain non masqué
    can_face = (
        restore_face
        and fve is not None
        and not has_partial_mask_or_occlusion
        and medium != "dessin_2d_plat"
        and nature_sujet in ("personne_reelle", "auto")
        and bool(avail.get("gfpgan"))
        and (needs_deconv or is_noisy or bool(diagnostic.get("est_floue")))
        and (dev_pref != "cpu" or os.environ.get("AURORA_GFPGAN_CPU_FORCE", "0") == "1")
    )
    if can_face and fve is not None:
        cur, face_info = fve.restore_face_identity_locked(
            cur,
            fidelity_weight=0.76,
            skip_if_masked=has_partial_mask_or_occlusion,
        )
        if face_info.get("applied"):
            etapes.append("GFPGANv1.4_identity_locked")

    if medium == "dessin_2d_plat":
        smooth = cv2.bilateralFilter(cur, d=5, sigmaColor=16, sigmaSpace=16)
        lab_c = cv2.cvtColor(cur, cv2.COLOR_RGB2LAB)
        l_c = lab_c[:, :, 0].astype(np.float32)
        gx_c = cv2.Scharr(l_c, cv2.CV_32F, 1, 0) / 16.0
        gy_c = cv2.Scharr(l_c, cv2.CV_32F, 0, 1) / 16.0
        g_c = cv2.dilate(np.hypot(gx_c, gy_c), np.ones((3, 3), np.uint8))
        w_edge = np.clip((g_c - 6.0) / 24.0, 0.0, 1.0)[..., None]
        l_edge = np.clip(l_c + 1.25 * (l_c - cv2.GaussianBlur(l_c, (0, 0), 1.25)), 0.0, 255.0)
        k_ec = np.ones((5, 5), np.uint8)
        lab_c[:, :, 0] = np.round(np.clip(l_edge, cv2.erode(l_c, k_ec), cv2.dilate(l_c, k_ec))).astype(np.uint8)
        cur_edge = cv2.cvtColor(lab_c, cv2.COLOR_LAB2RGB)
        cur = np.clip(
            np.round(w_edge * cur_edge.astype(np.float32) + (1.0 - w_edge) * smooth.astype(np.float32)),
            0,
            255,
        ).astype(np.uint8)
        etapes.append("cartoon_contour_guided")

    diag_apres = diagnostiquer_flou_et_degradation(cur)
    h1, w1 = cur.shape[:2]
    return cur, {
        "applique": bool(etapes),
        "etapes": etapes,
        "taille_avant": [w0, h0],
        "taille_apres": [w1, h1],
        "ratio_avant": round(w0 / max(float(h0), 1.0), 5),
        "ratio_apres": round(w1 / max(float(h1), 1.0), 5),
        "edge_width_avant_px": diagnostic.get("edge_width_p50_px"),
        "edge_width_apres_px": diag_apres.get("edge_width_p50_px"),
        "diag_apres": diag_apres,
        "noise_info": noise_info,
        "nafnet": nafnet_info,
        "face_restore": face_info,
    }


def _decrire_sujet_flou_vlm(rgb_or_rgba_path: str | Path) -> str:
    """Description factuelle concise VLM d'un sujet encore flou après RealESRGAN+RL."""
    try:
        import urllib.request
        import vlm_judge

        model_pref = os.environ.get("AURORA_VISION_MODEL") or "qwen3-vl:8b-instruct"
        ollama_url = os.environ.get("AURORA_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
        with urllib.request.urlopen(f"{ollama_url}/api/tags", timeout=2.0) as _r:
            tags = {m.get("name", "") for m in (json.loads(_r.read().decode("utf-8")).get("models") or [])}
        if model_pref not in tags and "qwen3-vl:8b" in tags:
            model_pref = "qwen3-vl:8b"
        q = (
            "Inspect ONLY this blurry cutout image carefully. In 20 to 40 concise English words, describe factually "
            "the subject species/type, head/face features, armor/clothing, exact colors, and EVERY visible prop, wing, "
            "accessory, pedestal or glowing/crystalline object next to or behind the subject with their exact colors, "
            "without inventing unseen items."
        )
        raw = vlm_judge.ask_vlm(
            [str(rgb_or_rgba_path)],
            q,
            schema_hint='{"description_en": "..."}',
            model=model_pref,
            timeout=60,
        )
        try:
            req = urllib.request.Request(
                f"{ollama_url}/api/generate",
                data=json.dumps({"model": model_pref, "keep_alive": 0}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=8) as _rr:
                _rr.read()
        except Exception:
            pass
        if isinstance(raw, dict):
            return str(raw.get("description_en") or "").strip()
    except Exception:
        pass
    return ""


def _pad_square_studio_margin(rgba_arr: np.ndarray, *, target_occ: float = 0.74) -> np.ndarray:
    """Centre le sujet dans un canevas RGBA carré avec marge studio (>=13%) pour éviter le recadrage img2img."""
    arr = np.asarray(rgba_arr, dtype=np.uint8)
    h, w = arr.shape[:2]
    ys, xs = np.nonzero(arr[..., 3] > 24)
    if len(xs) < 32:
        return arr
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    bw, bh = x1 - x0 + 1, y1 - y0 + 1
    side = max(h, w, int(round(float(max(bw, bh)) / max(float(target_occ), 0.35))))
    if side == h == w and x0 >= int(0.08 * side) and (side - 1 - x1) >= int(0.08 * side):
        return arr
    canvas = np.zeros((side, side, 4), dtype=np.uint8)
    ox = (side - bw) // 2
    oy = (side - bh) // 2
    canvas[oy:oy + bh, ox:ox + bw] = arr[y0:y1 + 1, x0:x1 + 1]
    return canvas


def _extraire_palette_couleurs_en(rgba_arr: np.ndarray) -> str:
    """Extrait de façon déterministe les familles de teintes HSV présentes sur le sujet détouré."""
    arr = np.asarray(rgba_arr, dtype=np.uint8)
    fg = arr[..., 3] > 127
    if int(fg.sum()) < 64:
        return ""
    hsv = cv2.cvtColor(arr[..., :3], cv2.COLOR_RGB2HSV)
    sel = fg & (hsv[..., 1] >= 40) & (hsv[..., 2] >= 35)
    total = max(float(fg.sum()), 1.0)
    hues = hsv[..., 0][sel]
    if hues.size == 0:
        return ""
    names = [
        (0, 14, "red"),
        (14, 28, "orange/bronze"),
        (28, 38, "yellow/gold"),
        (38, 74, "green"),
        (74, 102, "cyan/ice-blue"),
        (102, 128, "blue"),
        (128, 154, "purple/violet"),
        (154, 174, "magenta/pink"),
        (174, 181, "red"),
    ]
    found: list[str] = []
    for h_lo, h_hi, label in names:
        frac = float(((hues >= h_lo) & (hues < h_hi)).sum()) / total
        if frac >= 0.015 and label not in found:
            found.append(label)
    return ", ".join(found)


def _restaurer_chrominance_sous_saturee_lab(cand_rgba: np.ndarray, src_rgba: np.ndarray) -> np.ndarray:
    """Préserve 100% de L* net tout en récupérant la teinte (a*, b*) des accessoires pâles désaturés."""
    c_arr = np.asarray(cand_rgba, dtype=np.uint8).copy()
    s_arr = np.asarray(src_rgba, dtype=np.uint8)
    if s_arr.shape[:2] != c_arr.shape[:2]:
        s_arr = np.asarray(
            Image.fromarray(s_arr, mode="RGBA").resize((c_arr.shape[1], c_arr.shape[0]), Image.Resampling.BILINEAR),
            dtype=np.uint8,
        )
    fg_c = c_arr[..., 3] > 127
    fg_s = cv2.dilate((s_arr[..., 3] > 100).astype(np.uint8), np.ones((15, 15), np.uint8)) > 0
    cand_lab = cv2.cvtColor(c_arr[..., :3], cv2.COLOR_RGB2LAB).astype(np.float32)
    src_lab = cv2.cvtColor(s_arr[..., :3], cv2.COLOR_RGB2LAB).astype(np.float32)
    a_c, b_c = cand_lab[..., 1] - 128.0, cand_lab[..., 2] - 128.0
    a_s, b_s = src_lab[..., 1] - 128.0, src_lab[..., 2] - 128.0
    ch_c = np.hypot(a_c, b_c)
    ch_s = np.hypot(a_s, b_s)
    # Seulement là où la source était franchement teintée (C* >= 14) et le candidat s'est délavé (< 45 %)
    desat = fg_c & fg_s & (ch_s >= 14.0) & (ch_c < 0.45 * ch_s)
    if int(desat.sum()) < 32:
        return c_arr
    # Diffuser doucement (a*, b*) source sans toucher L* net
    a_s_smooth = cv2.GaussianBlur(a_s, (7, 7), 1.5)
    b_s_smooth = cv2.GaussianBlur(b_s, (7, 7), 1.5)
    blend_w = np.clip((0.50 * ch_s - ch_c) / np.maximum(0.50 * ch_s, 1.0), 0.0, 0.85)
    cand_lab[..., 1][desat] = np.clip(128.0 + (1.0 - blend_w[desat]) * a_c[desat] + blend_w[desat] * a_s_smooth[desat], 0.0, 255.0)
    cand_lab[..., 2][desat] = np.clip(128.0 + (1.0 - blend_w[desat]) * b_c[desat] + blend_w[desat] * b_s_smooth[desat], 0.0, 255.0)
    rgb_out = cv2.cvtColor(np.clip(np.round(cand_lab), 0, 255).astype(np.uint8), cv2.COLOR_LAB2RGB)
    c_arr[..., :3] = rgb_out
    c_arr[c_arr[..., 3] == 0, :3] = 0
    return c_arr


def _mesurer_nettete_normalisee_deblur(
    pre_rgba: np.ndarray,
    cand_rgba: np.ndarray,
    *,
    edge_pre_raw: float,
) -> dict[str, Any]:
    """Compare netteté pré/post à échelle identique (<=896 px) pour éviter tout biais de zoom Lanczos."""
    def _prep_896(rgba_in: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        arr = np.asarray(rgba_in, dtype=np.uint8)
        h, w = arr.shape[:2]
        max_d = max(h, w)
        if max_d > 896:
            sc = 896.0 / float(max_d)
            nw, nh = max(64, int(round(w * sc))), max(64, int(round(h * sc)))
            arr = np.asarray(
                Image.fromarray(arr, mode="RGBA").resize((nw, nh), Image.Resampling.LANCZOS),
                dtype=np.uint8,
            )
        fg = arr[..., 3] > 127
        comp = np.full((arr.shape[0], arr.shape[1], 3), 255, dtype=np.uint8)
        a_f = (arr[..., 3:4].astype(np.float32)) / 255.0
        comp = np.clip(np.round(arr[..., :3].astype(np.float32) * a_f + 255.0 * (1.0 - a_f)), 0, 255).astype(np.uint8)
        return comp, fg, cv2.cvtColor(comp, cv2.COLOR_RGB2GRAY).astype(np.float32)

    pre_rgb, pre_fg, pre_lum = _prep_896(pre_rgba)
    cand_rgb, cand_fg, cand_lum = _prep_896(cand_rgba)
    diag_cand = diagnostiquer_flou_et_degradation(cand_rgb, alpha=(cand_fg.astype(np.uint8) * 255))

    _, pre_roi = _derive_fg_mask_and_bbox(pre_rgb, pre_fg.astype(np.uint8) * 255)
    ew_pre_nat, _, _ = _mesurer_largeur_contours_et_anisotropie(pre_lum, pre_fg, pre_roi)
    ew_cand_nat = float(diag_cand.get("edge_width_p50_px") or 99.0)

    def _interior_metrics(lum: np.ndarray, fg: np.ndarray) -> tuple[float, float]:
        fg_i = cv2.erode(fg.astype(np.uint8), np.ones((11, 11), np.uint8)) > 0
        sel = fg_i if int(fg_i.sum()) >= 64 else fg
        if int(sel.sum()) < 16:
            return 1.0, 0.5
        gx = cv2.Scharr(lum, cv2.CV_32F, 1, 0) / 16.0
        gy = cv2.Scharr(lum, cv2.CV_32F, 0, 1) / 16.0
        ten = (gx * gx + gy * gy)[sel]
        hf = np.abs(lum - cv2.GaussianBlur(lum, (5, 5), 1.0))[sel]
        return float(np.percentile(ten, 90)), float(np.percentile(hf, 90))

    ten90_pre, hf90_pre = _interior_metrics(pre_lum, pre_fg)
    ten90_cand, hf90_cand = _interior_metrics(cand_lum, cand_fg)
    ten90_ratio = ten90_cand / max(ten90_pre, 1.0)
    hf90_ratio = hf90_cand / max(hf90_pre, 0.5)
    ew_ratio = ew_cand_nat / max(ew_pre_nat, 0.5)

    classic_crisp = bool(ew_cand_nat < 2.5 and ew_cand_nat < 0.85 * max(edge_pre_raw, ew_pre_nat))
    detail_crisp = bool(
        ew_cand_nat < 3.8
        and ew_ratio <= 0.84
        and ten90_ratio >= 1.65
        and hf90_ratio >= 1.45
    )
    return {
        "sharp_ok": bool(classic_crisp or detail_crisp),
        "classic_crisp": classic_crisp,
        "detail_crisp": detail_crisp,
        "ew_pre_nat": round(ew_pre_nat, 4),
        "ew_cand_nat": round(ew_cand_nat, 4),
        "ew_ratio": round(ew_ratio, 3),
        "ten90_ratio": round(ten90_ratio, 3),
        "hf90_ratio": round(hf90_ratio, 3),
        "diag_after": diag_cand,
    }


def deflouter_generatif_semantique(
    rgba_arr: np.ndarray,
    diag_pre: dict[str, Any],
    semantic_info: dict[str, Any] | None = None,
    *,
    work_dir: Path | None = None,
    log=print,
    nature_sujet: str = "auto",
    medium: str = "auto",
    keep_accessories: bool = True,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Passe de défloutage génératif sémantique (`VAEEncode` sans `ReferenceLatent`, `denoise=0.54..0.48`)
    uniquement lorsqu'un flou sévère persiste après `RealESRGAN_x4plus + RL` (`edge_width >= 3.6 px`
    ou flou optique/mouvement résiduel), verrouillée par conservation silhouette/palette et gain net réel."""
    edge_pre = float(diag_pre.get("edge_width_p50_px") or 0.0)
    severe_blur = bool(
        edge_pre >= 3.0
        or diag_pre.get("flou_mouvement")
        or (diag_pre.get("flou_optique_defocus") and edge_pre >= 2.8)
    )
    if not severe_blur:
        return rgba_arr, {"applique": False, "raison": "deja_net", "edge_width_avant_px": round(edge_pre, 4)}
    if os.environ.get("AURORA_GENERATIVE_DEBLUR", "1") == "0":
        return rgba_arr, {"applique": False, "raison": "desactive_env", "edge_width_avant_px": round(edge_pre, 4)}

    try:
        import anatomie_vues_3d as av3d
        import flux_reference_synth as frs
    except Exception as exc:
        return rgba_arr, {"applique": False, "raison": f"import_indisponible:{exc}"}

    if not av3d.assurer_comfyui(delai_s=15.0):
        return rgba_arr, {"applique": False, "raison": "comfyui_indisponible"}

    work_rgba = _pad_square_studio_margin(rgba_arr, target_occ=0.74)
    sem = semantic_info or {}
    desc_parts = []
    if str(sem.get("sujet_desc_en") or "").strip():
        desc_parts.append(str(sem["sujet_desc_en"]).strip())
    attrs = [str(x).strip() for x in (sem.get("attributs_verrouilles_en") or []) if str(x).strip()]
    if attrs:
        desc_parts.append(", ".join(attrs))
    palette_en = _extraire_palette_couleurs_en(work_rgba)

    import tempfile

    td_ctx = tempfile.TemporaryDirectory() if work_dir is None else None
    tmp_root = Path(td_ctx.name) if td_ctx is not None else Path(work_dir)
    tmp_root.mkdir(parents=True, exist_ok=True)
    try:
        pre_rgba_p = tmp_root / "deblur_pre_rgba.png"
        pre_white_p = tmp_root / "deblur_pre_white.png"
        im_rgba = Image.fromarray(np.asarray(work_rgba, dtype=np.uint8), mode="RGBA")
        im_rgba.save(pre_rgba_p, format="PNG")
        fond = Image.new("RGB", im_rgba.size, (255, 255, 255))
        fond.paste(im_rgba, mask=im_rgba.getchannel("A"))
        fond.save(pre_white_p, format="PNG")

        if not desc_parts:
            vlm_desc = _decrire_sujet_flou_vlm(pre_white_p)
            if vlm_desc:
                desc_parts.append(vlm_desc)
        desc_clause = ", ".join(desc_parts) if desc_parts else "the exact subject shown"
        palette_clause = (
            f"strictly preserve ALL distinct hues present ({palette_en}) including pale cyan/blue or glowing accents, "
            if palette_en
            else ""
        )

        h0, w0 = work_rgba.shape[:2]
        aspect = max(0.45, min(2.2, float(w0) / max(float(h0), 1.0)))
        h_f = math.sqrt(float(896 * 896) / aspect)
        w_f = h_f * aspect
        w_flux = int(np.clip(round(w_f / 64.0) * 64, 640, 1280))
        h_flux = int(np.clip(round(h_f / 64.0) * 64, 640, 1280))

        positif = (
            f"deblur and restore razor-sharp micro-details of this exact subject ({desc_clause}), "
            f"{palette_clause}"
            "strictly identical silhouette, proportions, pose, colors and all accessories/base elements, "
            "zero hallucination, crisp eyes and sharp textures, clean pure solid white studio background (#FFFFFF)"
        )
        negatif = (
            "blurry, out of focus, motion blur, JPEG compression blocks, mushy edges, melted face, "
            "changed pose, altered silhouette, invented objects, altered colors, desaturated accents, cropped body, "
            "background scenery, floor shadow, watermark"
        )

        av3d.decharger_ollama_vram()
        best_res: tuple[float, np.ndarray, dict[str, Any]] | None = None
        essais_log: list[dict[str, Any]] = []
        # Retirer ReferenceLatent du conditionnement pendant l'img2img de défloutage pour éviter de réinjecter
        # la rampe floue dans le latent ; le latent initial VAEEncode (denoise 0.54/0.48) ancre déjà pose/silhouette/couleurs.
        for idx_try, den in enumerate((0.54, 0.48)):
            run_id_try = f"deblur_{os.getpid()}_{idx_try}"
            r_fx = frs.synth(
                positif,
                run_id_try,
                output_dir=tmp_root,
                width=w_flux,
                height=h_flux,
                steps=20,
                seed=241 + idx_try * 97,
                reference_image=str(pre_white_p),
                reference_denoise=den,
                negative_prompt=negatif,
                use_source_latent=True,
                cfg_scale=3.2,
                anchor_conditioning=False,
            )
            cand_raw_p = r_fx.get("reference_path")
            if not r_fx.get("ok") or not cand_raw_p or not Path(cand_raw_p).is_file():
                essais_log.append({"denoise": den, "ok": False, "error": r_fx.get("error")})
                continue

            with Image.open(cand_raw_p) as cim:
                cand_rgb_nat = cim.convert("RGB")
            cand_nat_rgba_im, _ = detourer_sujet_intelligent(
                cand_rgb_nat,
                nature_sujet=nature_sujet,
                medium=medium,
                keep_accessories=keep_accessories,
            )
            cand_nat_arr = np.asarray(cand_nat_rgba_im.convert("RGBA"), dtype=np.uint8)

            cand_rgba_im = av3d._resize_rgba_premult(cand_nat_rgba_im, (w0, h0))
            cand_rgba_arr = np.array(cand_rgba_im.convert("RGBA"), dtype=np.uint8, copy=True)
            cand_rgba_p = tmp_root / f"deblur_cand_{idx_try}_rgba.png"
            cand_rgba_im.save(cand_rgba_p, format="PNG")

            fid = av3d.verifier_fidelite_geometrique_et_chromatique(
                cand_rgba_p, pre_rgba_p, min_iou=0.78, min_chroma=0.85
            )
            if float(fid.get("conservation_chromatique") or 0.0) < 0.85:
                cand_rgba_arr = _restaurer_chrominance_sous_saturee_lab(cand_rgba_arr, work_rgba)
                cand_nat_arr = _restaurer_chrominance_sous_saturee_lab(cand_nat_arr, work_rgba)
                Image.fromarray(cand_rgba_arr, mode="RGBA").save(cand_rgba_p, format="PNG")
                fid = av3d.verifier_fidelite_geometrique_et_chromatique(
                    cand_rgba_p, pre_rgba_p, min_iou=0.78, min_chroma=0.85
                )

            sharp = _mesurer_nettete_normalisee_deblur(work_rgba, cand_nat_arr, edge_pre_raw=edge_pre)
            diag_c = dict(sharp["diag_after"])
            if sharp["detail_crisp"]:
                diag_c["est_floue"] = False
                diag_c["flou_optique_defocus"] = False
            diag_c["sharpness_gain"] = {
                "ew_ratio": sharp["ew_ratio"],
                "ten90_ratio": sharp["ten90_ratio"],
                "hf90_ratio": sharp["hf90_ratio"],
            }
            edge_after = float(sharp["ew_cand_nat"])
            iou_eff = max(float(fid.get("iou_shape") or 0.0), float(fid.get("iou_canvas") or 0.0))
            fid_ok = bool(fid.get("ok")) and iou_eff >= 0.84
            sharp_ok = bool(sharp["sharp_ok"])
            entry = {
                "denoise": den,
                "edge_after_px": round(edge_after, 4),
                "iou_shape": fid.get("iou_shape"),
                "iou_canvas": fid.get("iou_canvas"),
                "conservation_chromatique": fid.get("conservation_chromatique"),
                "ten90_ratio": sharp["ten90_ratio"],
                "hf90_ratio": sharp["hf90_ratio"],
                "fid_ok": fid_ok,
                "sharp_ok": sharp_ok,
                "diag_after": diag_c,
            }
            essais_log.append(entry)
            log(
                f"[photo_rectifier] defloutage generatif denoise={den:.2f}: "
                f"edge={sharp['ew_pre_nat']:.2f}->{edge_after:.2f}px, ten90=x{sharp['ten90_ratio']:.2f}, "
                f"IoU={fid.get('iou_shape')}/{fid.get('iou_canvas')}, chroma={fid.get('conservation_chromatique')}"
            )
            if fid_ok and sharp_ok:
                best_res = (edge_after, cand_rgba_arr, entry)
                break

        av3d.liberer_comfyui_vram()
        if best_res is not None:
            edge_fin, best_arr, best_meta = best_res
            return np.array(best_arr, dtype=np.uint8, copy=True), {
                "applique": True,
                "methode": "flux2_img2img_semantic",
                "denoise": best_meta["denoise"],
                "description_en": desc_clause,
                "palette_en": palette_en,
                "edge_width_avant_px": round(edge_pre, 4),
                "edge_width_apres_px": round(edge_fin, 4),
                "iou_shape": best_meta["iou_shape"],
                "iou_canvas": best_meta["iou_canvas"],
                "conservation_chromatique": best_meta["conservation_chromatique"],
                "ten90_ratio": best_meta["ten90_ratio"],
                "hf90_ratio": best_meta["hf90_ratio"],
                "diag_apres": best_meta["diag_after"],
                "essais": essais_log,
            }
        return rgba_arr, {
            "applique": False,
            "raison": "aucun_candidat_valide",
            "edge_width_avant_px": round(edge_pre, 4),
            "essais": essais_log,
        }
    finally:
        if td_ctx is not None:
            td_ctx.cleanup()


def _detecter_intention_prompt(prompt: str) -> tuple[str, str]:
    """Distinction déterministe entre fidélité stricte et modification ciblée demandée."""
    txt = re.sub(r"\s+", " ", str(prompt or "")).strip()
    if not txt:
        return "fidelite_stricte", ""
    low = txt.casefold()
    edit_rx = re.compile(
        r"(?:\b(?:ajout\w*|retir\w*|enlev\w*|supprim\w*|remplac\w*|chang\w*|modifi\w*|"
        r"transform\w*|convert\w*\s+en\s+(?:version|style)|mets[- ]?(?:lui|le|la)|habill\w*|"
        r"porte\s+(?:un|une|des)|avec\s+(?:un|une|des|chapeau|casquette|lunettes|cape|epee|couronne|aile)|"
        r"sans\s+(?:echarpe|lunettes|chapeau|vetement|fond)|add\b|remove\b|replace\b|change\b|"
        r"wear(?:ing)?\b|give\s+(?:him|her|it)\b|turn\s+into\b|in\s+realistic\s+style|in\s+cartoon\s+style)\b|"
        r"\ben\s+version\s+(?:r[eé]aliste|cartoon|anime|animatique|3d)\b|\ben\s+style\s+[a-z0-9_-]+)",
        re.I,
    )
    m = edit_rx.search(low)
    if m:
        return "modification_ciblee", txt
    return "fidelite_stricte", ""


def analyser_semantique_photo_3d(
    image_path: str | Path,
    prompt: str = "",
    *,
    unload_vlm: bool = True,
) -> dict[str, Any]:
    """Analyse sémantique universelle VLM + fallback CV2 d'une photo uploadée + intention prompt."""
    img_p = Path(image_path)
    mode_intention, modifs_det = _detecter_intention_prompt(prompt)

    det_cartoon = False
    has_human_face = False
    try:
        import cartoon_2d_volumizer as c2v

        with Image.open(img_p) as _im:
            dres = c2v.detecter_aplat_cartoon_2d(_im.convert("RGBA"))
            det_cartoon = bool(dres.get("is_cartoon_2d") and float(dres.get("confidence", 0.0)) >= 0.68)
    except Exception:
        det_cartoon = False

    if not det_cartoon:
        try:
            from face_restore import detect_face_bbox

            if detect_face_bbox(str(img_p), allow_silhouette=False) is not None:
                has_human_face = True
        except Exception:
            has_human_face = False

    def _fallback_dict() -> dict[str, Any]:
        if det_cartoon:
            nature_fb = "personnage_cartoon_2d"
            medium_fb = "dessin_2d_plat"
            cible_fb = "animatique"
        elif has_human_face:
            nature_fb = "personne_reelle"
            medium_fb = "photo_reelle"
            cible_fb = "realisme"
        else:
            nature_fb = "objet"
            medium_fb = "photo_reelle"
            cible_fb = "realisme"
        return {
            "nature_sujet": nature_fb,
            "medium_origine": medium_fb,
            "cible_rendu": cible_fb,
            "mode_intention": mode_intention,
            "modifications_demandees": modifs_det,
            "profil_facial_type": "visage_plat",
            "attributs_verrouilles_en": [],
            "source": "heuristique",
        }

    schema_hint = (
        '{"nature_sujet": "personne_reelle|personnage_cartoon_2d|personnage_3d_animatique|animal_creature|objet", '
        '"medium_origine": "photo_reelle|rendu_3d_animatique|dessin_2d_plat", '
        '"cible_rendu": "realisme|animatique", '
        '"mode_intention": "fidelite_stricte|modification_ciblee", '
        '"modifications_demandees": "...", '
        '"profil_facial_type": "visage_plat|museau_court|museau_allonge", '
        '"sujet_desc_en": "concise factual 18-35 word description ONLY of the isolated foreground subject (type, face, clothing/armor, exact colors, held items or attached base props — NEVER background scenery like cafe, chairs, sidewalk, trees, walls or pedestrians)", '
        '"attributs_verrouilles_en": ["..."]}'
    )
    prompt_info = str(prompt or "").strip() or "(empty — recreate faithfully as shown)"
    question = (
        f"Inspect ONLY this reference image carefully alongside the user request: {prompt_info!r}.\n"
        "Classify strictly in JSON:\n"
        "- nature_sujet: one of personne_reelle, personnage_cartoon_2d, personnage_3d_animatique, animal_creature, objet.\n"
        "- medium_origine: photo_reelle (camera photo), rendu_3d_animatique (3D CGI render), or dessin_2d_plat (2D flat illustration/cartoon/anime).\n"
        "- cible_rendu: realisme if real photo or user requests realistic style; animatique if cartoon/3D animated style or user requests cartoon/animated style.\n"
        "- mode_intention: fidelite_stricte if prompt asks to faithfully reproduce/convert to 3D as shown without changing appearance; modification_ciblee ONLY if prompt asks to add/remove/change specific items or switch style.\n"
        "- modifications_demandees: concise summary of requested changes, or empty string if fidelite_stricte.\n"
        "- profil_facial_type: visage_plat (human, flat-faced cartoon rabbit/cat/owl/robot/object with nose flush on face), museau_court (short blunt snout), or museau_allonge (long projecting canine/shark/fox snout).\n"
        "- sujet_desc_en: concise factual English description (18-35 words) ONLY of the isolated foreground subject itself (subject type, head/face, hair, clothing/armor, shoes, ALL exact surface colors, held props/wings, or studio figure crystals/base). STRICTLY OMIT all background scenery (no cafe, chairs, tables, street, sidewalk, plants, buildings, or passersby).\n"
        "- attributs_verrouilles_en: exhaustive list of short English noun phrases naming EVERY visible part/color ON the isolated foreground subject (clothes, scarf, star, bracelets, glasses, hair, shoes, held/base props). NEVER list removed background objects (no cafe, chairs, tables, plants, sidewalk, pedestrians)."
    )

    try:
        import vlm_judge

        model_pref = os.environ.get("AURORA_VISION_MODEL") or "qwen3-vl:8b-instruct"
        if not os.environ.get("AURORA_VLM_MOCK"):
            try:
                import urllib.request

                ollama_url = os.environ.get("AURORA_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
                with urllib.request.urlopen(f"{ollama_url}/api/tags", timeout=2.0) as _resp:
                    tags = {m.get("name", "") for m in (json.loads(_resp.read().decode("utf-8")).get("models") or [])}
                if model_pref not in tags and "qwen3-vl:8b" in tags:
                    model_pref = "qwen3-vl:8b"
            except Exception:
                return _fallback_dict()

        raw = vlm_judge.ask_vlm([str(img_p)], question, schema_hint=schema_hint, model=model_pref, timeout=90)
        if unload_vlm:
            try:
                import urllib.request

                ollama_url = os.environ.get("AURORA_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
                req = urllib.request.Request(
                    f"{ollama_url}/api/generate",
                    data=json.dumps({"model": model_pref, "keep_alive": 0}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=8) as _r:
                    _r.read()
            except Exception:
                pass
        if not isinstance(raw, dict):
            return _fallback_dict()
    except Exception:
        return _fallback_dict()

    nat = str(raw.get("nature_sujet") or "").strip().lower()
    if nat not in {"personne_reelle", "personnage_cartoon_2d", "personnage_3d_animatique", "animal_creature", "objet"}:
        nat = _fallback_dict()["nature_sujet"]
    med = str(raw.get("medium_origine") or "").strip().lower()
    if med not in {"photo_reelle", "rendu_3d_animatique", "dessin_2d_plat"}:
        med = "dessin_2d_plat" if det_cartoon else "photo_reelle"
    if det_cartoon and med == "photo_reelle" and not has_human_face:
        med = "dessin_2d_plat"

    cible = str(raw.get("cible_rendu") or "").strip().lower()
    if cible not in {"realisme", "animatique"}:
        cible = "animatique" if med in {"dessin_2d_plat", "rendu_3d_animatique"} else "realisme"

    vlm_mode = str(raw.get("mode_intention") or "").strip().lower()
    eff_mode = "modification_ciblee" if (mode_intention == "modification_ciblee" or vlm_mode == "modification_ciblee") else "fidelite_stricte"
    if mode_intention == "fidelite_stricte" and any(
        w in str(prompt or "").casefold() for w in ("fidel", "fidèl", "tel quel", "reproduire", "identique")
    ):
        eff_mode = "fidelite_stricte"
    modifs = modifs_det if eff_mode == "modification_ciblee" else ""
    if not modifs and eff_mode == "modification_ciblee":
        modifs = str(raw.get("modifications_demandees") or "").strip()

    prof = str(raw.get("profil_facial_type") or "").strip().lower()
    if prof not in {"visage_plat", "museau_court", "museau_allonge"}:
        prof = "visage_plat"

    attrs_raw = raw.get("attributs_verrouilles_en")
    if isinstance(attrs_raw, list):
        attrs = [str(x).strip() for x in attrs_raw if str(x).strip()]
    elif isinstance(attrs_raw, str) and attrs_raw.strip():
        attrs = [s.strip() for s in attrs_raw.split(",") if s.strip()]
    else:
        attrs = []

    return {
        "nature_sujet": nat,
        "medium_origine": med,
        "cible_rendu": cible,
        "mode_intention": eff_mode,
        "modifications_demandees": modifs,
        "profil_facial_type": prof,
        "sujet_desc_en": str(raw.get("sujet_desc_en") or "").strip(),
        "attributs_verrouilles_en": attrs,
        "source": "vlm",
    }


def _get_rembg_session(model_name: str):
    """Cache paresseux de session rembg par nom de modèle ONNX."""
    if model_name in _REMBG_SESSIONS_CACHE:
        return _REMBG_SESSIONS_CACHE[model_name]
    import rembg

    sess = rembg.new_session(model_name)
    _REMBG_SESSIONS_CACHE[model_name] = sess
    return sess


def _filtrer_composantes_avec_accessoires(
    alpha_u8: np.ndarray,
    *,
    keep_accessories: bool = True,
) -> np.ndarray:
    """Élimine bandeaux de texte, filigranes et bruit périphérique tout en préservant les accessoires proches."""
    out = np.asarray(alpha_u8, dtype=np.uint8).copy()
    h, w = out.shape[:2]
    bin_mask = (out > 15).astype(np.uint8)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(bin_mask, connectivity=8)
    if num_labels <= 2:
        return out

    areas = stats[1:, cv2.CC_STAT_AREA]
    main_idx = int(np.argmax(areas)) + 1
    max_area = float(stats[main_idx, cv2.CC_STAT_AREA])
    diag = math.hypot(h, w)
    prox_thresh = 0.06 * diag

    main_mask = labels == main_idx
    dist_to_main = cv2.distanceTransform((~main_mask).astype(np.uint8), cv2.DIST_L2, 5)
    edge_pad = max(4, int(round(0.03 * min(h, w))))

    for comp_idx in range(1, num_labels):
        if comp_idx == main_idx:
            continue
        c_area = float(stats[comp_idx, cv2.CC_STAT_AREA])
        c_left = int(stats[comp_idx, cv2.CC_STAT_LEFT])
        c_top = int(stats[comp_idx, cv2.CC_STAT_TOP])
        c_w = int(stats[comp_idx, cv2.CC_STAT_WIDTH])
        c_h = int(stats[comp_idx, cv2.CC_STAT_HEIGHT])
        touches_edge = bool(c_left <= 1 or c_top <= 1 or (c_left + c_w) >= (w - 1) or (c_top + c_h) >= (h - 1))
        near_border = bool(
            c_left <= edge_pad
            or c_top <= edge_pad
            or (c_left + c_w) >= (w - edge_pad)
            or (c_top + c_h) >= (h - edge_pad)
        )
        min_d = float(dist_to_main[labels == comp_idx].min())

        is_text_banner = (
            c_w > 3.2 * max(c_h, 1)
            and c_area < 0.35 * max_area
            and (near_border or min_d > 0.05 * diag)
        ) or (touches_edge and c_area < 0.15 * max_area and min_d > 0.04 * diag)
        is_thin_hairline = (
            c_area < 0.015 * max_area
            and (c_area / float(max(1, c_w * c_h))) < 0.08
            and max(c_w, c_h) > 16
        )
        if is_text_banner or is_thin_hairline or c_area < 0.0012 * max_area:
            out[labels == comp_idx] = 0
            continue
        if c_area >= 0.04 * max_area:
            continue
        if keep_accessories and min_d <= prox_thresh and not touches_edge:
            continue
        out[labels == comp_idx] = 0
    return out


def _proteger_blancs_internes_et_bords(
    rgb: np.ndarray,
    alpha_u8: np.ndarray,
) -> np.ndarray:
    """Protège les zones claires/blanches internes (oreilles, pelage blanc, écharpe) sur fond blanc."""
    h, w = rgb.shape[:2]
    rgbf = rgb.astype(np.float32)
    p = max(4, min(8, h // 12, w // 12))
    corners = np.concatenate(
        [
            rgbf[:p, :p].reshape(-1, 3),
            rgbf[:p, -p:].reshape(-1, 3),
            rgbf[-p:, :p].reshape(-1, 3),
            rgbf[-p:, -p:].reshape(-1, 3),
        ],
        axis=0,
    )
    bg_med = np.median(corners, axis=0)
    if float(np.std(corners, axis=0).mean()) > 18.0:
        return alpha_u8

    luma = 0.299 * rgbf[..., 0] + 0.587 * rgbf[..., 1] + 0.114 * rgbf[..., 2]
    gx = cv2.Sobel(luma, cv2.CV_32F, 1, 0, ksize=3) / 8.0
    gy = cv2.Sobel(luma, cv2.CV_32F, 0, 1, ksize=3) / 8.0
    gmag = np.hypot(gx, gy)
    bg_dist = np.max(np.abs(rgbf - bg_med[None, None, :]), axis=2)

    # Floodfill depuis les 4 coins avec barrière de gradient <= 3.5 (jamais traverser les contours)
    bg_seed = ((bg_dist <= 18.0) & (gmag <= 3.5)).astype(np.uint8)
    _, lbl = cv2.connectedComponents(bg_seed, connectivity=8)
    border_lbls = set(
        np.unique(np.concatenate([lbl[0, :], lbl[-1, :], lbl[:, 0], lbl[:, -1]]))
    ) - {0}
    outer_bg = np.isin(lbl, list(border_lbls))
    flood_fg = ~outer_bg

    out = alpha_u8.copy()
    if float(bg_med.min()) >= 232.0 and 0.02 <= float(flood_fg.mean()) <= 0.90:
        out[outer_bg & (out < 210)] = 0
        # Si des parties internes encloses par les contours sont blanches/claires, les restaurer à 255
        dist_in = cv2.distanceTransform(flood_fg.astype(np.uint8), cv2.DIST_L2, 5)
        solid_inner = flood_fg & (out < 240) & (dist_in >= 2.0)
        out[solid_inner] = 255
    return out


def _is_clean_studio_bg(rgb: np.ndarray) -> bool:
    """Détecte si l'image repose déjà sur un fond studio uniforme (évite un appel VLM inutile)."""
    h, w = rgb.shape[:2]
    p = max(4, min(10, h // 12, w // 12))
    rgbf = rgb.astype(np.float32)
    corners = np.concatenate(
        [
            rgbf[:p, :p].reshape(-1, 3),
            rgbf[:p, -p:].reshape(-1, 3),
            rgbf[-p:, :p].reshape(-1, 3),
            rgbf[-p:, -p:].reshape(-1, 3),
        ],
        axis=0,
    )
    return float(np.std(corners, axis=0).mean()) < 6.0 and float(np.median(corners)) >= 242.0


def _detect_clipped_edges_mask(alpha_u8: np.ndarray, vlm_clipped: list[str] | None = None) -> list[str]:
    """Combine l'observation VLM et le contact géométrique réel du masque avec les bords."""
    h, w = alpha_u8.shape[:2]
    edges: list[str] = []
    for e in vlm_clipped or []:
        s = str(e).strip().lower()
        if s in ("top", "bottom", "left", "right") and s not in edges:
            edges.append(s)
    band = max(1, min(3, min(h, w) // 250))
    checks = (
        ("top", bool((alpha_u8[:band, :] > 64).any())),
        ("bottom", bool((alpha_u8[-band:, :] > 64).any())),
        ("left", bool((alpha_u8[:, :band] > 64).any())),
        ("right", bool((alpha_u8[:, -band:] > 64).any())),
    )
    for name, hit in checks:
        if hit and name not in edges:
            edges.append(name)
    return edges


def detourer_sujet_intelligent(
    pil_img: Image.Image,
    nature_sujet: str = "auto",
    medium: str = "auto",
    keep_accessories: bool = True,
    prompt: str = "",
    grounding: dict[str, Any] | None = None,
    use_frontier_instance: bool = True,
) -> tuple[Image.Image, dict[str, Any]]:
    """Détourage multi-modèles conscient du sujet, des instances multiples, cheveux fins et aplats clairs."""
    rgb_pil = pil_img.convert("RGB")
    rgb = np.asarray(rgb_pil, dtype=np.uint8)
    override = os.environ.get("AURORA_RECTIFIER_MATTING", "").strip()

    # Voie frontière : Ancrage sémantique VLM + SAM 2.1 + BiRefNet_HR-matting + fusion SAM2Matting
    fve = _get_frontier_engine()
    avail = fve.frontier_models_available() if fve is not None else {}
    dev_pref = os.environ.get("AURORA_RECTIFIER_DEVICE", "auto").strip().lower()
    skip_for_flat_cartoon = (
        medium == "dessin_2d_plat" and grounding is None and not str(prompt or "").strip()
    )
    can_use_frontier = (
        not override
        and use_frontier_instance
        and not skip_for_flat_cartoon
        and fve is not None
        and bool(avail.get("birefnet_hr"))
        and (dev_pref != "cpu" or os.environ.get("AURORA_FRONTIER_CPU_FORCE", "0") == "1")
    )

    if can_use_frontier and fve is not None:
        try:
            eff_grounding = grounding
            if (
                eff_grounding is None
                and os.environ.get("AURORA_RECTIFIER_VLM", "1") == "1"
                and not _is_clean_studio_bg(rgb)
            ):
                import tempfile

                with tempfile.TemporaryDirectory() as td:
                    tmp_p = Path(td) / "ground_src.png"
                    rgb_pil.save(tmp_p, format="PNG")
                    eff_grounding = fve.ground_primary_subject_vlm(tmp_p, user_prompt=prompt)

            a_hr, hr_info = fve.compute_birefnet_hr_matte(rgb, max_res=1536)
            sam_info: dict[str, Any] = {"ok": False}
            fuse_info: dict[str, Any] = {"ok": False}

            if avail.get("sam2") and a_hr is not None:
                if eff_grounding is not None and eff_grounding.get("target_bbox"):
                    t_box = eff_grounding["target_bbox"]
                    t_pos = eff_grounding.get("target_pos_points")
                    t_neg = eff_grounding.get("exclude_neg_points")
                    e_boxes = eff_grounding.get("exclude_bboxes")
                else:
                    # Sans VLM (ex. fond studio ou skip_vlm) : amorcer SAM2 depuis le masque HR-matting
                    hr_bin = a_hr > 0.5
                    ys_h, xs_h = np.nonzero(hr_bin)
                    if len(xs_h) >= 64:
                        h_im, w_im = rgb.shape[:2]
                        t_box = [
                            1000.0 * float(xs_h.min()) / float(w_im),
                            1000.0 * float(ys_h.min()) / float(h_im),
                            1000.0 * float(xs_h.max() + 1) / float(w_im),
                            1000.0 * float(ys_h.max() + 1) / float(h_im),
                        ]
                        t_pos = [[0.5 * (t_box[0] + t_box[2]), 0.5 * (t_box[1] + t_box[3])]]
                        t_neg, e_boxes = [], []
                    else:
                        t_box, t_pos, t_neg, e_boxes = [0.0, 0.0, 1000.0, 1000.0], None, [], []

                m_sam, m_excl, sam_info = fve.segment_target_instance_sam2(
                    rgb,
                    t_box,
                    pos_points=t_pos,
                    neg_points=t_neg,
                    exclude_bboxes=e_boxes,
                )
                if sam_info.get("ok") and float((m_sam > 0.5).mean()) >= 0.005:
                    rgb_clean, alpha_u8, fuse_info = fve.fuse_instance_sam2_and_hr_matting(
                        rgb,
                        m_sam,
                        m_excl,
                        a_hr,
                        has_multiple_people=bool((eff_grounding or {}).get("has_multiple_people")),
                        framing_type=(eff_grounding or {}).get("framing_type"),
                    )
                    clipped = _detect_clipped_edges_mask(
                        alpha_u8, (eff_grounding or {}).get("clipped_edges")
                    )
                    bystanders_excluded = bool(
                        (eff_grounding or {}).get("exclude_bboxes")
                        and (sam_info.get("exclude_boxes_decoded", 0) > 0 or fuse_info.get("excl_fraction", 0.0) > 0.0)
                    )
                    rgba_arr = np.dstack([rgb_clean, alpha_u8])
                    return Image.fromarray(rgba_arr, mode="RGBA"), {
                        "ok": True,
                        "frontier_instance": True,
                        "modele": "SAM2.1+BiRefNet_HR-matting",
                        "nature_sujet": nature_sujet,
                        "medium": medium,
                        "keep_accessories": bool(keep_accessories),
                        "sam2": sam_info,
                        "birefnet_hr": hr_info,
                        "fusion": fuse_info,
                        "grounding": eff_grounding,
                        "bystanders_excluded": bystanders_excluded,
                        "clipped_edges": clipped,
                    }

            if a_hr is not None and float((a_hr > 0.5).mean()) >= 0.005:
                alpha_hr = np.clip(np.round(a_hr * 255.0), 0, 255).astype(np.uint8)
                alpha_hr = _proteger_blancs_internes_et_bords(rgb, alpha_hr)
                rgba_arr = np.dstack([rgb, alpha_hr])
                return Image.fromarray(rgba_arr, mode="RGBA"), {
                    "ok": True,
                    "frontier_instance": True,
                    "modele": "BiRefNet_HR-matting",
                    "nature_sujet": nature_sujet,
                    "medium": medium,
                    "keep_accessories": bool(keep_accessories),
                    "birefnet_hr": hr_info,
                    "grounding": eff_grounding,
                    "bystanders_excluded": False,
                    "clipped_edges": _detect_clipped_edges_mask(
                        alpha_hr, (eff_grounding or {}).get("clipped_edges")
                    ),
                }
        except Exception:
            pass

    models_tried: list[str] = []
    alpha_final: np.ndarray | None = None

    if override:
        order = (override, "birefnet-general", "u2net")
    elif nature_sujet == "personne_reelle" and medium in ("photo_reelle", "auto"):
        order = ("birefnet-portrait", "birefnet-general", "u2net_human_seg", "u2net")
    elif medium == "dessin_2d_plat":
        order = ("birefnet-general", "isnet-general-use", "u2net")
    else:
        order = ("birefnet-general", "isnet-general-use", "u2net")

    try:
        import rembg

        alphas: list[np.ndarray] = []
        for m_name in order:
            try:
                sess = _get_rembg_session(m_name)
                res_im = rembg.remove(rgb_pil, session=sess)
                a_m = np.asarray(res_im.convert("RGBA"), dtype=np.uint8)[..., 3]
                alphas.append(a_m)
                models_tried.append(m_name)
                if m_name == "birefnet-portrait":
                    # Union cœur avec birefnet-general pour préserver vêtements/accessoires sous le buste
                    try:
                        sess_g = _get_rembg_session("birefnet-general")
                        a_g = np.asarray(rembg.remove(rgb_pil, session=sess_g).convert("RGBA"), dtype=np.uint8)[..., 3]
                        alphas.append(a_g)
                        models_tried.append("birefnet-general")
                    except Exception:
                        pass
                    break
                if m_name == "birefnet-general" and medium != "dessin_2d_plat":
                    break
                if len(alphas) >= 2:
                    break
            except Exception:
                continue

        if alphas:
            if len(alphas) == 1:
                alpha_final = alphas[0].copy()
            elif nature_sujet == "personne_reelle":
                alpha_final = np.maximum(alphas[0], np.where(alphas[1] > 210, alphas[1], 0)).astype(np.uint8)
            else:
                # Fusion conservatrice protégeant zones fines/blanches sur cartoon 2D
                alpha_final = np.maximum(alphas[0], np.where(alphas[1] > 180, alphas[1], 0)).astype(np.uint8)
    except Exception:
        alpha_final = None

    ok_rembg = alpha_final is not None
    if alpha_final is None:
        fg_mask, _ = _derive_fg_mask_and_bbox(rgb, None)
        alpha_final = np.where(fg_mask, 255, 0).astype(np.uint8)
    else:
        alpha_final = _proteger_blancs_internes_et_bords(rgb, alpha_final)

    alpha_raw = alpha_final.astype(np.float32)
    alpha_clean = np.clip((alpha_raw - 32.0) * (255.0 / (238.0 - 32.0)), 0.0, 255.0).astype(np.uint8)
    alpha_clean = _filtrer_composantes_avec_accessoires(alpha_clean, keep_accessories=keep_accessories)

    rgba_arr = np.dstack([rgb, alpha_clean])
    return Image.fromarray(rgba_arr, mode="RGBA"), {
        "ok": ok_rembg,
        "frontier_instance": False,
        "modele": "+".join(models_tried) if models_tried else "fallback_floodfill",
        "nature_sujet": nature_sujet,
        "medium": medium,
        "keep_accessories": bool(keep_accessories),
    }


def cutout_for_modification_or_3d(
    image_path: str | Path,
    output_path: str | Path,
    *,
    nature_sujet: str = "auto",
    medium: str = "auto",
    keep_accessories: bool = True,
    prompt: str = "",
) -> dict[str, Any]:
    """Détoure proprement une image pour modification/ajout ou reconstruction 3D."""
    src = Path(image_path)
    dst = Path(output_path)
    if not src.is_file():
        return {"ok": False, "error": f"Fichier introuvable: {src}"}
    pil = Image.open(src)
    try:
        from PIL import ImageOps

        pil = ImageOps.exif_transpose(pil)
    except Exception:  # noqa: BLE001
        pass
    rgba_im, info = detourer_sujet_intelligent(
        pil,
        nature_sujet=nature_sujet,
        medium=medium,
        keep_accessories=keep_accessories,
        prompt=prompt,
    )
    dst.parent.mkdir(parents=True, exist_ok=True)
    rgba_im.save(dst, format="PNG")
    return {"ok": True, "path": str(dst), "size": list(rgba_im.size), **info}


def rectify_photo_for_3d(
    input_path: str,
    output_rgba_path: str,
    output_white_path: str | None = None,
    log=print,
    *,
    semantic: dict[str, Any] | None = None,
    medium: str = "auto",
    nature_sujet: str = "auto",
    apply_deblur: bool = True,
    skip_vlm: bool = False,
    keep_accessories: bool = True,
    prompt: str = "",
) -> dict[str, Any]:
    """Canonise une photo réelle ou illustration pour la 3D en restaurant la netteté et l'identité."""
    if not os.path.exists(input_path):
        return {"ok": False, "error": f"Fichier introuvable: {input_path}"}

    pil = Image.open(input_path)
    try:  # une photo de téléphone porte sa rotation en EXIF
        from PIL import ImageOps
        pil = ImageOps.exif_transpose(pil)
    except Exception:  # noqa: BLE001
        pass
    input_existing_alpha: np.ndarray | None = None
    if "A" in pil.getbands():
        _a_in = np.array(pil.getchannel("A"))
        _trans_ratio = float((_a_in < 25).mean())
        if 0.02 <= _trans_ratio <= 0.95:
            input_existing_alpha = _a_in
    bgr = cv2.cvtColor(np.array(pil.convert("RGB")), cv2.COLOR_RGB2BGR)

    avant_global = mesurer(bgr)
    rapport: dict[str, Any] = {"mesures_avant": {k: round(v, 2) for k, v in avant_global.items()}}
    log("[photo_rectifier] photo recue: luma %.0f/255, ombre %.0f%%, point blanc %.0f"
        % (avant_global["luma_moyenne"], 100 * avant_global["part_ombre"], avant_global["point_blanc"]))

    os.makedirs(os.path.dirname(os.path.abspath(output_rgba_path)), exist_ok=True)
    tmp = str(Path(output_rgba_path).with_name(Path(output_rgba_path).stem + "_reperage.png"))

    eff_sem = semantic
    if eff_sem is None and not skip_vlm and os.environ.get("AURORA_RECTIFIER_VLM", "1") == "1":
        try:
            eff_sem = analyser_semantique_photo_3d(input_path, prompt=prompt, unload_vlm=True)
        except Exception:
            eff_sem = None
    eff_nature = nature_sujet if nature_sujet != "auto" else str((eff_sem or {}).get("nature_sujet") or "auto")
    eff_medium = medium if medium != "auto" else str((eff_sem or {}).get("medium_origine") or "auto")
    if eff_sem is not None:
        rapport["semantique"] = eff_sem

    fve = _get_frontier_engine()
    grounding_info: dict[str, Any] | None = None
    if (
        fve is not None
        and not skip_vlm
        and os.environ.get("AURORA_RECTIFIER_VLM", "1") == "1"
        and os.environ.get("AURORA_FRONTIER_VISION", "1") != "0"
        and (eff_medium != "dessin_2d_plat" or bool(str(prompt or "").strip()))
    ):
        try:
            grounding_info = fve.ground_primary_subject_vlm(input_path, user_prompt=prompt)
        except Exception:
            grounding_info = None
    if grounding_info is not None:
        rapport["grounding"] = grounding_info
        if eff_nature == "auto" and grounding_info.get("ok"):
            eff_nature = "personne_reelle" if grounding_info.get("is_real_human") else "objet"

    has_partial_mask = bool((grounding_info or {}).get("has_partial_mask_or_occlusion", False))

    # 1. DÉTOURAGE INITIAL CONSCIENT DU SUJET (SAM 2.1 + BiRefNet_HR-matting ou repli BiRefNet/ISNet).
    log("[photo_rectifier] detourage intelligent (nature=%s, medium=%s)..." % (eff_nature, eff_medium))
    rgb_init = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    rgba_init, det_info = detourer_sujet_intelligent(
        Image.fromarray(rgb_init),
        nature_sujet=eff_nature,
        medium=eff_medium,
        keep_accessories=keep_accessories,
        prompt=prompt,
        grounding=grounding_info,
        use_frontier_instance=(eff_medium != "dessin_2d_plat" or bool(str(prompt or "").strip())),
    )
    if grounding_info is None and isinstance(det_info.get("grounding"), dict):
        grounding_info = det_info.get("grounding")
        has_partial_mask = bool((grounding_info or {}).get("has_partial_mask_or_occlusion", False))
    rapport["detourage"] = det_info
    arr = np.array(rgba_init)
    if input_existing_alpha is not None and input_existing_alpha.shape == arr[..., 3].shape:
        arr[..., 3] = np.minimum(arr[..., 3], input_existing_alpha)

    # 1b. DIAGNOSTIC QUALITÉ & RESTAURATION ADAPTATIVE DU FLOU / BASSE RÉSOLUTION / BLOCS JPEG / BRUIT
    diag_qualite = diagnostiquer_flou_et_degradation(rgb_init, alpha=arr[..., 3])
    rapport["diagnostic_qualite"] = diag_qualite
    noise_init = fve.measure_sensor_noise(rgb_init) if fve is not None else {"is_noisy": False}
    _init_has_real_blur = bool(
        float(diag_qualite.get("edge_width_p50_px") or 0.0) >= 3.0
        or diag_qualite.get("flou_optique_defocus")
        or diag_qualite.get("flou_mouvement")
        or diag_qualite.get("compression_jpeg_forte")
    )
    is_real_human_subject = bool(
        eff_nature == "personne_reelle"
        or (grounding_info or {}).get("is_real_human")
    )
    if apply_deblur and (
        diag_qualite.get("est_floue")
        or bool(noise_init.get("is_noisy"))
        or int(diag_qualite.get("subject_max_dim_px", 0)) < 850
    ):
        rgb_rest, rest_info = restaurer_nettete_photo(
            rgb_init,
            diag_qualite,
            medium=eff_medium,
            nature_sujet=eff_nature,
            has_partial_mask_or_occlusion=has_partial_mask,
            restore_face=True,
        )
        rapport["restauration_nettete"] = rest_info
        if (rest_info.get("face_restore") or {}).get("applied"):
            is_real_human_subject = True
        if rest_info.get("applique"):
            bgr = cv2.cvtColor(rgb_rest, cv2.COLOR_RGB2BGR)
            log("[photo_rectifier] nettete restauree (%s -> %s, edge %.2f->%.2f px)"
                % (rest_info["taille_avant"], rest_info["taille_apres"],
                   float(rest_info.get("edge_width_avant_px") or 0.0),
                   float(rest_info.get("edge_width_apres_px") or 0.0)))
            rgba_re, det_re = detourer_sujet_intelligent(
                Image.fromarray(rgb_rest),
                nature_sujet=eff_nature,
                medium=eff_medium,
                keep_accessories=keep_accessories,
                prompt=prompt,
                grounding=grounding_info,
                use_frontier_instance=(eff_medium != "dessin_2d_plat" or bool(str(prompt or "").strip())),
            )
            arr_re = np.array(rgba_re)
            if det_re.get("ok"):
                arr = arr_re
                rapport["detourage"] = det_re
            else:
                alpha_rs = cv2.resize(arr[..., 3], (rgb_rest.shape[1], rgb_rest.shape[0]), interpolation=cv2.INTER_LANCZOS4)
                arr = np.dstack([rgb_rest, alpha_rs])
            if input_existing_alpha is not None:
                a_in_rs = cv2.resize(input_existing_alpha, (arr.shape[1], arr.shape[0]), interpolation=cv2.INTER_LANCZOS4)
                arr[..., 3] = np.minimum(arr[..., 3], a_in_rs)
        if not skip_vlm and _init_has_real_blur and not is_real_human_subject:
            _diag_post_sr = rapport["restauration_nettete"].get("diag_apres") or diagnostiquer_flou_et_degradation(arr[..., :3])
            arr, _gd_info = deflouter_generatif_semantique(
                arr,
                _diag_post_sr,
                semantic_info=eff_sem,
                log=log,
                nature_sujet=eff_nature,
                medium=eff_medium,
                keep_accessories=keep_accessories,
            )
            rapport["restauration_nettete"]["generative_deblur"] = _gd_info
            if _gd_info.get("applique"):
                bgr = cv2.cvtColor(arr[..., :3], cv2.COLOR_RGB2BGR)
                rapport["restauration_nettete"]["edge_width_apres_px"] = _gd_info.get("edge_width_apres_px")
                if _gd_info.get("diag_apres"):
                    rapport["restauration_nettete"]["diag_apres"] = _gd_info["diag_apres"]
        elif is_real_human_subject and _init_has_real_blur:
            rapport["restauration_nettete"]["generative_deblur"] = {
                "applique": False,
                "raison": "identite_humaine_protegee_nafnet_gfpgan",
            }
        elif _init_has_real_blur is False:
            rapport["restauration_nettete"]["generative_deblur"] = {
                "applique": False,
                "raison": "photo_initiale_deja_nette",
            }
    else:
        rapport["restauration_nettete"] = {
            "applique": False,
            "nafnet": {"applied": False},
            "face_restore": {"applied": False},
            "generative_deblur": {"applique": False, "raison": "photo_initiale_deja_nette"},
        }

    # Exemplaires du sujet : mesurés sur le détourage, avant toute retouche photométrique.
    rapport["instances"] = mesurer_instances(arr[..., 3]) if rapport["detourage"].get("ok") else None
    if rapport["instances"] and rapport["instances"]["exemplaires"] > 1:
        log("[photo_rectifier] %d exemplaires de la même forme dans l'image (recouvrement %.2f)"
            % (rapport["instances"]["exemplaires"], rapport["instances"]["iou_max"]))

    # 2. MESURE PHOTOMÉTRIQUE SUR LE SUJET DÉTOURÉ UNIQUEMENT (`alpha > 180`).
    avant = mesurer(bgr, mask=arr[..., 3])
    rapport["mesures_sujet"] = {k: round(v, 2) for k, v in avant.items()}
    is_clean_studio_or_stylized = (
        avant["point_blanc"] >= 195.0
        or avant["luma_moyenne"] >= 90.0
        or (input_existing_alpha is not None)
        or eff_medium == "dessin_2d_plat"
    )
    landmarks, face_bbox = None, None
    if not is_clean_studio_or_stylized:
        apercu, _ = corriger_exposition(bgr, avant)
        cv2.imwrite(tmp, apercu)
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from face_restore import detect_face_bbox
            hit = detect_face_bbox(tmp, allow_silhouette=False)
            if hit is not None:
                landmarks = getattr(hit, "landmarks", None)
                face_bbox = getattr(hit, "bbox", None)
        except Exception as exc:  # noqa: BLE001
            log("[photo_rectifier] detection visage indisponible (%s)" % type(exc).__name__)
    rapport["visage_detecte"] = bool(landmarks)

    if not is_clean_studio_or_stylized and landmarks:
        bgr, rapport["reflets"] = eteindre_reflets_lunettes(bgr, landmarks,
                                                            bbox=face_bbox, log=log)
    else:
        rapport["reflets"] = {"applique": False, "raison": "sujet deja bien expose / studio / stylise"}
    if rapport["reflets"].get("applique"):
        log("[photo_rectifier] reflet de lunettes eteint (%d px, zone issue des "
            "reperes du visage)" % rapport["reflets"]["px_reflet"])
    else:
        log("[photo_rectifier] pas de dereflet: %s" % rapport["reflets"].get("raison", ""))

    if not is_clean_studio_or_stylized:
        bgr, rapport["exposition"] = corriger_exposition(bgr, avant)
        if rapport["exposition"].get("applique"):
            log("[photo_rectifier] exposition corrigee (gain x%.2f, mesure sur le "
                "point blanc du sujet — teint preserve)" % rapport["exposition"]["gain"])
        mes_post_exp = mesurer(bgr, mask=arr[..., 3])
        bgr, rapport["ombres"] = rehausser_ombres(bgr, mes_post_exp)
        bgr, rapport["bruit"] = debruiter_chroma(bgr, rapport["exposition"].get("gain", 1.0))
    else:
        rapport["exposition"] = {"gain": 1.0, "applique": False}
        rapport["ombres"] = {"applique": False}
        rapport["bruit"] = {"applique": False}

    rapport["mesures_apres"] = {k: round(v, 2) for k, v in mesurer(bgr, mask=arr[..., 3]).items()}
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    arr = np.array(arr, dtype=np.uint8, copy=True)
    arr[..., :3] = rgb
    used_frontier_matting = bool((rapport.get("detourage") or {}).get("frontier_instance"))
    if not used_frontier_matting:
        arr[..., 3] = _filtrer_composantes_avec_accessoires(arr[..., 3], keep_accessories=keep_accessories)
    else:
        if fve is not None:
            arr[..., :3] = fve.decontaminate_foreground_alpha(arr[..., :3], arr[..., 3])
        arr[..., :3][arr[..., 3] == 0] = 0
    rgba = Image.fromarray(arr)

    # Défrangeage Voronoï limité à la frange semi-transparente (déjà appliqué par Frontier Vision si utilisé)
    if not used_frontier_matting:
        try:
            fg_2d = arr[..., 3] > 128
            if int(fg_2d.sum()) > 1500:
                rgb_tex = arr[..., :3].copy()
                dist_init = cv2.distanceTransform(fg_2d.astype(np.uint8), cv2.DIST_L2, 5)
                valid_interior = fg_2d & (dist_init > 2.5) & (arr[..., 3] >= 240)
                if int(valid_interior.sum()) > 500:
                    _, lbl_vor = cv2.distanceTransformWithLabels(
                        (~valid_interior).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
                    )
                    flat_valid = np.flatnonzero(valid_interior.ravel())
                    lut = np.zeros(lbl_vor.max() + 1, dtype=np.int64)
                    lut[lbl_vor.ravel()[flat_valid]] = flat_valid
                    vor_rgb = rgb_tex.reshape(-1, 3)[lut[lbl_vor.ravel()]].reshape(rgb_tex.shape)
                    rim_fringe = (arr[..., 3] > 0) & (arr[..., 3] < 248) & (dist_init <= 2.5)
                    if eff_medium != "dessin_2d_plat":
                        lum_tex = cv2.cvtColor(rgb_tex, cv2.COLOR_RGB2GRAY).astype(np.float32)
                        lum_vor = cv2.cvtColor(vor_rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
                        dark_bg_speck = (arr[..., 3] > 0) & (dist_init <= 1.8) & (lum_vor >= 70.0) & (lum_tex < 0.50 * lum_vor)
                        rim_fringe = rim_fringe | dark_bg_speck
                    rgb_tex[rim_fringe] = vor_rgb[rim_fringe]
                    rgb_tex[arr[..., 3] == 0] = 0
                    arr[..., :3] = rgb_tex
                    rgba = Image.fromarray(arr)
        except Exception as _g2d_exc:
            log(f"[photo_rectifier] defrangeage Voronoï ignore ({_g2d_exc})")

    # Propagation des métadonnées sémantiques, cadrage et restauration dans meta
    det_meta = rapport.get("detourage") or {}
    g_meta = grounding_info or det_meta.get("grounding") or {}
    rest_meta = rapport.get("restauration_nettete") or {}
    clipped_final = _detect_clipped_edges_mask(arr[..., 3], g_meta.get("clipped_edges"))
    framing_final = str(g_meta.get("framing_type") or ("object" if eff_nature == "objet" else "bust_portrait"))
    rapport["framing_type"] = framing_final
    rapport["clipped_edges"] = clipped_final
    rapport["has_multiple_people"] = bool(g_meta.get("has_multiple_people"))
    rapport["bystanders_excluded"] = bool(det_meta.get("bystanders_excluded"))
    rapport["has_partial_mask_or_occlusion"] = bool(g_meta.get("has_partial_mask_or_occlusion") or has_partial_mask)
    rapport["nafnet"] = rest_meta.get("nafnet") or {"applied": False}
    rapport["face_restore"] = rest_meta.get("face_restore") or {"applied": False}

    # 3D Volumetric Alpha Solidification (loi générale pour cheveux fins / fourrure / dentelle) :
    # Un matte 2D semi-transparent (alpha 0.05..0.72) est idéal en PNG 2D, mais TRELLIS.2 pré-multiplie
    # sur noir et convertit les mèches semi-transparentes en poussière de voxels perforée (effet gruyère).
    # Pour la reconstruction 3D uniquement (jamais pour le cutout 2D), on scelle les micro-trous internes
    # et on resserre la rampe alpha par smoothstep [0.34..0.72] pour des volumes capillaires pleins et lisses.
    try:
        _a_f = arr[..., 3].astype(np.float32) / 255.0
        _semi_frac = float(((_a_f > 0.04) & (_a_f < 0.78)).mean())
        if _semi_frac > 0.005 and os.environ.get("AURORA_3D_SOLIDIFY_ALPHA", "1") != "0":
            _h_s, _w_s = _a_f.shape
            _r_close = max(3, min(11, int(round(min(_h_s, _w_s) * 0.005))))
            _k_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * _r_close + 1, 2 * _r_close + 1))
            _bin_hi = (_a_f >= 0.34).astype(np.uint8)
            _closed = cv2.morphologyEx(_bin_hi, cv2.MORPH_CLOSE, _k_close)
            # Sceller les petits trous internes (< 0.12 % de l'image) dans les masses de cheveux/tissus
            _inv = (1 - _closed).astype(np.uint8)
            _n_h, _lbl_h, _st_h, _ = cv2.connectedComponentsWithStats(_inv, connectivity=8)
            _max_hole = max(32, int(round(_h_s * _w_s * 0.0012)))
            for _hi in range(1, _n_h):
                _x0h, _y0h, _wh, _hh, _ah = _st_h[_hi]
                _touches_edge = (_x0h == 0 or _y0h == 0 or _x0h + _wh >= _w_s or _y0h + _hh >= _h_s)
                if not _touches_edge and _ah <= _max_hole:
                    _closed[_lbl_h == _hi] = 1
            # Rampe smoothstep serrée sur [0.34, 0.72] + combinaison avec le masque fermé adouci (1.2 px)
            _t = np.clip((_a_f - 0.34) / (0.72 - 0.34), 0.0, 1.0)
            _a_tight = _t * _t * (3.0 - 2.0 * _t)
            _closed_soft = cv2.GaussianBlur(_closed.astype(np.float32), (0, 0), sigmaX=1.2)
            _a_3d = np.maximum(_a_tight, _closed_soft * (_a_f >= 0.14).astype(np.float32))
            # Supprimer les confettis isolés (< 0.3 % de la plus grande composante)
            _bin_3d = (_a_3d >= 0.45).astype(np.uint8)
            _nc3, _lc3, _sc3, _ = cv2.connectedComponentsWithStats(_bin_3d, connectivity=8)
            if _nc3 > 2:
                _areas3 = _sc3[1:, cv2.CC_STAT_AREA]
                _keep_thr = max(64, int(round(float(_areas3.max()) * 0.003)))
                _keep_m = np.zeros_like(_bin_3d)
                for _ci3 in range(1, _nc3):
                    if _sc3[_ci3, cv2.CC_STAT_AREA] >= _keep_thr:
                        _keep_m[_lc3 == _ci3] = 1
                _keep_dil = cv2.dilate(_keep_m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
                _a_3d = _a_3d * _keep_dil.astype(np.float32)
            arr[..., 3] = np.clip(np.round(_a_3d * 255.0), 0, 255).astype(np.uint8)
            if fve is not None and hasattr(fve, "decontaminate_foreground_alpha"):
                _rgb_dec, _ = fve.decontaminate_foreground_alpha(arr[..., :3], arr[..., 3])
                arr[..., :3] = _rgb_dec
            rgba = Image.fromarray(arr, mode="RGBA")
            rapport["solidification_alpha_3d"] = {
                "applied": True,
                "semi_frac_before": round(_semi_frac, 4),
                "semi_frac_after": round(float(((arr[..., 3] > 10) & (arr[..., 3] < 200)).mean()), 4),
            }
    except Exception as _sol_exc:  # noqa: BLE001
        rapport["solidification_alpha_3d"] = {"applied": False, "error": repr(_sol_exc)}

    ys, xs = np.where(arr[..., 3] > 10)
    # NE PADDER QUE SI LA SILHOUETTE EN A BESOIN. Ce canevas carre existe
    # pour FERMER une silhouette qui touche les bords (sinon la
    # reconstruction rend une dalle). Applique a un sujet qui remplit deja
    # son cadre — un personnage debout occupe ~96% de la hauteur d'un
    # portrait — il ne ferme rien et AJOUTE du vide sur les cotes: le moteur
    # travaillant a resolution fixe, le sujet ressort alors PLUS PETIT, donc
    # moins detaille (mesure du 28/08: 1024x1408 -> 1645x1645 sans un pixel
    # gagne sur le personnage).
    if len(xs):
        y0, y1, x0, x1 = int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())
        _touche = bool((arr[0, :, 3] > 10).any() or (arr[-1, :, 3] > 10).any()
                       or (arr[:, 0, 3] > 10).any() or (arr[:, -1, 3] > 10).any())
        _rempli = max(y1 - y0, x1 - x0) / max(arr.shape[0], arr.shape[1])
        sujet = rgba.crop((x0, y0, x1 + 1, y1 + 1))
        occupation = float(os.environ.get("AURORA_RECTIFIER_OCCUPATION", "0.82"))
        if not _touche and _rempli >= occupation:
            log("[photo_rectifier] cadre conserve — silhouette deja fermee et "
                "sujet a %.0f%% du cadre (un canevas carre le retrecirait)"
                % (100 * _rempli))
            rapport["cadrage"] = {"inchange": True, "remplissage": round(_rempli, 3)}
            _cadre_ok = True
        else:
            _cadre_ok = False
        cote = int(max(sujet.width, sujet.height) / max(0.1, min(occupation, 0.95)))
        canevas = Image.new("RGBA", (cote, cote), (0, 0, 0, 0))
        canevas.paste(sujet, ((cote - sujet.width) // 2,
                              (cote - sujet.height) // 2))
        rapport["cadrage"] = {
            "occupation_avant": round(float((arr[..., 3] > 10).mean()), 3),
            "bords_touches": {
                "haut": bool((arr[0, :, 3] > 10).any()),
                "bas": bool((arr[-1, :, 3] > 10).any()),
                "gauche": bool((arr[:, 0, 3] > 10).any()),
                "droite": bool((arr[:, -1, 3] > 10).any())},
            "canevas": [cote, cote], "occupation_cible": occupation}
        if not _cadre_ok:
            log("[photo_rectifier] cadre carre %dpx, marge garantie autour du sujet "
                "(silhouette fermee pour la reconstruction)" % cote)
            rgba = canevas

    rgba.save(output_rgba_path)
    if output_white_path:
        os.makedirs(os.path.dirname(os.path.abspath(output_white_path)), exist_ok=True)
        fond = Image.new("RGB", rgba.size, (255, 255, 255))
        fond.paste(rgba, mask=rgba.getchannel("A"))
        fond.save(output_white_path)
    try:
        os.remove(tmp)
    except OSError:
        pass
    try:
        release_rectifier_vram()
    except Exception:
        pass

    log("[photo_rectifier] reference prete: %s" % output_rgba_path)
    return {"ok": True, "rgba": output_rgba_path, "white": output_white_path,
            "size": list(rgba.size), **rapport}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AuroraIA Photo Rectifier")
    parser.add_argument("--input", "-i", required=True)
    parser.add_argument("--output-rgba", "-o", required=True)
    parser.add_argument("--output-white", "-w")
    args = parser.parse_args()
    print(json.dumps(rectify_photo_for_3d(args.input, args.output_rgba,
                                          args.output_white), ensure_ascii=False))
