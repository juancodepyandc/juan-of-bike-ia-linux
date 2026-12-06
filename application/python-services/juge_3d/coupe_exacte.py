"""Test exact d'une coupe entre deux triangles, en rationnels sur leurs coordonnées flottantes lues exactement.

Origine (06/12/2026) : `juge_3d.impression` signalait 16 à 17 paires de triangles « qui se coupent » sur le solide
du fauteuil (`juge/imprimable/20261206/fauteuil/paires_signalees/`). Toutes : aucun sommet partagé, plans à moins de
0,0005° l'un de l'autre, sommets de l'un à 0,5 à 2 × 10⁻⁹ de la taille du plan de l'autre — deux triangles d'une
même face plane, séparés dans leur plan. Le test flottant de l'instrument travaille à `ECART` = 10⁻⁹ × la taille,
sous la résolution d'un fichier en simple précision (≈ 10⁻⁷ relative) : la droite d'intersection de deux plans
presque confondus y est mal conditionnée et l'instrument annonce une coupe qui n'existe pas. Aucune de ces paires
ne se coupe en arithmétique exacte.

Règle : une paire signalée par le test flottant n'est comptée que si l'arithmétique exacte confirme que les deux
triangles ont en commun un segment de longueur non nulle (plans sécants) ou une aire non nulle (coplanaires). Un
contact en un seul point n'est pas une coupe. Le seuil du juge (au plus 0) ne change pas : seule la mesure devient
exacte. Le test ne voit que les paires déjà signalées ; il ne peut qu'en retirer, jamais en ajouter.
"""
from __future__ import annotations

from fractions import Fraction as Q
from typing import Sequence

Point = Sequence[Q]


def _q(t) -> list[list[Q]]:
    return [[Q(float(c)) for c in p] for p in t]


def _moins(a: Point, b: Point) -> list[Q]:
    return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]


def _vect(u: Point, v: Point) -> list[Q]:
    return [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]


def _scal(u: Point, v: Point) -> Q:
    return u[0] * v[0] + u[1] * v[1] + u[2] * v[2]


def _signe(x: Q) -> int:
    return (x > 0) - (x < 0)


def _aire_commune_positive(A: list[list[Q]], B: list[list[Q]], n: list[Q]) -> bool:
    """Coplanaires : l'intersection des deux triangles a-t-elle une aire non nulle ? Découpage de A par les trois
    demi-plans de B (Sutherland-Hodgman) en projection sur le plan de coordonnées le moins incliné, exact."""
    k = max(range(3), key=lambda i: abs(n[i]))
    garde = [i for i in range(3) if i != k]
    a = [(p[garde[0]], p[garde[1]]) for p in A]
    b = [(p[garde[0]], p[garde[1]]) for p in B]

    def o2(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    sens = _signe(o2(*b))
    a_sens = _signe(o2(*a))
    if sens == 0 or a_sens == 0:
        return False  # triangle dégénéré : aire nulle
    poly = a
    for i in range(3):
        p, q = b[i], b[(i + 1) % 3]
        sortie = []
        for j in range(len(poly)):
            c, d = poly[j], poly[(j + 1) % len(poly)]
            sc, sd = sens * o2(p, q, c), sens * o2(p, q, d)
            if sc >= 0:
                sortie.append(c)
            if (sc > 0 > sd) or (sc < 0 < sd):
                t = sc / (sc - sd)
                sortie.append((c[0] + t * (d[0] - c[0]), c[1] + t * (d[1] - c[1])))
        poly = sortie
        if len(poly) < 3:
            return False
    aire = sum(poly[j][0] * poly[(j + 1) % len(poly)][1] - poly[(j + 1) % len(poly)][0] * poly[j][1]
               for j in range(len(poly)))
    return aire != 0


def coupe_exacte(A_flottant, B_flottant) -> bool:
    """Vrai si les deux triangles ont en commun un segment de longueur non nulle (plans sécants) ou une aire non
    nulle (coplanaires), en arithmétique exacte."""
    A, B = _q(A_flottant), _q(B_flottant)
    nA = _vect(_moins(A[1], A[0]), _moins(A[2], A[0]))
    nB = _vect(_moins(B[1], B[0]), _moins(B[2], B[0]))
    if not any(nA) or not any(nB):
        return False  # triangle dégénéré : ni segment ni aire
    hB = [_scal(nA, _moins(p, A[0])) for p in B]   # hauteurs de B sur le plan de A
    hA = [_scal(nB, _moins(p, B[0])) for p in A]
    sB, sA = [_signe(h) for h in hB], [_signe(h) for h in hA]
    if all(x > 0 for x in sB) or all(x < 0 for x in sB) or all(x > 0 for x in sA) or all(x < 0 for x in sA):
        return False
    if not any(sB):
        return _aire_commune_positive(A, B, nA)
    d = _vect(nA, nB)
    if not any(d):
        return False  # plans parallèles distincts (déjà exclus) ou confondus (traité plus haut)

    def intervalle(T, h):
        """Projection sur `d` de T ∩ (plan de l'autre), avec `h` les hauteurs de T sur ce plan."""
        ts = []
        for i in range(3):
            if h[i] == 0:
                ts.append(_scal(d, T[i]))
            j = (i + 1) % 3
            if (h[i] > 0 > h[j]) or (h[i] < 0 < h[j]):
                t = h[i] / (h[i] - h[j])
                p = [T[i][k] + t * (T[j][k] - T[i][k]) for k in range(3)]
                ts.append(_scal(d, p))
        return (min(ts), max(ts)) if ts else None
    ia, ib = intervalle(A, hA), intervalle(B, hB)
    if ia is None or ib is None:
        return False
    return min(ia[1], ib[1]) > max(ia[0], ib[0])
