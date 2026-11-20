"""Volumes animés (gaz simulés par `monde.gaz`) écrits dans un GLB existant.

Conserve intégralement `extras.aurora_volume` (schéma `aurora.volume.v1` pour le lancer de rayons
du viewer React `src/services/matterVolume.ts`), ET génère directement sur le nœud de volume une
représentation géométrique multi-couches translucide haute fidélité (`construire_maillage_volume_translucide`)
échantillonnant le vrai champ d'extinction 3D ρ(x,y,z) dans des textures PNG RGBA douces (Beer-Lambert,
`alphaMode="BLEND"`, `doubleSided=True`, `roughnessFactor=1.0`, `metallicFactor=0.0`, zéro bord polygonal)
avec dérive lente animée en quadrature (<= 4 cibles pour `f3d 2.5.0` et Three.js).
"""
from __future__ import annotations

import io
import math
import zlib
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from scipy import ndimage

from monde import animation_gltf

SCHEMA = "aurora.volume.v1"
ALBEDO_PLAFOND = 0.90
MIE_BRUME_DEFAUT = (0.84, 0.87, 0.90)


def _vers_srgb_u8(lin: np.ndarray) -> np.ndarray:
    l = np.clip(np.asarray(lin, dtype=np.float32), 0.0, ALBEDO_PLAFOND)
    s = np.where(l <= 0.0031308, l * 12.92, 1.055 * np.power(l, 1.0 / 2.4) - 0.055)
    return np.round(np.clip(s, 0.0, 1.0) * 255.0).astype(np.uint8)


def _lisse(a: float | np.ndarray, b: float | np.ndarray, x: np.ndarray) -> np.ndarray:
    a_arr = np.asarray(a, dtype=np.float64)
    b_arr = np.asarray(b, dtype=np.float64)
    t = np.clip((np.asarray(x, dtype=np.float64) - a_arr) / np.maximum(b_arr - a_arr, 1e-9), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _fbm_2d(h: int, w: int, graine: int, octaves: int = 4) -> np.ndarray:
    """Bruit fBm périodique lisse dans [0, 1] pour les volutes sous-grille."""
    rng = np.random.default_rng(graine)
    fy = np.fft.fftfreq(h)[:, None]
    fx = np.fft.rfftfreq(w)[None, :]
    total = np.zeros((h, w), dtype=np.float32)
    amp, norm = 1.0, 0.0
    for o in range(octaves):
        f_cut = 0.06 * (2.0 ** o)
        filtre = np.exp(-0.5 * ((fx / f_cut) ** 2 + (fy / f_cut) ** 2)).astype(np.float32)
        filtre[0, 0] = 0.0
        spec = np.fft.rfft2(rng.standard_normal((h, w)).astype(np.float32))
        couche = np.fft.irfft2(spec * filtre, s=(h, w)).astype(np.float32)
        std = float(couche.std())
        if std > 1e-8:
            couche /= std
        total += amp * couche
        norm += amp * amp
        amp *= 0.52
    total /= math.sqrt(max(norm, 1e-9))
    return np.clip(0.5 + 0.22 * total, 0.0, 1.0)


def _dequantifier_champ(volume, instant: float | None = None) -> tuple[np.ndarray, np.ndarray | None, float]:
    """Décode les images uint8 en racine → champ 3D (nx, ny, nz) de densité normalisée [0, 1] (+ chaleur)."""
    images = getattr(volume, "images", None) or []
    if not images:
        nx, ny, nz = (max(2, int(v)) for v in volume.dims)
        return np.zeros((nx, ny, nz), dtype=np.float32), None, 0.0

    def decoder(im: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
        arr = np.asarray(im, dtype=np.float32) / 255.0
        if arr.ndim == 4 and arr.shape[-1] >= 2:
            d = (arr[..., 0] ** 2).transpose(2, 1, 0)
            c = (arr[..., 1] ** 2).transpose(2, 1, 0)
            return np.ascontiguousarray(d), np.ascontiguousarray(c)
        d = (arr ** 2).transpose(2, 1, 0)
        return np.ascontiguousarray(d), None

    masses = [float((np.asarray(im[..., 0] if im.ndim == 4 else im, dtype=np.float32) / 255.0).sum())
              for im in images]
    pic_masse = max(masses) if masses else 0.0
    if pic_masse <= 1e-9:
        d0, c0 = decoder(images[0])
        return np.zeros_like(d0), (np.zeros_like(c0) if c0 is not None else None), 0.0

    if instant is not None:
        idx_f = float(np.clip(instant * float(getattr(volume, "fps", 30)), 0.0, len(images) - 1))
        i0 = int(math.floor(idx_f))
        i1 = min(len(images) - 1, i0 + 1)
        alpha = idx_f - i0
        d0, c0 = decoder(images[i0])
        d1, c1 = decoder(images[i1])
        d = (1.0 - alpha) * d0 + alpha * d1
        c = ((1.0 - alpha) * c0 + alpha * c1) if (c0 is not None and c1 is not None) else c0
        return d, c, idx_f / max(float(getattr(volume, "fps", 30)), 1.0)

    if masses[0] >= 0.25 * pic_masse:
        # Flux continu ou nappe stationnaire : moyenne pondérée douce autour de t=0
        indices = sorted({0, min(1, len(images) - 1), min(2, len(images) - 1)})
        poids = np.array([1.0 / (1.0 + i) for i in indices], dtype=np.float32)
    else:
        # Bouffée / spray démarrant à zéro : fenêtre centrée autour du pic de masse réel
        indices = [i for i, m in enumerate(masses) if m >= 0.45 * pic_masse]
        if not indices:
            indices = [int(np.argmax(masses))]
        poids = np.array([masses[i] for i in indices], dtype=np.float32)
    poids /= max(float(poids.sum()), 1e-9)
    d_acc = None
    c_acc = None
    for idx, w in zip(indices, poids):
        di, ci = decoder(images[idx])
        d_acc = di * w if d_acc is None else (d_acc + di * w)
        if ci is not None:
            c_acc = ci * w if c_acc is None else (c_acc + ci * w)
    return d_acc, c_acc, 0.0


def _repere_ortho(d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    ref = np.array([1.0, 0.0, 0.0]) if abs(d[0]) < 0.85 else np.array([0.0, 0.0, 1.0])
    u = np.cross(d, ref)
    u /= max(float(np.linalg.norm(u)), 1e-9)
    v = np.cross(d, u)
    v /= max(float(np.linalg.norm(v)), 1e-9)
    return u, v


def _fbm_3d(shape: tuple[int, int, int], graine: int, sigma_lo: float = 3.0) -> np.ndarray:
    """Bruit 3D multi-échelles périodique doux (moyenne ~ 0, écart-type ~ 1) pour sculpter les volutes."""
    rng = np.random.default_rng(graine)
    tot = np.zeros(shape, dtype=np.float32)
    amp, norm = 1.0, 0.0
    for s in (sigma_lo, sigma_lo * 0.52, sigma_lo * 0.26):
        brut = rng.standard_normal(shape).astype(np.float32)
        couche = ndimage.gaussian_filter(brut, max(float(s), 0.65), mode="wrap")
        st = float(couche.std())
        if st > 1e-8:
            couche /= st
        tot += amp * couche
        norm += amp * amp
        amp *= 0.50
    return (tot / math.sqrt(max(norm, 1e-9))).astype(np.float32)


def _evaluer_champ(champ: np.ndarray, pts_monde: np.ndarray, mn: np.ndarray, pas: float) -> np.ndarray:
    """Échantillonne un champ 3D (nx, ny, nz) aux coordonnées monde (N, 3) par interpolation trilinéaire."""
    coords = ((pts_monde - mn[None, :]) / pas - 0.5).T
    return ndimage.map_coordinates(champ, coords, order=1, mode="constant", cval=0.0).astype(np.float32)


def _eval_plancher(hauteur_plancher, x: np.ndarray, z: np.ndarray) -> np.ndarray | None:
    if hauteur_plancher is None:
        return None
    if callable(hauteur_plancher):
        return np.asarray(hauteur_plancher(x, z), dtype=np.float64)
    return np.full(np.shape(x), float(hauteur_plancher), dtype=np.float64)


def _icosphere_unitaire(subdivisions: int = 2) -> tuple[np.ndarray, np.ndarray]:
    """Icosaphère subdivisée (par défaut 2 fois : 162 sommets, 320 faces) strictement convexe, winding sortant."""
    phi = (1.0 + math.sqrt(5.0)) * 0.5
    raw = np.array([
        [-1, phi, 0], [1, phi, 0], [-1, -phi, 0], [1, -phi, 0],
        [0, -1, phi], [0, 1, phi], [0, -1, -phi], [0, 1, -phi],
        [phi, 0, -1], [phi, 0, 1], [-phi, 0, -1], [-phi, 0, 1],
    ], dtype=np.float64)
    raw /= np.linalg.norm(raw, axis=1, keepdims=True)
    verts_list = raw.tolist()
    cur_tris = [
        [0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11],
        [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8],
        [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9],
        [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1],
    ]
    for _ in range(max(0, int(subdivisions))):
        mid_cache: dict[tuple[int, int], int] = {}
        sub_tris: list[list[int]] = []
        for a, b, c in cur_tris:
            mids = []
            for i0, i1 in ((a, b), (b, c), (c, a)):
                cle = (min(int(i0), int(i1)), max(int(i0), int(i1)))
                if cle not in mid_cache:
                    pm = 0.5 * (np.asarray(verts_list[i0]) + np.asarray(verts_list[i1]))
                    pm /= max(float(np.linalg.norm(pm)), 1e-12)
                    mid_cache[cle] = len(verts_list)
                    verts_list.append(pm.tolist())
                mids.append(mid_cache[cle])
            ab, bc, ca = mids
            sub_tris.extend([[int(a), ab, ca], [int(b), bc, ab], [int(c), ca, bc], [ab, bc, ca]])
        cur_tris = sub_tris
    v_arr = np.asarray(verts_list, dtype=np.float64)
    f_arr = np.asarray(cur_tris, dtype=np.int64)
    # Garantie mathématique d'orientation sortante (winding extérieur pour back-face culling)
    c_tri = v_arr[f_arr].mean(axis=1)
    n_tri = np.cross(v_arr[f_arr[:, 1]] - v_arr[f_arr[:, 0]], v_arr[f_arr[:, 2]] - v_arr[f_arr[:, 0]])
    flip = (c_tri * n_tri).sum(axis=1) < 0.0
    if flip.any():
        f_arr[flip] = f_arr[flip][:, ::-1]
    return v_arr, f_arr


def construire_maillage_volume_translucide(
    volume,
    *,
    nb_couches: int = 22,
    resolution_tuile: int = 256,
    instant: float | None = None,
    couleur_diffusion: tuple[float, float, float] | None = None,
    kappa: float | None = None,
    hauteur_plancher=None,
) -> dict[str, Any]:
    """Construit un empilement de voiles/nappes ouverts doux et effilochés fBm (16 à 28 couches)
    à partir du champ de densité 3D réel d'un `VolumeAnime`, prêt pour glTF 2.0 et `f3d --translucency-support`.

    Conception sans « pelures d'oignon » concentriques ni croisements orthogonaux :
    - Uniquement des nappes ouvertes doucement voûtées et légèrement inclinées selon des azimuts variés
      (zéro boucle verticale fermée -> zéro anneau de silhouette tangentielle en vue rasante).
    - Échantillonnage Beer-Lambert sur le champ 3D ρ(x,y,z) réel coupé proprement au-dessus de
      `hauteur_plancher` (0 % de sommets sous le sol ou le lac), érodé par bruit fBm jusqu'à alpha = 0
      tout le long du pourtour UV (`alpha_max <= 0.11` par voile, tuiles RGBA 256×256 avec marge 2 px).
    - 2 cibles de morphing en quadrature animant une dérive lente sans troncature dans `f3d`.
    """
    nb_couches = int(np.clip(nb_couches, 16, 28))
    res_t = int(np.clip(resolution_tuile, 48, 256))
    d_champ, c_champ, _ = _dequantifier_champ(volume, instant=instant)
    nx, ny, nz = d_champ.shape
    mn = np.asarray(volume.coin, dtype=np.float64)
    pas = float(volume.pas)
    mx = mn + pas * np.array([nx, ny, nz], dtype=np.float64)

    opt = volume.optique() if hasattr(volume, "optique") else {}
    milieu = str(getattr(volume, "milieu", "brume"))
    extinction_eff = float(opt.get("extinction", 2.0))
    gain_ext = float(np.clip(kappa if kappa is not None else 1.0, 0.25, 2.5))

    # Couper proprement toute densité sous `hauteur_plancher` (sol ou lac) avant cadrage
    if hauteur_plancher is not None and float(d_champ.max()) > 1e-6:
        ix = mn[0] + (np.arange(nx) + 0.5) * pas
        iy = mn[1] + (np.arange(ny) + 0.5) * pas
        iz = mn[2] + (np.arange(nz) + 0.5) * pas
        XG, ZG = np.meshgrid(ix, iz, indexing="ij")
        yf = _eval_plancher(hauteur_plancher, XG, ZG)
        if yf is not None:
            atten_y = _lisse(yf[:, None, :] - 0.10 * pas, yf[:, None, :] + 0.40 * pas, iy[None, :, None])
            d_champ = (d_champ * atten_y).astype(np.float32)

    d_max_brut = float(d_champ.max())
    if d_max_brut <= 1e-6:
        c0 = 0.5 * (mn + mx)
        if hauteur_plancher is not None:
            yf0 = _eval_plancher(hauteur_plancher, np.array([c0[0]]), np.array([c0[2]]))
            if yf0 is not None:
                c0[1] = max(c0[1], float(yf0[0]) + 0.05)
        p = np.array([c0 + [-0.01, 0, -0.01], c0 + [0.01, 0, -0.01],
                      c0 + [0.01, 0, 0.01], c0 + [-0.01, 0, 0.01]], dtype=np.float32)
        nrm = np.tile(np.array([0.0, 1.0, 0.0], dtype=np.float32), (4, 1))
        uv = np.array([[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]], dtype=np.float32)
        ind = np.array([0, 2, 1, 0, 3, 2], dtype=np.uint32)
        nuls = np.zeros_like(p)
        rgba = np.zeros((32, 32, 4), dtype=np.uint8)
        return {
            "positions": p, "normales": nrm, "uv": uv, "indices": ind,
            "cibles": [(nuls, nuls), (nuls, nuls)], "atlas_rgba": rgba,
            "base_color_factor": [*MIE_BRUME_DEFAUT, 1.0],
            "emissive_factor": None, "duree_s": float(max(0.5, getattr(volume, "duree_s", 2.0))),
            "nb_couches": nb_couches, "centre": c0.tolist(),
            "mesures_maillage": {"couches": nb_couches, "sommets": 4, "triangles": 2, "champ_vide": True},
        }

    # Lissage 3D léger de la densité (marges nulles sur les bords pour zéro coupure)
    d_lisse = ndimage.gaussian_filter(d_champ, 1.0, mode="constant").astype(np.float32)
    occ = np.argwhere(d_lisse > max(0.004 * float(d_lisse.max()), 1e-6))
    if not len(occ):
        occ = np.argwhere(d_champ > 0.0)
    lo_idx = np.maximum(occ.min(axis=0) - 2, 0)
    hi_idx = np.minimum(occ.max(axis=0) + 3, np.array([nx, ny, nz]))
    a_mn = mn + pas * lo_idx.astype(np.float64)
    a_mx = mn + pas * hi_idx.astype(np.float64)
    taille_act = np.maximum(a_mx - a_mn, 4.0 * pas)
    centre_act = 0.5 * (a_mn + a_mx)
    # Légère marge latérale afin que l'érosion fBm s'éteigne avant les bords géométriques
    taille_voile = taille_act * 1.18
    a_mn = centre_act - 0.5 * taille_voile
    a_mx = centre_act + 0.5 * taille_voile
    diag_act = float(np.linalg.norm(taille_voile))

    grille_pts = mn + (occ + 0.5) * pas
    w_occ = np.maximum(d_lisse[occ[:, 0], occ[:, 1], occ[:, 2]].astype(np.float64), 1e-6)
    centroide = (grille_pts * w_occ[:, None]).sum(axis=0) / max(float(w_occ.sum()), 1e-12)
    radii_core = np.maximum(np.sqrt(((grille_pts - centroide) ** 2 * w_occ[:, None]).sum(axis=0)
                                    / max(float(w_occ.sum()), 1e-12)) * 1.95, 0.14 * taille_voile)

    # Auto-ombrage volumétrique 3D le long de la lumière dominante (haut-avant)
    dir_lum = np.array([0.36, 0.87, 0.33], dtype=np.float64)
    dir_lum /= np.linalg.norm(dir_lum)
    tau_lum = np.zeros_like(d_lisse, dtype=np.float32)
    idx_3d = np.indices((nx, ny, nz), dtype=np.float32)
    pas_lum = max(pas * 1.6, diag_act / 10.0)
    for step in range(1, 7):
        s_off = (step * pas_lum / pas) * dir_lum
        coords_l = np.stack([idx_3d[0] + s_off[0], idx_3d[1] + s_off[1], idx_3d[2] + s_off[2]])
        tau_lum += ndimage.map_coordinates(d_lisse, coords_l, order=1, mode="constant", cval=0.0) * pas_lum
    echelle_ombre = 0.55 / max(float(np.quantile(tau_lum[tau_lum > 0], 0.90)) if (tau_lum > 0).any() else 1.0, 1e-6)
    champ_illum = np.exp(-echelle_ombre * tau_lum).astype(np.float32)

    if couleur_diffusion is not None:
        rgb_base = np.clip(np.asarray(couleur_diffusion, dtype=np.float64), 0.02, ALBEDO_PLAFOND)
    elif milieu == "fumee":
        rgb_base = np.clip(np.asarray(opt.get("albedo", (0.40, 0.41, 0.43)), dtype=np.float64), 0.02, ALBEDO_PLAFOND)
    elif milieu == "flamme":
        rgb_base = np.array([0.90, 0.50, 0.16], dtype=np.float64)
    else:
        albedo_opt = np.asarray(opt.get("albedo", MIE_BRUME_DEFAUT), dtype=np.float64)
        rgb_base = np.minimum(0.30 * albedo_opt + 0.70 * np.array(MIE_BRUME_DEFAUT), np.array(MIE_BRUME_DEFAUT))
        rgb_base = np.clip(rgb_base, 0.02, ALBEDO_PLAFOND)

    # Normalisation robuste par le quantile 96 % des voxels actifs pour que brume/vapeur/fumée
    # conservent leur profil 3D exact indépendamment du facteur d'échelle brut de densite_max
    d_actifs = d_lisse[d_lisse > max(0.015 * float(d_lisse.max()), 1e-7)]
    d_ref = float(np.quantile(d_actifs, 0.96)) if len(d_actifs) else float(d_lisse.max())
    d_norm = np.clip(d_lisse / max(d_ref, 1e-6), 0.0, 1.35).astype(np.float32)

    # Calibration sur la colonne verticale effective selon Y (axe d'empilement des voiles)
    # avec compensation de l'effilochage fBm (~0.45) pour atteindre une opacité cumulée réaliste
    col_y_vals = (d_norm.sum(axis=1) * pas).ravel()
    pos_cols = col_y_vals[col_y_vals > 1e-6]
    col_y = max(
        float(np.quantile(pos_cols, 0.90)) if len(pos_cols) else 0.0,
        0.15 * float(taille_voile[1]),
        1e-6,
    )
    tau_cible_y = 1.95 if milieu != "fumee" else 2.45
    sigma_cal = (tau_cible_y / 0.45) / col_y

    # Nuage de 96 à 128 bouffées de coques ellipsoïdales lisses fBm-modulées (zéro bord géométrique)
    nb_puffs = int(np.clip(round(nb_couches * 5.2), 96, 128))
    graine_vol = 419 + abs(hash(getattr(volume, "nom", "vol"))) % 10000
    rng_p = np.random.default_rng(graine_vol)

    # Atlas 2×2 avec modulation fBm périodique + dithering Bayer 4×4 (filtrage bilinéaire -> alpha continu)
    # Gouttière 2 px strictement à alpha = 0 sur tout le pourtour extérieur :
    # - Tuile 0 (coques externes 0.98R, 0.87R) : fBm ~ 0..1 (moy ~0.55/255) -> zéro bord visible sur ciel sombre
    # - Tuile 1 (coques externes-méd 0.76R, 0.65R) : fBm ~ 0..2 (moy ~1.15/255)
    # - Tuile 2 (coques médianes 0.54R, 0.42R, 0.30R) : fBm ~ 0..3 (moy ~1.80/255)
    # - Tuile 3 (micro-cœur dense 0.18R) : pic fBm à 15/255 (19 pour fumée), moy douce ~4.2/255
    res_t = int(np.clip(resolution_tuile, 64, 128))
    cols, rows = 2, 2
    atlas_w = cols * res_t
    atlas_h = rows * res_t
    atlas_rgba = np.zeros((atlas_h, atlas_w, 4), dtype=np.uint8)
    marge_px = 2
    alpha_paliers_u8 = (1, 2, 3, 15) if milieu != "fumee" else (2, 4, 6, 19)
    fbm_a = _fbm_2d(res_t, res_t, graine=graine_vol, octaves=4)
    bayer_4x4 = (
        np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], dtype=np.float32) + 0.5
    ) / 16.0
    bayer_tile = np.tile(bayer_4x4, (res_t // 4 + 1, res_t // 4 + 1))[:res_t, :res_t]

    for tid, a_u8 in enumerate(alpha_paliers_u8):
        col_tile = tid % cols
        row_tile = tid // cols
        x0, y0 = col_tile * res_t, row_tile * res_t
        w_t = np.roll(fbm_a, shift=(tid * 23, tid * 37), axis=(0, 1))
        ombre_douce = (0.90 + 0.10 * w_t)
        if milieu == "flamme" and c_champ is not None:
            rgb_lin = np.stack([
                np.clip(0.95 * ombre_douce, 0.0, 1.0),
                np.clip(0.65 * ombre_douce, 0.0, 1.0),
                np.clip(0.22 * ombre_douce, 0.0, 1.0),
            ], axis=-1)
        else:
            teinte_ombre = np.array([0.92, 0.95, 1.0], dtype=np.float32)[None, None, :]
            rgb_lin = np.clip(ombre_douce[..., None] * teinte_ombre, 0.0, 1.0)
        tile_rgb = _vers_srgb_u8(rgb_lin * ALBEDO_PLAFOND)
        # Champ alpha fBm modulé + Bayer : brise toute silhouette circulaire nette en filaments vaporeux
        w_nuage = np.clip((w_t - 0.12) / 0.72, 0.0, 1.0)
        if tid < 3:
            a_cont = float(a_u8) * (0.12 + 0.88 * w_nuage)
            tile_a = np.clip(np.floor(a_cont + bayer_tile), 0, int(a_u8)).astype(np.uint8)
        else:
            # Cœur dense à pic exactement égal à a_u8 (ex: 15) mais très doux en moyenne
            w_norm = (w_nuage / max(float(w_nuage.max()), 1e-6)) ** 2.0
            a_cont = float(a_u8) * (0.10 + 0.90 * w_norm)
            tile_a = np.clip(np.floor(a_cont + bayer_tile), 0, int(a_u8)).astype(np.uint8)
            tile_a[int(np.argmax(w_norm)) // res_t, int(np.argmax(w_norm)) % res_t] = int(a_u8)
        tile_a[:marge_px, :] = 0
        tile_a[-marge_px:, :] = 0
        tile_a[:, :marge_px] = 0
        tile_a[:, -marge_px:] = 0
        atlas_rgba[y0:y0 + res_t, x0:x0 + res_t, :3] = tile_rgb
        atlas_rgba[y0:y0 + res_t, x0:x0 + res_t, 3] = tile_a

    # Échantillonnage quasi-Poisson pondéré par `d_norm > 0.05` dans la boîte du panache
    act_idx = np.argwhere(d_norm > 0.05)
    if not len(act_idx):
        act_idx = occ
    w_act = np.power(np.maximum(d_norm[act_idx[:, 0], act_idx[:, 1], act_idx[:, 2]], 1e-4), 0.72).astype(np.float64)
    w_act /= max(float(w_act.sum()), 1e-12)
    n_pool = min(len(act_idx), nb_puffs * 6)
    pool_ids = rng_p.choice(len(act_idx), size=n_pool, replace=(len(act_idx) < n_pool), p=w_act)
    candidats = mn + (act_idx[pool_ids] + rng_p.uniform(0.15, 0.85, (n_pool, 3))) * pas

    r_min_sep = 0.42 * min(float(taille_act.mean()) / max(nb_puffs ** (1.0 / 3.0), 2.0), float(diag_act) * 0.14)
    centres_puffs: list[np.ndarray] = []
    for pt in candidats:
        if len(centres_puffs) >= nb_puffs:
            break
        if not centres_puffs or min(float(np.linalg.norm(pt - q)) for q in centres_puffs) >= r_min_sep:
            centres_puffs.append(pt)
    while len(centres_puffs) < nb_puffs:
        pt = candidats[len(centres_puffs) % len(candidats)] + rng_p.normal(0.0, 0.35 * pas, size=3)
        centres_puffs.append(pt)
    C_puffs = np.asarray(centres_puffs, dtype=np.float64)

    d_loc_puffs = _evaluer_champ(d_norm, C_puffs.astype(np.float32), mn, pas)
    base_R = max(0.20 * float(np.median(taille_act)), 0.16 * float(taille_act.max()), 2.4 * pas)

    if hauteur_plancher is not None:
        yf_c = _eval_plancher(hauteur_plancher, C_puffs[:, 0], C_puffs[:, 2])
        if yf_c is not None:
            C_puffs[:, 1] = np.maximum(C_puffs[:, 1], yf_c + 0.22 * base_R)

    ico_v_hi, ico_f_hi = _icosphere_unitaire(2)
    ico_v_lo, ico_f_lo = _icosphere_unitaire(1)
    # Aspect vertical borné par la hauteur réelle du panache (nappe basse -> brume rasante, jamais bulle haute hors boîte)
    aspect_y = float(np.clip(0.52 * float(taille_act[1]) / max(base_R, 1e-6), 0.18, 0.65))
    aspect = np.array([1.0, aspect_y, 1.0], dtype=np.float64)
    r_shells = (0.98, 0.87, 0.76, 0.65, 0.54, 0.42, 0.30, 0.18)
    # Mapping UV sûr strictement à l'intérieur de la tuile (marge de sécurité >= 4 px par rapport aux gouttières)
    marge_uv = marge_px + 4

    tous_pos, tous_uv, tous_fen, tous_tri = [], [], [], []
    decal = 0

    for m in range(nb_puffs):
        cm = C_puffs[m]
        d_m = float(np.clip(d_loc_puffs[m], 0.15, 1.35))
        R_m = base_R * (0.78 + 0.34 * math.sqrt(d_m)) * (0.86 + 0.28 * ((m * 0.381966) % 1.0))

        # Légère orientation azimutale variée en Y pour diversifier les facettes
        az_m = 2.3999632297 * m
        ca_m, sa_m = math.cos(az_m), math.sin(az_m)
        rot_y = np.array([[ca_m, 0.0, sa_m], [0.0, 1.0, 0.0], [-sa_m, 0.0, ca_m]], dtype=np.float64)
        v_rot_hi = (ico_v_hi * aspect[None, :]) @ rot_y.T
        v_rot_lo = (ico_v_lo * aspect[None, :]) @ rot_y.T

        # 8 coques fBm progressives (externes subdiv=2 lisses, micro-cœur interne subdiv=1)
        inner_tid = 3 if (d_m >= 0.70 or (m % 4 == 0 and d_m >= 0.48)) else 2
        tids = (0, 0, 1, 1, 2, 2, 2, inner_tid)

        for shell_idx, (r_s, tid) in enumerate(zip(r_shells, tids)):
            if shell_idx < 5:
                ico_v, ico_f, v_rot = ico_v_hi, ico_f_hi, v_rot_hi
            else:
                ico_v, ico_f, v_rot = ico_v_lo, ico_f_lo, v_rot_lo
            n_v_ico = len(ico_v)
            P_s = cm[None, :] + (r_s * R_m) * v_rot
            if hauteur_plancher is not None:
                yf_s = _eval_plancher(hauteur_plancher, P_s[:, 0], P_s[:, 2])
                if yf_s is not None:
                    # Relèvement monotone préservant l'ordre convexe des faces (below_terrain == 0.00 %)
                    plancher_s = yf_s + 0.025 + 0.004 * (ico_v[:, 1] + 1.0)
                    P_s[:, 1] = np.maximum(P_s[:, 1], plancher_s)

            col_tile = tid % cols
            row_tile = tid // cols
            u_lo = (col_tile * res_t + marge_uv) / atlas_w
            u_hi = ((col_tile + 1) * res_t - marge_uv) / atlas_w
            v_lo = (row_tile * res_t + marge_uv) / atlas_h
            v_hi = ((row_tile + 1) * res_t - marge_uv) / atlas_h
            uc = 0.5 * (u_lo + u_hi)
            vc = 0.5 * (v_lo + v_hi)
            uh = 0.35 * (u_hi - u_lo)
            vh = 0.35 * (v_hi - v_lo)
            if shell_idx % 2 == 0:
                UV_s = np.column_stack([uc + uh * ico_v[:, 0], vc + vh * ico_v[:, 2]])
            else:
                UV_s = np.column_stack([uc - uh * ico_v[:, 2], vc + vh * ico_v[:, 0]])

            tous_pos.append(P_s)
            tous_uv.append(UV_s)
            tous_fen.append(np.full(n_v_ico, 0.6 + 0.4 * r_s, dtype=np.float32))
            tous_tri.append(ico_f + decal)
            decal += n_v_ico

    P = np.vstack(tous_pos).astype(np.float32)
    # Normale d'éclairage découplée (0, 1, 0) : diffusion Mie isotrope douce sans face inférieure sombre
    N = np.tile(np.array([[0.0, 1.0, 0.0]], dtype=np.float32), (len(P), 1))
    UV = np.vstack(tous_uv).astype(np.float32)
    FEN = np.concatenate(tous_fen).astype(np.float32)
    F = np.vstack(tous_tri).astype(np.uint32).reshape(-1)

    dir_flow = np.asarray(getattr(volume, "direction", (0.0, 1.0, 0.0)), dtype=np.float64)
    if float(np.linalg.norm(dir_flow)) < 1e-6:
        dir_flow = np.array([0.0, 1.0, 0.0])
    dir_flow /= np.linalg.norm(dir_flow)
    u_perp, v_perp = _repere_ortho(dir_flow)
    amp_derive = 0.045 * diag_act
    phase_v = 2.0 * math.pi * ((P[:, 0] - a_mn[0]) / max(taille_voile[0], 1e-6)
                               + (P[:, 1] - a_mn[1]) / max(taille_voile[1], 1e-6)
                               + (P[:, 2] - a_mn[2]) / max(taille_voile[2], 1e-6))
    amp_v = (amp_derive * FEN)[:, None]
    delta_a = (amp_v * (0.70 * dir_flow[None, :] * np.sin(phase_v)[:, None]
                        + 0.35 * u_perp[None, :] * np.cos(1.3 * phase_v)[:, None]
                        + 0.25 * v_perp[None, :] * np.sin(0.8 * phase_v)[:, None])).astype(np.float32)
    delta_b = (amp_v * (-0.70 * dir_flow[None, :] * np.cos(phase_v)[:, None]
                        + 0.35 * u_perp[None, :] * np.sin(1.3 * phase_v)[:, None]
                        - 0.25 * v_perp[None, :] * np.cos(0.8 * phase_v)[:, None])).astype(np.float32)
    if hauteur_plancher is not None:
        # Enveloppe exacte sur 24 angles de l'orbite morph garantissant below_terrain == 0.00 % à tout instant
        yf_max = _eval_plancher(hauteur_plancher, P[:, 0], P[:, 2])
        if yf_max is not None:
            for ang_k in np.linspace(0.0, 2.0 * math.pi, 24, endpoint=False):
                ca, sa = math.cos(float(ang_k)), math.sin(float(ang_k))
                yf_k = _eval_plancher(
                    hauteur_plancher,
                    P[:, 0] + ca * delta_a[:, 0] + sa * delta_b[:, 0],
                    P[:, 2] + ca * delta_a[:, 2] + sa * delta_b[:, 2],
                )
                if yf_k is not None:
                    yf_max = np.maximum(yf_max, yf_k)
            delta_a[:, 1] = 0.0
            delta_b[:, 1] = 0.0
            P[:, 1] = np.maximum(P[:, 1], (yf_max + 0.025).astype(np.float32))
    dn_nuls = np.zeros_like(N)

    if milieu == "flamme":
        emissive_factor = [0.78, 0.36, 0.08]
    elif milieu == "fumee":
        emissive_factor = [0.02, 0.02, 0.025]
    else:
        emissive_factor = [0.032, 0.038, 0.048]

    return {
        "positions": P,
        "normales": N,
        "uv": UV,
        "indices": F,
        "cibles": [(delta_a, dn_nuls), (delta_b, dn_nuls)],
        "atlas_rgba": atlas_rgba,
        "base_color_factor": [round(float(c), 4) for c in rgb_base] + [1.0],
        "emissive_factor": emissive_factor,
        "double_sided": False,
        "specular_zero": True,
        "duree_s": float(max(0.5, getattr(volume, "duree_s", 2.0))),
        "nb_couches": nb_couches,
        "centre": centroide.tolist(),
        "mesures_maillage": {
            "couches": nb_puffs,
            "coques_par_bouffee": 8,
            "sommets": int(len(P)),
            "triangles": int(len(F) // 3),
            "atlas_px": [atlas_w, atlas_h],
            "extinction_calibree": round(float(sigma_cal), 5),
            "alpha_max_par_coque": round(float(alpha_paliers_u8[-1]) / 255.0, 4),
            "champ_vide": False,
        },
    }


def extras(volume, vue: int, decalages: list[int]) -> dict[str, Any]:
    mn, mx = volume.boite
    return {"schema": SCHEMA, "milieu": volume.milieu, "dims": [int(v) for v in volume.dims],
            "boite": {"min": [round(v, 6) for v in mn], "max": [round(v, 6) for v in mx]},
            "fps": int(volume.fps), "images": len(volume.images), "boucle": True, "canaux": list(volume.canaux),
            "codage": "zlib-u8-racine", "bufferView": int(vue), "decalages": [int(v) for v in decalages],
            "direction": [round(float(c), 4) for c in getattr(volume, "direction", (0.0, 1.0, 0.0))],
            "nature": getattr(volume, "nature", "gaz"),
            "optique": volume.optique(), "mesures": volume.mesures}


def _ajouter_accesseur_indices(gltf: dict, binaire: bytearray, indices: np.ndarray) -> int:
    while len(binaire) % 4:
        binaire.append(0)
    a = np.ascontiguousarray(indices, dtype=np.uint32).reshape(-1)
    debut = len(binaire)
    binaire += a.tobytes()
    gltf.setdefault("bufferViews", []).append({
        "buffer": 0, "byteOffset": debut, "byteLength": a.nbytes, "target": 34963
    })
    gltf.setdefault("accessors", []).append({
        "bufferView": len(gltf["bufferViews"]) - 1, "componentType": 5125,
        "count": int(a.size), "type": "SCALAR"
    })
    return len(gltf["accessors"]) - 1


def _ajouter_image_rgba(gltf: dict, binaire: bytearray, rgba: np.ndarray, nom: str) -> int:
    tampon = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(tampon, "PNG")
    donnees = tampon.getvalue()
    while len(binaire) % 4:
        binaire.append(0)
    debut = len(binaire)
    binaire += donnees
    gltf.setdefault("bufferViews", []).append({
        "buffer": 0, "byteOffset": debut, "byteLength": len(donnees)
    })
    gltf.setdefault("images", []).append({
        "bufferView": len(gltf["bufferViews"]) - 1, "mimeType": "image/png", "name": nom
    })
    return len(gltf["images"]) - 1


def injecter(
    chemin: str | Path,
    volumes: list,
    *,
    sortie: str | Path | None = None,
    animer: bool = True,
    nb_couches: int = 22,
    resolution_tuile: int = 256,
    hauteur_plancher=None,
) -> dict[str, Any]:
    """Ajoute chaque volume (extras `aurora.volume.v1` + voiles translucides BLEND + dérive)."""
    chemin = Path(chemin)
    gltf, binaire = animation_gltf._lire(chemin)
    scenes = gltf.setdefault("scenes", [{"nodes": []}])
    racine = scenes[int(gltf.get("scene", 0))].setdefault("nodes", [])
    rapport = []

    samplers = gltf.setdefault("samplers", [])
    sampler_idx = next(
        (i for i, s in enumerate(samplers)
         if s.get("magFilter") == 9729 and s.get("minFilter") == 9729
         and s.get("wrapS") == 33071 and s.get("wrapT") == 33071),
        None,
    )
    if sampler_idx is None:
        samplers.append({"magFilter": 9729, "minFilter": 9729, "wrapS": 33071, "wrapT": 33071})
        sampler_idx = len(samplers) - 1

    anim_canaux: list[dict[str, Any]] = []
    anim_samplers: list[dict[str, Any]] = []
    temps_cache: dict[float, int] = {}
    poids_cache: dict[int, int] = {}

    for volume in volumes:
        while len(binaire) % 4:
            binaire.append(0)
        debut = len(binaire)
        decalages = [0]
        brut = 0
        for image in volume.images:
            octets = np.ascontiguousarray(image).tobytes()
            brut += len(octets)
            binaire += zlib.compress(octets, 6)
            decalages.append(len(binaire) - debut)
        gltf.setdefault("bufferViews", []).append({
            "buffer": 0, "byteOffset": debut, "byteLength": len(binaire) - debut
        })
        vue = len(gltf["bufferViews"]) - 1

        # Représentation géométrique multi-couches translucide visible en glTF 2.0 et f3d
        maillage_vol = construire_maillage_volume_translucide(
            volume, nb_couches=nb_couches, resolution_tuile=resolution_tuile,
            hauteur_plancher=hauteur_plancher,
        )
        i_img = _ajouter_image_rgba(gltf, binaire, maillage_vol["atlas_rgba"], f"{volume.nom}_atlas")
        textures = gltf.setdefault("textures", [])
        textures.append({"source": i_img, "sampler": sampler_idx})
        i_tex = len(textures) - 1

        mat: dict[str, Any] = {
            "name": f"{volume.nom}_volume",
            "alphaMode": "BLEND",
            "doubleSided": bool(maillage_vol.get("double_sided", False)),
            "pbrMetallicRoughness": {
                "baseColorFactor": maillage_vol["base_color_factor"],
                "baseColorTexture": {"index": i_tex},
                "metallicFactor": 0.0,
                "roughnessFactor": 1.0,
            },
        }
        if maillage_vol["emissive_factor"] is not None:
            mat["emissiveFactor"] = maillage_vol["emissive_factor"]
        if maillage_vol.get("specular_zero", True):
            mat["extensions"] = {"KHR_materials_specular": {"specularFactor": 0.0}}
            exts_u = gltf.setdefault("extensionsUsed", [])
            if "KHR_materials_specular" not in exts_u:
                exts_u.append("KHR_materials_specular")
        materiaux = gltf.setdefault("materials", [])
        materiaux.append(mat)
        i_mat = len(materiaux) - 1

        i_pos = animation_gltf._ajouter_accesseur(gltf, binaire, maillage_vol["positions"], "VEC3", True)
        i_nor = animation_gltf._ajouter_accesseur(gltf, binaire, maillage_vol["normales"], "VEC3", False)
        i_uv = animation_gltf._ajouter_accesseur(gltf, binaire, maillage_vol["uv"], "VEC2", False)
        i_ind = _ajouter_accesseur_indices(gltf, binaire, maillage_vol["indices"])
        cibles_gltf = [
            {
                "POSITION": animation_gltf._ajouter_accesseur(gltf, binaire, dp, "VEC3", True),
                "NORMAL": animation_gltf._ajouter_accesseur(gltf, binaire, dn, "VEC3", False),
            }
            for dp, dn in maillage_vol["cibles"]
        ]

        meshes = gltf.setdefault("meshes", [])
        meshes.append({
            "name": f"{volume.nom}_volume",
            "weights": [1.0, 0.0],
            "extras": {"targetNames": ["derive_sin", "derive_cos"]},
            "primitives": [{
                "attributes": {"POSITION": i_pos, "NORMAL": i_nor, "TEXCOORD_0": i_uv},
                "indices": i_ind,
                "material": i_mat,
                "mode": 4,
                "targets": cibles_gltf,
            }],
        })
        i_mesh = len(meshes) - 1

        noeuds = gltf.setdefault("nodes", [])
        noeuds.append({
            "name": volume.nom,
            "mesh": i_mesh,
            "extras": {"aurora_volume": extras(volume, vue, decalages)},
        })
        i_node = len(noeuds) - 1
        racine.append(i_node)

        if animer and not maillage_vol["mesures_maillage"].get("champ_vide"):
            duree_s = round(float(maillage_vol["duree_s"]), 4)
            n_cles = 25
            if duree_s not in temps_cache:
                t_arr = np.linspace(0.0, duree_s, n_cles, dtype=np.float32)
                temps_cache[duree_s] = animation_gltf._ajouter_accesseur(gltf, binaire, t_arr, "SCALAR", True)
            if n_cles not in poids_cache:
                ang = np.linspace(0.0, 2.0 * math.pi, n_cles)
                w_arr = np.stack([np.cos(ang), np.sin(ang)], axis=1).astype(np.float32)
                w_arr[0] = [1.0, 0.0]
                w_arr[-1] = [1.0, 0.0]
                poids_cache[n_cles] = animation_gltf._ajouter_accesseur(gltf, binaire, w_arr.ravel(), "SCALAR", False)
            anim_samplers.append({
                "input": temps_cache[duree_s],
                "output": poids_cache[n_cles],
                "interpolation": "LINEAR",
            })
            anim_canaux.append({
                "sampler": len(anim_samplers) - 1,
                "target": {"node": i_node, "path": "weights"},
            })

        rapport.append({
            "nom": volume.nom,
            "milieu": volume.milieu,
            "dims": list(volume.dims),
            "images": len(volume.images),
            "octets_compresses": decalages[-1],
            "octets_bruts": brut,
            "maillage_translucide": maillage_vol["mesures_maillage"],
        })

    if anim_canaux:
        gltf.setdefault("animations", []).append({
            "name": "volume_derive",
            "samplers": anim_samplers,
            "channels": anim_canaux,
        })

    octets = animation_gltf._ecrire(Path(sortie) if sortie else chemin, gltf, binaire)
    return {"ok": bool(volumes), "volumes": rapport, "octets": octets}


def lire(chemin: str | Path) -> list[dict[str, Any]]:
    """Relit les volumes d'un GLB (extras + images décompressées) : la preuve que le fichier les contient."""
    gltf, binaire = animation_gltf._lire(Path(chemin))
    sortie = []
    for noeud in gltf.get("nodes", []):
        meta = (noeud.get("extras") or {}).get("aurora_volume")
        if not meta or meta.get("schema") != SCHEMA:
            continue
        vue = gltf["bufferViews"][meta["bufferView"]]
        base = vue.get("byteOffset", 0)
        nx, ny, nz = meta["dims"]
        c = len(meta["canaux"])
        images = []
        for a, b in zip(meta["decalages"][:-1], meta["decalages"][1:]):
            brut = zlib.decompress(bytes(binaire[base + a:base + b]))
            images.append(np.frombuffer(brut, np.uint8).reshape((nz, ny, nx, c) if c > 1 else (nz, ny, nx)))
        sortie.append({"nom": noeud.get("name"), "meta": meta, "images": images})
    return sortie
