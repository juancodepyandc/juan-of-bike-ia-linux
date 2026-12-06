"""Rig neuronal : squelette adapté à la morphologie ET poids de peau, prédits par SkinTokens / TokenRig.

`rigger(source_glb, sortie_glb)` rigge n'importe quel GLB triangulé, sans connaître le sujet : le modèle
(VAST-AI, licence MIT) reçoit la surface seule et rend un squelette dont le nombre d'os, la hiérarchie et les
positions suivent la forme, puis les poids. Le moteur tourne dans SON environnement
(`~/.local/share/auroraia/envs/skintokens`) par un sous-processus (`rig_neuronal_moteur.py`), comme les autres
moteurs externes du projet ; ce module-ci ne dépend que de numpy et scipy.

Ce que garde le fichier de sortie : le maillage d'origine à l'octet près — mêmes sommets, mêmes normales,
mêmes coordonnées de texture, mêmes indices, mêmes images, mêmes matériaux, mêmes cibles de morphing. Ce qui
s'ajoute : les nœuds du squelette, une peau par repère de maillage (matrices de liaison inverses) et, sur chaque
primitive, JOINTS_0 / WEIGHTS_0. Un squelette déjà présent (peau, articulations, JOINTS_n / WEIGHTS_n) est
retiré : le fichier est riggé à neuf ; un nœud d'articulation qui porte du contenu (maillage, caméra, enfant
non articulé) est gardé comme nœud ordinaire.

Lois générales appliquées aux poids, aucune n'est propre à un sujet :
- les poids sont lus aux sommets SOUDÉS (sommets confondus à moins d'un millionième de la diagonale, grappes
  par distance réelle comme le juge) puis recopiés sur chaque sommet du fichier : deux sommets confondus d'une
  couture portent exactement les mêmes poids, aucune fissure ne peut s'ouvrir à la pose ;
- deux façons d'obtenir les poids des sommets d'origine sont calculées à chaque appel, et leur écart est
  rendu : (a) le report du dépôt d'origine, moyenne inverse de la distance des 8 échantillons de surface les
  plus proches (54 000 échantillons, distance euclidienne) ; (b) le champ du décodeur (FSQ-CVAE) évalué
  directement aux sommets (voir `rig_neuronal_moteur`). Par défaut, (a) : mesuré par `juge_3d.rig` sur les cinq
  maillages du banc du 21/11/2026 (même squelette, même graine), il divise l'étirement p99 par 1,9 à 3,8 sur
  quatre maillages et baisse l'étirement médian sur les cinq — la moyenne sur 8 voisins lisse des transitions
  que le champ rend en marche d'escalier ; il est pire sur un seul (créature, p99 117 → 211). La captation
  non contiguë ne change pas (elle tient au squelette) ;
- au plus 4 influences par sommet (les 4 plus fortes), renormalisées à une somme de 1 ; la masse retirée par
  cette troncature est mesurée ;
- un sommet sans poids (le champ ne désigne aucun os) reçoit les poids du sommet pondéré le plus proche LE
  LONG DE LA SURFACE (Dijkstra multi-source sur le graphe des arêtes soudées), jamais à travers le vide ; une
  pièce de surface où aucun sommet n'est pondéré reçoit ceux du sommet pondéré le plus proche dans l'espace
  (elle suit alors rigidement ce voisin). Les deux cas sont comptés dans le rapport.

Le rapport rendu dit toujours ce qui a été fait ; un fichier absent ou illisible, un moteur manquant, un délai
dépassé ou un rig incomplet rendent `ok: False` et un `motif`, jamais une exception.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

SCHEMA = "aurora.rig-neuronal.v1"

ICI = Path(__file__).resolve().parent
MOTEUR_SCRIPT = ICI / "rig_neuronal_moteur.py"
PYTHON_MOTEUR = Path(os.environ.get(
    "AURORA_SKINTOKENS_PYTHON", Path.home() / ".local/share/auroraia/envs/skintokens/bin/python"))
RACINE_MOTEUR = Path(os.environ.get(
    "AURORA_SKINTOKENS_RACINE", Path.home() / ".local/share/auroraia/external/SkinTokens"))
POINT_DE_CONTROLE = "experiments/articulation_xl_quantization_256_token_4/grpo_1400.ckpt"
FICHIERS_REQUIS = (POINT_DE_CONTROLE, "experiments/skin_vae_2_10_32768/last.ckpt", "models/Qwen3-0.6B/config.json")

INFLUENCES = 4                 # un jeu JOINTS_0 / WEIGHTS_0 porte quatre influences
SOUDURE_RELATIVE = 1e-6        # même tolérance que juge_3d.rig / juge_3d.maillage.souder
SANS_POIDS = 1e-4              # somme des poids du champ en dessous de laquelle aucun os n'est désigné
DELAI_S = 1800.0

COMP_TYPES = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NB_COMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
COMPRESSIONS = ("KHR_draco_mesh_compression", "EXT_meshopt_compression")


class Refus(Exception):
    """Motif d'échec rendu dans le rapport (jamais propagé hors de `rigger`)."""


# --------------------------------------------------------------------------------------------------------------
# Lecture du GLB
# --------------------------------------------------------------------------------------------------------------

def lire_glb(chemin: Path) -> tuple[dict, bytes]:
    try:
        donnees = Path(chemin).read_bytes()
    except OSError as exc:
        raise Refus(f"fichier illisible : {exc}") from None
    if len(donnees) < 20 or donnees[:4] != b"glTF":
        raise Refus("ce n'est pas un GLB (en-tête glTF absent)")
    version, longueur = struct.unpack_from("<II", donnees, 4)
    if version != 2:
        raise Refus(f"GLB version {version} (seule la 2 est lue)")
    pos, gltf, binaire = 12, None, b""
    while pos + 8 <= min(longueur, len(donnees)):
        taille, genre = struct.unpack_from("<II", donnees, pos)
        bloc = donnees[pos + 8: pos + 8 + taille]
        if genre == 0x4E4F534A:
            try:
                gltf = json.loads(bloc.decode("utf-8"))
            except ValueError as exc:
                raise Refus(f"JSON du GLB illisible : {exc}") from None
        elif genre == 0x004E4942 and not binaire:
            binaire = bytes(bloc)
        pos += 8 + taille
    if gltf is None:
        raise Refus("GLB sans bloc JSON")
    for ext in COMPRESSIONS:
        if ext in gltf.get("extensionsUsed", []):
            raise Refus(f"maillage compressé ({ext}) : non pris en charge, décompresser d'abord")
    tampons = gltf.get("buffers", [])
    if len(tampons) > 1 or any("uri" in t for t in tampons):
        raise Refus("tampon externe ou multiple : seul le tampon binaire interne d'un GLB est pris en charge")
    return gltf, binaire


def accesseur(gltf: dict, binaire: bytes, index: int) -> np.ndarray:
    acc = gltf["accessors"][index]
    dtype = np.dtype(COMP_TYPES[acc["componentType"]])
    nc, n = NB_COMP[acc["type"]], acc["count"]
    if "bufferView" in acc:
        vue = gltf["bufferViews"][acc["bufferView"]]
        debut = vue.get("byteOffset", 0) + acc.get("byteOffset", 0)
        pas = vue.get("byteStride") or dtype.itemsize * nc
        if pas == dtype.itemsize * nc:
            a = np.frombuffer(binaire, dtype=dtype, count=n * nc, offset=debut).reshape(n, nc).copy()
        else:
            brut = np.frombuffer(binaire, dtype=np.uint8, count=pas * (n - 1) + dtype.itemsize * nc, offset=debut)
            a = np.lib.stride_tricks.as_strided(brut, shape=(n, dtype.itemsize * nc), strides=(pas, 1)).copy()
            a = a.view(dtype).reshape(n, nc)
    else:
        a = np.zeros((n, nc), dtype=dtype)
    if "sparse" in acc:
        sp = acc["sparse"]
        vi, vv = gltf["bufferViews"][sp["indices"]["bufferView"]], gltf["bufferViews"][sp["values"]["bufferView"]]
        it = np.dtype(COMP_TYPES[sp["indices"]["componentType"]])
        ind = np.frombuffer(binaire, dtype=it, count=sp["count"],
                            offset=vi.get("byteOffset", 0) + sp["indices"].get("byteOffset", 0))
        val = np.frombuffer(binaire, dtype=dtype, count=sp["count"] * nc,
                            offset=vv.get("byteOffset", 0) + sp["values"].get("byteOffset", 0)).reshape(-1, nc)
        a = a.copy()
        a[ind.astype(np.int64)] = val
    if acc.get("normalized") and dtype.kind in "iu":
        info = np.iinfo(dtype)
        a = np.maximum(a.astype(np.float64) / info.max, -1.0)
    return a


def _matrice_noeud(n: dict) -> np.ndarray:
    if "matrix" in n:
        return np.asarray(n["matrix"], dtype=np.float64).reshape(4, 4).T
    t = np.asarray(n.get("translation", [0, 0, 0]), dtype=np.float64)
    x, y, z, w = n.get("rotation", [0, 0, 0, 1])
    s = np.asarray(n.get("scale", [1, 1, 1]), dtype=np.float64)
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    m = np.eye(4)
    m[:3, :3] = r * s
    m[:3, 3] = t
    return m


def _parents(gltf: dict) -> dict[int, int]:
    parent: dict[int, int] = {}
    for i, n in enumerate(gltf.get("nodes", [])):
        for e in n.get("children", []):
            if e in parent:
                raise Refus(f"le nœud {e} a deux parents : graphe de nœuds invalide")
            parent[e] = i
    return parent


def _repere_monde(gltf: dict) -> list[np.ndarray]:
    noeuds = gltf.get("nodes", [])
    parent = _parents(gltf)
    monde: list[np.ndarray | None] = [None] * len(noeuds)

    def calcul(i: int, pile: set[int]) -> np.ndarray:
        if monde[i] is not None:
            return monde[i]
        if i in pile:
            raise Refus("graphe de nœuds cyclique")
        pile.add(i)
        m = _matrice_noeud(noeuds[i])
        if i in parent:
            m = calcul(parent[i], pile) @ m
        monde[i] = m
        return m

    for i in range(len(noeuds)):
        calcul(i, set())
    return monde  # type: ignore[return-value]


def _noeuds_de_scene(gltf: dict) -> list[int]:
    """Nœuds atteints depuis les scènes (tous les nœuds racines s'il n'y a pas de scène)."""
    noeuds = gltf.get("nodes", [])
    if gltf.get("scenes"):
        racines = [r for s in gltf["scenes"] for r in s.get("nodes", [])]
    else:
        parent = _parents(gltf)
        racines = [i for i in range(len(noeuds)) if i not in parent]
    vus, pile = [], list(racines)
    deja: set[int] = set()
    while pile:
        i = pile.pop()
        if i in deja:
            continue
        deja.add(i)
        vus.append(i)
        pile.extend(noeuds[i].get("children", []))
    return vus


def _triangles(mode: int, ind: np.ndarray) -> np.ndarray:
    if mode == 4:
        return ind[: len(ind) // 3 * 3].reshape(-1, 3)
    if mode == 5:  # bande
        t = np.stack([ind[:-2], ind[1:-1], ind[2:]], axis=1)
        t[1::2] = t[1::2][:, [1, 0, 2]]
        return t
    if mode == 6:  # éventail
        return np.stack([np.full(len(ind) - 2, ind[0]), ind[1:-1], ind[2:]], axis=1)
    return np.zeros((0, 3), dtype=np.int64)


def collecter_surface(gltf: dict, binaire: bytes) -> dict[str, Any]:
    """Toutes les primitives des maillages atteints, en repère monde, concaténées."""
    monde = _repere_monde(gltf)
    noeuds = gltf.get("nodes", [])
    instances: dict[int, np.ndarray] = {}   # maillage -> repère monde du nœud qui le porte
    noeuds_maillage: list[int] = []
    for i in _noeuds_de_scene(gltf):
        if "mesh" not in noeuds[i]:
            continue
        m = noeuds[i]["mesh"]
        if m in instances and not np.allclose(instances[m], monde[i], atol=1e-9):
            raise Refus(f"le maillage {m} est instancié sous plusieurs repères : une peau ne peut pas les servir tous")
        instances[m] = monde[i]
        noeuds_maillage.append(i)
    if not instances:
        raise Refus("aucun maillage atteint depuis la scène")
    positions, faces, primitives = [], [], []
    decalage = 0
    for m, M in instances.items():
        for p, prim in enumerate(gltf["meshes"][m]["primitives"]):
            if "POSITION" not in prim.get("attributes", {}):
                raise Refus(f"primitive {m}/{p} sans POSITION")
            v = accesseur(gltf, binaire, prim["attributes"]["POSITION"]).astype(np.float64)
            if not np.all(np.isfinite(v)):
                raise Refus(f"primitive {m}/{p} : coordonnées non finies")
            vw = v @ M[:3, :3].T + M[:3, 3]
            mode = prim.get("mode", 4)
            ind = (accesseur(gltf, binaire, prim["indices"]).reshape(-1).astype(np.int64)
                   if "indices" in prim else np.arange(len(v), dtype=np.int64))
            tri = _triangles(mode, ind)
            positions.append(vw)
            faces.append(tri + decalage)
            primitives.append({"maillage": m, "primitive": p, "debut": decalage, "nombre": len(v),
                               "mode": mode, "triangles": int(len(tri))})
            decalage += len(v)
    return {"positions": np.concatenate(positions), "faces": np.concatenate(faces),
            "primitives": primitives, "instances": instances, "noeuds_maillage": noeuds_maillage}


# --------------------------------------------------------------------------------------------------------------
# Soudure, graphe, report des poids (lois générales, testées sans le moteur)
# --------------------------------------------------------------------------------------------------------------

def souder(points: np.ndarray, tolerance: float) -> tuple[np.ndarray, np.ndarray]:
    """Grappes de sommets à moins de `tolerance` (distance réelle). Rend (représentants, étiquette par sommet)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    uniques, inverse = np.unique(points, axis=0, return_inverse=True)
    inverse = inverse.reshape(-1)
    if tolerance > 0 and len(uniques) > 1:
        paires = cKDTree(uniques).query_pairs(r=tolerance, output_type="ndarray")
        if len(paires):
            g = coo_matrix((np.ones(len(paires)), (paires[:, 0], paires[:, 1])), shape=(len(uniques),) * 2)
            _, comp = connected_components(g, directed=False)
            inverse = comp[inverse]
            nb = int(comp.max()) + 1
            somme = np.zeros((nb, 3))
            np.add.at(somme, comp, uniques)
            uniques = somme / np.bincount(comp, minlength=nb)[:, None]
    return uniques, inverse


def selection_4(idx: np.ndarray, val: np.ndarray, k: int = INFLUENCES) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Garde les k plus fortes influences et les renormalise. Rend (indices, poids, masse retirée relative)."""
    val = np.clip(np.asarray(val, dtype=np.float64), 0.0, None)
    idx = np.asarray(idx, dtype=np.int64)
    if idx.shape[1] < k:
        manque = k - idx.shape[1]
        idx = np.concatenate([idx, np.zeros((len(idx), manque), dtype=np.int64)], axis=1)
        val = np.concatenate([val, np.zeros((len(val), manque))], axis=1)
    ordre = np.argsort(-val, axis=1, kind="stable")
    idx, val = np.take_along_axis(idx, ordre, 1), np.take_along_axis(val, ordre, 1)
    total = val.sum(1)
    garde_i, garde_v = idx[:, :k].copy(), val[:, :k].copy()
    s = garde_v.sum(1)
    retire = np.where(total > 0, 1.0 - s / np.maximum(total, 1e-300), 0.0)
    ok = s > 0
    garde_v[ok] /= s[ok, None]
    garde_i[garde_v == 0] = 0          # influence nulle : index neutre
    return garde_i, garde_v, retire


def aretes_des_faces(faces: np.ndarray) -> np.ndarray:
    a = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    a = np.sort(a, axis=1)
    a = a[a[:, 0] != a[:, 1]]
    return np.unique(a, axis=0)


def propager_poids(points: np.ndarray, faces: np.ndarray, idx: np.ndarray, val: np.ndarray,
                   pondere: np.ndarray) -> tuple[np.ndarray, np.ndarray, dict[str, int]]:
    """Donne à chaque sommet non pondéré les poids du sommet pondéré le plus proche le long de la surface ;
    à défaut (pièce sans aucun sommet pondéré), du plus proche dans l'espace."""
    idx, val = idx.copy(), val.copy()
    manque = ~pondere
    bilan = {"sans_poids": int(manque.sum()), "par_la_surface": 0, "par_l_espace": 0}
    if not manque.any():
        return idx, val, bilan
    if not pondere.any():
        raise Refus("le champ de poids ne désigne aucun os sur aucun sommet")
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    from scipy.spatial import cKDTree

    n = len(points)
    ar = aretes_des_faces(faces)
    source = np.full(n, -1, dtype=np.int64)
    if len(ar):
        lg = np.linalg.norm(points[ar[:, 0]] - points[ar[:, 1]], axis=1)
        lg = np.maximum(lg, 1e-12)
        g = coo_matrix((lg, (ar[:, 0], ar[:, 1])), shape=(n, n)).tocsr()
        sources = np.flatnonzero(pondere)
        _, _, origine = dijkstra(g, directed=False, indices=sources, min_only=True,
                                 return_predecessors=True)
        source = np.where(origine >= 0, origine, -1)
    par_surface = manque & (source >= 0)
    idx[par_surface], val[par_surface] = idx[source[par_surface]], val[source[par_surface]]
    bilan["par_la_surface"] = int(par_surface.sum())
    reste = manque & (source < 0)
    if reste.any():
        arbre = cKDTree(points[pondere])
        _, j = arbre.query(points[reste], k=1)
        cible = np.flatnonzero(pondere)[j]
        idx[reste], val[reste] = idx[cible], val[cible]
        bilan["par_l_espace"] = int(reste.sum())
    return idx, val, bilan


def report_par_echantillons(cibles: np.ndarray, echantillons: np.ndarray, e_idx: np.ndarray, e_val: np.ndarray,
                            nb_os: int, k: int = 8) -> np.ndarray:
    """Report du dépôt d'origine : moyenne inverse de la distance des k échantillons les plus proches.
    Rend des poids denses (N, nb_os)."""
    from scipy.spatial import cKDTree
    k = min(k, len(echantillons))
    d, j = cKDTree(echantillons).query(cibles, k=k)
    if k == 1:
        d, j = d[:, None], j[:, None]
    w = 1.0 / (d + 1e-8)
    w /= w.sum(1, keepdims=True)
    dense = np.zeros((len(cibles), nb_os))
    lignes = np.arange(len(cibles))
    for a in range(k):
        for b in range(e_idx.shape[1]):
            np.add.at(dense, (lignes, e_idx[j[:, a], b]), w[:, a] * e_val[j[:, a], b])
    return dense


def dense_vers_creux(dense: np.ndarray, k: int = 8) -> tuple[np.ndarray, np.ndarray]:
    k = min(k, dense.shape[1])
    idx = np.argpartition(-dense, kth=k - 1, axis=1)[:, :k]
    return idx, np.take_along_axis(dense, idx, axis=1)


def ecart_de_poids(i1: np.ndarray, v1: np.ndarray, i2: np.ndarray, v2: np.ndarray, nb_os: int) -> np.ndarray:
    """Distance de variation totale ½·Σ|w₁ − w₂| ∈ [0, 1] entre deux jeux de poids creux, par sommet."""
    n = len(i1)
    d = np.zeros((n, nb_os))
    lignes = np.repeat(np.arange(n), i1.shape[1])
    np.add.at(d, (lignes, i1.reshape(-1)), v1.reshape(-1))
    lignes = np.repeat(np.arange(n), i2.shape[1])
    np.add.at(d, (lignes, i2.reshape(-1)), -v2.reshape(-1))
    return 0.5 * np.abs(d).sum(1)


# --------------------------------------------------------------------------------------------------------------
# Squelette glTF
# --------------------------------------------------------------------------------------------------------------

def _quat_de_matrice(r: np.ndarray) -> list[float]:
    t = np.trace(r)
    if t > 0:
        s = 2.0 * np.sqrt(t + 1.0)
        q = [(r[2, 1] - r[1, 2]) / s, (r[0, 2] - r[2, 0]) / s, (r[1, 0] - r[0, 1]) / s, 0.25 * s]
    else:
        i = int(np.argmax(np.diag(r)))
        j, k = (i + 1) % 3, (i + 2) % 3
        s = 2.0 * np.sqrt(max(1.0 + r[i, i] - r[j, j] - r[k, k], 1e-300))
        q = [0.0, 0.0, 0.0, 0.0]
        q[i] = 0.25 * s
        q[j] = (r[j, i] + r[i, j]) / s
        q[k] = (r[k, i] + r[i, k]) / s
        q[3] = (r[k, j] - r[j, k]) / s
    q = np.asarray(q)
    q /= np.linalg.norm(q)
    if q[3] < 0:
        q = -q
    return [float(x) for x in q]


def _rotation_y_vers(d: np.ndarray) -> np.ndarray:
    """Plus petite rotation qui porte +Y sur la direction d (convention d'os : Y le long de l'os)."""
    y = np.array([0.0, 1.0, 0.0])
    n = np.linalg.norm(d)
    if n < 1e-12:
        return np.eye(3)
    d = d / n
    c = float(y @ d)
    if c < -1 + 1e-9:
        return np.diag([1.0, -1.0, -1.0])     # demi-tour autour de X
    v = np.cross(y, d)
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx / (1.0 + c)


def reperes_des_os(articulations: np.ndarray, parents: np.ndarray) -> np.ndarray:
    """Repère monde (4×4) de chaque articulation : origine à l'articulation, Y vers la moyenne de ses enfants
    (feuille : dans le prolongement de l'os parent)."""
    J = len(articulations)
    enfants: list[list[int]] = [[] for _ in range(J)]
    for j, p in enumerate(parents):
        if p >= 0:
            enfants[p].append(j)
    W = np.zeros((J, 4, 4))
    for j in range(J):
        if enfants[j]:
            d = articulations[enfants[j]].mean(0) - articulations[j]
        elif parents[j] >= 0:
            d = articulations[j] - articulations[parents[j]]
        else:
            d = np.array([0.0, 1.0, 0.0])
        W[j] = np.eye(4)
        W[j][:3, :3] = _rotation_y_vers(d)
        W[j][:3, 3] = articulations[j]
    return W


def ordre_parents_avant(parents: np.ndarray) -> list[int]:
    J = len(parents)
    vus, ordre = [False] * J, []

    def visiter(j: int, pile: set[int]):
        if vus[j]:
            return
        if j in pile:
            raise Refus("hiérarchie d'os cyclique rendue par le moteur")
        pile.add(j)
        if parents[j] >= 0:
            visiter(int(parents[j]), pile)
        vus[j] = True
        ordre.append(j)

    for j in range(J):
        visiter(j, set())
    return ordre


# --------------------------------------------------------------------------------------------------------------
# Écriture du GLB : maillage d'origine conservé, squelette ajouté
# --------------------------------------------------------------------------------------------------------------

def _aligne(n: int, a: int = 8) -> int:
    return (n + a - 1) // a * a


def ecrire_glb_rigge(gltf_src: dict, bin_src: bytes, surface: dict[str, Any], joints_par_sommet: np.ndarray,
                     poids_par_sommet: np.ndarray, articulations: np.ndarray, parents: np.ndarray,
                     noms: list[str], sortie: Path, generateur: str) -> dict[str, Any]:
    g = copy.deepcopy(gltf_src)
    noeuds = g.get("nodes", [])
    anciens_joints = {j for s in g.get("skins", []) for j in s.get("joints", [])}

    # 1. retirer les anciens os qui ne portent aucun contenu
    def contenu(i: int) -> bool:
        n = noeuds[i]
        return (i not in anciens_joints) or any(k in n for k in ("mesh", "camera", "extensions"))

    garde = [False] * len(noeuds)

    def sous_arbre(i: int) -> bool:
        r = contenu(i)
        for e in noeuds[i].get("children", []):
            r = sous_arbre(e) or r
        garde[i] = r
        return r

    parent = _parents(g)
    for i in range(len(noeuds)):
        if i not in parent:
            sous_arbre(i)
    nouv = {}
    for i, k in enumerate(garde):
        if k:
            nouv[i] = len(nouv)
    noeuds2 = []
    for i, n in enumerate(noeuds):
        if not garde[i]:
            continue
        n = dict(n)
        n.pop("skin", None)
        if "children" in n:
            ch = [nouv[e] for e in n["children"] if e in nouv]
            if ch:
                n["children"] = ch
            else:
                n.pop("children")
        noeuds2.append(n)
    g["nodes"] = noeuds2
    for s in g.get("scenes", []):
        s["nodes"] = [nouv[r] for r in s.get("nodes", []) if r in nouv]
    g.pop("skins", None)
    anims = []
    for a in g.get("animations", []):
        canaux = []
        for c in a.get("channels", []):
            t = c.get("target", {})
            if "node" in t:
                if t["node"] not in nouv:
                    continue
                t["node"] = nouv[t["node"]]
            canaux.append(c)
        if canaux:
            utilises = sorted({c["sampler"] for c in canaux})
            remap = {o: k for k, o in enumerate(utilises)}
            a["samplers"] = [a["samplers"][o] for o in utilises]
            for c in canaux:
                c["sampler"] = remap[c["sampler"]]
            a["channels"] = canaux
            anims.append(a)
    if anims:
        g["animations"] = anims
    else:
        g.pop("animations", None)

    # 2. retirer les anciens JOINTS_n / WEIGHTS_n
    for m in g.get("meshes", []):
        for p in m["primitives"]:
            for k in [k for k in p.get("attributes", {}) if k.startswith(("JOINTS_", "WEIGHTS_"))]:
                del p["attributes"][k]

    # 3. nouveaux nœuds d'os
    J = len(articulations)
    W = reperes_des_os(articulations, parents)
    base = len(g["nodes"])
    indices_os = list(range(base, base + J))
    ordre_parents_avant(parents)       # refuse une hiérarchie cyclique ou un parent hors du squelette
    noeuds_os = []
    for j in range(J):
        if parents[j] >= 0:
            local = np.linalg.inv(W[parents[j]]) @ W[j]
        else:
            local = W[j]
        r = local[:3, :3]
        u, _, vt = np.linalg.svd(r)
        r = u @ vt
        noeuds_os.append({"name": str(noms[j]), "translation": [float(x) for x in local[:3, 3]],
                          "rotation": _quat_de_matrice(r)})
    for j in range(J):
        if parents[j] >= 0:
            noeuds_os[parents[j]].setdefault("children", []).append(base + j)
    g["nodes"].extend(noeuds_os)
    racines = [base + j for j in range(J) if parents[j] < 0]

    # scènes qui contiennent un maillage riggé : y ranger les racines du squelette
    noeuds_maillage = {nouv[i] for i in surface["noeuds_maillage"]}
    for s in g.get("scenes", []):
        atteints, pile = set(), list(s.get("nodes", []))
        while pile:
            i = pile.pop()
            if i in atteints:
                continue
            atteints.add(i)
            pile.extend(g["nodes"][i].get("children", []))
        if atteints & noeuds_maillage:
            s["nodes"] = s.get("nodes", []) + racines

    # 4. accessoires référencés, puis reconstruction du tampon
    accs = g.get("accessors", [])
    utilises: set[int] = set()
    for m in g.get("meshes", []):
        for p in m["primitives"]:
            utilises.update(p.get("attributes", {}).values())
            if "indices" in p:
                utilises.add(p["indices"])
            for t in p.get("targets", []):
                utilises.update(t.values())
    for a in g.get("animations", []):
        for sp in a["samplers"]:
            utilises.update([sp["input"], sp["output"]])
    remap_acc = {o: k for k, o in enumerate(sorted(utilises))}
    vues_utilisees: set[int] = set()
    for o in remap_acc:
        a = accs[o]
        if "bufferView" in a:
            vues_utilisees.add(a["bufferView"])
        if "sparse" in a:
            vues_utilisees.update([a["sparse"]["indices"]["bufferView"], a["sparse"]["values"]["bufferView"]])
    for im in g.get("images", []):
        if "bufferView" in im:
            vues_utilisees.add(im["bufferView"])
    vues = g.get("bufferViews", [])
    remap_vue = {o: k for k, o in enumerate(sorted(vues_utilisees))}
    morceaux: list[bytes] = []
    pos = 0
    vues2 = []
    for o in sorted(vues_utilisees):
        v = dict(vues[o])
        brut = bin_src[v.get("byteOffset", 0): v.get("byteOffset", 0) + v["byteLength"]]
        p2 = _aligne(pos)
        morceaux.append(b"\0" * (p2 - pos))
        morceaux.append(brut)
        v["byteOffset"], v["buffer"] = p2, 0
        pos = p2 + len(brut)
        vues2.append(v)

    def ajouter_vue(donnees: bytes, cible: int | None = None) -> int:
        nonlocal pos
        p2 = _aligne(pos)
        morceaux.append(b"\0" * (p2 - pos))
        morceaux.append(donnees)
        v = {"buffer": 0, "byteOffset": p2, "byteLength": len(donnees)}
        if cible:
            v["target"] = cible
        pos = p2 + len(donnees)
        vues2.append(v)
        return len(vues2) - 1

    accs2 = []
    for o in sorted(utilises):
        a = dict(accs[o])
        if "bufferView" in a:
            a["bufferView"] = remap_vue[a["bufferView"]]
        if "sparse" in a:
            sp = copy.deepcopy(a["sparse"])
            sp["indices"]["bufferView"] = remap_vue[sp["indices"]["bufferView"]]
            sp["values"]["bufferView"] = remap_vue[sp["values"]["bufferView"]]
            a["sparse"] = sp
        accs2.append(a)
    for m in g.get("meshes", []):
        for p in m["primitives"]:
            p["attributes"] = {k: remap_acc[v] for k, v in p.get("attributes", {}).items()}
            if "indices" in p:
                p["indices"] = remap_acc[p["indices"]]
            if "targets" in p:
                p["targets"] = [{k: remap_acc[v] for k, v in t.items()} for t in p["targets"]]
    for a in g.get("animations", []):
        for sp in a["samplers"]:
            sp["input"], sp["output"] = remap_acc[sp["input"]], remap_acc[sp["output"]]
    for im in g.get("images", []):
        if "bufferView" in im:
            im["bufferView"] = remap_vue[im["bufferView"]]

    # 5. JOINTS_0 / WEIGHTS_0 par primitive, peaux par repère de maillage
    type_j = 5121 if J <= 256 else 5123
    np_j = np.uint8 if J <= 256 else np.uint16
    for pr in surface["primitives"]:
        d, n = pr["debut"], pr["nombre"]
        jj = np.ascontiguousarray(joints_par_sommet[d:d + n].astype(np_j))
        ww = np.ascontiguousarray(poids_par_sommet[d:d + n].astype(np.float32))
        vj = ajouter_vue(jj.tobytes(), 34962)
        accs2.append({"bufferView": vj, "componentType": type_j, "count": int(n), "type": "VEC4"})
        ia = len(accs2) - 1
        vw = ajouter_vue(ww.tobytes(), 34962)
        accs2.append({"bufferView": vw, "componentType": 5126, "count": int(n), "type": "VEC4",
                      "min": ww.min(0).tolist(), "max": ww.max(0).tolist()})
        iw = len(accs2) - 1
        attr = g["meshes"][pr["maillage"]]["primitives"][pr["primitive"]]["attributes"]
        attr["JOINTS_0"], attr["WEIGHTS_0"] = ia, iw
    peaux, peau_de_repere = [], {}
    for i_src in surface["noeuds_maillage"]:
        m = noeuds[i_src]["mesh"]
        M = surface["instances"][m]
        cle = tuple(np.round(M, 12).reshape(-1))
        if cle not in peau_de_repere:
            ibm = np.stack([np.linalg.inv(W[j]) @ M for j in range(J)])
            # glTF : matrices en colonnes
            donnees = np.ascontiguousarray(np.transpose(ibm, (0, 2, 1)).astype(np.float32)).tobytes()
            vi = ajouter_vue(donnees)
            accs2.append({"bufferView": vi, "componentType": 5126, "count": J, "type": "MAT4"})
            peau = {"name": "aurora_rig_neuronal", "inverseBindMatrices": len(accs2) - 1, "joints": indices_os}
            if len(racines) == 1:
                peau["skeleton"] = racines[0]
            peaux.append(peau)
            peau_de_repere[cle] = len(peaux) - 1
        g["nodes"][nouv[i_src]]["skin"] = peau_de_repere[cle]
    g["skins"] = peaux
    g["accessors"], g["bufferViews"] = accs2, vues2
    binaire = b"".join(morceaux)
    binaire += b"\0" * (_aligne(len(binaire), 4) - len(binaire))
    g["buffers"] = [{"byteLength": len(binaire)}]
    asset = g.setdefault("asset", {"version": "2.0"})
    asset["generator"] = (asset.get("generator", "") + " + " + generateur).strip(" +")

    js = json.dumps(g, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    js += b" " * (_aligne(len(js), 4) - len(js))
    total = 12 + 8 + len(js) + 8 + len(binaire)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    provisoire = sortie.with_name(sortie.name + ".partiel")
    with open(provisoire, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, total))
        f.write(struct.pack("<II", len(js), 0x4E4F534A))
        f.write(js)
        f.write(struct.pack("<II", len(binaire), 0x004E4942))
        f.write(binaire)
    os.replace(provisoire, sortie)
    return {"os": J, "racines": len(racines), "peaux": len(peaux), "noeuds_retires": len(noeuds) - len(nouv)}


def _empreinte(gltf: dict, binaire: bytes, i: int) -> str:
    return hashlib.sha256(np.ascontiguousarray(accesseur(gltf, binaire, i)).tobytes()).hexdigest()


def verifier_conservation(gltf_a: dict, bin_a: bytes, gltf_b: dict, bin_b: bytes) -> dict[str, Any]:
    """Le maillage d'origine est-il intact ? Compare attributs, indices, cibles et images, octet par octet."""
    ecarts = []
    for m, (ma, mb) in enumerate(zip(gltf_a.get("meshes", []), gltf_b.get("meshes", []))):
        for p, (pa, pb) in enumerate(zip(ma["primitives"], mb["primitives"])):
            for k, ia in pa.get("attributes", {}).items():
                if k.startswith(("JOINTS_", "WEIGHTS_")):
                    continue
                ib = pb.get("attributes", {}).get(k)
                if ib is None or _empreinte(gltf_a, bin_a, ia) != _empreinte(gltf_b, bin_b, ib):
                    ecarts.append(f"{m}/{p}/{k}")
            if "indices" in pa and _empreinte(gltf_a, bin_a, pa["indices"]) != _empreinte(gltf_b, bin_b, pb["indices"]):
                ecarts.append(f"{m}/{p}/indices")
            if pa.get("material") != pb.get("material"):
                ecarts.append(f"{m}/{p}/material")
            for t, (ta, tb) in enumerate(zip(pa.get("targets", []), pb.get("targets", []))):
                for k in ta:
                    if _empreinte(gltf_a, bin_a, ta[k]) != _empreinte(gltf_b, bin_b, tb[k]):
                        ecarts.append(f"{m}/{p}/cible{t}/{k}")

    def image(gl, bi, im):
        if "bufferView" not in im:
            return im.get("uri")
        v = gl["bufferViews"][im["bufferView"]]
        return hashlib.sha256(bi[v.get("byteOffset", 0): v.get("byteOffset", 0) + v["byteLength"]]).hexdigest()

    for k, (ia, ib) in enumerate(zip(gltf_a.get("images", []), gltf_b.get("images", []))):
        if image(gltf_a, bin_a, ia) != image(gltf_b, bin_b, ib):
            ecarts.append(f"image{k}")
    for cle in ("materials", "textures", "samplers"):
        if gltf_a.get(cle) != gltf_b.get(cle):
            ecarts.append(cle)
    if len(gltf_a.get("images", [])) != len(gltf_b.get("images", [])):
        ecarts.append("nombre d'images")
    return {"intact": not ecarts, "ecarts": ecarts}


# --------------------------------------------------------------------------------------------------------------
# Sous-processus du moteur
# --------------------------------------------------------------------------------------------------------------

def _tuer_l_arbre(proc: subprocess.Popen) -> None:
    """Tue le moteur et tout ce qu'il a lancé (chargeurs, workers torch). Unix : son groupe de processus
    (start_new_session). Windows, sans killpg : taskkill /T sur l'arbre, puis proc.kill() si besoin."""
    if hasattr(os, "killpg"):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        return
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass


def _memoire_du_processus(pid: int) -> int | None:
    try:
        r = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    for ligne in r.stdout.splitlines():
        morceaux = [x.strip() for x in ligne.split(",")]
        if len(morceaux) == 2 and morceaux[0] == str(pid):
            try:
                return int(morceaux[1])
            except ValueError:
                return None
    return None


def lancer_moteur(entree: Path, sortie: Path, python_moteur: Path, racine: Path, delai_s: float,
                  options: dict[str, Any], script: Path = MOTEUR_SCRIPT) -> dict[str, Any]:
    cmd = [str(python_moteur), str(script), "--entree", str(entree), "--sortie", str(sortie)]
    for k, v in options.items():
        cmd += [f"--{k}", str(v)]
    env = dict(os.environ)
    env.setdefault("OMP_NUM_THREADS", "4")
    env["PYTHONNOUSERSITE"] = "1"
    env.pop("PYTHONPATH", None)
    env.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    journal = sortie.with_suffix(".log")
    t0 = time.perf_counter()
    with open(journal, "wb") as log:
        proc = subprocess.Popen(cmd, cwd=str(racine), env=env, stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True)
        pic = {"mio": 0}
        fini = threading.Event()

        def surveiller():
            while not fini.is_set():
                m = _memoire_du_processus(proc.pid)
                if m is not None:
                    pic["mio"] = max(pic["mio"], m)
                fini.wait(0.5)

        veille = threading.Thread(target=surveiller, daemon=True)
        veille.start()
        delai_depasse = False
        try:
            code = proc.wait(timeout=delai_s)
        except subprocess.TimeoutExpired:
            delai_depasse = True
            _tuer_l_arbre(proc)
            code = proc.wait()
        fini.set()
        veille.join(timeout=5)
    duree = time.perf_counter() - t0
    try:
        rapport = json.loads(sortie.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rapport = {"ok": False}
    try:
        queue = journal.read_text(encoding="utf-8", errors="replace")[-3000:]
    except OSError:
        queue = ""
    if delai_depasse:
        rapport["ok"] = False
        rapport["motif"] = f"délai dépassé ({delai_s:.0f} s) : moteur arrêté"
    elif code != 0 and not rapport.get("motif"):
        rapport["ok"] = False
        rapport["motif"] = f"moteur sorti en code {code} sans rapport ; fin du journal : {queue[-600:]}"
    rapport["code_retour"] = code
    rapport["duree_processus_s"] = round(duree, 2)
    rapport["memoire_graphique_pic_mio"] = pic["mio"] or None
    rapport["journal"] = str(journal)
    return rapport


# --------------------------------------------------------------------------------------------------------------
# Point d'entrée
# --------------------------------------------------------------------------------------------------------------

def rigger(source_glb: str | Path, sortie_glb: str | Path, *, classe: str = "articulation", graine: int = 0,
           faisceaux: int = 10, report: str = "echantillons", delai_s: float = DELAI_S,
           python_moteur: str | Path | None = None, racine_moteur: str | Path | None = None,
           script_moteur: str | Path | None = None, garder_intermediaires: bool = False) -> dict[str, Any]:
    """Rigge `source_glb` et écrit `sortie_glb`. Rend toujours un rapport (dict), jamais d'exception.

    classe : jeton de classe du modèle ("articulation" : générique, celui de la démo du dépôt ; "vroid" :
             squelette humanoïde nommé du jeu VRoid ; "rignet"). C'est une entrée du modèle, choisie par
             l'appelant ; ce module n'en déduit aucune du sujet.
    report : "echantillons" (report du dépôt d'origine, par défaut, meilleur au juge sur 4 maillages sur 5)
             ou "champ" (décodeur évalué aux sommets d'origine).
    """
    t0 = time.perf_counter()
    source, sortie = Path(source_glb), Path(sortie_glb)
    py = Path(python_moteur) if python_moteur else PYTHON_MOTEUR
    racine = Path(racine_moteur) if racine_moteur else RACINE_MOTEUR
    script = Path(script_moteur) if script_moteur else MOTEUR_SCRIPT
    rapport: dict[str, Any] = {"schema": SCHEMA, "ok": False, "motif": None, "source": str(source),
                               "sortie": str(sortie), "classe": classe, "graine": graine, "faisceaux": faisceaux,
                               "report": report, "durees_s": {}}

    def fin(motif: str | None = None) -> dict[str, Any]:
        if motif:
            rapport["ok"], rapport["motif"] = False, motif
        rapport["durees_s"]["total"] = round(time.perf_counter() - t0, 2)
        return rapport

    if report not in ("champ", "echantillons"):
        return fin(f"report inconnu : {report!r}")
    if not source.is_file():
        return fin(f"fichier source absent : {source}")
    if not py.is_file():
        return fin(f"environnement du moteur absent : {py}")
    if not script.is_file():
        return fin(f"script du moteur absent : {script}")
    manquants = [f for f in FICHIERS_REQUIS if not (racine / f).exists()]
    if not (racine / "src").is_dir() or manquants:
        return fin(f"copie de SkinTokens incomplète sous {racine} : {manquants or ['src/']}")
    try:
        t = time.perf_counter()
        gltf, binaire = lire_glb(source)
        surface = collecter_surface(gltf, binaire)
        pos = surface["positions"]
        diag = float(np.linalg.norm(pos.max(0) - pos.min(0)))
        if not diag > 0:
            raise Refus("maillage de taille nulle")
        uniques, etiquette = souder(pos, SOUDURE_RELATIVE * diag)
        faces = etiquette[surface["faces"]]
        faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])]
        if len(faces) == 0:
            raise Refus("aucun triangle non dégénéré")
        rapport["maillage"] = {"sommets": int(len(pos)), "sommets_soudes": int(len(uniques)),
                               "triangles": int(len(faces)), "primitives": len(surface["primitives"]),
                               "diagonale": diag}
        rapport["durees_s"]["lecture_soudure"] = round(time.perf_counter() - t, 2)

        try:
            sortie.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise Refus(f"dossier de sortie impossible à créer : {exc}") from None
        dossier = Path(tempfile.mkdtemp(prefix=f".{sortie.stem}_rig_neuronal_", dir=str(sortie.parent)))
        entree_npz, sortie_npz = dossier / "entree.npz", dossier / "sortie.npz"
        np.savez(entree_npz, sommets=uniques.astype(np.float32), faces=faces.astype(np.int64))
        moteur = lancer_moteur(entree_npz, sortie_npz, py, racine, delai_s,
                               {"classe": classe, "graine": graine, "faisceaux": faisceaux, "ckpt": POINT_DE_CONTROLE},
                               script)
        journal = Path(moteur.get("journal", ""))
        if journal.is_file():                      # le journal du moteur reste à côté de la sortie
            garde_journal = sortie.with_name(sortie.stem + ".moteur.log")
            os.replace(journal, garde_journal)
            moteur["journal"] = str(garde_journal)
        r = dict(np.load(sortie_npz)) if (moteur.get("ok") and sortie_npz.is_file()) else None
        if not garder_intermediaires:
            for f in dossier.iterdir():
                f.unlink()
            dossier.rmdir()
        else:
            rapport["intermediaires"] = str(dossier)
        rapport["moteur"] = {k: v for k, v in moteur.items() if k != "trace"}
        if moteur.get("trace"):
            rapport["moteur"]["trace"] = moteur["trace"][-1500:]
        rapport["durees_s"]["moteur"] = moteur.get("duree_processus_s")
        rapport["memoire_graphique_pic_mio"] = moteur.get("memoire_graphique_pic_mio")
        if not moteur.get("ok") or r is None:
            return fin(f"moteur : {moteur.get('motif') or 'aucune sortie'}")

        t = time.perf_counter()
        artic = np.asarray(r["articulations"], dtype=np.float64)
        parents = np.asarray(r["parents"], dtype=np.int64)
        noms = [str(x) for x in r["noms"]]
        J = len(artic)
        if J == 0:
            raise Refus("le moteur a rendu un squelette vide")
        if not np.all(np.isfinite(artic)):
            raise Refus("articulations non finies")
        if len(parents) != J or np.any(parents < -1) or np.any(parents >= J):
            raise Refus("hiérarchie d'os invalide rendue par le moteur")
        if J > 65535:
            raise Refus(f"{J} os : au-delà de ce que JOINTS_0 sait indexer")
        p_idx, p_val, p_som = r["poids_idx"], r["poids_val"], r["poids_somme"]
        if len(p_idx) != len(uniques):
            raise Refus("le moteur a rendu des poids pour un autre nombre de sommets")
        rapport["calibrage"] = {"somme_brute_mediane": float(np.median(p_som)),
                                "somme_brute_p05": float(np.percentile(p_som, 5)),
                                "somme_brute_p95": float(np.percentile(p_som, 95))}

        # poids du rapport retenu, sur les sommets soudés
        e_idx, e_val, ech = r["ech_idx"], r["ech_val"], r["echantillons"].astype(np.float64)
        dense_ech = report_par_echantillons(uniques, ech, e_idx, e_val, J)
        r_idx, r_val = dense_vers_creux(dense_ech)
        c_i, c_v, c_retire = selection_4(p_idx, p_val)
        e_i, e_v, e_retire = selection_4(r_idx, r_val)
        ecart = ecart_de_poids(c_i, c_v, e_i, e_v, J)
        dom_diff = c_i[:, 0] != e_i[:, 0]
        rapport["report"] = {
            "methode_retenue": ("champ du décodeur évalué aux sommets d'origine (pas de report)" if report == "champ"
                                else "moyenne inverse de la distance des 8 échantillons les plus proches (dépôt d'origine)"),
            "ecart_champ_vs_echantillons": {
                "variation_totale_moyenne": float(ecart.mean()),
                "variation_totale_p95": float(np.percentile(ecart, 95)),
                "variation_totale_max": float(ecart.max()),
                "part_os_dominant_different": float(dom_diff.mean()),
            },
        }
        if report == "champ":
            i4, v4, retire, brut = c_i, c_v, c_retire, p_som
        else:
            i4, v4, retire, brut = e_i, e_v, e_retire, dense_ech.sum(1)
        rapport["troncature_4_influences"] = {"masse_retiree_moyenne": float(retire.mean()),
                                              "masse_retiree_p99": float(np.percentile(retire, 99)),
                                              "masse_retiree_max": float(retire.max())}
        pondere = brut >= SANS_POIDS
        i4, v4, bilan = propager_poids(uniques, faces, i4, v4, pondere)
        rapport["sommets_sans_poids"] = bilan

        # recopie sur chaque sommet du fichier : sommets confondus = mêmes poids
        joints_sommet, poids_sommet = i4[etiquette], v4[etiquette]
        # points / lignes : rien à souder, ils ont leurs propres sommets dans la soudure
        rapport["durees_s"]["report_poids"] = round(time.perf_counter() - t, 2)

        t = time.perf_counter()
        ecriture = ecrire_glb_rigge(gltf, binaire, surface, joints_sommet, poids_sommet, artic, parents, noms,
                                    sortie, "AuroraIA rig_neuronal (SkinTokens/TokenRig)")
        rapport["squelette"] = {**ecriture, "noms": noms, "parents": parents.tolist(),
                                "classe_rendue": moteur.get("classe_rendue")}
        rapport["durees_s"]["ecriture"] = round(time.perf_counter() - t, 2)
        gl2, bin2 = lire_glb(sortie)
        rapport["conservation"] = verifier_conservation(gltf, binaire, gl2, bin2)
        rapport["ok"] = bool(rapport["conservation"]["intact"])
        if not rapport["ok"]:
            return fin(f"maillage d'origine altéré à l'écriture : {rapport['conservation']['ecarts'][:5]}")
        return fin()
    except Refus as exc:
        return fin(str(exc))
    except MemoryError:
        return fin("mémoire vive insuffisante")
    except Exception as exc:  # aucune exception ne sort : le motif est rendu
        import traceback
        rapport["trace"] = traceback.format_exc()[-2000:]
        return fin(f"{type(exc).__name__}: {exc}")


def main(arguments: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Rig neuronal SkinTokens d'un GLB")
    ap.add_argument("source")
    ap.add_argument("sortie")
    ap.add_argument("--classe", default="articulation")
    ap.add_argument("--graine", type=int, default=0)
    ap.add_argument("--faisceaux", type=int, default=10)
    ap.add_argument("--report", default="echantillons", choices=("champ", "echantillons"))
    ap.add_argument("--delai", type=float, default=DELAI_S)
    ap.add_argument("--rapport", help="chemin du rapport JSON (défaut : SORTIE.rig.json)")
    a = ap.parse_args(arguments)
    r = rigger(a.source, a.sortie, classe=a.classe, graine=a.graine, faisceaux=a.faisceaux, report=a.report,
               delai_s=a.delai)
    chemin = Path(a.rapport) if a.rapport else Path(a.sortie).with_suffix(".rig.json")
    try:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass
    print(json.dumps({k: r.get(k) for k in ("ok", "motif", "sortie", "durees_s", "memoire_graphique_pic_mio")},
                     ensure_ascii=False))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
