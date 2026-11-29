"""Rendre un sujet en pièces séparées (cape, cheveux, corps…) au lieu d'une seule surface fondue.

Le manque (28/11/2026). Le générateur (TRELLIS.2, cascade 1536) rend UNE surface : sur l'escrimeuse du banc
(`banc/20261128_nuit/personnage_anime_mouvement_t0`) la cape et les cheveux sont fondus au corps. Mesuré par les
autres voies : les poids de peau du bras coulent dans la cape, les nappes ouvertes sans épaisseur fixent un plancher
d'intérieur visible de 0,47 à 0,62 %, et aucune physique secondaire n'est possible sans pièce à part.

Deux moteurs tiers, lancés chacun dans leur environnement à part (`~/.local/share/auroraia/envs/pieces`, qui
réutilise en lecture la pile torch 2.7 cu128 de `envs/skintokens`) par sous-processus :

* PartCrafter (wgsxm/PartCrafter) : une image → N pièces, chacune un volume fermé décodé par cubes marchants ;
* HoloPart (VAST-AI/HoloPart) : un maillage déjà découpé en pièces → chaque pièce complétée en volume fermé
  (la partie cachée sous la cape, par exemple).

Ce module garde ce que l'épreuve du 28/11/2026 a mesuré utile (carnet
`output/3d/juge/pieces/20261128/epreuve.json`) :

1. `generer_pieces` — PartCrafter sur l'image de référence, pour un ou plusieurs nombres de pièces ;
2. `recaler` — similitude (rotation du groupe du cube, puis ICP avec échelle, correspondances dans les deux sens)
   qui pose un nuage sur un autre sans rien savoir du sujet ;
3. `etiqueter_faces` — chaque face d'un maillage fin (TRELLIS.2) reçoit la pièce PartCrafter la plus proche, avec
   la netteté des frontières mesurée (marge d1/d2, densité de frontière, fragmentation) ;
4. `completer_pieces` — HoloPart sur le maillage fin étiqueté ;
5. `mesurer_pieces` — fermeture, composantes, fidélité de la partie visible, pénétrations entre pièces.

Chaque fonction publique rend un rapport `{"ok", "mesures", "motif"}` : une panne se dit (ok=False et son motif),
elle ne passe jamais pour un succès, et rien n'est remplacé en silence (une pièce que le moteur n'a pas pu décoder
est comptée et nommée, jamais remplacée par un maillage factice comme le fait le script d'exemple de PartCrafter).

Le moteur s'exécute par `python generation_par_pieces.py moteur partcrafter|holopart …` dans l'environnement à
part ; le reste (recalage, étiquetage, mesures) ne demande que numpy, scipy et trimesh.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

SCHEMA = "aurora.generation-par-pieces.v1"

# Emplacements locaux (installés le 28/11/2026 ; voir le carnet de l'épreuve pour les versions).
DOSSIER_EXTERNE = Path.home() / ".local/share/auroraia/external"
PYTHON_PIECES = Path.home() / ".local/share/auroraia/envs/pieces/bin/python"
DEPOT_PARTCRAFTER = "wgsxm/PartCrafter"
DEPOT_HOLOPART = "VAST-AI/HoloPart"

# PartCrafter : bornes et réglages de son script d'inférence (scripts/inference_partcrafter.py, commit 3d773bf) —
# MAX_NUM_PARTS=16, 1 024 jetons par pièce, 50 pas, guidage 7,0, marge 10 % autour du sujet (image_utils.py).
PARTCRAFTER_PIECES_MAX = 16
PARTCRAFTER_JETONS = 1024
PARTCRAFTER_PAS = 50
PARTCRAFTER_GUIDAGE = 7.0
PARTCRAFTER_MARGE_IMAGE = 0.1
# HoloPart : réglages de scripts/inference_holopart.py (commit 48dd632) — 20 480 points par pièce, échelle locale
# 0,7, 50 pas, guidage 3,5, bornes ±1,05, octree dense 8 puis hiérarchique 9 (grille 512³).
HOLOPART_POINTS = 20480
HOLOPART_ECHELLE_LOCALE = 0.7
HOLOPART_PAS = 50
HOLOPART_GUIDAGE = 3.5
HOLOPART_BORNES = 1.05
HOLOPART_POINTS_PAR_LOT = 50_000  # valeur native du VAE HoloPart

# Recalage : les 24 rotations du groupe du cube couvrent toute convention d'axes entre deux écrivains (définition) ;
# l'ICP s'arrête quand l'écart moyen bouge de moins d'un millionième de la taille (précision float32 des nuages).
RECALAGE_POINTS = 20000
RECALAGE_ITERATIONS = 60
RECALAGE_TOLERANCE = 1e-6
# Échantillonnage des mesures de surface : 100 000 points donnent l'écart moyen à mieux que 0,3 % relatif
# (écart-type d'une moyenne ∝ 1/√n) ; 2 000 points par pièce suffisent à une fraction de pénétration à ±1 %.
MESURE_POINTS = 100000
PENETRATION_POINTS = 2000


def _rapport(ok: bool, mesures: dict, motif: str) -> dict:
    return {"schema": SCHEMA, "ok": bool(ok), "mesures": mesures, "motif": motif}


# ─────────────────────────────── géométrie (sans carte) ───────────────────────────────

def rotations_du_cube() -> np.ndarray:
    """Les 24 matrices de rotation qui envoient les axes sur les axes (déterminant +1)."""
    import itertools
    sorties = []
    for perm in itertools.permutations(range(3)):
        for signes in itertools.product((1, -1), repeat=3):
            m = np.zeros((3, 3))
            for i, (j, s) in enumerate(zip(perm, signes)):
                m[i, j] = s
            if np.linalg.det(m) > 0:
                sorties.append(m)
    return np.array(sorties)


def _boite(points: np.ndarray) -> tuple[np.ndarray, float]:
    bas, haut = points.min(0), points.max(0)
    return (bas + haut) / 2, float(np.linalg.norm(haut - bas))


def _umeyama(a: np.ndarray, b: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    """Similitude (s, R, t) qui minimise |s R a + t - b|² (Umeyama 1991)."""
    ma, mb = a.mean(0), b.mean(0)
    da, db = a - ma, b - mb
    cov = db.T @ da / len(a)
    u, d, vt = np.linalg.svd(cov)
    corr = np.eye(3)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        corr[2, 2] = -1
    r = u @ corr @ vt
    var_a = (da ** 2).sum() / len(a)
    s = float(np.trace(np.diag(d) @ corr) / max(var_a, 1e-30))
    return s, r, mb - s * r @ ma


def _appliquer(matrice: np.ndarray, points: np.ndarray) -> np.ndarray:
    return points @ matrice[:3, :3].T + matrice[:3, 3]


def recaler(mobile: np.ndarray, fixe: np.ndarray, *, iterations: int = RECALAGE_ITERATIONS,
            rotations: np.ndarray | None = None) -> dict:
    """Pose le nuage `mobile` sur le nuage `fixe` par une similitude.

    Entrées : deux nuages (n, 3). Sortie : rapport dont `mesures.matrice` (4×4, mobile → fixe), `mesures.ecart`
    (écart moyen symétrique final, en fraction de la diagonale de `fixe`) et `mesures.rotation_initiale`.
    Les correspondances sont prises dans les deux sens à chaque itération : une pièce manquante d'un côté ne fait
    pas rétrécir l'autre (l'ICP à sens unique dégénère vers un point quand le recouvrement est partiel).
    """
    from scipy.spatial import cKDTree
    mobile = np.asarray(mobile, float)
    fixe = np.asarray(fixe, float)
    if len(mobile) < 4 or len(fixe) < 4:
        return _rapport(False, {}, "nuage vide ou dégénéré : rien à recaler")
    cm, dm = _boite(mobile)
    cf, df = _boite(fixe)
    if dm <= 0 or df <= 0:
        return _rapport(False, {}, "nuage de taille nulle")
    arbre_f = cKDTree(fixe)
    rotations = rotations_du_cube() if rotations is None else rotations
    meilleur = None
    for k, r0 in enumerate(rotations):
        m = np.eye(4)
        m[:3, :3] = r0 * (df / dm)
        m[:3, 3] = cf - (r0 * (df / dm)) @ cm
        precedent = math.inf
        for _ in range(iterations):
            p = _appliquer(m, mobile)
            d1, i1 = arbre_f.query(p)
            d2, i2 = cKDTree(p).query(fixe)
            ecart = (d1.mean() + d2.mean()) / 2 / df
            if abs(precedent - ecart) < RECALAGE_TOLERANCE:
                break
            precedent = ecart
            a = np.vstack([mobile, mobile[i2]])
            b = np.vstack([fixe[i1], fixe])
            s, r, t = _umeyama(a, b)
            m = np.eye(4)
            m[:3, :3] = s * r
            m[:3, 3] = t
        p = _appliquer(m, mobile)
        ecart = (arbre_f.query(p)[0].mean() + cKDTree(p).query(fixe)[0].mean()) / 2 / df
        if meilleur is None or ecart < meilleur[0]:
            meilleur = (float(ecart), m, k)
    return _rapport(True, {"matrice": meilleur[1].tolist(), "ecart": meilleur[0],
                           "rotation_initiale": int(meilleur[2])}, "recalé")


def ecart_surfaces(a: np.ndarray, b: np.ndarray, taille: float) -> dict:
    """Écart entre deux nuages dans les deux sens, en fraction de `taille` (moyenne, médiane, 95e centile)."""
    from scipy.spatial import cKDTree
    dab = cKDTree(b).query(a)[0] / taille
    dba = cKDTree(a).query(b)[0] / taille
    q = lambda d: {"moyen": float(d.mean()), "median": float(np.median(d)), "p95": float(np.percentile(d, 95))}
    return {"a_vers_b": q(dab), "b_vers_a": q(dba)}


def etiqueter_faces(sommets: np.ndarray, faces: np.ndarray, pieces: Sequence[np.ndarray],
                    adjacence: np.ndarray | None = None, aires: np.ndarray | None = None) -> dict:
    """Donne à chaque face la pièce la plus proche (déjà recalée dans le repère du maillage).

    Entrées : `sommets` (v, 3), `faces` (f, 3), `pieces` liste de nuages (n_i, 3) ; `adjacence` (paires de faces
    voisines, optionnelle) et `aires` (f,) servent aux mesures de netteté. Sortie : rapport dont
    `mesures.etiquettes` (f,) entiers, `mesures.marge` (f,) = d1/d2 (0 : sans ambiguïté, 1 : à égale distance de
    deux pièces) et la netteté : quantiles de la marge, part des paires voisines d'étiquettes différentes, et par
    pièce le nombre de composantes et la part d'aire de la plus grande.
    """
    from scipy.spatial import cKDTree
    pieces = [np.asarray(p, float) for p in pieces if p is not None and len(p)]
    if not pieces:
        return _rapport(False, {}, "aucune pièce à reporter")
    if len(faces) == 0:
        return _rapport(False, {}, "maillage sans face")
    triangles = np.asarray(sommets, float)[np.asarray(faces)]
    centres = triangles.mean(axis=1)
    distances = np.zeros((len(faces), len(pieces)))
    # Quadrature triangulaire à trois points, exacte pour un polynôme de degré deux.
    # On évalue un point à la fois pour borner la mémoire des requêtes KD-tree.
    arbres = [cKDTree(p) for p in pieces]
    for coin in range(3):
        points = (centres + triangles[:, coin]) * 0.5
        for i, arbre in enumerate(arbres):
            distances[:, i] += arbre.query(points)[0] / 3
    ordre = np.argsort(distances, 1)
    etiquettes = ordre[:, 0]
    d1 = distances[np.arange(len(centres)), ordre[:, 0]]
    if len(pieces) > 1:
        d2 = distances[np.arange(len(centres)), ordre[:, 1]]
        marge = d1 / np.maximum(d2, 1e-30)
    else:
        marge = np.zeros(len(centres))
    etiquettes_proches = etiquettes
    if adjacence is not None and len(adjacence):
        etiquettes = _corriger_ilots(etiquettes, distances, centres, adjacence)
    aires = np.ones(len(faces)) if aires is None else np.asarray(aires, float)
    mesures: dict[str, Any] = {
        "etiquettes": etiquettes,
        "marge": marge,
        "faces_reattribuees": int(np.count_nonzero(etiquettes != etiquettes_proches)),
        "marge_quantiles": {str(q): float(np.percentile(marge, q)) for q in (50, 90, 99)},
        "aire_par_piece": {int(i): float(aires[etiquettes == i].sum() / aires.sum()) for i in range(len(pieces))},
    }
    if adjacence is not None and len(adjacence):
        adj = np.asarray(adjacence)
        diff = etiquettes[adj[:, 0]] != etiquettes[adj[:, 1]]
        mesures["paires_frontiere"] = float(diff.mean())
        mesures["composantes"] = _composantes_par_etiquette(etiquettes, adj, aires, len(pieces))
    return _rapport(True, mesures, f"{len(faces)} faces réparties sur {len(pieces)} pièces")


def _corriger_ilots(etiquettes, distances, centres, adjacence):
    """Réattribue une face isolée seulement si son voisinage est unanime et proche."""
    gauche, droite = np.asarray(adjacence).T
    source = np.concatenate([gauche, droite])
    cible = np.concatenate([droite, gauche])
    n = len(etiquettes)
    minimum = np.full(n, distances.shape[1], dtype=int)
    maximum = np.full(n, -1, dtype=int)
    np.minimum.at(minimum, source, etiquettes[cible])
    np.maximum.at(maximum, source, etiquettes[cible])
    petits = np.flatnonzero((minimum == maximum) & (maximum != etiquettes)
                            & (np.bincount(source, minlength=n) >= 2))
    pas = np.full(n, np.inf)
    np.minimum.at(pas, source, np.linalg.norm(centres[source] - centres[cible], axis=1))
    ecart = distances[petits, maximum[petits]] - distances[petits, etiquettes[petits]]
    petits = petits[ecart <= pas[petits]]
    candidats = np.zeros(n, dtype=bool)
    candidats[petits] = True
    # Deux candidats adjacents pourraient permuter leurs étiquettes simultanément.
    conflits = source[candidats[source] & candidats[cible]]
    candidats[conflits] = False
    resultat = etiquettes.copy()
    resultat[candidats] = maximum[candidats]
    return resultat


def _composantes_par_etiquette(etiquettes: np.ndarray, adj: np.ndarray, aires: np.ndarray, n: int) -> dict:
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    meme = adj[etiquettes[adj[:, 0]] == etiquettes[adj[:, 1]]]
    f = len(etiquettes)
    g = coo_matrix((np.ones(len(meme)), (meme[:, 0], meme[:, 1])), shape=(f, f))
    _, comp = connected_components(g, directed=False)
    sortie = {}
    for i in range(n):
        masque = etiquettes == i
        if not masque.any():
            sortie[i] = {"composantes": 0, "part_plus_grande": 0.0}
            continue
        ids, inv = np.unique(comp[masque], return_inverse=True)
        aire_c = np.bincount(inv, weights=aires[masque])
        sortie[i] = {"composantes": int(len(ids)), "part_plus_grande": float(aire_c.max() / aire_c.sum())}
    return sortie


def _topologie_soudee(maillage):
    from juge_3d.maillage import Maillage, souder

    faces = maillage.faces
    return souder(Maillage(maillage.vertices, faces, np.zeros(len(faces), dtype=int),
                          origine=np.arange(len(faces))))


def _adjacence_geometrique(maillage):
    import trimesh

    topologie = _topologie_soudee(maillage)
    return topologie.origine[trimesh.graph.face_adjacency(faces=topologie.faces)]


def mesurer_piece(maillage) -> dict:
    """Santé d'une pièce trimesh : faces, composantes, arêtes de bord, arêtes non variétés, volume.

    `fermee` suit la définition d'une surface fermée : aucune arête de bord (chaque arête bordée par au moins deux
    faces). Les arêtes partagées par plus de deux faces (deux morceaux qui se touchent par une arête, fréquent en
    sortie de cubes marchants) sont comptées à part (`variete`), elles n'ouvrent pas la surface."""
    import trimesh
    topologie = _topologie_soudee(maillage)
    m = trimesh.Trimesh(topologie.sommets, topologie.faces, process=False)
    if len(m.faces) == 0:
        return {"faces": 0, "fermee": False, "motif": "pièce vide"}
    aretes = m.edges_sorted
    _, compte = np.unique(aretes, axis=0, return_counts=True)
    composantes = trimesh.graph.connected_components(m.face_adjacency, nodes=np.arange(len(m.faces)))
    aires = m.area_faces
    aire_totale = float(aires.sum())
    part_principale = max(float(aires[c].sum()) for c in composantes) / aire_totale if aire_totale > 0 else None
    fermee = bool((compte == 1).sum() == 0)
    return {
        "faces": int(len(m.faces)),
        "fermee": fermee,
        "variete": bool((compte > 2).sum() == 0),
        "composantes": int(len(composantes)),
        "part_aire_composante_principale": part_principale,
        "aretes_bord": int((compte == 1).sum()),
        "aretes_non_varietes": int((compte > 2).sum()),
        "volume": float(abs(m.volume)) if fermee else None,
        "diagonale": float(np.linalg.norm(m.extents)),
    }


def _nuage_oriente(maillage, n: int, graine: int) -> tuple[np.ndarray, np.ndarray]:
    """Sommets + n points tirés sur la surface, avec la normale de leur face (sommets : normale de sommet)."""
    import trimesh
    pts, fi = trimesh.sample.sample_surface(maillage, n, seed=graine)
    return (np.vstack([maillage.vertices, pts]),
            np.vstack([maillage.vertex_normals, maillage.face_normals[fi]]))


def penetrations(pieces: Sequence, taille: float, n: int = PENETRATION_POINTS, graine: int = 0) -> dict:
    """Pour chaque paire (i, j) de pièces fermées : part des points de la surface de i qui sont DANS j, et la
    profondeur du 95e centile de ces points (fraction de `taille`).

    Côté intérieur/extérieur par la normale du point le plus proche de j (test de pseudo-normale, Bærentzen et
    Aanæs 2005 : exact pour une surface fermée quand le plus proche est sur une face ; approché ici par un nuage
    dense de j, erreur bornée par son espacement). Mémoire bornée par le nuage, contrairement au lancer de rayons
    de `trimesh.contains` qui a été tué à 10 Go sur des pièces de 600 000 faces. Une pièce ouverte n'a pas
    d'intérieur : la paire est dite non mesurable, jamais comptée à zéro."""
    import trimesh
    from scipy.spatial import cKDTree
    sortie = {}
    echantillons, arbres = [], []
    for k, p in enumerate(pieces):
        if len(p.faces):
            echantillons.append(trimesh.sample.sample_surface(p, n, seed=graine + k)[0])
            pts, nor = _nuage_oriente(p, MESURE_POINTS, graine + 100 + k)
            arbres.append((cKDTree(pts), pts, nor))
        else:
            echantillons.append(np.zeros((0, 3)))
            arbres.append(None)
    fermees = [mesurer_piece(p)["fermee"] if len(p.faces) else False for p in pieces]
    for i in range(len(pieces)):
        for j in range(len(pieces)):
            if i == j or not len(echantillons[i]):
                continue
            cle = f"{i}->{j}"
            if not fermees[j] or arbres[j] is None:
                sortie[cle] = {"mesurable": False}
                continue
            arbre, pts, nor = arbres[j]
            d, k = arbre.query(echantillons[i])
            cote = ((echantillons[i] - pts[k]) * nor[k]).sum(1)
            dedans = cote < 0
            prof = float(np.percentile(d[dedans], 95) / taille) if dedans.any() else 0.0
            sortie[cle] = {"mesurable": True, "part_dedans": float(dedans.mean()), "profondeur_p95": prof}
    return sortie


def charger_maillage(chemin: str | Path):
    """Un fichier → un trimesh unique (transformations de la scène appliquées)."""
    import trimesh
    return trimesh.load(str(chemin), force="mesh", process=False)


def charger_pieces(chemins: Sequence[str | Path]) -> list:
    return [charger_maillage(c) for c in chemins]


def reporter_couleurs(cible, source, image=None) -> dict:
    """Couleur de sommet de `cible` lue sur `source` au point le plus proche (texture par UV barycentriques si la
    source en porte une, sinon couleurs de sommets). Rend le rapport avec `mesures.couleurs` (v, 4) uint8 et la
    distance de lecture (95e centile, fraction de la diagonale) : une lecture lointaine est une couleur inventée."""
    import trimesh
    from scipy.spatial import cKDTree
    # Point le plus proche cherché dans un nuage dense de la source (sommets + points tirés avec leur face) :
    # mémoire bornée sur un maillage de 600 000 faces, puis projection sur le plan de la face trouvée.
    nuage, fi = trimesh.sample.sample_surface(source, MESURE_POINTS, seed=0)
    nuage = np.vstack([source.vertices, nuage])
    faces_sommets = np.zeros(len(source.vertices), int)
    faces_sommets[source.faces[:, 0]] = np.arange(len(source.faces))
    faces_sommets[source.faces[:, 1]] = np.arange(len(source.faces))
    faces_sommets[source.faces[:, 2]] = np.arange(len(source.faces))
    face_du_point = np.concatenate([faces_sommets, fi])
    dist, k = cKDTree(nuage).query(cible.vertices)
    tri = face_du_point[k]
    n = source.face_normals[tri]
    v0 = source.vertices[source.faces[tri, 0]]
    pts = cible.vertices - ((cible.vertices - v0) * n).sum(1)[:, None] * n
    taille = float(np.linalg.norm(source.extents))
    vis = source.visual
    uv = getattr(vis, "uv", None)
    mat = getattr(vis, "material", None)
    img = image
    if img is None and mat is not None:
        img = getattr(mat, "baseColorTexture", None) or getattr(mat, "image", None)
    if uv is not None and img is not None:
        bary = np.clip(trimesh.triangles.points_to_barycentric(source.triangles[tri], pts), 0, None)
        bary /= np.maximum(bary.sum(1, keepdims=True), 1e-12)
        uvp = (uv[source.faces[tri]] * bary[:, :, None]).sum(1)
        tab = np.asarray(img.convert("RGBA"))
        h, w = tab.shape[:2]
        x = np.clip((uvp[:, 0] % 1.0) * (w - 1), 0, w - 1).astype(int)
        y = np.clip((1 - uvp[:, 1] % 1.0) * (h - 1), 0, h - 1).astype(int)
        couleurs = tab[y, x]
        voie = "texture"
    elif getattr(vis, "kind", None) == "vertex":  # trimesh prête un gris par défaut : il ne compte pas
        couleurs = np.asarray(vis.vertex_colors)[source.faces[tri, 0]]
        voie = "sommets"
    else:
        return _rapport(False, {}, "la source ne porte ni texture ni couleur de sommet")
    return _rapport(True, {"couleurs": couleurs.astype(np.uint8), "voie": voie,
                           "distance_p95": float(np.percentile(dist, 95) / taille)}, f"couleurs lues ({voie})")


def couleur_de_piece(i: int) -> list[float]:
    """Teinte i × nombre d'or (mod 1) : des teintes aussi espacées que possible quel que soit le nombre de pièces
    (suite de Weyl), saturation et clarté moyennes pour rester lisibles sous la lumière de f3d."""
    import colorsys
    return [*colorsys.hsv_to_rgb((i * 0.6180339887) % 1.0, 0.75, 0.9), 1.0]


def ecrire_scene_coloree(pieces: Sequence, chemin: str | Path) -> str:
    """Une primitive par pièce, chacune son matériau de couleur unie (contrôle visuel de la séparation)."""
    import trimesh
    scene = trimesh.Scene()
    for i, p in enumerate(pieces):
        nue = trimesh.Trimesh(p.vertices, p.faces, process=False)
        nue.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
            baseColorFactor=couleur_de_piece(i), metallicFactor=0.0, roughnessFactor=0.8))
        scene.add_geometry(nue, geom_name=f"piece_{i:02d}", node_name=f"piece_{i:02d}")
    Path(chemin).parent.mkdir(parents=True, exist_ok=True)
    scene.export(str(chemin))
    return str(chemin)


def reporter_pieces_sur_maillage(chemin_fin: str | Path, chemins_pieces: Sequence[str | Path],
                                 dossier: str | Path, *, graine: int = 0) -> dict:
    """Voie B, première moitié : recale la réunion des pièces (PartCrafter) sur le maillage fin (TRELLIS.2),
    mesure l'écart entre surfaces, étiquette chaque face fine par la pièce la plus proche et écrit
    `etiquettes.npy`, `entree_holopart.glb` (une géométrie par pièce) et `fin_etiquete.glb` (couleur par pièce)."""
    import trimesh
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    fin = charger_maillage(chemin_fin)
    pieces = [p for p in charger_pieces(chemins_pieces) if len(p.faces)]
    if not pieces or len(fin.faces) == 0:
        return _rapport(False, {}, "maillage fin ou pièces vides")
    union = trimesh.util.concatenate(pieces)
    pf, _ = trimesh.sample.sample_surface(fin, RECALAGE_POINTS, seed=graine)
    pu, _ = trimesh.sample.sample_surface(union, RECALAGE_POINTS, seed=graine + 1)
    debut = time.time()
    rec = recaler(pu, pf)
    if not rec["ok"]:
        return rec
    m = np.array(rec["mesures"]["matrice"])
    for p in pieces:
        p.apply_transform(m)
    union = trimesh.util.concatenate(pieces)
    taille = float(np.linalg.norm(fin.extents))
    af, _ = trimesh.sample.sample_surface(fin, MESURE_POINTS, seed=graine + 2)
    au, _ = trimesh.sample.sample_surface(union, MESURE_POINTS, seed=graine + 3)
    ecart = ecart_surfaces(af, au, taille)
    nuages = [trimesh.sample.sample_surface(p, max(2000, int(MESURE_POINTS * p.area / union.area)),
                                            seed=graine + 4 + i)[0] for i, p in enumerate(pieces)]
    et = etiqueter_faces(fin.vertices, fin.faces, nuages, _adjacence_geometrique(fin), fin.area_faces)
    if not et["ok"]:
        return et
    etiquettes = et["mesures"].pop("etiquettes")
    marge = et["mesures"].pop("marge")
    np.save(dossier / "etiquettes.npy", etiquettes)
    np.save(dossier / "marge.npy", marge.astype(np.float32))
    holo = preparer_entree_holopart(fin, etiquettes, dossier / "entree_holopart.glb")
    nue = trimesh.Trimesh(fin.vertices, fin.faces, process=False)
    patchs = [nue.submesh([np.flatnonzero(etiquettes == e)], append=True) for e in np.unique(etiquettes)]
    ecrire_scene_coloree(patchs, dossier / "fin_etiquete.glb")
    ecrire_scene_coloree(pieces, dossier / "pieces_recalees.glb")
    mesures = {"recalage": rec["mesures"], "ecart_fin_vs_pieces": ecart, "taille": taille,
               "faces_fin": int(len(fin.faces)), "faces_pieces": int(len(union.faces)),
               "etiquetage": et["mesures"], "holopart": holo["mesures"], "duree_s": time.time() - debut}
    return _rapport(holo["ok"], mesures, et["motif"])


# ─────────────────────────────── lancement des moteurs ───────────────────────────────

def _lancer_moteur(arguments: list[str], dossier: Path, *, python: str | Path = PYTHON_PIECES,
                   prefixe: Sequence[str] = (), delai: float | None = None,
                   executer: Callable[..., Any] = subprocess.run) -> dict:
    """Lance le moteur dans son environnement et lit son rapport JSON (`dossier/rapport_moteur.json`)."""
    dossier.mkdir(parents=True, exist_ok=True)
    rapport_fichier = dossier / "rapport_moteur.json"
    if rapport_fichier.exists():
        rapport_fichier.unlink()
    if not Path(python).exists():
        return _rapport(False, {}, f"environnement des pièces absent : {python}")
    commande = [*prefixe, str(python), "-u", str(Path(__file__).resolve()), "moteur", *arguments,
                "--sortie", str(dossier)]
    env = dict(os.environ, HF_HUB_OFFLINE="1", PYTHONNOUSERSITE="1")
    debut = time.time()
    with open(dossier / "moteur.log", "w") as journal:
        try:
            fini = executer(commande, stdout=journal, stderr=subprocess.STDOUT, env=env, timeout=delai)
        except subprocess.TimeoutExpired:
            return _rapport(False, {"duree_s": time.time() - debut}, f"moteur hors délai ({delai} s)")
    duree = time.time() - debut
    code = getattr(fini, "returncode", 1)
    if not rapport_fichier.exists():
        return _rapport(False, {"duree_s": duree, "code": code},
                        f"le moteur n'a rendu aucun rapport (code {code}) : voir {dossier / 'moteur.log'}")
    rapport = json.loads(rapport_fichier.read_text())
    rapport.setdefault("mesures", {})["duree_totale_s"] = duree
    if code != 0 and rapport.get("ok"):
        rapport["ok"] = False
        rapport["motif"] = f"code de sortie {code} malgré un rapport positif"
    return rapport


def generer_pieces(image: str | Path, dossier: str | Path, nombres: Sequence[int], *, graine: int = 0,
                   python: str | Path = PYTHON_PIECES, prefixe: Sequence[str] = (), delai: float | None = None,
                   executer: Callable[..., Any] = subprocess.run) -> dict:
    """PartCrafter sur une image détourée (RGBA) pour chaque nombre de pièces demandé.

    Sortie : rapport ; `mesures.essais[n]` = {fichiers des pièces, pièces vides, durée, mémoire de carte au pic}.
    Chaque pièce est écrite `dossier/n{N}/piece_XX.glb` ; une pièce que le moteur n'a pas pu décoder n'a PAS de
    fichier et figure dans `pieces_vides` (le rapport est alors négatif)."""
    nombres = [int(n) for n in nombres]
    hors = [n for n in nombres if not 1 <= n <= PARTCRAFTER_PIECES_MAX]
    if hors:
        return _rapport(False, {}, f"nombre de pièces hors de [1, {PARTCRAFTER_PIECES_MAX}] : {hors}")
    return _lancer_moteur(["partcrafter", "--image", str(image), "--pieces", *map(str, nombres),
                           "--graine", str(graine)], Path(dossier), python=python, prefixe=prefixe,
                          delai=delai, executer=executer)


def preparer_entree_holopart(maillage, etiquettes: np.ndarray, chemin: str | Path) -> dict:
    """Écrit la scène attendue par HoloPart : une géométrie par étiquette (README de HoloPart, étape 1)."""
    import trimesh
    etiquettes = np.asarray(etiquettes)
    if len(etiquettes) != len(maillage.faces):
        return _rapport(False, {}, "une étiquette par face est attendue")
    nue = trimesh.Trimesh(maillage.vertices, maillage.faces, process=False)
    scene = trimesh.Scene()
    noms = []
    for e in np.unique(etiquettes):
        sous = nue.submesh([np.flatnonzero(etiquettes == e)], append=True)
        nom = f"piece_{int(e):02d}"
        scene.add_geometry(sous, geom_name=nom, node_name=nom)
        noms.append(nom)
    Path(chemin).parent.mkdir(parents=True, exist_ok=True)
    scene.export(str(chemin))
    return _rapport(True, {"pieces": noms, "chemin": str(chemin)}, f"{len(noms)} pièces écrites")


def completer_pieces(scene: str | Path, dossier: str | Path, *, graine: int = 42,
                     python: str | Path = PYTHON_PIECES, prefixe: Sequence[str] = (), delai: float | None = None,
                     executer: Callable[..., Any] = subprocess.run) -> dict:
    """HoloPart : chaque géométrie de `scene` complétée en volume fermé, écrite `dossier/complete_XX.glb`."""
    dossier = Path(dossier).resolve()
    scene = Path(scene).resolve()
    rapport = _lancer_moteur(["holopart", "--scene", str(scene), "--graine", str(graine)], dossier,
                            python=python, prefixe=prefixe, delai=delai, executer=executer)
    if rapport["ok"]:
        verification = verifier_completion(scene, dossier, rapport)
        rapport["mesures"]["verification"] = verification
        if not verification["ok"]:
            rapport.update(ok=False, motif=verification["motif"])
    return rapport


def _patchs_par_nom(chemin: str | Path) -> dict:
    """Lit chaque patch dans le repère mondial, avec l'identité de sa géométrie."""
    import trimesh

    scene = trimesh.load(chemin, force="scene", process=False)
    patchs = {}
    for noeud in scene.graph.nodes_geometry:
        matrice, nom = scene.graph[noeud]
        if nom in patchs:
            raise ValueError(f"la géométrie {nom} est instanciée plusieurs fois")
        patch = scene.geometry[nom].copy()
        patch.apply_transform(matrice)
        patchs[nom] = patch
    return patchs


def _mesurer_fichiers(chemins: Sequence[str | Path], reference: str | None,
                      source_patchs: str | None) -> dict:
    """Les noms de sortie HoloPart établissent la correspondance, même après permutation."""
    patchs = None
    noms = []
    if source_patchs:
        try:
            attendus = _patchs_par_nom(source_patchs)
        except ValueError as erreur:
            return _rapport(False, {}, str(erreur))
        noms = [Path(chemin).stem.removeprefix("complete_") for chemin in chemins]
        if len(set(noms)) != len(noms) or set(noms) != attendus.keys():
            return _rapport(False, {"pieces_recues": noms, "patchs_attendus": sorted(attendus)},
                            "les noms des pièces et des patchs ne correspondent pas")
        patchs = [attendus[nom] for nom in noms]
    ref = charger_maillage(reference) if reference else None
    rapport = mesurer_pieces(charger_pieces(chemins), ref, patchs)
    if noms:
        rapport["mesures"]["noms_pieces"] = noms
    return rapport


def verifier_completion(scene: str | Path, dossier: str | Path, rapport_moteur: dict) -> dict:
    """Contrôle les fichiers annoncés avant de reconnaître une complétion."""
    dossier = Path(dossier).resolve()
    fichiers = (rapport_moteur.get("mesures") or {}).get("fichiers")
    if not rapport_moteur.get("ok") or not isinstance(fichiers, list) or not fichiers:
        return _rapport(False, {}, rapport_moteur.get("motif") or "aucun fichier annoncé")
    chemins = []
    for fichier in fichiers:
        if not isinstance(fichier, str):
            return _rapport(False, {}, "nom de fichier invalide dans le rapport du moteur")
        chemin = Path(fichier).resolve()
        if chemin.parent != dossier or chemin.suffix.lower() != ".glb" or not chemin.is_file():
            return _rapport(False, {}, f"pièce annoncée absente ou hors du dossier : {fichier}")
        chemins.append(chemin)
    try:
        verification = _mesurer_fichiers(chemins, None, str(scene))
    except (OSError, ValueError, TypeError) as erreur:
        return _rapport(False, {}, f"complétion illisible : {erreur}")
    mesures = verification["mesures"]
    mesures["fichiers_verifies"] = [str(chemin) for chemin in chemins]
    aretes_invalides = {nom: piece["aretes_non_varietes"]
                        for nom, piece in zip(mesures.get("noms_pieces", ()), mesures.get("pieces", ()))
                        if piece.get("aretes_non_varietes", 0) > 0}
    if aretes_invalides:
        mesures["pieces_a_aretes_non_varietes"] = aretes_invalides
        motif = "arêtes non variétés dans : " + ", ".join(aretes_invalides)
        if not verification["ok"]:
            motif = f'{verification["motif"]} ; {motif}'
        verification.update(ok=False, motif=motif)
    return verification


def mesurer_pieces(pieces: Sequence, reference=None, patchs: Sequence | None = None) -> dict:
    """Mesure un jeu de pièces : santé de chacune, pénétrations, et — si `patchs` (la partie d'origine de chaque
    pièce) est donné — la fidélité de la partie visible (écart du patch à la pièce complétée)."""
    import trimesh
    if not pieces:
        return _rapport(False, {}, "aucune pièce")
    if patchs is not None and len(patchs) != len(pieces):
        return _rapport(False, {"pieces_recues": len(pieces), "patchs_attendus": len(patchs)},
                        "chaque patch doit avoir une pièce complétée")
    union = trimesh.util.concatenate(list(pieces))
    taille = float(np.linalg.norm((reference if reference is not None else union).extents))
    mesures: dict[str, Any] = {"pieces": [mesurer_piece(p) for p in pieces], "taille": taille}
    mesures["penetrations"] = penetrations(pieces, taille)
    if patchs is not None:
        fid = []
        for p, patch in zip(pieces, patchs):
            if len(p.faces) == 0 or len(patch.faces) == 0:
                fid.append(None)
                continue
            from scipy.spatial import cKDTree
            a, _ = trimesh.sample.sample_surface(patch, PENETRATION_POINTS * 5, seed=1)
            d = cKDTree(_nuage_oriente(p, MESURE_POINTS, 2)[0]).query(a)[0]
            fid.append({"median": float(np.median(d) / taille), "p95": float(np.percentile(d, 95) / taille)})
        mesures["fidelite_visible"] = fid
    fermees = sum(1 for m in mesures["pieces"] if m.get("fermee"))
    ok = fermees == len(pieces)
    return _rapport(ok, mesures, f"{fermees}/{len(pieces)} pièces fermées")


# ─────────────────────────────── côté moteur (environnement à part) ───────────────────────────────

def _bouchons_torch() -> None:
    """Remplace par du torch pur les deux extensions compilées que les moteurs importent sans en avoir besoin
    pour l'inférence : `torch_cluster` (fps, nearest — réécrits ici, même contrat) et `diso` (décodeur flash de
    HoloPart, non utilisé : le décodage passe par la grille hiérarchique)."""
    import types
    import torch

    def fps(src, batch=None, ratio=0.5, random_start=True, batch_size=None):
        if batch is None:
            batch = torch.zeros(len(src), dtype=torch.long, device=src.device)
        lots = int(batch.max()) + 1
        comptes = torch.bincount(batch, minlength=lots)
        if not bool((comptes == comptes[0]).all()):
            raise ValueError("fps : lots de tailles inégales non pris en charge")
        n = int(comptes[0])
        k = int(math.ceil(ratio * n))
        pts = src.reshape(lots, n, -1)[..., :3].float()
        idx = torch.empty(lots, k, dtype=torch.long, device=src.device)
        dist = torch.full((lots, n), float("inf"), device=src.device)
        loin = (torch.randint(0, n, (lots,), device=src.device) if random_start
                else torch.zeros(lots, dtype=torch.long, device=src.device))
        rang = torch.arange(lots, device=src.device)
        for i in range(k):
            idx[:, i] = loin
            c = pts[rang, loin][:, None]
            dist = torch.minimum(dist, ((pts - c) ** 2).sum(-1))
            loin = dist.argmax(1)
        return (idx + (rang * n)[:, None]).reshape(-1)

    def nearest(x, y, batch_x=None, batch_y=None):
        sortie = torch.empty(len(x), dtype=torch.long, device=x.device)
        pas = 8192
        for i in range(0, len(x), pas):
            sortie[i:i + pas] = torch.cdist(x[i:i + pas].float(), y.float()).argmin(1)
        return sortie

    tc = types.ModuleType("torch_cluster")
    tc.fps, tc.nearest = fps, nearest
    sys.modules.setdefault("torch_cluster", tc)
    try:
        import diso  # noqa: F401
    except ImportError:
        d = types.ModuleType("diso")

        class DiffDMC:  # noqa: D401
            def __init__(self, *a, **k):
                raise RuntimeError("diso absent : le décodeur flash de HoloPart n'est pas disponible")
        d.DiffDMC = DiffDMC
        sys.modules["diso"] = d


def _poids(depot: str) -> str:
    from huggingface_hub import snapshot_download
    return snapshot_download(repo_id=depot, local_files_only=True)


def preparer_image(chemin: str | Path, marge: float = PARTCRAFTER_MARGE_IMAGE):
    """Même préparation que PartCrafter (image_utils.load_image, voie alpha) : fond blanc, cadrage sur le sujet,
    carré avec `marge` de bord. Exige un canal alpha : un fond non détouré est une panne dite, pas une devinette."""
    from PIL import Image
    im = Image.open(chemin).convert("RGBA")
    tab = np.asarray(im).astype(np.float32) / 255.0
    alpha = tab[..., 3]
    if alpha.min() > 0.99:
        raise ValueError("image sans détourage (alpha plein) : donner la référence détourée")
    lignes, colonnes = np.where(alpha > 0)
    y0, y1, x0, x1 = lignes.min(), lignes.max() + 1, colonnes.min(), colonnes.max() + 1
    rgb = tab[..., :3] * alpha[..., None] + (1 - alpha[..., None])
    rgb = rgb[y0:y1, x0:x1]
    h, w = rgb.shape[:2]
    cote = int(max(h, w) * (1 + 2 * marge))
    toile = np.ones((cote, cote, 3), np.float32)
    oy, ox = (cote - h) // 2, (cote - w) // 2
    toile[oy:oy + h, ox:ox + w] = rgb
    return Image.fromarray((toile * 255).astype(np.uint8))


def _moteur_partcrafter(args) -> dict:
    import torch
    import trimesh
    sys.path.insert(0, str(DOSSIER_EXTERNE / "PartCrafter"))
    _bouchons_torch()
    from src.pipelines.pipeline_partcrafter import PartCrafterPipeline
    sortie = Path(args.sortie)
    image = preparer_image(args.image)
    image.save(sortie / "entree_preparee.png")
    debut = time.time()
    pipe = PartCrafterPipeline.from_pretrained(_poids(DEPOT_PARTCRAFTER)).to("cuda", torch.float16)
    chargement = time.time() - debut
    essais, pannes = {}, []
    for n in args.pieces:
        torch.cuda.reset_peak_memory_stats()
        debut = time.time()
        sorties = pipe(image=[image] * n, attention_kwargs={"num_parts": n}, num_tokens=PARTCRAFTER_JETONS,
                       generator=torch.Generator(device="cuda").manual_seed(args.graine),
                       num_inference_steps=PARTCRAFTER_PAS, guidance_scale=PARTCRAFTER_GUIDAGE,
                       use_flash_decoder=False).meshes
        torch.cuda.synchronize()
        duree = time.time() - debut
        dossier = sortie / f"n{n:02d}"
        dossier.mkdir(parents=True, exist_ok=True)
        fichiers, vides = [], []
        for i, m in enumerate(sorties):
            if m is None or len(m.faces) == 0:
                vides.append(i)
                continue
            chemin = dossier / f"piece_{i:02d}.glb"
            m.export(str(chemin))
            fichiers.append(str(chemin))
        if vides:
            pannes.append(f"n={n} : pièces {vides} non décodées")
        essais[str(n)] = {"fichiers": fichiers, "pieces_vides": vides, "duree_s": duree,
                          "carte_pic_alloue_mio": torch.cuda.max_memory_allocated() / 2 ** 20,
                          "carte_pic_reserve_mio": torch.cuda.max_memory_reserved() / 2 ** 20,
                          "faces": [int(len(m.faces)) if m is not None else 0 for m in sorties]}
        trimesh.Scene([m for m in sorties if m is not None]).export(str(dossier / "scene.glb"))
    return _rapport(not pannes, {"essais": essais, "chargement_s": chargement},
                    "; ".join(pannes) or f"{len(essais)} essais rendus")


def _moteur_holopart(args) -> dict:
    import torch
    import trimesh
    sys.path.insert(0, str(DOSSIER_EXTERNE / "HoloPart"))
    _bouchons_torch()
    from scipy.spatial import cKDTree
    from holopart.pipelines.pipeline_holopart import HoloPartPipeline
    from holopart.inference_utils import hierarchical_extract_geometry
    sortie = Path(args.sortie)
    patchs = _patchs_par_nom(args.scene)
    if not patchs:
        return _rapport(False, {}, "aucun patch à compléter")
    noms = list(patchs)
    # Préparation identique à scripts/inference_holopart.py (prepare_data).
    pc, wc, plc, centres, echelles, nuages = [], [], [], [], [], []
    for i, nom in enumerate(noms):
        m = patchs[nom]
        pts, fi = m.sample(HOLOPART_POINTS, return_index=True)
        nuages.append(np.concatenate([pts, np.full((len(pts), 1), i)], 1))
        cond = torch.cat([torch.FloatTensor(pts), torch.FloatTensor(m.face_normals[fi])], -1)
        loc = cond.clone()
        haut, bas = loc[:, :3].max(0)[0], loc[:, :3].min(0)[0]
        centre = (haut + bas) / 2
        loc[:, :3] -= centre
        ech = (loc[:, :3].abs().max() / (0.95 * HOLOPART_ECHELLE_LOCALE)).item()
        loc[:, :3] /= ech
        pc.append(cond), plc.append(loc), centres.append(centre.numpy()), echelles.append(ech)
    nuage = np.concatenate(nuages).astype(np.float32)
    entier = trimesh.util.concatenate(list(patchs.values()))
    wp, wfi = entier.sample(HOLOPART_POINTS, return_index=True)
    wp_t, wn_t = torch.FloatTensor(wp), torch.FloatTensor(entier.face_normals[wfi])
    # Les entrées sont des points 3D en coordonnées mondiales. Le plus proche
    # voisin exact peut être calculé sur CPU avant de charger les poids CUDA.
    indices = cKDTree(nuage[:, :3]).query(wp_t.numpy())[1]
    proche = torch.from_numpy(nuage[indices, 3])
    for i in range(len(noms)):
        wc.append(torch.cat([wp_t, wn_t, (proche == i).float()[:, None]], -1))
    debut = time.time()
    device = torch.device("cuda", torch.cuda.current_device())
    torch.cuda.reset_peak_memory_stats(device)
    pipe = HoloPartPipeline.from_pretrained(_poids(DEPOT_HOLOPART), torch_dtype=torch.float16)
    # Convertit aussi les buffers non persistants, comme le placement CUDA initial.
    pipe.to(dtype=torch.float16, silence_dtype_warnings=True)
    # Diffusers décharge le conditionneur avant le premier pas du DiT.
    # La sortie latente native remet ensuite tous les poids sur CPU.
    pipe.model_cpu_offload_seq = "part_encoder->transformer"
    pipe.enable_model_cpu_offload(device=device)
    chargement = time.time() - debut
    debut = time.time()
    latents = []
    for i in range(len(noms)):
        latents.append(pipe(part_surface=pc[i][None], whole_surface=wc[i][None],
                            part_local_surface=plc[i][None], num_inference_steps=HOLOPART_PAS,
                            guidance_scale=HOLOPART_GUIDAGE,
                            generator=torch.Generator(device=device).manual_seed(args.graine),
                            output_type="latent").samples.cpu())
    diffusion = time.time() - debut
    pipe.remove_all_hooks()
    # decode() n'appelle ni l'encodeur du VAE ni sa projection quant.
    vae = pipe.vae
    vae.decoder.to(device)
    vae.post_quant.to(device)
    vae.embedder.to(device)
    fichiers, vides = [], []
    b = HOLOPART_BORNES
    points_par_lot = HOLOPART_POINTS_PAR_LOT

    def evaluer_points(points):
        nonlocal points_par_lot
        while True:
            try:
                return vae.decode(lat, sampled_points=points, num_chunks=points_par_lot).sample
            except torch.cuda.OutOfMemoryError:
                if points_par_lot == 1:
                    raise
            # Sortir du gestionnaire libère la trace et ses tenseurs avant le nouvel essai.
            points_par_lot = max(1, points_par_lot // 2)
            torch.cuda.empty_cache()

    with torch.no_grad():
        for i, lat_cpu in enumerate(latents):
            lat = lat_cpu.to(device)
            ((v, f),) = hierarchical_extract_geometry(
                evaluer_points, device,
                bounds=(-b, -b, -b, b, b, b), dense_octree_depth=8,
                hierarchical_octree_depth=9,
            )
            del lat
            if v is None or f is None or len(f) == 0:
                vides.append(noms[i])
                continue
            m = trimesh.Trimesh(v.astype(np.float32), f)
            m.apply_scale(echelles[i])
            m.apply_translation(centres[i])
            chemin = sortie / f"complete_{noms[i]}.glb"
            m.export(str(chemin))
            fichiers.append(str(chemin))
    mesures = {"fichiers": fichiers, "pieces_vides": vides, "chargement_s": chargement,
               "diffusion_s": diffusion, "decodage_s": time.time() - debut - diffusion,
               "points_par_lot_decodage": points_par_lot,
               "carte_pic_alloue_mio": torch.cuda.max_memory_allocated(device) / 2 ** 20,
               "carte_pic_reserve_mio": torch.cuda.max_memory_reserved(device) / 2 ** 20}
    return _rapport(not vides, mesures, f"pièces non décodées : {vides}" if vides else f"{len(fichiers)} complétées")


def _json(x):
    if isinstance(x, dict):
        return {str(k): _json(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_json(v) for v in x]
    if isinstance(x, np.ndarray):
        return x.tolist()
    if isinstance(x, np.generic):
        return x.item()
    return x


def _principal(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sous = lecteur.add_subparsers(dest="commande", required=True)
    moteur = sous.add_parser("moteur", help="dans l'environnement des pièces : lancer un moteur")
    moteur.add_argument("nom", choices=["partcrafter", "holopart"])
    moteur.add_argument("--image")
    moteur.add_argument("--scene")
    moteur.add_argument("--pieces", type=int, nargs="+", default=[4])
    moteur.add_argument("--graine", type=int, default=0)
    moteur.add_argument("--sortie", required=True)
    rep = sous.add_parser("reporter", help="étiqueter un maillage fin par les pièces les plus proches")
    rep.add_argument("fin")
    rep.add_argument("pieces", nargs="+")
    rep.add_argument("--sortie", required=True)
    mes = sous.add_parser("mesurer", help="santé, pénétrations et fidélité visible d'un jeu de pièces")
    mes.add_argument("pieces", nargs="+")
    mes.add_argument("--patchs", default=None, help="scène des patchs, appariés par nom aux fichiers complete_<nom>.glb")
    mes.add_argument("--reference", default=None, help="maillage dont la diagonale sert de taille")
    mes.add_argument("--sortie", required=True)
    mes.add_argument("--coloree", default=None, help="GLB : une couleur par pièce")
    ver = sous.add_parser("verifier-completion", help="contrôler les pièces annoncées après une inférence HoloPart")
    ver.add_argument("--scene", required=True)
    ver.add_argument("--dossier", required=True)
    ver.add_argument("--sortie", required=True, help="rapport JSON indépendant de l'inférence")
    ver.add_argument("--apercus", type=Path, help="dossier des planches à quatre vues f3d")
    args = lecteur.parse_args(arguments)
    sortie = Path(args.sortie)
    if args.commande == "reporter":
        r = reporter_pieces_sur_maillage(args.fin, args.pieces, sortie)
        (sortie / "rapport_report.json").write_text(json.dumps(_json(r), ensure_ascii=False, indent=1))
        print(json.dumps(_json(r), ensure_ascii=False, indent=1))
        return 0 if r["ok"] else 1
    if args.commande == "mesurer":
        r = _mesurer_fichiers(args.pieces, args.reference, args.patchs)
        if args.coloree:
            ecrire_scene_coloree(charger_pieces(args.pieces), args.coloree)
        sortie.parent.mkdir(parents=True, exist_ok=True)
        sortie.write_text(json.dumps(_json(r), ensure_ascii=False, indent=1))
        print(json.dumps(_json(r), ensure_ascii=False, indent=1))
        return 0 if r["ok"] else 1
    if args.commande == "verifier-completion":
        try:
            moteur = json.loads((Path(args.dossier) / "rapport_moteur.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as erreur:
            moteur = _rapport(False, {}, f"rapport moteur illisible : {erreur}")
        if not isinstance(moteur, dict):
            moteur = _rapport(False, {}, "rapport moteur mal formé")
        r = verifier_completion(args.scene, args.dossier, moteur)
        if args.apercus:
            from banc_3d.lanceur import planche

            args.apercus.mkdir(parents=True, exist_ok=True)
            rendus = {Path(chemin).stem: planche(Path(chemin), args.apercus / f"{Path(chemin).stem}.png")
                      for chemin in r["mesures"].get("fichiers_verifies", [])}
            r["mesures"]["rendus_f3d"] = rendus
            if r["ok"] and (not rendus or not all(rendu["ok"] for rendu in rendus.values())):
                r.update(ok=False, motif="rendu f3d incomplet")
        sortie.parent.mkdir(parents=True, exist_ok=True)
        sortie.write_text(json.dumps(_json(r), ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(_json(r), ensure_ascii=False, indent=1))
        return 0 if r["ok"] else 1
    # Le dossier du module ne doit pas masquer les paquets des moteurs (noms génériques comme `src`).
    ici = str(Path(__file__).resolve().parent)
    sys.path[:] = [p for p in sys.path if p not in ("", ici)]
    sortie.mkdir(parents=True, exist_ok=True)
    try:
        rapport = _moteur_partcrafter(args) if args.nom == "partcrafter" else _moteur_holopart(args)
    except Exception as erreur:  # la panne se dit, avec sa cause
        import traceback
        traceback.print_exc()
        rapport = _rapport(False, {}, f"{type(erreur).__name__} : {erreur}")
    (sortie / "rapport_moteur.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1))
    return 0 if rapport["ok"] else 1


if __name__ == "__main__":
    sys.exit(_principal())
