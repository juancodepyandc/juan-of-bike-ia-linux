"""Paysages procéduraux du moteur « monde » : relief, eau, sol par pente et altitude, végétation dispersée.

Lois générales (aucune règle par sujet ni par lieu ; tout vient des vocabulaires RELIEFS et BIOMES) :
- relief : champ fractal PÉRIODIQUE synthétisé par spectre (FFT), pic d'énergie à la longueur d'onde du
  relief, pente spectrale fractale au-delà ; une part de bruit « en crêtes » proportionnelle à la raideur
  du relief (amplitude / longueur d'onde) ; puis une érosion thermique douce (la matière glisse là où la
  pente dépasse l'angle de talus) et un léger lissage. Les hauteurs finales tiennent dans [0, amplitude].
- eau : surface plane à un niveau ; le relief est creusé là où l'eau est demandée (cuvette au point le
  plus bas pour un lac, vallée à fond plat le long d'une courbe pour une rivière, rivage le long d'un bord
  pour la mer). Le fond est pris SOUS tout le relief non creusé (moins une profondeur bornée par
  l'amplitude) : seule l'eau demandée inonde ; une rivière suit le plus bas de plusieurs tracés ; les berges suivent un profil à deux pentes (rive douce, puis flanc de vallée),
  le relief naturel reprenant dès qu'il passe sous ce profil.
- sol : matériau du biome ; pente forte → roche ; altitude haute d'un relief élevé (> 50 m) → neige ; une
  bande de rivage (sable pour la mer, gravier pour une eau douce) ; le fond immergé en sable ou terre.
- végétation : échantillonnage de Poisson (Bridson) à la densité par hectare du biome, en évitant l'eau,
  les pentes de plus de 35° et la neige ; chaque objet est posé sur le relief (enfoncé selon la pente pour
  ne jamais flotter). Le budget de triangles est tenu en éclaircissant uniformément (rapporté).

`disperser` est réutilisable ailleurs (parcs d'une ville) ; `objet_provisoire` fabrique des silhouettes
simples aux dimensions moyennes du vocabulaire tant que le vrai générateur d'objets n'est pas branché :
toute fabrique a la signature `fabrique(categorie, graine, options) -> Objet`.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

import numpy as np
import trimesh
from scipy import ndimage
from shapely.geometry.base import BaseGeometry
from trimesh.visual import TextureVisuals

from monde import geometrie as g
from monde import vocabulaire as voc
from monde.ir import Instance, Noeud, Objet, Partie, Pose

Fabrique = Callable[[str, int, dict], Objet]

PENTE_MAX_VEGETATION_DEG = 35.0      # au-delà, rien ne pousse ni ne tient (test mesuré)
PARTS_EAU = {"lac": 0.12, "riviere": 0.07, "mer": 0.38}   # part de la surface visée par type d'eau
PENTE_RIVE_DEG = 10.0              # rive douce le long de l'eau (lac, rivière)…
LARGEUR_RIVE_M = 22.0              # … sur cette largeur…
PENTE_FLANC_DEG = 30.0             # … puis flanc de vallée (sous les 35° où la végétation tient encore)


def _profil_berge(distance_rivage: np.ndarray) -> np.ndarray:
    """Élévation (m) au-dessus du fond à une distance (m) du bord de la pièce d'eau creusée."""
    d = np.maximum(0.0, distance_rivage)
    rive = np.minimum(d, LARGEUR_RIVE_M) * math.tan(math.radians(PENTE_RIVE_DEG))
    return rive + np.maximum(0.0, d - LARGEUR_RIVE_M) * math.tan(math.radians(PENTE_FLANC_DEG))


def _distance_rivage(elevation_m: float) -> float:
    """Inverse de `_profil_berge` : distance (m) au bord du fond où la berge atteint `elevation_m`."""
    rive_max = LARGEUR_RIVE_M * math.tan(math.radians(PENTE_RIVE_DEG))
    if elevation_m <= rive_max:
        return elevation_m / math.tan(math.radians(PENTE_RIVE_DEG))
    return LARGEUR_RIVE_M + (elevation_m - rive_max) / math.tan(math.radians(PENTE_FLANC_DEG))


def _profondeur_rel(A: float) -> float:
    """Profondeur d'eau en fraction de l'amplitude : 2 m ou 6 % de l'amplitude, jamais plus de sa moitié."""
    return min(max(2.0, 0.06 * A), 0.5 * A) / A
AMPLITUDE_NEIGE_M = 50.0             # un relief plus haut a des sommets enneigés
BUDGET_PAYSAGE = 1_000_000


# ── Outils ─────────────────────────────────────────────────────────────────────────────────────────
def _lisse(x: np.ndarray | float, a: float, b: float) -> np.ndarray:
    """smoothstep de a à b (0 avant a, 1 après b)."""
    t = np.clip((np.asarray(x, dtype=np.float64) - a) / (b - a), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _graine(*cles: Any) -> int:
    """Graine dérivée stable (indépendante du hachage aléatoire de Python)."""
    h = 2166136261
    for c in cles:
        for octet in str(c).encode("utf-8"):
            h = ((h ^ octet) * 16777619) & 0xFFFFFFFF
    return h


def maillage_brut(sommets: np.ndarray, faces: np.ndarray, normales: np.ndarray, uv: np.ndarray) -> trimesh.Trimesh:
    """Maillage prêt pour l'export (normales par sommet, UV en mètres) sans passer par `finaliser`."""
    m = trimesh.Trimesh(vertices=np.asarray(sommets, dtype=np.float64), faces=np.asarray(faces, dtype=np.int64),
                        vertex_normals=np.asarray(normales, dtype=np.float64), process=False)
    m.visual = TextureVisuals(uv=np.asarray(uv, dtype=np.float64))
    return m


def triangles_objet(objet: Objet) -> int:
    return int(sum(len(p.maillage.faces) for p in objet.parties if p.maillage is not None))


# ── Silhouettes provisoires ────────────────────────────────────────────────────────────────────────
def _moyenne(intervalle: tuple[float, float]) -> float:
    return 0.5 * (float(intervalle[0]) + float(intervalle[1]))


def objet_provisoire(categorie: str, graine: int = 0, options: dict | None = None) -> Objet:
    """Silhouette simple d'une catégorie du vocabulaire, aux dimensions moyennes (ou demandées).

    Repère local (voir `monde.ir`) : centre de l'emprise au sol, face vers +Z. Matériaux : ceux du
    vocabulaire (emplacements de `CATEGORIES[c]["materiaux"]`), remplaçables par options["materiaux"].
    Volontairement léger (quelques dizaines de triangles) : c'est un remplaçant de mise au point.
    """
    options = dict(options or {})
    spec = voc.categorie(categorie)
    rng = np.random.default_rng(_graine("provisoire", categorie, graine))
    L = float(options.get("largeur") or _moyenne(spec["largeur"]))
    P = float(options.get("profondeur") or _moyenne(spec["profondeur"]))
    H = float(options.get("hauteur") or _moyenne(spec["hauteur"]))
    mats = dict(spec["materiaux"])
    mats.update(options.get("materiaux") or {})
    style = options.get("style")
    parties: list[Partie] = []

    def ajoute(m: trimesh.Trimesh, emplacement: str, nom: str = "") -> None:
        cle = mats.get(emplacement) or next(iter(mats.values()))
        parties.append(Partie(m, cle, nom or emplacement))

    if categorie == "arbre":
        from monde.meubles import ANGLE_OR, _murray_partage, _tube_organique

        style = style or spec["styles"][0]
        if "largeur" not in options:          # houppier proportionné à la hauteur dans la fourchette
            t = (H - spec["hauteur"][0]) / max(1e-6, spec["hauteur"][1] - spec["hauteur"][0])
            L = spec["largeur"][0] + float(np.clip(t, 0, 1)) * (spec["largeur"][1] - spec["largeur"][0])
            if style == "conifere":
                L *= 0.6
            P = L
        r_tronc = max(0.08, 0.020 * H)
        if style == "conifere":
            ajoute(_tube_organique([(0, 0, 0), (0.02 * H, 0.45 * H, 0), (0, 0.92 * H, 0)],
                                   [r_tronc * 1.15, r_tronc * 0.65, r_tronc * 0.16],
                                   sections=7, flare_amp=0.35), "tronc")
            grappes_c = []
            y_bas_c = min(0.04, 0.012 * H)
            for et in range(10):
                frac = et / 9.0
                y_et = y_bas_c + frac * (0.91 * H - y_bas_c)
                r_et = max(0.14, (L * 0.52) * (1.05 - 0.85 * (frac ** 0.88)))
                for kb in range(5):
                    ang = et * ANGLE_OR + kb * (2.0 * math.pi / 5.0)
                    ca, sa = math.cos(ang), math.sin(ang)
                    cx, cz = r_et * 0.48 * ca, r_et * 0.48 * sa
                    r_c = max(0.24, 0.72 * r_et)
                    for tilt in (0.48, -0.48):
                        dir_r = np.array([ca, -0.35 * (1.0 - 0.7 * frac), sa])
                        lat_r = np.array([-sa, 0.0, ca])
                        up_r = np.array([-ca * 0.25, 0.90, -sa * 0.25]) * tilt
                        p_c = np.array([cx, max(0.03, y_et - 0.08 * r_et * (1.0 - frac)), cz])
                        d_v = np.array([
                            p_c - lat_r * r_c * 0.85 - dir_r * r_c * 0.45,
                            p_c + lat_r * r_c * 0.85 - dir_r * r_c * 0.45,
                            p_c + lat_r * r_c * 0.65 + dir_r * r_c * 0.85 - up_r * r_c * 0.4,
                            p_c - lat_r * r_c * 0.65 + dir_r * r_c * 0.85 - up_r * r_c * 0.4,
                        ])
                        carte = trimesh.Trimesh(vertices=d_v, faces=[[0, 1, 2], [0, 2, 3]], process=False)
                        carte.visual = trimesh.visual.TextureVisuals(uv=np.array([[0, 0], [1, 0], [1, 1], [0, 1]]))
                        grappes_c.append(carte)
            tous_c = g.fusionner(grappes_c)
            lo_y_c = float(tous_c.bounds[0][1])
            tous_c = g.translation(tous_c, 0.0, y_bas_c - lo_y_c, 0.0)
            ajoute(tous_c, "feuillage")
        elif style == "palmier":
            pts_p = [(0.08 * H * (i / 5.0) ** 2, (i / 5.0) * 0.88 * H, 0.0) for i in range(6)]
            rads_p = [r_tronc * (1.25 - 0.45 * (i / 5.0)) for i in range(6)]
            ajoute(_tube_organique(pts_p, rads_p, sections=7, flare_amp=0.3), "tronc")
            som = np.array(pts_p[-1])
            palmes = []
            for k in range(10):
                ang = k * ANGLE_OR
                d_h = np.array([math.cos(ang), 0.0, math.sin(ang)])
                lat = np.array([-math.sin(ang), 0.0, math.cos(ang)])
                pts_v, f_p, uv_p = [], [], []
                lf = L * 0.5
                for si in range(5):
                    tf = si / 4.0
                    c_p = som + d_h * (tf * lf) + np.array([0.0, (0.28 * tf - 0.42 * tf * tf) * lf, 0.0])
                    w = lf * 0.18 * math.sin(math.pi * max(0.08, tf * 0.92))
                    pts_v.extend([c_p - lat * w, c_p + lat * w])
                    uv_p.extend([[0.38, 0.36 + 0.28 * tf], [0.62, 0.36 + 0.28 * tf]])
                for si in range(4):
                    b = 2 * si
                    f_p.extend([[b, b + 1, b + 3], [b, b + 3, b + 2]])
                pm = trimesh.Trimesh(vertices=np.asarray(pts_v), faces=np.asarray(f_p), process=False)
                pm.visual = trimesh.visual.TextureVisuals(uv=np.asarray(uv_p))
                palmes.append(pm)
            ajoute(g.fusionner(palmes), "feuillage")
        else:
            haut_tronc = (0.42 if style == "bouleau" else 0.36) * H
            lean = 0.04 * H
            ajoute(_tube_organique([(0, 0, 0), (0.4 * lean, 0.5 * haut_tronc, 0.2 * lean), (lean, haut_tronc, 0)],
                                   [r_tronc * 1.25, r_tronc * 0.85, r_tronc * 0.50], sections=8, flare_amp=0.4), "tronc")
            ry = 0.5 * (H - haut_tronc)
            yc = haut_tronc + ry
            r_brs = _murray_partage(r_tronc * 0.50, 4, rng)
            branches_p = []
            sommets_br = []
            for kb in range(4):
                az = kb * ANGLE_OR
                d_b = np.array([0.75 * math.cos(az), 0.66, 0.75 * math.sin(az)])
                p0_b = np.array([lean, haut_tronc * 0.92, 0.0])
                p1_b = p0_b + d_b * np.array([L * 0.32, ry * 1.1, P * 0.32])
                branches_p.append(_tube_organique([p0_b, p1_b], [r_brs[kb], r_brs[kb] * 0.45], sections=5))
                sommets_br.append(p1_b)
            ajoute(g.fusionner(branches_p), "tronc")
            # 24 grappes phyllotaxiques de 2 ailettes croisées (~192 tris << 1500)
            cartes = []
            centre_f = np.array([lean, yc, 0.0])
            for ig in range(24):
                t_g = (ig + 0.5) / 24.0
                yu = 1.0 - 1.8 * t_g
                rs = math.sqrt(max(0.0, 1.0 - yu * yu))
                ang = ig * ANGLE_OR
                rad_g = (0.55 + 0.45 * ((ig * 0.618) % 1.0)) * rs
                pt = centre_f + np.array([0.42 * L * rad_g * math.cos(ang), 0.85 * ry * yu, 0.42 * P * rad_g * math.sin(ang)])
                rc = max(0.28, 0.22 * min(L, P))
                for ax_rot in (0.0, 1.4):
                    c_a, s_a = math.cos(ang + ax_rot), math.sin(ang + ax_rot)
                    u_c = np.array([c_a, 0.25, s_a])
                    v_c = np.array([-s_a * 0.5, 0.85, c_a * 0.5])
                    vs_ = np.array([pt - rc * u_c - rc * v_c, pt + rc * u_c - rc * v_c,
                                    pt + rc * u_c + rc * v_c, pt - rc * u_c + rc * v_c])
                    cm = trimesh.Trimesh(vertices=vs_, faces=[[0, 1, 2], [0, 2, 3]], process=False)
                    cm.visual = trimesh.visual.TextureVisuals(uv=np.array([[0, 0], [1, 0], [1, 1], [0, 1]]))
                    cartes.append(cm)
            ajoute(g.fusionner(cartes), "feuillage")
        # Garantir lo[1] == 0.0 exactement même avec empattement racinaire sur tronc incliné
        lo_a = min(float(p.maillage.bounds[0][1]) for p in parties)
        if abs(lo_a) > 1e-9:
            for p_a in parties:
                p_a.maillage = g.translation(p_a.maillage, dy=-lo_a)
    elif categorie == "buisson":
        from monde.meubles import ANGLE_OR
        cartes_b = []
        # 6 sous-lobes irréguliers ancrés bas (zéro sphère creuse) dans next(iter(mats))
        lobes = [
            (np.array([0.28 * L * math.cos(k * ANGLE_OR), (0.32 + 0.14 * (k % 3)) * H, 0.28 * P * math.sin(k * ANGLE_OR)]),
             max(0.16, 0.34 * min(L, P, H)))
            for k in range(6)
        ] + [(np.array([0.0, 0.62 * H, 0.0]), max(0.18, 0.38 * min(L, P, H)))]
        for idx_l, (c_l, rc) in enumerate(lobes):
            for ig in range(5):
                ang = (idx_l * 1.1 + ig) * ANGLE_OR
                yu = -0.35 + 0.35 * (ig % 4)
                off = np.array([0.45 * rc * math.cos(ang), 0.35 * rc * yu, 0.45 * rc * math.sin(ang)])
                pt = c_l + off
                pt[1] = max(0.10 * H, pt[1])
                for ax_rot in (0.0, 1.05, 2.09):
                    c_a, s_a = math.cos(ang + ax_rot), math.sin(ang + ax_rot)
                    u_c = np.array([c_a, 0.28, s_a])
                    v_c = np.array([-s_a * 0.52, 0.84, c_a * 0.52])
                    vs_ = np.array([pt - rc * u_c - rc * v_c, pt + rc * u_c - rc * v_c,
                                    pt + rc * u_c + rc * v_c, pt - rc * u_c + rc * v_c])
                    cm = trimesh.Trimesh(vertices=vs_, faces=[[0, 1, 2], [0, 2, 3]], process=False)
                    cm.visual = trimesh.visual.TextureVisuals(uv=np.array([[0, 0], [1, 0], [1, 1], [0, 1]]))
                    cartes_b.append(cm)
        m_b = g.fusionner(cartes_b)
        ajoute(g.translation(m_b, dy=-float(m_b.bounds[0][1])), next(iter(mats)))
    elif categorie == "rocher":
        from monde.meubles import ANGLE_OR
        base_r = trimesh.creation.icosphere(subdivisions=3, radius=1.0)
        vu = base_r.vertices.copy()
        n_pl = 14
        ki = np.arange(n_pl) + 0.5
        yg = 1.0 - 2.0 * ki / n_pl
        rg = np.sqrt(np.maximum(0.0, 1.0 - yg * yg))
        phg = ki * ANGLE_OR + float(rng.uniform(0.0, 6.28))
        g_p = np.column_stack([rg * np.cos(phg), yg, rg * np.sin(phg)])
        hp = rng.uniform(0.76, 1.04, size=n_pl)
        ratio = np.minimum(hp[None, :] / np.maximum(vu @ g_p.T, 1e-3), 2.2)
        mmin = ratio.min(axis=1, keepdims=True)
        r_poly = mmin[:, 0] - np.log(np.exp(-20.0 * (ratio - mmin)).sum(axis=1)) / 20.0
        fbm = sum(np.sin(vu @ (rng.normal(size=3) * (2.4 * (2 ** o))) + float(rng.uniform(0, 6.28))) / (2 ** o)
                  for o in range(3)) * 0.10
        v_r = vu * np.clip(r_poly * (1.0 + fbm), 0.35, 1.4)[:, None]
        v_r[:, 1] = np.maximum(v_r[:, 1], float(np.quantile(v_r[:, 1], 0.18)))
        lo_r, hi_r = v_r.min(axis=0), v_r.max(axis=0)
        v_r[:, 0] = (v_r[:, 0] - 0.5 * (lo_r[0] + hi_r[0])) * (L / max(float(hi_r[0] - lo_r[0]), 1e-6))
        v_r[:, 1] = (v_r[:, 1] - lo_r[1]) * (H / max(float(hi_r[1] - lo_r[1]), 1e-6))
        v_r[:, 2] = (v_r[:, 2] - 0.5 * (lo_r[2] + hi_r[2])) * (P / max(float(hi_r[2] - lo_r[2]), 1e-6))
        ajoute(g.finaliser(trimesh.Trimesh(vertices=v_r, faces=base_r.faces, process=True), lissage_deg=32.0),
               next(iter(mats)))
    elif categorie == "voiture":
        garde = 0.18 * H
        ajoute(g.boite(L, 0.42 * H, P, y=garde), "carrosserie", "caisse")
        ajoute(g.boite(L * 0.86, 0.36 * H, P * 0.5, y=garde + 0.42 * H, z=-0.06 * P), "vitres", "habitacle")
        for sx in (-1, 1):
            for sz in (-1, 1):
                x, z = sx * (L / 2.0 - 0.08), sz * (P / 2.0 - 0.75)
                ajoute(g.segment((x - 0.1 * sx, 0.32, z), (x + 0.1 * sx, 0.32, z), 0.32, sections=8), "pneus", "roue")
    elif categorie == "lampadaire_rue":
        r = 0.07
        ajoute(g.cylindre(r, H, sections=8), "mat")
        porte = min(1.2, max(0.4, P * 2.0))
        ajoute(g.segment((0, H - 0.05, 0), (0, H - 0.05, porte), 0.04, sections=6), "mat", "crosse")
        ajoute(g.boite(0.35, 0.18, 0.5, y=H - 0.3, z=porte), "lanterne")
    elif categorie == "banc_public":
        ajoute(g.boite(L, 0.08, P * 0.65, y=0.42, z=0.05 * P), "lattes", "assise")
        ajoute(g.boite(L, 0.4, 0.06, y=0.5, z=-P / 2.0 + 0.05), "lattes", "dossier")
        for sx in (-1, 1):
            ajoute(g.boite(0.07, 0.42, P * 0.7, x=sx * (L / 2.0 - 0.15)), "structure", "pied")
    elif categorie == "poubelle_rue":
        ajoute(g.cylindre(L / 2.0, H, sections=10), "structure")
    elif categorie == "fontaine":
        from monde.meubles import _revolution_modulee
        r = L / 2.0
        h_em = 0.14
        h_b = 0.56
        r_b = r * 0.82
        r_i = max(0.28, r_b - 0.18)
        profil_b = [
            (0.0, 0.0), (r, 0.0), (r, 0.07), (r * 0.91, 0.07), (r * 0.91, h_em),
            (r_b + 0.02, h_em), (r_b, h_b - 0.05), (r_b + 0.04, h_b - 0.02),
            (r_b + 0.03, h_b), (r_i, h_b), (r_i, h_em + 0.04), (0.0, h_em + 0.04),
        ]
        ajoute(g.finaliser(g.revolution(profil_b, sections=24), lissage_deg=38.0), "structure", "bassin")
        ajoute(g.cylindre(r_i - 0.01, 0.02, y=h_b - 0.12, sections=24), "eau")
        h_col = max(h_b + 0.15, H * 0.62)
        profil_c = [
            (0.0, h_em + 0.04), (r_i * 0.25, h_em + 0.04), (r_i * 0.20, h_em + 0.16),
            (0.14, h_em + 0.22), (0.12, h_col - 0.16), (0.18, h_col - 0.06), (0.0, h_col - 0.06),
        ]
        ajoute(_revolution_modulee(profil_c, sections=24, amp_ang=0.06, n_cannelures=12,
                                   y_lo=h_em + 0.22, y_hi=h_col - 0.18), "structure", "colonne")
        r2 = min(r_i * 0.48, 0.85)
        profil_v = [
            (0.0, h_col - 0.08), (r2 * 0.25, h_col - 0.08), (r2 * 0.95, h_col + 0.08),
            (r2, h_col + 0.16), (r2 * 0.88, h_col + 0.16), (0.0, h_col + 0.02),
        ]
        ajoute(_revolution_modulee(profil_v, sections=24, amp_ang=-0.05, n_cannelures=12,
                                   y_lo=h_col - 0.06, y_hi=h_col + 0.10), "structure", "vasque")
        ajoute(g.cylindre(r2 * 0.86, 0.015, y=h_col + 0.08, sections=20), "eau")
        ajoute(g.revolution([(0.0, h_col + 0.02), (0.08, h_col + 0.02), (0.05, H - 0.12),
                             (0.09, H - 0.08), (0.0, H)], sections=16), "structure", "fleuron")
    elif categorie == "parasol":
        ajoute(g.cylindre(0.03, H, sections=6), "mat")
        ajoute(g.tronc_de_cone(L / 2.0, 0.05, 0.45, y=H - 0.45, sections=10), "toile")
    elif categorie == "feu_tricolore":
        ajoute(g.cylindre(0.06, H, sections=8), "mat")
        ajoute(g.boite(0.3, 0.9, 0.25, y=H - 0.9), "feux")
    elif categorie == "panneau":
        ajoute(g.cylindre(0.035, H, sections=6), "mat")
        ajoute(g.boite(L, L, 0.04, y=H - L), "plaque")
    elif categorie == "abribus":
        ajoute(g.boite(L, 0.08, P, y=H - 0.08), "toit")
        ajoute(g.boite(L, H - 0.1, 0.03, z=-P / 2.0 + 0.05), "parois")
        for sx in (-1, 1):
            ajoute(g.boite(0.08, H - 0.08, 0.08, x=sx * (L / 2.0 - 0.05), z=-P / 2.0 + 0.05), "structure", "poteau")
    elif categorie == "table_pique_nique":
        ajoute(g.boite(L, 0.06, P * 0.5, y=H - 0.06), "structure", "plateau")
        for sz in (-1, 1):
            ajoute(g.boite(L, 0.05, 0.3, y=0.42, z=sz * P * 0.38), "structure", "banc")
    elif categorie == "transat":
        ajoute(g.boite(L, 0.08, P * 0.7, y=0.3, z=0.15 * P), "toile", "assise")
        ajoute(g.boite(L, 0.08, P * 0.35, y=0.3, z=-0.3 * P), "toile", "dossier")
    else:
        ajoute(g.boite(L, H, P), next(iter(mats)))
    return Objet(nom=f"{categorie}_{graine}", categorie=categorie, parties=parties, largeur=L, profondeur=P,
                 hauteur=H, meta={"provisoire": True, "style": style})


# ── Échantillonnage de Poisson (Bridson) ───────────────────────────────────────────────────────────
def poisson_disque(x0: float, z0: float, x1: float, z1: float, rayon: float, graine: int = 0,
                   essais: int = 24, maximum: int = 200_000) -> np.ndarray:
    """Points (n, 2) dans [x0, x1] × [z0, z1] deux à deux distants d'au moins `rayon` (Bridson 2007)."""
    rng = np.random.default_rng(graine)
    cellule = rayon / math.sqrt(2.0)
    nx, nz = max(1, int(math.ceil((x1 - x0) / cellule))), max(1, int(math.ceil((z1 - z0) / cellule)))
    grille = -np.ones((nx, nz), dtype=np.int64)
    points: list[tuple[float, float]] = []
    actifs: list[int] = []
    r2 = rayon * rayon

    def ajoute(p: tuple[float, float]) -> None:
        i, j = int((p[0] - x0) / cellule), int((p[1] - z0) / cellule)
        grille[min(i, nx - 1), min(j, nz - 1)] = len(points)
        actifs.append(len(points))
        points.append(p)

    ajoute((float(rng.uniform(x0, x1)), float(rng.uniform(z0, z1))))
    while actifs and len(points) < maximum:
        k = int(rng.integers(len(actifs)))
        px, pz = points[actifs[k]]
        angles = rng.uniform(0.0, 2.0 * math.pi, essais)
        rayons = rayon * np.sqrt(rng.uniform(1.0, 4.0, essais))
        trouve = False
        for a, r in zip(angles, rayons):
            qx, qz = px + r * math.cos(a), pz + r * math.sin(a)
            if not (x0 <= qx < x1 and z0 <= qz < z1):
                continue
            i, j = int((qx - x0) / cellule), int((qz - z0) / cellule)
            ok = True
            for ii in range(max(0, i - 2), min(nx, i + 3)):
                for jj in range(max(0, j - 2), min(nz, j + 3)):
                    v = grille[ii, jj]
                    if v >= 0:
                        dx, dz = points[v][0] - qx, points[v][1] - qz
                        if dx * dx + dz * dz < r2:
                            ok = False
                            break
                if not ok:
                    break
            if ok:
                ajoute((qx, qz))
                trouve = True
                break
        if not trouve:
            actifs[k] = actifs[-1]
            actifs.pop()
    return np.asarray(points, dtype=np.float64).reshape(-1, 2)


@dataclass
class Espece:
    """Une entrée de végétation : catégorie, style (ou None), densité par hectare."""
    categorie: str
    style: str | None
    densite_ha: float
    options: dict = field(default_factory=dict)


def _especes(liste: Iterable) -> list[Espece]:
    sortie = []
    for e in liste:
        if isinstance(e, Espece):
            sortie.append(e)
        else:
            cat, style, densite = e[:3]
            sortie.append(Espece(cat, style, float(densite), dict(e[3]) if len(e) > 3 else {}))
    return sortie


def variantes(espece: Espece, nombre: int, fabrique: Fabrique, graine: int) -> list[Objet]:
    """`nombre` variantes d'une espèce, hauteurs réparties dans la fourchette du vocabulaire."""
    spec = voc.categorie(espece.categorie)
    lo, hi = spec["hauteur"]
    lo = float(espece.options.get("hauteur_min", lo))
    hi = float(espece.options.get("hauteur_max", hi))
    sortie = []
    for k in range(nombre):
        t = (k + 0.5) / nombre
        opts = {kk: v for kk, v in espece.options.items() if kk not in ("hauteur_min", "hauteur_max")}
        if espece.style:
            opts["style"] = espece.style
        opts.setdefault("hauteur", round(lo + t * (hi - lo), 2))
        sortie.append(fabrique(espece.categorie, _graine(graine, espece.categorie, espece.style, k), opts))
    return sortie


def _surface_acceptee(domaine: BaseGeometry, accepter, pente_deg, graine: int, echantillons: int = 6000) -> float:
    """Surface (m²) du domaine où les filtres acceptent un objet : semis uniforme sur la boîte englobante."""
    from shapely import contains_xy

    x0, z0, x1, z1 = domaine.bounds
    rng = np.random.default_rng(_graine(graine, "semis"))
    p = rng.uniform((x0, z0), (x1, z1), size=(echantillons, 2))
    ok = contains_xy(domaine, p[:, 0], p[:, 1])
    if accepter is not None:
        ok &= np.asarray(accepter(p[:, 0], p[:, 1]), dtype=bool)
    if pente_deg is not None:
        ok &= np.asarray(pente_deg(p[:, 0], p[:, 1])) <= PENTE_MAX_VEGETATION_DEG
    return float(ok.mean()) * (x1 - x0) * (z1 - z0)


def disperser_positions(domaine: BaseGeometry | tuple[float, float, float, float], especes: Iterable, *,
                        graine: int = 0, accepter: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None,
                        pente_deg: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None,
                        obstacles: Sequence[tuple[float, float, float]] = (),
                        largeurs: dict[tuple[str, str | None], float] | None = None) -> list[dict[str, Any]]:
    """Positions seules (sans géométrie) : pour chaque espèce, {"espece", "points" (n, 2), "voulu", "largeur"}.

    - densité par hectare de chaque espèce, rapportée à la surface ACCEPTÉE du domaine ;
    - Poisson-disque (Bridson) au rayon 0,6 × l'espacement moyen, puis tirage au nombre voulu ;
    - `accepter(x, z) -> bool[]` exclut des points (eau, allées, neige…), `pente_deg` les pentes > 35° ;
    - les grandes espèces d'abord ; une plus petite ne se pose pas sur l'emprise d'une plus grande ;
    - `obstacles` : disques (x, z, rayon) interdits ; `largeurs` : emprise par (catégorie, style), sinon la
      largeur moyenne du vocabulaire.
    """
    from shapely import contains_xy
    from scipy.spatial import cKDTree

    especes = _especes(especes)
    if isinstance(domaine, tuple):
        domaine = g.rectangle_xz(*domaine)
    if domaine.is_empty or domaine.area < 1.0 or not especes:
        return []
    x0, z0, x1, z1 = domaine.bounds
    jeux = []
    for e in especes:
        largeur = (largeurs or {}).get((e.categorie, e.style))
        if largeur is None:
            spec = voc.categorie(e.categorie)
            largeur = max(_moyenne(spec["largeur"]), _moyenne(spec["profondeur"]))
            if e.style == "conifere":
                largeur *= 0.6
        jeux.append((e, float(largeur)))
    jeux.sort(key=lambda j: -j[1])
    surface_acceptee = _surface_acceptee(domaine, accepter, pente_deg, graine)
    places_xy: list[np.ndarray] = [np.asarray([[o[0], o[1]] for o in obstacles], dtype=np.float64).reshape(-1, 2)]
    places_r: list[np.ndarray] = [np.asarray([o[2] for o in obstacles], dtype=np.float64)]
    sortie = []
    for e, largeur in jeux:
        espacement = math.sqrt(10_000.0 / max(e.densite_ha, 1e-6))
        rayon = max(0.45 * largeur, 0.6 * espacement)
        pts = poisson_disque(x0, z0, x1, z1, rayon, _graine(graine, "poisson", e.categorie, e.style))
        if len(pts):
            pts = pts[contains_xy(domaine, pts[:, 0], pts[:, 1])]
        if len(pts) and accepter is not None:
            pts = pts[np.asarray(accepter(pts[:, 0], pts[:, 1]), dtype=bool)]
        if len(pts) and pente_deg is not None:
            pts = pts[np.asarray(pente_deg(pts[:, 0], pts[:, 1])) <= PENTE_MAX_VEGETATION_DEG]
        tous_xy = np.vstack(places_xy)
        tous_r = np.concatenate(places_r)
        est_mineral = voc.categorie(e.categorie)["groupe"] == "mineral"
        # Anti-collision réelle : emprise pleine pour rochers/minéraux afin qu'aucun buisson ne s'y emboîte
        garde = (0.72 if est_mineral else 0.25) * largeur
        if len(pts) and len(tous_xy):
            arbre = cKDTree(tous_xy)
            voisins = arbre.query_ball_point(pts, r=garde + float(tous_r.max(initial=0.0)))
            ok = np.ones(len(pts), dtype=bool)
            for i, liste in enumerate(voisins):
                for j in liste:
                    if np.hypot(*(pts[i] - tous_xy[j])) < garde + tous_r[j]:
                        ok[i] = False
                        break
            pts = pts[ok]
        voulu = int(round(e.densite_ha * surface_acceptee / 10_000.0))
        rng = np.random.default_rng(_graine(graine, "choix", e.categorie, e.style))
        if len(pts) > voulu:
            pts = pts[np.sort(rng.choice(len(pts), voulu, replace=False))]
        sortie.append({"espece": e, "points": pts.reshape(-1, 2), "voulu": voulu, "largeur": largeur})
        places_xy.append(pts.reshape(-1, 2))
        places_r.append(np.full(len(pts), 0.72 * largeur if est_mineral else garde))
    return sortie


def disperser(domaine: BaseGeometry | tuple[float, float, float, float], especes: Iterable, *,
              fabrique: Fabrique = objet_provisoire, graine: int = 0,
              hauteur: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None,
              accepter: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None,
              pente_deg: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None,
              obstacles: Sequence[tuple[float, float, float]] = (), nb_variantes: int = 6,
              budget_triangles: int | None = None, y: float = 0.0) -> tuple[list[Instance], dict[str, Any]]:
    """Disperse des objets par Poisson-disque (voir `disperser_positions`) et les fabrique.

    `hauteur(x, z)` pose chaque objet sur le relief, au plus bas de son emprise (jamais en l'air), les
    minéraux enfoncés d'un quart de leur hauteur ; `nb_variantes` objets par espèce sont fabriqués puis
    réutilisés ; si le total dépasse `budget_triangles`, éclaircissement uniforme (rapporté).
    Retourne (instances, rapport).
    """
    especes = _especes(especes)
    rapport: dict[str, Any] = {"especes": [], "eclaircissement": 1.0}
    if not especes:
        return [], rapport
    jeux = {}
    for e in especes:
        objets = variantes(e, nb_variantes, fabrique, _graine(graine, "variantes"))
        jeux[(e.categorie, e.style)] = (objets, float(np.mean([triangles_objet(o) for o in objets])),
                                        float(np.mean([max(o.largeur, o.profondeur) for o in objets])))
    positions = disperser_positions(domaine, especes, graine=graine, accepter=accepter, pente_deg=pente_deg,
                                    obstacles=obstacles, largeurs={k: v[2] for k, v in jeux.items()})
    tirages = []
    for p in positions:
        e = p["espece"]
        objets, tri, largeur = jeux[(e.categorie, e.style)]
        tirages.append([e, objets, largeur, tri, p["points"], p["voulu"]])

    total = sum(len(t[4]) * t[3] for t in tirages)
    if budget_triangles is not None and total > budget_triangles > 0:
        f = budget_triangles / total
        rapport["eclaircissement"] = round(f, 4)
        for t in tirages:
            rng = np.random.default_rng(_graine(graine, "eclaircir", t[0].categorie, t[0].style))
            garder = int(math.floor(len(t[4]) * f))
            t[4] = t[4][np.sort(rng.choice(len(t[4]), garder, replace=False))] if garder < len(t[4]) else t[4]

    instances: list[Instance] = []
    for e, objets, largeur, tri, pts, voulu in tirages:
        rng = np.random.default_rng(_graine(graine, "pose", e.categorie, e.style))
        if not len(pts):
            rapport["especes"].append({"categorie": e.categorie, "style": e.style, "voulu": voulu, "pose": 0})
            continue
        choix = rng.integers(len(objets), size=len(pts))
        lacets = rng.uniform(0.0, 2.0 * math.pi, len(pts))
        if hauteur is not None:
            r = 0.3 * largeur
            echant = [hauteur(pts[:, 0] + dx, pts[:, 1] + dz) for dx, dz in ((0, 0), (r, 0), (-r, 0), (0, r), (0, -r))]
            sol = np.min(np.vstack(echant), axis=0)
        else:
            sol = np.full(len(pts), float(y))
        mineral = voc.categorie(e.categorie)["groupe"] == "mineral"
        for (px, pz), k, lacet, ys in zip(pts, choix, lacets, sol):
            o = objets[int(k)]
            enfoncement = 0.06 + (0.25 * o.hauteur if mineral else 0.0)
            instances.append(Instance(o, Pose(float(px), float(pz), float(lacet), float(ys) - enfoncement),
                                      meta={"categorie": e.categorie, "style": e.style}))
        rapport["especes"].append({"categorie": e.categorie, "style": e.style, "voulu": voulu, "pose": int(len(pts)),
                                   "triangles_par_objet": round(tri, 1)})
    rapport["triangles"] = int(sum(triangles_objet(i.objet) for i in instances))
    return instances, rapport


# ── Relief ─────────────────────────────────────────────────────────────────────────────────────────
def champ_fractal(n: int, taille: float, longueur_onde: float, graine: int, pente_spectrale: float = 2.0) -> np.ndarray:
    """Champ (n, n) périodique dans [0, 1] : spectre de puissance culminant à 1/longueur_onde, décroissant
    en k^-pente au-delà (fractal), coupé en k² en deçà (pas de bosse plus large que la longueur d'onde)."""
    rng = np.random.default_rng(graine)
    k = np.fft.fftfreq(n, d=taille / n)
    kx, kz = np.meshgrid(k, k, indexing="ij")
    kr = np.hypot(kx, kz)
    k0 = 1.0 / max(longueur_onde, 1e-6)
    rel = np.where(kr > 0, kr / k0, 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        puissance = np.where(rel < 1.0, rel ** 2, rel ** (-pente_spectrale - 1.0))
    puissance[0, 0] = 0.0
    phase = rng.uniform(0.0, 2.0 * math.pi, (n, n))
    spectre = np.sqrt(puissance) * np.exp(1j * phase)
    champ = np.real(np.fft.ifft2(spectre))
    champ -= champ.min()
    return champ / max(float(champ.max()), 1e-12)


def eroder(h: np.ndarray, pas: float, iterations: int = 40, talus_deg: float = 40.0, taux: float = 0.25) -> np.ndarray:
    """Érosion thermique : là où la pente vers un voisin dépasse le talus, une part de l'excès descend."""
    h = h.copy()
    seuil = math.tan(math.radians(talus_deg)) * pas
    for _ in range(iterations):
        apport = np.zeros_like(h)
        for axe, dec in ((0, 1), (0, -1), (1, 1), (1, -1)):
            voisin = np.roll(h, dec, axis=axe)
            exces = h - voisin - seuil
            transfert = np.where(exces > 0, taux * 0.25 * exces, 0.0)
            apport -= transfert
            apport += np.roll(transfert, -dec, axis=axe)
        h += apport
    return h


def _flou(h: np.ndarray, passes: int = 1) -> np.ndarray:
    for _ in range(passes):
        h = (4 * h + np.roll(h, 1, 0) + np.roll(h, -1, 0) + np.roll(h, 1, 1) + np.roll(h, -1, 1)) / 8.0
    return h


class Relief:
    """Hauteur du terrain : `relief(x, z) -> y` (vectorisé, interpolation bilinéaire de la grille), pente
    en degrés, niveau de l'eau (None sans eau) et test « dans l'eau »."""

    def __init__(self, hauteurs: np.ndarray, taille: float, niveau_eau: float | None, amplitude: float):
        self.h = hauteurs                       # (n+1, n+1), indice [i, j] ↔ (x, z)
        self._h_base = hauteurs.copy()
        self.taille = float(taille)
        self.n = hauteurs.shape[0] - 1
        self.pas = self.taille / self.n
        self.niveau_eau = niveau_eau
        self.amplitude = float(amplitude)
        gx, gz = np.gradient(hauteurs, self.pas)
        self._pente = np.degrees(np.arctan(np.hypot(gx, gz)))
        self._terrassements: list[tuple[float, float, float, float, float]] = []

    def _bilineaire(self, grille: np.ndarray, x, z) -> np.ndarray:
        x = np.asarray(x, dtype=np.float64)
        z = np.asarray(z, dtype=np.float64)
        u = np.clip((x + self.taille / 2.0) / self.pas, 0.0, self.n - 1e-9)
        v = np.clip((z + self.taille / 2.0) / self.pas, 0.0, self.n - 1e-9)
        i, j = np.floor(u).astype(int), np.floor(v).astype(int)
        fu, fv = u - i, v - j
        return ((1 - fu) * (1 - fv) * grille[i, j] + fu * (1 - fv) * grille[i + 1, j]
                + (1 - fu) * fv * grille[i, j + 1] + fu * fv * grille[i + 1, j + 1])

    def __call__(self, x, z) -> np.ndarray:
        terrassements = getattr(self, "_terrassements", ())
        base = getattr(self, "_h_base", self.h) if terrassements else self.h
        val = self._bilineaire(base, x, z)
        if terrassements:
            xa = np.asarray(x, dtype=np.float64)
            za = np.asarray(z, dtype=np.float64)
            for cx, cz, r_plat, r_rac, h_plat in terrassements:
                t = _lisse(np.hypot(xa - cx, za - cz), r_plat, r_rac)
                val = (1.0 - t) * h_plat + t * val
        return val

    def hauteur_maillage(self, x, z) -> np.ndarray:
        """Évaluation barycentrique exacte sur la triangulation diagonale ((a,d,c),(a,c,b)) exportée par `maillage_terrain`."""
        xa = np.asarray(x, dtype=np.float64)
        za = np.asarray(z, dtype=np.float64)
        u = np.clip((xa + self.taille / 2.0) / self.pas, 0.0, self.n - 1e-9)
        v = np.clip((za + self.taille / 2.0) / self.pas, 0.0, self.n - 1e-9)
        i, j = np.floor(u).astype(int), np.floor(v).astype(int)
        fu, fv = u - i, v - j
        h = self.h
        t1 = (1.0 - fv) * h[i, j] + (fv - fu) * h[i, j + 1] + fu * h[i + 1, j + 1]
        t2 = (1.0 - fu) * h[i, j] + (fu - fv) * h[i + 1, j] + fv * h[i + 1, j + 1]
        return np.where(fv >= fu, t1, t2)

    def pente_deg(self, x, z) -> np.ndarray:
        return self._bilineaire(self._pente, x, z)

    def dans_eau(self, x, z, marge: float = 0.3) -> np.ndarray:
        if self.niveau_eau is None:
            return np.zeros(np.shape(np.asarray(x)), dtype=bool)
        return self(x, z) < self.niveau_eau + marge


def terrasser_emprise(relief: Relief, cx: float, cz: float, rayon_plat: float, rayon_raccord: float,
                      *, hauteur_cible: float | None = None) -> float:
    """Aplanit localement le relief sur un disque de rayon `rayon_plat` avec raccord C¹ doux
    jusqu'à `rayon_raccord`, puis met à jour `relief.h` et la carte de pente `relief._pente`."""
    h_plat = float(relief(cx, cz)) if hauteur_cible is None else float(hauteur_cible)
    if relief.niveau_eau is not None and hauteur_cible is None:
        h_plat = max(h_plat, float(relief.niveau_eau) + 0.35)
    xs = -relief.taille / 2.0 + relief.pas * np.arange(relief.n + 1)
    X, Z = np.meshgrid(xs, xs, indexing="ij")
    r = np.hypot(X - float(cx), Z - float(cz))
    r_rac = max(float(rayon_raccord), float(rayon_plat) + 1e-3)
    t = _lisse(r, float(rayon_plat), r_rac)
    relief.h = (1.0 - t) * h_plat + t * relief.h
    gx, gz = np.gradient(relief.h, relief.pas)
    relief._pente = np.degrees(np.arctan(np.hypot(gx, gz)))
    if not hasattr(relief, "_terrassements"):
        relief._terrassements = []
    relief._terrassements.append((float(cx), float(cz), float(rayon_plat), r_rac, h_plat))
    return h_plat


def _courbe_traversante(rng: np.random.Generator, taille: float, n: int = 64) -> np.ndarray:
    """Courbe sinueuse (n, 2) qui traverse le carré [-taille/2, taille/2]² d'un bord à l'autre."""
    angle = rng.uniform(0.0, math.pi)
    d = np.array([math.cos(angle), math.sin(angle)])
    perp = np.array([-d[1], d[0]])
    t = np.linspace(-0.75, 0.75, n) * taille
    amp1, amp2 = rng.uniform(0.06, 0.12) * taille, rng.uniform(0.02, 0.05) * taille
    ph1, ph2 = rng.uniform(0, 2 * math.pi, 2)
    lam = rng.uniform(0.8, 1.3) * taille
    decalage = rng.uniform(-0.12, 0.12) * taille
    off = decalage + amp1 * np.sin(2 * math.pi * t / lam + ph1) + amp2 * np.sin(2 * math.pi * t / (lam / 2.7) + ph2)
    return t[:, None] * d[None, :] + off[:, None] * perp[None, :]


def _distance_polyligne(px: np.ndarray, pz: np.ndarray, courbe: np.ndarray) -> np.ndarray:
    a, b = courbe[:-1], courbe[1:]
    ab = b - a
    long2 = np.maximum((ab ** 2).sum(axis=1), 1e-12)
    p = np.stack([px.ravel(), pz.ravel()], axis=1)
    meilleur = np.full(len(p), np.inf)
    for k in range(len(a)):
        t = np.clip(((p - a[k]) @ ab[k]) / long2[k], 0.0, 1.0)
        proj = a[k] + t[:, None] * ab[k]
        meilleur = np.minimum(meilleur, np.hypot(*(p - proj).T))
    return meilleur.reshape(px.shape)


def relief_carre(taille: float, relief: str, *, eau: str = "aucune", graine: int = 0,
                 pas: float | None = None) -> tuple[Relief, dict[str, Any]]:
    """Grille de hauteurs d'un carré de `taille` m centré sur l'origine, eau creusée, dans [0, amplitude]."""
    if relief not in voc.RELIEFS:
        raise KeyError(f"relief hors vocabulaire : {relief!r}")
    if eau not in ("aucune", "lac", "riviere", "mer"):
        raise KeyError(f"type d'eau inconnu : {eau!r}")
    rel = voc.RELIEFS[relief]
    A, lam = float(rel["amplitude"]), float(rel["longueur_onde"])
    pas = float(pas or np.clip(taille / 200.0, 0.75, 2.5))
    n = int(math.ceil(taille / pas))
    pas = taille / n
    rng = np.random.default_rng(_graine("relief", relief, eau, graine))
    # Champ périodique sur une période plus grande que le carré (la périodicité ne se voit pas).
    periode_n = n * 2
    base = champ_fractal(periode_n, taille * 2.0, lam, int(rng.integers(1 << 31)), pente_spectrale=2.4)
    raideur = A / lam
    part_cretes = float(np.clip(raideur * 1.2, 0.0, 0.35))
    if part_cretes > 0.0:
        # Crêtes : un champ lisse replié (|2c - 1|) puis adouci, pour des arêtes sans dents de scie.
        c = champ_fractal(periode_n, taille * 2.0, lam * 1.3, int(rng.integers(1 << 31)), pente_spectrale=2.6)
        cretes = _flou(1.0 - np.abs(2.0 * c - 1.0), 3)
        base = (1.0 - part_cretes) * base + part_cretes * (cretes - cretes.min()) / max(np.ptp(cretes), 1e-9)
    hm = base * A
    hm = eroder(hm, pas, iterations=int(30 + 80 * part_cretes), talus_deg=34.0)
    hm = _flou(hm, 2)
    h0 = hm[: n + 1, : n + 1]
    h0 = (h0 - h0.min()) / max(float(np.ptp(h0)), 1e-9)       # [0, 1]
    xs = np.linspace(-taille / 2.0, taille / 2.0, n + 1)
    X, Z = np.meshgrid(xs, xs, indexing="ij")
    info: dict[str, Any] = {"amplitude": A, "longueur_onde": lam, "pas": pas, "eau": eau, "part_cretes": part_cretes}
    fond, niveau = -0.18, None          # fond de mer (fraction d'amplitude sous le plus bas)
    h = h0
    if eau == "lac":
        flou = h0.copy()
        for _ in range(int(max(2, 0.08 * n))):
            flou = _flou(flou)
        interieur = (np.abs(X) < 0.28 * taille) & (np.abs(Z) < 0.28 * taille)
        idx = np.unravel_index(np.argmin(np.where(interieur, flou, np.inf)), flou.shape)
        cx, cz = X[idx], Z[idx]
        R = math.sqrt(PARTS_EAU["lac"] * taille * taille / math.pi)
        ang = np.arctan2(Z - cz, X - cx)
        ph = rng.uniform(0, 2 * math.pi, 3)
        Ra = R * (1.0 + 0.16 * np.sin(2 * ang + ph[0]) + 0.1 * np.sin(3 * ang + ph[1]) + 0.06 * np.sin(5 * ang + ph[2]))
        r = np.hypot(X - cx, Z - cz)
        prof = _profondeur_rel(A)
        fond = float(h0.min()) - prof                 # sous tout le relief non creusé : seul le lac inonde
        # Le rivage (berge au niveau de l'eau) tombe exactement sur le contour Ra visé.
        h = _flou(np.minimum(h0, fond + _profil_berge(r - Ra + _distance_rivage(0.6 * prof * A)) / A), 2)
        niveau = fond + 0.6 * prof
        info["lac"] = {"centre": (float(cx), float(cz)), "rayon": float(R)}
    elif eau == "riviere":
        # Une rivière suit le fond des vallées : parmi plusieurs tracés possibles, le plus bas en moyenne.
        demi = max(6.0, PARTS_EAU["riviere"] * taille / 2.0)
        grossier = slice(None, None, max(1, n // 60))
        candidats = [_courbe_traversante(rng, taille, n=32) for _ in range(16)]
        cotes = [float(h0[grossier, grossier][_distance_polyligne(X[grossier, grossier], Z[grossier, grossier], c)
                                               < demi].mean()) for c in candidats]
        courbe = candidats[int(np.argmin(cotes))]
        d = _distance_polyligne(X, Z, courbe)
        prof = _profondeur_rel(A)
        # Fond sous TOUT le relief non creusé : seule la rivière demandée inonde.
        fond = float(h0.min()) - prof
        h = _flou(np.minimum(h0, fond + _profil_berge(d - demi + _distance_rivage(0.6 * prof * A)) / A), 2)
        niveau = fond + 0.6 * prof
        info["riviere"] = {"demi_largeur": float(demi), "courbe": courbe.tolist()}
    elif eau == "mer":
        angle = rng.uniform(0.0, 2 * math.pi)
        s = (X * math.cos(angle) + Z * math.sin(angle)) / taille            # [-0.7, 0.7]
        t_long = (-X * math.sin(angle) + Z * math.cos(angle)) / taille
        ph = rng.uniform(0, 2 * math.pi, 2)
        # Trait de côte : le quantile de s qui donne la part de mer visée, ondulé le long du rivage.
        cote = float(np.quantile(s, PARTS_EAU["mer"])) + 0.035 * np.sin(2 * math.pi * 1.3 * t_long + ph[0]) \
            + 0.02 * np.sin(2 * math.pi * 3.1 * t_long + ph[1])
        sp = s - cote                                                        # > 0 : terre
        terre = h0 * _lisse(sp, 0.0, 0.45) + 0.03
        w = _lisse(sp, -0.3, 0.04)                                          # plateau immergé en pente douce
        h = (fond * 1.6) * (1 - w) + terre * w
        niveau = 0.0
        info["mer"] = {"direction": float(angle)}
    hmin, hmax = float(h.min()), float(h.max())
    echelle = A / max(hmax - hmin, 1e-9)
    hauteurs = (h - hmin) * echelle
    niveau_m = None if niveau is None else (niveau - hmin) * echelle
    info["niveau_eau"] = niveau_m
    return Relief(hauteurs, taille, niveau_m, A), info


# ── Maillage du terrain ────────────────────────────────────────────────────────────────────────────
def _materiaux_faces(relief: Relief, biome: str, eau: str, rng: np.random.Generator) -> np.ndarray:
    """Matériau de chaque cellule (n, n) : biome, roche sur forte pente, neige en altitude, rivage."""
    spec = voc.BIOMES[biome]
    n = relief.n
    h = relief.h
    hc = 0.25 * (h[:-1, :-1] + h[1:, :-1] + h[:-1, 1:] + h[1:, 1:])
    pente = 0.25 * (relief._pente[:-1, :-1] + relief._pente[1:, :-1] + relief._pente[:-1, 1:] + relief._pente[1:, 1:])
    bruit = champ_fractal(n, relief.taille, max(8.0, relief.taille / 12.0), int(rng.integers(1 << 31)))
    mats = np.full((n, n), spec["sol"], dtype=object)
    A = relief.amplitude
    rel = (hc - h.min()) / max(A, 1e-9)
    roche = pente > (36.0 + 4.5 * (bruit - 0.5))
    roche = ndimage.binary_closing(roche, structure=np.ones((3, 3), dtype=bool))
    mats[roche] = "roche"
    if A >= AMPLITUDE_NEIGE_M:
        neige = (rel > 0.74 + 0.06 * (bruit - 0.5)) & (pente < 48.0)
        neige = ndimage.binary_closing(neige, structure=np.ones((3, 3), dtype=bool)) & (pente < 50.0)
        mats[neige] = "neige"
    if relief.niveau_eau is not None:
        lv = relief.niveau_eau
        bande = (2.2 if eau == "mer" else 0.9) + 0.6 * (bruit - 0.5)
        rivage = (hc < lv + bande) & (pente < 30.0)
        mats[rivage] = "sable" if eau == "mer" else "gravier"
        seuil_fond = lv - (0.05 if eau == "mer" else 1.35)
        mats[hc < seuil_fond] = "sable" if eau == "mer" else "terre"
    return mats


def maillage_terrain(relief: Relief, biome: str, eau: str = "aucune", graine: int = 0,
                     jupe: bool = True) -> list[Partie]:
    """Parties du sol (une par matériau) et jupe latérale ; normales du gradient ; UV = (x, -z) en mètres."""
    if biome not in voc.BIOMES:
        raise KeyError(f"biome hors vocabulaire : {biome!r}")
    rng = np.random.default_rng(_graine("sol", biome, graine))
    n, T = relief.n, relief.taille
    xs = np.linspace(-T / 2.0, T / 2.0, n + 1)
    X, Z = np.meshgrid(xs, xs, indexing="ij")
    H = relief.h
    gx, gz = np.gradient(H, relief.pas)
    normales = np.stack([-gx, np.ones_like(H), -gz], axis=-1)
    normales /= np.linalg.norm(normales, axis=-1, keepdims=True)
    sommets = np.stack([X, H, Z], axis=-1).reshape(-1, 3)
    normales = normales.reshape(-1, 3)
    uv = np.stack([X.ravel(), -Z.ravel()], axis=1)
    idx = np.arange((n + 1) * (n + 1)).reshape(n + 1, n + 1)
    a, b, c, d = idx[:-1, :-1], idx[1:, :-1], idx[1:, 1:], idx[:-1, 1:]
    # Orientation : normale vers +Y. (x vers +X = i, z vers +Z = j) : a(i,j) b(i+1,j) c(i+1,j+1) d(i,j+1)
    # le triangle (a, d, c) a une normale (d-a)×(c-a) = (+z)×(x+z) → +Y.
    tri1 = np.stack([a, d, c], axis=-1)
    tri2 = np.stack([a, c, b], axis=-1)
    mats = _materiaux_faces(relief, biome, eau, rng)
    parties = []
    for cle in sorted(set(mats.ravel().tolist())):
        masque = mats == cle
        faces = np.vstack([tri1[masque], tri2[masque]])
        utilises, inverse = np.unique(faces.ravel(), return_inverse=True)
        parties.append(Partie(maillage_brut(sommets[utilises], inverse.reshape(-1, 3), normales[utilises], uv[utilises]),
                              cle, f"sol_{cle}"))
    if jupe:
        base = float(H.min()) - max(2.0, 0.1 * relief.amplitude)
        morceaux = []
        bords = [(H[:, 0], X[:, 0], Z[:, 0], (0.0, -1.0)), (H[:, -1], X[:, -1], Z[:, -1], (0.0, 1.0)),
                 (H[0, :], X[0, :], Z[0, :], (-1.0, 0.0)), (H[-1, :], X[-1, :], Z[-1, :], (1.0, 0.0))]
        for hb, xb, zb, (nx, nz) in bords:
            m = len(hb)
            haut = np.stack([xb, hb, zb], axis=1)
            bas = np.stack([xb, np.full(m, base), zb], axis=1)
            v = np.vstack([haut, bas])
            f = []
            for k in range(m - 1):
                f += [[k, k + 1, m + k + 1], [k, m + k + 1, m + k]]
            f = np.asarray(f)
            # Orientation : la normale doit regarder vers l'extérieur (nx, 0, nz).
            n0 = np.cross(v[f[0, 1]] - v[f[0, 0]], v[f[0, 2]] - v[f[0, 0]])
            if n0[0] * nx + n0[2] * nz < 0:
                f = f[:, ::-1]
            s = xb * (-nz) + zb * nx
            uvj = np.column_stack([np.concatenate([s, s]), np.concatenate([hb, np.full(m, base)])])
            morceaux.append(maillage_brut(v, f, np.tile([nx, 0.0, nz], (2 * m, 1)), uvj))
        parties.append(Partie(g.fusionner(morceaux), "terre", "jupe"))
    return parties


def _champ_ondulations_eau(X: np.ndarray, Z: np.ndarray, H_sol: np.ndarray, lv: float,
                          taille: float, pas: float, amplitude_ondes: float | None,
                          graine: int) -> tuple[np.ndarray, np.ndarray]:
    """Champ de hauteurs et normales d'ondes Gerstner 6 directions non colinéaires,
    strictement atténuées à 0 sur le rivage (`H_sol >= lv`)."""
    prof = np.maximum(0.0, lv - H_sol)
    prof_max = float(prof.max())
    if prof_max <= 1e-6 or (amplitude_ondes is not None and amplitude_ondes <= 0.0):
        y = np.full_like(X, lv, dtype=np.float64)
        nrm = np.zeros((*X.shape, 3), dtype=np.float64)
        nrm[..., 1] = 1.0
        return y, nrm

    if amplitude_ondes is None:
        amp = min(0.11, max(0.028, 0.048 * math.sqrt(prof_max)), 0.22 * prof_max)
    else:
        amp = min(float(amplitude_ondes), 0.35 * prof_max)

    d_rive = max(0.35, min(1.8, 0.50 * prof_max))
    atten = _lisse(prof, 0.02, d_rive)

    rng = np.random.default_rng(_graine("ondes_eau", graine))
    ph = rng.uniform(0.0, 2.0 * math.pi, 6)
    lam_base = max(5.0 * pas, 0.045 * taille)
    modes = (
        (lam_base, 0.24, 0.18, ph[0]),
        (0.81 * lam_base, 0.21, 0.78, ph[1]),
        (0.66 * lam_base, 0.17, -0.52, ph[2]),
        (0.54 * lam_base, 0.15, 1.38, ph[3]),
        (0.45 * lam_base, 0.13, -1.18, ph[4]),
        (0.37 * lam_base, 0.10, 2.04, ph[5]),
    )
    onde = np.zeros_like(X, dtype=np.float64)
    for lam_m, w_m, th_m, ph_m in modes:
        phase_m = (2.0 * math.pi / lam_m) * (X * math.cos(th_m) + Z * math.sin(th_m)) + ph_m
        onde += w_m * (np.sin(phase_m) + 0.16 * np.sin(2.0 * phase_m) + 0.04 * np.cos(3.0 * phase_m))

    Y = lv + atten * amp * onde
    Y = np.where(prof > 0.0, np.maximum(Y, H_sol + 0.02 * prof), lv)
    Y = np.where(prof <= 0.0, lv, Y)

    gx, gz = np.gradient(Y, pas)
    nrm = np.stack([-gx, np.ones_like(Y), -gz], axis=-1)
    normes = np.linalg.norm(nrm, axis=-1, keepdims=True)
    nrm /= np.maximum(normes, 1e-9)
    nrm[prof <= 0.0] = (0.0, 1.0, 0.0)
    return Y, nrm


def maillage_eau(relief: Relief, *, pas_facteur: int = 1, amplitude_ondes: float | None = None,
                 graine: int = 0) -> trimesh.Trimesh | None:
    """Surface d'eau ondulée découpée exactement sur le contour de niveau `H == lv` (Marching Squares
    triangulaire par dichotomie bilinéaire : 0 % de sommets eau sur terre sèche, zéro dent de scie)."""
    if relief.niveau_eau is None:
        return None
    lv = float(relief.niveau_eau)
    k = max(1, int(pas_facteur))
    if k == 1 and relief.n > 320:
        k = 2
    n = relief.n // k
    H = relief.h
    Hk = H[: n * k + 1: k, : n * k + 1: k]
    T = relief.taille
    pas = relief.pas * k
    S = lv - Hk
    mini = np.minimum.reduce([Hk[:-1, :-1], Hk[1:, :-1], Hk[:-1, 1:], Hk[1:, 1:]])
    if not (mini < lv).any():
        return None
    xs = -T / 2.0 + pas * np.arange(n + 1)
    X, Z = np.meshgrid(xs, xs, indexing="ij")
    Y, norm_grille = _champ_ondulations_eau(X, Z, Hk, lv, T, pas, amplitude_ondes, graine)

    idx = np.arange((n + 1) * (n + 1)).reshape(n + 1, n + 1)
    a, b, c, d = idx[:-1, :-1], idx[1:, :-1], idx[1:, 1:], idx[:-1, 1:]
    t1 = np.stack([a, d, c], -1).reshape(-1, 3)
    t2 = np.stack([a, c, b], -1).reshape(-1, 3)
    tous_tri = np.vstack([t1, t2])

    S_flat = S.ravel()
    sommets_grille = np.stack([X, Y, Z], -1).reshape(-1, 3)
    nrms_grille = norm_grille.reshape(-1, 3)

    # Garder uniquement les triangles avec au moins un coin immergé (`S > 0`)
    S_tri = S_flat[tous_tri]
    humide = S_tri > 0.0
    nb_humide = humide.sum(axis=1)
    actifs = tous_tri[nb_humide > 0]
    hum_act = humide[nb_humide > 0]
    cnt_act = nb_humide[nb_humide > 0]

    # Séparer les triangles 100 % immergés des triangles de rivage à découper exactement sur `H == lv`
    plein_mask = cnt_act == 3
    tri_pleins = actifs[plein_mask]

    verts_list: list[np.ndarray] = [sommets_grille]
    nrms_list: list[np.ndarray] = [nrms_grille]
    # Cache d'arête (u, v) -> nouvel indice sommet exactement sur `rel(x, z) == lv`
    edge_cache: dict[tuple[int, int], int] = {}
    next_vid = len(sommets_grille)
    clip_tris: list[list[int]] = []

    def _crossing(u: int, v: int) -> int:
        nonlocal next_vid
        cle = (u, v) if u < v else (v, u)
        if cle in edge_cache:
            return edge_cache[cle]
        su, sv = float(S_flat[u]), float(S_flat[v])
        pu, pv = sommets_grille[u], sommets_grille[v]
        # S'assurer que `lo` est côté humide (`s > 0`) et `hi` côté sec (`s <= 0`)
        if su > 0.0:
            p_w, p_d = pu, pv
        else:
            p_w, p_d = pv, pu
        # Dichotomie exacte à 18 pas sur `relief.hauteur_maillage(x, z) == lv`
        # (correspond exactement aux triangles plans exportés du terrain : 0 % sous le sol)
        cible_lv = lv - 0.0025 if float(relief.hauteur_maillage(p_w[0], p_w[2])) < lv - 0.0025 else lv - 1e-4
        t_lo, t_hi = 0.0, 1.0
        for _ in range(18):
            tm = 0.5 * (t_lo + t_hi)
            qx = p_w[0] + tm * (p_d[0] - p_w[0])
            qz = p_w[2] + tm * (p_d[2] - p_w[2])
            if float(relief.hauteur_maillage(qx, qz)) <= cible_lv:
                t_lo = tm
            else:
                t_hi = tm
        t_use = t_lo
        qx = p_w[0] + t_use * (p_d[0] - p_w[0])
        qz = p_w[2] + t_use * (p_d[2] - p_w[2])
        verts_list.append(np.array([[qx, lv, qz]], dtype=np.float64))
        nrms_list.append(np.array([[0.0, 1.0, 0.0]], dtype=np.float64))
        vid = next_vid
        next_vid += 1
        edge_cache[cle] = vid
        return vid

    rivage_tris = actifs[~plein_mask]
    rivage_hum = hum_act[~plein_mask]
    rivage_cnt = cnt_act[~plein_mask]
    for tri, hm, cnt in zip(rivage_tris, rivage_hum, rivage_cnt):
        i0, i1, i2 = int(tri[0]), int(tri[1]), int(tri[2])
        h0, h1, h2 = bool(hm[0]), bool(hm[1]), bool(hm[2])
        if cnt == 1:
            # Fait tourner pour avoir `w` en position 0 : (w, d1, d2)
            if h1:
                w, d1, d2 = i1, i2, i0
            elif h2:
                w, d1, d2 = i2, i0, i1
            else:
                w, d1, d2 = i0, i1, i2
            q1 = _crossing(w, d1)
            q2 = _crossing(d2, w)
            clip_tris.append([w, q1, q2])
        else:
            # cnt == 2 : fait tourner pour avoir `d` en position 2 : (w1, w2, d)
            if not h0:
                w1, w2, d_ = i1, i2, i0
            elif not h1:
                w1, w2, d_ = i2, i0, i1
            else:
                w1, w2, d_ = i0, i1, i2
            q1 = _crossing(w2, d_)
            q2 = _crossing(d_, w1)
            clip_tris.append([w1, w2, q1])
            clip_tris.append([w1, q1, q2])

    tous_sommets = np.vstack(verts_list)
    toutes_nrms = np.vstack(nrms_list)
    faces = np.vstack([tri_pleins, np.asarray(clip_tris, dtype=np.int64)]) if clip_tris else tri_pleins
    utilises, inverse = np.unique(faces.ravel(), return_inverse=True)
    v = tous_sommets[utilises].copy()
    h_tri_v = relief.hauteur_maillage(v[:, 0], v[:, 2])
    sous_sol = v[:, 1] < h_tri_v + 0.002
    if sous_sol.any():
        v[sous_sol, 1] = np.maximum(lv, h_tri_v[sous_sol] + 0.002)
    surface = maillage_brut(v, inverse.reshape(-1, 3), toutes_nrms[utilises], np.column_stack([v[:, 0], -v[:, 2]]))

    tranches = []
    fond = float(H.min()) - 0.5
    for i_bord, axe, signe in ((0, 1, -1.0), (n - 1, 1, 1.0), (0, 0, -1.0), (n - 1, 0, 1.0)):
        j_b = 0 if signe < 0 else n
        for kk in range(n):
            if axe == 1:
                u_idx, v_idx = int(idx[kk, j_b]), int(idx[kk + 1, j_b])
            else:
                u_idx, v_idx = int(idx[j_b, kk]), int(idx[j_b, kk + 1])
            su, sv = float(S_flat[u_idx]), float(S_flat[v_idx])
            if su <= 0.0 and sv <= 0.0:
                continue
            pu, pv = sommets_grille[u_idx], sommets_grille[v_idx]
            if su > 0.0 and sv > 0.0:
                p0_v, p1_v = pu, pv
            else:
                c_vid = _crossing(u_idx, v_idx)
                pc = tous_sommets[c_vid]
                p0_v, p1_v = (pu, pc) if su > 0.0 else (pc, pv)
            nrm = (0.0, signe) if axe == 1 else (signe, 0.0)
            v4 = np.array([
                [p0_v[0], p0_v[1], p0_v[2]],
                [p1_v[0], p1_v[1], p1_v[2]],
                [p1_v[0], fond, p1_v[2]],
                [p0_v[0], fond, p0_v[2]],
            ])
            f = np.array([[0, 1, 2], [0, 2, 3]])
            n0 = np.cross(v4[1] - v4[0], v4[2] - v4[0])
            if n0[0] * nrm[0] + n0[2] * nrm[1] < 0:
                f = f[:, ::-1]
            s_uv = v4[:, 0] * (-nrm[1]) + v4[:, 2] * nrm[0]
            tranches.append(maillage_brut(v4, f, np.tile([nrm[0], 0.0, nrm[1]], (4, 1)),
                                          np.column_stack([s_uv, v4[:, 1]])))
    return g.fusionner([surface, *tranches])


def terrain(taille: float, relief: str, biome: str, *, eau: str = "aucune", graine: int = 0,
            fabrique: Fabrique = objet_provisoire, budget_triangles: int = BUDGET_PAYSAGE,
            vegetation: bool = True, amplitude_ondes: float | None = None,
            relief_existant: Relief | None = None,
            obstacles: Sequence[tuple[float, float, float]] = ()) -> tuple[Noeud, Relief]:
    """Paysage complet d'un carré de `taille` m : (nœud racine, relief) ; `relief(x, z) -> y`.

    Nœuds (tous en fusion) : « sol » (une primitive par matériau + jupe), « eau », « vegetation ».
    """
    if biome not in voc.BIOMES:
        raise KeyError(f"biome hors vocabulaire : {biome!r}")
    rel = relief_existant if relief_existant is not None else relief_carre(taille, relief, eau=eau, graine=graine)[0]
    sol = Noeud("sol", parties=maillage_terrain(rel, biome, eau, graine), fusion=True)
    enfants = [sol]
    tri_fixes = sum(len(p.maillage.faces) for p in sol.parties)
    m_eau = maillage_eau(rel, amplitude_ondes=amplitude_ondes, graine=graine)
    if m_eau is not None:
        enfants.append(Noeud("eau", parties=[Partie(m_eau, "eau", "eau")], fusion=True,
                             extras={"niveau": rel.niveau_eau}))
        tri_fixes += len(m_eau.faces)
    rapport_veg: dict[str, Any] = {}
    if vegetation:
        A = rel.amplitude
        hmin = float(rel.h.min())

        def accepter(x, z):
            ok = ~rel.dans_eau(x, z, marge=0.4)
            if A >= AMPLITUDE_NEIGE_M:             # limite des arbres : rien au-dessus des neiges
                ok &= (rel(x, z) - hmin) / A < 0.72
            return ok

        def hauteur_ancrage(x, z):
            return np.minimum(rel(x, z), rel.hauteur_maillage(x, z))

        especes = []
        for cat, style, densite in voc.BIOMES[biome]["vegetation"]:
            especes.append(Espece(cat, style, float(densite)))
        instances, rapport_veg = disperser((-taille / 2.0, -taille / 2.0, taille / 2.0, taille / 2.0), especes,
                                           fabrique=fabrique, graine=_graine("vegetation", graine), hauteur=hauteur_ancrage,
                                           accepter=accepter, pente_deg=rel.pente_deg, obstacles=obstacles,
                                           budget_triangles=max(0, budget_triangles - tri_fixes))
        enfants.append(Noeud("vegetation", instances=instances, fusion=True, extras={"rapport": rapport_veg}))
    racine = Noeud("paysage", enfants=enfants,
                   extras={"relief": relief, "biome": biome, "eau": eau, "taille": taille, "graine": graine,
                           "niveau_eau": rel.niveau_eau, "amplitude": rel.amplitude,
                           "triangles_fixes": int(tri_fixes)})
    return racine, rel


def _textures_eau_rivage(relief: Relief, resolution: int = 1024, eau: str = "lac",
                         graine: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Génère (RGBA sRGB, Normale tangente RGB) sur [-T/2, T/2]² selon la loi de Beer-Lambert en profondeur
    et 5 directions de rides capillaires croisées sans bandes parallèles ni aliasing."""
    res = int(max(1024, resolution))
    T = relief.taille
    coords = np.linspace(-T / 2.0, T / 2.0, res)
    X = np.broadcast_to(coords[None, :], (res, res))
    Z = np.broadcast_to(coords[:, None], (res, res))
    H_sol = relief.hauteur_maillage(X, Z)
    lv = float(relief.niveau_eau if relief.niveau_eau is not None else 0.0)
    prof = np.maximum(0.0, lv - H_sol)

    rng = np.random.default_rng(_graine("tex_eau", graine))
    ph = rng.uniform(0.0, 2.0 * math.pi, 6)
    rides_h = np.zeros((res, res), dtype=np.float64)
    min_lam = 4.5 * T / res
    for m, (lam, amp, ang) in enumerate((
        (3.4, 0.0072, 0.18),
        (2.6, 0.0062, 0.78),
        (1.9, 0.0052, -0.52),
        (1.45, 0.0042, 1.38),
        (1.08, 0.0032, -1.18),
        (0.80, 0.0024, 2.04),
    )):
        k = 2.0 * math.pi / max(lam, min_lam)
        phase_r = k * (X * math.cos(ang) + Z * math.sin(ang)) + ph[m]
        rides_h += amp * (np.sin(phase_r) + 0.16 * np.sin(2.0 * phase_r))
    atten = _lisse(prof, 0.0, 0.45)
    rides_h *= atten

    pas_px = T / res
    dh_du = np.gradient(rides_h, pas_px, axis=1)
    dh_dv = np.gradient(rides_h, pas_px, axis=0)
    nrm = np.stack([-dh_du, dh_dv, np.ones_like(rides_h)], axis=-1)
    nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True)
    normale_u8 = np.round((nrm * 0.5 + 0.5) * 255.0).astype(np.uint8)

    k_alpha = 0.95 if eau == "mer" else 1.05
    alpha = np.where(prof <= 0.0, 0.0, _lisse(prof, 0.0, 0.09) * 0.84 * (1.0 - np.exp(-k_alpha * prof)))
    alpha = np.clip(alpha, 0.0, 0.86)

    c_peu_prof = np.array([0.11, 0.30, 0.34] if eau == "mer" else [0.09, 0.25, 0.30], dtype=np.float64)
    c_profond = np.array([0.02, 0.09, 0.19] if eau == "mer" else [0.025, 0.11, 0.20], dtype=np.float64)
    t_abs = (1.0 - np.exp(-0.85 * prof))[..., None]
    rgb_lin = (1.0 - t_abs) * c_peu_prof[None, None, :] + t_abs * c_profond[None, None, :]
    rgb_lin *= (1.0 + 2.4 * rides_h[..., None])
    rgb_lin = np.clip(rgb_lin, 0.01, 0.90)
    rgb_srgb = np.where(rgb_lin <= 0.0031308, rgb_lin * 12.92,
                        1.055 * np.power(rgb_lin, 1.0 / 2.4) - 0.055)
    rgba = np.dstack([
        np.round(np.clip(rgb_srgb, 0.0, 1.0) * 255.0).astype(np.uint8),
        np.round(alpha * 255.0).astype(np.uint8),
    ])
    return rgba, normale_u8


def enrichir_eau_glb(chemin_glb: str | Path, relief: Relief, *, resolution: int = 1024,
                     eau: str = "lac", graine: int = 0,
                     animer_eau: bool = True, duree_eau: float = 2.4) -> dict[str, Any]:
    """Enrichit le matériau `eau` d'un GLB de paysage avec une texture RGBA Beer-Lambert graduée selon
    la profondeur du rivage, une carte de normales de rides capillaires 5-directions, les extensions
    `KHR_materials_ior` et `KHR_materials_transmission`, et 2 cibles en quadrature (`<= 4` pour f3d)."""
    import io
    from PIL import Image
    from monde import animation_gltf, glb_lecture

    if relief.niveau_eau is None:
        return {"ok": True, "eau_enrichie": False}
    chemin = Path(chemin_glb)
    gltf, binaire = animation_gltf._lire(chemin)
    mats = gltf.get("materials", [])
    eau_mats = {i for i, m in enumerate(mats) if m.get("name") == "eau"}
    if not eau_mats:
        return {"ok": True, "eau_enrichie": False}

    rgba, normale_u8 = _textures_eau_rivage(relief, resolution=max(1024, resolution), eau=eau, graine=graine)
    T = relief.taille
    lv = float(relief.niveau_eau)

    def _ajouter_png(arr: np.ndarray, mode: str, nom: str) -> int:
        tampon = io.BytesIO()
        Image.fromarray(arr, mode).save(tampon, "PNG")
        donnees = tampon.getvalue()
        while len(binaire) % 4:
            binaire.append(0)
        debut = len(binaire)
        binaire.extend(donnees)
        gltf.setdefault("bufferViews", []).append({"buffer": 0, "byteOffset": debut, "byteLength": len(donnees)})
        gltf.setdefault("images", []).append({
            "bufferView": len(gltf["bufferViews"]) - 1, "mimeType": "image/png", "name": nom
        })
        return len(gltf["images"]) - 1

    samplers = gltf.setdefault("samplers", [])
    samplers.append({"magFilter": 9729, "minFilter": 9729, "wrapS": 33071, "wrapT": 33071})
    i_samp = len(samplers) - 1
    i_img_col = _ajouter_png(rgba, "RGBA", "eau_rivage_rgba")
    i_img_nrm = _ajouter_png(normale_u8, "RGB", "eau_rides_normale")
    textures = gltf.setdefault("textures", [])
    textures.append({"source": i_img_col, "sampler": i_samp})
    i_tex_col = len(textures) - 1
    textures.append({"source": i_img_nrm, "sampler": i_samp})
    i_tex_nrm = len(textures) - 1

    primitives_mod = 0
    noeuds_eau: set[int] = set()
    meshes_animes: set[int] = set()
    lam_prog = max(3.5, 0.048 * T)
    k_prog = 2.0 * math.pi / lam_prog
    ang_prog = 0.25
    kx_p, kz_p = k_prog * math.cos(ang_prog), k_prog * math.sin(ang_prog)
    amp_prog = min(0.060, max(0.018, 0.026 * math.sqrt(max(float((lv - relief.h).max()), 0.1))))

    for meta in glb_lecture.primitives(gltf):
        if meta.get("materiau") not in eau_mats:
            continue
        i_mesh = int(meta["maillage"])
        i_noeud = int(meta["noeud"])
        prim = gltf["meshes"][i_mesh]["primitives"][meta["primitive"]]
        pos_w = glb_lecture.positions_monde(gltf, bytes(binaire), meta)
        uv = np.column_stack([
            np.clip((pos_w[:, 0] + T / 2.0) / T, 0.0, 1.0),
            np.clip((pos_w[:, 2] + T / 2.0) / T, 0.0, 1.0),
        ]).astype(np.float32)
        prim["attributes"]["TEXCOORD_0"] = animation_gltf._ajouter_accesseur(gltf, binaire, uv, "VEC2", False)
        primitives_mod += 1

        if animer_eau and i_mesh not in meshes_animes and "NORMAL" in prim["attributes"]:
            h_sol = relief.hauteur_maillage(pos_w[:, 0], pos_w[:, 2])
            prof = np.maximum(0.0, lv - h_sol)
            sur_dessus = (pos_w[:, 1] >= lv - 0.18) & (prof > 0.004)
            atten = np.where(sur_dessus, _lisse(prof, 0.004, 1.5), 0.0)
            marge_libre = np.maximum(0.0, pos_w[:, 1] - (h_sol + 0.002))
            amp_loc = np.minimum(np.minimum(amp_prog, 0.24 * prof) * atten, 0.85 * marge_libre)
            phase = kx_p * pos_w[:, 0] + kz_p * pos_w[:, 2]
            c_ph, s_ph = np.cos(phase), np.sin(phase)

            dp0 = np.zeros_like(pos_w, dtype=np.float32)
            dp1 = np.zeros_like(pos_w, dtype=np.float32)
            dp0[:, 1] = (amp_loc * c_ph).astype(np.float32)
            dp1[:, 1] = (amp_loc * s_ph).astype(np.float32)

            dn0 = np.zeros_like(pos_w, dtype=np.float32)
            dn1 = np.zeros_like(pos_w, dtype=np.float32)
            dn0[:, 0] = (amp_loc * kx_p * s_ph).astype(np.float32)
            dn0[:, 2] = (amp_loc * kz_p * s_ph).astype(np.float32)
            dn1[:, 0] = (-amp_loc * kx_p * c_ph).astype(np.float32)
            dn1[:, 2] = (-amp_loc * kz_p * c_ph).astype(np.float32)

            prim["targets"] = [
                {
                    "POSITION": animation_gltf._ajouter_accesseur(gltf, binaire, dp0, "VEC3", True),
                    "NORMAL": animation_gltf._ajouter_accesseur(gltf, binaire, dn0, "VEC3", False),
                },
                {
                    "POSITION": animation_gltf._ajouter_accesseur(gltf, binaire, dp1, "VEC3", True),
                    "NORMAL": animation_gltf._ajouter_accesseur(gltf, binaire, dn1, "VEC3", False),
                },
            ]
            mesh_obj = gltf["meshes"][i_mesh]
            mesh_obj["weights"] = [1.0, 0.0]
            mesh_obj.setdefault("extras", {})["targetNames"] = ["houle_cos", "houle_sin"]
            meshes_animes.add(i_mesh)
            noeuds_eau.add(i_noeud)
        elif animer_eau and prim.get("targets"):
            noeuds_eau.add(i_noeud)

    if animer_eau and noeuds_eau:
        n_cles = 25
        dur = round(float(max(0.5, duree_eau)), 4)
        t_arr = np.linspace(0.0, dur, n_cles, dtype=np.float32)
        ang = np.linspace(0.0, 2.0 * math.pi, n_cles)
        w_arr = np.stack([np.cos(ang), np.sin(ang)], axis=1).astype(np.float32)
        w_arr[0] = [1.0, 0.0]
        w_arr[-1] = [1.0, 0.0]
        i_t = animation_gltf._ajouter_accesseur(gltf, binaire, t_arr, "SCALAR", True)
        i_w = animation_gltf._ajouter_accesseur(gltf, binaire, w_arr.ravel(), "SCALAR", False)
        gltf.setdefault("animations", []).append({
            "name": "eau_vagues",
            "samplers": [{"input": i_t, "output": i_w, "interpolation": "LINEAR"}],
            "channels": [{"sampler": 0, "target": {"node": nd, "path": "weights"}} for nd in sorted(noeuds_eau)],
        })

    for i_m in eau_mats:
        mats[i_m] = {
            "name": "eau",
            "alphaMode": "BLEND",
            "doubleSided": True,
            "pbrMetallicRoughness": {
                "baseColorFactor": [1.0, 1.0, 1.0, 1.0],
                "baseColorTexture": {"index": i_tex_col},
                "metallicFactor": 0.0,
                "roughnessFactor": 0.24,
            },
            "normalTexture": {"index": i_tex_nrm, "scale": 0.65},
            "extensions": {
                "KHR_materials_transmission": {"transmissionFactor": 0.52},
                "KHR_materials_ior": {"ior": 1.333},
                "KHR_materials_specular": {"specularFactor": 0.38},
                "KHR_materials_volume": {
                    "thicknessFactor": 1.6 if eau != "mer" else 2.2,
                    "attenuationDistance": 1.4 if eau != "mer" else 1.8,
                    "attenuationColor": [0.06, 0.28, 0.44] if eau == "mer" else [0.10, 0.36, 0.48],
                },
            },
        }
    extensions = gltf.setdefault("extensionsUsed", [])
    for ext_nom in (
        "KHR_materials_transmission",
        "KHR_materials_ior",
        "KHR_materials_specular",
        "KHR_materials_volume",
    ):
        if ext_nom not in extensions:
            extensions.append(ext_nom)

    octets = animation_gltf._ecrire(chemin, gltf, binaire)
    return {
        "ok": True, "eau_enrichie": True, "eau_animee": bool(noeuds_eau),
        "primitives": primitives_mod, "octets": octets,
    }


def _hex_vers_lin(cle_mat: str) -> np.ndarray:
    hx = voc.MATERIAUX[cle_mat]["couleur"].lstrip("#")
    s = np.array([int(hx[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], dtype=np.float64)
    return np.where(s <= 0.04045, s / 12.92, np.power((s + 0.055) / 1.055, 2.4))


def enrichir_sol_continu_glb(chemin_glb: str | Path, relief: Relief, biome: str, *,
                             eau: str = "lac", graine: int = 0,
                             resolution: int = 1024) -> dict[str, Any]:
    """Remplace les frontières en escalier entre matériaux du terrain par une texture PBR splatée
    en continu (`1024×1024`) mélangeant en douceur rivage, herbe/terre, roche et neige selon la hauteur,
    la pente et du grain fBm multi-échelles (`<= 0.90` anti-blowout)."""
    import io
    from PIL import Image
    from monde import animation_gltf, glb_lecture

    chemin = Path(chemin_glb)
    gltf, binaire = animation_gltf._lire(chemin)
    nodes = gltf.get("nodes", [])

    # Repère les descendants du nœud `sol` (sans inclure `jupe` ni `eau` ni `vegetation`)
    parents: dict[int, int] = {}
    for ni, nd in enumerate(nodes):
        for ch in nd.get("children", []):
            parents[int(ch)] = ni

    def _est_dans_sol(ni: int) -> bool:
        cur: int | None = ni
        vu: set[int] = set()
        while cur is not None and cur not in vu:
            vu.add(cur)
            nm = str(nodes[cur].get("name") or "")
            if nm == "jupe" or nm.endswith("_jupe"):
                return False
            if nm == "sol" or nm.startswith("sol_"):
                return True
            cur = parents.get(cur)
        return False

    cibles = [
        meta for meta in glb_lecture.primitives(gltf)
        if _est_dans_sol(int(meta["noeud"]))
        and str(gltf["meshes"][meta["maillage"]].get("name") or "") != "jupe"
        and not str(gltf["meshes"][meta["maillage"]].get("name") or "").endswith("_jupe")
    ]
    if not cibles:
        return {"ok": True, "sol_continu": False}

    res = int(max(512, resolution))
    T = relief.taille
    coords = np.linspace(-T / 2.0, T / 2.0, res)
    X = np.broadcast_to(coords[None, :], (res, res))
    Z = np.broadcast_to(coords[:, None], (res, res))
    H = relief(X, Z)
    pente = relief.pente_deg(X, Z)

    # Bruit fBm continu multi-échelles (macro + grain minéral) sans couture
    bruit_macro = champ_fractal(res, T, max(8.0, T / 11.0), _graine("splat_macro", biome, graine), pente_spectrale=2.1)
    bruit_fin = champ_fractal(res, T, max(1.4, T / 65.0), _graine("splat_fin", biome, graine), pente_spectrale=1.9)
    bruit_micro = champ_fractal(res, T, max(0.55, T / 180.0), _graine("splat_micro", biome, graine), pente_spectrale=1.7)

    spec_b = voc.BIOMES[biome]
    sol_cle = spec_b["sol"]
    c_sol = _hex_vers_lin(sol_cle)
    c_herbe = _hex_vers_lin("herbe")
    c_mousse = np.array([0.070, 0.145, 0.042], dtype=np.float64)
    c_terre = _hex_vers_lin("terre")
    c_roche = np.array([0.215, 0.218, 0.225], dtype=np.float64)
    c_ardoise = np.array([0.115, 0.125, 0.145], dtype=np.float64)
    c_granit = np.array([0.305, 0.305, 0.312], dtype=np.float64)
    c_neige = np.minimum(_hex_vers_lin("neige"), 0.86)
    c_rivage = _hex_vers_lin("sable" if eau == "mer" else "gravier")
    c_fond = _hex_vers_lin("sable" if eau == "mer" else "terre")

    hmin = float(relief.h.min())
    A = relief.amplitude
    rel_h = (H - hmin) / max(A, 1e-9)

    # Sol végétal riche : sous-bois de conifères -> prairie alpine verte & mousse mêlées à l'humus (zéro mur brun)
    if sol_cle == "terre":
        herbe_mix = 0.56 * c_herbe[None, None, :] + 0.44 * c_mousse[None, None, :]
        w_prairie = _lisse(bruit_macro, 0.08, 0.46) * (1.0 - _lisse(rel_h, 0.45, 0.65))
        sol_base = (1.0 - w_prairie[..., None]) * c_terre[None, None, :] + w_prairie[..., None] * herbe_mix
    elif sol_cle == "herbe":
        sol_base = 0.82 * c_herbe[None, None, :] + 0.18 * c_mousse[None, None, :]
    else:
        sol_base = np.broadcast_to(c_sol[None, None, :], (*H.shape, 3))

    sol_var = sol_base * (0.78 + 0.34 * bruit_fin[..., None] + 0.18 * (bruit_micro[..., None] - 0.5))
    sol_var = 0.88 * sol_var + 0.12 * c_terre[None, None, :] * (0.82 + 0.32 * bruit_macro[..., None])

    # Parois rocheuses stratifiées gris-ardoise / granit fracturé + contraste géologique net + mousse de falaise
    w_ardoise = _lisse(bruit_fin, 0.32, 0.70)
    roche_base = (
        0.44 * c_roche[None, None, :]
        + 0.34 * (1.0 - w_ardoise[..., None]) * c_ardoise[None, None, :]
        + 0.22 * w_ardoise[..., None] * c_granit[None, None, :]
    )
    strate_geo = np.sin(H * 0.65 + 4.2 * bruit_macro + 1.8 * bruit_fin)
    fissure = 1.0 - 0.34 * _lisse(0.46 - bruit_fin, 0.0, 0.20)
    veine_claire = _lisse(bruit_micro, 0.66, 0.90) * 0.14
    roche_var = (
        roche_base * (0.72 + 0.30 * strate_geo[..., None] + 0.24 * (bruit_micro[..., None] - 0.5)) * fissure[..., None]
        + veine_claire[..., None] * c_granit[None, None, :]
    )
    lichen_mask = (1.0 - _lisse(rel_h, 0.36, 0.62)) * _lisse(bruit_macro, 0.42, 0.76) * (1.0 - _lisse(pente, 24.0, 38.0))
    roche_var = (1.0 - 0.38 * lichen_mask[..., None]) * roche_var + 0.38 * lichen_mask[..., None] * c_mousse[None, None, :]

    neige_var = c_neige[None, None, :] * (0.93 + 0.08 * (bruit_micro[..., None] - 0.5))
    riv_var = c_rivage[None, None, :] * (0.82 + 0.28 * bruit_micro[..., None] + 0.12 * (bruit_fin[..., None] - 0.5))
    fond_var = c_fond[None, None, :] * (0.80 + 0.24 * bruit_fin[..., None])

    # Poids C¹ lisses : affleurements rocheux dès 19-30° + étages d'éboulis en altitude
    pente_eff = pente + (12.0 * np.clip(rel_h - 0.18, 0.0, 1.0) if A >= AMPLITUDE_NEIGE_M else 0.0)
    w_roche = _lisse(pente_eff, 19.0 + 5.0 * (bruit_macro - 0.5), 30.0 + 5.0 * (bruit_macro - 0.5))
    if A >= AMPLITUDE_NEIGE_M:
        w_eboulis = _lisse(rel_h, 0.52 + 0.06 * (bruit_macro - 0.5), 0.66 + 0.06 * (bruit_macro - 0.5))
        w_roche = np.maximum(w_roche, 0.78 * w_eboulis)
    rgb_lin = (1.0 - w_roche[..., None]) * sol_var + w_roche[..., None] * roche_var

    if A >= AMPLITUDE_NEIGE_M:
        w_neige = (_lisse(rel_h, 0.68 + 0.07 * (bruit_macro - 0.5), 0.77 + 0.07 * (bruit_macro - 0.5))
                   * (1.0 - _lisse(pente, 42.0, 54.0)))
        rgb_lin = (1.0 - w_neige[..., None]) * rgb_lin + w_neige[..., None] * neige_var

    if relief.niveau_eau is not None:
        lv = float(relief.niveau_eau)
        bande = (2.2 if eau == "mer" else 0.70) + 0.45 * (bruit_macro - 0.5)
        w_riv = (1.0 - _lisse(H, lv + bande - 0.45, lv + bande + 0.45)) * (1.0 - _lisse(pente, 26.0, 35.0))
        seuil_f = lv - (0.05 if eau == "mer" else 1.35)
        w_fond = 1.0 - _lisse(H, seuil_f - 0.45, seuil_f + 0.45)
        # Liseré humide plus sombre au ras de l'eau (capillarité berge)
        w_humide = 1.0 - _lisse(H, lv + 0.05, lv + 0.40)
        riv_humide = riv_var * (1.0 - 0.30 * w_humide[..., None])
        plage_var = (1.0 - w_fond[..., None]) * riv_humide + w_fond[..., None] * fond_var
        rgb_lin = (1.0 - w_riv[..., None]) * rgb_lin + w_riv[..., None] * plage_var

    rgb_lin = np.clip(rgb_lin, 0.01, 0.89)
    rgb_srgb = np.where(rgb_lin <= 0.0031308, rgb_lin * 12.92,
                        1.055 * np.power(rgb_lin, 1.0 / 2.4) - 0.055)
    rgb_u8 = np.round(np.clip(rgb_srgb, 0.0, 1.0) * 255.0).astype(np.uint8)

    # Micro-relief normal map accentué pour lire strates et fractures à grande échelle
    pas_px = T / res
    micro_h = (
        0.10 * bruit_micro
        + 0.36 * bruit_fin * w_roche
        + 0.14 * strate_geo * w_roche
    )
    dx_n = np.gradient(micro_h, pas_px, axis=1)
    dz_n = np.gradient(micro_h, pas_px, axis=0)
    nrm_arr = np.stack([-dx_n, dz_n, np.ones_like(micro_h)], axis=-1)
    nrm_arr /= np.linalg.norm(nrm_arr, axis=-1, keepdims=True)
    nrm_u8 = np.round((nrm_arr * 0.5 + 0.5) * 255.0).astype(np.uint8)

    def _ajouter_png(arr: np.ndarray, nom: str) -> int:
        tampon = io.BytesIO()
        Image.fromarray(arr, "RGB").save(tampon, "PNG")
        donnees = tampon.getvalue()
        while len(binaire) % 4:
            binaire.append(0)
        debut = len(binaire)
        binaire.extend(donnees)
        gltf.setdefault("bufferViews", []).append({"buffer": 0, "byteOffset": debut, "byteLength": len(donnees)})
        gltf.setdefault("images", []).append({
            "bufferView": len(gltf["bufferViews"]) - 1, "mimeType": "image/png", "name": nom
        })
        return len(gltf["images"]) - 1

    samplers = gltf.setdefault("samplers", [])
    samplers.append({"magFilter": 9729, "minFilter": 9729, "wrapS": 33071, "wrapT": 33071})
    i_samp = len(samplers) - 1
    i_col = _ajouter_png(rgb_u8, "sol_splat_srgb")
    i_nrm = _ajouter_png(nrm_u8, "sol_splat_normale")
    textures = gltf.setdefault("textures", [])
    textures.append({"source": i_col, "sampler": i_samp})
    i_tex_col = len(textures) - 1
    textures.append({"source": i_nrm, "sampler": i_samp})
    i_tex_nrm = len(textures) - 1

    mats = gltf.setdefault("materials", [])
    mats.append({
        "name": "sol_continu",
        "alphaMode": "OPAQUE",
        "doubleSided": False,
        "pbrMetallicRoughness": {
            "baseColorFactor": [1.0, 1.0, 1.0, 1.0],
            "baseColorTexture": {"index": i_tex_col},
            "metallicFactor": 0.0,
            "roughnessFactor": 0.88,
        },
        "normalTexture": {"index": i_tex_nrm, "scale": 0.70},
    })
    i_mat_sol = len(mats) - 1

    import glb_io

    gx_grid, gz_grid = np.gradient(relief.h, relief.pas)
    for meta in cibles:
        prim = gltf["meshes"][meta["maillage"]]["primitives"][meta["primitive"]]
        pos_w = glb_lecture.positions_monde(gltf, bytes(binaire), meta)
        uv = np.column_stack([
            np.clip((pos_w[:, 0] + T / 2.0) / T, 0.0, 1.0),
            np.clip((pos_w[:, 2] + T / 2.0) / T, 0.0, 1.0),
        ]).astype(np.float32)
        prim["attributes"]["TEXCOORD_0"] = animation_gltf._ajouter_accesseur(gltf, binaire, uv, "VEC2", False)
        # Ré-unifier les normales des sommets de surface entre sous-maillages sol_* (zéro couture de normale)
        gx_v = relief._bilineaire(gx_grid, pos_w[:, 0], pos_w[:, 2])
        gz_v = relief._bilineaire(gz_grid, pos_w[:, 0], pos_w[:, 2])
        n_unif = np.stack([-gx_v, np.ones_like(gx_v), -gz_v], axis=-1)
        n_unif /= np.maximum(np.linalg.norm(n_unif, axis=-1, keepdims=True), 1e-12)
        if "NORMAL" in prim["attributes"]:
            n_old = glb_io.accessor(gltf, bytes(binaire), prim["attributes"]["NORMAL"]).astype(np.float64)
            # Préserve strictement les normales horizontales des faces verticales de la jupe (y <= 0.05)
            est_surface = n_old[:, 1] > 0.05
            n_final = np.where(est_surface[:, None], n_unif, n_old).astype(np.float32)
        else:
            n_final = n_unif.astype(np.float32)
        prim["attributes"]["NORMAL"] = animation_gltf._ajouter_accesseur(gltf, binaire, n_final, "VEC3", False)
        prim["material"] = i_mat_sol

    octets = animation_gltf._ecrire(chemin, gltf, binaire)
    return {"ok": True, "sol_continu": True, "primitives": len(cibles), "resolution": res, "octets": octets}


def exporter_glb(racine: Noeud, relief: Relief, chemin: str | Path, *,
                 resolution: int = 512, rendu: str = "realiste",
                 animer_eau: bool = True, splat_continu: bool = True,
                 extras: dict | None = None) -> dict[str, Any]:
    """Exporte un paysage en GLB puis applique le splatmap continu du sol, la transparence
    Beer-Lambert graduée au rivage et l'animation d'ondes."""
    from monde import export_gltf
    from monde.ir import Scene

    rapport = export_gltf.exporter(Scene(racine, extras=extras or {"programme": racine.extras}),
                                   chemin, resolution=resolution, rendu=rendu)
    eau_type = (racine.extras or {}).get("eau", "lac")
    biome = (racine.extras or {}).get("biome", "foret_temperee")
    graine = int((racine.extras or {}).get("graine", 0))
    if splat_continu:
        info_sol = enrichir_sol_continu_glb(chemin, relief, biome, eau=eau_type,
                                            graine=graine, resolution=max(1024, resolution))
        rapport["sol_continu"] = info_sol.get("sol_continu", False)
    info_eau = enrichir_eau_glb(chemin, relief, resolution=max(1024, resolution), eau=eau_type,
                                graine=graine, animer_eau=animer_eau)
    rapport["eau_enrichie"] = info_eau.get("eau_enrichie", False)
    rapport["eau_animee"] = info_eau.get("eau_animee", False)
    return rapport


def triangles_noeud(noeud: Noeud) -> int:
    total = 0
    for n in noeud.parcourir():
        total += sum(len(p.maillage.faces) for p in n.parties)
        total += sum(triangles_objet(i.objet) for i in n.instances)
    return total


# ── Démonstration (rendus f3d de contrôle) ─────────────────────────────────────────────────────────
SORTIE_DEMO = "/home/juan/AuroraIA/application/output/3d/essais/monde/ville_paysage"


def demo(taille: float, relief: str, biome: str, eau: str, graine: int, dossier: str | None = None) -> dict[str, Any]:
    """Construit, exporte et rend un paysage (plan, deux aériennes, rasante) ; rend le rapport."""
    import time
    from pathlib import Path

    from monde import rendu

    debut = time.monotonic()
    racine, rel = terrain(taille, relief, biome, eau=eau, graine=graine)
    duree = time.monotonic() - debut
    dossier = Path(dossier or f"{SORTIE_DEMO}/paysage_{biome}_{relief}_{eau}_{graine}")
    rapport = exporter_glb(racine, rel, dossier / "paysage.glb")
    vues = rendu.rendre_vues(dossier / "paysage.glb", dossier,
                             vues=("plan", "aerienne_sud_est", "aerienne_nord_ouest", "rasante"))
    return {"duree_construction_s": round(duree, 2), "export": rapport, "rendu": vues,
            "triangles": triangles_noeud(racine)}


if __name__ == "__main__":
    import argparse
    import json

    p = argparse.ArgumentParser(description="Paysage procédural de contrôle (rendus f3d)")
    p.add_argument("--taille", type=float, default=300.0)
    p.add_argument("--relief", default="montagneux")
    p.add_argument("--biome", default="foret_de_coniferes")
    p.add_argument("--eau", default="lac")
    p.add_argument("--graine", type=int, default=0)
    p.add_argument("--dossier", default=None)
    a = p.parse_args()
    print(json.dumps(demo(a.taille, a.relief, a.biome, a.eau, a.graine, a.dossier), ensure_ascii=False, default=str,
                     indent=1)[:4000])
