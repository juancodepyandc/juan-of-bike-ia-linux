"""Éléments finis sur grille de voxels : élasticité linéaire 3D de tout un assemblage, sans mailleur externe.

Pourquoi des voxels : un assemblage généré a des dizaines de pièces de toutes formes (barres, coques, composants du
commerce). Un mailleur tétraédrique échoue sur une partie d'entre elles et ne relie pas les pièces entre elles ; une
grille régulière ne rate jamais, relie naturellement les pièces qui se touchent et ne demande qu'UNE matrice
élémentaire (toutes les mailles sont des cubes identiques, mises à l'échelle par le module de leur matière).

L'élément est l'hexaèdre à 8 nœuds à modes incompatibles (Wilson-Taylor, 9 modes bulles condensés) : contrairement à
l'hexaèdre trilinéaire, il ne se bloque pas en flexion et donne la contrainte d'une poutre fléchie à quelques % près
avec 2 à 3 mailles dans l'épaisseur (vérifié par tests_agi/test_engineering_fem.py contre la poutre d'Euler-Bernoulli).

Résolution : matrice creuse, gradient conjugué préconditionné par multigrille algébrique (pyamg, agrégation lissée
avec les 6 modes rigides) ; repli sur une factorisation directe pour les petits modèles.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import numpy as np

# coins de la maille (i, j, k) et leurs coordonnées naturelles ±1
COINS = np.array([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)], dtype=np.int64)
NAT = 2.0 * COINS - 1.0
GAUSS = np.array([(a, b, c) for c in (-1, 1) for b in (-1, 1) for a in (-1, 1)], dtype=float) / math.sqrt(3.0)


def _elasticite(nu: float) -> np.ndarray:
    """Matrice d'élasticité isotrope pour E = 1 (notation de Voigt, cisaillements de l'ingénieur)."""
    lam = nu / ((1 + nu) * (1 - 2 * nu))
    mu = 1.0 / (2 * (1 + nu))
    D = np.zeros((6, 6))
    D[:3, :3] = lam
    D[np.arange(3), np.arange(3)] += 2 * mu
    D[3:, 3:] = np.eye(3) * mu
    return D


def _derivees(xi: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Dérivées physiques (cube de côté 1 : d/dx = 2 d/dξ) des fonctions de forme et des modes incompatibles."""
    x, y, z = xi
    dN = np.zeros((8, 3))
    for a, (xa, ya, za) in enumerate(NAT):
        dN[a] = 0.125 * np.array([xa * (1 + ya * y) * (1 + za * z), ya * (1 + xa * x) * (1 + za * z),
                                  za * (1 + xa * x) * (1 + ya * y)])
    dP = np.diag([-2 * x, -2 * y, -2 * z])           # modes 1-ξ², 1-η², 1-ζ² : chacun ne dépend que d'une variable
    return 2.0 * dN, 2.0 * dP


def _B(dN: np.ndarray) -> np.ndarray:
    n = dN.shape[0]
    B = np.zeros((6, 3 * n))
    for a in range(n):
        dx, dy, dz = dN[a]
        c = 3 * a
        B[0, c] = dx
        B[1, c + 1] = dy
        B[2, c + 2] = dz
        B[3, c], B[3, c + 1] = dy, dx
        B[4, c + 1], B[4, c + 2] = dz, dy
        B[5, c], B[5, c + 2] = dz, dx
    return B


@lru_cache(maxsize=8)
def element(nu: float = 0.3) -> tuple[np.ndarray, np.ndarray]:
    """(K, S) du cube unité pour E = 1 : K (24×24) condensée, S (8, 6, 24) contrainte aux 8 coins.

    Pour un cube de côté h et un module E : K_h = E·h·K, σ = (E/h)·S·u."""
    D = _elasticite(nu)
    Kcc, Kci, Kii = np.zeros((24, 24)), np.zeros((24, 9)), np.zeros((9, 9))
    for g in GAUSS:
        dN, dP = _derivees(g)
        Bc, Bi = _B(dN), _B(dP)
        w = 0.125                                    # det J pour le cube unité (côté 1 ⇒ (1/2)³), poids 1
        Kcc += w * Bc.T @ D @ Bc
        Kci += w * Bc.T @ D @ Bi
        Kii += w * Bi.T @ D @ Bi
    Kii_inv = np.linalg.inv(Kii)
    K = Kcc - Kci @ Kii_inv @ Kci.T
    K = 0.5 * (K + K.T)
    S = np.zeros((8, 6, 24))
    for a, xi in enumerate(NAT):
        dN, dP = _derivees(xi)
        S[a] = D @ (_B(dN) - _B(dP) @ Kii_inv @ Kci.T)
    return K, S


# --------------------------------------------------------------------------- voxels

def _remplir_ligne(polys: list[np.ndarray], ys: np.ndarray, xs: np.ndarray) -> np.ndarray:
    """Remplissage pair-impair d'une section (polygones avec trous) aux points (xs × ys), vectorisé : chaque arête
    coupe les lignes y qu'elle enjambe ; un point est dedans si un nombre impair d'arêtes coupe sa ligne à sa gauche."""
    dedans = np.zeros((len(ys), len(xs)), dtype=bool)
    if not polys or len(ys) == 0 or len(xs) == 0:
        return dedans
    A = np.concatenate(polys)
    B = np.concatenate([np.roll(P, -1, axis=0) for P in polys])
    m = (A[:, 1][:, None] <= ys[None, :]) != (B[:, 1][:, None] <= ys[None, :])
    e, r = np.nonzero(m)
    if len(e) == 0:
        return dedans
    t = (ys[r] - A[e, 1]) / (B[e, 1] - A[e, 1])
    xi = A[e, 0] + t * (B[e, 0] - A[e, 0])
    bascule = np.zeros((len(ys), len(xs) + 1), dtype=np.int32)
    np.add.at(bascule, (r, np.searchsorted(xs, xi)), 1)
    return (np.cumsum(bascule, axis=1)[:, :-1] % 2) == 1


def voxeliser(solides: list[Any], h: float, marge: float = 0.0, sur: int = 1) -> tuple[np.ndarray, np.ndarray] | tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Grille d'étiquettes (nx, ny, nz) : indice du solide qui occupe la maille, -1 si vide.

    Coupe chaque solide (manifold3d) aux hauteurs d'échantillonnage et remplit chaque section par balayage de lignes :
    exact aux points d'échantillonnage, sans lancer de rayons. `sur` > 1 : sur-échantillonnage sur³ points par maille,
    la maille revient au solide qui en occupe le plus et rend aussi sa fraction pleine (méthode des cellules finies :
    une épaisseur de 5 mm sur des mailles de 2 mm n'est plus arrondie à 4 ou 6 mm).
    Rend (étiquettes, origine du coin de la grille[, fractions])."""
    boites = [np.array(s.bounding_box(), dtype=float).reshape(2, 3) for s in solides]
    lo = np.min([b[0] for b in boites], axis=0) - marge
    hi = np.max([b[1] for b in boites], axis=0) + marge
    n = np.maximum(1, np.ceil((hi - lo) / h - 1e-9).astype(int))
    hs = h / sur
    ns = n * sur
    xs = lo[0] + (np.arange(ns[0]) + 0.5) * hs
    ys = lo[1] + (np.arange(ns[1]) + 0.5) * hs
    zs = lo[2] + (np.arange(ns[2]) + 0.5) * hs
    compte = np.zeros((len(solides),) + tuple(n), dtype=np.int16) if sur > 1 else None
    lab = np.full(tuple(n), -1, dtype=np.int32)
    for idx, (s, b) in enumerate(zip(solides, boites)):
        i0, i1 = np.searchsorted(xs, b[0][0]), np.searchsorted(xs, b[1][0])
        j0, j1 = np.searchsorted(ys, b[0][1]), np.searchsorted(ys, b[1][1])
        k0, k1 = np.searchsorted(zs, b[0][2]), np.searchsorted(zs, b[1][2])
        if i1 <= i0 or j1 <= j0 or k1 <= k0:
            continue
        for k in range(k0, k1):
            polys = [np.asarray(p, dtype=float) for p in s.slice(float(zs[k])).to_polygons() if len(p) >= 3]
            if not polys:
                continue
            plein = _remplir_ligne(polys, ys[j0:j1], xs[i0:i1]).T          # (i, j) sous-échantillons
            if sur == 1:
                bloc = lab[i0:i1, j0:j1, k]
                bloc[(bloc < 0) & plein] = idx
            else:
                ii, jj = np.nonzero(plein)
                if len(ii):
                    plan = np.bincount(((ii + i0) // sur) * n[1] + (jj + j0) // sur, minlength=n[0] * n[1])
                    compte[idx][:, :, k // sur] += plan.reshape(n[0], n[1]).astype(np.int16)
    if sur == 1:
        return lab, lo
    total = compte.sum(axis=0)
    gagnant = np.argmax(compte, axis=0)
    frac = np.minimum(total, sur ** 3) / float(sur ** 3)
    lab = np.where(total > 0, gagnant, -1).astype(np.int32)
    return lab, lo, frac


# --------------------------------------------------------------------------- modèle

# Raideur d'une maille partiellement pleine : E·φ^1,5. Au prorata simple (E·φ), une couche à moitié pleine en peau
# d'une plaque fléchie est étalée sur toute la hauteur de sa maille, donc plus loin de la fibre neutre que la matière
# réelle : la console de la théorie des poutres sort 20 à 26 % trop raide (2,2 à 2,5 mailles dans l'épaisseur).
# Étalonnage sur la console F L³ / 3EI, épaisseurs de 2,2 à 3,5 mailles : φ^1,5 reste à ±7 % (φ : −26 %, φ² : +11 %).
EXPOSANT_RAIDEUR_PARTIELLE = 1.5


@dataclass
class Modele:
    """Assemblage voxelisé. `E` et `rho` par étiquette (MPa, g/cm³), `h` en mm."""
    lab: np.ndarray
    origine: np.ndarray
    h: float
    E: np.ndarray
    rho: np.ndarray
    nu: float = 0.3
    frac: np.ndarray | None = None                   # fraction pleine de chaque maille de la grille (cellules finies)
    # remplis par preparer()
    elems: np.ndarray = field(default=None)          # (ne, 3) indices i, j, k des mailles pleines
    phi: np.ndarray = field(default=None)            # (ne,) fraction pleine
    mat: np.ndarray = field(default=None)            # (ne,) étiquette
    noeuds: np.ndarray = field(default=None)         # (ne, 8) numéro de nœud
    xyz: np.ndarray = field(default=None)            # (nn, 3) position des nœuds (mm)
    cle_noeuds: np.ndarray = field(default=None)

    def preparer(self) -> "Modele":
        self.elems = np.argwhere(self.lab >= 0)
        self.mat = self.lab[tuple(self.elems.T)]
        self.phi = self.frac[tuple(self.elems.T)] if self.frac is not None else np.ones(len(self.elems))
        n = np.array(self.lab.shape) + 1
        cles = ((self.elems[:, None, :] + COINS[None]) @ np.array([n[1] * n[2], n[2], 1]))   # (ne, 8)
        uniques, inv = np.unique(cles.ravel(), return_inverse=True)
        self.noeuds = inv.reshape(cles.shape)
        self.cle_noeuds = uniques
        ijk = np.stack([uniques // (n[1] * n[2]), (uniques // n[2]) % n[1], uniques % n[2]], axis=1)
        self.xyz = self.origine + ijk * self.h
        return self

    @property
    def ne(self) -> int:
        return len(self.elems)

    @property
    def nn(self) -> int:
        return len(self.xyz)

    def centres(self) -> np.ndarray:
        return self.origine + (self.elems + 0.5) * self.h

    def masses_g(self) -> np.ndarray:
        return self.rho[self.mat] * self.phi * (self.h ** 3) * 1e-3

    def raideurs(self) -> np.ndarray:
        """Coefficient de raideur de chaque maille (E·φ^1,5·h), le même pour K et pour les forces internes."""
        return self.E[self.mat] * self.phi ** EXPOSANT_RAIDEUR_PARTIELLE * self.h

    def rigidite(self):
        import scipy.sparse as sp
        K0, _ = element(self.nu)
        ddl = (3 * self.noeuds[:, :, None] + np.arange(3)[None, None]).reshape(self.ne, 24)
        coef = self.raideurs()
        lignes = np.repeat(ddl, 24, axis=1).ravel()
        cols = np.tile(ddl, (1, 24)).ravel()
        vals = (coef[:, None] * K0.ravel()[None]).ravel()
        K = sp.coo_matrix((vals, (lignes, cols)), shape=(3 * self.nn, 3 * self.nn)).tocsr()
        K.sum_duplicates()
        return K, ddl

    def contraintes(self, u: np.ndarray) -> np.ndarray:
        """Von Mises lissé aux nœuds, par étiquette : (nn, n_etiquettes) — moyenne des coins des mailles de la même
        pièce (une pièce voisine plus raide ne fausse pas la contrainte de l'autre), NaN où la pièce n'a pas le nœud."""
        _, S = element(self.nu)
        ddl = (3 * self.noeuds[:, :, None] + np.arange(3)[None, None]).reshape(self.ne, 24)
        ue = u[ddl]                                                           # (ne, 24)
        sig = np.einsum("kij,ej->eki", S, ue) * (self.E[self.mat] / self.h)[:, None, None]   # (ne, 8, 6)
        net = len(self.E)
        somme = np.zeros((self.nn, net, 6))
        compte = np.zeros((self.nn, net))
        w = self.phi                                   # une maille presque vide pèse peu dans la moyenne au nœud
        for a in range(8):
            np.add.at(somme, (self.noeuds[:, a], self.mat), sig[:, a] * w[:, None])
            np.add.at(compte, (self.noeuds[:, a], self.mat), w)
        with np.errstate(invalid="ignore", divide="ignore"):
            s = somme / compte[..., None]
        sx, sy, sz, txy, tyz, tzx = (s[..., i] for i in range(6))
        vm = np.sqrt(0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2) + 3 * (txy ** 2 + tyz ** 2 + tzx ** 2))
        vm[compte == 0] = np.nan
        return vm


def modes_rigides(xyz: np.ndarray) -> np.ndarray:
    n = len(xyz)
    B = np.zeros((3 * n, 6))
    c = xyz - xyz.mean(axis=0)
    for d in range(3):
        B[d::3, d] = 1.0
    B[0::3, 3], B[1::3, 3] = -c[:, 1], c[:, 0]
    B[1::3, 4], B[2::3, 4] = -c[:, 2], c[:, 1]
    B[0::3, 5], B[2::3, 5] = c[:, 2], -c[:, 0]
    return B


def appuis_isostatiques(xyz: np.ndarray) -> np.ndarray:
    """Six ddl bloqués qui arrêtent les 6 mouvements de corps rigide sans rien contraindre d'autre (3-2-1) : le nœud A
    le plus excentré dans les 3 directions ; B, le plus loin de A, selon les 2 axes du repère les plus perpendiculaires
    à AB ; C, le plus loin de la droite AB, selon l'axe où le déplace une rotation autour de AB. Pour un corps libre en
    équilibre (relâchement inertiel), leurs réactions sont nulles : la déformée n'en dépend pas. Rend les ddl."""
    c = xyz.mean(axis=0)
    A = int(np.argmax(np.linalg.norm(xyz - c, axis=1)))
    B = int(np.argmax(np.linalg.norm(xyz - xyz[A], axis=1)))
    e1 = (xyz[B] - xyz[A]) / max(np.linalg.norm(xyz[B] - xyz[A]), 1e-12)
    r = xyz - xyz[A]
    perp = r - np.outer(r @ e1, e1)
    C = int(np.argmax(np.linalg.norm(perp, axis=1)))
    e3 = np.cross(e1, perp[C] / max(np.linalg.norm(perp[C]), 1e-12))
    axes_b = [k for k in np.argsort(np.abs(e1))[:2]]
    axe_c = int(np.argmax(np.abs(e3)))
    return np.array([3 * A, 3 * A + 1, 3 * A + 2] + [3 * B + int(k) for k in axes_b] + [3 * C + axe_c], dtype=int)


SEUIL_DIRECT_SPLU = 40000


def solveur_direct_disponible(n_ddl: int) -> bool:
    """Un solveur direct résoudra-t-il un système de cette taille (PARDISO si installé, sinon SuperLU en dessous de
    SEUIL_DIRECT_SPLU ddl) ?"""
    try:
        import pypardiso  # noqa: F401
        return True
    except ImportError:
        return n_ddl <= SEUIL_DIRECT_SPLU


def resoudre(K, f: np.ndarray, fixes: np.ndarray, xyz: np.ndarray, *, ressort: float = 0.0,
             appuis: np.ndarray | None = None, tol: float = 1e-6, maxiter: int = 800,
             cache: dict[str, Any] | None = None) -> tuple[np.ndarray, dict[str, Any]]:
    """K u = f avec les ddl `fixes` à zéro ; `f` (n,) ou plusieurs seconds membres (n, m) : la hiérarchie multigrille
    est construite une fois. `cache` (dict tenu par l'appelant) : pour une suite de systèmes voisins (itérations de
    contact, où seuls les ressorts d'interface changent), la hiérarchie multigrille est gardée d'un appel à l'autre et
    sert de préconditionneur au gradient conjugué sur la nouvelle matrice, parti de la solution précédente — sans
    PARDISO (macOS), la reconstruire à chaque itération coûtait l'essentiel du temps. `appuis` : ddl bloqués d'un corps libre en équilibre (voir appuis_isostatiques). `ressort` : raideur ajoutée sur tous les ddl (à éviter : elle porte une part de la charge)."""
    import scipy.sparse as sp
    import scipy.sparse.linalg as spla
    n = K.shape[0]
    if appuis is not None and len(appuis):
        fixes = np.union1d(fixes, appuis)
    libres = np.setdiff1d(np.arange(n), fixes)
    Kl = K[libres][:, libres]
    if ressort > 0:
        Kl = Kl + sp.identity(len(libres), format="csr") * ressort
    F = f.reshape(n, -1)
    U = np.zeros_like(F)
    info: dict[str, Any] = {"ddl": int(len(libres))}
    try:
        import pypardiso                          # MKL PARDISO (gratuit, pip) : direct, multicœur, robuste au contraste
    except ImportError:                           # de raideur qui fait diverger le multigrille
        pypardiso = None
    if pypardiso is not None and len(libres) > 3000:
        X = pypardiso.spsolve(Kl.tocsr(), np.ascontiguousarray(F[libres]))
        U[libres] = X.reshape(len(libres), -1)
        info["methode"] = "directe (PARDISO)"
        r = Kl @ U[libres] - F[libres]
        info["residu_relatif"] = float(np.linalg.norm(r) / max(np.linalg.norm(F[libres]), 1e-30))
    elif len(libres) <= SEUIL_DIRECT_SPLU:
        lu = spla.splu(Kl.tocsc())
        for c in range(F.shape[1]):
            U[libres, c] = lu.solve(F[libres, c])
        info["methode"] = "directe"
    else:
        import pyamg
        cle = (len(libres), int(libres[0]) if len(libres) else 0, int(libres[-1]) if len(libres) else 0, F.shape[1])
        reutilise = cache is not None and cache.get("cle") == cle and cache.get("ml") is not None
        if reutilise:
            ml = cache["ml"]
        else:
            B = modes_rigides(xyz)[libres]
            ml = pyamg.smoothed_aggregation_solver(Kl, B=B, strength=("symmetric", {"theta": 0.02}), max_coarse=500,
                                                  coarse_solver="splu")
        its, rel = [], []
        for c in range(F.shape[1]):
            residus: list[float] = []
            if reutilise:
                x0 = cache["x"][:, c] if cache.get("x") is not None else None
                x, _ = pyamg.krylov.cg(Kl.tocsr(), F[libres, c], x0=x0, tol=tol, maxiter=maxiter,
                                       M=ml.aspreconditioner(cycle="V"), residuals=residus)
                b0 = float(np.linalg.norm(F[libres, c]))
                residus = [b0] + list(residus) if residus else residus
                U[libres, c] = x
            else:
                U[libres, c] = ml.solve(F[libres, c], tol=tol, accel="cg", maxiter=maxiter, residuals=residus)
            its.append(len(residus))
            rel.append(float(residus[-1] / max(residus[0], 1e-30)) if residus else None)
        if cache is not None:
            cache.update(cle=cle, ml=ml, x=U[libres].copy())
        info["hierarchie_reutilisee"] = bool(reutilise)
        # un seul second membre (f à une dimension) : des nombres, comme la voie directe ; sinon un par colonne
        info.update(methode="gc + multigrille algébrique",
                    iterations=its[0] if f.ndim == 1 else its, residu_relatif=rel[0] if f.ndim == 1 else rel,
                    converge=all(x is not None and x <= 10 * tol for x in rel))
    import os, sys, time as _t
    if os.environ.get("AURORA_FEM_TRACE"):
        print(f"[fem] ddl={len(libres)} {info.get('methode')} it={info.get('iterations')}", file=sys.stderr, flush=True)
    return (U[:, 0] if f.ndim == 1 else U), info
