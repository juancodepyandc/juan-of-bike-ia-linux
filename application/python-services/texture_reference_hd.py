#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Projection haute définition des vues de référence sur la couleur de base d'un GLB.

Le générateur (TRELLIS.2) peint l'atlas depuis un champ de voxels : la texture a 4096 texels de côté, mais le
juge (`juge_3d.texture`, résolution effective) montre que ses octaves les plus fines sont presque vides — une
texture agrandie, pas une texture fine. La vue de référence, elle, porte ce détail. Ce module le reporte sur la
surface, sans rien inventer et sans rien décider par sujet :

1. **Caméra** — celle sous laquelle le juge mesure la fidélité (`juge_3d.fidelite`, caméra libre : azimut,
   élévation, roulis, perspective), ou une caméra donnée pour une vue supplémentaire.
2. **Recalage** — le modèle est rendu dans le cadre de la vue ; une transformation affine (ECC, maximisation de
   la corrélation des luminances) puis un flux optique dense (DIS) amènent chaque pixel de la vue sur le point
   du modèle qui porte le même contenu. Le résidu est rapporté.
3. **Bandes de fréquence** — la vue et le rendu de l'ancienne texture sont décomposés en pyramides de Laplace
   (convolution normalisée par la couverture). Une octave est prise de la vue là où moins de la moitié de la
   puissance de l'ancienne texture est cohérente avec la vue (γ² < ½, −3 dB, définition de la bande passante) :
   un détail inventé par le générateur peut avoir l'énergie de la vue sans en avoir le contenu ; les octaves plus
   grossières restent celles de l'ancienne texture, dont l'éclairage a été retiré par le générateur. La vue
   apporte donc le détail, jamais son ombrage d'ensemble.
4. **Poids par texel** — un texel ne reçoit la vue que si le point est vu (test de profondeur à une empreinte et
   demie de pixel), si la vue y est plus fine que l'ancienne texture (densité de la vue sur la surface,
   ∝ cos θ, comparée à la densité effective de l'atlas ; rampe d'une octave), loin du bord de la silhouette de
   la vue (au-delà du résidu de recalage mesuré) et si le contenu concorde (écart de couleur en basse fréquence
   sous la médiane + 3 écarts robustes, rampe jusqu'à 6). Les matières transmissives sont exclues : la vue y
   montre ce qui est derrière.
5. **Plusieurs vues** — les contributions sont moyennées par leurs poids ; une vue de face et des vues de dos ou
   de côté (générées ou photographiées) se complètent.

Tout ce qui ne peut pas être mesuré le dit (`pannes`) et laisse la texture intacte ; aucune valeur par défaut ne
remplace une mesure manquante.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

SCHEMA = "aurora.texture-reference-hd.v1"

# Cohérence (γ², part de la puissance de l'ancienne texture qui est celle de la vue) sous laquelle une octave de
# l'ancienne texture ne porte pas le contenu de la vue : moitié de la puissance (−3 dB), la définition usuelle
# de la fréquence de coupure d'une bande passante.
DEMI_PUISSANCE = 0.5
# Tolérance du test de profondeur, en empreintes de pixel : une demi-empreinte d'échantillonnage de chaque côté
# (rendu et texel) plus une demi-empreinte pour l'interpolation de la profondeur.
EMPREINTES_PROFONDEUR = 1.5
# Critère usuel des valeurs aberrantes (écarts robustes, 1,4826 × MAD) : concordant jusqu'à 3, rejeté à 6.
SIGMA_CONCORDANCE = (3.0, 6.0)
ROBUSTE = 1.4826
# Demi-pas des azimuts de la LoRA d'angles (8 azimuts, 45°) : une caméra retrouvée au-delà appartient à une autre
# classe d'azimut que la vue demandée.
DEMI_PAS_AZIMUT_DEG = 22.5


@dataclass
class Vue:
    """Une vue à projeter : image RGBA (sRGB, alpha = détourage) et caméra, ou None pour la retrouver."""
    image: np.ndarray
    camera: dict[str, Any] | None = None
    nom: str = "vue"
    rapport: dict[str, Any] = field(default_factory=dict)
    # Témoin : vue dont le contenu n'est pas reporté (écartée par le juge ou par le hasard), mais qui reste la
    # mieux placée pour la surface qu'elle regarde de face — aucune autre vue ne vient y peindre en rasant.
    temoin: bool = False
    # Image d'origine contre laquelle juger la vue quand `image` en est une version agrandie (super-résolution) :
    # le juge mesure l'accord avec ce qui a été vu, pas avec le détail que l'agrandissement a pu inventer.
    juge: np.ndarray | None = None


# ----------------------------------------------------------------------------------------------- outils

def _lire_rgba(source: str | Path | np.ndarray) -> np.ndarray:
    from PIL import Image

    if isinstance(source, np.ndarray):
        im = source
    else:
        Image.MAX_IMAGE_PIXELS = None
        im = np.asarray(Image.open(source).convert("RGBA"))
    if im.ndim == 2:
        im = np.dstack([im, im, im, np.full_like(im, 255)])
    if im.shape[2] == 3:
        im = np.dstack([im, np.full(im.shape[:2], 255, im.dtype)])
    return im.astype(np.uint8)


def _srgb_vers_lineaire(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def _lineaire_vers_srgb(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1.0 / 2.4) - 0.055)


def _luminance(lin: np.ndarray) -> np.ndarray:
    return lin[..., 0] * 0.2126 + lin[..., 1] * 0.7152 + lin[..., 2] * 0.0722


def _lab(lin: np.ndarray) -> np.ndarray:
    from skimage.color import rgb2lab

    return rgb2lab(_lineaire_vers_srgb(lin))


def _pyramide(image: np.ndarray, masque: np.ndarray, niveaux: int) -> list[tuple[np.ndarray, np.ndarray]]:
    """Pyramide gaussienne par convolution normalisée : (moyenne pondérée, poids) à chaque niveau."""
    import cv2

    sortie = []
    im = (image * masque[..., None]).astype(np.float32)
    m = masque.astype(np.float32)
    for _ in range(niveaux):
        sortie.append((im / np.maximum(m, 1e-6)[..., None], m))
        im, m = cv2.pyrDown(im), cv2.pyrDown(m)
    sortie.append((im / np.maximum(m, 1e-6)[..., None], m))
    return sortie


def _monter(image: np.ndarray, forme: tuple[int, int]) -> np.ndarray:
    import cv2

    return cv2.pyrUp(image, dstsize=(forme[1], forme[0]))


def _laplace(image: np.ndarray, masque: np.ndarray, niveaux: int) -> tuple[list[np.ndarray], np.ndarray]:
    """Bandes de Laplace (de la plus fine à la plus grossière) et résidu basse fréquence."""
    g = _pyramide(image, masque, niveaux)
    bandes = []
    for k in range(niveaux):
        fin, _ = g[k]
        gros, _ = g[k + 1]
        bandes.append(fin - _monter(gros, fin.shape[:2]))
    return bandes, g[niveaux][0]


def _reconstruire(bandes: list[np.ndarray], residu: np.ndarray) -> np.ndarray:
    im = residu
    for b in reversed(bandes):
        im = _monter(im, b.shape[:2]) + b
    return im


def _bilineaire(image: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Lecture bilinéaire aux positions (x, y) en pixels (centres entiers), bords recopiés."""
    h, w = image.shape[:2]
    x = np.clip(x, 0.0, w - 1.0)
    y = np.clip(y, 0.0, h - 1.0)
    x0 = np.minimum(np.floor(x).astype(np.int64), w - 2)
    y0 = np.minimum(np.floor(y).astype(np.int64), h - 2)
    fx, fy = x - x0, y - y0
    if image.ndim == 3:
        fx, fy = fx[:, None], fy[:, None]
    return ((1 - fy) * ((1 - fx) * image[y0, x0] + fx * image[y0, x0 + 1])
            + fy * ((1 - fx) * image[y0 + 1, x0] + fx * image[y0 + 1, x0 + 1]))


# ------------------------------------------------------------------------------------- géométrie

def _projeter_points(points: np.ndarray, centre: np.ndarray, rayon: float, axes: tuple[np.ndarray, ...],
                     distance_relative: float | None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(u, v) sur le plan image passant par le centre et profondeur, comme `juge_3d.rendu._projection`."""
    regard, droite, haut = axes
    rel = points - centre
    u, v, p = rel @ droite, rel @ haut, rel @ regard
    if distance_relative is None:
        return u, v, p
    d = float(distance_relative) * rayon
    return u * d / (d + p), v * d / (d + p), p


def _camera_du_juge(modele, image: np.ndarray) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Caméra retrouvée par l'instrument de fidélité du juge (caméra libre)."""
    from juge_3d import fidelite

    t = time.time()
    mesure = fidelite.mesurer(modele, image, camera_libre=True)
    pose = mesure.get("pose") or {}
    resume = {"duree_s": round(time.time() - t, 1), "mesurable": mesure.get("mesurable"),
              "silhouette": (mesure.get("silhouette") or {}).get("recouvrement"),
              "structure": (mesure.get("structure") or {}).get("correlation_gradients")}
    if not pose.get("camera_depuis"):
        return None, resume | {"motif": mesure.get("motif") or "caméra non retrouvée"}
    return {"depuis": pose["camera_depuis"], "verticale": pose.get("verticale", "Y"),
            "roulis_deg": float(pose.get("roulis_deg") or 0.0),
            "distance_relative": pose.get("distance_relative")}, resume


# ------------------------------------------------------------------------------------------- rendu

def _rendre_dans_la_vue(modele, camera: dict[str, Any], forme: tuple[int, int], alpha: np.ndarray
                        ) -> dict[str, Any]:
    """Rend le modèle dans le cadre de l'image de la vue : la boîte de sa silhouette sur celle du détourage
    (échelle uniforme, centres confondus). Rend les tableaux par pixel et l'application (u, v) → pixel."""
    from juge_3d import rendu

    axes = rendu.axes_de_camera(camera["depuis"], camera["verticale"], camera.get("roulis_deg", 0.0))
    centre, rayon = modele.centre(), modele.rayon()
    dist = camera.get("distance_relative")
    servis = modele.servis()
    u, v, p = _projeter_points(modele.sommets, centre, rayon, axes, dist)
    lignes, colonnes = np.nonzero(alpha > 0.5)
    h, w = forme
    eu, ev = np.ptp(u[servis]), np.ptp(v[servis])
    er, ec = np.ptp(lignes) + 1.0, np.ptp(colonnes) + 1.0
    echelle = max(ec, er) / max(eu, ev)
    mu, mv = 0.5 * (u[servis].max() + u[servis].min()), 0.5 * (v[servis].max() + v[servis].min())
    mc, ml = 0.5 * (colonnes.max() + colonnes.min()), 0.5 * (lignes.max() + lignes.min())

    def vers_pixel(uu: np.ndarray, vv: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        return (uu - mu) * echelle + mc, -(vv - mv) * echelle + ml

    x, y = vers_pixel(u, v)
    cote = max(h, w)
    inverse_z = None
    if dist is not None:
        inverse_z = (1.0 / (float(dist) * rayon + p))[modele.faces]
    face_px, l0, l1 = rendu._premiere_surface(x[modele.faces], y[modele.faces], p[modele.faces], cote,
                                              None, inverse_z)
    face_px = face_px.reshape(cote, cote)[:h, :w]
    l0 = l0.reshape(cote, cote)[:h, :w]
    l1 = l1.reshape(cote, cote)[:h, :w]
    couvert = face_px >= 0
    f = face_px[couvert]
    a, b = l0[couvert], l1[couvert]
    coins = modele.faces[f]
    prof = np.full((h, w), np.inf)
    prof[couvert] = a * p[coins[:, 0]] + b * p[coins[:, 1]] + (1 - a - b) * p[coins[:, 2]]
    rgba, connue, _ = rendu.couleur_de_base(modele, f, a, b, None)
    albedo = np.zeros((h, w, 3))
    albedo[couvert] = rgba[:, :3]
    connu = np.zeros((h, w), bool)
    connu[couvert] = connue
    return {"axes": axes, "centre": centre, "rayon": rayon, "distance_relative": dist, "vers_pixel": vers_pixel,
            "echelle": echelle, "couvert": couvert, "connu": connu, "albedo": albedo, "profondeur": prof,
            "taille_pixel": 1.0 / echelle}


def _facteur_de_cadre(modele, camera: dict[str, Any], alpha: np.ndarray, densite_atlas: float) -> int:
    """Plus petite puissance de deux f telle que la vue agrandie f fois échantillonne la surface au moins à la
    densité `densite_atlas` (texels par unité de longueur), bornée à 4 (mémoire du cadre)."""
    from juge_3d import rendu

    axes = rendu.axes_de_camera(camera["depuis"], camera["verticale"], camera.get("roulis_deg", 0.0))
    servis = modele.servis()
    u, v, _ = _projeter_points(modele.sommets[servis], modele.centre(), modele.rayon(), axes,
                               camera.get("distance_relative"))
    lignes, colonnes = np.nonzero(alpha > 0.5)
    echelle = max(np.ptp(colonnes) + 1.0, np.ptp(lignes) + 1.0) / max(np.ptp(u), np.ptp(v))
    f = 1
    while f < 4 and echelle * f < densite_atlas:
        f *= 2
    return f


# --------------------------------------------------------------------------------------- recalage

def _recaler(rendu_vue: dict[str, Any], ref_lin: np.ndarray, alpha: np.ndarray, flou_px: float = 0.0,
             affiner: bool = False) -> dict[str, Any]:
    """Affine (ECC) puis flux dense (DIS) : pour un pixel x du rendu, la vue montre le même contenu en
    W(x + F(x)). Rend les cartes d'échantillonnage dans la vue et les résidus.

    `flou_px` : écart-type du flou gaussien appliqué aux deux images avant le flux. Le recalage ne doit suivre
    que les octaves que l'ancienne texture partage avec la vue : un détail inventé (fourrure, pores) n'a pas de
    correspondant, et le flux s'y accroche au hasard.
    """
    import cv2
    from scipy import ndimage

    h, w = alpha.shape
    couvert = rendu_vue["couvert"] & rendu_vue["connu"]
    gris_m = _lineaire_vers_srgb(_luminance(rendu_vue["albedo"])).astype(np.float32)
    gris_r = _lineaire_vers_srgb(_luminance(ref_lin)).astype(np.float32)
    # Hors de l'objet, chaque image prend sa propre moyenne : le bord de la silhouette reste un contour, mais
    # le fond ne tire pas le recalage.
    gris_m[~couvert] = float(gris_m[couvert].mean())
    fond_r = alpha <= 0.5
    gris_r[fond_r] = float(gris_r[~fond_r].mean())
    W = np.eye(2, 3, dtype=np.float32)
    rapport: dict[str, Any] = {}
    try:
        critere = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6)
        cc, W = cv2.findTransformECC(gris_m, gris_r, W, cv2.MOTION_AFFINE, critere,
                                     couvert.astype(np.uint8), 5)
        rapport["ecc"] = {"correlation": round(float(cc), 5), "affine": np.round(W, 5).tolist()}
    except cv2.error as erreur:
        rapport["ecc"] = {"panne": str(erreur)[:200]}
        W = np.eye(2, 3, dtype=np.float32)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)

    def correlation(a: np.ndarray, b: np.ndarray) -> float:
        if flou_px > 0:
            a, b = ndimage.gaussian_filter(a, flou_px), ndimage.gaussian_filter(b, flou_px)
        ga = np.hypot(*np.gradient(a))[couvert]
        gb = np.hypot(*np.gradient(b))[couvert]
        return float(np.corrcoef(ga, gb)[0, 1])

    c_cadre = correlation(gris_m, gris_r)
    ax = W[0, 0] * xx + W[0, 1] * yy + W[0, 2]
    ay = W[1, 0] * xx + W[1, 1] * yy + W[1, 2]
    ref_aff = cv2.remap(gris_r, ax, ay, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    c_ecc = correlation(gris_m, ref_aff)
    # Un étage de recalage n'est gardé que s'il accroît l'accord de structure sur l'étage retenu avant lui. Le
    # 06/12/2026, l'ECC d'une vue de côté générée a convergé vers une compression horizontale de moitié (accord
    # 0,149 → 0,046) ; le flux, comparé à cette seule affine, a été gardé et la vue a peint à 80 px de son contenu.
    rapport["ecc_garde"] = bool(c_ecc > c_cadre)
    if not rapport["ecc_garde"]:
        W = np.eye(2, 3, dtype=np.float32)
        ax, ay, ref_aff = xx.copy(), yy.copy(), gris_r.copy()
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    # Le flux est calculé sur des images réduites d'autant que le flou demandé (le détail plus fin que les
    # octaves partagées disparaît, la structure partagée reste nette en pixels), puis ramené à pleine taille.
    pas = max(1, int(round(flou_px)))
    rapport["reduction_du_flux"] = pas
    h_r, w_r = max(16, h // pas), max(16, w // pas)
    fm = cv2.resize(gris_m, (w_r, h_r), interpolation=cv2.INTER_AREA)
    fr = cv2.resize(ref_aff, (w_r, h_r), interpolation=cv2.INTER_AREA)
    a8 = np.clip(fm * 255, 0, 255).astype(np.uint8)
    b8 = np.clip(fr * 255, 0, 255).astype(np.uint8)
    flux_r = dis.calc(a8, b8, None)
    flux = cv2.resize(flux_r, (w, h), interpolation=cv2.INTER_LINEAR) * np.array([w / w_r, h / h_r], np.float32)
    # Affinage en cascade (pas ÷ 2 jusqu'à pas ÷ 4), ÉTEINT par défaut (`affiner`) : flux résiduel sur images
    # réduites au pas courant, gardé pixel par pixel là où il accroît la corrélation locale des images floutées
    # à ce pas. Mesures du juge le 05/12 sur l'exploratrice polaire (fidelite.structure) : sans affinage 0,763 ;
    # cascade 0,669 ; pleine résolution 0,627. L'affinage recale mieux le visage à l'œil mais suit le détail
    # inventé ailleurs et ramène la vue vers l'ancienne texture.
    gy, gx = np.mgrid[0:h, 0:w].astype(np.float32)
    parts = []
    niveau = pas // 2
    while affiner and niveau >= max(1, pas // 4):
        pre = cv2.remap(ref_aff, gx + flux[..., 0], gy + flux[..., 1], cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_REPLICATE)
        hn, wn = max(16, h // niveau), max(16, w // niveau)
        am = np.clip(cv2.resize(gris_m, (wn, hn), interpolation=cv2.INTER_AREA) * 255, 0, 255).astype(np.uint8)
        bm_ = np.clip(cv2.resize(pre, (wn, hn), interpolation=cv2.INTER_AREA) * 255, 0, 255).astype(np.uint8)
        r_n = dis.calc(am, bm_, None)
        residu = cv2.resize(r_n, (w, h), interpolation=cv2.INTER_LINEAR) * np.array([w / wn, h / hn], np.float32)
        rx, ry = gx + residu[..., 0], gy + residu[..., 1]
        f_en_r = np.stack([cv2.remap(np.ascontiguousarray(flux[..., i]), rx, ry, cv2.INTER_LINEAR,
                                     borderMode=cv2.BORDER_REPLICATE) for i in range(2)], axis=2)
        candidat = residu + f_en_r
        floue = ndimage.gaussian_filter(gris_m, float(niveau))

        def ncc(f: np.ndarray) -> np.ndarray:
            b = ndimage.gaussian_filter(cv2.remap(ref_aff, gx + f[..., 0], gy + f[..., 1], cv2.INTER_LINEAR,
                                                  borderMode=cv2.BORDER_REPLICATE), float(niveau))
            fen = float(pas)
            ma, mb = ndimage.gaussian_filter(floue, fen), ndimage.gaussian_filter(b, fen)
            cab = ndimage.gaussian_filter(floue * b, fen) - ma * mb
            va = ndimage.gaussian_filter(floue * floue, fen) - ma * ma
            vb = ndimage.gaussian_filter(b * b, fen) - mb * mb
            return cab / np.sqrt(np.maximum(va * vb, 1e-12))

        mieux = ndimage.gaussian_filter((ncc(candidat) > ncc(flux)).astype(np.float32), float(pas))
        flux = flux + mieux[..., None] * (candidat - flux)
        parts.append({"pas": niveau, "part_gardee": round(float((mieux[couvert] > 0.5).mean()), 4)})
        niveau //= 2
    rapport["cascade"] = parts
    norme = np.linalg.norm(flux, axis=2)[couvert]
    rapport["flux_px"] = {"mediane": round(float(np.median(norme)), 3),
                          "p95": round(float(np.percentile(norme, 95)), 3)}
    px, py = xx + flux[..., 0], yy + flux[..., 1]
    sx = W[0, 0] * px + W[0, 1] * py + W[0, 2]
    sy = W[1, 0] * px + W[1, 1] * py + W[1, 2]
    aligne = cv2.remap(gris_r, sx, sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    c_aff = c_ecc if rapport["ecc_garde"] else c_cadre
    c_flux = correlation(gris_m, aligne)
    rapport["correlation_gradients"] = {"cadre": round(c_cadre, 4), "affine": round(c_ecc, 4),
                                        "affine_et_flux": round(c_flux, 4), "mesuree_apres_flou_px": float(flou_px)}
    # Un flux qui n'améliore pas l'accord de la structure partagée n'est pas gardé.
    rapport["flux_garde"] = bool(c_flux > c_aff)
    rapport["correlation_retenue"] = round(max(c_flux, c_aff), 4)
    # Accord dû au hasard : le flux dense s'ajuste à n'importe quel contenu (0,09 à 0,13 entre motifs
    # indépendants, mesuré le 06/12/2026), on juge donc l'étage à peu de degrés de liberté (cadre ou affine). Sous
    # l'hypothèse nulle, r suit à peu près N(0, 1/√(N−3)) (Fisher) avec N le nombre d'éléments indépendants :
    # surface couverte / resel, resel = FWHM² = (2,355 σ)² du flou de mesure (Worsley). Seuil : 3 écarts-types.
    sigma = max(float(flou_px), 1.0)
    n_eff = float(couvert.sum()) / ((2.0 * np.sqrt(2.0 * np.log(2.0)) * sigma) ** 2)
    rapport["accord_du_hasard"] = {"elements_independants": round(n_eff, 1),
                                   "seuil_3_sigma": round(3.0 / np.sqrt(max(n_eff - 3.0, 1.0)), 4),
                                   "accord_sans_flux": round(c_aff, 4)}
    rapport["structure_partagee"] = bool(c_aff > rapport["accord_du_hasard"]["seuil_3_sigma"])
    if not rapport["flux_garde"]:
        sx, sy = ax, ay
        rapport["flux_px"] = {"mediane": 0.0, "p95": 0.0, "ecarte": rapport["flux_px"]}
    return {"sx": sx, "sy": sy, "rapport": rapport}


# ------------------------------------------------------------------------------------- composition

def _composer(rendu_vue: dict[str, Any], ref_lin: np.ndarray, alpha: np.ndarray, recalage: dict[str, Any],
              longueur_max_px: float | None = None) -> dict[str, Any]:
    """Image composée dans le cadre du rendu : basses octaves de l'ancienne texture, octaves fines de la vue là
    où l'ancienne texture est vide. Rend aussi le poids de concordance et de bord par pixel.

    `longueur_max_px` : plus courte longueur d'onde que l'ancienne texture résout réellement, dans le cadre de la
    vue. Au-dessus, l'ancienne texture porte déjà le contenu ; une incohérence y vient du recalage ou de
    l'éclairage de la photographie, pas d'un détail inventé, et la vue n'y est pas reportée."""
    import cv2
    from scipy import ndimage

    couvert = rendu_vue["couvert"] & rendu_vue["connu"]
    sx, sy = recalage["sx"], recalage["sy"]
    vue = cv2.remap(ref_lin.astype(np.float32), sx, sy, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    vue = np.clip(vue, 0.0, 1.0)
    alpha_al = cv2.remap(alpha.astype(np.float32), sx, sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                         borderValue=0.0)
    dans_vue = couvert & (alpha_al > 0.5)
    niveaux = int(max(1, np.floor(np.log2(max(2, min(alpha.shape) // 8)))))
    bandes_m, residu_m = _laplace(rendu_vue["albedo"], dans_vue, niveaux)
    bandes_r, _ = _laplace(vue, dans_vue, niveaux)
    octaves = []
    prendre = []
    m_niv = dans_vue.astype(np.float32)
    for k in range(niveaux):
        sel = m_niv > 0.999
        bm, br = bandes_m[k][sel], bandes_r[k][sel]
        e_m = float(np.mean(bm ** 2)) if len(bm) else 0.0
        e_r = float(np.mean(br ** 2)) if len(br) else 0.0
        # Cohérence de l'octave : part de l'énergie de l'ancienne texture qui est celle de la vue (γ²). Une
        # texture inventée peut avoir l'énergie de la vue sans en avoir le contenu.
        coh = float(np.sum(bm * br) ** 2 / max(np.sum(bm ** 2) * np.sum(br ** 2), 1e-300)) if len(bm) else None
        octaves.append({"longueur_d_onde_px": 2 ** (k + 1), "energie_ancienne": e_m, "energie_vue": e_r,
                        "rapport_energie": None if e_r <= 0 else round(e_m / e_r, 4),
                        "coherence": None if coh is None else round(coh, 4)})
        resolue = longueur_max_px is not None and 2 ** (k + 1) > longueur_max_px
        octaves[-1]["resolue_par_l_ancienne_texture"] = bool(resolue)
        prendre.append(coh is not None and e_r > 0 and coh < DEMI_PUISSANCE and not resolue)
        m_niv = cv2.pyrDown(m_niv)
    # Une octave n'est prise que si toutes les plus fines le sont : la coupure est une fréquence, pas un tri.
    coupure = 0
    while coupure < niveaux and prendre[coupure]:
        coupure += 1
    bandes_choisies = None  # rempli après le calcul du masque de concordance (spline multirésolution)
    # Concordance : écart de couleur entre ancienne texture et vue dans la bande basse (au-dessus de la coupure).
    sigma = 2.0 ** max(coupure, 1)
    bas_m = ndimage.gaussian_filter(rendu_vue["albedo"] * dans_vue[..., None], (sigma, sigma, 0))
    bas_r = ndimage.gaussian_filter(vue * dans_vue[..., None], (sigma, sigma, 0))
    nrm = ndimage.gaussian_filter(dans_vue.astype(np.float64), sigma)
    bas_m /= np.maximum(nrm, 1e-6)[..., None]
    bas_r /= np.maximum(nrm, 1e-6)[..., None]
    de = np.linalg.norm(_lab(bas_m) - _lab(bas_r), axis=2)
    med = float(np.median(de[dans_vue]))
    mad = ROBUSTE * float(np.median(np.abs(de[dans_vue] - med))) or 1e-6
    lo, hi = med + SIGMA_CONCORDANCE[0] * mad, med + SIGMA_CONCORDANCE[1] * mad
    w_conc = np.clip((hi - de) / (hi - lo), 0.0, 1.0)
    # Cohérence locale dans la première bande gardée de l'ancienne texture (longueurs d'onde 2^(c+1) à 2^(c+2)) :
    # là où l'ancienne texture et la vue ne portent pas la même structure, le recalage a échoué ou la forme
    # diffère, et le détail de la vue y ferait une image double. γ² ≥ ½ (−3 dB) : concordant ; ≤ ¼ (−6 dB) : rejeté.
    lum_m = _luminance(rendu_vue["albedo"]) * dans_vue
    lum_r = _luminance(vue) * dans_vue
    s1, s2 = 2.0 ** max(coupure - 1, 0), 2.0 ** (coupure + 1)
    bm = ndimage.gaussian_filter(lum_m, s1) - ndimage.gaussian_filter(lum_m, s2)
    br = ndimage.gaussian_filter(lum_r, s1) - ndimage.gaussian_filter(lum_r, s2)
    fen = 2.0 ** (coupure + 1)
    num = ndimage.gaussian_filter(bm * br, fen)
    den = ndimage.gaussian_filter(bm * bm, fen) * ndimage.gaussian_filter(br * br, fen)
    gamma2 = np.where(num > 0, num * num / np.maximum(den, 1e-300), 0.0)
    w_coh = np.clip((gamma2 - 0.25) / 0.25, 0.0, 1.0)
    w_conc = w_conc * w_coh
    # Bord : le détourage mélange l'objet et le fond, et le recalage y est le moins sûr.
    residu_bord = float(recalage["rapport"]["flux_px"]["p95"]) + 1.0
    dist_bord = ndimage.distance_transform_edt(alpha_al > 0.5)
    w_bord = np.clip((dist_bord - 1.0) / residu_bord, 0.0, 1.0)
    # Spline multirésolution (Burt et Adelson, 1983) : le masque « la vue est sûre ici » est binaire, et chaque
    # octave est mélangée avec ce masque lissé à sa propre échelle (pyramide gaussienne du masque). Un mélange
    # partiel de deux détails non corrélés fait une image double ; ici la transition d'une octave fine est
    # franche, celle d'une octave grossière douce, et aucune couture n'apparaît.
    sur = ((w_conc * w_bord) >= 0.5) & dans_vue
    masque = sur.astype(np.float32)
    bandes, bandes_bas = [], []
    for k in range(niveaux):
        if k < coupure:
            g = masque[..., None]
            bandes.append(g * bandes_r[k] + (1.0 - g) * bandes_m[k])
            bandes_bas.append((1.0 - g) * bandes_m[k])
        else:
            bandes.append(bandes_m[k])
            bandes_bas.append(bandes_m[k])
        masque = cv2.pyrDown(masque)
    compose = np.clip(_reconstruire(bandes, residu_m), 0.0, 1.0)
    bas = _reconstruire(bandes_bas, residu_m)
    return {"compose": compose, "bas": bas.astype(np.float32), "haut": (compose - bas).astype(np.float32),
            "poids_pixel": dans_vue.astype(np.float32),
            "dans_vue": dans_vue,
            "rapport": {"octaves": octaves, "octaves_prises": coupure, "niveaux": niveaux,
                        "longueur_max_px": None if longueur_max_px is None else round(float(longueur_max_px), 3),
                        "part_sure": round(float(sur[dans_vue].mean()), 4),
                        "concordance_delta_e": {"mediane": round(med, 3), "ecart_robuste": round(mad, 3)},
                        "part_concordante": round(float((w_conc[dans_vue] > 0.5).mean()), 4),
                        "coherence_locale_mediane": round(float(np.median(gamma2[dans_vue])), 4),
                        "residu_bord_px": round(residu_bord, 3)}}


# --------------------------------------------------------------------------------------- atlas

def _texels(modele, cle_image: int) -> dict[str, Any] | None:
    """Texels de l'image `cle_image` couverts par une face : face, barycentriques, point 3D, normale."""
    from juge_3d import rendu

    img = modele.images[cle_image]
    h, w = img.shape[:2]
    mats = [i for i, m in enumerate(modele.materiaux) if m.image == cle_image]
    faces_ok = np.flatnonzero(np.isin(modele.materiau_piece[modele.piece], mats))
    if not len(faces_ok):
        return None
    tf = [modele.materiaux[i].transformation for i in mats]
    if any(t is not None for t in tf):
        raise ValueError("KHR_texture_transform sur la couleur de base : non pris en charge")
    faces = modele.faces[faces_ok]
    uv = modele.uv
    x = uv[:, 0] * w - 0.5
    y = uv[:, 1] * h - 0.5
    cote = max(w, h)
    face_px, l0, l1 = rendu._premiere_surface(x[faces], y[faces], np.zeros((len(faces), 3)), cote)
    face_px = face_px.reshape(cote, cote)[:h, :w].reshape(-1)
    l0 = l0.reshape(cote, cote)[:h, :w].reshape(-1)
    l1 = l1.reshape(cote, cote)[:h, :w].reshape(-1)
    texel = np.flatnonzero(face_px >= 0)
    f = faces_ok[face_px[texel]]
    a, b = l0[texel], l1[texel]
    c = 1.0 - a - b
    coins = modele.faces[f]
    s = modele.sommets
    point = a[:, None] * s[coins[:, 0]] + b[:, None] * s[coins[:, 1]] + c[:, None] * s[coins[:, 2]]
    n = np.cross(s[coins[:, 1]] - s[coins[:, 0]], s[coins[:, 2]] - s[coins[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
    # Densité de texels de chaque face (texels par unité de longueur) : √(aire UV en texels / aire 3D).
    t = np.stack([uv[coins[:, 0]], uv[coins[:, 1]], uv[coins[:, 2]]], axis=1) * np.array([w, h])
    e1, e2 = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    aire_uv = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
    aire_3d = 0.5 * np.linalg.norm(np.cross(s[coins[:, 1]] - s[coins[:, 0]], s[coins[:, 2]] - s[coins[:, 0]]), axis=1)
    densite = np.sqrt(aire_uv / np.maximum(aire_3d, 1e-300))
    return {"texel": texel, "face": f, "point": point, "normale": n, "densite": densite, "forme": (h, w)}


def _densite_effective(modele, cle_image: int) -> tuple[float | None, dict[str, Any]]:
    """Facteur entre la densité nominale de l'atlas et sa résolution réelle : 2^(octave médiane − 1), lu par
    l'instrument de texture du juge sur l'image elle-même (décomposition de Haar dans les îlots)."""
    from juge_3d import texture as tex

    img = modele.images[cle_image]
    lin = _srgb_vers_lineaire(img[..., :3] / 255.0)
    lab = _lab(lin)
    mats = [i for i, m in enumerate(modele.materiaux) if m.image == cle_image]
    faces_ok = np.isin(modele.materiau_piece[modele.piece], mats)
    h, w = img.shape[:2]
    from juge_3d import rendu

    uv = modele.uv
    x, y = uv[:, 0] * w - 0.5, uv[:, 1] * h - 0.5
    f = modele.faces[faces_ok]
    cote = max(w, h)
    face_px, _, _ = rendu._premiere_surface(x[f], y[f], np.zeros((len(f), 3)), cote)
    utilise = (face_px.reshape(cote, cote)[:h, :w] >= 0)
    oct_ = tex._octaves(lab, utilise)
    lo = oct_.get("longueur_d_onde_mediane_texels")
    if not lo:
        return None, oct_
    return float(lo) / 2.0, oct_


def _image_du_glb(gltf: dict[str, Any], binaire: bytes, source: int) -> np.ndarray | None:
    from PIL import Image

    im = gltf["images"][source]
    bv = im.get("bufferView")
    if bv is None:
        return None
    v = gltf["bufferViews"][bv]
    debut = int(v.get("byteOffset", 0))
    return np.asarray(Image.open(io.BytesIO(binaire[debut:debut + int(v["byteLength"])])))


def _part_diffuse(gltf: dict[str, Any], binaire: bytes, modele, cle: int, tx: dict[str, Any],
                  mat_face: np.ndarray) -> np.ndarray:
    """Part de ce que la photographie montre de chaque texel qui est sa couleur de base, d'après le modèle de
    matière glTF 2.0 : un métal n'a pas de réflexion diffuse (la photographie y montre le reflet de son
    environnement, `metallic` = 1), et une matière en mélange alpha laisse voir ce qui est derrière elle dans la
    proportion 1 − alpha. Les deux facteurs sont ceux du fichier, texture comprise."""
    h, w = tx["forme"]
    iy, ix = np.divmod(tx["texel"], w)
    u, v = (ix + 0.5) / w, (iy + 0.5) / h
    part = np.ones(len(tx["texel"]))
    materiaux = gltf.get("materials", [])
    for i_mat in np.unique(mat_face):
        if i_mat < 0 or i_mat >= len(materiaux):
            continue
        sel = mat_face == i_mat
        m = materiaux[int(i_mat)]
        pbr = m.get("pbrMetallicRoughness", {})
        metal = np.full(int(sel.sum()), float(pbr.get("metallicFactor", 1.0)))
        t_mr = pbr.get("metallicRoughnessTexture")
        if t_mr is not None and metal.max() > 0:
            src = gltf["textures"][t_mr["index"]].get("source")
            img = None if src is None else _image_du_glb(gltf, binaire, src)
            if img is not None and img.ndim == 3 and img.shape[2] >= 3:
                hh, ww = img.shape[:2]
                xs = np.clip((u[sel] * ww).astype(np.int64), 0, ww - 1)
                ys = np.clip((v[sel] * hh).astype(np.int64), 0, hh - 1)
                metal = metal * img[ys, xs, 2] / 255.0  # canal bleu : metallic (glTF 2.0, §3.9.2)
        p = 1.0 - np.clip(metal, 0.0, 1.0)
        if m.get("alphaMode", "OPAQUE") == "BLEND":
            alpha = float(pbr.get("baseColorFactor", [1, 1, 1, 1])[3])
            img = modele.images[cle]
            p = p * alpha * img.reshape(-1, img.shape[-1])[tx["texel"][sel], 3] / 255.0
        part[sel] = p
    return part


# ------------------------------------------------------------------------------------------- entrée

def projeter(entree: str | Path, vues: list[Vue], sortie: str | Path) -> dict[str, Any]:
    """Projette les vues sur la couleur de base de `entree` et écrit `sortie`. Rend le rapport."""
    import cv2
    from juge_3d import rendu
    from monde import glb_lecture
    from normales_cuites import ecrire_glb

    t0 = time.time()
    rapport: dict[str, Any] = {"schema": SCHEMA, "entree": str(entree), "sortie": str(sortie), "vues": [],
                               "images": [], "pannes": []}
    modele = rendu.charger(entree)
    gltf, binaire = glb_lecture.lire(entree)
    transmissives = set()
    for i, m in enumerate(gltf.get("materials", [])):
        tr = (m.get("extensions") or {}).get("KHR_materials_transmission") or {}
        if float(tr.get("transmissionFactor", 0.0)) > 0.0 or tr.get("transmissionTexture") is not None:
            transmissives.add(i)
    cles = sorted({m.image for m in modele.materiaux if m.image is not None})
    if not cles:
        rapport["pannes"].append("aucune couleur de base texturée : rien à projeter")
        return rapport

    densite_atlas, densite_resolue = [], []
    effectifs: dict[int, tuple[float | None, dict[str, Any]]] = {}
    for cle in cles:
        tx = _texels(modele, cle)
        if tx is not None:
            densite_atlas.append(tx["densite"])
            effectifs[cle] = _densite_effective(modele, cle)
            if effectifs[cle][0]:
                densite_resolue.append(tx["densite"] / effectifs[cle][0])
    densite_atlas = float(np.percentile(np.concatenate(densite_atlas), 95)) if densite_atlas else 0.0
    # Plus courte longueur d'onde réellement résolue par l'ancienne texture, en unités du modèle : deux périodes
    # de son échantillonnage effectif (Nyquist), à sa densité résolue médiane.
    longueur_resolue = (2.0 / float(np.median(np.concatenate(densite_resolue)))) if densite_resolue else None
    rapport["longueur_d_onde_resolue_par_l_atlas"] = longueur_resolue

    # 1. Chaque vue : caméra, rendu, recalage, composition.
    preparees, temoins = [], []
    for vue in vues:
        image = _lire_rgba(vue.image)
        r_cam: dict[str, Any] = {}
        if vue.camera is None:
            vue.camera, r_cam = _camera_du_juge(modele, image)
        elif vue.camera.get("chercher"):
            # Direction donnée (azimut de la vue générée) : la caméra du juge, perspective et élévation comprises,
            # la remplace si elle reste dans la même classe d'azimut, à moins d'un demi-pas de la LoRA d'angles.
            trouvee, r_cam = _camera_du_juge(modele, image)
            donnee = {k: v for k, v in vue.camera.items() if k != "chercher"}
            if trouvee is not None:
                a, b = np.asarray(trouvee["depuis"], float), np.asarray(donnee["depuis"], float)
                ecart = float(np.degrees(np.arccos(np.clip(a @ b / np.linalg.norm(a) / np.linalg.norm(b), -1, 1))))
                r_cam["ecart_a_la_direction_donnee_deg"] = round(ecart, 2)
                r_cam["retenue"] = "juge" if ecart <= DEMI_PAS_AZIMUT_DEG else "donnee"
                vue.camera = trouvee if ecart <= DEMI_PAS_AZIMUT_DEG else donnee
            else:
                vue.camera = donnee
        if vue.camera is None:
            rapport["vues"].append({"nom": vue.nom, "camera_du_juge": r_cam, "panne": "caméra introuvable"})
            continue
        alpha = image[..., 3] / 255.0
        ref_lin = _srgb_vers_lineaire(image[..., :3] / 255.0)
        # Le cadre de travail doit échantillonner la surface au moins aussi finement que l'atlas (95e centile de
        # sa densité) : sinon la lecture bilinéaire du cadre par chaque texel lisse l'octave la plus fine. La vue
        # est agrandie d'un facteur puissance de deux (Lanczos ; une super-résolution apprise peut la remplacer).
        f = _facteur_de_cadre(modele, vue.camera, alpha, densite_atlas)
        if f > 1:
            import cv2

            h0, w0 = alpha.shape
            ref_lin = np.clip(cv2.resize(ref_lin.astype(np.float32), (w0 * f, h0 * f),
                                         interpolation=cv2.INTER_LANCZOS4), 0.0, 1.0)
            alpha = np.clip(cv2.resize(alpha.astype(np.float32), (w0 * f, h0 * f),
                                       interpolation=cv2.INTER_LINEAR), 0.0, 1.0)
        r: dict[str, Any] = {"nom": vue.nom, "taille": list(image.shape[:2]), "surechantillonnage": f}
        camera = vue.camera
        if r_cam:
            r["camera_du_juge"] = r_cam
        r["camera"] = camera
        rv = _rendre_dans_la_vue(modele, camera, alpha.shape, alpha)
        if vue.temoin:
            r["role"] = "temoin"
            rapport["vues"].append(r)
            temoins.append(rv)
            continue
        lmax = None if longueur_resolue is None else longueur_resolue * float(rv["echelle"])
        rc = _recaler(rv, ref_lin, alpha)
        cp = _composer(rv, ref_lin, alpha, rc, lmax)
        # Second recalage, sur les seules octaves que l'ancienne texture partage avec la vue.
        c = cp["rapport"]["octaves_prises"]
        if c > 0:
            rc = _recaler(rv, ref_lin, alpha, 2.0 ** (c - 1))
            cp = _composer(rv, ref_lin, alpha, rc, lmax)
        r["recalage"] = rc["rapport"]
        r["composition"] = cp["rapport"]
        r["densite_vue_px_par_unite"] = round(float(rv["echelle"]), 3)
        rapport["vues"].append(r)
        if not rc["rapport"]["structure_partagee"]:
            # Aucune structure partagée au-delà du hasard : la vue montre un autre contenu que le modèle à cet
            # endroit — un dos généré qui invente d'autres motifs que ceux du modèle (−0,09 le 06/12/2026). Ses
            # octaves fines seraient un détail sans rapport avec la surface.
            r["panne"] = "aucune structure partagée avec le modèle après recalage : vue écartée"
            temoins.append(rv)
            continue
        if cp["rapport"]["octaves_prises"] == 0:
            r["panne"] = "aucune octave de la vue n'est plus riche que l'ancienne texture : rien à reporter"
            continue
        preparees.append((rv, cp, r))
    if not preparees:
        rapport["pannes"].append("aucune vue utilisable")
        return rapport

    # 2. Chaque image de couleur de base : texels, poids, mélange.
    vues_gltf: dict[int, bytes] = {}
    for cle in cles:
        tx = _texels(modele, cle)
        if tx is None:
            continue
        facteur_eff, oct_ = effectifs[cle]
        img = modele.images[cle].copy()
        h, w = tx["forme"]
        mat_face = modele.materiau_piece[modele.piece[tx["face"]]]
        exclu = np.isin(mat_face, list(transmissives)) if transmissives else np.zeros(len(mat_face), bool)
        facteurs = np.array([m.facteur[:3] for m in modele.materiaux])[np.maximum(mat_face, 0)]
        diffus = _part_diffuse(gltf, binaire, modele, cle, tx, mat_face)
        ancien = _srgb_vers_lineaire(img.reshape(-1, 4)[tx["texel"], :3] / 255.0)
        somme = np.zeros((len(tx["texel"]), 3))
        somme_bas = np.zeros((len(tx["texel"]), 3))
        poids = np.zeros(len(tx["texel"]))
        ri: dict[str, Any] = {"image": int(cle), "taille": [w, h], "texels_couverts": int(len(tx["texel"])),
                              "facteur_de_resolution_effective": facteur_eff,
                              "octaves_de_l_atlas": oct_.get("octaves"), "par_vue": []}
        def regard(rv: dict[str, Any]) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
            """Position dans la vue, cosinus d'incidence et visibilité (profondeur) de chaque texel."""
            u, v, p = _projeter_points(tx["point"], rv["centre"], rv["rayon"], rv["axes"], rv["distance_relative"])
            x, y = rv["vers_pixel"](u, v)
            hh, ww = rv["couvert"].shape
            dedans = (x >= 0) & (x <= ww - 1) & (y >= 0) & (y <= hh - 1)
            xi = np.clip(np.rint(x).astype(np.int64), 0, ww - 1)
            yi = np.clip(np.rint(y).astype(np.int64), 0, hh - 1)
            regard_ = rv["axes"][0]
            if rv["distance_relative"] is None:
                vers_cam = np.broadcast_to(-regard_, tx["normale"].shape)
            else:
                oeil = rv["centre"] - float(rv["distance_relative"]) * rv["rayon"] * regard_
                vers_cam = oeil - tx["point"]
                vers_cam = vers_cam / np.maximum(np.linalg.norm(vers_cam, axis=1, keepdims=True), 1e-300)
            cos = np.einsum("ij,ij->i", tx["normale"], vers_cam)
            tol = EMPREINTES_PROFONDEUR * rv["taille_pixel"] / np.maximum(np.abs(cos), 1e-3)
            zbuf = rv["profondeur"][yi, xi]
            return x, y, cos, dedans & (cos > 0) & (p <= zbuf + tol) & ~exclu

        # Angle d'incidence de chaque témoin : un texel que regarde de plus face une vue témoin n'est pas repeint
        # par une vue qui le voit en rasant. Rampe sur un demi-pas d'azimut (les vues générées sont espacées de
        # 45°) : poids ½ à angles égaux, 0 quand le témoin est mieux placé d'un demi-pas, 1 quand il l'est moins.
        angles_temoins = []
        for rt in temoins:
            _, _, cos_t, vu_t = regard(rt)
            angles_temoins.append((np.degrees(np.arccos(np.clip(cos_t, -1.0, 1.0))), vu_t))
        for rv, cp, r in preparees:
            x, y, cos, vu = regard(rv)
            w_temoins = np.ones_like(cos)
            if angles_temoins:
                theta = np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))
                for theta_t, vu_t in angles_temoins:
                    w_temoins *= np.where(vu_t, np.clip((theta_t - theta) / DEMI_PAS_AZIMUT_DEG + 0.5, 0.0, 1.0),
                                          1.0)
            # Densité de la vue sur la surface (pixels par unité de longueur) ∝ cos θ ; densité effective de
            # l'atlas = densité nominale / facteur de résolution effective. La vue l'emporte d'une octave au plus.
            rho_vue = float(rv["echelle"]) * np.clip(cos, 0.0, 1.0)
            if facteur_eff is None:
                w_res = np.zeros_like(cos)
            else:
                rho_atlas = tx["densite"] / facteur_eff
                w_res = np.clip(rho_vue / np.maximum(rho_atlas, 1e-12) - 1.0, 0.0, 1.0)
            w_pix = _bilineaire(cp["poids_pixel"], x, y)
            wt = np.where(vu, w_res * w_pix * diffus * w_temoins, 0.0)
            haut = _bilineaire(cp["haut"], x, y) / np.maximum(facteurs, 1e-6)
            bas = _bilineaire(cp["bas"], x, y) / np.maximum(facteurs, 1e-6)
            somme += wt[:, None] * haut
            somme_bas += wt[:, None] * bas
            poids += wt
            ri["par_vue"].append({"vue": r["nom"], "texels_vus": int(vu.sum()),
                                  "texels_repeints": int((wt > 0).sum()),
                                  "texels_laisses_aux_temoins": int((vu & (w_temoins <= 0)).sum()),
                                  "poids_moyen_sur_vus": round(float(wt[vu].mean()) if vu.any() else 0.0, 4)})
        wtot = np.clip(poids, 0.0, 1.0)
        haut = somme / np.maximum(poids, 1e-12)[:, None]
        bas = np.where((poids > 0)[:, None], somme_bas / np.maximum(poids, 1e-12)[:, None], ancien)
        # Mélange à énergie constante : deux détails non corrélés mélangés linéairement s'annulent en partie
        # (énergie (1−w)² + w² < 1, un flou). cos² + sin² = 1 garde la puissance de la part haute.
        # Seule la luminance est reportée ; la chrominance reste celle de l'ancienne texture. Un résidu de
        # recalage sur un bord coloré (doublure bleue contre peau) mélange sinon deux teintes en une troisième
        # qui n'existe ni dans la vue ni dans le modèle ; la vision humaine résout d'ailleurs la chrominance
        # environ deux fois moins finement que la luminance, comme l'échantillonnage 4:2:0 des photographies.
        a, b = np.cos(0.5 * np.pi * wtot), np.sin(0.5 * np.pi * wtot)
        l_anc, l_bas, l_haut = _luminance(ancien), _luminance(bas), _luminance(haut)
        l_nouv = np.maximum(l_bas + a * (l_anc - l_bas) + b * l_haut, 0.0)
        rapport_l = l_nouv / np.maximum(l_anc, 1e-6)
        nouveau = np.where((l_anc > 1e-4)[:, None], ancien * rapport_l[:, None],
                           ancien + (l_nouv - l_anc)[:, None])
        plat = img.reshape(-1, 4)
        plat[tx["texel"], :3] = np.clip(np.rint(_lineaire_vers_srgb(nouveau) * 255.0), 0, 255).astype(np.uint8)
        ri["part_des_texels_modifies"] = round(float((wtot > 0).mean()), 4)
        ri["poids_moyen"] = round(float(wtot.mean()), 4)
        rapport["images"].append(ri)
        # Écriture : l'image garde son canal alpha et son format PNG.
        from PIL import Image

        tampon = io.BytesIO()
        a_alpha = bool((modele.images[cle][..., 3] < 255).any())
        Image.fromarray(img if a_alpha else img[..., :3], "RGBA" if a_alpha else "RGB").save(
            tampon, format="PNG", compress_level=6)
        bv = gltf["images"][cle].get("bufferView")
        if bv is None:
            rapport["pannes"].append("image %d hors du GLB (URI) : non réécrite" % cle)
            continue
        gltf["images"][cle]["mimeType"] = "image/png"
        vues_gltf[int(bv)] = tampon.getvalue()
    if vues_gltf:
        Path(sortie).parent.mkdir(parents=True, exist_ok=True)
        ecrire_glb(sortie, gltf, binaire, vues_gltf)
        rapport["ecrit"] = True
    rapport["duree_s"] = round(time.time() - t0, 1)
    return rapport


def projeter_controle(entree: str | Path, vues: list[Vue], sortie: str | Path,
                      mesurer: Any = None) -> dict[str, Any]:
    """Projette, puis juge chaque vue sur le résultat : une vue dont l'accord de structure avec le modèle BAISSE
    après la projection (juge de fidélité, sous sa propre caméra) est retirée et la projection refaite sans elle,
    jusqu'à ce qu'aucune vue gardée ne baisse. Le 06/12/2026, une vue de côté générée passait le seuil du hasard
    (0,105 contre 0,063) mais faisait baisser son propre accord de 0,178 à 0,114 : son contenu ne recouvre pas
    assez la surface pour que ses octaves fines tombent au bon endroit.

    `mesurer(glb, image_rgba) -> dict` est l'instrument (défaut : `juge_3d.fidelite.mesurer`, caméra libre)."""
    if mesurer is None:
        from juge_3d import fidelite

        def mesurer(glb, image):  # noqa: E306
            return fidelite.mesurer(glb, image, camera_libre=True)

    def accord(m: dict[str, Any]) -> float | None:
        return (m.get("structure") or {}).get("correlation_gradients")

    images = {v.nom: _lire_rgba(v.image) for v in vues}
    # Le 06/12/2026, des vues agrandies par SeedVR2 jugées contre elles-mêmes gardaient le 90° et le 270°, qui
    # baissaient contre leurs images d'origine (0,178 → 0,175 ; 0,069 → 0,064) : le juge suit l'image d'origine.
    jugees = {v.nom: (_lire_rgba(v.juge) if v.juge is not None else images[v.nom]) for v in vues}
    avant = {nom: accord(mesurer(entree, img)) for nom, img in jugees.items()}
    gardees = list(vues)
    temoins: list[Vue] = []
    tours: list[dict[str, Any]] = []
    rapport: dict[str, Any] = {}
    while gardees:
        cameras = {v.nom: (dict(v.camera) if v.camera else None) for v in gardees}
        rapport = projeter(entree, gardees + temoins, sortie)
        retenues = {v.nom: v.camera for v in gardees}
        for v in gardees:  # projeter() remplace la caméra cherchée par la caméra retenue : on repart de la donnée
            v.camera = cameras[v.nom]
        if not rapport.get("ecrit"):
            tours.append({"vues": [v.nom for v in gardees], "ecrit": False})
            break
        # Toutes les vues sont rejugées, témoins compris : une vue écartée peut encore baisser si les autres
        # repeignent en rasant la surface qu'elle regarde de face (06/12/2026 : côté 90° écarté, 0,178 → 0,115).
        apres = {nom: accord(mesurer(sortie, img)) for nom, img in jugees.items()}
        baisses = [v.nom for v in gardees if avant[v.nom] is not None and apres[v.nom] is not None
                   and apres[v.nom] < avant[v.nom]]
        tours.append({"vues": [v.nom for v in gardees], "temoins": [t.nom for t in temoins],
                      "accord_apres": apres, "baisses": baisses})
        if not baisses:
            break
        for v in gardees:
            if v.nom in baisses:
                # Témoin à la caméra retenue au tour qui l'a jugée, sans recherche ni recalage.
                cam = retenues.get(v.nom) or cameras[v.nom]
                cam = {k: c for k, c in cam.items() if k != "chercher"} if cam else None
                temoins.append(Vue(image=images[v.nom], camera=cam, nom=v.nom, temoin=True))
        gardees = [v for v in gardees if v.nom not in baisses]
    if tours and not tours[-1].get("ecrit", True) or not gardees:
        Path(sortie).unlink(missing_ok=True)
    final = tours[-1].get("accord_apres", {}) if tours and gardees else {}
    degradees = sorted(n for n, a in final.items() if a is not None and avant.get(n) is not None and a < avant[n])
    rapport["controle"] = {"accord_avant": avant, "tours": tours, "vues_gardees": [v.nom for v in gardees],
                           "temoins": [t.nom for t in temoins], "vues_degradees": degradees,
                           "sans_degradation": bool(gardees) and not degradees}
    return rapport


COMPRESSIONS_NON_RECOPIEES = {"KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_meshopt_compression"}


def affiner_depuis_reference(glb: str | Path, reference: str | Path, sortie: str | Path,
                             super_resolue: str | Path | None = None, mesurer: Any = None) -> dict[str, Any]:
    """Étape du pipeline : projette la vue de référence (ou sa version super-résolue, jugée contre l'original) sur
    la couleur de base de `glb`, en boucle fermée, et n'ADOPTE le résultat que si le juge de fidélité monte sans
    qu'aucune vue ne baisse. Rend {"adopte", "glb" (le fichier à livrer), "motif", "controle"}.

    Mesuré le 06/12/2026 sur le personnage du banc 20261128_nuit : structure de la face 0,636 → 0,648 (vue de face
    et témoins), 0,655 avec la vue de face agrandie par SeedVR2 7B, juge contre la référence d'origine."""
    glb, reference = Path(glb), Path(reference)
    r: dict[str, Any] = {"adopte": False, "glb": str(glb)}
    if not glb.is_file() or not reference.is_file():
        r["motif"] = "fichier ou référence absent"
        return r
    from monde import glb_lecture

    gltf, _ = glb_lecture.lire(glb)
    compresse = COMPRESSIONS_NON_RECOPIEES & set(gltf.get("extensionsUsed", []))
    if compresse:
        r["motif"] = "maillage compressé (%s) : la réécriture ne le recopierait pas" % ", ".join(sorted(compresse))
        return r
    origine = _lire_rgba(reference)
    image = _lire_rgba(super_resolue) if super_resolue and Path(super_resolue).is_file() else origine
    vue = Vue(image, None, "reference", juge=origine if image is not origine else None)
    rapport = projeter_controle(glb, [vue], sortie, mesurer=mesurer)
    c = rapport.get("controle") or {}
    r["controle"] = c
    r["pannes"] = rapport.get("pannes")
    final = (c.get("tours") or [{}])[-1].get("accord_apres") or {}
    avant = c.get("accord_avant") or {}
    gain = any(final.get(n) is not None and avant.get(n) is not None and final[n] > avant[n]
               for n in c.get("vues_gardees", []))
    if c.get("sans_degradation") and gain and Path(sortie).is_file():
        r.update(adopte=True, glb=str(sortie), motif="accord de structure en hausse, aucune vue en baisse")
    else:
        r["motif"] = ("aucune vue n'a gagné en accord" if c.get("sans_degradation") else
                      "une vue baisse ou aucune n'est gardée : texture d'origine conservée")
        Path(sortie).unlink(missing_ok=True)
    return r


def _accord_final(r: dict[str, Any]) -> float:
    c = r.get("controle") or {}
    final = (c.get("tours") or [{}])[-1].get("accord_apres") or {}
    valeurs = [final[n] for n in c.get("vues_gardees", []) if final.get(n) is not None]
    return max(valeurs) if valeurs else float("-inf")


def affiner_meilleur(glb: str | Path, reference: str | Path, sortie: str | Path,
                     super_resolue: str | Path | None = None, mesurer: Any = None) -> dict[str, Any]:
    """Projection de la référence telle quelle ET de sa version super-résolue (si fournie), chacune en boucle fermée
    jugée contre la référence d'origine ; la livraison prend celle que le juge place le plus haut parmi les adoptées,
    sinon le fichier d'origine. Un agrandissement qui invente du détail que la référence n'a pas ne passe donc que
    s'il fait MIEUX que la référence seule."""
    sortie = Path(sortie)
    essais = {"reference": affiner_depuis_reference(glb, reference, sortie, mesurer=mesurer)}
    if super_resolue and Path(super_resolue).is_file():
        sortie_sr = sortie.with_name(sortie.stem + "_sr" + sortie.suffix)
        essais["super_resolue"] = affiner_depuis_reference(glb, reference, sortie_sr, super_resolue=super_resolue,
                                                           mesurer=mesurer)
    adoptes = {k: v for k, v in essais.items() if v.get("adopte")}
    if not adoptes:
        return {"adopte": False, "glb": str(glb), "motif": "; ".join("%s : %s" % (k, v.get("motif"))
                                                                    for k, v in essais.items()), "essais": essais}
    choix = max(adoptes, key=lambda k: _accord_final(adoptes[k]))
    for k, v in adoptes.items():
        if k != choix:
            Path(v["glb"]).unlink(missing_ok=True)
    if Path(adoptes[choix]["glb"]) != sortie:
        Path(adoptes[choix]["glb"]).replace(sortie)
    return {"adopte": True, "glb": str(sortie), "source": choix, "motif": adoptes[choix]["motif"],
            "controle": adoptes[choix].get("controle"),
            "accords": {k: _accord_final(v) for k, v in essais.items()}, "essais": essais}


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(prog="python -m texture_reference_hd", description=__doc__.split("\n")[0])
    a.add_argument("entree")
    a.add_argument("reference", help="vue de face détourée (RGBA) ; sa caméra est retrouvée par le juge")
    a.add_argument("sortie")
    a.add_argument("--vue", action="append", default=[], metavar="IMAGE:X,Y,Z[:VERTICALE]",
                   help="vue supplémentaire et la direction de sa caméra depuis le centre de l'objet")
    a.add_argument("--rapport", default=None)
    a.add_argument("--controle", action="store_true",
                   help="juge chaque vue après projection et retire celles qui font baisser leur accord de structure")
    a.add_argument("--sans-recherche", action="store_true",
                   help="caméras des vues supplémentaires prises telles quelles (sinon cherchées par le juge autour)")
    a.add_argument("--camera", default=None, help="caméra de la référence (JSON du rapport précédent) : évite de la "
                   "chercher à nouveau")
    a.add_argument("--juge", action="append", default=[], metavar="NOM=IMAGE",
                   help="image d'origine d'une vue agrandie (NOM : « reference » ou le nom de fichier de la vue sans "
                   "extension) ; la boucle fermée juge la vue contre elle")
    o = a.parse_args(sys.argv[1:] if arguments is None else arguments)
    camera = json.loads(Path(o.camera).read_text()) if o.camera else None
    if camera and "vues" in camera:
        camera = camera["vues"][0].get("camera")
    vues = [Vue(_lire_rgba(o.reference), camera, "reference")]
    for spec in o.vue:
        morceaux = spec.split(":")
        depuis = [float(t) for t in morceaux[1].split(",")]
        vert = morceaux[2] if len(morceaux) > 2 else "Y"
        vues.append(Vue(_lire_rgba(morceaux[0]), {"depuis": depuis, "verticale": vert, "roulis_deg": 0.0,
                                                  "distance_relative": None, "chercher": not o.sans_recherche},
                        Path(morceaux[0]).stem))
    origines = dict(spec.split("=", 1) for spec in o.juge)
    for v in vues:
        if v.nom in origines:
            v.juge = _lire_rgba(origines[v.nom])
    rapport = projeter_controle(o.entree, vues, o.sortie) if o.controle else projeter(o.entree, vues, o.sortie)
    texte = json.dumps(rapport, ensure_ascii=False, indent=1, default=float)
    if o.rapport:
        Path(o.rapport).write_text(texte)
    print(texte)
    return 0 if rapport.get("ecrit") else 1


if __name__ == "__main__":
    raise SystemExit(main())
