"""Rétro-conception : d'un scan (nuage de points) ou d'un maillage (STL, OBJ, PLY, 3MF, glTF, sortie image→3D) à un
modèle CAO exact, coté et vérifié.

Chaîne :
  1. échantillonnage de la surface (points et normales) ; un nuage de points sans maillage est d'abord refermé par
     voxels et marching cubes au pas de la tolérance ;
  2. détection des primitives par RANSAC à consensus (plans, cylindres), affinées par moindres carrés ; chaque primitive
     garde ses paramètres, son nombre de points et son écart quadratique ;
  3. reconstruction exacte, de la plus contrainte à la plus libre, chacune validée par l'écart mesuré au maillage :
       - extrusion : un axe dont toutes les faces sont parallèles ou perpendiculaires ; la section médiane est coupée,
         ses contours deviennent segments et arcs de cercle exacts (arcs posés sur les cylindres détectés), le profil est
         extrudé ; les perçages transverses détectés sont retranchés comme cylindres exacts ;
       - révolution : un axe commun à tous les cylindres et cônes ; le profil méridien est révolu ;
       - à défaut : B-rep facetté aux faces planes fusionnées (`engineering_formats`).
     Une reconstruction n'est retenue que si l'écart maximal (Hausdorff échantillonné, dans les deux sens) et l'écart
     de volume tiennent la tolérance ;
  4. cotes : encombrement, épaisseurs, diamètres et entraxes des perçages, rayons des congés, dans le STEP et le rapport.

La tolérance par défaut vaut 0,2 % de la diagonale de la boîte englobante, bornée à [0,02 ; 0,5] mm.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np


# --------------------------------------------------------------------------- entrée

def tolerance_par_defaut(m) -> float:
    return float(min(0.5, max(0.02, 0.002 * np.linalg.norm(m.extents))))


def points_vers_maillage(points: np.ndarray, pas: float):
    """Nuage de points → maillage fermé, par fermeture morphologique à la boule : chaque point est dilaté d'un rayon R
    (la peau devient étanche malgré les trous d'échantillonnage), l'intérieur est rempli, puis tout est érodé du même R
    (la surface revient sur les points). Une ouverture plus large que 2R (perçage, lumière) reste ouverte ; R grandit
    seulement tant que la peau fuit. Grille fine (≈ espacement du scan / 1,5), bornée en mémoire."""
    import trimesh
    from scipy import ndimage
    from scipy.spatial import cKDTree
    from trimesh.voxel import ops
    pts = np.asarray(points, dtype=float)
    ech = pts if len(pts) <= 20000 else pts[np.random.default_rng(0).choice(len(pts), 20000, replace=False)]
    d_nn = float(np.median(cKDTree(pts).query(ech, k=2)[0][:, 1]))
    etendue = np.ptp(pts, axis=0)
    grille, o, pas_retenu = None, None, pas
    for facteur in (1.5, 2.0, 3.0, 4.0, 6.0, 8.0):
        rayon = facteur * d_nn
        pas_retenu = max(min(pas, d_nn / 1.5), rayon / 6, float(np.prod(etendue + 4 * rayon) / 3e7) ** (1 / 3))
        marge = int(np.ceil(rayon / pas_retenu)) + 2
        o = pts.min(0) - marge * pas_retenu
        idx = np.floor((pts - o) / pas_retenu).astype(int)
        peau = np.zeros(idx.max(0) + 1 + marge, dtype=bool)
        peau[idx[:, 0], idx[:, 1], idx[:, 2]] = True
        gonfle = ndimage.distance_transform_edt(~peau, sampling=pas_retenu) <= rayon
        plein = ndimage.binary_fill_holes(gonfle)
        if plein.sum() > 1.01 * gonfle.sum():      # l'intérieur a été rempli : la peau gonflée est étanche
            grille = ndimage.distance_transform_edt(np.pad(plein, 1), sampling=pas_retenu)[1:-1, 1:-1, 1:-1] > rayon
            break
    if grille is None:      # surface ouverte (scan d'un seul côté) : la peau gonflée tient lieu de solide
        grille = gonfle
    m = ops.matrix_to_marching_cubes(grille, pitch=pas_retenu)
    m.apply_translation(o + pas_retenu / 2)      # sommets aux centres des voxels : le voxel i couvre [o + i·pas, o + (i+1)·pas]
    m = trimesh.Trimesh(m.vertices, m.faces, process=True)
    if len(m.faces) > 60000:
        # escaliers des voxels lissés (sans changer la topologie), puis maillage réduit par décimation quadrique — gardé
        # seulement s'il reste étanche : le solide sert ensuite aux sections, à la matière de part et d'autre, au STEP
        trimesh.smoothing.filter_taubin(m, iterations=10)
        for cible in (60000, 120000, 240000):
            if cible >= len(m.faces):
                break
            try:
                d = m.simplify_quadric_decimation(face_count=cible)
            except Exception:      # noqa: BLE001 — sans la bibliothèque de décimation, le maillage complet reste utilisable
                break
            d.merge_vertices()
            if d.is_watertight and d.is_winding_consistent:
                return d
    return m


def normales_du_nuage(p: np.ndarray, m, k: int = 16) -> np.ndarray:
    """Normales d'un scan par analyse en composantes principales de ses k voisins, orientées vers l'extérieur par la
    normale de la face la plus proche du maillage refermé."""
    from scipy.spatial import cKDTree
    import trimesh
    _, voisins = cKDTree(p).query(p, k=k)
    q = p[voisins] - p[voisins].mean(1, keepdims=True)
    cov = np.einsum("nki,nkj->nij", q, q)
    _, vecs = np.linalg.eigh(cov)
    n = vecs[:, :, 0]
    _, _, fi = trimesh.proximity.closest_point(m, p)
    n *= np.sign(np.einsum("ij,ij->i", n, m.face_normals[fi]))[:, None] + (np.einsum("ij,ij->i", n, m.face_normals[fi]) == 0)[:, None]
    return n


def charger(source) -> tuple[Any, np.ndarray | None]:
    """Maillage (tout format lisible par `engineering_formats.importer`), nuage de points (.xyz, .pts, .ply sans faces)
    ou objet trimesh déjà chargé. Rend (maillage, points du scan ou None)."""
    import trimesh
    if hasattr(source, "vertices") and hasattr(source, "faces"):
        return source, None
    ch = Path(source)
    if ch.suffix.lower() in (".xyz", ".pts", ".txt", ".csv"):
        pts = np.loadtxt(ch, delimiter="," if ch.suffix.lower() == ".csv" else None, usecols=(0, 1, 2))
        return None, pts
    if ch.suffix.lower() == ".ply":
        brut = trimesh.load(str(ch), process=False)
        if isinstance(brut, trimesh.PointCloud) or not len(getattr(brut, "faces", [])):
            return None, np.asarray(brut.vertices)
    from application import engineering_formats as fmt
    objets = fmt.importer(ch)
    return trimesh.util.concatenate([o["maillage"] for o in objets]), None


def echantillonner(m, n: int = 20000, graine: int = 0) -> tuple[np.ndarray, np.ndarray]:
    import trimesh
    pts, fi = trimesh.sample.sample_surface_even(m, n, seed=graine)
    if len(pts) < n // 2:
        pts, fi = trimesh.sample.sample_surface(m, n, seed=graine)
    return np.asarray(pts), np.asarray(m.face_normals[fi])


# --------------------------------------------------------------------------- primitives

def _ajuster_plan(p: np.ndarray) -> tuple[np.ndarray, float]:
    c = p.mean(0)
    _, _, vt = np.linalg.svd(p - c, full_matrices=False)
    n = vt[2]
    return n, float(n @ c)


def _ajuster_cercle_2d(q: np.ndarray) -> tuple[np.ndarray, float]:
    """Cercle de Kåsa (moindres carrés algébriques) puis 3 itérations de Gauss-Newton géométriques."""
    A = np.c_[2 * q, np.ones(len(q))]
    b = (q ** 2).sum(1)
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    c = sol[:2]
    r = math.sqrt(max(sol[2] + c @ c, 1e-12))
    for _ in range(3):
        d = q - c
        di = np.linalg.norm(d, axis=1) + 1e-12
        J = np.c_[-d / di[:, None], -np.ones(len(q))]
        res = di - r
        delta, *_ = np.linalg.lstsq(J, -res, rcond=None)
        c, r = c + delta[:2], r + delta[2]
    return c, abs(r)


def _base_orthonormee(a: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    t = np.array([1.0, 0, 0]) if abs(a[0]) < 0.9 else np.array([0, 1.0, 0])
    u = np.cross(a, t)
    u /= np.linalg.norm(u)
    return u, np.cross(a, u)


def _ajuster_cylindre(p: np.ndarray, nrm: np.ndarray) -> dict[str, Any]:
    # axe : direction la plus perpendiculaire aux normales (plus petite valeur propre de NᵀN)
    w, v = np.linalg.eigh(nrm.T @ nrm)
    a = v[:, 0]
    u, wv = _base_orthonormee(a)
    q = np.c_[p @ u, p @ wv]
    c2, r = _ajuster_cercle_2d(q)
    centre = c2[0] * u + c2[1] * wv
    t = p @ a
    pied = centre + a * t.min()
    radial = (p - centre) - np.outer((p - centre) @ a, a)
    rd = np.linalg.norm(radial, axis=1) + 1e-12
    # perçage (matière à l'extérieur) si les normales pointent vers l'axe
    concave = float(np.mean(np.einsum("ij,ij->i", radial / rd[:, None], nrm))) < 0
    return {"type": "cylindre", "axe": a, "point": pied, "rayon": float(r), "longueur": float(t.max() - t.min()),
            "concave": concave}


def _distance(prim: dict[str, Any], p: np.ndarray) -> np.ndarray:
    if prim["type"] == "plan":
        return np.abs(p @ prim["normale"] - prim["d"])
    a = prim["axe"]
    v = p - prim["point"]
    return np.abs(np.linalg.norm(v - np.outer(v @ a, a), axis=1) - prim["rayon"])


def _accord_normales(prim: dict[str, Any], p: np.ndarray, nrm: np.ndarray, cos_min: float) -> np.ndarray:
    if prim["type"] == "plan":
        return np.abs(nrm @ prim["normale"]) >= cos_min
    a = prim["axe"]
    v = p - prim["point"]
    radial = v - np.outer(v @ a, a)
    radial /= np.linalg.norm(radial, axis=1)[:, None] + 1e-12
    return np.abs(np.einsum("ij,ij->i", radial, nrm)) >= cos_min


def detecter_primitives(p: np.ndarray, nrm: np.ndarray, tol: float, *, essais: int = 400, part_min: float = 0.004,
                        graine: int = 0) -> list[dict[str, Any]]:
    """RANSAC à consensus, primitive par primitive : à chaque tour, le plan ou le cylindre qui explique le plus de points
    restants (distance ≤ tol, normale à moins de 15°), affiné par moindres carrés sur ses points ; arrêt quand la meilleure
    explique moins de `part_min` du nuage."""
    from scipy.spatial import cKDTree
    rng = np.random.default_rng(graine)
    arbre = cKDTree(p)
    rayon_voisin = 0.05 * float(np.linalg.norm(np.ptp(p, axis=0)))
    reste = np.ones(len(p), dtype=bool)
    out = []
    cos_min = math.cos(math.radians(15))
    n_min = max(12, int(part_min * len(p)))
    echecs = 0
    while reste.sum() >= n_min and echecs < 4:
        idx_tous = np.flatnonzero(reste)
        # les candidats sont notés sur un sous-échantillon (au plus 4000 points) ; la sélection finale porte sur tous
        idx = idx_tous if len(idx_tous) <= 4000 else rng.choice(idx_tous, 4000, replace=False)
        n_min_ech = max(4, int(n_min * len(idx) / len(idx_tous)))
        meilleur, score = None, 0
        for _ in range(essais):
            i = rng.choice(idx)
            # plan : point et normale échantillonnés
            cand = {"type": "plan", "normale": nrm[i], "d": float(nrm[i] @ p[i])}
            ok = (_distance(cand, p[idx]) <= tol) & _accord_normales(cand, p[idx], nrm[idx], cos_min)
            if ok.sum() > score:
                meilleur, score = cand, int(ok.sum())
            # cylindre : deux points voisins (même surface probable) aux normales non parallèles
            _, vk = arbre.query(p[i], k=24)
            voisins = [k for k in np.atleast_1d(vk)[1:] if reste[k] and np.linalg.norm(p[k] - p[i]) <= rayon_voisin]
            if not voisins:
                continue
            j = voisins[rng.integers(len(voisins))]
            ax = np.cross(nrm[i], nrm[j])
            if np.linalg.norm(ax) < 0.05:
                continue
            ax /= np.linalg.norm(ax)
            u, w = _base_orthonormee(ax)
            # centre : intersection des deux droites normales projetées dans le plan ⟂ axe
            P = np.array([[p[i] @ u, p[i] @ w], [p[j] @ u, p[j] @ w]])
            N = np.array([[nrm[i] @ u, nrm[i] @ w], [nrm[j] @ u, nrm[j] @ w]])
            M = np.array([N[0], -N[1]]).T
            if abs(np.linalg.det(M)) < 1e-6:
                continue
            s_, t_ = np.linalg.solve(M, P[1] - P[0])
            c2 = P[0] + s_ * N[0]
            r = float(np.linalg.norm(P[0] - c2))
            if not (tol < r < 10 * np.ptp(p, axis=0).max()):
                continue
            cand = {"type": "cylindre", "axe": ax, "point": c2[0] * u + c2[1] * w, "rayon": r}
            ok = (_distance(cand, p[idx]) <= tol) & _accord_normales(cand, p[idx], nrm[idx], cos_min)
            if ok.sum() > score:
                meilleur, score = cand, int(ok.sum())
        if meilleur is None or score < n_min_ech:
            echecs += 1
            continue
        idx = idx_tous
        sel = idx[(_distance(meilleur, p[idx]) <= tol) & _accord_normales(meilleur, p[idx], nrm[idx], cos_min)]
        if len(sel) < n_min:
            echecs += 1
            continue
        echecs = 0
        if meilleur["type"] == "plan":
            n_, d_ = _ajuster_plan(p[sel])
            if n_ @ meilleur["normale"] < 0:
                n_, d_ = -n_, -d_
            prim = {"type": "plan", "normale": n_, "d": d_}
        else:
            prim = _ajuster_cylindre(p[sel], nrm[sel])
        sel2 = idx[(_distance(prim, p[idx]) <= 1.5 * tol) & _accord_normales(prim, p[idx], nrm[idx], cos_min)]
        if len(sel2) < 0.8 * len(sel):
            # l'affinage a dégradé le consensus (échantillon mélangé) : on garde la primitive du tirage
            prim = dict(meilleur)
            if prim["type"] == "cylindre":
                t_ = p[sel] @ prim["axe"]
                v_ = p[sel] - prim["point"]
                rad = v_ - np.outer(v_ @ prim["axe"], prim["axe"])
                prim.update({"point": prim["point"] + prim["axe"] * t_.min(), "longueur": float(np.ptp(t_)),
                             "concave": float(np.mean(np.einsum("ij,ij->i", rad, nrm[sel]))) < 0})
            sel2 = sel
        sel = sel2
        prim["points"] = int(len(sel))
        prim["ecart_rms"] = float(np.sqrt(np.mean(_distance(prim, p[sel]) ** 2)))
        prim["_sel"] = sel
        out.append(prim)
        reste[sel] = False
    return out


# --------------------------------------------------------------------------- reconstruction exacte

def corriger_concavite(m, prims: list[dict[str, Any]], p: np.ndarray, delta: float) -> int:
    """Perçage ou bossage décidé par le solide refermé plutôt que par les normales (peu sûres sur un scan près des petits
    détails) : de part et d'autre de chaque point du cylindre, à `delta` le long du rayon, où est la matière ?
    Rend le nombre de cylindres corrigés."""
    if not getattr(m, "is_watertight", False):
        return 0
    rng = np.random.default_rng(0)
    corriges = 0
    for pr in prims:
        if pr["type"] != "cylindre" or "_sel" not in pr:
            continue
        sel = np.flatnonzero(pr["_sel"]) if np.asarray(pr["_sel"]).dtype == bool else np.asarray(pr["_sel"])
        if len(sel) == 0:
            continue
        q = p[rng.choice(sel, min(200, len(sel)), replace=False)]
        a = pr["axe"] / np.linalg.norm(pr["axe"])
        rad = (q - pr["point"]) - np.outer((q - pr["point"]) @ a, a)
        rad /= np.linalg.norm(rad, axis=1, keepdims=True) + 1e-12
        dehors, dedans = m.contains(q + delta * rad), m.contains(q - delta * rad)
        vote = float(np.mean(dehors.astype(float) - dedans.astype(float)))   # +1 : matière loin de l'axe → perçage
        if abs(vote) >= 0.5 and (vote > 0) != bool(pr["concave"]):
            pr["concave"] = vote > 0
            corriges += 1
    return corriges


def _axes_candidats(prims: list[dict[str, Any]]) -> list[np.ndarray]:
    axes = []
    for pr in sorted(prims, key=lambda x: -x["points"]):
        a = pr["normale"] if pr["type"] == "plan" else pr["axe"]
        a = a / np.linalg.norm(a)
        if not any(abs(a @ b) > 0.999 for b in axes):
            axes.append(a)
    return axes[:6]


def _part_prismatique(prims: list[dict[str, Any]], a: np.ndarray) -> float:
    """Part des points dont la primitive est compatible avec une extrusion le long de a."""
    ok = tot = 0
    for pr in prims:
        tot += pr["points"]
        if pr["type"] == "plan":
            c = abs(pr["normale"] @ a)
            ok += pr["points"] if c > 0.999 or c < 0.02 else 0
        else:
            # cylindre d'axe parallèle (arc du profil) ou perçage transverse (retranché après l'extrusion)
            ok += pr["points"] if abs(pr["axe"] @ a) > 0.999 or (pr["concave"] and abs(pr["axe"] @ a) < 0.02) else 0
    return ok / max(tot, 1)


def _anneau_vers_aretes(anneau: np.ndarray, cercles: list[tuple[np.ndarray, float]], tol: float) -> list[tuple]:
    """Contour 2D fermé → suite de segments et d'arcs exacts. Les sommets consécutifs posés sur un même cercle détecté
    (à tol près) forment un arc ; les autres, simplifiés par Douglas-Peucker, des segments."""
    pts = anneau[:-1] if np.allclose(anneau[0], anneau[-1]) else anneau
    n = len(pts)
    lab = np.full(n, -1)
    for k, (c, r) in enumerate(cercles):
        d = np.abs(np.linalg.norm(pts - c, axis=1) - r)
        lab[(d <= tol) & (lab < 0)] = k
    # contour presque entièrement posé sur un même cercle, d'aire celle du disque : c'est ce cercle (perçage, bossage)
    if n >= 8:
        k_maj = np.bincount(lab[lab >= 0], minlength=len(cercles)).argmax() if (lab >= 0).any() else -1
        if k_maj >= 0 and np.mean(lab == k_maj) >= 0.8:
            c, r = cercles[k_maj]
            x, y = pts[:, 0], pts[:, 1]
            aire = 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))
            if abs(aire - math.pi * r * r) <= 0.05 * math.pi * r * r:
                return [("cercle", c, r)]
    # rotation pour commencer sur une frontière de label
    debut = next((i for i in range(n) if lab[i] != lab[i - 1]), 0)
    pts, lab = np.roll(pts, -debut, axis=0), np.roll(lab, -debut)
    aretes = []
    i = 0
    from shapely.geometry import LineString
    while i < n:
        j = i
        while j + 1 < n and lab[j + 1] == lab[i]:
            j += 1
        bloc = pts[i:j + 1]
        suivant = pts[(j + 1) % n]
        if lab[i] >= 0 and len(bloc) >= 3:
            c, r = cercles[lab[i]]
            def _vect(x, y):
                return x[0] * y[1] - x[1] * y[0]
            balayage = sum(abs(math.atan2(_vect(bloc[k] - c, bloc[k + 1] - c), (bloc[k] - c) @ (bloc[k + 1] - c)))
                           for k in range(len(bloc) - 1))
            if balayage > 2 * math.pi - 1e-3:
                aretes.append(("cercle", c, r))
            else:
                def _sur(q, c=c, r=r):
                    v = q - c
                    return c + r * v / (np.linalg.norm(v) + 1e-12)
                aretes.append(("arc", _sur(bloc[0]), _sur(bloc[len(bloc) // 2]), _sur(bloc[-1]), c, r))
                aretes.append(("segment", _sur(bloc[-1]), suivant))
        else:
            ligne = np.vstack([bloc, suivant])
            simp = np.asarray(LineString(ligne).simplify(tol, preserve_topology=False).coords)
            for a_, b_ in zip(simp[:-1], simp[1:]):
                if np.linalg.norm(b_ - a_) > 1e-9:
                    aretes.append(("segment", a_, b_))
        i = j + 1
    return aretes


def _ligne_support(e: tuple, lignes: list[tuple[np.ndarray, float]], tol: float):
    """Droite d'une face plane détectée qui porte ce segment (parallèle, extrémités à tol), ou None."""
    a_, b_ = np.asarray(e[1], float), np.asarray(e[2], float)
    dv = b_ - a_
    lg = np.linalg.norm(dv)
    best = None
    for n2, c in lignes:
        if lg > 1e-9 and abs(n2 @ dv) / lg < 0.05:
            # milieu à tol, extrémités à 2 tol (un coin arrondi par le maillage tire les bouts, pas le milieu)
            ec = max(abs(n2 @ a_ - c), abs(n2 @ b_ - c)) / 2
            ec = max(ec, abs(n2 @ ((a_ + b_) / 2) - c))
            if ec <= tol and (best is None or ec < best[0]):
                best = (ec, n2, c)
    return None if best is None else ("ligne", best[1], best[2])


def _affiner_par_points(aretes: list[tuple], lignes: list[tuple[np.ndarray, float]], q2: np.ndarray, arbre, tol: float) -> list[tuple]:
    """Géométrie de chaque arête refaite sur les points mesurés des flancs projetés le long de l'axe (des milliers de
    points par arête, au lieu des quelques sommets d'une section de maillage) :
    - une suite d'au moins deux segments que rien n'explique (aucune face plane détectée) et que les points mesurés
      suivent en arc de cercle devient cet arc (congé, arrondi que la détection 3D a manqué) ;
    - chaque arc est réajusté sur ses points (centre, rayon)."""
    if arbre is None or len(aretes) < 2 or any(e[0] == "cercle" for e in aretes):
        return aretes

    def _proches(polyligne: np.ndarray) -> np.ndarray:
        # points mesurés à moins de tol de la polyligne (échantillonnée au pas tol/2)
        ech = [polyligne[0]]
        for a_, b_ in zip(polyligne[:-1], polyligne[1:]):
            k = max(1, int(np.linalg.norm(b_ - a_) / (tol / 2)))
            ech += [a_ + (b_ - a_) * (i / k) for i in range(1, k + 1)]
        idx = set()
        for lst in arbre.query_ball_point(np.asarray(ech), tol):
            idx.update(lst)
        return q2[sorted(idx)] if idx else np.zeros((0, 2))

    def _arc_ajuste(pts_arc: np.ndarray, debut: np.ndarray, fin: np.ndarray):
        if len(pts_arc) < 12:
            return None
        c, r = _ajuster_cercle_2d(pts_arc)
        res = np.abs(np.linalg.norm(pts_arc - c, axis=1) - r)
        corde = np.linalg.norm(fin - debut)
        if float(np.sqrt(np.mean(res ** 2))) > tol / 3 or r > 20 * max(corde, tol):
            return None
        return c, r

    # 1) suites de segments libres → arc si les points le disent
    sortie: list[tuple] = []
    k = 0
    n = len(aretes)
    while k < n:
        if aretes[k][0] != "segment" or _ligne_support(aretes[k], lignes, tol) is not None:
            sortie.append(aretes[k])
            k += 1
            continue
        j = k
        while j + 1 < n and aretes[j + 1][0] == "segment" and _ligne_support(aretes[j + 1], lignes, tol) is None:
            j += 1
        suite = aretes[k:j + 1]
        if len(suite) >= 2:
            poly = np.array([np.asarray(e[1], float) for e in suite] + [np.asarray(suite[-1][2], float)])
            ajuste = _arc_ajuste(_proches(poly), poly[0], poly[-1])
            if ajuste is not None:
                c, r = ajuste
                milieu = poly[len(poly) // 2]
                sortie.append(("arc", poly[0], milieu, poly[-1], c, r))
                k = j + 1
                continue
        # pas un arc : si les points la suivent en ligne droite (chanfrein, flanc oblique), cette droite mesurée
        # devient un support (ajouté à `lignes`) ; _caler_sur_primitives y posera et fusionnera les segments
        poly = np.array([np.asarray(e[1], float) for e in suite] + [np.asarray(suite[-1][2], float)])
        q = _proches(poly)
        lg = np.linalg.norm(poly[-1] - poly[0])
        if len(q) >= 12 and lg > 2 * tol:
            cq = q.mean(0)
            _, _, vt = np.linalg.svd(q - cq, full_matrices=False)
            n2 = vt[1]
            res = (q - cq) @ n2
            if float(np.sqrt(np.mean(res ** 2))) <= tol / 3 and abs(n2 @ (poly[-1] - poly[0])) / lg < 0.1:
                lignes.append((n2, float(n2 @ cq)))
        sortie.extend(suite)
        k = j + 1
    # 2) arcs réajustés sur leurs points
    for i, e in enumerate(sortie):
        if e[0] == "arc":
            poly = np.array([np.asarray(e[1], float), np.asarray(e[2], float), np.asarray(e[3], float)])
            # points proches du cercle actuel et dans le secteur de l'arc
            c0, r0 = np.asarray(e[4], float), float(e[5])
            cand = q2[arbre.query_ball_point(c0, r0 + tol)]
            cand = cand[np.abs(np.linalg.norm(cand - c0, axis=1) - r0) <= tol]
            if len(cand):
                ang = np.arctan2(*(cand - c0).T[::-1])
                a0, am, a1 = (math.atan2(*(q - c0)[::-1]) for q in poly)
                bal = (a1 - a0) % (2 * math.pi)
                sens = 1 if ((am - a0) % (2 * math.pi)) < bal else -1
                rel = ((ang - a0) * sens) % (2 * math.pi)
                etendue = bal if sens > 0 else (2 * math.pi - bal)
                cand = cand[rel <= etendue]
            ajuste = _arc_ajuste(cand, poly[0], poly[-1])
            if ajuste is not None and abs(ajuste[1] - r0) <= max(tol, 0.1 * r0):
                sortie[i] = ("arc", e[1], e[2], e[3], ajuste[0], ajuste[1])
    return sortie


def _caler_sur_primitives(aretes: list[tuple], lignes: list[tuple[np.ndarray, float]], tol: float,
                          q2: np.ndarray | None = None, arbre=None) -> list[tuple]:
    """Chaque segment proche (à tol, et parallèle) d'une face plane détectée prend la droite exacte de cette face ; les
    sommets deviennent les intersections exactes des supports voisins (droite-droite, droite-cercle). Deux segments
    consécutifs sur la même droite fusionnent. Le contour ne dépend plus du maillage, seulement des faces mesurées."""
    if len(aretes) < 2 or any(e[0] == "cercle" for e in aretes):
        return aretes
    supports: list[tuple | None] = []
    for e in aretes:
        if e[0] == "arc":
            supports.append(("cercle", np.asarray(e[4], float), float(e[5])))
            continue
        supports.append(_ligne_support(e, lignes, tol))
    # fusion des segments consécutifs portés par la même droite
    k = 0
    while len(aretes) > 2 and k < len(aretes):
        j = (k + 1) % len(aretes)
        sk, sj = supports[k], supports[j]
        if (aretes[k][0] == aretes[j][0] == "segment" and sk is not None and sj is not None and sk[0] == sj[0] == "ligne"
                and np.allclose(sk[1], sj[1]) and abs(sk[2] - sj[2]) < 1e-9):
            aretes[k] = ("segment", aretes[k][1], aretes[j][2])
            del aretes[j], supports[j]
            if j < k:
                k -= 1
            continue
        k += 1

    # droites réajustées sur les points mesurés qui les longent (la détection 3D les donne à quelques centièmes près) :
    # position = médiane des points à moins de tol de la droite et dans l'étendue de ses segments
    if arbre is not None and len(q2):
        for cle in {(tuple(np.round(sp[1], 9)), round(sp[2], 9)) for sp in supports if sp is not None and sp[0] == "ligne"}:
            n2, c = np.array(cle[0]), cle[1]
            t_ = np.array([-n2[1], n2[0]])
            vals = []
            for e, sp in zip(aretes, supports):
                if sp is None or sp[0] != "ligne" or not (np.allclose(sp[1], n2) and abs(sp[2] - c) < 1e-9):
                    continue
                a_, b_ = np.asarray(e[1], float), np.asarray(e[2], float)
                lo, hi = sorted((t_ @ a_, t_ @ b_))
                marge = min(2 * tol, (hi - lo) / 4)
                proches = q2[arbre.query_ball_point((a_ + b_) / 2, np.linalg.norm(b_ - a_) / 2 + tol)]
                if len(proches):
                    sel = (np.abs(proches @ n2 - c) <= tol) & (proches @ t_ >= lo + marge) & (proches @ t_ <= hi - marge)
                    vals.append(proches[sel] @ n2)
            vals = np.concatenate(vals) if vals else np.zeros(0)
            if len(vals) >= 12:
                c_new = float(np.median(vals))
                supports = [("ligne", sp[1], c_new) if sp is not None and sp[0] == "ligne" and np.allclose(sp[1], n2)
                            and abs(sp[2] - c) < 1e-9 else sp for sp in supports]
    # coins vifs que le maillage a arrondis : une suite de segments libres entre deux arêtes portées disparaît si les
    # points mesurés qui la longent sont tous sur l'un ou l'autre support (le scan dit coin vif, pas arrondi)
    if arbre is not None and len(q2):
        def _dist_support(q, sp):
            if sp[0] == "ligne":
                return np.abs(q @ sp[1] - sp[2])
            return np.abs(np.linalg.norm(q - sp[1], axis=1) - sp[2])
        k = 0
        while len(aretes) > 3 and k < len(aretes):
            nn = len(aretes)
            if supports[k] is None and supports[k - 1] is not None:
                j = k
                while supports[j % nn] is None and j - k < nn - 2:
                    j += 1
                if supports[j % nn] is not None:
                    idx = [i % nn for i in range(k, j)]
                    poly = np.array([np.asarray(aretes[i][1], float) for i in idx] + [np.asarray(aretes[idx[-1]][2], float)])
                    ech = np.vstack([poly[i] + (poly[i + 1] - poly[i]) * f_ for i in range(len(poly) - 1)
                                     for f_ in np.linspace(0, 1, 8)])
                    proches = set()
                    for lst in arbre.query_ball_point(ech, tol):
                        proches.update(lst)
                    q = q2[sorted(proches)] if proches else np.zeros((0, 2))
                    if len(q) >= 8:
                        d = np.minimum(_dist_support(q, supports[k - 1]), _dist_support(q, supports[j % nn]))
                        if np.percentile(d, 95) <= tol:
                            for i in sorted(idx, reverse=True):
                                del aretes[i], supports[i]
                            k = 0
                            continue
            k += 1
    # raccords parasites : un petit segment libre (< 2 tol) entre deux arêtes portées disparaît, leurs supports se
    # rejoignent directement (le sommet sera leur intersection ou leur point de tangence)
    k = 0
    while len(aretes) > 3 and k < len(aretes):
        nn = len(aretes)
        e = aretes[k]
        if (e[0] == "segment" and supports[k] is None
                and np.linalg.norm(np.asarray(e[2], float) - np.asarray(e[1], float)) < 2 * tol
                and supports[k - 1] is not None and supports[(k + 1) % nn] is not None):
            del aretes[k], supports[k]
            continue
        k += 1
    # tangence : un arc qui touche presque une droite voisine (congé, bout de lumière) la touche exactement — centre
    # recalé à r des deux droites (droites sécantes), ou rayon = demi-écart (droites parallèles), ou centre poussé
    n = len(aretes)
    for k in range(n):
        if aretes[k][0] != "arc":
            continue
        c0, r0 = supports[k][1], supports[k][2]
        tang = [s_ for s_ in (supports[k - 1], supports[(k + 1) % n])
                if s_ is not None and s_[0] == "ligne" and abs(abs(s_[1] @ c0 - s_[2]) - r0) <= tol]
        c1, r1 = c0, r0
        if len(tang) == 2:
            (n1, d1), (n2, d2) = (t_[1:] for t_ in tang)
            g1, g2 = np.sign(n1 @ c0 - d1), np.sign(n2 @ c0 - d2)
            mat = np.array([n1, n2])
            if abs(np.linalg.det(mat)) > 1e-6:
                def _centre(r_):
                    return np.linalg.solve(mat, np.array([d1 + g1 * r_, d2 + g2 * r_]))
                if arbre is not None:
                    # congé entre deux droites : un seul degré de liberté, le rayon, ajusté sur les points mesurés du
                    # secteur entre les deux points de tangence
                    from scipy.optimize import minimize_scalar

                    def _cout(r_):
                        c_ = _centre(r_)
                        t1, t2 = c_ - g1 * r_ * n1, c_ - g2 * r_ * n2
                        cand = q2[arbre.query_ball_point(c_, r_ + 2 * tol)]
                        if len(cand) < 12:
                            return 1e9
                        v = cand - c_
                        cr = lambda x, y: x[..., 0] * y[..., 1] - x[..., 1] * y[..., 0]      # noqa: E731
                        a1, a2 = t1 - c_, t2 - c_
                        s12 = np.sign(cr(a1, a2))
                        dans = (np.sign(cr(a1, v)) == s12) & (np.sign(cr(v, a2)) == s12)
                        res = np.abs(np.linalg.norm(v[dans], axis=1) - r_)
                        res = res[res <= 2 * tol]
                        return float(np.mean(res ** 2)) + (1e9 if len(res) < 12 else 0.0)
                    opt = minimize_scalar(_cout, bounds=(max(r0 - 2 * tol, 0.5 * r0), r0 + 2 * tol), method="bounded",
                                          options={"xatol": 1e-4})
                    if opt.success and opt.fun < 1e8:
                        r0 = float(opt.x)
                c1, r1 = _centre(r0), r0
            elif n1 @ n2 < 0 or abs(d1 - d2) > 1e-9:
                # parallèles : position de chaque droite le long de n1
                e1, e2 = d1, (d2 if n1 @ n2 > 0 else -d2)
                r1 = abs(e1 - e2) / 2
                c1 = c0 - (n1 @ c0 - (e1 + e2) / 2) * n1
        elif len(tang) == 1:
            n1, d1 = tang[0][1:]
            g1 = np.sign(n1 @ c0 - d1)
            c1 = c0 - (n1 @ c0 - d1 - g1 * r0) * n1
        if np.linalg.norm(c1 - c0) <= 2 * tol and abs(r1 - r0) <= tol:
            supports[k] = ("cercle", c1, r1)
            e = aretes[k]
            aretes[k] = (e[0], e[1], e[2], e[3], c1, r1)

    def _projete(q, sup):
        if sup[0] == "ligne":
            return q - (sup[1] @ q - sup[2]) * sup[1]
        v = q - sup[1]
        return sup[1] + sup[2] * v / (np.linalg.norm(v) + 1e-12)

    def _inter(q, s1, s2):
        if s1[0] == "cercle" and s2[0] == "cercle":
            return _projete(q, s1)
        if s1[0] == "cercle":
            s1, s2 = s2, s1
        if s2[0] == "ligne":
            mat = np.array([s1[1], s2[1]])
            if abs(np.linalg.det(mat)) < 1e-6:
                return _projete(q, s1)
            return np.linalg.solve(mat, np.array([s1[2], s2[2]]))
        # droite ∩ cercle : le point d'intersection le plus proche du sommet mesuré (sinon le point de tangence)
        n2, c = s1[1], s1[2]
        pied = s2[1] + (c - n2 @ s2[1]) * n2
        h2 = s2[2] ** 2 - float(np.sum((pied - s2[1]) ** 2))
        if abs(h2) <= 1e-6 * max(s2[2] ** 2, 1.0):
            h2 = 0.0
        t_ = np.array([-n2[1], n2[0]])
        cands = [pied] if h2 <= 0 else [pied + math.sqrt(h2) * t_, pied - math.sqrt(h2) * t_]
        return min(cands, key=lambda x: np.linalg.norm(x - q))

    n = len(aretes)
    debuts = []
    for k in range(n):
        q = np.asarray(aretes[k][1], float)
        sp, sc = supports[k - 1], supports[k]
        if sp is not None and sc is not None:
            nq = _inter(q, sp, sc)
            # un sommet mesuré glisse au plus de 4 tol ; entre droite et cercle, jusqu'au point de tangence (≤ rayon)
            portee = max([4 * tol] + [x[2] for x in (sp, sc) if x[0] == "cercle"])
            debuts.append(nq if np.linalg.norm(nq - q) <= portee else q)
        elif sp is not None or sc is not None:
            debuts.append(_projete(q, sp if sp is not None else sc))
        else:
            debuts.append(q)
    sortie = []
    for k, e in enumerate(aretes):
        fin = debuts[(k + 1) % n]
        if e[0] == "arc":
            sortie.append(("arc", debuts[k], _projete(np.asarray(e[2], float), supports[k]), fin, e[4], e[5]))
        else:
            sortie.append(("segment", debuts[k], fin))
    return sortie


def _fil_occ(aretes: list[tuple], repere: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]):
    """Arêtes chaînées : chacune part exactement du point où finit la précédente, la dernière revient au premier point
    (pas de jour entre arêtes, quel que soit l'arrondi des ajustements)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
    from OCP.GC import GC_MakeArcOfCircle, GC_MakeSegment
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt
    o, u, w, a = repere

    def P(q):
        x = o + q[0] * u + q[1] * w
        return gp_Pnt(*map(float, x))
    fil = BRepBuilderAPI_MakeWire()
    if len(aretes) == 1 and aretes[0][0] == "cercle":
        e = aretes[0]
        c = o + e[1][0] * u + e[1][1] * w
        fil.Add(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(*map(float, c)), gp_Dir(*map(float, a))), float(e[2]))).Edge())
        return fil.Wire()
    # nœuds de la chaîne : (point de départ, type, point milieu de l'arc)
    noeuds = []
    for e in aretes:
        if e[0] == "segment":
            noeuds.append((np.asarray(e[1], float), "segment", None))
        elif e[0] == "arc":
            noeuds.append((np.asarray(e[1], float), "arc", (np.asarray(e[2], float), np.asarray(e[4], float), float(e[5]))))
    # fusion des nœuds trop proches (arêtes dégénérées)
    propres = []
    for nd in noeuds:
        if propres and np.linalg.norm(nd[0] - propres[-1][0]) < 1e-4:
            if nd[1] == "arc":
                propres[-1] = (propres[-1][0], "arc", nd[2])
            continue
        propres.append(nd)
    if len(propres) >= 2 and np.linalg.norm(propres[0][0] - propres[-1][0]) < 1e-4:
        propres.pop()
    if len(propres) < 2:
        raise ValueError("contour dégénéré")
    # extrémités des arcs posées exactement sur leur cercle (le segment voisin, qui part du même nœud, suit)
    sommets = [nd[0].copy() for nd in propres]
    for k, nd in enumerate(propres):
        if nd[1] == "arc":
            _, c2, r2 = nd[2]
            for j in (k, (k + 1) % len(propres)):
                v = sommets[j] - c2
                sommets[j] = c2 + r2 * v / (np.linalg.norm(v) + 1e-12)
    pts = [P(q) for q in sommets]
    for k, nd in enumerate(propres):
        p0, p1 = pts[k], pts[(k + 1) % len(pts)]
        if nd[1] == "arc":
            milieu, c2, r2 = nd[2]
            # arc porté par le cercle mesuré (centre et rayon exacts), parcouru du côté de son point milieu : construit
            # par trois points tous posés sur ce cercle (extrémités et vrai milieu angulaire), donc sur lui exactement
            v0, v1, vm = (np.asarray(q, float) - c2 for q in (sommets[k], sommets[(k + 1) % len(propres)], milieu))
            ang = [math.atan2(v[1], v[0]) for v in (v0, v1, vm)]
            bal = (ang[1] - ang[0]) % (2 * math.pi)
            direct = ((ang[2] - ang[0]) % (2 * math.pi)) < bal
            am = ang[0] + (bal / 2 if direct else -(2 * math.pi - bal) / 2)
            mk = GC_MakeArcOfCircle(p0, P(c2 + r2 * np.array([math.cos(am), math.sin(am)])), p1)
            courbe = mk.Value() if mk.IsDone() else GC_MakeSegment(p0, p1).Value()
        else:
            courbe = GC_MakeSegment(p0, p1).Value()
        fil.Add(BRepBuilderAPI_MakeEdge(courbe).Edge())
    if not fil.IsDone():
        raise ValueError("contour non fermé")
    return fil.Wire()


def reconstruire_extrusion(m, prims: list[dict[str, Any]], axe: np.ndarray, tol: float, retrait: float = 0.0,
                           points: np.ndarray | None = None, normales: np.ndarray | None = None):
    """Profil de la section médiane ⟂ axe, en segments et arcs exacts, extrudé sur la longueur ; perçages transverses
    retranchés. Rend (forme OCC, description) ou lève ValueError."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Vec
    a = axe / np.linalg.norm(axe)
    t = m.vertices @ a
    t0, t1 = float(t.min()), float(t.max())
    # longueur prise sur les faces d'extrémité détectées (exactes) plutôt que sur le maillage (décalé pour un scan)
    bouts = [pr["d"] * float(np.sign(pr["normale"] @ a)) for pr in prims
             if pr["type"] == "plan" and abs(pr["normale"] @ a) > 0.999]
    marge = 2 * abs(retrait) + 2 * tol
    bas = [b for b in bouts if abs(b - t0) <= marge]
    haut = [b for b in bouts if abs(b - t1) <= marge]
    if bas and haut:
        t0, t1 = min(bas), max(haut)
    u, w = _base_orthonormee(a)
    o = a * t0
    # profil = union des sections à plusieurs hauteurs : un perçage transverse ne retire de la matière qu'à certaines
    # hauteurs, l'union le referme (il est retranché ensuite comme cylindre exact)
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    niveaux = []
    for f in (0.12, 0.25, 0.37, 0.5, 0.63, 0.75, 0.88):
        sec = m.section(plane_origin=a * (t0 + f * (t1 - t0)), plane_normal=a)
        if sec is None:
            continue
        anneaux = [np.c_[d @ u, d @ w] for d in sec.discrete if len(d) >= 4]
        polys_n = sorted((Polygon(r_).buffer(0) for r_ in anneaux), key=lambda q: -q.area)
        geo = None
        for q in polys_n:                         # règle pair-impair : un contour inclus dans un autre est un trou
            geo = q if geo is None else (geo.difference(q) if geo.contains(q) else geo.symmetric_difference(q))
        if geo is not None and not geo.is_empty:
            niveaux.append(geo)
    if not niveaux:
        raise ValueError("pas de section")
    profil = unary_union(niveaux).buffer(0)
    if retrait:
        # maillage refermé d'un scan : sa surface est décalée vers l'extérieur ; le profil revient sur les points mesurés
        profil = profil.buffer(-retrait, join_style=2).buffer(0)
    cercles = []
    for pr in prims:
        if pr["type"] == "cylindre" and abs(pr["axe"] @ a) > 0.999:
            c3 = pr["point"]
            cercles.append((np.array([c3 @ u, c3 @ w]), pr["rayon"]))
    lignes = []
    for pr in prims:
        if pr["type"] == "plan" and abs(pr["normale"] @ a) < 0.02:
            n2 = np.array([pr["normale"] @ u, pr["normale"] @ w])
            ln = np.linalg.norm(n2)
            lignes.append((n2 / ln, float(pr["d"] - pr["normale"] @ o) / ln))
    q2, arbre = np.zeros((0, 2)), None
    if points is not None and normales is not None:
        from scipy.spatial import cKDTree
        flanc = np.abs(normales @ a) < 0.3            # points des flancs : ils projettent sur le contour du profil
        if flanc.sum() >= 50:
            q2 = np.c_[(points[flanc] - o) @ u, (points[flanc] - o) @ w]
            arbre = cKDTree(q2)

    def _contour(coords):
        ar = _anneau_vers_aretes(coords, cercles, tol)
        lg_ = list(lignes)          # droites mesurées propres à ce contour
        return _caler_sur_primitives(_affiner_par_points(ar, lg_, q2, arbre, tol), lg_, tol, q2, arbre)
    from shapely.geometry.polygon import orient
    morceaux = list(profil.geoms) if hasattr(profil, "geoms") else [profil]
    polys = []
    for g in morceaux:                            # tous les contours dans le sens direct ; les trous seront inversés
        polys.append(orient(Polygon(g.exterior.coords), 1.0))
        polys += [orient(Polygon(i.coords), 1.0) for i in g.interiors]
    polys.sort(key=lambda q: -abs(q.area))
    exterieurs = [q for q in polys if not any(q.within(r_) for r_ in polys if r_ is not q and abs(r_.area) > abs(q.area))]
    formes = []
    n_arcs = 0
    for ext in exterieurs:
        trous = [q for q in polys if q is not ext and q.within(ext)]
        repere = (o, u, w, a)
        ar_ext = _contour(np.asarray(ext.exterior.coords))
        face = BRepBuilderAPI_MakeFace(_fil_occ(ar_ext, repere), True)
        n_arcs += sum(1 for e in ar_ext if e[0] != "segment")
        for tq in trous:
            ar = _contour(np.asarray(tq.exterior.coords))
            n_arcs += sum(1 for e in ar if e[0] != "segment")
            fil = _fil_occ(ar, repere)
            fil.Reverse()
            face.Add(fil)
        if not face.IsDone():
            raise ValueError("face du profil impossible")
        from OCP.ShapeFix import ShapeFix_Face
        fx = ShapeFix_Face(face.Face())
        fx.Perform()
        formes.append(BRepPrimAPI_MakePrism(fx.Face(), gp_Vec(*map(float, a * (t1 - t0)))).Shape())
    forme = formes[0]
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    for f in formes[1:]:
        forme = BRepAlgoAPI_Fuse(forme, f).Shape()
    transverses = 0
    for pr in prims:
        if pr["type"] == "cylindre" and pr["concave"] and abs(pr["axe"] @ a) < 0.999:
            ax = pr["axe"] / np.linalg.norm(pr["axe"])
            # le perçage va sur sa longueur mesurée ; un bout qui débouche (vide juste après sur l'axe) traverse
            debut, longueur = pr["point"] - ax * tol, pr["longueur"] + 2 * tol
            if getattr(m, "is_watertight", False):
                tv = m.vertices @ ax
                sonde = np.array([pr["point"] - ax * 2 * tol, pr["point"] + ax * (pr["longueur"] + 2 * tol)])
                vide = ~m.contains(sonde)
                t_deb, t_fin = float(pr["point"] @ ax), float(pr["point"] @ ax + pr["longueur"])
                if vide[0]:
                    debut = pr["point"] - ax * (t_deb - tv.min() + 2 * tol)
                if vide[1]:
                    t_fin = tv.max() + 2 * tol
                longueur = t_fin - float(debut @ ax) + (0 if vide[1] else tol)
            cyl = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*map(float, debut)), gp_Dir(*map(float, ax))),
                                           pr["rayon"], longueur).Shape()
            forme = BRepAlgoAPI_Cut(forme, cyl).Shape()
            transverses += 1
    return forme, {"strategie": "extrusion", "axe": a.tolist(), "longueur_mm": t1 - t0, "contours": len(polys),
                   "arcs_exacts": n_arcs, "percages_transverses": transverses}


def _axes_de_revolution(prims: list[dict[str, Any]], tol: float) -> list[tuple[np.ndarray, np.ndarray]]:
    """Axes portés par des cylindres (les plus grands d'abord), chacun une seule fois : (point, direction)."""
    axes: list[tuple[np.ndarray, np.ndarray]] = []
    for pr in sorted((x for x in prims if x["type"] == "cylindre"), key=lambda x: -x["points"]):
        a = pr["axe"] / np.linalg.norm(pr["axe"])
        c = pr["point"]
        if not any(abs(a @ b) > 0.999 and np.linalg.norm(np.cross(c - q, b)) <= 2 * tol for q, b in axes):
            axes.append((c, a))
    return axes[:4]


def _part_revolution(prims: list[dict[str, Any]], c: np.ndarray, a: np.ndarray, tol: float) -> float:
    """Part des points dont la primitive est de révolution autour de (c, a) : plans ⟂ axe, cylindres coaxiaux."""
    ok = tot = 0
    for pr in prims:
        tot += pr["points"]
        if pr["type"] == "plan":
            ok += pr["points"] if abs(pr["normale"] @ a) > 0.999 else 0
        elif abs(pr["axe"] @ a) > 0.999 and np.linalg.norm(np.cross(pr["point"] - c, a)) <= 2 * tol:
            ok += pr["points"]
    return ok / max(tot, 1)


def reconstruire_revolution(m, prims: list[dict[str, Any]], centre: np.ndarray, axe: np.ndarray, tol: float,
                            retrait: float = 0.0, points: np.ndarray | None = None):
    """Pièce de révolution : demi-profil (rayon, hauteur) pris dans des coupes par des plans contenant l'axe, réunies ;
    arêtes refaites sur TOUS les points mesurés ramenés dans ce demi-plan (chaque point d'une surface de révolution y
    tombe sur le profil), calées sur les faces planes ⟂ axe et les cylindres coaxiaux ; profil tourné de 360°.
    Rend (forme OCC, description) ou lève ValueError."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union
    a = axe / np.linalg.norm(axe)
    t_m = (m.vertices - centre) @ a
    o = centre + a * float(t_m.min())          # origine du profil sur l'axe
    u0, _ = _base_orthonormee(a)
    r_max = float(np.linalg.norm(np.cross(m.vertices - o, a), axis=1).max())
    demi = box(0.0, -1e-6 - (t_m.max() - t_m.min()), 2 * r_max + 1, 2 * (t_m.max() - t_m.min()) + 1)
    coupes = []
    for k in range(6):
        th = math.pi * k / 6
        e = math.cos(th) * u0 + math.sin(th) * np.cross(a, u0)
        v = np.cross(a, e)
        sec = m.section(plane_origin=o, plane_normal=v)
        if sec is None:
            continue
        for signe in (1.0, -1.0):
            anneaux = [np.c_[signe * ((d - o) @ e), (d - o) @ a] for d in sec.discrete if len(d) >= 4]
            polys = sorted((Polygon(r_).buffer(0) for r_ in anneaux), key=lambda q: -q.area)
            geo = None
            for q in polys:
                geo = q if geo is None else (geo.difference(q) if geo.contains(q) else geo.symmetric_difference(q))
            if geo is not None and not geo.is_empty:
                g = geo.intersection(demi)
                if not g.is_empty:
                    coupes.append(g)
    if not coupes:
        raise ValueError("pas de coupe")
    # intersection des coupes : un détail qui n'existe que sous certains angles (perçage, méplat) n'est pas de révolution
    profil = coupes[0]
    for g in coupes[1:]:
        profil = profil.intersection(g)
    profil = profil.buffer(0)
    if retrait:
        profil = profil.buffer(-retrait, join_style=2).buffer(0)
    if profil.is_empty:
        raise ValueError("profil vide")
    morceaux = list(profil.geoms) if hasattr(profil, "geoms") else [profil]
    morceaux = [g for g in morceaux if g.area > (4 * tol) ** 2]
    if len(morceaux) != 1:
        raise ValueError(f"{len(morceaux)} morceaux de profil")
    g = morceaux[0]
    if len(g.interiors):
        raise ValueError("profil troué (tore creux) non traité")
    lignes = [(np.array([1.0, 0.0]), 0.0)]          # l'axe lui-même
    for pr in prims:
        if pr["type"] == "plan" and abs(pr["normale"] @ a) > 0.999:
            sg = float(np.sign(pr["normale"] @ a))
            lignes.append((np.array([0.0, 1.0]), pr["d"] * sg - float(o @ a)))
        elif pr["type"] == "cylindre" and abs(pr["axe"] @ a) > 0.999 and np.linalg.norm(np.cross(pr["point"] - o, a)) <= 2 * tol:
            lignes.append((np.array([1.0, 0.0]), float(pr["rayon"])))
    q2, arbre = np.zeros((0, 2)), None
    if points is not None and len(points) >= 50:
        from scipy.spatial import cKDTree
        d = points - o
        q2 = np.c_[np.linalg.norm(np.cross(d, a), axis=1), d @ a]
        arbre = cKDTree(q2)
    from shapely.geometry.polygon import orient
    anneau = np.asarray(orient(Polygon(g.exterior.coords), 1.0).exterior.coords)
    ar = _anneau_vers_aretes(anneau, [], tol)
    ar = _caler_sur_primitives(_affiner_par_points(ar, lignes, q2, arbre, tol), lignes, tol, q2, arbre)
    # le profil vit dans le demi-plan (e, a) : u = e (rayon), w = a (hauteur)
    repere = (o, u0, a, np.cross(u0, a))
    face = BRepBuilderAPI_MakeFace(_fil_occ(ar, repere), True)
    if not face.IsDone():
        raise ValueError("face du profil impossible")
    from OCP.ShapeFix import ShapeFix_Face
    fx = ShapeFix_Face(face.Face())
    fx.Perform()
    forme = BRepPrimAPI_MakeRevol(fx.Face(), gp_Ax1(gp_Pnt(*map(float, o)), gp_Dir(*map(float, a))), 2 * math.pi).Shape()
    return forme, {"strategie": "revolution", "axe": a.tolist(), "centre": o.tolist(), "aretes_profil": len(ar),
                   "arcs_exacts": sum(1 for e_ in ar if e_[0] != "segment")}


def maillage_de_forme(forme, deflexion: float):
    from application import engineering_formats as fmt
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        from OCP.BRepTools import BRepTools
        ch = Path(d) / "f.brep"
        BRepTools.Write_s(forme, str(ch))
        objs = fmt._lire_cao(ch, deflexion)
    import trimesh
    return trimesh.util.concatenate([o["maillage"] for o in objs])


def ecart(ref, cand, n: int = 20000) -> dict[str, float]:
    """Écarts dans les deux sens (points échantillonnés sur chaque surface → surface de l'autre) et écart de volume."""
    import trimesh
    pa, _ = trimesh.sample.sample_surface(ref, n, seed=1)
    pb, _ = trimesh.sample.sample_surface(cand, n, seed=2)
    da = np.abs(trimesh.proximity.signed_distance(cand, pa))
    db = np.abs(trimesh.proximity.signed_distance(ref, pb))
    v0 = abs(ref.volume)
    return {"max_mm": float(max(da.max(), db.max())), "moyen_mm": float(0.5 * (da.mean() + db.mean())),
            "volume_pct": float(100 * abs(abs(cand.volume) - v0) / max(v0, 1e-9))}


def ecart_nuage(points: np.ndarray, cand, volume_ref: float, n: int = 20000) -> dict[str, float]:
    """Écart d'une reconstruction à un scan : points du scan → surface reconstruite, et surface reconstruite → point du
    scan le plus proche (arbre k-d) ; volume comparé au volume refermé du scan."""
    import trimesh
    from scipy.spatial import cKDTree
    rng = np.random.default_rng(1)
    pa = points if len(points) <= n else points[rng.choice(len(points), n, replace=False)]
    da = np.abs(trimesh.proximity.signed_distance(cand, pa))
    pb, _ = trimesh.sample.sample_surface(cand, n, seed=2)
    db, _ = cKDTree(points).query(pb)
    return {"max_mm": float(max(np.percentile(da, 99.9), np.percentile(db, 99.9))), "moyen_mm": float(0.5 * (da.mean() + db.mean())),
            "volume_pct": float(100 * abs(abs(cand.volume) - volume_ref) / max(volume_ref, 1e-9)),
            "note": "écart max au 99,9e centile : un scan porte du bruit et des points aberrants"}


def cotes(m, prims: list[dict[str, Any]], tol: float, points: np.ndarray | None = None) -> dict[str, Any]:
    """Encombrement et perçages : diamètres, axes, entraxes (arrondis à la tolérance)."""
    r = lambda x: round(float(x), 3)          # noqa: E731 — valeur ajustée ; sa précision est la tolérance du rapport
    trous = [pr for pr in prims if pr["type"] == "cylindre" and pr["concave"]]
    boss = [pr for pr in prims if pr["type"] == "cylindre" and not pr["concave"]]
    # encombrement d'un scan : entre les centiles 0,05 et 99,95 des points (bruit et points aberrants écartés)
    ext = m.extents if points is None else np.percentile(points, 99.95, axis=0) - np.percentile(points, 0.05, axis=0)
    out = {"encombrement_mm": [r(x) for x in ext], "percages": [], "cylindres_exterieurs": [],
           "faces_planes": sum(1 for pr in prims if pr["type"] == "plan")}
    for pr in trous:
        out["percages"].append({"diametre_mm": r(2 * pr["rayon"]), "profondeur_mm": r(pr["longueur"]),
                                "axe": [round(float(x), 4) for x in pr["axe"]], "point_mm": [r(x) for x in pr["point"]]})
    for pr in boss:
        out["cylindres_exterieurs"].append({"diametre_mm": r(2 * pr["rayon"]), "longueur_mm": r(pr["longueur"])})
    if len(trous) >= 2:
        ent = []
        for i in range(len(trous)):
            for j in range(i + 1, len(trous)):
                if abs(trous[i]["axe"] @ trous[j]["axe"]) > 0.999:
                    v = trous[j]["point"] - trous[i]["point"]
                    a = trous[i]["axe"]
                    ent.append(r(float(np.linalg.norm(v - (v @ a) * a))))
        out["entraxes_mm"] = sorted(ent)
    return out


def retro_concevoir(source, *, tol: float | None = None, sortie: Path | None = None, nom: str = "reconstruction") -> dict[str, Any]:
    """Scan ou maillage → CAO exacte validée. Rend le rapport ; écrit `<nom>.step` et `<nom>.json` dans `sortie`."""
    import trimesh
    m, nuage = charger(source)
    if m is None:
        ext = np.ptp(nuage, axis=0)
        tol_n = tol or float(min(0.5, max(0.02, 0.002 * np.linalg.norm(ext))))
        m = points_vers_maillage(nuage, 2 * tol_n)
    m = m.copy()
    m.merge_vertices()
    if not m.is_watertight:
        m.fill_holes()
    tol = tol or tolerance_par_defaut(m)
    p, nrm = echantillonner(m)
    if nuage is not None:      # la détection se fait sur le scan lui-même : le maillage voxelisé n'a pas sa précision
        p, nrm = np.asarray(nuage, dtype=float), normales_du_nuage(np.asarray(nuage, dtype=float), m)
    prims = detecter_primitives(p, nrm, tol)
    retrait = 0.0
    if nuage is not None:
        import trimesh as _t
        ech = p if len(p) <= 5000 else p[np.random.default_rng(0).choice(len(p), 5000, replace=False)]
        retrait = float(np.median(_t.proximity.signed_distance(m, ech)))      # > 0 : points à l'intérieur du maillage
    concavites_corrigees = corriger_concavite(m, prims, p, abs(retrait) + 2 * tol)
    rapport: dict[str, Any] = {"tolerance_mm": tol, "concavites_corrigees": concavites_corrigees, "points": int(len(p)),
                               "primitives": [{k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in pr.items() if k != "_sel"}
                                              for pr in prims],
                               "part_expliquee": float(sum(pr["points"] for pr in prims) / max(len(p), 1)),
                               "cotes": cotes(m, prims, tol, None if nuage is None else p), "essais": []}
    retenue = None
    seuil_max = 3 * tol if nuage is None else 6 * tol
    for a in _axes_candidats(prims):
        part = _part_prismatique(prims, a)
        if part < 0.95:
            rapport["essais"].append({"strategie": "extrusion", "axe": a.tolist(), "refus": f"{100 * part:.0f} % de surfaces compatibles"})
            continue
        try:
            forme, desc = reconstruire_extrusion(m, prims, a, tol if nuage is None else 2 * tol, retrait, p, nrm)
            mc = maillage_de_forme(forme, tol / 4)
            e = ecart(m, mc) if nuage is None else ecart_nuage(p, mc, abs(m.volume))
        except Exception as exc:      # noqa: BLE001 — une stratégie qui échoue laisse la place à la suivante
            rapport["essais"].append({"strategie": "extrusion", "axe": a.tolist(), "refus": f"{type(exc).__name__}: {exc}"})
            continue
        desc["ecart"] = e
        ok = e["max_mm"] <= seuil_max and e["volume_pct"] <= (1.0 if nuage is None else 3.0)
        rapport["essais"].append({**desc, "retenue": ok})
        if ok and (retenue is None or e["max_mm"] < retenue[1]["ecart"]["max_mm"]):
            retenue = (forme, desc)
    for c_ax, a in _axes_de_revolution(prims, tol):
        part = _part_revolution(prims, c_ax, a, tol)
        if part < 0.95:
            rapport["essais"].append({"strategie": "revolution", "axe": a.tolist(), "refus": f"{100 * part:.0f} % de surfaces compatibles"})
            continue
        try:
            forme, desc = reconstruire_revolution(m, prims, c_ax, a, tol if nuage is None else 2 * tol, retrait, p)
            mc = maillage_de_forme(forme, tol / 4)
            e = ecart(m, mc) if nuage is None else ecart_nuage(p, mc, abs(m.volume))
        except Exception as exc:      # noqa: BLE001
            rapport["essais"].append({"strategie": "revolution", "axe": a.tolist(), "refus": f"{type(exc).__name__}: {exc}"})
            continue
        desc["ecart"] = e
        ok = e["max_mm"] <= seuil_max and e["volume_pct"] <= (1.0 if nuage is None else 3.0)
        rapport["essais"].append({**desc, "retenue": ok})
        if ok and (retenue is None or e["max_mm"] < retenue[1]["ecart"]["max_mm"]):
            retenue = (forme, desc)
    from application import engineering_formats as fmt
    if retenue is None:
        # aucune forme exacte n'explique la pièce : solide à facettes, sur un maillage réduit s'il est très dense
        mf = m
        if len(m.faces) > 60000:
            try:
                mf = m.simplify_quadric_decimation(face_count=60000)
            except Exception:      # noqa: BLE001
                mf = m
        forme = fmt._forme_depuis_maillage(mf, tol)
        desc = {"strategie": "facettes", "ecart": ecart(m, maillage_de_forme(forme, tol / 4)) if nuage is None
                else ecart_nuage(p, m, abs(m.volume))}
        retenue = (forme, desc)
    forme, desc = retenue
    rapport["reconstruction"] = desc
    rapport["faces"] = fmt.compter_faces(forme)
    rapport["exacte"] = desc["strategie"] != "facettes"
    if sortie:
        sortie = Path(sortie)
        sortie.mkdir(parents=True, exist_ok=True)
        fmt.ecrire_step([fmt.objet(nom, m, (0.75, 0.75, 0.78))], sortie / f"{nom}.step", {nom: forme})
        rapport["step"] = str(sortie / f"{nom}.step")
        (sortie / f"{nom}.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=2, default=float), encoding="utf-8")
    return rapport


def main() -> int:
    import argparse
    a = argparse.ArgumentParser(description="Rétro-conception d'un scan ou d'un maillage en CAO exacte (STEP)")
    a.add_argument("entree")
    a.add_argument("sortie")
    a.add_argument("--tol", type=float)
    args = a.parse_args()
    r = retro_concevoir(args.entree, tol=args.tol, sortie=Path(args.sortie), nom=Path(args.entree).stem)
    print(json.dumps({k: r[k] for k in ("reconstruction", "faces", "cotes", "exacte")}, ensure_ascii=False, indent=2, default=float))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
