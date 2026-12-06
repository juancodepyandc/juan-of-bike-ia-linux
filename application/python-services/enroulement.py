"""Nombre d'enroulement généralisé d'une surface triangulée, rapide (arbre de dipôles), en tout point de l'espace.

La loi (Jacobson, Kavan, Sorkine-Hornung 2013 ; approximation hiérarchique de Barill, Dickson, Schmidt, Levin,
Jacobson 2018). Pour une surface orientée S, le nombre d'enroulement en q est la part de la sphère des directions que
S couvre vue de q, comptée avec son signe :

    w(q) = (1 / 4π) Σ_t Ω_t(q),     Ω_t = angle solide signé du triangle t vu de q.

Sur une surface fermée orientée vers l'extérieur, w vaut 1 dedans et 0 dehors, exactement. Quand la surface est
ouverte (une découpe, une fente, une couche retirée), w reste une fonction harmonique, lisse hors de la surface, qui
passe continûment de 1 à 0 à travers l'ouverture : « dedans » se définit par w ≥ 1/2 sans boucher aucun trou. Les
arêtes multiples, les auto-intersections et les couches internes ne changent rien : leurs angles solides
s'additionnent (deux couches emboîtées donnent 2, toujours ≥ 1/2). Il faut, en revanche, que l'orientation soit
cohérente : une face retournée compte en négatif.

Le calcul. L'angle solide exact d'un triangle est celui de Van Oosterom et Strackee (1983) :

    tan(Ω / 2) = a·(b × c) / (|a||b||c| + (a·b)|c| + (b·c)|a| + (c·a)|b|),   a, b, c = sommets − q.

Un arbre binaire range les triangles (coupe médiane des barycentres le long de la plus grande étendue). Chaque nœud
porte son centre p (barycentre pondéré par l'aire), son rayon r (plus grande distance de p à un sommet de ses
triangles), son dipôle N = Σ aₜ nₜ et son moment M = Σ aₜ (cₜ − p) nₜᵀ (aires aₜ, normales unitaires nₜ,
barycentres cₜ ; le premier moment d'un triangle est exactement aₜ (cₜ − p), donc M est exact). Vu de loin
(|p − q| > β r), le nœud contribue par le développement de Taylor à l'ordre 2 du noyau f(x) = x / (4π |x|³) :

    w_nœud(q) ≈ f(ρ)·N + trace(J(ρ) M),    ρ = p − q,    J = ∇f = (I / |ρ|³ − 3 ρ ρᵀ / |ρ|⁵) / 4π.

Sinon ses enfants sont visités, et une feuille est calculée exactement. Compilé par numba (déjà présent dans
l'environnement de l'application) ; les points sont répartis sur les cœurs.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numba import njit, prange

# Rapport distance / rayon au-delà duquel un nœud est remplacé par son développement. Mesuré le 06/12/2026 contre
# la somme exacte (β infini) : sphère icosphère(4), 20 000 points dans [-1,5 ; 1,5]³ : erreur max 0,074 à β = 2,
# 0,034 à β = 3, 0,019 à β = 4 (le terme d'ordre 3, de signe constant vu du côté concave, s'accumule) ; personnage
# trié r1_tri (609 649 faces), 2 000 points tirés dans sa boîte : 0,045 / 0,020 / 0,0093, pour 0,38 / 0,94 / 1,6 s
# par million de points (32 cœurs). La décision est un seuil à 1/2, et w vaut 0 ou 1 au voisinage d'une surface
# fermée : β = 3 garde l'erreur vingt-cinq fois sous la demi-marge.
BETA = 3.0
# Triangles par feuille : en dessous, la visite d'un nœud coûte plus que le calcul exact de ses triangles.
TRIANGLES_PAR_FEUILLE = 8
# Profondeur de pile maximale d'une visite : l'arbre est équilibré (coupe médiane), sa profondeur est
# log2(faces / feuille) + 1 ; 128 couvre 2¹²⁰ faces.
PILE = 128


@dataclass
class Arbre:
    triangles: np.ndarray      # (F, 3, 3) float64, rangés dans l'ordre de l'arbre
    debut: np.ndarray          # (K,) int64 premier triangle du nœud
    fin: np.ndarray            # (K,) int64 un après le dernier
    gauche: np.ndarray         # (K,) int64 enfant, -1 pour une feuille
    droite: np.ndarray
    centre: np.ndarray         # (K, 3)
    rayon: np.ndarray          # (K,)
    dipole: np.ndarray         # (K, 3)
    moment: np.ndarray         # (K, 3, 3) M[j, i] = Σ a (c - p)_j n_i


def construire(sommets: np.ndarray, faces: np.ndarray) -> Arbre:
    """Arbre de dipôles sur les triangles (sommets[faces]). Les triangles d'aire nulle sont gardés (leur
    contribution exacte est nulle, leur dipôle aussi)."""
    t = np.asarray(sommets, dtype=np.float64)[np.asarray(faces, dtype=np.int64)]
    c = t.mean(axis=1)
    an = 0.5 * np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])            # aire × normale unitaire
    aire = np.linalg.norm(an, axis=1)
    ordre = np.arange(len(t))
    debut, fin, gauche, droite = [0], [len(t)], [-1], [-1]
    pile = [0]
    while pile:
        k = pile.pop()
        a, b = debut[k], fin[k]
        if b - a <= TRIANGLES_PAR_FEUILLE:
            continue
        idx = ordre[a:b]
        cc = c[idx]
        axe = int(np.argmax(cc.max(axis=0) - cc.min(axis=0)))
        milieu = (b - a) // 2
        part = np.argpartition(cc[:, axe], milieu)
        ordre[a:b] = idx[part]
        for (u, v) in ((a, a + milieu), (a + milieu, b)):
            debut.append(u)
            fin.append(v)
            gauche.append(-1)
            droite.append(-1)
            pile.append(len(debut) - 1)
        gauche[k], droite[k] = len(debut) - 2, len(debut) - 1
    debut_a, fin_a = np.asarray(debut, np.int64), np.asarray(fin, np.int64)
    t, c, an, aire = t[ordre], c[ordre], an[ordre], aire[ordre]
    # Sommes par nœud par sommes cumulées (chaque nœud est un intervalle contigu de l'ordre).
    def somme(x: np.ndarray) -> np.ndarray:
        cumul = np.concatenate([np.zeros((1,) + x.shape[1:]), np.cumsum(x, axis=0)])
        return cumul[fin_a] - cumul[debut_a]
    a_noeud = somme(aire)
    centre = somme(c * aire[:, None]) / np.maximum(a_noeud, 1e-300)[:, None]
    vide = a_noeud <= 0
    if vide.any():                         # nœud de triangles d'aire nulle : centre géométrique
        cg = somme(c) / (fin_a - debut_a)[:, None]
        centre[vide] = cg[vide]
    dipole = somme(an)
    # M = Σ a (c - p) nᵀ = Σ (c ⊗ an) - p ⊗ Σ an
    moment = somme(np.einsum("ij,ik->ijk", c, an)) - np.einsum("ij,ik->ijk", centre, dipole)
    rayon = _rayons(t, centre, debut_a, fin_a)
    return Arbre(np.ascontiguousarray(t), debut_a, fin_a, np.asarray(gauche, np.int64),
                 np.asarray(droite, np.int64), centre, rayon, dipole, np.ascontiguousarray(moment))


@njit(cache=True, parallel=True)
def _rayons(t, centre, debut, fin):
    r = np.zeros(len(debut))
    for k in prange(len(debut)):
        m = 0.0
        for i in range(debut[k], fin[k]):
            for s in range(3):
                d = 0.0
                for x in range(3):
                    e = t[i, s, x] - centre[k, x]
                    d += e * e
                if d > m:
                    m = d
        r[k] = math.sqrt(m)
    return r


@njit(cache=True, inline="always")
def _angle_solide(t, i, qx, qy, qz):
    ax, ay, az = t[i, 0, 0] - qx, t[i, 0, 1] - qy, t[i, 0, 2] - qz
    bx, by, bz = t[i, 1, 0] - qx, t[i, 1, 1] - qy, t[i, 1, 2] - qz
    cx, cy, cz = t[i, 2, 0] - qx, t[i, 2, 1] - qy, t[i, 2, 2] - qz
    la = math.sqrt(ax * ax + ay * ay + az * az)
    lb = math.sqrt(bx * bx + by * by + bz * bz)
    lc = math.sqrt(cx * cx + cy * cy + cz * cz)
    det = ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
    den = la * lb * lc + (ax * bx + ay * by + az * bz) * lc + (bx * cx + by * cy + bz * cz) * la \
        + (cx * ax + cy * ay + cz * az) * lb
    return 2.0 * math.atan2(det, den)


@njit(cache=True, parallel=True)
def _enroulements(points, t, debut, fin, gauche, droite, centre, rayon, dipole, moment, beta):
    n = len(points)
    w = np.empty(n)
    quatre_pi = 4.0 * math.pi
    tranche = 4096
    for bloc in prange((n + tranche - 1) // tranche):
        pile = np.empty(PILE, np.int64)
        for p in range(bloc * tranche, min(n, (bloc + 1) * tranche)):
            qx, qy, qz = points[p, 0], points[p, 1], points[p, 2]
            total = 0.0
            sommet = 0
            pile[0] = 0
            sommet = 1
            while sommet > 0:
                sommet -= 1
                k = pile[sommet]
                rx, ry, rz = centre[k, 0] - qx, centre[k, 1] - qy, centre[k, 2] - qz
                d2 = rx * rx + ry * ry + rz * rz
                if d2 > (beta * rayon[k]) ** 2:
                    d = math.sqrt(d2)
                    d3 = d2 * d
                    d5 = d3 * d2
                    premier = (rx * dipole[k, 0] + ry * dipole[k, 1] + rz * dipole[k, 2]) / d3
                    # trace(J M) · 4π = trace(M) / d³ - 3 ρᵀ M ρ / d⁵, M[j, i] = Σ a δ_j n_i
                    tr = moment[k, 0, 0] + moment[k, 1, 1] + moment[k, 2, 2]
                    rmr = 0.0
                    for j in range(3):
                        rj = rx if j == 0 else (ry if j == 1 else rz)
                        for i in range(3):
                            ri = rx if i == 0 else (ry if i == 1 else rz)
                            rmr += rj * moment[k, j, i] * ri
                    total += (premier + tr / d3 - 3.0 * rmr / d5) / quatre_pi
                elif gauche[k] < 0:
                    for i in range(debut[k], fin[k]):
                        total += _angle_solide(t, i, qx, qy, qz) / quatre_pi
                else:
                    pile[sommet] = gauche[k]
                    pile[sommet + 1] = droite[k]
                    sommet += 2
            w[p] = total
    return w


def enroulements(arbre: Arbre, points: np.ndarray, beta: float = BETA) -> np.ndarray:
    """Nombre d'enroulement généralisé de la surface de l'arbre en chaque point (N, 3)."""
    p = np.ascontiguousarray(points, dtype=np.float64)
    if len(p) == 0:
        return np.zeros(0)
    return _enroulements(p, arbre.triangles, arbre.debut, arbre.fin, arbre.gauche, arbre.droite, arbre.centre,
                         arbre.rayon, arbre.dipole, arbre.moment, float(beta))


def enroulements_exacts(sommets: np.ndarray, faces: np.ndarray, points: np.ndarray) -> np.ndarray:
    """Somme exacte sur tous les triangles (β infini) : la référence du développement, pour les petits maillages."""
    arbre = construire(sommets, faces)
    return enroulements(arbre, points, beta=np.inf)


def coherence_d_orientation(faces: np.ndarray) -> dict:
    """Part des arêtes portées par exactement deux faces qui les parcourent en sens opposés (1 : orientation
    cohérente partout où la surface est une variété), et somme orientée des bords : arêtes dont les parcours ne se
    compensent pas (le bord de la surface au sens des chaînes, celui que w traverse continûment)."""
    f = np.asarray(faces, dtype=np.int64)
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    cle = np.sort(e, axis=1)
    _, inverse, compte = np.unique(cle, axis=0, return_inverse=True, return_counts=True)
    inverse = inverse.reshape(-1)
    sens = np.where(e[:, 0] < e[:, 1], 1, -1)
    somme = np.bincount(inverse, weights=sens, minlength=len(compte))
    deux = compte == 2
    return {"aretes_a_deux_faces": int(deux.sum()),
            "part_coherente": float((somme[deux] == 0).mean()) if deux.any() else 1.0,
            "aretes_de_bord_oriente": int((somme != 0).sum())}
