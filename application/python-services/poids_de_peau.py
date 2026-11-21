"""Recalculer les poids de peau d'un GLB skinné par la distance le long de la SURFACE, pour le même squelette.

Le défaut corrigé (audit du 20/11/2026, étalonnage du 21/11/2026) : des poids calculés par distance EUCLIDIENNE à
l'os. Une main qui pend contre la hanche est captée par le bassin, une surface proche d'un os dans l'espace mais
loin de lui le long de la peau bouge avec lui, et la pose déchire le maillage (`juge_3d.rig` : étirement p99 de
83 à 169 sur les livraisons animées, contre 0,10 à 4,7 sur quatre rigs professionnels).

La loi, sans aucune connaissance d'un sujet ni d'un nom d'os :

1. **Os déformants et segments.** Un os est une articulation qui porte déjà un poids dans le fichier (le fichier
   dit lui-même quelles articulations déforment ; une extrémité d'export ou une racine posée au sol n'en portent
   pas). Son segment va de son centre, en pose de liaison (B = M·IBM⁻¹), au centre de chacun de ses enfants ; un
   os terminal se prolonge dans la direction de son parent jusqu'à la sortie de la surface (premier triangle
   rencontré), sans dépasser la longueur de son parent.
2. **Attache visible.** Chaque sommet (maillage soudé comme le soude le juge) a un os le plus proche dans
   l'espace. Ces étiquettes forment des morceaux le long de la surface ; un morceau n'est une ATTACHE de son os
   que s'il contient un point d'appui de cet os : le sommet le plus proche d'un point pris le long du segment.
   Ce sommet-là voit l'os sans traverser de surface (la boule qui les sépare ne contient aucun sommet). Un
   morceau étiqueté « cuisse » sur la paume qui la touche n'en contient aucun : il n'est pas une attache, et
   c'est la surface qui décidera. C'est l'épreuve de visibilité de Baran et Popović (2007), lue sur la topologie
   plutôt que par des rayons.
3. **Distance le long de la surface.** Pour chaque os, d_os(v) = min sur ses attaches a de |a − os| + g(a, v),
   où g est la distance géodésique sur le graphe des arêtes (Dijkstra multi-source, une source virtuelle par os).
   Sur une attache, d_os est la distance euclidienne à l'os ; ailleurs, le plus court chemin qui reste SUR la
   surface. Une main séparée de la cuisse par du vide n'est atteinte par la cuisse qu'en remontant le bras.
4. **Transition lisse, de largeur géométrique.** d_min(v) est la distance au squelette ; la transition entre deux
   os voisins a pour largeur W(v) = κ·d_min(v) (κ = 1 : une transition aussi large que le membre est épais, ce
   qui borne |∇w|·r, l'étirement d'une arête sous la rotation d'un os dont elle est à la distance r). Poids brut
   φ(t) = (1 − t)²(1 + 2t) pour t = (d_os − d_min)/W < 1, nul au-delà : support compact, aucune queue de poids
   infimes qui emporterait au loin un sommet.
5. **Quatre influences, sans marche.** Les quatre plus forts φ sont gardés, diminués du cinquième : un os qui
   passe du quatrième au cinquième rang y vaut zéro, la troncature ne crée aucun saut. Puis normalisation à 1.
   L'influence de chaque os est ensuite gardée d'un seul tenant avec la région qu'il domine : un îlot de poids
   détaché (ouvert par la troncature, ou atteint par-dessus une zone où l'os a perdu son rang) est retiré, sans
   quoi il emporterait un morceau de surface séparé de ce qui se plie.
6. **Pièces séparées.** Une pièce de surface (composante connexe du maillage soudé) qu'aucune attache n'atteint
   (œil, accessoire, voisin flottant) est liée d'un seul tenant à l'ancêtre commun des os qui en sont les plus
   proches (l'os lui-même s'il n'y en a qu'un). Une pièce atteinte, mais qu'une articulation découperait (une
   partie emportée, l'autre non) alors que cette articulation se plie surtout ailleurs, est liée de la même
   façon à l'ancêtre commun des os qui la dominent : une pièce séparée ne se plie que si elle porte elle-même
   l'articulation. La pièce de plus grande aire, le corps, n'est jamais rigidifiée.

Les sommets confondus d'une couture reçoivent EXACTEMENT les mêmes poids : ils sont calculés une fois par sommet
soudé, à une tolérance au moins égale à celle du juge, puis recopiés.

La réparation est exacte : seuls les accesseurs JOINTS_0 et WEIGHTS_0 changent (réécrits sur place quand leur
type et leur vue le permettent, sinon dans une vue ajoutée en fin de tampon). Positions, coordonnées de
texture, textures, squelette, matrices de liaison, animations et extensions restent octet pour octet. Écriture
à côté puis remplacement ; le rig est mesuré (`juge_3d.rig`) avant et après, et jugé sur les contrôles de
l'exigence `rig_complet` du verdict avec leurs seuils en vigueur. « Meilleure » se lit dans cet ordre : moins de
contrôles en échec, puis moins de dépassement total des seuils, puis une somme plus basse des rapports au seuil.
Si la mesure d'après n'est pas meilleure, le fichier d'origine est gardé et le rapport le dit.

Méthodes essayées et écartées par la mesure (21/11/2026, personnage livré et rigs professionnels) : largeur de
transition fixée par l'épaisseur de chaque articulation, ou proportionnelle à la distance au centre de
l'articulation, sur des sous-arbres emboîtés (étirement p99 de 12 à 28 : transitions raides au loin, ou poids
étalés qui emportent des îlots) ; relais obligatoire par l'ancêtre commun entre deux os sans lien (cinq os
presque à égalité, et la troncature à quatre se met à basculer : p99 de 137) ; lissage laplacien des poids
(médiane inchangée, poids infimes étalés en déplacement parasite).

    python poids_de_peau.py ENTREE.glb [--sortie SORTIE.glb] [--controle-complet]
"""
from __future__ import annotations

import argparse
import json
import os
import resource
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np

SCHEMA = "aurora.poids-de-peau.v1"
INFLUENCES = 4                    # un jeu JOINTS_0 / WEIGHTS_0 porte quatre influences
LARGEUR_RELATIVE = 1.0            # κ : largeur d'une transition rapportée à la distance au squelette (définition)
COMPRESSIONS = ("KHR_draco_mesh_compression", "EXT_meshopt_compression")
TOLERANCE_COMPARAISON = 1e-9      # deux mesures plus proches que cela sont égales


# --------------------------------------------------------------------------- lecture

def _references_d_accesseurs(gltf: dict) -> dict[int, int]:
    """Nombre d'usages de chaque accesseur dans le document (attributs, cibles, indices, peaux, animations)."""
    compte: dict[int, int] = {}

    def ajouter(i: Any) -> None:
        if isinstance(i, int):
            compte[i] = compte.get(i, 0) + 1

    for maillage in gltf.get("meshes", []):
        for prim in maillage.get("primitives", []):
            for i in prim.get("attributes", {}).values():
                ajouter(i)
            ajouter(prim.get("indices"))
            for cible in prim.get("targets", []):
                for i in cible.values():
                    ajouter(i)
    for peau in gltf.get("skins", []):
        ajouter(peau.get("inverseBindMatrices"))
    for anim in gltf.get("animations", []):
        for echantillon in anim.get("samplers", []):
            ajouter(echantillon.get("input"))
            ajouter(echantillon.get("output"))
    return compte


def _lire(source: Path) -> dict[str, Any]:
    """Primitives skinnées, squelette en pose de liaison et poids d'origine. Lève ValueError avec un motif."""
    from juge_3d import rig
    from monde import glb_lecture

    gltf, binaire = glb_lecture.lire(source)
    compression = sorted(set(gltf.get("extensionsUsed", [])) & set(COMPRESSIONS))
    if compression:
        raise ValueError("géométrie compressée (%s) : poids non réécrits" % ", ".join(compression))
    peaux = gltf.get("skins", [])
    if not peaux:
        raise ValueError("aucune peau (skin) dans le fichier : rien n'est rigué")
    noeuds = gltf.get("nodes", [])
    parent_noeud = rig._parents_des_noeuds(gltf)
    cache: dict[int, np.ndarray] = dict(glb_lecture.matrices_monde(gltf))
    articulations = sorted({int(j) for p in peaux for j in p.get("joints", [])})
    if any(not 0 <= j < len(noeuds) for j in articulations):
        raise ValueError("une peau désigne une articulation hors des nœuds du fichier")
    rang = {n: k for k, n in enumerate(articulations)}
    est_articulation = set(articulations)
    nj = len(articulations)

    def ancetre_articulation(i: int) -> int | None:
        p = parent_noeud.get(i)
        while p is not None and p not in est_articulation:
            p = parent_noeud.get(p)
        return p

    parent = np.full(nj, -1, dtype=np.int64)
    for k, n in enumerate(articulations):
        a = ancetre_articulation(n)
        if a is not None:
            parent[k] = rang[a]
    reperes = np.stack([rig._repere_monde(gltf, parent_noeud, cache, n) for n in articulations])
    liaison = reperes.copy()
    connu = np.zeros(nj, dtype=bool)

    prims, toutes_positions, limites = [], [], []
    for prim in glb_lecture.primitives(gltf):
        if "POSITION" not in prim["attributs"]:
            continue
        brut = gltf["meshes"][prim["maillage"]]["primitives"][prim["primitive"]]
        toutes_positions.append(glb_lecture.positions_monde(gltf, binaire, prim))
        peau = noeuds[prim["noeud"]].get("skin")
        if peau is None:
            continue
        if int(brut.get("mode", 4)) != 4:
            limites.append("primitive skinnée du nœud %d en mode de tracé %s : poids laissés tels quels"
                           % (prim["noeud"], brut.get("mode")))
            continue
        if "JOINTS_0" not in prim["attributs"] or "WEIGHTS_0" not in prim["attributs"]:
            limites.append("primitive du nœud %d liée à une peau sans JOINTS_0/WEIGHTS_0 : ignorée" % prim["noeud"])
            continue
        v = rig._accesseur(gltf, binaire, prim["attributs"]["POSITION"])
        poids_morphing = gltf["meshes"][prim["maillage"]].get("weights") or []
        for t, w in zip(brut.get("targets", []), poids_morphing):
            if w and "POSITION" in t:
                v = v + float(w) * rig._accesseur(gltf, binaire, t["POSITION"])
        if not np.isfinite(v).all():
            raise ValueError("positions non finies (nœud %d)" % prim["noeud"])
        if "indices" in brut:
            f = rig._accesseur(gltf, binaire, brut["indices"]).astype(np.int64).reshape(-1)
        else:
            f = np.arange(len(v), dtype=np.int64)
        f = f[: len(f) - len(f) % 3].reshape(-1, 3)
        if len(f) and (f.max() >= len(v) or f.min() < 0):
            raise ValueError("indices de faces hors des sommets (nœud %d)" % prim["noeud"])
        m = prim["matrice"]
        statique = v @ m[:3, :3].T + m[:3, 3]
        i_peau = int(peau)
        joints = [int(j) for j in peaux[i_peau].get("joints", [])]
        if "inverseBindMatrices" in peaux[i_peau]:
            ibm = rig._accesseur(gltf, binaire, peaux[i_peau]["inverseBindMatrices"]).reshape(-1, 4, 4)
            ibm = ibm.transpose(0, 2, 1)
            if len(ibm) < len(joints):
                raise ValueError("peau %d : %d matrices de liaison pour %d articulations"
                                 % (i_peau, len(ibm), len(joints)))
        else:
            ibm = np.tile(np.eye(4), (len(joints), 1, 1))
        globaux = np.array([rang[j] for j in joints], dtype=np.int64)
        for l, g in enumerate(globaux):
            if not connu[g] and abs(np.linalg.det(ibm[l, :3, :3])) > 0:
                liaison[g] = m @ np.linalg.inv(ibm[l])
                connu[g] = True
        jeux_j, jeux_w, k = [], [], 0
        while "JOINTS_%d" % k in prim["attributs"] and "WEIGHTS_%d" % k in prim["attributs"]:
            jeux_j.append(rig._accesseur(gltf, binaire, prim["attributs"]["JOINTS_%d" % k]).astype(np.int64))
            jeux_w.append(rig._accesseur(gltf, binaire, prim["attributs"]["WEIGHTS_%d" % k]))
            k += 1
        j_local, w = np.concatenate(jeux_j, axis=1), np.concatenate(jeux_w, axis=1)
        hors = (j_local < 0) | (j_local >= len(joints))
        j_global = np.where(hors, nj, globaux[np.clip(j_local, 0, len(joints) - 1)])
        w = np.where(hors | ~np.isfinite(w), 0.0, w)
        prims.append({"prim": prim, "brut": brut, "statique": statique, "faces": f, "joints": joints,
                      "globaux": globaux, "jeux": k, "j_origine": j_global, "w_origine": w})
    if not prims:
        raise ValueError("le fichier déclare %d peau(x) mais aucune primitive en triangles n'est skinnée" % len(peaux))
    if not connu.all():
        limites.append("%d articulation(s) sans matrice de liaison inversible : repère du nœud pris pour la liaison"
                       % int((~connu).sum()))
    # Diagonale de tout ce qui est affiché : au moins celle du juge, donc une soudure au moins aussi large que la
    # sienne. Deux sommets qu'il tient pour confondus le sont aussi ici, et reçoivent les mêmes poids.
    tout = np.concatenate(toutes_positions)
    return {"gltf": gltf, "binaire": binaire, "prims": prims, "noms": [str(noeuds[n].get("name") or "noeud_%d" % n)
                                                                      for n in articulations],
            "parent": parent, "centres": liaison[:, :3, 3], "diagonale_affichee": float(np.linalg.norm(np.ptp(tout, axis=0))),
            "limites": limites}


# --------------------------------------------------------------------------- géométrie

def _distance_segment(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ab = b - a
    l2 = float(ab @ ab)
    if l2 <= 0:
        return np.linalg.norm(p - a, axis=1)
    t = np.clip((p - a) @ ab / l2, 0.0, 1.0)
    return np.linalg.norm(p - (a + t[:, None] * ab), axis=1)


def _premier_impact(origine: np.ndarray, direction: np.ndarray, e0: np.ndarray, e1: np.ndarray,
                    e2: np.ndarray, plancher: float) -> float:
    """Distance au premier triangle rencontré par le rayon (Möller–Trumbore, tous les triangles). inf sinon."""
    p = np.cross(direction, e2)
    det = np.einsum("ij,ij->i", e1, p)
    valide = np.abs(det) > 1e-30
    inv = np.where(valide, 1.0 / np.where(valide, det, 1.0), 0.0)
    s = origine - e0
    u = np.einsum("ij,ij->i", s, p) * inv
    q = np.cross(s, e1)
    v = (q @ direction) * inv
    t = np.einsum("ij,ij->i", e2, q) * inv
    touche = valide & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > plancher)
    return float(t[touche].min()) if touche.any() else float("inf")


def _segments(centres: np.ndarray, parent: np.ndarray, deformants: np.ndarray, sommets: np.ndarray,
              faces: np.ndarray) -> dict[int, list[tuple[np.ndarray, np.ndarray]]]:
    """Segments de chaque os déformant : vers chacun de ses enfants ; un os terminal se prolonge dans la direction
    de son parent jusqu'à la sortie de la surface, sans dépasser la longueur de son parent."""
    diag = float(np.linalg.norm(np.ptp(sommets, axis=0))) or 1.0
    tri = sommets[faces]
    e0, e1, e2 = tri[:, 0], tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    segments: dict[int, list[tuple[np.ndarray, np.ndarray]]] = {}
    for b in np.flatnonzero(deformants):
        tete = centres[b]
        enfants = [k for k in np.flatnonzero(parent == b) if np.linalg.norm(centres[k] - tete) > 1e-9 * diag]
        if enfants:
            segments[int(b)] = [(tete, centres[k]) for k in enfants]
            continue
        p = parent[b]
        longueur = float(np.linalg.norm(tete - centres[p])) if p >= 0 else 0.0
        if longueur <= 1e-9 * diag:
            segments[int(b)] = [(tete, tete)]
            continue
        direction = (tete - centres[p]) / longueur
        impact = _premier_impact(tete, direction, e0, e1, e2, 1e-9 * diag)
        segments[int(b)] = [(tete, tete + direction * min(impact, longueur))]
    return segments


def _ancetre_commun(os_: np.ndarray, parent: np.ndarray) -> int:
    """Plus proche ancêtre commun d'un ensemble d'os (l'os lui-même s'il est seul)."""
    lignees = []
    for b in np.unique(os_):
        chaine, a = [], int(b)
        while a >= 0:
            chaine.append(a)
            a = int(parent[a])
        lignees.append(chaine[::-1])
    commun = lignees[0][0]
    for profondeur in range(min(len(l) for l in lignees)):
        if all(l[profondeur] == lignees[0][profondeur] for l in lignees):
            commun = lignees[0][profondeur]
        else:
            break
    if not all(l[0] == lignees[0][0] for l in lignees):
        # Plusieurs racines : aucun ancêtre commun, l'os le moins profond qui en est le plus proche est gardé.
        return int(min(np.unique(os_), key=lambda b: (len(next(l for l in lignees if l[-1] == b)), int(b))))
    return int(commun)


# --------------------------------------------------------------------------- loi des poids

def _poids_geodesiques(sommets: np.ndarray, faces: np.ndarray, centres: np.ndarray, parent: np.ndarray,
                       deformants: np.ndarray, rang: np.ndarray) -> dict[str, Any]:
    """Poids de chaque sommet soudé : (nw, 4) os, (nw, 4) poids, et ce qui a été décidé."""
    from juge_3d import rig
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components, dijkstra
    from scipy.spatial import cKDTree

    nw, nj = len(sommets), len(centres)
    diag = float(np.linalg.norm(np.ptp(sommets, axis=0))) or 1.0
    aretes, _, _ = rig._aretes_et_incidence(faces, nw)
    longueur = np.linalg.norm(sommets[aretes[:, 0]] - sommets[aretes[:, 1]], axis=1)
    plancher = 1e-12 * diag
    pas = float(np.median(longueur)) if len(longueur) else diag
    t = sommets[faces]
    aire_f = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    aire = np.bincount(faces.reshape(-1), weights=np.repeat(aire_f / 3.0, 3), minlength=nw)

    # Os rangés par profondeur puis rang canonique : une égalité exacte va à l'os le moins profond, jamais au
    # numéro de nœud.
    profondeur = np.zeros(nj, dtype=np.int64)
    for i in range(nj):
        a = i
        while a >= 0:
            profondeur[i] += 1
            a = parent[a]
    os_ = np.array(sorted(np.flatnonzero(deformants), key=lambda b: (profondeur[b], rang[b])), dtype=np.int64)
    nb = len(os_)
    segments = _segments(centres, parent, deformants, sommets, faces)

    # 1. Distance euclidienne de chaque sommet à chaque os, et os le plus proche.
    euclide = np.empty((nb, nw), dtype=np.float32)
    for k, b in enumerate(os_):
        euclide[k] = np.min([_distance_segment(sommets, a, c) for a, c in segments[int(b)]], axis=0)
    etiquette = np.argmin(euclide, axis=0)

    # 2. Attaches : morceaux d'une même étiquette qui contiennent un point d'appui de leur os.
    meme = etiquette[aretes[:, 0]] == etiquette[aretes[:, 1]]
    graphe_meme = coo_matrix((np.ones(int(meme.sum()), np.int8), (aretes[meme, 0], aretes[meme, 1])),
                             shape=(nw, nw))
    morceau = connected_components(graphe_meme, directed=False)[1]
    arbre = cKDTree(sommets)
    attache_morceau = np.zeros(int(morceau.max()) + 1, dtype=bool)
    appuis_valides = np.zeros(nb, dtype=np.int64)
    for k, b in enumerate(os_):
        points = []
        for a, c in segments[int(b)]:
            n = int(np.clip(np.ceil(np.linalg.norm(c - a) / pas), 1, 256))
            points.append(a + ((np.arange(n) + 0.5) / n)[:, None] * (c - a))
        _, proches = arbre.query(np.concatenate(points))
        bons = proches[etiquette[proches] == k]
        appuis_valides[k] = len(bons)
        attache_morceau[morceau[bons]] = True
    graine = attache_morceau[morceau]

    # 3. Distance le long de la surface depuis les attaches de chaque os (une source virtuelle par os, arêtes
    # virtuelles à sens unique : un chemin ne passe jamais d'un os à un autre par sa source).
    source = nw + etiquette[graine]
    cibles = np.flatnonzero(graine)
    lignes = np.concatenate([aretes[:, 0], aretes[:, 1], source])
    colonnes = np.concatenate([aretes[:, 1], aretes[:, 0], cibles])
    valeurs = np.concatenate([np.maximum(longueur, plancher), np.maximum(longueur, plancher),
                              np.maximum(euclide[etiquette[graine], cibles].astype(np.float64), plancher)])
    graphe = coo_matrix((valeurs, (lignes, colonnes)), shape=(nw + nb, nw + nb)).tocsr()
    avec_attache = np.flatnonzero(appuis_valides > 0)
    distance = np.full((nb, nw), np.inf, dtype=np.float32)
    if len(avec_attache):
        distance[avec_attache] = dijkstra(graphe, directed=True, indices=nw + avec_attache)[:, :nw]
    d_min = distance.min(axis=0)
    atteint = np.isfinite(d_min)

    # 4. Transition de largeur κ·d_min : poids brut φ((d_os − d_min) / W), nul au-delà de W.
    largeur = LARGEUR_RELATIVE * np.maximum(np.where(atteint, d_min, 0.0), pas)
    with np.errstate(invalid="ignore"):
        t = (distance - np.where(atteint, d_min, 0.0)[None, :]) / largeur[None, :]
    del distance
    t = np.where(np.isfinite(t), t, np.inf)
    phi = np.ascontiguousarray(np.where(t < 1.0, (1.0 - np.minimum(t, 1.0)) ** 2 * (1.0 + 2.0 * np.minimum(t, 1.0)),
                                        0.0).T)
    del t
    garder = min(INFLUENCES + 1, nb)
    rangs = np.argsort(-phi, axis=1, kind="stable")[:, :garder]
    forts = np.take_along_axis(phi, rangs, axis=1)
    del phi
    if garder > INFLUENCES:
        poids = np.maximum(forts[:, :INFLUENCES] - forts[:, INFLUENCES:INFLUENCES + 1], 0.0)
        rangs = rangs[:, :INFLUENCES]
    else:
        poids = forts
    somme = poids.sum(axis=1)
    egalite = atteint & (somme <= 0)          # cinq os ou plus à égalité exacte : parts égales entre les quatre
    poids[egalite] = (forts[egalite, :poids.shape[1]] > 0).astype(float)
    somme = poids.sum(axis=1)
    poids = np.where(somme[:, None] > 0, poids / np.where(somme > 0, somme, 1.0)[:, None], 0.0)
    os_sommet = os_[rangs]
    if os_sommet.shape[1] < INFLUENCES:
        manque = INFLUENCES - os_sommet.shape[1]
        os_sommet = np.concatenate([os_sommet, np.full((nw, manque), os_[0])], axis=1)
        poids = np.concatenate([poids, np.zeros((nw, manque))], axis=1)
    os_sommet = np.where(poids > 0, os_sommet, os_sommet[:, :1])

    # 5 bis. L'influence d'un os est d'un seul tenant avec la région qu'il domine : un îlot de poids détaché
    # (la troncature à quatre ouvre des trous, une grande largeur atteint une surface voisine par-dessus une zone
    # où l'os a perdu son rang) emporterait un morceau de surface séparé de ce qui se plie. Il est retiré.
    dominant = os_sommet[:, 0].copy()
    for b in os_:
        porte = ((os_sommet == b) & (poids > 0)).any(axis=1)
        if not porte.any() or porte.sum() == (dominant == b).sum():
            continue
        lien = porte[aretes[:, 0]] & porte[aretes[:, 1]]
        ilot = connected_components(coo_matrix((np.ones(int(lien.sum()), np.int8),
                                                (aretes[lien, 0], aretes[lien, 1])), shape=(nw, nw)),
                                    directed=False)[1]
        garde = np.zeros(int(ilot.max()) + 1, dtype=bool)
        garde[ilot[porte & (dominant == b)]] = True
        retire = porte & ~garde[ilot]
        if retire.any():
            poids[retire] = np.where(os_sommet[retire] == b, 0.0, poids[retire])
    somme = poids.sum(axis=1)
    poids = np.where(somme[:, None] > 0, poids / np.where(somme > 0, somme, 1.0)[:, None], 0.0)
    os_sommet = np.where(poids > 0, os_sommet, os_sommet[:, :1])

    # 6. Pièces séparées.
    composante = rig._composantes(nw, aretes)
    nc = int(composante.max()) + 1
    aire_c = np.bincount(composante, weights=aire, minlength=nc)
    taille = np.bincount(composante, minlength=nc)
    corps = int(np.argmax(aire_c))
    ordre = np.argsort(composante, kind="stable")
    sommets_de = np.split(ordre, np.cumsum(taille)[:-1])
    rigides: dict[int, dict[str, Any]] = {}

    def lier(c: int, os_proches: np.ndarray, motif: str) -> None:
        b = _ancetre_commun(os_proches, parent)
        s = sommets_de[c]
        os_sommet[s] = b
        poids[s] = 0.0
        poids[s, 0] = 1.0
        rigides[c] = {"os": int(b), "motif": motif, "part_aire": float(aire_c[c] / (aire_c.sum() or 1.0))}

    dominant = os_sommet[:, 0].copy()
    for c in np.unique(composante[~atteint]):
        lier(int(c), os_[etiquette[sommets_de[c]]],
             "aucune attache visible : liée à l'ancêtre commun des os les plus proches")
    sous_arbre = rig._sous_arbres(parent)[:, :nj]                         # [j, i] : i dans le sous-arbre de j
    for _ in range(nc):
        change = False
        for jt in range(nj):
            emporte = np.zeros(nw)
            for k in range(INFLUENCES):
                emporte += sous_arbre[jt, os_sommet[:, k]] * poids[:, k]
            masse = np.bincount(composante, weights=aire * emporte, minlength=nc)
            if masse.max() <= 0:
                continue
            principale = int(np.argmax(masse))
            mobiles = np.bincount(composante, weights=(emporte >= rig.POIDS_MOBILE).astype(float), minlength=nc)
            for c in np.flatnonzero((mobiles > 0) & (mobiles < taille)):
                if c in (principale, corps) or int(c) in rigides:
                    continue
                lier(int(c), dominant[sommets_de[c]], "découpée par une articulation qui se plie ailleurs : liée "
                                                      "d'un seul tenant à l'ancêtre commun des os qui la dominent")
                change = True
        if not change:
            break
    return {"os": os_sommet, "poids": poids, "atteint": atteint, "rigides": rigides,
            "sans_attache": [int(b) for b in os_[appuis_valides == 0]], "os_deformants": os_,
            "composantes": nc, "pas": pas}


# --------------------------------------------------------------------------- écriture

def _quantifier(poids: np.ndarray, maximum: int) -> np.ndarray:
    """Poids entiers normalisés dont la somme vaut exactement `maximum` (plus forts restes)."""
    brut = poids * maximum
    entier = np.floor(brut).astype(np.int64)
    reste = maximum - entier.sum(axis=1)
    ordre = np.argsort(-(brut - entier), axis=1, kind="stable")
    for k in range(poids.shape[1]):
        ajout = reste > k
        entier[np.arange(len(poids))[ajout], ordre[ajout, k]] += 1
    return entier


def _ecrire_attribut(gltf: dict, binaire: bytearray, brut: dict, cle: str, valeurs: np.ndarray, code: int,
                     normalise: bool, usages: dict[int, int]) -> str:
    """Réécrit un attribut d'une primitive. Rend « sur place » ou « vue ajoutée »."""
    from monde import glb_lecture

    dtype = np.dtype(glb_lecture.TYPES[code])
    tableau = np.ascontiguousarray(valeurs, dtype=dtype)
    index = brut["attributes"][cle]
    acc = gltf["accessors"][index]
    exclusif = usages.get(index, 0) == 1
    taille = tableau.shape[1] * dtype.itemsize
    if (exclusif and "bufferView" in acc and "sparse" not in acc and int(acc["componentType"]) == code
            and bool(acc.get("normalized", False)) == normalise and int(acc["count"]) == len(tableau)
            and acc.get("type") == "VEC4"):
        vue = gltf["bufferViews"][acc["bufferView"]]
        debut = int(vue.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
        pas = int(vue.get("byteStride") or taille)
        fin = debut + pas * (len(tableau) - 1) + taille
        if fin <= int(vue.get("byteOffset", 0)) + int(vue["byteLength"]) and fin <= len(binaire):
            octets = np.frombuffer(binaire, dtype=np.uint8)
            lignes = np.lib.stride_tricks.as_strided(octets[debut:], shape=(len(tableau), taille), strides=(pas, 1),
                                                     writeable=True)
            lignes[:] = tableau.view(np.uint8).reshape(len(tableau), taille)
            return "sur place"
    while len(binaire) % 4:
        binaire.append(0)
    debut = len(binaire)
    binaire += tableau.tobytes()
    gltf["bufferViews"].append({"buffer": 0, "byteOffset": debut, "byteLength": tableau.nbytes, "target": 34962})
    nouveau = {"bufferView": len(gltf["bufferViews"]) - 1, "componentType": code, "count": int(len(tableau)),
               "type": "VEC4"}
    if normalise:
        nouveau["normalized"] = True
    if exclusif:
        gltf["accessors"][index] = nouveau
    else:
        gltf["accessors"].append(nouveau)
        brut["attributes"][cle] = len(gltf["accessors"]) - 1
    return "vue ajoutée"


def _ecrire_poids(lu: dict[str, Any], os_brut: np.ndarray, poids_brut: np.ndarray) -> dict[str, Any]:
    """Range les poids (indices d'articulation globaux) dans JOINTS_0 / WEIGHTS_0 de chaque primitive."""
    gltf, binaire = lu["gltf"], lu["binaire"]
    usages = _references_d_accesseurs(gltf)
    debut, ecritures, hors_peau, jeux_retires = 0, [], 0, 0
    for p in lu["prims"]:
        n = len(p["statique"])
        os_p, w_p = os_brut[debut:debut + n].copy(), poids_brut[debut:debut + n].copy()
        debut += n
        local = {int(g): l for l, g in enumerate(p["globaux"])}
        indices = np.zeros_like(os_p)
        present = np.zeros(os_p.shape, dtype=bool)
        for g, l in local.items():
            ici = os_p == g
            indices[ici] = l
            present |= ici
        absent = ~present & (w_p > 0)
        if absent.any():
            # Peau qui ne porte pas l'os voulu : l'influence est ôtée, le reste renormalisé.
            hors_peau += int(absent.any(axis=1).sum())
            w_p[absent] = 0.0
            s = w_p.sum(axis=1, keepdims=True)
            w_p = np.where(s > 0, w_p / np.where(s > 0, s, 1.0), 0.0)
        indices = np.where(w_p > 0, indices, 0)
        acc_j = gltf["accessors"][p["brut"]["attributes"]["JOINTS_0"]]
        code_j = int(acc_j["componentType"])
        if code_j not in (5121, 5123) or (code_j == 5121 and len(p["joints"]) > 256):
            code_j = 5123
        acc_w = gltf["accessors"][p["brut"]["attributes"]["WEIGHTS_0"]]
        code_w, normalise = int(acc_w["componentType"]), bool(acc_w.get("normalized", False))
        if code_w == 5126:
            valeurs_w, normalise = w_p.astype(np.float32), False
        elif code_w in (5121, 5123) and normalise:
            valeurs_w = _quantifier(w_p, 255 if code_w == 5121 else 65535)
        else:
            code_w, normalise, valeurs_w = 5126, False, w_p.astype(np.float32)
        ecritures.append({"noeud": p["prim"]["noeud"],
                          "JOINTS_0": _ecrire_attribut(gltf, binaire, p["brut"], "JOINTS_0", indices, code_j, False,
                                                       usages),
                          "WEIGHTS_0": _ecrire_attribut(gltf, binaire, p["brut"], "WEIGHTS_0", valeurs_w, code_w,
                                                        normalise, usages)})
        # Au-delà de quatre influences, un second jeu garderait d'anciens poids : il est retiré de la primitive.
        k = 1
        while "JOINTS_%d" % k in p["brut"]["attributes"] or "WEIGHTS_%d" % k in p["brut"]["attributes"]:
            p["brut"]["attributes"].pop("JOINTS_%d" % k, None)
            p["brut"]["attributes"].pop("WEIGHTS_%d" % k, None)
            jeux_retires += 1
            k += 1
    return {"primitives": ecritures, "sommets_hors_peau": hors_peau, "jeux_supplementaires_retires": jeux_retires}


# --------------------------------------------------------------------------- jugement avant / après

def _controles() -> list[tuple[Any, float]]:
    """Contrôles mesurables du rig dans l'exigence `rig_complet`, avec le seuil en vigueur (cliquet compris)."""
    from juge_3d import controles  # noqa: F401 - inscrit les exigences
    from juge_3d import seuils
    from juge_3d.exigences import EXIGENCES

    sortie = []
    for c in EXIGENCES.get("rig_complet", []):
        if c.instrument != "rig" or c.applicable is not None or callable(c.mesure):
            continue
        try:
            s = float(seuils.valeur(c.cle))
        except Exception:  # noqa: BLE001 - registre illisible : seuil de base déclaré par le contrôle
            s = float(c.base)
        sortie.append((c, s))
    return sortie


def _bilan(rapport: dict[str, Any]) -> dict[str, Any]:
    """Contrôles du rig : valeur, seuil, rapport au seuil ; échecs, dépassement total, pire rapport."""
    lignes, echecs, depassement, pire, somme = [], 0, 0.0, 0.0, 0.0
    for c, s in _controles():
        v = c.lire({"rig": rapport}, {})
        if v is None:
            ratio = float("inf")
        elif c.sens == "max":
            ratio = v / s if s > 0 else (0.0 if v <= 0 else float("inf"))
        else:
            ratio = s / v if v > 0 else float("inf")
        echoue = ratio > 1.0 + TOLERANCE_COMPARAISON
        echecs += int(echoue)
        depassement += max(0.0, ratio - 1.0) if np.isfinite(ratio) else 1e12
        pire = max(pire, ratio if np.isfinite(ratio) else 1e12)
        somme += ratio if np.isfinite(ratio) else 1e12
        lignes.append({"controle": c.cle, "valeur": v, "seuil": s, "sens": c.sens,
                       "rapport_au_seuil": None if not np.isfinite(ratio) else round(ratio, 6), "respecte": not echoue})
    return {"echecs": echecs, "depassement_total": depassement, "pire_rapport": pire, "somme_des_rapports": somme,
            "controles": lignes}


def _meilleur(avant: dict[str, Any], apres: dict[str, Any]) -> bool:
    """Ordre lexicographique : moins d'échecs, puis moins de dépassement total des seuils, puis une somme plus basse
    des rapports au seuil (la marge d'ensemble : un fichier déjà dans les seuils n'est remplacé que si, tout
    compté, il s'en éloigne)."""
    for cle in ("echecs", "depassement_total", "somme_des_rapports"):
        a, b = float(avant[cle]), float(apres[cle])
        if abs(a - b) > TOLERANCE_COMPARAISON * max(1.0, abs(a)):
            return b < a
    return False


def resume(rapport: dict[str, Any]) -> dict[str, Any]:
    """Les grandeurs du rig qui disent s'il se déchire, lues dans un rapport de `juge_3d.rig`."""
    if not rapport.get("mesurable"):
        return {"mesurable": False, "motif": rapport.get("motif")}
    a = rapport["epreuve_de_pose"]["agregat"]
    return {"mesurable": True,
            "etirement_p99": a["etirement_p99"]["valeur"], "etirement_p99_articulation": a["etirement_p99"]["articulation"],
            "etirement_median": a["etirement_p99_median"],
            "retournes": a["part_triangles_retournes"]["valeur"], "effondres": a["part_triangles_effondres"]["valeur"],
            "fissure": a["fissure_relative"]["valeur"], "parasite_aire": a["part_aire_parasite"]["valeur"],
            "deplacement_parasite": a["deplacement_parasite_max"]["valeur"],
            "captation": rapport["captation_au_repos"]["geodesique"][
                "part_aire_dominee_par_un_os_non_contigu_au_plus_proche"],
            "saut_coutures": rapport["continuite"]["saut_entre_sommets_confondus_max"],
            "sommets_ponderes": rapport["structure"]["part_sommets_ponderes"],
            "pose_livree_etirement_p99": rapport["pose_des_noeuds"]["etirement_des_aretes"]["p99"],
            "pose_livree_retournes": rapport["pose_des_noeuds"]["part_triangles_retournes"]}


# --------------------------------------------------------------------------- réparation

def _memoire_max_mo() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def recalculer(source: str | Path, sortie: str | Path | None = None) -> dict[str, Any]:
    """Recalcule les poids de peau de `source` pour le même squelette ; écrit `sortie` (ou remplace `source`)
    seulement si le rig mesuré est meilleur. Rend ce qui a été fait, les mesures avant et après, et le motif
    quand rien ne l'a été. Ne lève jamais d'exception sur un fichier : le motif est rendu."""
    from monde import animation_gltf
    from juge_3d import rig

    debut = time.monotonic()
    source = Path(source)
    cible = Path(sortie) if sortie else source
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(source), "sortie": None, "modifie": False,
                               "limites": []}
    if source.suffix.lower() != ".glb" or not source.is_file():
        rapport["motif"] = "seul un fichier GLB existant est réparé"
        return rapport
    try:
        lu = _lire(source)
    except Exception as erreur:  # noqa: BLE001 - un fichier illisible est rapporté avec son motif, jamais levé
        rapport["motif"] = "fichier non lu : %s: %s" % (type(erreur).__name__, erreur)
        return rapport
    rapport["limites"] += lu["limites"]
    avant = rig.mesurer(source)
    rapport["avant"] = resume(avant)
    if not avant.get("mesurable"):
        rapport["motif"] = "rig non mesurable avant réparation : %s" % avant.get("motif")
        return rapport
    try:
        statique = np.concatenate([p["statique"] for p in lu["prims"]])
        decalages = np.cumsum([0] + [len(p["statique"]) for p in lu["prims"]])[:-1]
        faces_brutes = np.concatenate([p["faces"] + d for p, d in zip(lu["prims"], decalages)])
        jeux = _aplanir_jeux(lu["prims"])
        j_origine = np.concatenate([p["j_origine"] for p in jeux])
        w_origine = np.concatenate([p["w_origine"] for p in jeux])
        nj = len(lu["noms"])
        deformants = np.zeros(nj, dtype=bool)
        deformants[np.unique(j_origine[(w_origine > 0) & (j_origine < nj)])] = True
        if not deformants.any():
            rapport["motif"] = "aucune articulation ne porte de poids : le fichier ne dit pas quels os déforment"
            return rapport
        premier, inverse = rig._souder(statique, lu["diagonale_affichee"] * rig.SOUDURE_RELATIVE)
        faces = inverse[faces_brutes]
        faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])]
        if len(faces) == 0:
            rapport["motif"] = "aucun triangle non dégénéré après soudure"
            return rapport
        # Un sommet soudé qui ne porte aucune face (sommet isolé) reçoit les poids du plus proche qui en porte.
        utilise = np.zeros(len(premier), dtype=bool)
        utilise[faces.reshape(-1)] = True
        compact = np.full(len(premier), -1, dtype=np.int64)
        compact[utilise] = np.arange(int(utilise.sum()))
        sommets = statique[premier[utilise]]
        debut_calcul = time.monotonic()
        rang_nom = np.empty(nj, dtype=np.int64)
        rang_nom[sorted(range(nj), key=lambda i: (lu["noms"][i], i))] = np.arange(nj)
        calcul = _poids_geodesiques(sommets, compact[faces], lu["centres"], lu["parent"], deformants, rang_nom)
        if not utilise.all():
            from scipy.spatial import cKDTree

            _, plus_proche = cKDTree(sommets).query(statique[premier[~utilise]])
            compact[~utilise] = plus_proche
        os_brut, poids_brut = calcul["os"][compact[inverse]], calcul["poids"][compact[inverse]]
        ecrit = _ecrire_poids(lu, os_brut, poids_brut)
        duree_calcul = time.monotonic() - debut_calcul
    except Exception as erreur:  # noqa: BLE001 - un calcul qui échoue laisse le fichier intact et le dit
        rapport["motif"] = "calcul interrompu, fichier laissé intact : %s: %s" % (type(erreur).__name__, erreur)
        return rapport
    noms = lu["noms"]
    rapport["calcul"] = {
        "sommets_fichier": int(len(statique)), "sommets_soudes": int(len(sommets)), "faces": int(len(faces)),
        "composantes": calcul["composantes"], "os_deformants": int(len(calcul["os_deformants"])),
        "os_sans_attache": [noms[b] for b in calcul["sans_attache"]],
        "pieces_liees_d_un_seul_tenant": [{"os": noms[v["os"]], "part_aire": round(v["part_aire"], 6),
                                           "motif": v["motif"]} for v in calcul["rigides"].values()],
        "part_sommets_atteints_par_la_surface": round(float(calcul["atteint"].mean()), 6),
        "largeur_relative": LARGEUR_RELATIVE, "influences": INFLUENCES, "duree_s": round(duree_calcul, 2), **ecrit}

    cible.parent.mkdir(parents=True, exist_ok=True)
    descripteur, provisoire = tempfile.mkstemp(dir=str(cible.parent), prefix=cible.stem + ".",
                                               suffix=".provisoire.glb")
    os.close(descripteur)
    try:
        animation_gltf._ecrire(Path(provisoire), lu["gltf"], lu["binaire"])
        apres = rig.mesurer(provisoire)
        rapport["apres"] = resume(apres)
        bilan_avant, bilan_apres = _bilan(avant), _bilan(apres)
        rapport["controles"] = {"avant": bilan_avant, "apres": bilan_apres}
        if not apres.get("mesurable"):
            rapport["motif"] = "rig non mesurable après réparation (%s) : fichier d'origine gardé" % apres.get("motif")
        elif not _meilleur(bilan_avant, bilan_apres):
            rapport["motif"] = ("mesure d'après non meilleure (échecs %d → %d, dépassement %.4g → %.4g, somme des "
                                "rapports au seuil %.4g → %.4g) : fichier d'origine gardé"
                                % (bilan_avant["echecs"], bilan_apres["echecs"], bilan_avant["depassement_total"],
                                   bilan_apres["depassement_total"], bilan_avant["somme_des_rapports"],
                                   bilan_apres["somme_des_rapports"]))
        else:
            os.replace(provisoire, cible)
            rapport.update({"modifie": True, "sortie": str(cible)})
    except Exception as erreur:  # noqa: BLE001 - l'écriture ou la mesure d'après échoue : l'origine reste intacte
        rapport["motif"] = "écriture ou mesure d'après interrompue, fichier d'origine gardé : %s: %s" % (
            type(erreur).__name__, erreur)
    finally:
        if os.path.exists(provisoire):
            os.unlink(provisoire)
    rapport["duree_s"] = round(time.monotonic() - debut, 2)
    rapport["memoire_max_mo"] = round(_memoire_max_mo(), 1)
    return rapport


def _aplanir_jeux(prims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mêmes nombres de colonnes d'influence pour toutes les primitives (un jeu absent vaut des poids nuls)."""
    k = max(p["j_origine"].shape[1] for p in prims)
    sortie = []
    for p in prims:
        manque = k - p["j_origine"].shape[1]
        n = len(p["j_origine"])
        sortie.append({"j_origine": np.concatenate([p["j_origine"], np.full((n, manque), np.iinfo(np.int64).max)],
                                                   axis=1) if manque else p["j_origine"],
                       "w_origine": np.concatenate([p["w_origine"], np.zeros((n, manque))], axis=1)
                       if manque else p["w_origine"]})
    return sortie


def _controle_complet(source: Path, sortie: Path) -> dict[str, Any]:
    """Solidité et texture mesurées sur l'entrée et la sortie : rien d'autre que les poids ne doit bouger."""
    from juge_3d import solidite, texture

    def sans_fichier(r: Any) -> Any:
        if isinstance(r, dict):
            return {k: sans_fichier(v) for k, v in r.items() if k != "fichier"}
        if isinstance(r, list):
            return [sans_fichier(v) for v in r]
        return r

    resultat = {}
    for nom, instrument in (("solidite", solidite), ("texture", texture)):
        a, b = sans_fichier(instrument.mesurer(source)), sans_fichier(instrument.mesurer(sortie))
        resultat[nom] = {"identique": json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True,
                                                                                                default=str)}
    return resultat


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description="Recalculer les poids de peau d'un GLB skinné par la distance le long "
                                            "de la surface")
    a.add_argument("fichier")
    a.add_argument("--sortie", help="fichier réparé (par défaut : remplace l'entrée)")
    a.add_argument("--controle-complet", action="store_true",
                   help="mesure aussi solidité et texture avant et après (elles doivent être identiques)")
    args = a.parse_args(arguments)
    rapport = recalculer(args.fichier, args.sortie)
    if args.controle_complet and rapport.get("modifie"):
        rapport["controle_complet"] = _controle_complet(Path(args.fichier), Path(rapport["sortie"]))
    print(json.dumps(rapport, ensure_ascii=False, indent=1, default=str))
    return 0 if rapport.get("modifie") else 2


if __name__ == "__main__":
    raise SystemExit(main())
