"""Premier impact de rayons sur une soupe de triangles, en mémoire bornée.

Le défaut corrigé (05/12/2026) : `visage_articule._rayons` passait par `trimesh.ray` sans Embree. Ce lanceur
construit, pour CHAQUE rayon, la liste des triangles dont la boîte croise la boîte du rayon prolongé jusqu'aux
bornes du maillage, puis teste tous ces couples à la fois : la mémoire croît comme rayons × triangles candidats.
L'occultation ambiante de la cavité buccale (64 rayons par sommet de la poche, rayons dans toutes les directions)
dépassait ainsi 10 Go sur la tête construite du test (102 400 faces) et le processus était tué.

La loi : une hiérarchie de boîtes englobantes (BVH, découpe à la médiane des centres sur l'axe le plus long,
feuilles de `FEUILLE` triangles au plus) et, pour chaque rayon, une descente avec pile qui ne visite que les boîtes
traversées plus près que l'impact déjà trouvé ; test rayon-triangle de Möller-Trumbore (1997). La mémoire est
O(triangles + rayons), le temps O(rayons · log triangles) sur une scène ordinaire. Le test est celui de `trimesh.ray.ray_triangle`, avec une marge barycentrique
(`TOLERANCE_BARY`) pour qu'un rayon ne passe pas par la fente d'une couture ; seule la vitesse dépend de la hiérarchie.

Compilé par numba (déjà présent dans l'environnement de l'application) ; les rayons sont répartis sur les cœurs.
"""
from __future__ import annotations

import numpy as np
from numba import njit, prange

FEUILLE = 4            # triangles par feuille au plus (compromis classique : 2 à 8)
TOLERANCE_BARY = 1e-9  # un rayon qui passe dans la fente d'une couture (sommets dédoublés écartés d'un
#                        arrondi, ~1e-16 relatif) ou sur une arête touche quand même : marge barycentrique sans
#                        dimension, bien au-dessus de l'arrondi et sans effet géométrique visible
PROFONDEUR_PILE = 64   # une découpe à la médiane borne la profondeur à log2(triangles / FEUILLE) + 1 < 64


@njit(cache=True)
def _construire(centres: np.ndarray, bmin_t: np.ndarray, bmax_t: np.ndarray, feuille: int):
    n = centres.shape[0]
    ordre = np.arange(n)
    capacite = max(1, 2 * n - 1)                  # chaque feuille porte au moins un triangle : ≤ 2n − 1 nœuds
    nmin = np.empty((capacite, 3))
    nmax = np.empty((capacite, 3))
    gauche = np.full(capacite, -1, np.int64)      # enfant gauche (l'enfant droit suit : droite[k])
    droite = np.full(capacite, -1, np.int64)
    debut = np.zeros(capacite, np.int64)
    compte = np.zeros(capacite, np.int64)
    pile_noeud = np.empty(PROFONDEUR_PILE * 2, np.int64)
    pile_a = np.empty(PROFONDEUR_PILE * 2, np.int64)
    pile_b = np.empty(PROFONDEUR_PILE * 2, np.int64)
    noeuds = 1
    haut = 0
    pile_noeud[0], pile_a[0], pile_b[0] = 0, 0, n
    haut = 1
    while haut > 0:
        haut -= 1
        k, a, b = pile_noeud[haut], pile_a[haut], pile_b[haut]
        lo = np.full(3, np.inf)
        hi = np.full(3, -np.inf)
        clo = np.full(3, np.inf)
        chi = np.full(3, -np.inf)
        for i in range(a, b):
            t = ordre[i]
            for d in range(3):
                lo[d] = min(lo[d], bmin_t[t, d])
                hi[d] = max(hi[d], bmax_t[t, d])
                clo[d] = min(clo[d], centres[t, d])
                chi[d] = max(chi[d], centres[t, d])
        nmin[k] = lo
        nmax[k] = hi
        etendue = chi - clo
        axe = int(np.argmax(etendue))
        if b - a <= feuille or etendue[axe] <= 0.0:
            debut[k], compte[k] = a, b - a
            continue
        sous = ordre[a:b]
        tri = np.argsort(centres[sous, axe], kind="mergesort")
        ordre[a:b] = sous[tri]
        m = (a + b) // 2
        g, dr = noeuds, noeuds + 1
        noeuds += 2
        gauche[k], droite[k] = g, dr
        pile_noeud[haut], pile_a[haut], pile_b[haut] = g, a, m
        haut += 1
        pile_noeud[haut], pile_a[haut], pile_b[haut] = dr, m, b
        haut += 1
    return nmin[:noeuds], nmax[:noeuds], gauche[:noeuds], droite[:noeuds], debut[:noeuds], compte[:noeuds], ordre


@njit(cache=True, inline="always")
def _boite(o0, o1, o2, i0, i1, i2, lo, hi, tmax):
    t0 = 0.0
    t1 = tmax
    for d, o, inv in ((0, o0, i0), (1, o1, i1), (2, o2, i2)):
        ta = (lo[d] - o) * inv
        tb = (hi[d] - o) * inv
        if ta > tb:
            ta, tb = tb, ta
        if ta > t0:
            t0 = ta
        if tb < t1:
            t1 = tb
        if t0 > t1:
            return False
    return True


@njit(cache=True, parallel=True)
def _lancer(v0, e1, e2, nmin, nmax, gauche, droite, debut, compte, ordre, origines, directions, eps, tol):
    r = origines.shape[0]
    sortie = np.full(r, np.inf)
    for q in prange(r):
        o0, o1, o2 = origines[q, 0], origines[q, 1], origines[q, 2]
        d0, d1, d2 = directions[q, 0], directions[q, 1], directions[q, 2]
        i0 = 1.0 / d0 if d0 != 0.0 else np.inf
        i1 = 1.0 / d1 if d1 != 0.0 else np.inf
        i2 = 1.0 / d2 if d2 != 0.0 else np.inf
        meilleur = np.inf
        pile = np.empty(PROFONDEUR_PILE, np.int64)
        haut = 1
        pile[0] = 0
        while haut > 0:
            haut -= 1
            k = pile[haut]
            if not _boite(o0, o1, o2, i0, i1, i2, nmin[k], nmax[k], meilleur):
                continue
            if gauche[k] < 0:
                for i in range(debut[k], debut[k] + compte[k]):
                    t = ordre[i]
                    a0, a1, a2 = e1[t, 0], e1[t, 1], e1[t, 2]
                    b0, b1, b2 = e2[t, 0], e2[t, 1], e2[t, 2]
                    p0 = d1 * b2 - d2 * b1
                    p1 = d2 * b0 - d0 * b2
                    p2 = d0 * b1 - d1 * b0
                    det = a0 * p0 + a1 * p1 + a2 * p2
                    if abs(det) < eps:
                        continue
                    inv = 1.0 / det
                    s0, s1, s2 = o0 - v0[t, 0], o1 - v0[t, 1], o2 - v0[t, 2]
                    u = (s0 * p0 + s1 * p1 + s2 * p2) * inv
                    if u < -tol or u > 1.0 + tol:
                        continue
                    c0 = s1 * a2 - s2 * a1
                    c1 = s2 * a0 - s0 * a2
                    c2 = s0 * a1 - s1 * a0
                    v = (d0 * c0 + d1 * c1 + d2 * c2) * inv
                    if v < -tol or u + v > 1.0 + tol:
                        continue
                    tt = (b0 * c0 + b1 * c1 + b2 * c2) * inv
                    if tt > 0.0 and tt < meilleur:
                        meilleur = tt
            else:
                pile[haut] = gauche[k]
                haut += 1
                pile[haut] = droite[k]
                haut += 1
        sortie[q] = meilleur
    return sortie


class Scene:
    """Soupe de triangles (n, 3, 3) prête à recevoir des rayons ; la hiérarchie est construite une fois."""

    def __init__(self, triangles: np.ndarray):
        tri = np.ascontiguousarray(np.asarray(triangles, dtype=np.float64).reshape(-1, 3, 3))
        self.nombre = len(tri)
        self.v0 = np.ascontiguousarray(tri[:, 0])
        self.e1 = np.ascontiguousarray(tri[:, 1] - tri[:, 0])
        self.e2 = np.ascontiguousarray(tri[:, 2] - tri[:, 0])
        # Tolérance du déterminant : relative à l'échelle des arêtes (un triangle vu par la tranche ne compte pas).
        echelle = float(np.median(np.linalg.norm(self.e1, axis=1))) if self.nombre else 1.0
        self.eps = 1e-12 * max(echelle, 1e-30) ** 2
        if self.nombre:
            # Boîtes élargies de la même marge que le test du triangle : sinon un rayon qui frôle une couture est
            # écarté par la boîte (bord à −1e-17 d'un rayon en 0) alors que le triangle l'aurait accepté.
            lo, hi = tri.min(axis=1), tri.max(axis=1)
            echelle_scene = float(np.abs(tri).max())
            marge = (2.0 * TOLERANCE_BARY * (hi - lo).max(axis=1) + 1e-12 * echelle_scene)[:, None]
            self.arbre = _construire(np.ascontiguousarray(tri.mean(axis=1)), np.ascontiguousarray(lo - marge),
                                     np.ascontiguousarray(hi + marge), FEUILLE)

    def premier_impact(self, origines: np.ndarray, directions: np.ndarray) -> np.ndarray:
        """Distance au premier triangle touché strictement devant l'origine (inf si aucun), le long de la
        direction normalisée."""
        o = np.ascontiguousarray(np.asarray(origines, dtype=np.float64).reshape(-1, 3))
        d = np.asarray(directions, dtype=np.float64).reshape(-1, 3)
        if self.nombre == 0 or len(o) == 0:
            return np.full(len(o), np.inf)
        norme = np.linalg.norm(d, axis=1)
        d = np.ascontiguousarray(d / np.maximum(norme, 1e-300)[:, None])
        t = _lancer(self.v0, self.e1, self.e2, *self.arbre, o, d, self.eps, TOLERANCE_BARY)
        t[norme == 0] = np.inf
        return t


def premier_impact(triangles: np.ndarray, origines: np.ndarray, directions: np.ndarray) -> np.ndarray:
    return Scene(triangles).premier_impact(origines, directions)
