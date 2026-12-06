"""Cuire la carte de normales d'un modèle livré depuis la surface fine dont il est tiré.

Le défaut (21/11/2026). Les livraisons du générateur TRELLIS.2 portent une `normalTexture` INVENTÉE : l'export
décode une surface de 8 à 16 millions de faces (au 1/1536 de la taille), la simplifie à ~600 000 faces, puis
`pbr_cartography._synthesize_tangent_normal_texture` fabrique un relief depuis la LUMINANCE de l'albédo (Scharr,
Sobel, courbure) : une bande peinte devient une bosse, une bosse non peinte disparaît. La vraie surface fine existe
pourtant au moment de l'export ; c'est elle que la carte doit porter.

La loi, sans rien savoir du sujet : **la normale d'un texel est celle de la surface fine au point que la normale
du maillage livré rencontre**.

1. Chaque texel couvert par une face (tramage exact de l'espace UV, centre du texel) reçoit la position, la
   normale et le repère tangent interpolés de cette face — exactement ce qu'un lecteur glTF interpole.
2. L'écart entre les deux surfaces est MESURÉ (distance de points répartis selon l'aire du livré à la surface
   fine). La cage a l'épaisseur de son 99e centile : un rayon part de la position décalée d'une cage le long de
   la normale et descend sur deux cages ; il touche d'abord la paroi la plus extérieure de la surface fine. Un
   texel dont le rayon ne rencontre rien dans la cage prend le point le plus proche de la surface fine (repli),
   et le rapport dit sur quelle part.
3. La normale fine (normale géométrique de la facette touchée, tournée du côté de la normale livrée — la surface
   décodée n'est pas orientée) est exprimée dans le repère tangent glTF du texel : T = ∂P/∂u, B = N × T · w,
   +Y de la carte = v décroissant (glTF 2.0, § 3.9.3).
4. Les texels hors des îlots prennent la valeur du texel couvert le plus proche (dilatation complète des
   marges) : un filtrage bilinéaire ou un mipmap au bord d'un îlot ne lit jamais une valeur étrangère.
5. L'attribut TANGENT (xyz unitaire, w = ±1 le sens du repère) est écrit dans le fichier : tout lecteur emploie
   alors le repère de la cuisson, au lieu d'en reconstruire un qui en diffère.

La surface fine porte des couches internes (`paroi_exterieure`) ; le rayon venu de l'extérieur rencontre la
paroi externe d'abord, et le tri par visibilité (`trier_par_visibilite`) retire les couches avant que le repli
au plus proche ne puisse les capter.

Recherche. Sur le processeur, la surface fine est rangée dans une grille de mailles ; chaque face est inscrite
dans toutes les mailles que touche sa boîte élargie d'un demi-pas d'échantillonnage du rayon, ce qui rend la
recherche du premier contact EXACTE (toute face traversée par le rayon est dans la maille d'un échantillon).
Le repli au plus proche teste les faces dont le centre est parmi les plus proches (approché, dit). Sur la carte
graphique (`sur_carte=True`), le BVH de `cumesh` fait les deux recherches.

Usage :
    python normales_cuites.py LIVRE.glb DECODE.npz SORTIE.glb [--trier carte|processeur|non] [--sur-carte]
"""
from __future__ import annotations

import argparse
import io
import json
import math
try:
    import resource
except ImportError:          # Windows : pas de module resource
    from ressource_portable import resource
import struct
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

SCHEMA = "aurora.normales-cuites.v1"

# La cage contient 99 % de l'écart mesuré entre la surface livrée et la surface fine : le dernier centième (bords
# de trous bouchés, pointes simplifiées) tombe au repli du plus proche, et le rapport le dit.
CENTILE_CAGE = 99.0
# Points de mesure de l'écart, répartis selon l'aire : le 99e centile y repose sur 2 000 points au-delà de lui.
POINTS_ECART = 200_000
# Faces candidates du repli au plus proche : celles dont le centre est parmi les 16 plus proches du point. La face
# la plus proche y est sauf pour une facette plus longue que la distance qui la sépare de 16 autres centres.
VOISINS_REPLI = 16
# Constantes de performance, sans effet sur le résultat (la recherche du premier contact est exacte) : côté d'une
# maille de la grille en arêtes médianes de la surface fine, rayons traités ensemble, texels interpolés ensemble.
MAILLE_EN_ARETES = 4.0
RAYONS_PAR_LOT = 40_000
TEXELS_PAR_LOT = 400_000
FACES_PAR_LOT = 2_000_000
# Couples (rayon, face candidate) testés ensemble : leurs triangles en double précision et les temporaires de
# Möller-Trumbore pèsent ~0,5 Go par million ; 2 millions tiennent la recherche sous 1,5 Go (constante de mémoire).
CANDIDATS_PAR_TRANCHE = 2_000_000
# Un pas de grille du décodé est la plus petite longueur qu'il représente ; l'export ne déplace pas la surface de
# plus de 7 pas (`_lisser_geometrie_post_remesh`, max_delta 0,0045 pour un pas de 1/1536). Au-delà de 10 pas
# d'écart médian, le décodé n'est pas la surface du livré : la cuisson ne conclut pas.
ECART_MEDIAN_MAX_EN_PAS = 10.0
# L'export peut tourner le sujet autour de sa verticale jusqu'à ±42° (`aligner_maillage_face_plus_z`).
LACET_MAX_DEG = 42.0
# Normale tangentielle neutre (0, 0, 1) codée en octets : 0,5 × 255 arrondi.
NEUTRE = np.array([128, 128, 255], dtype=np.uint8)
# Une face dont l'image UV est un segment au millième près n'a pas de repère tangent (même définition que
# `juge_3d.texture.UV_ANISOTROPIE_DEGENEREE`, ramenée à l'aire UV relative).
AIRE_UV_DEGENEREE = 1e-12


# ------------------------------------------------------------------------------------------- géométrie

def normales_de_faces(sommets: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Normales unitaires et aires des faces."""
    t = sommets[faces]
    croix = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    double_aire = np.linalg.norm(croix, axis=1)
    return croix / np.maximum(double_aire, 1e-300)[:, None], 0.5 * double_aire


def normales_de_sommets(sommets: np.ndarray, faces: np.ndarray, souder: bool = True) -> np.ndarray:
    """Normales de sommets pondérées par l'aire. `souder` : les sommets confondus en position (coutures UV d'un
    fichier glTF) partagent la même normale, comme la surface qu'ils décrivent."""
    s = np.asarray(sommets, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    if souder:
        _, cle = np.unique(np.round(s, 9), axis=0, return_inverse=True)
        cle = cle.reshape(-1)
    else:
        cle = np.arange(len(s))
    croix = np.cross(s[f[:, 1]] - s[f[:, 0]], s[f[:, 2]] - s[f[:, 0]])   # norme = 2 × aire
    somme = np.zeros((int(cle.max()) + 1 if len(cle) else 0, 3))
    for k in range(3):
        np.add.at(somme, cle[f[:, k]], croix)
    n = somme[cle]
    longueur = np.linalg.norm(n, axis=1, keepdims=True)
    return np.where(longueur > 0, n / np.maximum(longueur, 1e-300), np.array([0.0, 0.0, 1.0]))


def _derivees_uv(sommets: np.ndarray, faces: np.ndarray, uv: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """∂P/∂u et ∂P/∂v de chaque face (v glTF, vers le bas de l'image) et le déterminant UV signé."""
    t = sommets[faces]
    e1, e2 = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    q = uv[faces]
    d1, d2 = q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    sur = np.where(np.abs(det) > AIRE_UV_DEGENEREE, det, np.nan)
    dpdu = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) / sur[:, None]
    dpdv = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) / sur[:, None]
    return dpdu, dpdv, det


def _orthogonal(n: np.ndarray) -> np.ndarray:
    """Un vecteur unitaire orthogonal à chaque `n` (repère arbitraire d'une face sans dépliage)."""
    appui = np.where(np.abs(n[:, 0:1]) < 0.9, np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0]))
    t = np.cross(n, appui)
    return t / np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-300)


def repere_tangent(sommets: np.ndarray, faces: np.ndarray, uv: np.ndarray,
                   normales: np.ndarray) -> tuple[np.ndarray, dict[str, Any]]:
    """Attribut TANGENT (N, 4) d'un maillage glTF : xyz unitaire orthogonal à la normale du sommet, w = ±1.

    Approche de MikkTSpace (l'algorithme que glTF 2.0 demande aux lecteurs quand le fichier ne porte pas de
    tangentes) : la tangente de chaque face, ∂P/∂u projetée dans le plan de la normale du SOMMET, est accumulée
    sur le sommet avec le poids de l'angle de la face en ce coin ; w est le signe de (N × T) · (−∂P/∂v), qui dit si
    l'îlot UV est en miroir. Écarts à MikkTSpace : il dédouble un sommet dont les faces n'ont pas le même sens,
    ici le sens majoritaire (pondéré par l'angle) l'emporte et le rapport compte ces sommets ; il conserve aussi la
    longueur des tangentes, que glTF ne transmet pas.
    """
    s = np.asarray(sommets, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    n_s = np.asarray(normales, dtype=np.float64)
    n_s = n_s / np.maximum(np.linalg.norm(n_s, axis=1, keepdims=True), 1e-300)
    dpdu, dpdv, det = _derivees_uv(s, f, np.asarray(uv, dtype=np.float64))
    valide = np.isfinite(dpdu).all(axis=1)
    t = s[f]
    tangente = np.zeros((len(s), 3))
    bitangente = np.zeros((len(s), 3))
    sens = np.zeros(len(s))
    poids_total = np.zeros(len(s))
    for k in range(3):
        a, b = t[:, (k + 1) % 3] - t[:, k], t[:, (k + 2) % 3] - t[:, k]
        cos = (a * b).sum(axis=1) / np.maximum(np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1), 1e-300)
        angle = np.where(valide, np.arccos(np.clip(cos, -1.0, 1.0)), 0.0)
        v = f[:, k]
        nv = n_s[v]
        du = np.nan_to_num(dpdu) - (np.nan_to_num(dpdu) * nv).sum(axis=1, keepdims=True) * nv
        du /= np.maximum(np.linalg.norm(du, axis=1, keepdims=True), 1e-300)
        haut = -np.nan_to_num(dpdv)
        haut = haut - (haut * nv).sum(axis=1, keepdims=True) * nv
        haut /= np.maximum(np.linalg.norm(haut, axis=1, keepdims=True), 1e-300)
        np.add.at(tangente, v, du * angle[:, None])
        np.add.at(bitangente, v, haut * angle[:, None])
        np.add.at(sens, v, np.sign((np.cross(nv, du) * haut).sum(axis=1)) * angle)
        np.add.at(poids_total, v, angle)
    tangente -= (tangente * n_s).sum(axis=1, keepdims=True) * n_s
    longueur = np.linalg.norm(tangente, axis=1)
    sans = ~(longueur > 1e-12)
    tangente[~sans] /= longueur[~sans, None]
    if sans.any():
        tangente[sans] = _orthogonal(n_s[sans])
    w = np.where((np.cross(n_s, tangente) * bitangente).sum(axis=1) < 0, -1.0, 1.0)
    # Sens mêlé : des faces d'angle notable votent pour chacun des deux sens.
    mele = (np.abs(sens) < 0.999 * poids_total) & (poids_total > 0)
    rapport = {"sommets": int(len(s)), "faces_sans_depliage": int((~valide).sum()),
               "sommets_sans_tangente": int(sans.sum()), "sommets_au_sens_mele": int(mele.sum()),
               "part_en_miroir": round(float((w < 0).mean()), 6) if len(w) else None}
    return np.column_stack([tangente, w]), rapport


def _point_triangle(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Point de chaque triangle (a, b, c) le plus proche de p, et ses barycentriques (Ericson, « Real-Time
    Collision Detection », § 5.1.5). Tableaux (..., 3)."""
    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = (ab * ap).sum(-1), (ac * ap).sum(-1)
    bp = p - b
    d3, d4 = (ab * bp).sum(-1), (ac * bp).sum(-1)
    cp = p - c
    d5, d6 = (ab * cp).sum(-1), (ac * cp).sum(-1)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2
    with np.errstate(divide="ignore", invalid="ignore"):
        denom = va + vb + vc
        v = vb / denom
        w = vc / denom
    sortie = np.stack([1.0 - v - w, v, w], axis=-1)              # intérieur
    with np.errstate(divide="ignore", invalid="ignore"):
        t_ab = np.clip(d1 / (d1 - d3), 0, 1)
        t_ac = np.clip(d2 / (d2 - d6), 0, 1)
        t_bc = np.clip((d4 - d3) / ((d4 - d3) + (d5 - d6)), 0, 1)
    zero = np.zeros_like(d1)
    # Régions de Voronoï du triangle, appliquées de la moins prioritaire à la plus prioritaire (ordre d'Ericson
    # inversé) : la dernière qui s'applique l'emporte.
    regions = [
        ((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), np.stack([zero, 1 - t_bc, t_bc], -1)),
        ((vb <= 0) & (d2 >= 0) & (d6 <= 0), np.stack([1 - t_ac, zero, t_ac], -1)),
        ((d6 >= 0) & (d5 <= d6), np.stack([zero, zero, zero + 1], -1)),
        ((vc <= 0) & (d1 >= 0) & (d3 <= 0), np.stack([1 - t_ab, t_ab, zero], -1)),
        ((d3 >= 0) & (d4 <= d3), np.stack([zero, zero + 1, zero], -1)),
        ((d1 <= 0) & (d2 <= 0), np.stack([zero + 1, zero, zero], -1)),
    ]
    for masque, valeurs in regions:
        sortie = np.where(masque[..., None], valeurs, sortie)
    sortie = np.nan_to_num(sortie, nan=1.0 / 3.0)
    point = sortie[..., 0:1] * a + sortie[..., 1:2] * b + sortie[..., 2:3] * c
    return point, sortie


def _rayon_triangle(o: np.ndarray, d: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Paramètre t ≥ 0 du contact du rayon o + t d avec le triangle (Möller et Trumbore, 1997), +inf sans contact.
    Les deux côtés du triangle comptent (la surface fine n'est pas orientée)."""
    e1, e2 = b - a, c - a
    pv = np.cross(d, e2)
    det = (e1 * pv).sum(-1)
    with np.errstate(divide="ignore", invalid="ignore"):
        inv = 1.0 / det
        tv = o - a
        u = (tv * pv).sum(-1) * inv
        qv = np.cross(tv, e1)
        v = (d * qv).sum(-1) * inv
        t = (e2 * qv).sum(-1) * inv
    ok = (np.abs(det) > 1e-30) & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (t >= 0)
    return np.where(ok, t, np.inf)


class SurfaceFine:
    """Surface de référence et ses deux recherches, sur le processeur : premier contact d'un rayon (exact) et
    point le plus proche (approché par les faces aux centres les plus proches)."""

    def __init__(self, sommets: np.ndarray, faces: np.ndarray, pas_du_rayon: float | None = None):
        self.sommets = np.ascontiguousarray(sommets, dtype=np.float64)
        self.faces = np.ascontiguousarray(faces, dtype=np.int64)
        # Triangles rangés en simple précision : sur un objet d'unité 1, l'arrondi (6·10⁻⁸) reste mille fois sous
        # l'arête d'un décodé au 1/1536 ; chaque calcul se refait en double précision.
        self._t = self.sommets[self.faces].astype(np.float32)
        self.normales = np.empty((len(self.faces), 3), dtype=np.float32)
        for a in range(0, len(self.faces), FACES_PAR_LOT):
            t = self._t[a:a + FACES_PAR_LOT].astype(np.float64)
            c = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
            self.normales[a:a + FACES_PAR_LOT] = c / np.maximum(np.linalg.norm(c, axis=1, keepdims=True), 1e-300)
        aretes = np.linalg.norm(self._t[:, 1].astype(np.float64) - self._t[:, 0], axis=1)
        self.arete_mediane = float(np.median(aretes)) if len(aretes) else 0.0
        del aretes
        self._grille = None
        self._arbre = None
        self.maille = max(MAILLE_EN_ARETES * self.arete_mediane, 1e-12)

    # ---- grille du premier contact
    def _construire_grille(self) -> None:
        # Pas d'échantillonnage du rayon : une demi-maille. Une face est inscrite dans les mailles de sa boîte
        # élargie d'un demi-pas : l'échantillon le plus proche d'un point de contact (à moins d'un demi-pas) est
        # alors dans une maille où la face est inscrite.
        self.pas = 0.5 * self.maille
        marge = 0.5 * self.pas
        self.origine = self._t.reshape(-1, 3).min(axis=0).astype(np.float64) - marge
        self.dims = np.floor((self._t.reshape(-1, 3).max(axis=0) + marge - self.origine) / self.maille).astype(np.int64) + 1
        cles, contenus = [], []
        for a in range(0, len(self.faces), FACES_PAR_LOT):
            b = min(len(self.faces), a + FACES_PAR_LOT)
            t = self._t[a:b].astype(np.float64)
            i0 = np.floor((t.min(axis=1) - marge - self.origine) / self.maille).astype(np.int64)
            i1 = np.floor((t.max(axis=1) + marge - self.origine) / self.maille).astype(np.int64)
            etendue = i1 - i0 + 1
            nombre = etendue.prod(axis=1)
            local = np.repeat(np.arange(b - a), nombre)
            rang = np.arange(int(nombre.sum())) - np.repeat(np.cumsum(nombre) - nombre, nombre)
            ex, ey = etendue[local, 0], etendue[local, 1]
            cx = i0[local, 0] + rang % ex
            cy = i0[local, 1] + (rang // ex) % ey
            cz = i0[local, 2] + rang // (ex * ey)
            cles.append((cz * self.dims[1] + cy) * self.dims[0] + cx)
            contenus.append((local + a).astype(np.int32))
        cle = np.concatenate(cles)
        del cles
        ordre = np.argsort(cle, kind="stable")
        cle = cle[ordre]
        self.contenu = np.concatenate(contenus)[ordre]
        del ordre, contenus
        self.cles, debuts, comptes = np.unique(cle, return_index=True, return_counts=True)
        self.debuts, self.comptes = debuts, comptes
        self._grille = True

    def premier_contact(self, origines: np.ndarray, directions: np.ndarray,
                        longueur: float | np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Premier contact de chaque rayon o + t d, t ∈ [0, longueur] (d unitaire). Rend (t, face, point), t = inf
        et face = -1 sans contact."""
        if self._grille is None:
            self._construire_grille()
        o = np.asarray(origines, dtype=np.float64)
        d = np.asarray(directions, dtype=np.float64)
        n = len(o)
        longueur = np.broadcast_to(np.asarray(longueur, dtype=np.float64), (n,))
        t_sortie = np.full(n, np.inf)
        f_sortie = np.full(n, -1, dtype=np.int64)
        for debut in range(0, n, RAYONS_PAR_LOT):
            fin = min(n, debut + RAYONS_PAR_LOT)
            oo, dd, ll = o[debut:fin], d[debut:fin], longueur[debut:fin]
            m = int(np.ceil(float(ll.max()) / self.pas)) + 1 if len(ll) else 1
            frac = np.linspace(0.0, 1.0, m)
            ech = oo[:, None, :] + dd[:, None, :] * (ll[:, None] * frac[None, :])[..., None]
            ijk = np.floor((ech - self.origine) / self.maille).astype(np.int64)
            dans = ((ijk >= 0) & (ijk < self.dims)).all(axis=2)
            cle = (ijk[..., 2] * self.dims[1] + ijk[..., 1]) * self.dims[0] + ijk[..., 0]
            cle = np.where(dans, cle, -1)
            cle = np.sort(cle, axis=1)
            cle[:, 1:][cle[:, 1:] == cle[:, :-1]] = -1                       # une maille comptée une fois par rayon
            rayon_idx, colonne = np.nonzero(cle >= 0)
            k = cle[rayon_idx, colonne]
            pos = np.searchsorted(self.cles, k)
            pos = np.minimum(pos, len(self.cles) - 1)
            existe = self.cles[pos] == k
            rayon_idx, pos = rayon_idx[existe], pos[existe]
            comptes = self.comptes[pos]
            total = int(comptes.sum())
            if total == 0:
                continue
            r = np.repeat(rayon_idx, comptes)
            rang = np.arange(total) - np.repeat(np.cumsum(comptes) - comptes, comptes)
            g = self.contenu[np.repeat(self.debuts[pos], comptes) + rang].astype(np.int64)
            del rang
            # Les couples (rayon, face) sont testés par tranches bornées : sur un décodé de 16 millions de faces, un
            # lot de rayons tire plusieurs dizaines de millions de candidats, et leurs triangles en double précision
            # dépasseraient la mémoire vive (le résultat est le même, seule la mémoire change).
            meilleur = np.full(fin - debut, np.inf)
            t = np.empty(total)
            for a in range(0, total, CANDIDATS_PAR_TRANCHE):
                b = min(total, a + CANDIDATS_PAR_TRANCHE)
                tri = self._t[g[a:b]].astype(np.float64)
                rr = r[a:b]
                tt = _rayon_triangle(oo[rr], dd[rr], tri[:, 0], tri[:, 1], tri[:, 2])
                del tri
                t[a:b] = np.where(tt <= ll[rr], tt, np.inf)
            np.minimum.at(meilleur, r, t)
            gagnant = np.flatnonzero(np.isfinite(t) & (t == meilleur[r]))
            _, premier = np.unique(r[gagnant], return_index=True)
            gagnant = gagnant[premier]
            t_sortie[debut + r[gagnant]] = t[gagnant]
            f_sortie[debut + r[gagnant]] = g[gagnant]
            del r, g, t
        point = o + d * np.where(np.isfinite(t_sortie), t_sortie, 0.0)[:, None]
        return t_sortie, f_sortie, point

    # ---- plus proche
    def plus_proche(self, points: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(distance, face, point) du point de la surface le plus proche de chaque point."""
        from scipy.spatial import cKDTree

        if self._arbre is None:
            self._arbre = cKDTree(self._t.mean(axis=1, dtype=np.float64))
        p = np.asarray(points, dtype=np.float64)
        k = min(VOISINS_REPLI, len(self.faces))
        distance = np.full(len(p), np.inf)
        face = np.full(len(p), -1, dtype=np.int64)
        proche = np.zeros_like(p)
        for debut in range(0, len(p), RAYONS_PAR_LOT):
            fin = min(len(p), debut + RAYONS_PAR_LOT)
            _, cand = self._arbre.query(p[debut:fin], k=k, workers=-1)
            cand = cand.reshape(fin - debut, k)
            tri = self._t[cand].astype(np.float64)
            q, _ = _point_triangle(p[debut:fin, None, :], tri[..., 0, :], tri[..., 1, :], tri[..., 2, :])
            dist = np.linalg.norm(q - p[debut:fin, None, :], axis=-1)
            j = np.argmin(dist, axis=1)
            ligne = np.arange(fin - debut)
            distance[debut:fin] = dist[ligne, j]
            face[debut:fin] = cand[ligne, j]
            proche[debut:fin] = q[ligne, j]
        return distance, face, proche


class SurfaceFineCarte:
    """Même contrat que `SurfaceFine`, recherches faites par le BVH de `cumesh` sur la carte graphique."""

    def __init__(self, sommets: np.ndarray, faces: np.ndarray):
        import cumesh

        self.sommets = np.ascontiguousarray(sommets, dtype=np.float32)
        self.faces = np.ascontiguousarray(faces, dtype=np.int32)
        self.normales, self.aires = normales_de_faces(self.sommets.astype(np.float64), self.faces.astype(np.int64))
        aretes = np.linalg.norm(self.sommets[self.faces[:, 1]] - self.sommets[self.faces[:, 0]], axis=1)
        self.arete_mediane = float(np.median(aretes)) if len(aretes) else 0.0
        self.bvh = cumesh.cuBVH(self.sommets, self.faces)

    def premier_contact(self, origines, directions, longueur):
        import torch

        o = np.asarray(origines, dtype=np.float64)
        d = np.asarray(directions, dtype=np.float64)
        longueur = np.broadcast_to(np.asarray(longueur, dtype=np.float64), (len(o),))
        t_s = np.full(len(o), np.inf)
        f_s = np.full(len(o), -1, dtype=np.int64)
        lot = 4_000_000
        for debut in range(0, len(o), lot):
            fin = min(len(o), debut + lot)
            _, fid, prof = self.bvh.ray_trace(torch.from_numpy(o[debut:fin]).float(), torch.from_numpy(d[debut:fin]).float())
            fid, prof = fid.cpu().numpy(), prof.cpu().numpy().astype(np.float64)
            ok = (fid >= 0) & (prof >= 0) & (prof <= longueur[debut:fin])
            t_s[debut:fin][ok] = prof[ok]
            f_s[debut:fin][ok] = fid[ok]
        return t_s, f_s, o + d * np.where(np.isfinite(t_s), t_s, 0.0)[:, None]

    def plus_proche(self, points):
        import torch

        p = np.asarray(points, dtype=np.float64)
        dist, face, proche = np.zeros(len(p)), np.zeros(len(p), np.int64), np.zeros_like(p)
        lot = 4_000_000
        for debut in range(0, len(p), lot):
            fin = min(len(p), debut + lot)
            dd, ff, uvw = self.bvh.unsigned_distance(torch.from_numpy(p[debut:fin]).float(), return_uvw=True)
            ff = ff.cpu().numpy().astype(np.int64)
            uvw = uvw.cpu().numpy().astype(np.float64)
            tri = self.sommets[self.faces[ff]].astype(np.float64)
            dist[debut:fin] = dd.cpu().numpy()
            face[debut:fin] = ff
            proche[debut:fin] = (uvw[:, :, None] * tri).sum(axis=1)
        return dist, face, proche


def surface_fine(sommets: np.ndarray, faces: np.ndarray, sur_carte: bool = False):
    return SurfaceFineCarte(sommets, faces) if sur_carte else SurfaceFine(sommets, faces)


def points_sur_la_surface(sommets: np.ndarray, faces: np.ndarray, nombre: int,
                          graine: int = 0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """`nombre` points répartis selon l'aire (tirage reproductible) : (points, face, barycentriques)."""
    _, aires = normales_de_faces(sommets, faces)
    total = float(aires.sum())
    if not total > 0:
        raise ValueError("surface d'aire nulle")
    rng = np.random.default_rng(graine)
    face = rng.choice(len(faces), size=int(nombre), p=aires / total)
    r1, r2 = rng.random(int(nombre)), rng.random(int(nombre))
    s = np.sqrt(r1)
    bary = np.column_stack([1 - s, s * (1 - r2), s * r2])
    t = sommets[faces[face]]
    return (bary[:, :, None] * t).sum(axis=1), face, bary


def mesurer_ecart(surface, sommets: np.ndarray, faces: np.ndarray, nombre: int = POINTS_ECART) -> dict[str, Any]:
    """Distance de points répartis selon l'aire de la surface (sommets, faces) à la surface fine."""
    points, _, _ = points_sur_la_surface(np.asarray(sommets, np.float64), np.asarray(faces, np.int64),
                                         min(int(nombre), max(1000, 20 * len(faces))))
    distance, _, _ = surface.plus_proche(points)
    q = np.percentile(distance, [50, 95, 99, 100])
    return {"points": int(len(points)), "mediane": float(q[0]), "p95": float(q[1]), "p99": float(q[2]),
            "max": float(q[3]), "distances": distance}


# ------------------------------------------------------------------------------------------ tramage UV

def tramer_uv(uv: np.ndarray, faces: np.ndarray, largeur: int, hauteur: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Face et barycentriques au centre de chaque texel (convention glTF : v vers le bas, texel (i, j) centré en
    ((i + ½)/L, (j + ½)/H)). Rend (texel à plat, face, l0, l1, l2) des seuls texels couverts. Un texel couvert par
    deux îlots superposés prend la première face (les UV d'un atlas ne se recouvrent pas ; le cas est compté)."""
    from juge_3d import rendu

    x = uv[:, 0] * largeur - 0.5
    y = uv[:, 1] * hauteur - 0.5
    cote = max(int(largeur), int(hauteur))
    face_px, l0, l1 = rendu._premiere_surface(x[faces], y[faces], np.zeros((len(faces), 3)), cote)
    face_px = face_px.reshape(cote, cote)[:hauteur, :largeur].reshape(-1)
    l0 = l0.reshape(cote, cote)[:hauteur, :largeur].reshape(-1)
    l1 = l1.reshape(cote, cote)[:hauteur, :largeur].reshape(-1)
    texel = np.flatnonzero(face_px >= 0)
    a, b = l0[texel], l1[texel]
    return texel, face_px[texel], np.column_stack([a, b, 1.0 - a - b])


def dilater(carte: np.ndarray, couvert: np.ndarray) -> np.ndarray:
    """Chaque texel non couvert prend la valeur du texel couvert le plus proche (distance euclidienne)."""
    from scipy import ndimage

    if couvert.all() or not couvert.any():
        return carte
    _, (iy, ix) = ndimage.distance_transform_edt(~couvert, return_indices=True)
    return carte[iy, ix]


# --------------------------------------------------------------------------------------------- cuisson

def repere_au_point(normales: np.ndarray, tangentes: np.ndarray, faces: np.ndarray, face: np.ndarray,
                    bary: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Repère tangent qu'un lecteur glTF interpole en un point : N normalisée, T orthogonalisée sur N, B = N × T · w
    (w : signe de la moyenne interpolée des w des sommets)."""
    coins = faces[face]
    n = (bary[:, :, None] * normales[coins]).sum(axis=1)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
    t = (bary[:, :, None] * tangentes[coins, :3]).sum(axis=1)
    t -= (t * n).sum(axis=1, keepdims=True) * n
    longueur = np.linalg.norm(t, axis=1, keepdims=True)
    t = np.where(longueur > 1e-12, t / np.maximum(longueur, 1e-300), _orthogonal(n))
    w = np.where((bary * tangentes[coins, 3]).sum(axis=1) < 0, -1.0, 1.0)
    b = np.cross(n, t) * w[:, None]
    return n, t, b


def coder(n_ts: np.ndarray) -> np.ndarray:
    """Normale tangentielle unitaire → octets RGB (glTF 2.0 : valeur = (n + 1) / 2)."""
    return np.clip(np.round((n_ts * 0.5 + 0.5) * 255.0), 0, 255).astype(np.uint8)


def decoder(octets: np.ndarray, echelle: float = 1.0) -> np.ndarray:
    """Octets RGB → normale tangentielle unitaire, `scale` glTF appliqué à x et y."""
    n = np.asarray(octets, dtype=np.float64) / 255.0 * 2.0 - 1.0
    n[..., :2] *= float(echelle)
    return n / np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-300)


def cuire(sommets: np.ndarray, faces: np.ndarray, uv: np.ndarray, normales: np.ndarray, fine,
          largeur: int, hauteur: int, *, tangentes: np.ndarray | None = None, cage: float | None = None,
          ecart: dict[str, Any] | None = None) -> dict[str, Any]:
    """Cuit la normalTexture tangentielle du maillage (sommets, faces, uv glTF, normales de sommets) depuis la
    surface `fine` (`SurfaceFine`, `SurfaceFineCarte`, ou un couple (sommets, faces)).

    Rend {"carte": (H, W, 3) uint8, "tangentes": (N, 4), "rapport": dict}. `cage` : épaisseur imposée (sinon le
    99e centile de l'écart mesuré) ; `ecart` : mesure d'écart déjà faite (évite de la refaire).
    """
    debut = time.monotonic()
    s = np.asarray(sommets, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    q = np.asarray(uv, dtype=np.float64)
    nrm = np.asarray(normales, dtype=np.float64)
    nrm = nrm / np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-300)
    if isinstance(fine, tuple):
        fine = SurfaceFine(*fine)
    rapport: dict[str, Any] = {"schema": SCHEMA, "taille": [int(largeur), int(hauteur)], "faces": int(len(f))}
    if tangentes is None:
        tangentes, rapport["repere_tangent"] = repere_tangent(s, f, q, nrm)
    else:
        tangentes = np.asarray(tangentes, dtype=np.float64)
        rapport["repere_tangent"] = {"source": "fourni"}
    if ecart is None:
        ecart = mesurer_ecart(fine, s, f)
    rapport["ecart"] = {k: (round(v, 9) if isinstance(v, float) else v) for k, v in ecart.items() if k != "distances"}
    if cage is None:
        cage = float(np.percentile(ecart["distances"], CENTILE_CAGE)) if "distances" in ecart else float(ecart["p99"])
    # Une cage nulle (surfaces confondues) laisse au rayon un pas de la surface fine pour la traverser.
    cage = max(float(cage), 0.5 * float(getattr(fine, "arete_mediane", 0.0)), 1e-9)
    rapport["cage"] = round(cage, 9)
    rapport["origine_cage"] = "%g-e centile de l'écart mesuré (%d points)" % (CENTILE_CAGE, ecart.get("points", 0))

    texel, face, bary = tramer_uv(q, f, int(largeur), int(hauteur))
    rapport["texels_cuits"] = int(len(texel))
    rapport["part_atlas_couverte"] = round(len(texel) / float(largeur * hauteur), 6)
    carte = np.empty((int(hauteur) * int(largeur), 3), dtype=np.uint8)
    carte[:] = NEUTRE
    dans_cage = repli = 0
    angles = []
    distances_repli = []
    for a in range(0, len(texel), TEXELS_PAR_LOT):
        b = min(len(texel), a + TEXELS_PAR_LOT)
        fa, ba = face[a:b], bary[a:b]
        coins = f[fa]
        p = (ba[:, :, None] * s[coins]).sum(axis=1)
        n, t, bt = repere_au_point(nrm, tangentes, f, fa, ba)
        t_contact, f_contact, _ = fine.premier_contact(p + cage * n, -n, 2.0 * cage)
        touche = f_contact >= 0
        dans_cage += int(touche.sum())
        n_fine = np.zeros_like(n)
        n_fine[touche] = fine.normales[f_contact[touche]]
        if (~touche).any():
            dist, f_proche, _ = fine.plus_proche(p[~touche])
            n_fine[~touche] = fine.normales[f_proche]
            repli += int((~touche).sum())
            distances_repli.append(dist)
        # La surface fine n'est pas orientée : sa facette est tournée du côté de la normale livrée.
        signe = np.where((n_fine * n).sum(axis=1) < 0, -1.0, 1.0)
        n_fine *= signe[:, None]
        n_ts = np.column_stack([(n_fine * t).sum(axis=1), (n_fine * bt).sum(axis=1), (n_fine * n).sum(axis=1)])
        n_ts /= np.maximum(np.linalg.norm(n_ts, axis=1, keepdims=True), 1e-300)
        carte[texel[a:b]] = coder(n_ts)
        angles.append(np.degrees(np.arccos(np.clip(n_ts[:, 2], -1.0, 1.0))))
    couvert = np.zeros(int(hauteur) * int(largeur), dtype=bool)
    couvert[texel] = True
    carte = dilater(carte.reshape(int(hauteur), int(largeur), 3), couvert.reshape(int(hauteur), int(largeur)))
    angle = np.concatenate(angles) if angles else np.zeros(0)
    n_t = max(len(texel), 1)
    rapport.update({
        "part_dans_la_cage": round(dans_cage / n_t, 6),
        "part_repli_au_plus_proche": round(repli / n_t, 6),
        "distance_mediane_du_repli": (round(float(np.median(np.concatenate(distances_repli))), 9)
                                      if distances_repli else None),
        "relief_porte_par_la_carte_deg": ({"mediane": round(float(np.median(angle)), 3),
                                           "p95": round(float(np.percentile(angle, 95)), 3)} if len(angle) else None),
        "duree_s": round(time.monotonic() - debut, 2),
        "memoire_vive_pic_processus_go": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 2),
    })
    if repli:
        rapport["motif_repli"] = ("%.2f %% des texels n'ont rencontré la surface fine ni dans la cage de %.3g : "
                                  "normale du point le plus proche" % (100.0 * repli / n_t, cage))
    return {"carte": carte, "tangentes": tangentes, "rapport": rapport}


# ------------------------------------------------------------------------------- tri et recalage du fin

def dessiner_par_tramage(sommets, faces, direction, centre, rayon, resolution):
    """Dessinateur numpy vectorisé de même contrat que `paroi_exterieure.dessiner_en_numpy` (faces qui gagnent un
    pixel), par le tramage exact de `juge_3d.rendu`."""
    from juge_3d import rendu
    from paroi_exterieure import _repere

    x, y = _repere(np.asarray(direction, dtype=np.float64))
    p = np.asarray(sommets, dtype=np.float64) - centre
    u = ((p @ x) / rayon * 0.5 + 0.5) * resolution - 0.5
    v = ((p @ y) / rayon * 0.5 + 0.5) * resolution - 0.5
    z = p @ direction
    f = np.asarray(faces, dtype=np.int64)
    face_px, _, _ = rendu._premiere_surface(u[f], v[f], z[f], int(resolution))
    return np.unique(face_px[face_px >= 0])


def trier_par_visibilite(sommets: np.ndarray, faces: np.ndarray, mode: str | None = "carte",
                         directions: int | None = None, resolution: int | None = None) -> tuple[np.ndarray, np.ndarray, dict]:
    """Ne garde de la surface fine que les faces qu'une direction de vue montre (`paroi_exterieure`), sur la carte
    (`mode="carte"`) ou sur le processeur (`"processeur"`, lent sur des millions de faces). Rend la surface
    telle quelle avec le motif si le tri ne conclut pas."""
    import paroi_exterieure

    if mode in (None, "non"):
        return sommets, faces, {"trie": False, "motif": "tri non demandé"}
    if mode == "carte":
        import torch

        v = torch.from_numpy(np.ascontiguousarray(sommets, dtype=np.float32)).cuda()
        fc = torch.from_numpy(np.ascontiguousarray(faces, dtype=np.int32)).cuda()
        r = paroi_exterieure.garder_le_visible(v, fc, directions=directions, resolution=resolution)
        s2, f2 = r["sommets"].cpu().numpy().astype(np.float64), r["faces"].cpu().numpy().astype(np.int64)
        del v, fc
        torch.cuda.empty_cache()
    else:
        r = paroi_exterieure.garder_le_visible(sommets, faces, directions=directions, resolution=resolution,
                                               dessiner=dessiner_par_tramage)
        s2, f2 = np.asarray(r["sommets"], np.float64), np.asarray(r["faces"], np.int64)
    rapport = dict(r["rapport"])
    rapport["trie"] = bool(rapport.get("retire"))
    rapport["mode"] = mode
    return s2, f2, rapport


def _lacet(sommets: np.ndarray, angle_deg: float, centre: np.ndarray) -> np.ndarray:
    a = math.radians(angle_deg)
    c, s = math.cos(a), math.sin(a)
    p = sommets - centre
    return np.column_stack([p[:, 0] * c + p[:, 2] * s, p[:, 1], -p[:, 0] * s + p[:, 2] * c]) + centre


def recaler(fine_sommets: np.ndarray, fine_faces: np.ndarray, livre_sommets: np.ndarray,
            livre_faces: np.ndarray, pas: float | None = None, points: int = 20_000) -> dict[str, Any]:
    """Met la surface fine dans le repère du livré. Candidats : le repère tel quel, et celui qu'écrit l'export
    natif (x, z, −y) (`o_voxel.postprocess.to_glb`) ; puis le lacet autour de la verticale glTF (+Y) que l'export
    peut ajouter (jusqu'à ±42°). Le candidat retenu est celui de plus petit écart médian du livré au fin. Rend
    {"sommets", "transformation", "ecart_median", "conclu", "motif"}."""
    from scipy.spatial import cKDTree

    s = np.asarray(fine_sommets, dtype=np.float64)
    pts, _, _ = points_sur_la_surface(np.asarray(livre_sommets, np.float64), np.asarray(livre_faces, np.int64),
                                      points, graine=1)
    # Les sommets du fin sont à moins d'une arête de sa surface : leur distance suffit à classer les candidats.
    def ecart(cand: np.ndarray) -> float:
        d, _ = cKDTree(cand).query(pts, workers=-1)
        return float(np.median(d))

    candidats = {"tel quel": s, "convention de l'export (x, z, -y)": np.column_stack([s[:, 0], s[:, 2], -s[:, 1]])}
    mesures = {nom: ecart(c) for nom, c in candidats.items()}
    nom = min(mesures, key=mesures.get)
    meilleur, base = candidats[nom], mesures[nom]
    lacet = 0.0
    centre = 0.5 * (meilleur.min(axis=0) + meilleur.max(axis=0))
    # Un écart déjà sous un pas de grille du décodé ne peut pas être réduit par une rotation : rien à chercher.
    angles = [] if (pas is not None and base <= float(pas)) else np.arange(-LACET_MAX_DEG, LACET_MAX_DEG + 1e-9, 6.0)
    for angle in angles:
        if angle == 0:
            continue
        e = ecart(_lacet(meilleur, float(angle), centre))
        if e < base:
            base, lacet = e, float(angle)
    if lacet:
        for angle in np.arange(lacet - 3.0, lacet + 3.01, 0.5):
            e = ecart(_lacet(meilleur, float(angle), centre))
            if e < base:
                base, lacet = e, float(angle)
        meilleur = _lacet(meilleur, lacet, centre)
    rapport = {"sommets": meilleur, "transformation": nom, "lacet_deg": lacet,
               "ecarts_medians_des_candidats": {k: round(v, 9) for k, v in mesures.items()},
               "ecart_median": round(base, 9), "conclu": True, "motif": None}
    if pas is not None and base > ECART_MEDIAN_MAX_EN_PAS * float(pas):
        rapport.update({"conclu": False, "motif": "écart médian %.3g après recalage, plus de %g pas de grille du "
                        "décodé (%.3g) : ce n'est pas la surface du livré" % (base, ECART_MEDIAN_MAX_EN_PAS, pas)})
    return rapport


# --------------------------------------------------------------------------------------------- fichier

def lire_primitives(chemin: str | Path) -> tuple[dict, bytearray, list[dict[str, Any]]]:
    """Primitives triangulées affichées d'un GLB, en repère monde : positions, normales, tangentes (si le fichier
    en porte), UV de la carte de normales, faces, matériau. Les maillages skinnés sont lus dans la pose de repos."""
    from monde import glb_lecture

    gltf, binaire = glb_lecture.lire(chemin)
    sortie = []
    for prim in glb_lecture.primitives(gltf):
        brut = gltf["meshes"][prim["maillage"]]["primitives"][prim["primitive"]]
        if int(brut.get("mode", 4)) != 4 or "POSITION" not in prim["attributs"]:
            continue
        m = prim["matrice"]
        lin = m[:3, :3]
        p = glb_lecture.positions_monde(gltf, binaire, prim)
        if "indices" in brut:
            f = glb_lecture.accesseur(gltf, binaire, brut["indices"]).astype(np.int64).reshape(-1, 3)
        else:
            f = np.arange(len(p), dtype=np.int64).reshape(-1, 3)
        if np.linalg.det(lin) < 0:
            f = f[:, ::-1].copy()
        cof = np.linalg.inv(lin).T
        n = None
        if "NORMAL" in prim["attributs"]:
            n = glb_lecture.accesseur(gltf, binaire, prim["attributs"]["NORMAL"]) @ cof.T
            n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
        t = None
        if "TANGENT" in prim["attributs"]:
            brut_t = glb_lecture.accesseur(gltf, binaire, prim["attributs"]["TANGENT"])
            t = np.column_stack([brut_t[:, :3] @ lin.T, np.sign(brut_t[:, 3]) * np.sign(np.linalg.det(lin))])
            t[:, :3] /= np.maximum(np.linalg.norm(t[:, :3], axis=1, keepdims=True), 1e-300)
        materiau = prim.get("materiau")
        info = (gltf["materials"][materiau].get("normalTexture") if materiau is not None else None) or {}
        jeu = int(info.get("texCoord", 0))
        cle = "TEXCOORD_%d" % jeu
        uv = glb_lecture.accesseur(gltf, binaire, prim["attributs"][cle])[:, :2] if cle in prim["attributs"] else None
        sortie.append({"noeud": prim["noeud"], "maillage": prim["maillage"], "primitive": prim["primitive"],
                       "matrice": m, "sommets": p, "faces": f, "normales": n, "tangentes": t, "uv": uv,
                       "jeu_uv": jeu, "materiau": materiau, "normal_texture": info or None,
                       "double_face": bool(gltf["materials"][materiau].get("doubleSided", False))
                       if materiau is not None else False})
    return gltf, binaire, sortie


def image_de_texture(gltf: dict, binaire: bytes, index_texture: int) -> np.ndarray:
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    source = gltf["textures"][index_texture]["source"]
    vue = gltf["bufferViews"][gltf["images"][source]["bufferView"]]
    debut = vue.get("byteOffset", 0)
    return np.asarray(Image.open(io.BytesIO(bytes(binaire[debut:debut + vue["byteLength"]]))).convert("RGB"))


def _png(carte: np.ndarray) -> bytes:
    from PIL import Image

    tampon = io.BytesIO()
    Image.fromarray(carte, mode="RGB").save(tampon, format="PNG", compress_level=6)
    return tampon.getvalue()


def ecrire_glb(chemin: str | Path, gltf: dict, binaire: bytes, vues: dict[int, bytes] | None = None) -> int:
    """Réécrit un GLB en recopiant les seules vues de tampon référencées (accesseurs, images), la vue `i` de
    `vues` remplacée par ses octets. Les vues orphelines (une image remplacée) ne pèsent plus rien."""
    vues = vues or {}
    gltf = json.loads(json.dumps(gltf))
    utilisees = sorted({a["bufferView"] for a in gltf.get("accessors", []) if "bufferView" in a}
                       | {im["bufferView"] for im in gltf.get("images", []) if "bufferView" in im}
                       | set(vues))
    nouveau = bytearray()
    renum = {}
    nouvelles = []
    for i in utilisees:
        if i < len(gltf.get("bufferViews", [])):
            vue = dict(gltf["bufferViews"][i])
        else:
            vue = {"buffer": 0}
        octets = vues.get(i)
        if octets is None:
            debut = vue.get("byteOffset", 0)
            octets = bytes(binaire[debut:debut + vue["byteLength"]])
        while len(nouveau) % 4:
            nouveau.append(0)
        vue["byteOffset"] = len(nouveau)
        vue["byteLength"] = len(octets)
        vue["buffer"] = 0
        nouveau += octets
        renum[i] = len(nouvelles)
        nouvelles.append(vue)
    gltf["bufferViews"] = nouvelles
    for a in gltf.get("accessors", []):
        if "bufferView" in a:
            a["bufferView"] = renum[a["bufferView"]]
    for im in gltf.get("images", []):
        if "bufferView" in im:
            im["bufferView"] = renum[im["bufferView"]]
    from monde import animation_gltf

    return animation_gltf._ecrire(Path(chemin), gltf, nouveau)


def _nouvelle_vue(gltf: dict, vues: dict[int, bytes], octets: bytes, cible: int | None = None) -> int:
    i = len(gltf.setdefault("bufferViews", []))
    gltf["bufferViews"].append({"buffer": 0, "byteLength": len(octets)} | ({"target": cible} if cible else {}))
    vues[i] = octets
    return i


def ajouter_accesseur(gltf: dict, vues: dict[int, bytes], valeurs: np.ndarray, type_: str,
                      bornes: bool = False, entier: bool = False) -> int:
    a = np.ascontiguousarray(valeurs, dtype=np.uint32 if entier else np.float32)
    i = _nouvelle_vue(gltf, vues, a.tobytes(), 34963 if entier else 34962)
    acc = {"bufferView": i, "componentType": 5125 if entier else 5126,
           "count": int(a.shape[0] if a.ndim > 1 or not entier else a.size), "type": type_}
    if bornes:
        acc["min"] = [float(v) for v in np.atleast_1d(a.min(axis=0))]
        acc["max"] = [float(v) for v in np.atleast_1d(a.max(axis=0))]
    gltf.setdefault("accessors", []).append(acc)
    return len(gltf["accessors"]) - 1


def remplacer_carte_de_normales(gltf: dict, vues: dict[int, bytes], materiau: int, carte: np.ndarray,
                                jeu_uv: int) -> dict[str, Any]:
    """Pose `carte` comme normalTexture du matériau, échelle 1 (la carte porte la géométrie mesurée), sans toucher
    aux autres canaux : une image propre à la carte de normales est remplacée en place, une image partagée avec un
    autre canal est laissée à ce canal et la carte reçoit sa propre image."""
    mat = gltf["materials"][materiau]
    info = mat.get("normalTexture")
    png = _png(carte)
    autres = []
    for m in gltf.get("materials", []):
        pbr = m.get("pbrMetallicRoughness", {})
        for cle, i in (("base", pbr.get("baseColorTexture")), ("mr", pbr.get("metallicRoughnessTexture")),
                       ("occ", m.get("occlusionTexture")), ("em", m.get("emissiveTexture"))):
            if i is not None:
                autres.append(gltf["textures"][i["index"]].get("source"))
        if m is not mat and m.get("normalTexture") is not None:
            autres.append(gltf["textures"][m["normalTexture"]["index"]].get("source"))
    if info is not None:
        source = gltf["textures"][info["index"]].get("source")
        if source is not None and source not in autres and "bufferView" in gltf["images"][source]:
            vues[gltf["images"][source]["bufferView"]] = png
            gltf["images"][source]["mimeType"] = "image/png"
            info["scale"] = 1.0
            info["texCoord"] = int(jeu_uv)
            return {"image": "remplacée en place", "texture": int(info["index"])}
    vue = _nouvelle_vue(gltf, vues, png)
    gltf.setdefault("images", []).append({"bufferView": vue, "mimeType": "image/png"})
    tex = {"source": len(gltf["images"]) - 1}
    if info is not None and "sampler" in gltf["textures"][info["index"]]:
        tex["sampler"] = gltf["textures"][info["index"]]["sampler"]
    gltf.setdefault("textures", []).append(tex)
    mat["normalTexture"] = {"index": len(gltf["textures"]) - 1, "scale": 1.0, "texCoord": int(jeu_uv)}
    return {"image": "ajoutée", "texture": len(gltf["textures"]) - 1}


def _surface_du_decode(decode: Any, livre_s: np.ndarray, livre_f: np.ndarray, trier: str | None,
                       fine_deja_triee: tuple | None, sur_carte: bool, rapport: dict[str, Any]):
    """Surface fine du décodé, triée par visibilité et recalée sur le livré ; None (motif au rapport) si elle ne
    se recale pas."""
    pas = None
    if isinstance(decode, tuple):
        fs, ff = np.asarray(decode[0], np.float64), np.asarray(decode[1], np.int64)
        rapport["decode"] = "tableaux en mémoire"
    else:
        lu = np.load(decode)
        fs, ff = lu["vertices"].astype(np.float64), lu["faces"].astype(np.int64)
        pas = float(lu["voxel_size"]) if "voxel_size" in lu else None
        rapport["decode"] = str(decode)
    rapport["faces_du_decode"] = int(len(ff))
    if fine_deja_triee is not None:
        fs, ff = fine_deja_triee
        rapport["tri"] = {"trie": True, "mode": "fourni"}
    else:
        t0 = time.monotonic()
        try:
            fs, ff, rapport["tri"] = trier_par_visibilite(fs, ff, trier)
        except Exception as erreur:  # noqa: BLE001 - sans tri, la cuisson reste possible ; le rapport le dit
            rapport["tri"] = {"trie": False, "motif": "tri impossible : %r" % (erreur,)}
        rapport["tri"]["duree_s"] = round(time.monotonic() - t0, 2)
    if not isinstance(decode, tuple):
        recal = recaler(fs, ff, livre_s, livre_f, pas=pas)
        fs = recal.pop("sommets")
        rapport["recalage"] = recal
        if not recal["conclu"]:
            rapport["motif"] = recal["motif"]
            return None
    return surface_fine(fs, ff, sur_carte)


def cuire_glb(livre: str | Path, decode: str | Path | tuple, sortie: str | Path, *, trier: str | None = "carte",
              sur_carte: bool = False, taille: int | None = None, rapport_json: str | Path | None = None,
              fine_deja_triee: tuple | None = None, surface: Any = None) -> dict[str, Any]:
    """Cuit la carte de normales du GLB `livre` depuis la surface décodée `decode` (.npz : vertices, faces,
    voxel_size ; ou un couple (sommets, faces) déjà dans le repère du livré) et écrit `sortie`.

    `trier` : tri par visibilité du décodé (« carte », « processeur », None). `taille` : côté de la carte (par
    défaut celui de la carte de normales du fichier, sinon de sa couleur de base). `surface` : surface fine déjà
    construite, dans le repère du livré (`decode` est alors ignoré). Si la cuisson ne conclut pas, `sortie` n'est
    pas écrit et le rapport dit pourquoi.
    """
    debut = time.monotonic()
    rapport: dict[str, Any] = {"schema": SCHEMA, "livre": str(livre), "sortie": str(sortie), "ecrit": False}

    def finir() -> dict[str, Any]:
        rapport["duree_s"] = round(time.monotonic() - debut, 2)
        rapport["memoire_vive_pic_processus_go"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 2)
        if rapport_json:
            Path(rapport_json).write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
        return rapport

    gltf, binaire, prims = lire_primitives(livre)
    if not prims:
        rapport["motif"] = "aucune primitive triangulée"
        return finir()
    tous_s = np.concatenate([p["sommets"] for p in prims])
    decal = np.cumsum([0] + [len(p["sommets"]) for p in prims])
    tous_f = np.concatenate([p["faces"] + decal[i] for i, p in enumerate(prims)])
    if surface is not None:
        fine = surface
        rapport["decode"] = "surface fine fournie"
    else:
        fine = _surface_du_decode(decode, tous_s, tous_f, trier, fine_deja_triee, sur_carte, rapport)
        if fine is None:
            return finir()
    rapport["faces_de_la_surface_fine"] = int(len(fine.faces))
    rapport["arete_mediane_fine"] = round(fine.arete_mediane, 9)
    ecart = mesurer_ecart(fine, tous_s, tous_f)
    vues: dict[int, bytes] = {}
    rapport["materiaux"] = []
    gltf2 = json.loads(json.dumps(gltf))
    for materiau in sorted({p["materiau"] for p in prims if p["materiau"] is not None}):
        groupe = [p for p in prims if p["materiau"] == materiau]
        sans_uv = [p for p in groupe if p["uv"] is None]
        if sans_uv:
            rapport["materiaux"].append({"materiau": int(materiau), "cuit": False,
                                         "motif": "%d primitive(s) sans coordonnées de texture" % len(sans_uv)})
            continue
        info = groupe[0]["normal_texture"]
        cote = taille
        if cote is None:
            idx = (info or {}).get("index")
            if idx is None:
                idx = gltf["materials"][materiau].get("pbrMetallicRoughness", {}).get("baseColorTexture", {}).get("index")
            cote = image_de_texture(gltf, binaire, int(idx)).shape[0] if idx is not None else 2048
        s = np.concatenate([p["sommets"] for p in groupe])
        d = np.cumsum([0] + [len(p["sommets"]) for p in groupe])
        f = np.concatenate([p["faces"] + d[i] for i, p in enumerate(groupe)])
        uv = np.concatenate([p["uv"] for p in groupe])
        n = np.concatenate([p["normales"] if p["normales"] is not None else normales_de_sommets(p["sommets"], p["faces"])
                            for p in groupe])
        res = cuire(s, f, uv, n, fine, int(cote), int(cote), ecart=ecart)
        ligne = {"materiau": int(materiau), "cuit": True, **res["rapport"]}
        ligne.update(remplacer_carte_de_normales(gltf2, vues, int(materiau), res["carte"], groupe[0]["jeu_uv"]))
        # TANGENT en repère local de chaque primitive (l'inverse de la partie linéaire de son nœud).
        for i, p in enumerate(groupe):
            t_monde = res["tangentes"][d[i]:d[i + 1]]
            lin = p["matrice"][:3, :3]
            t_loc = t_monde[:, :3] @ np.linalg.inv(lin).T
            t_loc /= np.maximum(np.linalg.norm(t_loc, axis=1, keepdims=True), 1e-300)
            w = t_monde[:, 3] * np.sign(np.linalg.det(lin))
            acc = ajouter_accesseur(gltf2, vues, np.column_stack([t_loc, w]), "VEC4")
            gltf2["meshes"][p["maillage"]]["primitives"][p["primitive"]]["attributes"]["TANGENT"] = acc
            if p["normales"] is None:
                n_loc = n[d[i]:d[i + 1]] @ lin
                n_loc /= np.maximum(np.linalg.norm(n_loc, axis=1, keepdims=True), 1e-300)
                gltf2["meshes"][p["maillage"]]["primitives"][p["primitive"]]["attributes"]["NORMAL"] = \
                    ajouter_accesseur(gltf2, vues, n_loc, "VEC3")
        rapport["materiaux"].append(ligne)
    rapport["ecart"] = {k: (round(v, 9) if isinstance(v, float) else v) for k, v in ecart.items() if k != "distances"}
    if not any(m.get("cuit") for m in rapport["materiaux"]):
        rapport["motif"] = "aucun matériau cuit"
        return finir()
    utilises = {i for i in vues if i < len(gltf2["bufferViews"])}
    ecrire_glb(sortie, gltf2, binaire, {i: vues[i] for i in utilises})
    rapport["ecrit"] = True
    return finir()


# ------------------------------------------------------------------------------------ variantes et rendus

def simplifier_en_gardant_les_uv(sommets: np.ndarray, faces: np.ndarray, uv: np.ndarray,
                                 cible: int) -> dict[str, Any]:
    """Simplifie à `cible` triangles en gardant le dépliage : sommets soudés en position, UV portées par les coins
    (« wedge »), effondrement d'arêtes quadrique qui pèse les UV et ne franchit pas une couture (MeshLab,
    `meshing_decimation_quadric_edge_collapse_with_texture`). Une arête s'effondre sur l'un de ses sommets, jamais
    sur un point « optimal » : mesuré le 21/11/2026 sur une grille aux UV affines, le placement optimal fait glisser
    les UV de 2·10⁻³ (9 texels d'un atlas 4096) par rapport à la position, et la texture déjà peinte se décale ; sans
    lui, chaque sommet garde exactement ses UV. Rend (sommets, faces, uv) au format glTF (un sommet par couple
    position-UV) et les normales recalculées."""
    import pymeshlab

    s = np.asarray(sommets, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    q = np.asarray(uv, dtype=np.float64)
    # Les UV du fichier sont posées sur ses sommets (un par couple position-UV), passées aux coins des faces, puis
    # les positions confondues sont soudées : la couture devient une arête dont les coins portent deux UV.
    # MeshLab range v vers le haut : 1 − v glTF.
    m = pymeshlab.Mesh(vertex_matrix=s, face_matrix=f.astype(np.int32),
                       v_tex_coords_matrix=np.column_stack([q[:, 0], 1.0 - q[:, 1]]))
    ms = pymeshlab.MeshSet()
    ms.add_mesh(m)
    ms.compute_texcoord_transfer_vertex_to_wedge()
    diagonale = float(np.linalg.norm(np.ptp(s, axis=0))) or 1.0
    # Deux sommets plus proches qu'un millionième de la diagonale sont le même point (`juge_3d.texture`).
    ms.meshing_merge_close_vertices(threshold=pymeshlab.PureValue(1e-6 * diagonale))
    ms.meshing_decimation_quadric_edge_collapse_with_texture(targetfacenum=int(cible), qualitythr=0.3,
                                                             extratcoordw=1.0, preserveboundary=True,
                                                             boundaryweight=1.0, optimalplacement=False,
                                                             preservenormal=True, planarquadric=False)
    r = ms.current_mesh()
    v2, f2 = r.vertex_matrix().astype(np.float64), r.face_matrix().astype(np.int64)
    w2 = r.wedge_tex_coord_matrix().astype(np.float64).reshape(-1, 2)
    w2[:, 1] = 1.0 - w2[:, 1]
    cle2 = np.column_stack([f2.reshape(-1), np.round(w2 * 1e7).astype(np.int64)])
    uniques, inverse = np.unique(cle2, axis=0, return_inverse=True)
    inverse = inverse.reshape(-1)
    premier = np.zeros(len(uniques), dtype=np.int64)
    premier[inverse] = np.arange(len(inverse))
    sommets_g = v2[uniques[:, 0]]
    uv_g = w2[premier]
    faces_g = inverse.reshape(-1, 3)
    normales = normales_de_sommets(sommets_g, faces_g, souder=True)
    return {"sommets": sommets_g, "faces": faces_g, "uv": uv_g, "normales": normales,
            "faces_avant": int(len(f)), "faces_apres": int(len(faces_g))}


def ecrire_variante(entree: str | Path, sortie: str | Path, *, geometrie: dict[str, np.ndarray] | None = None,
                    carte: np.ndarray | None = None, tangentes: np.ndarray | None = None,
                    sans_carte: bool = False, garder_tangentes: bool = True) -> None:
    """Copie de la première primitive de `entree` avec une autre géométrie (sommets, faces, uv, normales, en
    repère monde = repère local quand le nœud est l'identité), une autre carte de normales, ou sans carte."""
    gltf, binaire, prims = lire_primitives(entree)
    p = prims[0]
    if not np.allclose(p["matrice"], np.eye(4)):
        raise ValueError("variante seulement pour un nœud sans transformation")
    gltf = json.loads(json.dumps(gltf))
    vues: dict[int, bytes] = {}
    prim = gltf["meshes"][p["maillage"]]["primitives"][p["primitive"]]
    if geometrie is not None:
        prim["indices"] = ajouter_accesseur(gltf, vues, geometrie["faces"].reshape(-1), "SCALAR", entier=True)
        prim["attributes"]["POSITION"] = ajouter_accesseur(gltf, vues, geometrie["sommets"], "VEC3", bornes=True)
        prim["attributes"]["NORMAL"] = ajouter_accesseur(gltf, vues, geometrie["normales"], "VEC3")
        prim["attributes"]["TEXCOORD_%d" % p["jeu_uv"]] = ajouter_accesseur(gltf, vues, geometrie["uv"], "VEC2")
        for cle in [k for k in prim["attributes"] if k not in ("POSITION", "NORMAL", "TEXCOORD_%d" % p["jeu_uv"])]:
            prim["attributes"].pop(cle)
    if tangentes is not None:
        prim["attributes"]["TANGENT"] = ajouter_accesseur(gltf, vues, tangentes, "VEC4")
    elif not garder_tangentes:
        prim["attributes"].pop("TANGENT", None)
    mat = gltf["materials"][p["materiau"]]
    if sans_carte:
        mat.pop("normalTexture", None)
        prim["attributes"].pop("TANGENT", None)
    elif carte is not None:
        remplacer_carte_de_normales(gltf, vues, int(p["materiau"]), carte, p["jeu_uv"])
    ecrire_glb(sortie, gltf, binaire, vues)


# Rendu OpenGL sur le processeur (Mesa llvmpipe) : le pilote de la carte n'est pas chargé, la carte reste libre.
ENV_RENDU_LOGICIEL = {"__GLX_VENDOR_LIBRARY_NAME": "mesa",
                      "__EGL_VENDOR_LIBRARY_FILENAMES": "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
                      "LIBGL_ALWAYS_SOFTWARE": "1", "GALLIUM_DRIVER": "llvmpipe"}


def ciel_rasant(chemin: str | Path, azimut_camera: float = 0.0, incidence_deg: float = 80.0,
                hauteur: int = 256) -> str:
    """Ciel équirectangulaire noir portant une seule source, petite et intense, sur l'horizon, à `incidence_deg`
    du regard de la caméra : posé en éclairage d'ambiance de f3d (lumières de la configuration éteintes), il éclaire
    une paroi vue de face sous cette incidence.

    Repère du ciel de f3d 2.5, mesuré le 21/11/2026 (une tache aux longitudes 0, ¼, ½, ¾ de l'image) : la longitude
    ¾ éclaire depuis la caméra par défaut (+Z), ¼ depuis l'arrière, 0 et ½ depuis les côtés."""
    import cv2

    largeur = 2 * hauteur
    ciel = np.full((hauteur, largeur, 3), 0.002, dtype=np.float32)        # un noir non nul : pas de division par 0
    u = (0.75 + (azimut_camera + incidence_deg) / 360.0) % 1.0
    yy, xx = np.mgrid[0:hauteur, 0:largeur]
    dx = np.minimum(np.abs(xx - u * largeur), largeur - np.abs(xx - u * largeur))
    # Disque de 6 pixels de rayon (≈ 4°) d'intensité 200 : la tache est vue par l'irradiance comme un soleil.
    ciel[(dx ** 2 + (yy - hauteur / 2.0) ** 2) < 36.0] = 200.0
    cv2.imwrite(str(chemin), ciel)
    return str(chemin)


def rendre_rasant(glb: str | Path, png: str | Path, *, azimut_camera: float = 0.0, incidence_deg: float = 80.0,
                  resolution: int = 1400, elevation: float = 0.0, f3d: str = "/home/juan/.local/bin/f3d",
                  logiciel: bool = True) -> dict:
    """Rendu f3d sous une lumière rasante (`ciel_rasant`) : la source arrive d'un côté de la caméra à
    `incidence_deg` du regard, de sorte qu'une paroi vue de face la reçoit à cette incidence et que tout relief y
    module l'ombrage. f3d 2.5 n'éclaire pas par les lumières KHR_lights_punctual du fichier (vérifié le 21/11/2026 :
    lumières de configuration à 0, image noire) ; les lumières de configuration, la grille et les légendes sont
    coupées. `logiciel` : rendu OpenGL sur le processeur (`ENV_RENDU_LOGICIEL`)."""
    import os
    import subprocess

    ciel = ciel_rasant(Path(png).with_suffix(".ciel.hdr"), azimut_camera, incidence_deg)
    commande = ["nice", "-n", "10", f3d, str(glb), "--output", str(png), "--resolution",
                "%d,%d" % (resolution, resolution), "--bg-color", "0.5,0.5,0.5", "--hdri-file", ciel,
                "--hdri-ambient", "--light-intensity", "0", "--grid=false", "--axis=false", "--filename=false",
                "--camera-direction=0,0,-1", "--camera-azimuth-angle", str(azimut_camera),
                "--camera-elevation-angle", str(elevation)]
    env = dict(os.environ, **(ENV_RENDU_LOGICIEL if logiciel else {}))
    r = subprocess.run(commande, capture_output=True, text=True, timeout=900, env=env)
    return {"png": str(png), "code": r.returncode, "erreur": r.stderr[-400:] if r.returncode else None}

def planche(images: list[list[str | Path]], titres_colonnes: list[str], titres_lignes: list[str],
            sortie: str | Path, cote: int = 520) -> str:
    """Assemble des rendus en tableau (lignes × colonnes) titré, pour les regarder côte à côte."""
    from PIL import Image, ImageDraw

    marge, bandeau = 8, 30
    lignes, colonnes = len(images), max(len(l) for l in images)
    toile = Image.new("RGB", (bandeau * 4 + colonnes * (cote + marge), bandeau + lignes * (cote + marge)),
                      (40, 40, 40))
    dessin = ImageDraw.Draw(toile)
    for j, titre in enumerate(titres_colonnes):
        dessin.text((bandeau * 4 + j * (cote + marge) + 6, 8), titre, fill=(240, 240, 240))
    for i, ligne in enumerate(images):
        dessin.text((6, bandeau + i * (cote + marge) + cote // 2), titres_lignes[i], fill=(240, 240, 240))
        for j, chemin in enumerate(ligne):
            if chemin and Path(chemin).exists():
                im = Image.open(chemin).convert("RGB")
                im.thumbnail((cote, cote))
                toile.paste(im, (bandeau * 4 + j * (cote + marge), bandeau + i * (cote + marge)))
    toile.save(sortie)
    return str(sortie)


def mesure_decisive(livre: str | Path, decode: str | Path, dossier: str | Path, *, nom: str | None = None,
                    cible_jeu: int = 135_000, directions: int | None = None, resolution: int | None = None,
                    sous: int | None = None, sur_carte: bool = False, trier: str | None = None,
                    rendus: bool = True, f3d_logiciel: bool = True) -> dict[str, Any]:
    """Mesure décisive d'une paire réelle (livraison du générateur, maillage décodé du même tirage).

    Écrit sous `dossier` : la livraison sans carte, avec sa carte cuite, et la même chose sur une version
    simplifiée à `cible_jeu` triangles (UV gardées) portant la carte synthétisée du fichier ou sa carte recuite ;
    le relevé de l'instrument `juge_3d.normales` sur les quatre, à résolution égale ; et, si `rendus`, des rendus
    f3d sous lumière rasante (`f3d_logiciel` : rendu OpenGL sur le processeur, la carte graphique restant libre).
    """
    from juge_3d import normales as instrument

    debut = time.monotonic()
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    nom = nom or Path(livre).stem
    bilan: dict[str, Any] = {"schema": SCHEMA, "livre": str(livre), "decode": str(decode), "etapes": {}}

    def noter(etape: str, t0: float, **plus: Any) -> None:
        bilan["etapes"][etape] = {"duree_s": round(time.monotonic() - t0, 1),
                                  "memoire_vive_pic_processus_go": round(
                                      resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 2), **plus}
        (dossier / (nom + ".mesure_decisive.json")).write_text(json.dumps(bilan, ensure_ascii=False, indent=1),
                                                               encoding="utf-8")
        print("[normales_cuites] %s : %s" % (etape, json.dumps(bilan["etapes"][etape], ensure_ascii=False)),
              flush=True)

    t0 = time.monotonic()
    _, _, prims = lire_primitives(livre)
    tous_s = np.concatenate([p["sommets"] for p in prims])
    decal = np.cumsum([0] + [len(p["sommets"]) for p in prims])
    tous_f = np.concatenate([p["faces"] + decal[i] for i, p in enumerate(prims)])
    rapport_surface: dict[str, Any] = {}
    fine = _surface_du_decode(str(decode), tous_s, tous_f, trier, None, sur_carte, rapport_surface)
    noter("surface fine", t0, **{k: v for k, v in rapport_surface.items() if k != "sommets"})
    if fine is None:
        bilan["motif"] = rapport_surface.get("motif")
        return bilan

    fichiers = {"livre_synthetisee": Path(livre)}
    t0 = time.monotonic()
    fichiers["livre_cuite"] = dossier / (nom + "_cuite.glb")
    r = cuire_glb(livre, None, fichiers["livre_cuite"], surface=fine,
                  rapport_json=dossier / (nom + "_cuite.cuisson.json"))
    noter("cuisson du livré", t0, ecrit=r["ecrit"], **{k: v for k, v in (r["materiaux"] or [{}])[0].items()
                                                       if k in ("texels_cuits", "cage", "part_dans_la_cage",
                                                                "part_repli_au_plus_proche", "duree_s")})
    fichiers["livre_sans_carte"] = dossier / (nom + "_sans_carte.glb")
    ecrire_variante(livre, fichiers["livre_sans_carte"], sans_carte=True)

    t0 = time.monotonic()
    p = prims[0]
    simple = simplifier_en_gardant_les_uv(p["sommets"], p["faces"], p["uv"], cible_jeu)
    fichiers["jeu_synthetisee"] = dossier / ("%s_%dk_synthetisee.glb" % (nom, cible_jeu // 1000))
    ecrire_variante(livre, fichiers["jeu_synthetisee"], geometrie=simple, garder_tangentes=False)
    noter("simplification", t0, faces_avant=simple["faces_avant"], faces_apres=simple["faces_apres"])
    t0 = time.monotonic()
    fichiers["jeu_cuite"] = dossier / ("%s_%dk_cuite.glb" % (nom, cible_jeu // 1000))
    r = cuire_glb(fichiers["jeu_synthetisee"], None, fichiers["jeu_cuite"], surface=fine,
                  rapport_json=dossier / ("%s_%dk_cuite.cuisson.json" % (nom, cible_jeu // 1000)))
    noter("cuisson de la version simplifiée", t0, ecrit=r["ecrit"],
          **{k: v for k, v in (r["materiaux"] or [{}])[0].items()
             if k in ("texels_cuits", "cage", "part_dans_la_cage", "part_repli_au_plus_proche", "duree_s")})
    fichiers["jeu_sans_carte"] = dossier / ("%s_%dk_sans_carte.glb" % (nom, cible_jeu // 1000))
    ecrire_variante(fichiers["jeu_synthetisee"], fichiers["jeu_sans_carte"], sans_carte=True)

    t0 = time.monotonic()
    options = {k: v for k, v in (("directions", directions), ("resolution", resolution), ("sous", sous))
               if v is not None}
    mesures = instrument.mesurer_plusieurs(
        {k: v for k, v in fichiers.items() if k in ("livre_synthetisee", "livre_cuite", "jeu_synthetisee",
                                                     "jeu_cuite")},
        (fine.sommets, fine.faces), surface=fine, sur_carte=sur_carte, **options)
    (dossier / (nom + ".normales.json")).write_text(json.dumps(mesures, ensure_ascii=False, indent=1),
                                                   encoding="utf-8")
    resume = {}
    for cle, m in mesures.items():
        resume[cle] = {"sans_carte": m.get("sans_carte"), "avec_carte": m.get("avec_carte"),
                       "gain_de_la_carte_deg": m.get("gain_de_la_carte_deg"),
                       "ecart_entre_reperes": m.get("ecart_entre_reperes"), "motif": m.get("motif")}
    bilan["instrument"] = resume
    noter("instrument", t0)

    if rendus:
        t0 = time.monotonic()
        dossier_rendus = dossier / "rendus"
        dossier_rendus.mkdir(exist_ok=True)
        ordre = [("livre_sans_carte", "livre_synthetisee", "livre_cuite"),
                 ("jeu_sans_carte", "jeu_synthetisee", "jeu_cuite")]
        lignes, titres = [], []
        for azimut in (0.0, 180.0):
            for groupe in ordre:
                ligne = []
                for cle in groupe:
                    png = dossier_rendus / ("%s_az%03d.png" % (cle, int(azimut)))
                    rendre_rasant(fichiers[cle], png, azimut_camera=azimut, logiciel=f3d_logiciel)
                    ligne.append(png)
                lignes.append(ligne)
                titres.append("%s az %d" % (groupe[0].split("_")[0], int(azimut)))
        bilan["planche"] = planche(lignes, ["sans carte", "carte synthétisée (couleur)", "carte cuite (surface)"],
                                   titres, dossier_rendus / (nom + "_planche_rasante.png"))
        noter("rendus f3d", t0)
    bilan["fichiers"] = {k: str(v) for k, v in fichiers.items()}
    bilan["duree_s"] = round(time.monotonic() - debut, 1)
    (dossier / (nom + ".mesure_decisive.json")).write_text(json.dumps(bilan, ensure_ascii=False, indent=1),
                                                           encoding="utf-8")
    return bilan


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    lecteur.add_argument("livre")
    lecteur.add_argument("decode")
    lecteur.add_argument("sortie")
    lecteur.add_argument("--trier", default="carte", choices=["carte", "processeur", "non"])
    lecteur.add_argument("--sur-carte", action="store_true")
    lecteur.add_argument("--taille", type=int, default=None)
    lecteur.add_argument("--mesure-decisive", metavar="DOSSIER", default=None,
                         help="au lieu de cuire seulement : mesure décisive écrite sous DOSSIER (SORTIE = nom)")
    lecteur.add_argument("--directions", type=int, default=None)
    lecteur.add_argument("--resolution", type=int, default=None)
    lecteur.add_argument("--cible-jeu", type=int, default=135_000)
    lecteur.add_argument("--sans-rendus", action="store_true")
    a = lecteur.parse_args(arguments)
    if a.mesure_decisive:
        b = mesure_decisive(a.livre, a.decode, a.mesure_decisive, nom=a.sortie, cible_jeu=a.cible_jeu,
                            directions=a.directions, resolution=a.resolution, sur_carte=a.sur_carte,
                            trier=None if a.trier == "non" else a.trier, rendus=not a.sans_rendus)
        print(json.dumps(b.get("instrument"), ensure_ascii=False, indent=1))
        return 0 if "motif" not in b else 1
    r = cuire_glb(a.livre, a.decode, a.sortie, trier=None if a.trier == "non" else a.trier, sur_carte=a.sur_carte,
                  taille=a.taille, rapport_json=Path(a.sortie).with_suffix(".cuisson.json"))
    print(json.dumps({k: v for k, v in r.items() if k != "materiaux"}, ensure_ascii=False, indent=1))
    return 0 if r.get("ecrit") else 1


if __name__ == "__main__":
    sys.exit(main())
