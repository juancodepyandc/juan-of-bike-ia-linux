"""Contre-épreuve du tour 3 de la voie « livraison » (28/11/2026, soir) : la tenue du budget d'usage
(`budget_d_usage.tenir`) ne vide ni ne rétrécit une pièce ouverte, et n'écrit aucun fichier hors norme.

Le test du tour (`test_budget_pieces_ouvertes.py`) prouve la loi sur des cas qu'il a construits lui-même. Ici, des cas
CHOISIS POUR LA METTRE EN DÉFAUT, chacun mesuré indépendamment du module : le fichier est relu avec un lecteur
d'accesseurs écrit ici (types, pas, normalisation), la surface d'origine est échantillonnée (sommets, arêtes, treillis
barycentrique de chaque face) et sa distance exacte à la surface réduite est mesurée, puis l'inverse ; les transformées
des nœuds sont appliquées, donc l'écart est celui du MONDE.

  A  demi-sphère ouverte        B  cylindre ouvert           C  ruban hélicoïdal ouvert
  D  plaque plate percée        E  deux nappes superposées   F  bord en dents (fines, grosses)
  G  maillage instancié (échelle uniforme, échelle étirée)   H  cape skinnée (ouverte, peau)
  I  primitives de points et de lignes                       J  entrée déjà vide ou dégénérée

Pour chaque cas : le fichier écrit n'a pas plus de manquements à la norme que l'original (instrument du juge), aucune
pièce n'est vidée, les écarts dans les deux sens sont sous la tolérance de la définition du juge, et le budget est tenu
(triangles dessinés recomptés ici, instances comprises) ou le motif est dit.

Preuves : application/output/3d/juge/vague_20261128/livraison_preuves/tour3/verification/.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / "application" / "python-services"
for chemin in (str(ROOT), str(SERVICES), str(Path(__file__).resolve().parent)):
    if chemin not in sys.path:
        sys.path.insert(0, chemin)

import budget_d_usage  # noqa: E402
from juge_3d import fichier as instrument_fichier  # noqa: E402
from juge_3d import solidite  # noqa: E402
from monde import animation_gltf, glb_lecture  # noqa: E402

PREUVES = (ROOT / "application" / "output" / "3d" / "juge" / "vague_20261128" / "livraison_preuves" / "tour3"
           / "verification")

TYPES = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NB = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def _preuve(nom: str, contenu) -> None:
    PREUVES.mkdir(parents=True, exist_ok=True)
    (PREUVES / nom).write_text(json.dumps(contenu, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


# ── lecteur indépendant ──────────────────────────────────────────────────────────────────────────────────────────

def _acc(gltf, binaire, i) -> np.ndarray:
    """Valeurs réelles d'un accesseur (pas, normalisation, bornes d'octets), (count, composantes)."""
    a = gltf["accessors"][i]
    n, nb, dt = int(a["count"]), NB[a["type"]], np.dtype(TYPES[a["componentType"]])
    if n == 0:
        return np.zeros((0, nb), np.float64)
    v = gltf["bufferViews"][a["bufferView"]]
    pas = v.get("byteStride") or nb * dt.itemsize
    debut = v.get("byteOffset", 0) + a.get("byteOffset", 0)
    sortie = np.ndarray(shape=(n, nb), dtype=dt, buffer=bytes(binaire), offset=debut, strides=(pas, dt.itemsize)).copy()
    sortie = sortie.astype(np.float64)
    if a.get("normalized"):
        sortie = np.maximum(sortie / float(np.iinfo(dt).max), -1.0) if dt.kind == "i" else sortie / float(np.iinfo(dt).max)
    return sortie


def _noeuds_dessines(gltf):
    """[(indice de nœud, indice de maillage, échelle (3,), translation (3,))] des nœuds de la scène portant un maillage
    (transformée T·S, parents compris)."""
    noeuds = gltf.get("nodes", [])
    racines = list(gltf["scenes"][gltf.get("scene", 0)]["nodes"])
    sortie, pile = [], [(r, np.ones(3), np.zeros(3)) for r in racines]
    while pile:
        i, s_p, t_p = pile.pop()
        n = noeuds[i]
        s = np.asarray(n.get("scale", [1, 1, 1]), np.float64)
        t = np.asarray(n.get("translation", [0, 0, 0]), np.float64)
        s_m, t_m = s_p * s, t_p + s_p * t
        if "mesh" in n:
            sortie.append((i, n["mesh"], s_m, t_m))
        pile.extend((c, s_m, t_m) for c in n.get("children", []))
    return sorted(sortie, key=lambda e: e[0])


def _lire(chemin):
    """Pour chaque nœud dessiné : [(prim, mode, pos monde (n,3), faces (k,3), points d'origine)] ; le maillage, la peau."""
    gltf, binaire = glb_lecture.lire(Path(chemin))
    sortie = []
    for i_n, i_m, s, t in _noeuds_dessines(gltf):
        prims = []
        for i_p, prim in enumerate(gltf["meshes"][i_m]["primitives"]):
            attrs = prim["attributes"]
            pos = _acc(gltf, binaire, attrs["POSITION"]) * s + t if "POSITION" in attrs else np.zeros((0, 3))
            mode = prim.get("mode", 4)
            if mode == 4:
                idx = _acc(gltf, binaire, prim["indices"])[:, 0].astype(np.int64) if "indices" in prim \
                    else np.arange(len(pos))
                faces = idx[: len(idx) - len(idx) % 3].reshape(-1, 3)
            else:
                faces = np.zeros((0, 3), np.int64)
            prims.append({"prim": i_p, "mode": mode, "pos": pos, "faces": faces,
                          "joints": _acc(gltf, binaire, attrs["JOINTS_0"]) if "JOINTS_0" in attrs else None,
                          "weights": _acc(gltf, binaire, attrs["WEIGHTS_0"]) if "WEIGHTS_0" in attrs else None})
        sortie.append({"noeud": i_n, "maillage": i_m, "echelle": s, "prims": prims})
    return sortie, gltf


def _triangles_dessines(noeuds) -> int:
    return int(sum(len(p["faces"]) for n in noeuds for p in n["prims"]))


# ── échantillonnage et distances, écrits ici ─────────────────────────────────────────────────────────────────────

def _treillis(n):
    return np.array([(i / n, j / n, (n - i - j) / n) for i in range(n + 1) for j in range(n + 1 - i)])


def _echantillons(pos, faces, plafond=150_000):
    """Sommets utilisés + treillis barycentrique de chaque face (finesse choisie sous `plafond` points)."""
    if not len(faces):
        return np.zeros((0, 3))
    n = 8
    while n > 1 and len(faces) * (n + 1) * (n + 2) // 2 > plafond:
        n -= 1
    b = _treillis(n)
    a, bb, c = pos[faces[:, 0]], pos[faces[:, 1]], pos[faces[:, 2]]
    pts = (b[None, :, 0:1] * a[:, None, :] + b[None, :, 1:2] * bb[:, None, :] + b[None, :, 2:3] * c[:, None, :])
    return pts.reshape(-1, 3)


def _dist_pt_tri(P, A, B, C):
    """Distance exacte point–triangle (Ericson, Real-Time Collision Detection 5.1.5), vectorisée."""
    ab, ac, ap = B - A, C - A, P - A
    d1, d2 = np.einsum("ij,ij->i", ab, ap), np.einsum("ij,ij->i", ac, ap)
    bp = P - B
    d3, d4 = np.einsum("ij,ij->i", ab, bp), np.einsum("ij,ij->i", ac, bp)
    cp = P - C
    d5, d6 = np.einsum("ij,ij->i", ab, cp), np.einsum("ij,ij->i", ac, cp)
    vc, vb, va = d1 * d4 - d3 * d2, d5 * d2 - d1 * d6, d3 * d6 - d5 * d4
    q = np.empty_like(P)
    done = np.zeros(len(P), bool)

    def poser(masque, valeur):
        m = masque & ~done
        q[m] = valeur[m]
        done[m] = True

    poser((d1 <= 0) & (d2 <= 0), A)
    poser((d3 >= 0) & (d4 <= d3), B)
    poser((d6 >= 0) & (d5 <= d6), C)
    with np.errstate(all="ignore"):
        poser((vc <= 0) & (d1 >= 0) & (d3 <= 0), A + (d1 / (d1 - d3))[:, None] * ab)
        poser((vb <= 0) & (d2 >= 0) & (d6 <= 0), A + (d2 / (d2 - d6))[:, None] * ac)
        poser((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), B + ((d4 - d3) / ((d4 - d3) + (d5 - d6)))[:, None] * (C - B))
        den = 1.0 / np.where((va + vb + vc) == 0, 1e-300, va + vb + vc)
        poser(np.ones(len(P), bool), A + ab * (vb * den)[:, None] + ac * (vc * den)[:, None])
    return np.linalg.norm(P - q, axis=1)


def _distance(points, pos, faces):
    """Distance exacte de chaque point au maillage (candidats : triangles dont le centre est assez proche)."""
    from scipy.spatial import cKDTree
    if not len(faces) or not len(points):
        return np.full(len(points), np.inf)
    A, B, C = pos[faces[:, 0]], pos[faces[:, 1]], pos[faces[:, 2]]
    centres = (A + B + C) / 3.0
    rayon = float(np.max(np.linalg.norm(np.stack([A, B, C]) - centres, axis=-1)))
    arbre = cKDTree(centres)
    _, premier = arbre.query(points)
    haut = _dist_pt_tri(points, A[premier], B[premier], C[premier])
    sortie = haut.copy()
    for debut in range(0, len(points), 2048):
        bloc = np.arange(debut, min(debut + 2048, len(points)))
        voisins = arbre.query_ball_point(points[bloc], r=haut[bloc] + rayon + 1e-12)
        longueurs = np.fromiter((len(v) for v in voisins), np.int64, len(voisins))
        i = np.repeat(bloc, longueurs)
        f = np.concatenate([np.asarray(v, np.int64) for v in voisins])
        np.minimum.at(sortie, i, _dist_pt_tri(points[i], A[f], B[f], C[f]))
    return sortie


def _aire(pos, faces) -> float:
    if not len(faces):
        return 0.0
    return float(0.5 * np.linalg.norm(np.cross(pos[faces[:, 1]] - pos[faces[:, 0]],
                                                pos[faces[:, 2]] - pos[faces[:, 0]]), axis=1).sum())


def _tolerance(piece_pos, objet_pos) -> float:
    """Définition du juge (`juge_3d.solidite`) : la plus grande de sa distance de contact (CONTACT_RELATIF de la
    diagonale de la pièce) et d'une couche de sa trame (1,5 px de RESOLUTION rayons sur le rayon de l'objet)."""
    centre = 0.5 * (objet_pos.max(axis=0) + objet_pos.min(axis=0))
    rayon = float(np.linalg.norm(objet_pos - centre, axis=1).max())
    return float(max(solidite.CONTACT_RELATIF * np.linalg.norm(piece_pos.max(axis=0) - piece_pos.min(axis=0)),
                     1.5 * 2.0 * rayon / (solidite.RESOLUTION - 1)))


def _norme(chemin) -> dict:
    m = instrument_fichier.mesurer(Path(chemin))
    v = m.get("validite") or {}
    return {"erreurs": v.get("nombre_erreurs"),
            "familles": {k: n for k, n in (v.get("erreurs_par_famille") or {}).items() if n},
            "triangles": (m.get("contenu") or {}).get("triangles_dessines")}


# ── construction des fichiers ────────────────────────────────────────────────────────────────────────────────────

def _normales(pos, faces):
    n = np.zeros_like(pos)
    if len(faces):
        nf = np.cross(pos[faces[:, 1]] - pos[faces[:, 0]], pos[faces[:, 2]] - pos[faces[:, 0]])
        for s in range(3):
            np.add.at(n, faces[:, s], nf)
    longueur = np.linalg.norm(n, axis=1, keepdims=True)
    return np.where(longueur > 0, n / np.maximum(longueur, 1e-30), np.array([0.0, 1.0, 0.0]))


def _prim(pos, faces, uv=None, mode=4, joints=None, weights=None, partage=None, sans_indices=False, cibles=None):
    return {"cibles": cibles, "pos": np.asarray(pos, np.float64), "faces": np.asarray(faces, np.int64), "uv": uv, "mode": mode,
            "joints": joints, "weights": weights, "partage": partage, "sans_indices": sans_indices}


def _glb(chemin, maillages, noeuds=None, peau=None, texture=True, extra=None):
    """GLB à la main. `maillages` : liste de listes de primitives (`_prim`). `noeuds` : [{mesh, translation, scale}] (un
    nœud par maillage si absent). `peau` : {"hauteur": h, "joints_type": 5121/5123, "poids_type": 5126/5123} pour un
    squelette à deux os (le maillage 0 est skinné)."""
    noeuds = noeuds or [{"mesh": i} for i in range(len(maillages))]
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": list(range(len(noeuds)))}],
            "nodes": [dict(n, name="n%d" % i) for i, n in enumerate(noeuds)],
            "meshes": [], "accessors": [], "bufferViews": [], "buffers": [{}], "materials": []}
    binaire = bytearray()

    def vue(octets: bytes, cible=None) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        v = {"buffer": 0, "byteOffset": len(binaire), "byteLength": len(octets)}
        if cible:
            v["target"] = cible
        binaire.extend(octets)
        gltf["bufferViews"].append(v)
        return len(gltf["bufferViews"]) - 1

    def acc(valeurs, ct, type_, bornes=False, cible=34962, normalise=False) -> int:
        v = np.ascontiguousarray(valeurs)
        a = {"bufferView": vue(v.tobytes(), cible), "componentType": ct, "count": int(len(v)), "type": type_}
        if normalise:
            a["normalized"] = True
        if bornes and len(v):
            a["min"], a["max"] = v.min(axis=0).tolist(), v.max(axis=0).tolist()
        gltf["accessors"].append(a)
        return len(gltf["accessors"]) - 1

    if texture:
        tampon = io.BytesIO()
        damier = (np.indices((64, 64)).sum(axis=0) % 2 * 200 + 30).astype(np.uint8)
        Image.fromarray(np.stack([damier] * 3, axis=-1)).save(tampon, "PNG")
        gltf["images"] = [{"bufferView": vue(tampon.getvalue()), "mimeType": "image/png"}]
        gltf["textures"] = [{"source": 0, "sampler": 0}]
        gltf["samplers"] = [{"wrapS": 33071, "wrapT": 33071}]
    for i_m, prims in enumerate(maillages):
        mesh = {"name": "piece_%d" % i_m, "primitives": []}
        partages = []
        for i_p, p in enumerate(prims):
            pos, faces = p["pos"], p["faces"]
            attributs = {}
            if p["partage"] is not None:
                attributs["POSITION"] = partages[p["partage"]]
            else:
                attributs["POSITION"] = acc(pos.astype(np.float32), 5126, "VEC3", True)
            partages.append(attributs["POSITION"])
            if p["mode"] == 4:
                attributs["NORMAL"] = acc(_normales(pos, faces).astype(np.float32), 5126, "VEC3")
                if texture:
                    uv = p["uv"] if p["uv"] is not None else np.zeros((len(pos), 2))
                    attributs["TEXCOORD_0"] = acc(np.asarray(uv).astype(np.float32), 5126, "VEC2")
            if p["joints"] is not None:
                jt = peau.get("joints_type", 5121)
                attributs["JOINTS_0"] = acc(p["joints"].astype(TYPES[jt]), jt, "VEC4")
                wt = peau.get("poids_type", 5126)
                if wt == 5126:
                    attributs["WEIGHTS_0"] = acc(p["weights"].astype(np.float32), 5126, "VEC4")
                else:
                    echelle = float(np.iinfo(TYPES[wt]).max)
                    attributs["WEIGHTS_0"] = acc(np.round(p["weights"] * echelle).astype(TYPES[wt]), wt, "VEC4",
                                                 normalise=True)
            cibles = [{"POSITION": acc(np.asarray(c, np.float32), 5126, "VEC3")} for c in (p.get("cibles") or [])]
            matiere = {"name": "matiere_%d" % len(gltf["materials"]),
                       "pbrMetallicRoughness": {"metallicFactor": 0.0, "roughnessFactor": 0.6}}
            if texture and p["mode"] == 4:
                matiere["pbrMetallicRoughness"]["baseColorTexture"] = {"index": 0}
            gltf["materials"].append(matiere)
            prim = {"attributes": attributs, "material": len(gltf["materials"]) - 1, "mode": p["mode"]}
            if cibles:
                prim["targets"] = cibles
                mesh["weights"] = [0.5] * len(cibles)
            if p["mode"] == 4 and not p["sans_indices"]:
                prim["indices"] = acc(faces.reshape(-1).astype(np.uint32), 5125, "SCALAR", cible=34963)
            elif p["mode"] != 4 and len(faces):
                prim["indices"] = acc(faces.reshape(-1).astype(np.uint32), 5125, "SCALAR", cible=34963)
            mesh["primitives"].append(prim)
        gltf["meshes"].append(mesh)
    if peau:
        h = peau["hauteur"]
        i0, i1 = len(gltf["nodes"]), len(gltf["nodes"]) + 1
        gltf["nodes"].append({"name": "os0", "children": [i1]})
        gltf["nodes"].append({"name": "os1", "translation": [0.0, h, 0.0]})
        gltf["scenes"][0]["nodes"].append(i0)
        ibm = np.stack([np.eye(4), np.eye(4)]).astype(np.float32)
        ibm[1][3, 1] = -h                              # colonne 3 (translation) en colonne-majeure : tampon [12..14]
        ibm = ibm.reshape(2, 16)
        gltf["accessors"].append({"bufferView": vue(ibm.tobytes()), "componentType": 5126, "count": 2, "type": "MAT4"})
        gltf["skins"] = [{"joints": [i0, i1], "inverseBindMatrices": len(gltf["accessors"]) - 1}]
        gltf["nodes"][0]["skin"] = 0
    if extra:
        extra(gltf, vue, acc)
    animation_gltf._ecrire(Path(chemin), gltf, binaire)
    return Path(chemin)


def _grille(nx, ny, x0=0.0, z0=0.0, dx=1.0, dz=1.0, garder=None, relief=None):
    """Grille de nx × ny cellules sur [x0, x0+dx] × [z0, z0+dz] ; `garder(cx, cz)` choisit les cellules ;
    `relief(x, z)` donne la hauteur y. Rend (positions, uv, faces) sans sommets inutilisés."""
    xs, zs = np.linspace(x0, x0 + dx, nx + 1), np.linspace(z0, z0 + dz, ny + 1)
    X, Z = np.meshgrid(xs, zs, indexing="ij")
    Y = relief(X, Z) if relief else np.zeros_like(X)
    pos = np.stack([X.ravel(), Y.ravel(), Z.ravel()], axis=1)
    uv = np.stack([(X.ravel() - x0) / dx, (Z.ravel() - z0) / dz], axis=1)
    faces = []
    for i in range(nx):
        for j in range(ny):
            if garder is not None and not garder(x0 + (i + 0.5) * dx / nx, z0 + (j + 0.5) * dz / ny, i, j):
                continue
            a, b, c, d = i * (ny + 1) + j, (i + 1) * (ny + 1) + j, (i + 1) * (ny + 1) + j + 1, i * (ny + 1) + j + 1
            faces += [(a, c, b), (a, d, c)]
    faces = np.asarray(faces, np.int64)
    utiles, locales = np.unique(faces.reshape(-1), return_inverse=True)
    return pos[utiles], uv[utiles], locales.reshape(-1, 3)


def _tore_param(f, nu, nv, ferme_u=False, ferme_v=False):
    """Surface paramétrée f(u, v) -> (x, y, z) sur (nu × nv) cellules, fermée ou non dans chaque sens."""
    U = np.linspace(0.0, 1.0, nu + (0 if ferme_u else 1), endpoint=not ferme_u)
    V = np.linspace(0.0, 1.0, nv + (0 if ferme_v else 1), endpoint=not ferme_v)
    UU, VV = np.meshgrid(U, V, indexing="ij")
    pos = np.stack(f(UU.ravel(), VV.ravel()), axis=1)
    mu, mv = len(U), len(V)
    faces = []
    for i in range(nu):
        for j in range(nv):
            i2, j2 = (i + 1) % mu if ferme_u else i + 1, (j + 1) % mv if ferme_v else j + 1
            a, b, c, d = i * mv + j, i2 * mv + j, i2 * mv + j2, i * mv + j2
            faces += [(a, b, c), (a, c, d)]
    uv = np.stack([UU.ravel(), VV.ravel()], axis=1)
    return pos, uv, np.asarray(faces, np.int64)


# ── mesure d'un cas ──────────────────────────────────────────────────────────────────────────────────────────────

def _mesurer_cas(source, cible, budget, rapport, nom, tolerances=None):
    """Compare `cible` (fichier écrit, ou l'original gardé) à `source`, nœud par nœud et primitive par primitive."""
    avant, _ = _lire(source)
    apres, gltf_apres = _lire(cible)
    assert len(avant) == len(apres), "le nombre de nœuds dessinés a changé"
    pieces = []
    for na, nb in zip(avant, apres):
        tri_a = [p for p in na["prims"] if p["mode"] == 4 and len(p["faces"])]
        objet = np.concatenate([p["pos"][np.unique(p["faces"].reshape(-1))] for p in tri_a]) if tri_a else None
        for pa, pb in zip(na["prims"], nb["prims"]):
            if pa["mode"] != 4 or not len(pa["faces"]):
                pieces.append({"noeud": na["noeud"], "prim": pa["prim"], "mode": pa["mode"],
                               "sommets_avant": int(len(pa["pos"])), "sommets_apres": int(len(pb["pos"])),
                               "positions_identiques": bool(len(pa["pos"]) == len(pb["pos"])
                                                            and np.allclose(pa["pos"], pb["pos"], atol=1e-6))})
                continue
            vers_reduit = _distance(_echantillons(pa["pos"], pa["faces"]), pb["pos"], pb["faces"])
            vers_origine = _distance(_echantillons(pb["pos"], pb["faces"]), pa["pos"], pa["faces"])
            tol = (tolerances or {}).get((na["noeud"], pa["prim"])) or \
                _tolerance(pa["pos"][np.unique(pa["faces"].reshape(-1))], objet)
            pieces.append({"noeud": na["noeud"], "prim": pa["prim"], "mode": 4,
                           "faces_avant": int(len(pa["faces"])), "faces_apres": int(len(pb["faces"])),
                           "aire_avant": _aire(pa["pos"], pa["faces"]), "aire_apres": _aire(pb["pos"], pb["faces"]),
                           "tolerance": tol,
                           "ecart_origine_vers_reduit": float(vers_reduit.max()) if len(vers_reduit) else 0.0,
                           "ecart_reduit_vers_origine": float(vers_origine.max()) if len(vers_origine) else 0.0})
    annoncee = None
    for pal in rapport.get("paliers") or []:
        if pal.get("palier") == rapport.get("palier"):
            toles = [x.get("tolerance_max") for x in pal.get("pieces") or [] if x.get("tolerance_max") is not None]
            annoncee = max(toles) if toles else None
    mesure = {"cas": nom, "budget": budget, "tolerance_annoncee_max": annoncee, "triangles_avant": _triangles_dessines(avant),
              "triangles_apres_recomptes": _triangles_dessines(apres),
              "norme_avant": _norme(source), "norme_apres": _norme(cible), "pieces": pieces,
              "rapport": {k: rapport.get(k) for k in ("modifie", "atteint", "motif", "triangles_apres", "palier",
                                                      "duree_s")}}
    _preuve(nom + ".json", mesure)
    return mesure, apres, gltf_apres


def _exiger_la_loi(m):
    """Ce que chaque cas doit tenir : norme, pièces, écarts, budget (recompté ici) ou motif."""
    assert m["norme_avant"]["erreurs"] is not None and m["norme_apres"]["erreurs"] is not None, m
    assert m["norme_apres"]["erreurs"] <= m["norme_avant"]["erreurs"], (m["norme_avant"], m["norme_apres"])
    rapport_modifie = bool(m["rapport"].get("modifie"))
    for p in m["pieces"]:
        if p["mode"] != 4:
            continue
        marge = p["tolerance"] * (1.0 + 1e-3) + 1e-6
        assert p["faces_apres"] >= 1 and p["aire_apres"] > 0.0, ("pièce vidée", p)
        assert p["ecart_origine_vers_reduit"] <= marge, ("origine -> réduit", p)
        assert p["ecart_reduit_vers_origine"] <= marge, ("réduit -> origine", p)
        annoncee = m.get("tolerance_annoncee_max")
        if annoncee is not None and rapport_modifie:
            plus = max(p["ecart_origine_vers_reduit"], p["ecart_reduit_vers_origine"])
            assert plus <= annoncee * (1.0 + 1e-3) + 1e-6, ("au-delà de la tolérance annoncée par le module", plus, annoncee)
    r = m["rapport"]
    if r.get("atteint"):
        assert m["triangles_apres_recomptes"] <= m["budget"], ("atteint annoncé, recompté", m["triangles_apres_recomptes"])
    else:
        assert r.get("motif"), ("budget non atteint sans motif", r)


def _tenir(tmp_path, source, budget, **kw):
    sortie = tmp_path / (Path(source).stem + "_reduit.glb")
    rapport = budget_d_usage.tenir(source, budget, sortie, **kw)
    return rapport, (sortie if sortie.exists() else Path(source))


# ── A, B, C : pièces ouvertes non planes ─────────────────────────────────────────────────────────────────────────

def _demi_sphere(r=1.0, n_p=32, n_m=64):
    # u : parallèle du pôle (0) à l'équateur (1), v : méridien ; la sphère est ouverte sur l'équateur
    return _tore_param(lambda u, v: (r * np.sin(u * np.pi / 2) * np.cos(v * 2 * np.pi), r * np.cos(u * np.pi / 2),
                                     r * np.sin(u * np.pi / 2) * np.sin(v * 2 * np.pi)), n_p, n_m, ferme_v=True)


def _cylindre_ouvert(r=0.5, h=2.0, n_h=48, n_c=48):
    return _tore_param(lambda u, v: (r * np.cos(v * 2 * np.pi), u * h, r * np.sin(v * 2 * np.pi)), n_h, n_c,
                       ferme_v=True)


def _ruban_helice(R=1.0, tours=1.5, pas=1.2, largeur=0.4, n_l=96, n_w=8):
    def f(u, v):
        t = u * tours * 2 * np.pi
        w = (v - 0.5) * largeur
        return ((R + w) * np.cos(t), u * pas * tours + 0.0 * v, (R + w) * np.sin(t))
    return _tore_param(f, n_l, n_w)


@pytest.mark.parametrize("forme,budget", [("demi_sphere", 30), ("demi_sphere", 600), ("cylindre", 20),
                                          ("cylindre", 300), ("helice", 24), ("helice", 400)])
def test_ABC_une_piece_ouverte_non_plane_garde_ses_bords_sa_courbure_et_le_fichier_reste_valide(tmp_path, forme, budget):
    pos, uv, faces = {"demi_sphere": _demi_sphere, "cylindre": _cylindre_ouvert, "helice": _ruban_helice}[forme]()
    source = _glb(tmp_path / (forme + ".glb"), [[_prim(pos, faces, uv)]])
    rapport, cible = _tenir(tmp_path, source, budget)
    m, _, _ = _mesurer_cas(source, cible, budget, rapport, "ABC_%s_%d" % (forme, budget))
    _exiger_la_loi(m)


# ── D : pièce plate percée ───────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("budget", [8, 150])
def test_D_une_plaque_percee_garde_son_trou(tmp_path, budget):
    """Plaque de 4 608 triangles percée d'un trou rond (rayon 0,25) : le trou ne se bouche pas (le centre du trou reste
    à plus de rayon − tolérance de toute la surface réduite) et ne s'agrandit pas (écart dans les deux sens)."""
    pos, uv, faces = _grille(48, 48, garder=lambda x, z, i, j: (x - 0.5) ** 2 + (z - 0.5) ** 2 > 0.25 ** 2)
    source = _glb(tmp_path / "plaque_percee.glb", [[_prim(pos, faces, uv)]])
    rapport, cible = _tenir(tmp_path, source, budget)
    m, apres, _ = _mesurer_cas(source, cible, budget, rapport, "D_plaque_percee_%d" % budget)
    p = apres[0]["prims"][0]
    avant, _ = _lire(source)
    q = avant[0]["prims"][0]
    centre = _distance(np.array([[0.5, 0.0, 0.5]]), p["pos"], p["faces"])[0]
    centre_origine = _distance(np.array([[0.5, 0.0, 0.5]]), q["pos"], q["faces"])[0]
    m["distance_du_centre_du_trou"], m["distance_du_centre_du_trou_dans_l_original"] = float(centre), float(centre_origine)
    _preuve("D_plaque_percee_%d.json" % budget, m)
    _exiger_la_loi(m)
    assert centre >= centre_origine - m["pieces"][0]["tolerance"] * 1.01, m["distance_du_centre_du_trou"]
    assert centre <= centre_origine + m["pieces"][0]["tolerance"] * 1.01, m["distance_du_centre_du_trou"]


# ── E : deux nappes superposées ──────────────────────────────────────────────────────────────────────────────────

def _hauteurs(pos, faces, X, Z):
    """Hauteur y d'une nappe qui est un graphe au-dessus du plan xz, aux points (X, Z) (NaN hors de la nappe)."""
    H = np.full(X.shape, np.nan)
    for a, b, c in faces:
        (xa, ya, za), (xb, yb, zb), (xc, yc, zc) = pos[a], pos[b], pos[c]
        den = (zb - zc) * (xa - xc) + (xc - xb) * (za - zc)
        if abs(den) < 1e-18:
            continue
        l1 = ((zb - zc) * (X - xc) + (xc - xb) * (Z - zc)) / den
        l2 = ((zc - za) * (X - xc) + (xa - xc) * (Z - zc)) / den
        l3 = 1.0 - l1 - l2
        dedans = (l1 >= -1e-12) & (l2 >= -1e-12) & (l3 >= -1e-12)
        H[dedans] = (l1 * ya + l2 * yb + l3 * yc)[dedans]
    return H


@pytest.mark.parametrize("forme,envers,budget", [("plat", False, 4), ("plat", True, 4), ("ondule", False, 60),
                                                 ("ondule", True, 60)])
def test_E_deux_nappes_superposees_restent_chacune_sous_leur_tolerance(tmp_path, forme, envers, budget):
    """Deux nappes unitaires, à 0,004 l'une de l'autre, de même sens ou dos à dos (paroi mince : demi-couche du juge,
    0,0042), plates ou ondulées. Chaque nappe reste sous sa tolérance de la sienne. Le croisement des deux nappes
    réduites (la nappe du dessus passe sous celle du dessous) est MESURÉ sur une grille xz et rapporté, pas exigé :
    deux nappes plus proches que la tolérance peuvent se croiser sans sortir de la tolérance (voir le test suivant)."""
    relief = None if forme == "plat" else (lambda x, z: 0.03 * np.sin(6 * x) * np.cos(5 * z))
    gap = 0.004
    pa, ua, fa = _grille(32, 32, relief=relief)
    pb, ub, fb = _grille(32, 32, relief=relief)
    pb = pb + np.array([0.0, gap, 0.0])
    if envers:
        fb = fb[:, [0, 2, 1]]
    source = _glb(tmp_path / "deux_nappes.glb", [[_prim(pa, fa, ua), _prim(pb, fb, ub)]])
    rapport, cible = _tenir(tmp_path, source, budget)
    objet = np.concatenate([pa, pb])
    demi = 0.5 * 1.5 * 2.0 * float(np.linalg.norm(objet - 0.5 * (objet.max(axis=0) + objet.min(axis=0)),
                                                  axis=1).max()) / (solidite.RESOLUTION - 1)
    nom = "E_deux_nappes_%s_%s_%d" % (forme, "dos" if envers else "meme_sens", budget)
    tolerances = {(0, 0): demi, (0, 1): demi} if envers else None
    m, apres, _ = _mesurer_cas(source, cible, budget, rapport, nom, tolerances=tolerances)
    A1, B1 = apres[0]["prims"]
    g = np.linspace(0.02, 0.98, 120)
    X, Z = np.meshgrid(g, g, indexing="ij")
    difference = _hauteurs(B1["pos"], B1["faces"], X, Z) - _hauteurs(A1["pos"], A1["faces"], X, Z)
    valide = np.isfinite(difference)
    m["ecart_de_hauteur_entre_nappes"] = {"origine": gap, "min": float(difference[valide].min()),
                                          "moyenne": float(difference[valide].mean()),
                                          "part_croisee": float((difference[valide] <= 0).mean()),
                                          "points": int(valide.sum())}
    _preuve(nom + ".json", m)
    _exiger_la_loi(m)
    assert valide.sum() > 0.9 * X.size


@pytest.mark.xfail(strict=True, reason=(
    "LIMITE MESURÉE (verification/E_bis_croisement_dos_a_dos.json) : l'en-tête de `budget_d_usage` (point 8) dit que "
    "deux nappes dos à dos à moins d'une couche « ne se croisent jamais » ; deux nappes ondulées à 0,004 l'une de l'autre "
    "(demi-couche 0,0042) se croisent sur 0,28 % de leur étendue, d'au plus 0,0015 (chaque nappe reste sous sa "
    "demi-couche, la somme de deux écarts dépasse l'écart d'origine). Sans effet sur la norme, les pièces ni "
    "l'intérieur visible mesuré par le juge (test K : 0,0045 au pire pour un seuil de 0,0067). La marque se retire "
    "le jour où la loi interdit le croisement ou où l'en-tête dit « se croisent d'au plus la tolérance »."))
def test_E_bis_deux_nappes_dos_a_dos_a_moins_d_une_demi_couche_ne_se_croisent_pas(tmp_path):
    """Contre-épreuve de la LOI de paroi mince (point 8 : « les deux nappes ne se croisent jamais ») : deux nappes
    dos à dos ondulées, à 0,004, la tolérance étant la demi-couche (0,0042). La nappe du dessus reste au-dessus de celle
    du dessous (mesure xz). Si le test échoue, la tolérance ne suffit pas à garder l'ordre des nappes."""
    relief = lambda x, z: 0.03 * np.sin(6 * x) * np.cos(5 * z)  # noqa: E731
    gap = 0.004
    pa, ua, fa = _grille(32, 32, relief=relief)
    pb, ub, fb = _grille(32, 32, relief=relief)
    pb = pb + np.array([0.0, gap, 0.0])
    source = _glb(tmp_path / "nappes_dos.glb", [[_prim(pa, fa, ua), _prim(pb, fb[:, [0, 2, 1]], ub)]])
    rapport, cible = _tenir(tmp_path, source, 60)
    apres, _ = _lire(cible)
    A1, B1 = apres[0]["prims"]
    g = np.linspace(0.02, 0.98, 120)
    X, Z = np.meshgrid(g, g, indexing="ij")
    difference = _hauteurs(B1["pos"], B1["faces"], X, Z) - _hauteurs(A1["pos"], A1["faces"], X, Z)
    valide = np.isfinite(difference)
    mesure = {"origine": gap, "min": float(difference[valide].min()), "part_croisee": float((difference[valide] <= 0).mean()),
              "rapport": {k: rapport.get(k) for k in ("modifie", "atteint", "motif", "triangles_apres")}}
    _preuve("E_bis_croisement_dos_a_dos.json", mesure)
    assert difference[valide].min() > 0.0, mesure


# ── F : bord en dents ────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("dent,budget", [("fine", 50), ("grosse", 50)])
def test_F_un_bord_en_dents_reste_sous_la_tolerance_dans_les_deux_sens(tmp_path, dent, budget):
    """Plaque 128 × 128 cellules (cellule 0,0078) dont la dernière colonne de dents est creusée : dents d'une cellule
    (profondeur 0,0078, sous la tolérance 0,0083 : elles peuvent disparaître) ou de six cellules (0,047 : la tolérance
    les impose). Dans les deux cas l'écart, dans les deux sens, reste sous la tolérance."""
    profondeur = 1 if dent == "fine" else 6
    largeur = 1 if dent == "fine" else 6

    def garder(x, z, i, j):
        return not (i >= 128 - profondeur and (j // largeur) % 2 == 1)

    pos, uv, faces = _grille(128, 128, garder=garder)
    source = _glb(tmp_path / "dents.glb", [[_prim(pos, faces, uv)]])
    rapport, cible = _tenir(tmp_path, source, budget)
    m, _, _ = _mesurer_cas(source, cible, budget, rapport, "F_dents_%s" % dent)
    _exiger_la_loi(m)


# ── G : maillage instancié ───────────────────────────────────────────────────────────────────────────────────────

def test_G_un_maillage_instancie_quatre_fois_tient_le_budget_en_instances_et_chaque_instance_reste_sous_sa_tolerance(
        tmp_path):
    """Un ruban courbe ouvert (2 048 triangles) porté par quatre nœuds (translation, échelle 3, échelle étirée
    (1, 5, 1)) ; budget de 800 triangles dessinés, soit 200 par instance. Le budget se recompte instances comprises ;
    l'écart de chaque instance est mesuré dans le MONDE avec la tolérance du juge calculée sur cette instance."""
    pos, uv, faces = _tore_param(lambda u, v: (np.cos(u * np.pi), np.sin(u * np.pi), v * 2.0), 64, 16)
    noeuds = [{"mesh": 0, "translation": [0.0, 0.0, 0.0]},
              {"mesh": 0, "translation": [5.0, 0.0, 0.0], "scale": [3.0, 3.0, 3.0]},
              {"mesh": 0, "translation": [-5.0, 0.0, 0.0]},
              {"mesh": 0, "translation": [0.0, 0.0, 6.0], "scale": [1.0, 5.0, 1.0]}]
    source = _glb(tmp_path / "instances.glb", [[_prim(pos, faces, uv)]], noeuds=noeuds)
    rapport, cible = _tenir(tmp_path, source, 800)
    m, apres, gltf = _mesurer_cas(source, cible, 800, rapport, "G_instances")
    m["noeuds_apres"] = [(n["mesh"], n.get("translation"), n.get("scale")) for n in gltf["nodes"][:4]]
    _preuve("G_instances.json", m)
    # chaque nœud garde sa transformée
    assert [(n["mesh"], n.get("translation"), n.get("scale")) for n in gltf["nodes"][:4]] == \
        [(n["mesh"], n.get("translation"), n.get("scale")) for n in noeuds]
    _exiger_la_loi(m)
    assert m["triangles_apres_recomptes"] % 4 == 0
    # le fichier ne dessine toujours que ce que le juge dit dessiner
    assert m["norme_apres"]["triangles"] == m["triangles_apres_recomptes"], m["norme_apres"]


def test_G_bis_un_maillage_instancie_dont_un_noeud_est_hors_scene_n_est_pas_compte_pour_lui(tmp_path):
    """Trois nœuds portent le maillage, dont un hors de la scène : le budget se compte sur les deux nœuds dessinés."""
    pos, uv, faces = _ruban_helice()
    source = _glb(tmp_path / "instances_hors_scene.glb", [[_prim(pos, faces, uv)]],
                  noeuds=[{"mesh": 0}, {"mesh": 0, "translation": [4.0, 0.0, 0.0]},
                          {"mesh": 0, "translation": [8.0, 0.0, 0.0]}])
    gltf, binaire = glb_lecture.lire(source)
    gltf["scenes"][0]["nodes"] = [0, 1]                # le nœud 2 existe mais n'est pas dessiné
    animation_gltf._ecrire(source, gltf, bytearray(binaire))
    rapport, cible = _tenir(tmp_path, source, 300)
    m, _, _ = _mesurer_cas(source, cible, 300, rapport, "G_bis_hors_scene")
    _exiger_la_loi(m)


# ── H : cape skinnée ─────────────────────────────────────────────────────────────────────────────────────────────

def _cape():
    pos, uv, faces = _grille(40, 40, x0=-0.5, z0=0.0, dx=1.0, dz=2.0)
    # plan XZ -> cape pendante : x reste, la hauteur est y = z, légère courbure
    P = np.stack([pos[:, 0], pos[:, 2], 0.15 * np.cos(pos[:, 0] * np.pi)], axis=1)
    w1 = np.clip((P[:, 1] - 0.8) / 0.8, 0.0, 1.0)
    w1 = w1 * w1 * (3 - 2 * w1)
    joints = np.zeros((len(P), 4))
    joints[:, 1] = 1
    weights = np.zeros((len(P), 4))
    weights[:, 0], weights[:, 1] = 1 - w1, w1
    return P, uv, faces[:, [0, 2, 1]], joints, weights


def _poser(P, J, W, angle, h):
    """Peau à deux os : l'os 1 tourne de `angle` autour de x au point (0, h, 0) ; os 0 immobile."""
    c, s = np.cos(angle), np.sin(angle)
    q = P - np.array([0.0, h, 0.0])
    r = np.stack([q[:, 0], c * q[:, 1] - s * q[:, 2], s * q[:, 1] + c * q[:, 2]], axis=1) + np.array([0.0, h, 0.0])
    w0 = np.where(J[:, 0] == 0, W[:, 0], 0.0) + np.where(J[:, 1] == 0, W[:, 1], 0.0)
    w1 = np.where(J[:, 0] == 1, W[:, 0], 0.0) + np.where(J[:, 1] == 1, W[:, 1], 0.0)
    return w0[:, None] * P + w1[:, None] * r


@pytest.mark.parametrize("joints_type,poids_type,budget", [(5121, 5126, 40), (5123, 5123, 40), (5121, 5126, 500), (5121, 5126, 700)])
def test_H_une_cape_skinnee_garde_chaque_sommet_avec_ses_os_et_ses_poids_et_sa_forme_en_pose(
        tmp_path, joints_type, poids_type, budget):
    """Pièce ouverte de 3 200 triangles, deux os, poids dégradés sur la hauteur. Chaque sommet écrit est un sommet de
    l'original avec les MÊMES os et les mêmes poids (octets lus et décodés ici) ; l'écart au repos est sous la
    tolérance ; l'écart dans une pose de 40° est mesuré et rapporté (borne dite plus bas)."""
    P, uv, faces, J, W = _cape()
    peau = {"hauteur": 0.8, "joints_type": joints_type, "poids_type": poids_type}
    source = _glb(tmp_path / "cape.glb", [[_prim(P, faces, uv, joints=J, weights=W)]], peau=peau)
    rapport, cible = _tenir(tmp_path, source, budget)
    nom = "H_cape_%d_%d_%d" % (joints_type, poids_type, budget)
    m, apres, gltf_apres = _mesurer_cas(source, cible, budget, rapport, nom)
    avant, _ = _lire(source)
    pa, pb = avant[0]["prims"][0], apres[0]["prims"][0]
    clef = lambda p, j, w: (tuple(np.round(p, 5)), tuple(j.astype(int)), tuple(np.round(w, 3)))  # noqa: E731
    origine = {clef(p, j, w) for p, j, w in zip(pa["pos"], pa["joints"], pa["weights"])}
    utilises = np.unique(pb["faces"].reshape(-1))
    hors = [i for i in utilises if clef(pb["pos"][i], pb["joints"][i], pb["weights"][i]) not in origine]
    m["sommets_ecrits_hors_de_l_origine"] = len(hors)
    # pose
    angle = np.deg2rad(40.0)
    ea, eb = _poser(pa["pos"], pa["joints"], pa["weights"], angle, 0.8), _poser(pb["pos"], pb["joints"], pb["weights"], angle, 0.8)
    v_r = _distance(_echantillons(ea, pa["faces"], 60_000), eb, pb["faces"])
    v_o = _distance(_echantillons(eb, pb["faces"], 60_000), ea, pa["faces"])
    m["ecart_en_pose_origine_vers_reduit"], m["ecart_en_pose_reduit_vers_origine"] = float(v_r.max()), float(v_o.max())
    m["tolerance_au_repos"] = m["pieces"][0]["tolerance"]
    _preuve(nom + ".json", m)
    _exiger_la_loi(m)
    assert not hors, "sommets écrits dont la position, les os ou les poids ne sont pas ceux d'un sommet d'origine"
    assert gltf_apres.get("skins") and "JOINTS_0" in gltf_apres["meshes"][0]["primitives"][0]["attributes"]


# ── H bis : cibles de morphing ───────────────────────────────────────────────────────────────────────────────────

def test_H_bis_une_piece_ouverte_a_cible_de_morphing_garde_ses_cibles_sommet_par_sommet(tmp_path):
    """Demi-sphère ouverte à une cible de morphing (déplacement le long de la normale). Chaque sommet écrit emporte SA
    cible : le déplacement lu à l'indice du sommet est celui de l'original au même sommet ; fichier valide."""
    pos, uv, faces = _demi_sphere(n_p=24, n_m=48)
    delta = 0.1 * _normales(pos, faces) * (1.0 + np.sin(5 * pos[:, [0]]))
    source = _glb(tmp_path / "morphing.glb", [[_prim(pos, faces, uv, cibles=[delta])]])
    rapport, cible = _tenir(tmp_path, source, 80)
    m, _, gltf = _mesurer_cas(source, cible, 80, rapport, "H_bis_morphing")
    gltf_a, bin_a = glb_lecture.lire(source)
    pa_ = gltf_a["meshes"][0]["primitives"][0]
    cle = {(tuple(np.round(p, 5)), tuple(np.round(t, 5))): d for p, t, d in zip(
        _acc(gltf_a, bin_a, pa_["attributes"]["POSITION"]), _acc(gltf_a, bin_a, pa_["attributes"]["TEXCOORD_0"]),
        _acc(gltf_a, bin_a, pa_["targets"][0]["POSITION"]))}      # les pôles ont 48 sommets : position ET uv
    gltf_b, bin_b = glb_lecture.lire(cible)
    prim = gltf_b["meshes"][0]["primitives"][0]
    P = _acc(gltf_b, bin_b, prim["attributes"]["POSITION"])
    U = _acc(gltf_b, bin_b, prim["attributes"]["TEXCOORD_0"])
    T = _acc(gltf_b, bin_b, prim["targets"][0]["POSITION"])
    faux = [i for i in range(len(P)) if (tuple(np.round(P[i], 5)), tuple(np.round(U[i], 5))) not in cle
            or not np.allclose(cle[(tuple(np.round(P[i], 5)), tuple(np.round(U[i], 5)))], T[i], atol=1e-5)]
    m["sommets_dont_la_cible_a_change"] = len(faux)
    _preuve("H_bis_morphing.json", m)
    _exiger_la_loi(m)
    assert not faux and len(T) == len(P)


# ── I : points et lignes ─────────────────────────────────────────────────────────────────────────────────────────

def test_I_les_primitives_de_points_et_de_lignes_sortent_intactes_et_le_fichier_reste_valide(tmp_path):
    """Un maillage de triangles denses, une primitive de points qui PARTAGE l'accesseur de position des triangles, et
    une primitive de lignes (indexée) sur ses propres sommets. Les triangles sont réduits, les points et les lignes
    sont écrits tels quels (mêmes positions, même nombre), la norme n'est pas dégradée."""
    pos, uv, faces = _demi_sphere(n_p=24, n_m=48)
    seg = np.array([[0, 1.0, 0], [1, 1.0, 0], [1, 2.0, 0], [0, 2.0, 0.5]], np.float64)
    prims = [_prim(pos, faces, uv),
             _prim(pos, np.zeros((0, 3), np.int64), mode=0, partage=0, sans_indices=True),
             _prim(seg, np.array([[0, 1], [1, 2], [2, 3]], np.int64), mode=1)]
    source = _glb(tmp_path / "points_lignes.glb", [prims])
    rapport, cible = _tenir(tmp_path, source, 100)
    m, apres, gltf = _mesurer_cas(source, cible, 100, rapport, "I_points_lignes")
    modes = [p["mode"] for p in apres[0]["prims"]]
    _exiger_la_loi(m)
    assert modes == [4, 0, 1]
    assert [p["positions_identiques"] for p in m["pieces"][1:]] == [True, True], m["pieces"]
    assert m["pieces"][1]["sommets_apres"] == len(pos), "les points ont été réduits avec les triangles"


def test_I_bis_un_fichier_qui_ne_porte_que_des_points_et_des_lignes_n_est_pas_modifie(tmp_path):
    seg = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0]], np.float64)
    source = _glb(tmp_path / "seulement_lignes.glb", [[_prim(seg, np.array([[0, 1], [1, 2]], np.int64), mode=1),
                                                       _prim(seg, np.zeros((0, 3), np.int64), mode=0, sans_indices=True)]])
    octets = source.read_bytes()
    rapport, cible = _tenir(tmp_path, source, 1)
    _preuve("I_bis_seulement_lignes.json", {k: rapport.get(k) for k in ("modifie", "atteint", "motif")})
    assert source.read_bytes() == octets and rapport["modifie"] is False
    assert rapport["atteint"] is True and rapport.get("motif")


# ── J : entrée vide ou dégénérée ─────────────────────────────────────────────────────────────────────────────────

def test_J_une_primitive_deja_degeneree_a_cote_d_un_maillage_dense_ne_fait_rien_perdre(tmp_path):
    """Un maillage dense et une primitive voisine dont tous les triangles sont dégénérés (un point répété) : valide dans
    l'original. Le dense est réduit, la dégénérée ne produit ni plantage ni manquement."""
    pos, uv, faces = _cylindre_ouvert(n_h=24, n_c=24)
    un_point = np.zeros((3, 3)) + np.array([3.0, 0.0, 0.0])
    source = _glb(tmp_path / "degeneree.glb", [[_prim(pos, faces, uv), _prim(un_point, np.array([[0, 1, 2]]))]])
    rapport, cible = _tenir(tmp_path, source, 60)
    m, _, _ = _mesurer_cas(source, cible, 60, rapport, "J_degeneree")
    assert m["norme_apres"]["erreurs"] <= m["norme_avant"]["erreurs"], m
    assert m["pieces"][0]["faces_apres"] >= 1 and m["pieces"][0]["aire_apres"] > 0
    assert rapport["atteint"] is True or rapport.get("motif"), rapport
    assert len(m["pieces"]) == 2


def test_J_bis_un_fichier_deja_hors_norme_par_un_accesseur_vide_est_laisse_sans_perte_et_sans_plantage(tmp_path):
    """L'original porte déjà un accesseur de compte nul (hors norme : 1 manquement ou plus). La réduction ne doit pas
    aggraver la norme ; elle peut garder l'original, motif dit, mais ne plante pas et ne vide rien."""
    pos, uv, faces = _cylindre_ouvert(n_h=24, n_c=24)

    def vide(gltf, vue, acc):
        gltf["accessors"].append({"bufferView": vue(b""), "componentType": 5126, "count": 0, "type": "VEC3"})
        gltf["bufferViews"][-1]["byteLength"] = 0

    source = _glb(tmp_path / "accesseur_vide.glb", [[_prim(pos, faces, uv)]], extra=vide)
    rapport, cible = _tenir(tmp_path, source, 60)
    m, _, _ = _mesurer_cas(source, cible, 60, rapport, "J_bis_accesseur_vide")
    m["note"] = "original hors norme : le point 10 ne retient qu'un fichier sans accesseur vide"
    _preuve("J_bis_accesseur_vide.json", m)
    assert m["norme_apres"]["erreurs"] <= m["norme_avant"]["erreurs"], m
    assert m["pieces"][0]["faces_apres"] >= 1
    assert rapport["atteint"] is True or rapport.get("motif"), rapport


def test_J_ter_un_fichier_sans_aucun_triangle_n_est_pas_modifie(tmp_path):
    source = _glb(tmp_path / "rien.glb", [[_prim(np.zeros((3, 3)), np.zeros((0, 3), np.int64), mode=0,
                                                 sans_indices=True)]], texture=False)
    octets = source.read_bytes()
    rapport, _ = _tenir(tmp_path, source, 10)
    assert source.read_bytes() == octets and rapport["modifie"] is False and rapport["atteint"] is True, rapport


# ── K : le croisement des nappes minces change-t-il ce que le juge voit ? ────────────────────────────────────────

@pytest.mark.parametrize("budget_relatif", [0.05, 0.02])
@pytest.mark.parametrize("fraction_de_couche", [0.07, 0.4])
@pytest.mark.parametrize("nom", ["sphere", "ellipsoide", "tore", "gourde", "superquadrique"])
def test_K_a_budget_plus_serre_que_le_tour_2_un_fichier_qui_tenait_volume_ferme_le_tient_encore(
        tmp_path, nom, fraction_de_couche, budget_relatif):
    """Les cinq formes à nappes doubles du tour 2 (écart de 0,07 et 0,4 couche), réduites à 5 % et 2 % des triangles (le
    tour 2 : 22 % et 10 %). Le croisement local des nappes mesuré en E ne doit pas faire passer l'intérieur visible,
    mesuré par le juge (`solidite.interieur_visible`), de sous le seuil à au-dessus : le fichier réduit ne doit pas
    être refusé par le juge là où l'original passait."""
    from juge_3d import controles as _controles_du_juge  # noqa: F401  (déclare les seuils au registre)
    from juge_3d import seuils
    from test_livraison_tour2_contre import _reduire_une_forme
    seuil = float(seuils.valeur("solidite.interieur_visible"))
    mesure = _reduire_une_forme(tmp_path, nom, fraction_de_couche, budget_relatif=budget_relatif)
    _preuve("K_%s_%s_%s.json" % (nom, str(fraction_de_couche).replace(".", "_"), str(budget_relatif).replace(".", "_")),
            {**mesure, "seuil": seuil})
    assert mesure["interieur_avant"] <= seuil
    assert not (mesure["interieur_avant"] <= seuil < mesure["interieur_apres"]), mesure


# ── L : non-régression du tour 2 sur le fichier réel (mesure lourde, hors passage courant) ──────────────────────

LANTERNE = ROOT / "application" / "output" / "3d" / "juge" / "livraison" / "20261128" / "entrees" / "lanterne_modele_couleurs.glb"


@pytest.mark.skipif(not __import__("os").environ.get("AURORA_MESURE_LOURDE") or not LANTERNE.is_file(),
                    reason="mesure lourde (≈100 s, ≈5,5 Go) : AURORA_MESURE_LOURDE=1 et le fichier du banc du 28/11")
def test_L_la_lanterne_du_banc_est_reduite_sans_aggraver_interieur_visible_flottants_inclus_ni_norme(tmp_path):
    """Lanterne du banc (560 280 triangles, une matière à textures de 4 096 px), budget de l'usage « jeu » (135 000) :
    le fichier réduit n'a ni plus de manquements à la norme, ni plus d'intérieur visible, ni plus de morceaux flottants
    ou inclus que l'original selon `juge_3d.solidite`, et la réduction ne dépasse pas 180 s (avant le tour 3 : 124,6 s
    sans charge)."""
    import resource
    from juge_3d import controles as _controles_du_juge  # noqa: F401  (déclare les seuils au registre)
    from juge_3d import seuils
    sortie = PREUVES / "lanterne" / "lanterne_135k.glb"
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.unlink(missing_ok=True)
    avant = solidite.mesurer(LANTERNE)
    norme_avant = _norme(LANTERNE)
    rapport = budget_d_usage.tenir(LANTERNE, 135000, sortie)
    apres = solidite.mesurer(sortie if sortie.exists() else LANTERNE)
    norme_apres = _norme(sortie if sortie.exists() else LANTERNE)
    seuil = float(seuils.valeur("solidite.interieur_visible"))
    mesure = {"entree": str(LANTERNE.relative_to(ROOT)), "seuil_interieur_visible": seuil,
              "rapport": {k: rapport.get(k) for k in ("modifie", "atteint", "motif", "triangles_avant", "triangles_apres",
                                                      "palier", "duree_s")},
              "norme_avant": norme_avant, "norme_apres": norme_apres,
              "interieur_visible_avant": avant["interieur_visible"]["part"],
              "interieur_visible_apres": apres["interieur_visible"]["part"],
              "morceaux_avant": avant["morceaux"], "morceaux_apres": apres["morceaux"],
              "pic_memoire_go": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576.0, 2)}
    _preuve("L_lanterne.json", mesure)
    assert rapport["modifie"] and rapport["atteint"], mesure["rapport"]
    assert norme_apres["erreurs"] <= norme_avant["erreurs"]
    assert mesure["interieur_visible_apres"] <= max(mesure["interieur_visible_avant"], 0.0) and \
        mesure["interieur_visible_apres"] <= seuil, mesure
    assert apres["morceaux"]["flottants"] <= avant["morceaux"]["flottants"], mesure["morceaux_apres"]
    assert apres["morceaux"]["inclus"] <= avant["morceaux"]["inclus"], mesure["morceaux_apres"]
    assert rapport["duree_s"] <= 180.0, rapport["duree_s"]


# ── M : la scène du phare du banc (la cause du tour), mesurée sans le module ───────────────────────────────────────

PHARE = (ROOT / "application" / "output" / "3d" / "juge" / "vague_20261128" / "livraison_preuves" / "tour3" / "phare"
         / "modele" / "scene_monde.glb")


def _composantes(pos, faces) -> int:
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    if not len(faces):
        return 0
    utiles, loc = np.unique(faces.reshape(-1), return_inverse=True)
    p = pos[utiles]
    diag = float(np.linalg.norm(p.max(axis=0) - p.min(axis=0))) or 1.0
    _, soude = np.unique(np.round((p - p.min(axis=0)) / (diag * 1e-6)).astype(np.int64), axis=0, return_inverse=True)
    f = soude.reshape(-1)[loc.reshape(-1, 3)]
    n = int(soude.max()) + 1
    a = np.concatenate([f[:, 0], f[:, 1], f[:, 2]])
    b = np.concatenate([f[:, 1], f[:, 2], f[:, 0]])
    return int(connected_components(coo_matrix((np.ones(len(a), np.int8), (a, b)), shape=(n, n)), directed=False)[0])


@pytest.mark.skipif(not __import__("os").environ.get("AURORA_MESURE_LOURDE") or not PHARE.is_file(),
                    reason="mesure lourde (≈100 s, ≈1 Go) : AURORA_MESURE_LOURDE=1 et la scène du phare du tour 3")
def test_M_la_scene_du_phare_ne_perd_aucune_piece_aucune_composante_et_reste_dans_la_norme():
    """La scène qui a causé le tour (1 006 949 triangles, six maillages dont un sol plat de 80 000 faces), budget 135 000.
    Mesuré ici : norme du juge, faces et aire par maillage, nombre de composantes connexes par maillage (soudées à
    1e-6 de la diagonale), et pour les maillages de moins de 100 000 faces l'écart dans les deux sens à la tolérance de
    la définition du juge. Le budget n'est pas atteignable sans détruire (le module le dit)."""
    sortie = PREUVES / "phare" / "scene_monde_135k.glb"
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.unlink(missing_ok=True)
    norme_avant = _norme(PHARE)
    rapport = budget_d_usage.tenir(PHARE, 135000, sortie)
    cible = sortie if sortie.exists() else PHARE
    avant, _ = _lire(PHARE)
    apres, _ = _lire(cible)
    mesure = {"norme_avant": norme_avant, "norme_apres": _norme(cible),
              "rapport": {k: rapport.get(k) for k in ("modifie", "atteint", "motif", "triangles_avant", "triangles_apres",
                                                      "palier", "duree_s")}, "maillages": []}
    for na, nb in zip(avant, apres):
        for pa, pb in zip(na["prims"], nb["prims"]):
            ligne = {"maillage": na["maillage"], "faces_avant": int(len(pa["faces"])), "faces_apres": int(len(pb["faces"])),
                     "aire_avant": _aire(pa["pos"], pa["faces"]), "aire_apres": _aire(pb["pos"], pb["faces"]),
                     "composantes_avant": _composantes(pa["pos"], pa["faces"]),
                     "composantes_apres": _composantes(pb["pos"], pb["faces"])}
            if len(pa["faces"]) <= 100_000:
                ligne["tolerance"] = _tolerance(pa["pos"][np.unique(pa["faces"].reshape(-1))],
                                                pa["pos"][np.unique(pa["faces"].reshape(-1))])
                v_r = _distance(_echantillons(pa["pos"], pa["faces"], 100_000), pb["pos"], pb["faces"])
                v_o = _distance(_echantillons(pb["pos"], pb["faces"], 100_000), pa["pos"], pa["faces"])
                ligne["ecart_origine_vers_reduit"], ligne["ecart_reduit_vers_origine"] = float(v_r.max()), float(v_o.max())
            mesure["maillages"].append(ligne)
    _preuve("M_phare.json", mesure)
    assert mesure["norme_apres"]["erreurs"] <= norme_avant["erreurs"], mesure["norme_apres"]
    for ligne in mesure["maillages"]:
        assert ligne["faces_apres"] >= 1 and ligne["aire_apres"] > 0, ligne
        assert ligne["composantes_apres"] >= ligne["composantes_avant"], ("une composante a disparu", ligne)
        if "tolerance" in ligne:
            marge = ligne["tolerance"] * 1.001 + 1e-6
            assert ligne["ecart_origine_vers_reduit"] <= marge and ligne["ecart_reduit_vers_origine"] <= marge, ligne
    if rapport.get("atteint"):
        assert mesure["norme_apres"]["triangles"] <= 135000
    else:
        assert rapport.get("motif")
