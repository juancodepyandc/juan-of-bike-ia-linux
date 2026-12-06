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
4 bis. **Loi conforme (candidate).** La largeur κ·d_min rend la pente |∇ws|·r ≈ 1,5·r/d_min (ws : poids du
   sous-arbre d'une articulation, r : distance à son centre) : c'est elle que mesure l'étirement sous une
   rotation d'épreuve, et elle dépasse 2 là où r ≈ 2·d_min (localisé le 21/11/2026 sur le personnage animé du
   banc et la machine de la chaîne : 100 % de la queue du 99e centile de chaque grande articulation, pente
   médiane 2 à 3,4 contre une pente minimale 0,2 à 0,5 imposée par la géométrie). La loi conforme pose, pour
   chaque articulation j, σ_j = D₀/(D₀+D₁), rapport des distances le long de la surface aux contraintes (ws = 0
   / ws = 1) dans la métrique ds/r_j : la pente vaut 1/Φ (Φ, longueur conforme du chemin) tout le long de chaque
   plus court chemin, la borne inférieure de toute pondération. Contraintes : les attaches visibles du sous-arbre
   (1) et des autres os (0), levées dans la cellule de Voronoï du centre de j (parmi les centres du squelette
   et les bouts des os terminaux) à moins de deux épaisseurs du membre, et à moins d'une épaisseur d'une
   contrainte opposée (contact). Poids emboîtés ws_j = ws_parent·σ_j, w_b = ws_b − Σ ws_enfants. Variante
   « conforme_territoires » : contraintes sur toute la surface atteinte (l'os le plus proche le long de la
   surface), pour qu'un pan (mèche, cape) suive l'os qui le porte. Variante « conforme_regions » : contraintes
   sur la RÉGION de chaque os le long de la surface (colliers de sommets pris sur ses segments, la définition
   que le juge donne de la région d'un os), et non sur nos territoires. Variante « conforme_corrigee » : la loi
   conforme, puis une seconde passe qui n'ajoute comme contraintes que la région des morceaux captés par la
   première (dominés par un os dont la région est ailleurs). Variante « conforme_rattachee » : la même seconde
   passe, mais chaque morceau capté est contraint d'un seul tenant au moins profond des os dont il TOUCHE la région
   (la captation n'en demande pas plus) : un pan de cape que la partition range dans la région du bras suit alors le
   torse, au lieu d'être tourné par le bras loin de son centre (mesuré le 21/11/2026 sur le personnage animé du
   banc : captation 0,083 → 0,009 sans les retournés 0,113 de « conforme_corrigee »). Les lois candidates
   (`CANDIDATS`) sont toutes écrites et mesurées par le juge ; la meilleure mesure l'emporte.
5. **Quatre influences, sans marche.** Les quatre plus forts φ sont gardés, diminués du cinquième : un os qui
   passe du quatrième au cinquième rang y vaut zéro, la troncature ne crée aucun saut. Puis normalisation à 1.
   L'influence de chaque os est ensuite gardée d'un seul tenant avec la région qu'il domine : un îlot de poids
   détaché (ouvert par la troncature, ou atteint par-dessus une zone où l'os a perdu son rang) est retiré, sans
   quoi il emporterait un morceau de surface séparé de ce qui se plie.
5 ter. **Région emportée d'un seul tenant.** Il en va de même du poids d'un SOUS-ARBRE : la région qu'une
   articulation emporte (poids du sous-arbre ≥ `rig.POIDS_MOBILE`) est d'un seul tenant sur sa pièce. Un îlot
   séparé du morceau principal par de la surface immobile (localisé le 21/11/2026 sur la machine, le quadrupède
   et le personnage inventé : déplacement parasite 0,11 à 0,35 de la diagonale) perd le poids du sous-arbre, le
   reste est renormalisé ; ce poids valait moins de `rig.POIDS_MOBILE` sur tout le bord de l'îlot.
6. **Pièces séparées.** Une pièce de surface (composante connexe du maillage soudé) qu'aucune attache n'atteint
   (œil, accessoire, voisin flottant) est liée d'un seul tenant à l'ancêtre commun des os qui en sont les plus
   proches (l'os lui-même s'il n'y en a qu'un). Une pièce atteinte, mais qu'une articulation découperait (une
   partie emportée, l'autre non) alors que cette articulation se plie surtout ailleurs, est liée de la même
   façon à l'ancêtre commun des os qui la dominent : une pièce séparée ne se plie que si elle porte elle-même
   l'articulation. Dans les deux cas, si la pièce est la région d'un os le long de la surface (un collier de cet
   os l'atteint), elle est liée à cet os plutôt qu'à l'ancêtre commun : liée à un os dont la région est ailleurs,
   elle serait dominée par un os qu'elle ne touche pas (captation ; mesuré le 21/11/2026 : cheveux du personnage
   inventé, 13 % de l'aire, liés à la tête dont aucun collier ne les touche). La pièce de plus grande aire, le
   corps, n'est jamais rigidifiée.
6 bis. **Pièce flottante.** Une pièce séparée qu'une articulation emporte ENTIÈRE, à plus de la distance de
   contact du juge de tout ce que cette articulation emporte, pendant que ce qu'elle emporte se plie, ne touche
   rien de ce qui la porterait : elle remonte, d'un seul tenant, au porteur de l'articulation (son plus proche
   ancêtre déformant), jusqu'à ne plus flotter (mesuré le 21/11/2026 : pièces de 0,02 % de l'aire portées par des
   os profonds, déplacement parasite 0,22 à 0,43 de la diagonale sur la machine, le personnage stylisé et le
   quadrupède).

Les sommets confondus d'une couture reçoivent EXACTEMENT les mêmes poids : ils sont calculés une fois par sommet
soudé, à une tolérance au moins égale à celle du juge, puis recopiés.

La réparation est exacte : seuls les accesseurs JOINTS_0 et WEIGHTS_0 changent (réécrits sur place quand leur
type et leur vue le permettent, sinon dans une vue ajoutée en fin de tampon). Positions, coordonnées de
texture, textures, squelette, matrices de liaison, animations et extensions restent octet pour octet. Écriture
à côté puis remplacement ; le rig est mesuré (`juge_3d.rig`) avant et après, et jugé sur les contrôles de
l'exigence `rig_complet` du verdict avec leurs seuils en vigueur. « Meilleure » se lit ainsi (`_meilleur`) : aucun
contrôle ne grandit au-delà de max(1, son rapport au seuil d'origine), puis le vecteur des rapports au seuil, trié
du plus grand au plus petit, est plus petit dans l'ordre lexicographique. Si la mesure d'après n'est pas meilleure,
le fichier d'origine est gardé et le rapport le dit.

Bande harmonique (`_bande_harmonique`, 28/11/2026), essayée APRÈS les lois sur le jeu qu'elles livrent (le meilleur
candidat admis, sinon l'origine) : aux frontières entre os non contigus (ni le même, ni parent-enfant dans l'arbre
déformant), une bande de demi-largeur ETENDUE_DE_LA_TRANSITION × distance au squelette reçoit la solution harmonique
qui raccorde ses bords ; le reste de la surface garde ses poids. C'est une composition par région : seule la bande
change. Elle n'est gardée que si la même mesure l'admet contre l'origine et la préfère au tenant (`rapport
["bande_harmonique"]`, `loi_retenue["bande_harmonique"]`).

Méthodes essayées et écartées par la mesure (21/11/2026, personnage livré et rigs professionnels) : largeur de
transition fixée par l'épaisseur de chaque articulation, ou proportionnelle à la distance au centre de
l'articulation, sur des sous-arbres emboîtés (étirement p99 de 12 à 28 : transitions raides au loin, ou poids
étalés qui emportent des îlots) ; relais obligatoire par l'ancêtre commun entre deux os sans lien (cinq os
presque à égalité, et la troncature à quatre se met à basculer : p99 de 137) ; lissage laplacien des poids
(médiane inchangée, poids infimes étalés en déplacement parasite). Pour la loi conforme (21/11/2026, personnage
animé du banc) : contraintes sur les cœurs des os (quart à trois quarts du segment) sans levée aux contacts
(cœurs du bras et du flanc collés : marche, étirement p99 24) ; zone libre « dernier quart du parent » non bornée
(la cape et les mèches proches de l'épaule passent au bras : captation 0,15 à 0,17) ; levée des contacts bornée
par l'étendue de la transition (bras et cape soudés : marche, p99 54).

    python poids_de_peau.py ENTREE.glb [--sortie SORTIE.glb] [--candidats loi[:p],...] [--controle-complet]
    python poids_de_peau.py ENTREE.glb --localiser      (où et pourquoi les contrôles du rig manquent)
"""
from __future__ import annotations

import argparse
import json
import os
try:
    import resource
except ImportError:          # Windows : pas de module resource
    from ressource_portable import resource
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np

SCHEMA = "aurora.poids-de-peau.v1"
INFLUENCES = 4                    # un jeu JOINTS_0 / WEIGHTS_0 porte quatre influences
LARGEUR_RELATIVE = 1.0            # κ : largeur d'une transition rapportée à la distance au squelette (définition)
CANDIDATS = (("relative", LARGEUR_RELATIVE), ("conforme", None), ("conforme_territoires", None),
             ("conforme_regions", None), ("conforme_corrigee", None), ("conforme_rattachee", None),
             ("conforme_capsules", None))  # lois
                                  # essayées sur chaque fichier, départagées par la mesure du juge
ETENDUE_DE_LA_TRANSITION = 2.0    # loi conforme : surface laissée libre autour d'une articulation, en épaisseurs du
                                  # membre à son centre (définition : une épaisseur de part et d'autre de l'anneau)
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

def _profondeurs(parent: np.ndarray) -> np.ndarray:
    profondeur = np.zeros(len(parent), dtype=np.int64)
    for i in range(len(parent)):
        a = i
        while a >= 0:
            profondeur[i] += 1
            a = parent[a]
    return profondeur


def _preparer(sommets: np.ndarray, faces: np.ndarray, centres: np.ndarray, parent: np.ndarray,
              deformants: np.ndarray, rang: np.ndarray) -> dict[str, Any]:
    """Étapes 1 à 3 : os déformants, segments, attaches visibles, cœurs, distance le long de la surface."""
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
    profondeur = _profondeurs(parent)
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
    rayon_interieur = np.zeros(nb, dtype=np.float64)
    appuis: list[np.ndarray] = []
    for k, b in enumerate(os_):
        points = []
        for a, c in segments[int(b)]:
            n = int(np.clip(np.ceil(np.linalg.norm(c - a) / pas), 1, 256))
            points.append(a + ((np.arange(n) + 0.5) / n)[:, None] * (c - a))
        _, proches = arbre.query(np.concatenate(points))
        bons = np.unique(proches[etiquette[proches] == k])
        appuis.append(bons)
        appuis_valides[k] = len(bons)
        rayon_interieur[k] = float(euclide[k, bons].max()) if len(bons) else 0.0
        attache_morceau[morceau[bons]] = True
    graine = attache_morceau[morceau]
    # Capsule de chaque os : les points à moins de ETENDUE_DE_LA_TRANSITION fois son rayon intérieur (la plus grande
    # distance de son segment à la surface qu'il porte, lue sur ses attaches). Un os sans attache n'a pas de capsule.
    dans_capsule = euclide <= (ETENDUE_DE_LA_TRANSITION * rayon_interieur)[:, None].astype(np.float32)

    a_l_os = euclide[etiquette, np.arange(nw)].astype(np.float64)

    # 3. Distance le long de la surface depuis les attaches de chaque os (une source virtuelle par os, arêtes
    # virtuelles à sens unique : un chemin ne passe jamais d'un os à un autre par sa source).
    source = nw + etiquette[graine]
    cibles = np.flatnonzero(graine)
    lignes = np.concatenate([aretes[:, 0], aretes[:, 1], source])
    colonnes = np.concatenate([aretes[:, 1], aretes[:, 0], cibles])
    valeurs = np.concatenate([np.maximum(longueur, plancher), np.maximum(longueur, plancher),
                              np.maximum(euclide[etiquette[graine], cibles].astype(np.float64), plancher)])
    del euclide
    graphe = coo_matrix((valeurs, (lignes, colonnes)), shape=(nw + nb, nw + nb)).tocsr()
    avec_attache = np.flatnonzero(appuis_valides > 0)
    distance = np.full((nb, nw), np.inf, dtype=np.float32)
    if len(avec_attache):
        distance[avec_attache] = dijkstra(graphe, directed=True, indices=nw + avec_attache)[:, :nw]
    d_min = distance.min(axis=0)
    # 3 bis. Territoire de chaque sommet : l'os le plus proche le long de la surface (d_os minimal). Et
    # l'articulation la plus proche dans l'espace : les centres de toutes les articulations du squelette, et le
    # bout de chaque os terminal (où son segment sort de la surface). La surface la plus proche du centre d'une
    # articulation est celle où sa transition doit se faire : elle y est laissée libre.
    territoire = np.where(np.isfinite(d_min), np.argmin(distance, axis=0), -1)
    sites = [centres]
    for b in os_:
        if not any(np.linalg.norm(centres[i] - centres[b]) > 1e-9 * diag for i in np.flatnonzero(parent == b)):
            sites.append(np.array([segments[int(b)][0][1]]))
    articulation_proche = cKDTree(np.concatenate(sites)).query(sommets)[1]
    articulation_proche = np.where(articulation_proche < nj, articulation_proche, -1)
    region, region_atteinte = _region_le_long_de_la_surface(sommets, aretes, longueur, centres, parent, os_, rang, diag)
    return {"sommets": sommets, "faces": faces, "aretes": aretes, "longueur": longueur, "aire": aire, "pas": pas,
            "diag": diag, "centres": centres, "parent": parent, "os": os_, "etiquette": etiquette,
            "distance": distance, "d_min": d_min, "atteint": np.isfinite(d_min), "appuis_valides": appuis_valides,
            "territoire": territoire, "graine": graine, "articulation_proche": articulation_proche, "a_l_os": a_l_os,
            "region": region, "region_atteinte": region_atteinte, "rayon_interieur": rayon_interieur,
            "dans_capsule": dans_capsule}


def _region_le_long_de_la_surface(sommets: np.ndarray, aretes: np.ndarray, longueur: np.ndarray,
                                  centres: np.ndarray, parent: np.ndarray, os_: np.ndarray, rang: np.ndarray,
                                  diag: float) -> tuple[np.ndarray, np.ndarray]:
    """Région de chaque os le long de la surface : l'os le plus proche de chaque sommet en partant de colliers de
    sommets pris au quart, à la moitié et aux trois quarts de ses segments (tête d'un os terminal), chacun parti de
    sa distance au plan de coupe de l'os. C'est la définition que le juge (`juge_3d.rig`, captation) donne de la
    région d'un os ; elle est calculée ici par la même fonction, sur tous les os déformants, pour qu'une pièce liée
    d'un seul tenant le soit à l'os dont elle est la région, et non à un os dont la région est ailleurs. Rend, par
    sommet, le rang de l'os dans `os_` (−1 hors d'atteinte) et le masque des sommets atteints."""
    from juge_3d import rig

    nw, nj = len(sommets), len(centres)
    # La fonction du juge prend pour os ceux qui dominent quelque part : chaque os déformant y figure une fois.
    dominant = np.resize(os_, nw)
    ctx = {"repos": sommets, "pondere": np.ones(nw, dtype=bool), "dominant": dominant, "parent": parent,
           "centres": centres, "diagonale": diag, "noms": [str(i) for i in range(nj)],
           "rang": np.append(np.asarray(rang, dtype=np.int64), nj), "aretes": aretes, "longueur": longueur}
    partition = rig._partition_geodesique(ctx)
    position = np.full(nj + 1, -1, dtype=np.int64)
    position[os_] = np.arange(len(os_))
    proche = np.where(partition["atteint"], position[np.maximum(partition["proche"], 0)], -1)
    return proche, proche >= 0


def _quatre_influences(phi: np.ndarray, os_: np.ndarray, atteint: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Étape 5 : quatre plus forts poids bruts (nw, nb), diminués du cinquième ; normalisés à 1."""
    nw, nb = phi.shape
    garder = min(INFLUENCES + 1, nb)
    rangs = np.argsort(-phi, axis=1, kind="stable")[:, :garder]
    forts = np.take_along_axis(phi, rangs, axis=1).astype(np.float64)
    if garder > INFLUENCES:
        poids = np.maximum(forts[:, :INFLUENCES] - forts[:, INFLUENCES:INFLUENCES + 1], 0.0)
        rangs = rangs[:, :INFLUENCES]
    else:
        poids = forts.copy()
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
    return np.where(poids > 0, os_sommet, os_sommet[:, :1]), poids


def _transition_relative(prep: dict[str, Any], largeur_relative: float | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Étape 4, loi « relative » : transition de largeur κ·d_min entre les os, poids φ((d_os − d_min) / W)."""
    kappa = LARGEUR_RELATIVE if largeur_relative is None else float(largeur_relative)
    distance, d_min, atteint = prep["distance"], prep["d_min"], prep["atteint"]
    largeur = kappa * np.maximum(np.where(atteint, d_min, 0.0), prep["pas"])
    with np.errstate(invalid="ignore"):
        t = (distance - np.where(atteint, d_min, 0.0)[None, :]) / largeur[None, :]
    t = np.where(np.isfinite(t), t, np.inf)
    tm = np.minimum(t, 1.0)
    phi = np.ascontiguousarray(np.where(t < 1.0, (1.0 - tm) ** 2 * (1.0 + 2.0 * tm), 0.0).T)
    del t, tm
    return _quatre_influences(phi, prep["os"], atteint)


def _arbre_deformant(os_: np.ndarray, parent: np.ndarray) -> np.ndarray:
    """Parent de chaque os déformant (rang dans `os_`) dans l'arbre induit : son plus proche ancêtre déformant."""
    position = {int(b): k for k, b in enumerate(os_)}
    pere = np.full(len(os_), -1, dtype=np.int64)
    for k, b in enumerate(os_):
        a = int(parent[b])
        while a >= 0 and a not in position:
            a = int(parent[a])
        pere[k] = position.get(a, -1)
    return pere


def _parts_conformes(prep: dict[str, Any], contraintes: str = "attaches",
                     ajout: tuple[np.ndarray, np.ndarray] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Part σ_j (nb, nw) de chaque os déformant dans le mouvement de son parent, et l'arbre déformant.

    σ_j = D₀ / (D₀ + D₁) : D₁ (resp. D₀) est la distance le long de la surface à ce qui doit suivre j (resp. rester
    avec le reste), dans la métrique conforme ds/r_j, r_j la distance au centre de j autour duquel j tourne ; un
    chemin compté pour D₁ ne traverse aucune contrainte extérieure, et inversement. Pourquoi : sous une rotation
    d'angle θ de j, une arête de longueur |e| à la distance r du centre s'étire d'environ |Δws|·r/|e| × 2 sin(θ/2)
    (ws, poids du sous-arbre) ; le long d'un chemin d'une contrainte ws = 0 à une contrainte ws = 1, Σ|Δws| ≥ 1,
    donc la plus forte pente |Δws|·r/|e| est au moins 1/Φ, Φ la longueur conforme du chemin. Le rapport des
    distances conformes rend la pente égale à 1/Φ tout le long de chaque plus court chemin : la transition la
    moins raide que la géométrie permet (la borne est atteinte en 1D). Sa largeur suit l'angle vu depuis le
    centre, et non l'épaisseur du membre.

    Contraintes, lues sur les territoires (étape 3 bis : l'os le plus proche le long de la surface depuis les
    attaches visibles), jamais sur un nom : suivent j (ws = 1) les territoires des os de son sous-arbre ; restent
    (ws = 0) les territoires des autres os ; est laissée libre la surface des territoires de j, de son parent et de
    ses enfants dont l'articulation la plus proche dans l'espace est j (cellule de Voronoï de son centre parmi les
    centres du squelette et les bouts des os terminaux) : c'est là que la transition se fait, aussi large que
    l'espacement des articulations le permet. Là où une contrainte ws = 1 touche une contrainte ws = 0 loin de l'articulation
    (un bras collé au flanc, une main contre la cuisse, des cheveux sur l'épaule), aucune pondération ne lisse
    la marche : chaque contrainte y est levée sur une distance (le long de la surface) égale à la distance du
    sommet à son os, l'épaisseur du membre, et la surface décide.
    """
    from juge_3d import rig
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra

    sommets, aretes, os_ = prep["sommets"], prep["aretes"], prep["os"]
    nb, nw = len(os_), len(sommets)
    parent = prep["parent"]
    pere = _arbre_deformant(os_, parent)
    dans_sous_arbre = np.zeros((nb, nb), dtype=bool)          # [k, i] : i dans le sous-arbre déformant de k
    for i in range(nb):
        a = i
        while a >= 0:
            dans_sous_arbre[a, i] = True
            a = pere[a]
    proche = prep["articulation_proche"]
    if contraintes == "territoires":
        atteint = prep["territoire"] >= 0
        etiquette = np.maximum(prep["territoire"], 0)
    elif contraintes == "regions":
        atteint = prep["region_atteinte"]
        etiquette = np.maximum(prep["region"], 0)
    else:
        atteint = prep["graine"]
        etiquette = prep["etiquette"]
    if ajout is not None:
        # Contraintes ajoutées (masque, rang de l'os) : elles s'ajoutent aux autres et l'emportent là où elles sont.
        masque, rang_ajout = ajout
        atteint = atteint | masque
        etiquette = np.where(masque, rang_ajout, etiquette)
    plancher = 1e-12 * prep["diag"]
    surface = rig._graphe_longueurs(nw, aretes, prep["longueur"], plancher)
    lignes = np.concatenate([aretes[:, 0], aretes[:, 1]])
    colonnes = np.concatenate([aretes[:, 1], aretes[:, 0]])
    milieu = 0.5 * (sommets[aretes[:, 0]] + sommets[aretes[:, 1]])
    racines = np.flatnonzero(pere < 0)
    sigma = np.zeros((nb, nw), dtype=np.float32)
    for k in range(nb):
        if pere[k] < 0 and len(racines) == 1:
            sigma[k] = 1.0
            continue
        b = int(os_[k])
        voisins = np.zeros(nb, dtype=bool)
        voisins[[k] + ([pere[k]] if pere[k] >= 0 else []) + list(np.flatnonzero(pere == k))] = True
        # La transition ne s'étend pas au-delà de deux épaisseurs du membre autour du centre : un pan voisin
        # (cape, mèche) rangé dans la même cellule ne passe pas à l'enfant parce qu'il est près du centre.
        ecart = np.linalg.norm(sommets - prep["centres"][b], axis=1)
        proches_voisins = atteint & voisins[etiquette]
        epaisseur = float(ecart[proches_voisins].min()) if proches_voisins.any() else prep["pas"]
        etendue = ETENDUE_DE_LA_TRANSITION * epaisseur
        libre = (proche == b) & voisins[etiquette] & (ecart <= etendue)
        dedans = atteint & dans_sous_arbre[k][etiquette] & ~libre
        dehors = atteint & ~dans_sous_arbre[k][etiquette] & ~libre
        if not dedans.any():
            continue                                           # rien à suivre : l'os ne porte rien
        if not dehors.any():
            sigma[k] = 1.0
            continue
        # Contacts : une contrainte à moins de l'épaisseur du membre (sa distance à son os) d'une contrainte opposée
        # est levée.
        bande = prep["a_l_os"]
        vers_dehors = dijkstra(surface, directed=False, indices=np.flatnonzero(dehors), min_only=True,
                               limit=float(bande.max()))
        vers_dedans = dijkstra(surface, directed=False, indices=np.flatnonzero(dedans), min_only=True,
                               limit=float(bande.max()))
        dedans_libre = dedans & (vers_dehors >= bande)
        dehors_libre = dehors & (vers_dedans >= bande)
        if not dedans_libre.any() or not dehors_libre.any():
            dedans_libre, dehors_libre = dedans, dehors
        r = np.maximum(np.linalg.norm(milieu - prep["centres"][b], axis=1), prep["pas"])
        cout = np.maximum(prep["longueur"] / r, plancher)
        cout = np.concatenate([cout, cout])
        garde = ~dehors_libre[lignes]
        d1 = dijkstra(csr_matrix((cout[garde], (lignes[garde], colonnes[garde])), shape=(nw, nw)), directed=True,
                      indices=np.flatnonzero(dedans_libre), min_only=True)
        garde = ~dedans_libre[lignes]
        d0 = dijkstra(csr_matrix((cout[garde], (lignes[garde], colonnes[garde])), shape=(nw, nw)), directed=True,
                      indices=np.flatnonzero(dehors_libre), min_only=True)
        with np.errstate(invalid="ignore", divide="ignore"):
            part = d0 / (d0 + d1)
        sigma[k] = np.where(~np.isfinite(d1), 0.0, np.where(~np.isfinite(d0), 1.0, part))
    enfants = [np.flatnonzero(pere == k) for k in range(nb)]
    for groupe in [racines] + [e for e in enfants if len(e) > 1]:
        somme = sigma[groupe].sum(axis=0)
        trop = somme > 1.0
        if trop.any():
            sigma[np.ix_(groupe, np.flatnonzero(trop))] /= somme[trop]
    if len(racines) > 1:
        # Plusieurs racines : leurs parts se partagent toute la surface (somme ramenée à exactement 1).
        somme = sigma[racines].sum(axis=0)
        sigma[np.ix_(racines, np.flatnonzero(somme > 0))] /= somme[somme > 0]
        sigma[np.ix_(racines[:1], np.flatnonzero(somme <= 0))] = 1.0
    return sigma, pere


def _transition_conforme(prep: dict[str, Any], _parametre: float | None = None,
                         contraintes: str = "attaches", ajout: tuple[np.ndarray, np.ndarray] | None = None
                         ) -> tuple[np.ndarray, np.ndarray]:
    """Étape 4, loi « conforme » : poids de sous-arbre emboîtés ws_j = ws_(parent) · σ_j (σ de `_parts_conformes`),
    poids de chaque os w_b = ws_b · (1 − Σ σ_(enfants de b)) : positifs et de somme 1 par construction."""
    sigma, pere = _parts_conformes(prep, contraintes, ajout)
    ws = sigma
    for k in np.argsort(_profondeurs(pere), kind="stable"):
        if pere[k] >= 0:
            ws[k] *= ws[pere[k]]
    phi = ws.copy()
    for k in range(len(pere)):
        if pere[k] >= 0:
            phi[pere[k]] -= ws[k]
    del ws, sigma
    np.maximum(phi, 0.0, out=phi)
    return _quatre_influences(np.ascontiguousarray(phi.T), prep["os"], prep["atteint"])


def _transition_conforme_territoires(prep: dict[str, Any], _parametre: float | None = None
                                     ) -> tuple[np.ndarray, np.ndarray]:
    """Loi conforme dont les contraintes sont les territoires (toute surface atteinte suit l'os le plus proche le
    long de la surface) et non les seules attaches visibles : un pan (mèche, cape) suit alors l'os auquel la
    surface le rattache, au lieu d'un partage décidé par la seule métrique conforme."""
    return _transition_conforme(prep, _parametre, contraintes="territoires")


def _transition_conforme_regions(prep: dict[str, Any], _parametre: float | None = None
                                 ) -> tuple[np.ndarray, np.ndarray]:
    """Loi conforme dont les contraintes sont les régions des os le long de la surface
    (`_region_le_long_de_la_surface`, colliers pris sur les segments) : hors de la zone libre autour de chaque
    articulation, une surface suit l'os dont elle est la région, quelle que soit la distance euclidienne."""
    return _transition_conforme(prep, _parametre, contraintes="regions")


def _morceaux_de_dominance(prep: dict[str, Any], os_sommet: np.ndarray, poids: np.ndarray
                           ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Os dominant de chaque sommet (rang dans `os_`), morceaux d'un seul tenant d'un même os dominant, et masque des
    sommets dont le morceau ne rejoint pas la région de son os le long de la surface (ni un de ses sommets ni un
    voisin immédiat n'est de cette région) : la définition de la captation du juge, lue sur la région que ce module
    calcule (`_region_le_long_de_la_surface`)."""
    from juge_3d import rig

    aretes, region, os_ = prep["aretes"], prep["region"], prep["os"]
    nw = len(prep["sommets"])
    position = np.full(int(max(os_.max(), os_sommet.max())) + 1, -1, dtype=np.int64)
    position[os_] = np.arange(len(os_))
    dominant = position[os_sommet[np.arange(nw), np.argmax(poids, axis=1)]]
    meme = dominant[aretes[:, 0]] == dominant[aretes[:, 1]]
    morceau = rig._composantes(nw, aretes[meme])
    rejoint = np.zeros(int(morceau.max()) + 1, dtype=bool)
    rejoint[morceau[region == dominant]] = True
    for a, b in ((0, 1), (1, 0)):
        rejoint[morceau[aretes[region[aretes[:, b]] == dominant[aretes[:, a]], a]]] = True
    return dominant, morceau, (dominant >= 0) & ~rejoint[morceau]


def _morceaux_captes(prep: dict[str, Any], os_sommet: np.ndarray, poids: np.ndarray) -> np.ndarray:
    """Sommets dominés par un os dans un morceau qui ne rejoint pas la région de cet os (`_morceaux_de_dominance`)."""
    return _morceaux_de_dominance(prep, os_sommet, poids)[2]


def _rattachement_des_morceaux_captes(prep: dict[str, Any], os_sommet: np.ndarray, poids: np.ndarray
                                      ) -> tuple[np.ndarray, np.ndarray]:
    """Pour chaque morceau capté (`_morceaux_de_dominance`), l'os auquel le rattacher d'un seul tenant : parmi les
    os dont il TOUCHE la région le long de la surface (un de ses sommets ou un voisin immédiat en est), le moins
    profond dans l'arbre déformant. Pourquoi : la captation demande seulement que l'os dominant d'un morceau soit
    l'un de ceux dont il touche la région ; parmi eux, l'os le moins profond est emporté par le moins
    d'articulations, et sous la rotation de toute autre articulation le morceau reste immobile avec ce qui le porte.
    Rattaché à l'os de la région au loin (un pan de cape étiqueté « bras » par la partition), il serait tourné à
    grande distance du centre, et s'y retournerait (mesuré le 21/11/2026, personnage animé du banc : 0,113 de
    retournés sous le bras droit, tous sur la cape derrière les jambes). Égalité de profondeur : la plus grande aire
    touchée. Rend le masque des sommets rattachés et, par sommet, le rang de l'os choisi."""
    aretes, region, aire = prep["aretes"], prep["region"], prep["aire"]
    nb = len(prep["os"])
    dominant, morceau, capte = _morceaux_de_dominance(prep, os_sommet, poids)
    profondeur = _profondeurs(_arbre_deformant(prep["os"], prep["parent"]))
    etiquette = np.full(len(region), -1, dtype=np.int64)
    if not capte.any():
        return capte, etiquette
    # Contacts (morceau capté, os d'une région touchée, aire) : les sommets eux-mêmes et leurs voisins immédiats.
    m_contact = [morceau[capte & (region >= 0)]]
    os_contact = [region[capte & (region >= 0)]]
    a_contact = [aire[capte & (region >= 0)]]
    for a, b in ((0, 1), (1, 0)):
        bord = capte[aretes[:, a]] & (region[aretes[:, b]] >= 0)
        m_contact.append(morceau[aretes[bord, a]])
        os_contact.append(region[aretes[bord, b]])
        a_contact.append(aire[aretes[bord, b]])
    m_c, o_c, a_c = np.concatenate(m_contact), np.concatenate(os_contact), np.concatenate(a_contact)
    choix = np.full(int(morceau.max()) + 1, -1, dtype=np.int64)
    if len(m_c):
        cle = m_c * nb + o_c
        valeurs, rangs = np.unique(cle, return_inverse=True)
        surface = np.bincount(rangs, weights=a_c)
        m_v, o_v = valeurs // nb, valeurs % nb
        # Tri : morceau, puis profondeur croissante, puis aire touchée décroissante ; le premier de chaque morceau.
        ordre = np.lexsort((-surface, profondeur[o_v], m_v))
        premier = np.unique(m_v[ordre], return_index=True)[1]
        choix[m_v[ordre][premier]] = o_v[ordre][premier]
    etiquette = np.where(capte, choix[morceau], -1)
    masque = capte & (etiquette >= 0)
    return masque, np.maximum(etiquette, 0)


def _rattachement_hors_capsule(prep: dict[str, Any], os_sommet: np.ndarray, poids: np.ndarray
                               ) -> tuple[np.ndarray, np.ndarray]:
    """Morceaux dominés par un os HORS de sa capsule (`_preparer` : ETENDUE_DE_LA_TRANSITION rayons intérieurs
    autour de son segment), et l'os auquel rattacher chacun d'un seul tenant : parmi les os qui dominent la surface
    qu'il touche (un voisin immédiat), le moins profond dans l'arbre déformant ; égalité : la plus grande aire touchée.
    Pourquoi : sous une rotation d'angle θ d'un os, un sommet à la distance r de son centre se déplace de
    2 r sin(θ/2) ; un sommet loin de la capsule d'un os qui le domine (un pan de cape fondu au bras, pendu jusqu'aux
    pieds) y est tourné avec un bras de levier de plusieurs fois l'épaisseur du membre, contre des voisins qui ne le
    suivent pas : la marche est sans borne (mesuré le 28/11/2026, personnage animé du banc de nuit : p99 66,8 au
    bras gauche, 17 arêtes à 0,09 de la hauteur pesées bras 1,0 contre épaule/bras/torse au tiers). La partition le
    long de la surface ne le voit pas : elle suit la cape depuis l'épaule. Un morceau qui ne touche aucune surface
    dominée dans une capsule (une pièce isolée) est laissé tel quel. Rend le masque des sommets rattachés et, par
    sommet, le rang de l'os choisi."""
    from juge_3d import rig

    aretes, aire, os_ = prep["aretes"], prep["aire"], prep["os"]
    nb, nw = len(os_), len(prep["sommets"])
    position = np.full(int(max(os_.max(), os_sommet.max())) + 1, -1, dtype=np.int64)
    position[os_] = np.arange(nb)
    dominant = position[os_sommet[np.arange(nw), np.argmax(poids, axis=1)]]
    hors = (dominant >= 0) & (poids.max(axis=1) > 0)
    hors[hors] = ~prep["dans_capsule"][dominant[hors], np.flatnonzero(hors)]
    etiquette = np.zeros(nw, dtype=np.int64)
    if not hors.any():
        return hors, etiquette
    interne = hors[aretes[:, 0]] & hors[aretes[:, 1]]
    morceau = rig._composantes(nw, aretes[interne])
    profondeur = _profondeurs(_arbre_deformant(os_, prep["parent"]))
    m_c, o_c, a_c = [], [], []
    for a, b in ((0, 1), (1, 0)):
        bord = hors[aretes[:, a]] & ~hors[aretes[:, b]] & (dominant[aretes[:, b]] >= 0)
        m_c.append(morceau[aretes[bord, a]])
        o_c.append(dominant[aretes[bord, b]])
        a_c.append(aire[aretes[bord, b]])
    m_c, o_c, a_c = np.concatenate(m_c), np.concatenate(o_c), np.concatenate(a_c)
    choix = np.full(int(morceau.max()) + 1, -1, dtype=np.int64)
    if len(m_c):
        valeurs, rangs = np.unique(m_c * nb + o_c, return_inverse=True)
        surface = np.bincount(rangs, weights=a_c)
        m_v, o_v = valeurs // nb, valeurs % nb
        ordre = np.lexsort((-surface, profondeur[o_v], m_v))
        premier = np.unique(m_v[ordre], return_index=True)[1]
        choix[m_v[ordre][premier]] = o_v[ordre][premier]
    rattache = np.where(hors, choix[morceau], -1)
    masque = hors & (rattache >= 0)
    return masque, np.maximum(rattache, 0)


def _transition_conforme_capsules(prep: dict[str, Any], _parametre: float | None = None
                                  ) -> tuple[np.ndarray, np.ndarray]:
    """Loi « conforme_rattachee », puis une passe de plus : chaque morceau que le résultat fait dominer par un os
    hors de sa capsule (`_rattachement_hors_capsule`) est contraint d'un seul tenant à l'os choisi, en plus des
    morceaux captés déjà rattachés ; les transitions sont recalculées par la loi conforme avec ces contraintes."""
    os_sommet, poids = _transition_conforme(prep)
    masque_c, etiquette_c = _rattachement_des_morceaux_captes(prep, os_sommet, poids)
    if masque_c.any():
        os_sommet, poids = _transition_conforme(prep, ajout=(masque_c, etiquette_c))
    masque_h, etiquette_h = _rattachement_hors_capsule(prep, os_sommet, poids)
    if not masque_h.any():
        return os_sommet, poids
    masque = masque_c | masque_h
    etiquette = np.where(masque_h, etiquette_h, etiquette_c)
    return _transition_conforme(prep, ajout=(masque, etiquette))


def _transition_conforme_corrigee(prep: dict[str, Any], _parametre: float | None = None
                                  ) -> tuple[np.ndarray, np.ndarray]:
    """Loi conforme en deux passes : la première (contraintes : attaches visibles) laisse libre une surface dont la
    dominance peut tomber sur un os dont la région est ailleurs (une mèche, un pan de cape partagés par la seule
    métrique conforme) ; la seconde ajoute, comme contraintes, la région le long de la surface de ces seuls
    morceaux captés. Ailleurs, les contraintes et donc les transitions restent celles de la première passe."""
    os_sommet, poids = _transition_conforme(prep)
    capte = _morceaux_captes(prep, os_sommet, poids) & prep["region_atteinte"]
    if not capte.any():
        return os_sommet, poids
    return _transition_conforme(prep, ajout=(capte, np.maximum(prep["region"], 0)))


def _transition_conforme_rattachee(prep: dict[str, Any], _parametre: float | None = None
                                   ) -> tuple[np.ndarray, np.ndarray]:
    """Loi conforme en deux passes, comme « conforme_corrigee », mais chaque morceau capté par la première passe est
    contraint d'un seul tenant à l'os de `_rattachement_des_morceaux_captes` (le moins profond de ceux dont il
    touche la région), et non sommet par sommet à la région qu'il recouvre : une région qui s'étend au loin (la
    partition le long de la surface suit une cape depuis l'épaule) n'y crée aucune transition."""
    os_sommet, poids = _transition_conforme(prep)
    masque, etiquette = _rattachement_des_morceaux_captes(prep, os_sommet, poids)
    if not masque.any():
        return os_sommet, poids
    return _transition_conforme(prep, ajout=(masque, etiquette))


def _laplacien_cotangent(sommets: np.ndarray, faces: np.ndarray):
    """Laplacien cotangent (matrice de raideur, symétrique, semi-définie positive) : L_ij = −½(cot α_ij + cot β_ij)
    sur chaque arête, L_ii = −Σ_j L_ij. Une face dégénérée (aire nulle) ne contribue pas."""
    from scipy.sparse import coo_matrix

    nw = len(sommets)
    lignes, colonnes, valeurs = [], [], []
    for k in range(3):
        i, j, o = faces[:, (k + 1) % 3], faces[:, (k + 2) % 3], faces[:, k]
        u, v = sommets[i] - sommets[o], sommets[j] - sommets[o]
        sinus = np.linalg.norm(np.cross(u, v), axis=1)
        cot = np.where(sinus > 0, np.einsum("ij,ij->i", u, v) / np.where(sinus > 0, sinus, 1.0), 0.0)
        lignes += [i, j]
        colonnes += [j, i]
        valeurs += [-0.5 * cot, -0.5 * cot]
    hors = coo_matrix((np.concatenate(valeurs), (np.concatenate(lignes), np.concatenate(colonnes))),
                      shape=(nw, nw)).tocsr()
    diagonale = -np.asarray(hors.sum(axis=1)).reshape(-1)
    from scipy.sparse import diags

    return (hors + diags(diagonale)).tocsc()


def _transition_chaleur(prep: dict[str, Any], _parametre: float | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Loi « chaleur » (candidate) : poids harmoniques de Baran et Popović (2007, « bone heat »). Chaque os est une
    source de chaleur sur la surface : −Δw_i + H·w_i = H·p_i, p_i = 1 là où l'os i est l'attache visible du sommet
    (étape 2), H = 1/d² (d : distance à cet os, la définition de l'article, c = 1), H = 0 hors des attaches.
    Discrétisation : Laplacien cotangent L et masse localisée M (tiers des aires) : (L + M·H)·w_i = M·H·p_i, une seule
    factorisation pour tous les os. Une pièce sans attache (H nul partout) reçoit des poids nuls, et l'étape 6 la
    lie d'un seul tenant. Les poids d'un sommet sont ensuite normalisés et tronqués à quatre (étape 5)."""
    from scipy.sparse import diags
    from scipy.sparse.linalg import splu

    sommets, faces, os_ = prep["sommets"], prep["faces"], prep["os"]
    nw, nb = len(sommets), len(os_)
    graine = prep["graine"]
    d = np.maximum(prep["a_l_os"], prep["pas"])
    h = np.where(graine, 1.0 / (d * d), 0.0)
    masse = prep["aire"]
    # Régularisation infime sur les pièces sans attache : sans elle, la matrice y serait singulière. Elle vaut un
    # millionième de la chaleur la plus faible, rapportée à l'aire (définition : sans effet mesurable ailleurs).
    plancher = 1e-6 * (float(h[graine].min()) if graine.any() else 1.0 / (prep["diag"] ** 2))
    a = _laplacien_cotangent(sommets, faces) + diags(masse * np.maximum(h, plancher))
    resoudre = splu(a.tocsc(), permc_spec="MMD_AT_PLUS_A")
    phi = np.zeros((nw, nb), dtype=np.float32)
    etiquette = prep["etiquette"]
    for k in range(nb):
        source = masse * h * (graine & (etiquette == k))
        if source.any():
            phi[:, k] = np.clip(resoudre.solve(source), 0.0, None)
    del resoudre, a
    return _quatre_influences(phi, os_, prep["atteint"])


def _dense(prep: dict[str, Any], os_sommet: np.ndarray, poids: np.ndarray) -> np.ndarray:
    """Poids (nw, nb) sur les os déformants (colonnes dans l'ordre de `prep["os"]`), normalisés à 1 ; un os qui ne
    déforme pas est ignoré."""
    nj = len(prep["centres"])
    rang = np.full(nj + 1, -1, dtype=np.int64)
    rang[prep["os"]] = np.arange(len(prep["os"]))
    dense = np.zeros((len(os_sommet), len(prep["os"])))
    for k in range(os_sommet.shape[1]):
        colonne = rang[np.where((os_sommet[:, k] >= 0) & (os_sommet[:, k] < nj), os_sommet[:, k], nj)]
        ok = (poids[:, k] > 0) & (colonne >= 0)
        np.add.at(dense, (np.flatnonzero(ok), colonne[ok]), poids[ok, k])
    somme = dense.sum(axis=1, keepdims=True)
    return np.where(somme > 0, dense / np.where(somme > 0, somme, 1.0), 0.0)


def _bande_harmonique(prep: dict[str, Any], dense: np.ndarray) -> tuple[np.ndarray | None, dict[str, Any]]:
    """Passe « bande harmonique » : aux frontières entre os NON CONTIGUS (os dominants de part et d'autre d'une arête,
    ni le même ni parent-enfant dans l'arbre déformant : une main fondue à la cuisse, un avant-bras fondu au torse),
    le saut de poids se fait en une ou deux arêtes, loin du centre de toute articulation (localisé le 28/11/2026 sur
    le personnage animé du banc : queue de LeftShoulder, 91 arêtes LeftForeArm | Spine1, cause 100 % « poids »,
    pente 9,5 contre 0,40 permise par la géométrie). Autour de ces frontières, une bande de demi-largeur
    ETENDUE_DE_LA_TRANSITION × distance au squelette le long de la surface (la définition de la loi conforme) reçoit
    la solution harmonique du Laplacien aux longueurs d'arête (poids 1/|e|) qui prend les poids donnés au bord de la
    bande : la transition la plus douce qui raccorde les deux côtés, positive et de somme 1 (principe du maximum).
    Rend (poids (nw, nb), info), ou (None, info) s'il n'y a aucune frontière non contiguë."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    from scipy.sparse.linalg import splu

    aretes = prep["aretes"]
    longueur = np.maximum(prep["longueur"], 1e-12 * prep["diag"])
    nw, nb = dense.shape
    pere = _arbre_deformant(prep["os"], prep["parent"])
    dominant = np.argmax(dense, axis=1)
    a, b = dominant[aretes[:, 0]], dominant[aretes[:, 1]]
    porte = dense.sum(axis=1) > 0
    contigu = (a == b) | (pere[a] == b) | (pere[b] == a) | ~porte[aretes[:, 0]] | ~porte[aretes[:, 1]]
    frontiere = np.unique(aretes[~contigu].reshape(-1))
    info: dict[str, Any] = {"aretes_non_contigues": int((~contigu).sum()), "sommets_frontiere": int(len(frontiere))}
    if not len(frontiere):
        return None, info
    graphe = coo_matrix((np.concatenate([longueur, longueur]),
                         (np.concatenate([aretes[:, 0], aretes[:, 1]]), np.concatenate([aretes[:, 1], aretes[:, 0]]))),
                        shape=(nw, nw)).tocsr()
    rayon = ETENDUE_DE_LA_TRANSITION * np.maximum(prep["a_l_os"], prep["pas"])
    distance, _, depart = dijkstra(graphe, directed=False, indices=frontiere, min_only=True, return_predecessors=True,
                                   limit=float(rayon[frontiere].max()) * (1.0 + 1e-6))
    bande = np.isfinite(distance) & (distance < rayon[np.maximum(depart, 0)]) & porte
    bande[frontiere] = True
    inconnues = np.flatnonzero(bande)
    rang = np.full(nw, -1, dtype=np.int64)
    rang[inconnues] = np.arange(len(inconnues))
    w = 1.0 / longueur
    diagonale = np.zeros(len(inconnues))
    second = np.zeros((len(inconnues), nb))
    lignes, colonnes, valeurs = [], [], []
    for p, q in ((aretes[:, 0], aretes[:, 1]), (aretes[:, 1], aretes[:, 0])):
        dans = bande[p]
        np.add.at(diagonale, rang[p[dans]], w[dans])
        libre = dans & bande[q]
        lignes.append(rang[p[libre]])
        colonnes.append(rang[q[libre]])
        valeurs.append(-w[libre])
        fixe = dans & ~bande[q]                      # bord de la bande : poids donnés passés au second membre
        np.add.at(second, rang[p[fixe]], w[fixe, None] * dense[q[fixe]])
    # Ancrage infime sur les poids donnés : une composante de la bande sans bord (pièce entière dans la bande) garde
    # les siens, et le système est toujours régulier ; ailleurs il ne change rien à la précision du calcul.
    ancrage = 1e-9 * float(diagonale.mean())
    lignes.append(np.arange(len(inconnues)))
    colonnes.append(np.arange(len(inconnues)))
    valeurs.append(diagonale + ancrage)
    second += ancrage * dense[inconnues]
    laplacien = coo_matrix((np.concatenate(valeurs), (np.concatenate(lignes), np.concatenate(colonnes))),
                           shape=(len(inconnues), len(inconnues))).tocsc()
    utiles = np.flatnonzero((second != 0).any(axis=0) | (dense[inconnues] != 0).any(axis=0))
    solution = splu(laplacien).solve(np.ascontiguousarray(second[:, utiles]))
    nouveau = dense.copy()
    nouveau[np.ix_(inconnues, utiles)] = np.maximum(solution, 0.0)
    somme = nouveau[inconnues].sum(axis=1, keepdims=True)
    nouveau[inconnues] = np.where(somme > 0, nouveau[inconnues] / np.where(somme > 0, somme, 1.0), dense[inconnues])
    info.update({"sommets_bande": int(len(inconnues)), "part_bande": round(len(inconnues) / nw, 4)})
    return nouveau, info


LOIS = {"relative": _transition_relative, "conforme": _transition_conforme,
        "conforme_territoires": _transition_conforme_territoires, "conforme_regions": _transition_conforme_regions,
        "conforme_corrigee": _transition_conforme_corrigee, "conforme_rattachee": _transition_conforme_rattachee,
        "conforme_capsules": _transition_conforme_capsules, "chaleur": _transition_chaleur}


def _distance_de_contact(prep: dict[str, Any]) -> float:
    """Deux surfaces se touchent à moins de cette distance : la définition du juge (`juge_3d.rig`, déplacement
    parasite), max(CONTACT_RELATIF × diagonale, 2 × longueur médiane d'arête)."""
    from juge_3d.solidite import CONTACT_RELATIF

    return max(CONTACT_RELATIF * prep["diag"], 2.0 * prep["pas"])


def _region_emportee(prep: dict[str, Any], composante: np.ndarray, emporte: np.ndarray) -> dict[str, Any] | None:
    """Région qu'une articulation emporte, lue comme le juge la lit (`juge_3d.rig`, déplacement parasite) : sommets
    portant au moins `rig.POIDS_MOBILE` du poids de son sous-arbre, morceaux d'un seul tenant de ces sommets, et
    morceau principal, celui de plus forte masse aire × poids. None si rien n'est emporté."""
    from juge_3d import rig

    aretes, aire = prep["aretes"], prep["aire"]
    nw = len(prep["sommets"])
    mobile = emporte >= rig.POIDS_MOBILE
    if not mobile.any():
        return None
    morceau = rig._composantes(nw, aretes[mobile[aretes[:, 0]] & mobile[aretes[:, 1]]])
    sm = np.flatnonzero(mobile)
    etiquettes, rangs = np.unique(morceau[sm], return_inverse=True)
    principal = int(np.argmax(np.bincount(rangs, weights=aire[sm] * emporte[sm])))
    s_principal = sm[rangs == principal]
    return {"mobile": mobile, "morceau": morceau, "principal": int(etiquettes[principal]),
            "sommets_principal": s_principal, "composante_principale": int(composante[s_principal[0]])}


def _pieces_flottantes(prep: dict[str, Any], composante: np.ndarray, sommets_de: list[np.ndarray],
                       taille: np.ndarray, region: dict[str, Any] | None, contact: float) -> list[int]:
    """Pièces séparées qu'une articulation emporte ENTIÈRES (poids du sous-arbre ≥ `rig.POIDS_MOBILE` partout) à
    plus de `contact` de tout sommet de la région principale qu'elle emporte (`_region_emportee`), pendant que la
    pièce de cette région se plie (n'est pas emportée entière). Une telle pièce ne touche pas ce qui la porterait :
    sous une rotation de l'articulation, elle s'éloigne de tout ce qui l'entoure (définition du déplacement
    parasite du juge)."""
    from scipy.spatial import cKDTree

    if region is None:
        return []
    nc = len(taille)
    c_principal = region["composante_principale"]
    mobiles = np.bincount(composante[region["mobile"]], minlength=nc)
    if mobiles[c_principal] == taille[c_principal]:
        return []                                  # la pièce principale est emportée entière : rien ne se plie
    entieres = [int(c) for c in np.flatnonzero(mobiles == taille) if c != c_principal]
    if not entieres:
        return []
    arbre = cKDTree(prep["sommets"][region["sommets_principal"]])
    return [c for c in entieres if float(arbre.query(prep["sommets"][sommets_de[c]])[0].min()) > contact]


def _ilots_emportes(prep: dict[str, Any], os_sommet: np.ndarray, poids: np.ndarray
                    ) -> tuple[np.ndarray, np.ndarray, int]:
    """Étape 5 ter : la région que chaque articulation emporte est d'un seul tenant sur sa pièce. Un morceau de la
    région emportée séparé du morceau principal par de la surface immobile, sur la même pièce, est un îlot : sous
    une rotation de l'articulation, il bouge loin de ce qui se plie (déplacement parasite). Le poids du sous-arbre
    y est retiré et le reste renormalisé ; il valait moins de `rig.POIDS_MOBILE` sur tout le bord de l'îlot, le
    saut créé y est donc inférieur à ce seuil. Un sommet dont TOUT le poids est dans le sous-arbre passe au porteur
    de l'articulation (son plus proche ancêtre déformant). Articulations prises de la racine aux feuilles."""
    from juge_3d import rig

    parent, os_ = prep["parent"], prep["os"]
    nw, nj = len(prep["sommets"]), len(prep["centres"])
    composante = rig._composantes(nw, prep["aretes"])
    sous_arbre = rig._sous_arbres(parent)[:, :nj]
    est_os = np.zeros(nj, dtype=bool)
    est_os[os_] = True
    os_sommet, poids = os_sommet.copy(), poids.copy()
    retires = 0
    profondeur = _profondeurs(parent)
    for jt in sorted(range(nj), key=lambda j: (int(profondeur[j]), j)):
        dans = sous_arbre[jt, os_sommet] & (poids > 0)
        emporte = (poids * dans).sum(axis=1)
        region = _region_emportee(prep, composante, emporte)
        if region is None:
            continue
        mobile, morceau = region["mobile"], region["morceau"]
        ilot = mobile & (morceau != region["principal"]) & (composante == region["composante_principale"])
        if not ilot.any():
            continue
        porteur = int(parent[jt])
        while porteur >= 0 and not est_os[porteur]:
            porteur = int(parent[porteur])
        idx = np.flatnonzero(ilot)
        reste = poids[idx] * ~dans[idx]
        somme = reste.sum(axis=1)
        vide = somme <= 0
        if porteur < 0:
            # Racine sans porteur : rien ne peut prendre la place du sous-arbre là où il porte tout le poids.
            idx, reste, somme, vide = idx[~vide], reste[~vide], somme[~vide], vide[~vide]
        retires += int(len(idx))
        poids[idx[~vide]] = reste[~vide] / somme[~vide, None]
        os_sommet[idx[vide]] = porteur
        poids[idx[vide]] = 0.0
        poids[idx[vide], 0] = 1.0
    os_sommet = np.where(poids > 0, os_sommet, os_sommet[:, :1])
    return os_sommet, poids, retires


def _finir(prep: dict[str, Any], os_sommet: np.ndarray, poids: np.ndarray) -> dict[str, Any]:
    """Étapes 5 bis et 6 : influence d'un seul tenant, pièces séparées."""
    from juge_3d import rig
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    sommets, aretes, aire, parent = prep["sommets"], prep["aretes"], prep["aire"], prep["parent"]
    os_, etiquette, atteint = prep["os"], prep["etiquette"], prep["atteint"]
    nw, nj = len(sommets), len(prep["centres"])
    os_sommet, poids = os_sommet.copy(), poids.copy()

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
    os_sommet, poids, ilots = _ilots_emportes(prep, os_sommet, poids)

    # 6. Pièces séparées.
    composante = rig._composantes(nw, aretes)
    nc = int(composante.max()) + 1
    aire_c = np.bincount(composante, weights=aire, minlength=nc)
    taille = np.bincount(composante, minlength=nc)
    corps = int(np.argmax(aire_c))
    ordre = np.argsort(composante, kind="stable")
    sommets_de = np.split(ordre, np.cumsum(taille)[:-1])
    rigides: dict[int, dict[str, Any]] = {}

    region, region_atteinte = prep.get("region"), prep.get("region_atteinte")

    def proprietaire(c: int) -> int | None:
        """L'os dont la pièce est la région le long de la surface (la plus grande aire), s'il y en a un."""
        if region is None:
            return None
        s = sommets_de[c][region_atteinte[sommets_de[c]]]
        if not len(s):
            return None
        return int(os_[int(np.argmax(np.bincount(region[s], weights=aire[s], minlength=len(os_))))])

    def lier(c: int, os_proches: np.ndarray, motif: str, par_region: bool = False) -> None:
        # Une pièce liée d'un seul tenant l'est à l'os dont elle est la région le long de la surface quand elle en
        # est une : liée à un ancêtre dont la région est ailleurs, elle serait dominée par un os qu'elle ne touche
        # pas (captation). La remontée 6 bis la fait ensuite monter si elle flotte loin de ce qui se plie.
        b = proprietaire(c) if par_region else None
        if b is None:
            b = _ancetre_commun(os_proches, parent)
        else:
            motif += " ; os choisi : celui dont elle est la région le long de la surface"
        s = sommets_de[c]
        os_sommet[s] = b
        poids[s] = 0.0
        poids[s, 0] = 1.0
        rigides[c] = {"os": int(b), "motif": motif, "part_aire": float(aire_c[c] / (aire_c.sum() or 1.0))}

    dominant = os_sommet[:, 0].copy()
    for c in np.unique(composante[~atteint]):
        lier(int(c), os_[etiquette[sommets_de[c]]],
             "aucune attache visible : liée à l'ancêtre commun des os les plus proches", par_region=True)
    sous_arbre = rig._sous_arbres(parent)[:, :nj]                         # [j, i] : i dans le sous-arbre de j
    est_os = np.zeros(nj, dtype=bool)
    est_os[os_] = True
    contact = _distance_de_contact(prep)
    # Chaque passe ne fait que monter des pièces dans l'arbre : au plus une passe par pièce et par niveau.
    for _ in range(nc + nj):
        change = False
        for jt in range(nj):
            emporte = np.zeros(nw)
            for k in range(INFLUENCES):
                emporte += sous_arbre[jt, os_sommet[:, k]] * poids[:, k]
            region_jt = _region_emportee(prep, composante, emporte)
            if region_jt is None:
                continue
            # La pièce principale est celle du morceau principal de la région emportée, comme le juge la lit.
            principale = region_jt["composante_principale"]
            mobiles = np.bincount(composante, weights=region_jt["mobile"].astype(float), minlength=nc)
            for c in np.flatnonzero((mobiles > 0) & (mobiles < taille)):
                if c in (principale, corps) or int(c) in rigides:
                    continue
                lier(int(c), dominant[sommets_de[c]], "découpée par une articulation qui se plie ailleurs : liée "
                                                      "d'un seul tenant à l'ancêtre commun des os qui la dominent",
                     par_region=True)
                change = True
            # 6 bis. Pièce emportée entière, à distance de ce qui se plie : elle remonte au porteur de l'articulation.
            for c in _pieces_flottantes(prep, composante, sommets_de, taille, region_jt, contact):
                if c == corps:
                    continue
                porteur = int(parent[jt])
                while porteur >= 0 and not est_os[porteur]:
                    porteur = int(parent[porteur])
                if porteur < 0:
                    continue
                lier(int(c), np.array([porteur]), "emportée entière par une articulation dont elle ne touche pas la "
                                                  "région qui se plie : liée d'un seul tenant au porteur de "
                                                  "cette articulation")
                change = True
        if not change:
            break
    return {"os": os_sommet, "poids": poids, "atteint": atteint, "rigides": rigides,
            "sans_attache": [int(b) for b in os_[prep["appuis_valides"] == 0]], "os_deformants": os_,
            "composantes": nc, "pas": prep["pas"], "sommets_d_ilots_emportes": ilots}


def _poids_geodesiques(sommets: np.ndarray, faces: np.ndarray, centres: np.ndarray, parent: np.ndarray,
                       deformants: np.ndarray, rang: np.ndarray, loi: str = "relative",
                       parametre: float | None = None) -> dict[str, Any]:
    """Poids de chaque sommet soudé : (nw, 4) os, (nw, 4) poids, et ce qui a été décidé, pour la loi nommée."""
    prep = _preparer(sommets, faces, centres, parent, deformants, rang)
    return _finir(prep, *LOIS[loi](prep, parametre))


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


def _pire_en_echec(bilan: dict[str, Any]) -> float:
    """Le plus grand rapport au seuil parmi les contrôles en échec (0 si tout tient ; infini si un contrôle en échec
    n'a pas pu être mesuré) : le pire défaut que le fichier livrerait."""
    pire = 0.0
    for l in bilan["controles"]:
        if not l["respecte"]:
            r = l["rapport_au_seuil"]
            pire = max(pire, float("inf") if r is None else float(r))
    return pire


def _rapports(bilan: dict[str, Any]) -> dict[str, float]:
    """{contrôle: rapport au seuil} d'un bilan ; un contrôle non mesurable vaut l'infini."""
    return {l["controle"]: float("inf") if l["rapport_au_seuil"] is None else float(l["rapport_au_seuil"])
            for l in bilan["controles"]}


def _egaux(a: float, b: float) -> bool:
    return a == b or (bool(np.isfinite(a) and np.isfinite(b))
                      and abs(a - b) <= TOLERANCE_COMPARAISON * max(1.0, abs(a)))


def _reculs(avant: dict[str, Any], apres: dict[str, Any]) -> list[tuple[str, float, float]]:
    """Garde par contrôle : (contrôle, rapport d'avant, rapport d'après) de chaque contrôle que `apres` fait grandir
    au-delà de max(1, son rapport d'avant). Un contrôle qui tenait peut s'approcher de son seuil, jamais le passer ;
    un contrôle déjà en échec ne grandit pas. Non mesurable avant : aucun plafond ; non mesurable après alors qu'il
    l'était : un recul."""
    a_par = _rapports(avant)
    sortie = []
    for c, b in _rapports(apres).items():
        a = a_par.get(c)
        if a is None:
            continue
        plafond = max(1.0, a)
        if b > plafond and not _egaux(b, plafond):
            sortie.append((c, a, b))
    return sortie


def _vecteur(bilan: dict[str, Any]) -> list[float]:
    """Rapports au seuil de tous les contrôles, triés du plus grand au plus petit."""
    return sorted(_rapports(bilan).values(), reverse=True)


def _plus_petit(a: list[float], b: list[float]) -> bool | None:
    """Ordre lexicographique de deux vecteurs triés (`_vecteur`) : True si `b` est plus petit, False s'il est plus
    grand, None s'ils sont égaux à la tolérance près."""
    for x, y in zip(a, b):
        if not _egaux(x, y):
            return y < x
    return None


def _meilleur(avant: dict[str, Any], apres: dict[str, Any]) -> bool:
    """`apres` remplace-t-il `avant` ? Deux lois, mesurées le 28/11/2026 sur 12 morphologies construites et trois
    livraisons du banc :
    1. une GARDE PAR CONTRÔLE (`_reculs`) : aucun contrôle ne grandit au-delà de max(1, son rapport d'origine). Un
       veto sur le seul pire contrôle laissait grandir un contrôle déjà en échec tant qu'un plus grand reculait
       (jupe et cheveux sur un trapu : retournés 2,79 → 6,23 fois le seuil) ; un comptage des échecs laissait un
       défaut devenir pire que tout l'origine (un bras qui coule dans une cape, p99 21 → 67, accepté parce que trois
       autres contrôles passaient).
    2. puis le VECTEUR des rapports au seuil trié du plus grand au plus petit (`_vecteur`), plus petit dans l'ordre
       lexicographique : le pire défaut d'abord, puis le suivant, puis les marges des contrôles qui tiennent.
    Un fichier qui tient déjà tous ses contrôles (un rig professionnel) n'est remplacé que si AUCUN contrôle ne
    recule : la marge gagnée sur l'un ne paie jamais une marge perdue sur un autre."""
    if int(avant["echecs"]) == 0:
        if int(apres["echecs"]) != 0:
            return False
        rapports_avant = {l["controle"]: l["rapport_au_seuil"] for l in avant["controles"]}
        for l in apres["controles"]:
            a, b = rapports_avant.get(l["controle"]), l["rapport_au_seuil"]
            if a is None or b is None:
                if b is None and a is not None:
                    return False
                continue
            if b > a + TOLERANCE_COMPARAISON * max(1.0, abs(a)):
                return False
    if _reculs(avant, apres):
        return False
    return _plus_petit(_vecteur(avant), _vecteur(apres)) is True


def _motif_de_refus(avant: dict[str, Any], apres: dict[str, Any]) -> str:
    """Pourquoi `apres` ne remplace pas `avant`, dans les termes de `_meilleur`."""
    reculs = _reculs(avant, apres)
    if reculs:
        return "contrôle(s) au-delà de max(1, rapport d'origine) : " + ", ".join(
            "%s %.4g → %.4g" % r for r in reculs)
    return ("vecteur des rapports au seuil non plus petit (du plus grand au plus petit : %s → %s)"
            % ("/".join("%.4g" % x for x in _vecteur(avant)), "/".join("%.4g" % x for x in _vecteur(apres))))


def _prefere(origine: dict[str, Any], tenant: dict[str, Any], candidat: dict[str, Any]) -> bool:
    """Entre deux candidats : celui qui peut remplacer l'origine d'abord (`_meilleur`), puis le plus petit vecteur
    trié des rapports au seuil ; à égalité, le tenant reste."""
    admis_t, admis_c = _meilleur(origine, tenant), _meilleur(origine, candidat)
    if admis_t != admis_c:
        return admis_c
    return _plus_petit(_vecteur(tenant), _vecteur(candidat)) is True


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


def recalculer(source: str | Path, sortie: str | Path | None = None,
               candidats: tuple[tuple[str, float | None], ...] | None = None,
               dossier_candidats: str | Path | None = None) -> dict[str, Any]:
    """Recalcule les poids de peau de `source` pour le même squelette ; écrit `sortie` (ou remplace `source`)
    seulement si le rig mesuré est meilleur. Plusieurs lois candidates (`CANDIDATS`) sont calculées sur la même
    préparation (attaches, cœurs, distances le long de la surface) ; chacune est écrite et MESURÉE par le juge, la
    meilleure mesure l'emporte, et elle ne remplace le fichier que si elle est meilleure que l'origine. Rend ce
    qui a été fait, la mesure de chaque candidat, les mesures avant et après, et le motif quand rien ne l'a été.
    Ne lève jamais d'exception sur un fichier : le motif est rendu. `dossier_candidats` (diagnostic) y garde une
    copie du fichier de chaque candidat, `<nom>.<loi>.glb`, qu'il ait gagné ou non."""
    import copy
    import shutil

    from monde import animation_gltf
    from juge_3d import rig

    debut = time.monotonic()
    source = Path(source)
    cible = Path(sortie) if sortie else source
    candidats = tuple(candidats or CANDIDATS)
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(source), "sortie": None, "modifie": False,
                               "limites": []}
    if source.suffix.lower() != ".glb" or not source.is_file():
        rapport["motif"] = "seul un fichier GLB existant est réparé"
        return rapport
    inconnues = [loi for loi, _ in candidats if loi not in LOIS]
    if inconnues:
        rapport["motif"] = "loi(s) inconnue(s) : %s (connues : %s)" % (", ".join(inconnues), ", ".join(LOIS))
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
    bilan_avant = _bilan(avant)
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
        if not utilise.all():
            from scipy.spatial import cKDTree

            _, plus_proche = cKDTree(sommets).query(statique[premier[~utilise]])
            compact[~utilise] = plus_proche
        debut_calcul = time.monotonic()
        rang_nom = np.empty(nj, dtype=np.int64)
        rang_nom[sorted(range(nj), key=lambda i: (lu["noms"][i], i))] = np.arange(nj)
        prep = _preparer(sommets, compact[faces], lu["centres"], lu["parent"], deformants, rang_nom)
        duree_preparation = time.monotonic() - debut_calcul
    except Exception as erreur:  # noqa: BLE001 - un calcul qui échoue laisse le fichier intact et le dit
        rapport["motif"] = "calcul interrompu, fichier laissé intact : %s: %s" % (type(erreur).__name__, erreur)
        return rapport
    noms = lu["noms"]
    essais: list[dict[str, Any]] = []
    meilleur: dict[str, Any] | None = None
    cible.parent.mkdir(parents=True, exist_ok=True)
    def ecrire_et_mesurer(essai: dict[str, Any], calcul: dict[str, Any], suffixe: str | None) -> str | None:
        """Écrit les poids soudés `calcul` dans une copie du document, la mesure ; rend le fichier provisoire s'il
        est mesurable (`essai["bilan"]`), sinon l'efface et rend None. `suffixe` : copie de diagnostic."""
        descripteur, provisoire = tempfile.mkstemp(dir=str(cible.parent), prefix=cible.stem + ".",
                                                   suffix=".provisoire.glb")
        os.close(descripteur)
        try:
            os_brut, poids_brut = calcul["os"][compact[inverse]], calcul["poids"][compact[inverse]]
            # Chaque candidat écrit dans sa propre copie du document : l'origine lue reste intacte pour le suivant.
            copie = dict(lu, gltf=copy.deepcopy(lu["gltf"]), binaire=bytearray(lu["binaire"]),
                         prims=[dict(p) for p in lu["prims"]])
            for p_copie in copie["prims"]:
                m = p_copie["prim"]
                p_copie["brut"] = copie["gltf"]["meshes"][m["maillage"]]["primitives"][m["primitive"]]
            ecrit = _ecrire_poids(copie, os_brut, poids_brut)
            essai["calcul"] = {
                "sommets_fichier": int(len(statique)), "sommets_soudes": int(len(sommets)), "faces": int(len(faces)),
                "composantes": calcul["composantes"], "os_deformants": int(len(calcul["os_deformants"])),
                "os_sans_attache": [noms[b] for b in calcul["sans_attache"]],
                "pieces_liees_d_un_seul_tenant": [{"os": noms[v["os"]], "part_aire": round(v["part_aire"], 6),
                                                   "motif": v["motif"]} for v in calcul["rigides"].values()],
                "part_sommets_atteints_par_la_surface": round(float(calcul["atteint"].mean()), 6),
                "sommets_d_ilots_emportes_rattaches": calcul["sommets_d_ilots_emportes"],
                "largeur_relative": LARGEUR_RELATIVE, "influences": INFLUENCES,
                "duree_s": round(time.monotonic() - essai.pop("_t0") + duree_preparation, 2), **ecrit}
            animation_gltf._ecrire(Path(provisoire), copie["gltf"], copie["binaire"])
            del copie
            if dossier_candidats and suffixe:
                Path(dossier_candidats).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(provisoire, Path(dossier_candidats) / ("%s.%s.glb" % (source.stem, suffixe)))
            apres = rig.mesurer(provisoire)
            essai["apres"] = resume(apres)
            if not apres.get("mesurable"):
                essai["motif"] = "rig non mesurable après réparation : %s" % apres.get("motif")
            else:
                essai["bilan"] = _bilan(apres)
                return provisoire
        except Exception:
            if os.path.exists(provisoire):
                os.unlink(provisoire)
            raise
        os.unlink(provisoire)
        return None

    for loi, parametre in candidats:
        essai: dict[str, Any] = {"loi": loi, "parametre": parametre}
        essais.append(essai)
        provisoire = None
        garde = False
        try:
            essai["_t0"] = time.monotonic()
            calcul = _finir(prep, *LOIS[loi](prep, parametre))
            provisoire = ecrire_et_mesurer(essai, calcul, loi)
            if provisoire is not None and (meilleur is None
                                           or _prefere(bilan_avant, meilleur["bilan"], essai["bilan"])):
                if meilleur is not None and os.path.exists(meilleur["provisoire"]):
                    os.unlink(meilleur["provisoire"])
                meilleur = dict(essai, provisoire=provisoire, soudes=(calcul["os"], calcul["poids"]))
                garde = True
            del calcul
        except Exception as erreur:  # noqa: BLE001 - un candidat qui échoue est rapporté, les autres continuent
            essai["motif"] = "candidat interrompu : %s: %s" % (type(erreur).__name__, erreur)
        finally:
            essai.pop("_t0", None)
            if not garde and provisoire is not None and os.path.exists(provisoire):
                os.unlink(provisoire)
    # Bande harmonique (`_bande_harmonique`), essayée APRÈS les lois sur le jeu qu'elles livrent (le meilleur candidat
    # s'il est admis contre l'origine, sinon l'origine) : elle ne réécrit que les bandes autour des frontières entre
    # os non contigus, et n'est gardée que si la même mesure l'admet contre l'origine et la préfère au tenant.
    admis_lois = meilleur is not None and _meilleur(bilan_avant, meilleur["bilan"])
    essai_bande: dict[str, Any] = {"loi": "bande_harmonique", "base": meilleur["loi"] if admis_lois else "origine",
                                   "retenue": False}
    provisoire_bande = None
    try:
        essai_bande["_t0"] = time.monotonic()
        if admis_lois:
            base = _dense(prep, *meilleur["soudes"])
        else:
            representant = premier[utilise]
            base = _dense(prep, j_origine[representant], w_origine[representant])
        poids_bande, info = _bande_harmonique(prep, base)
        del base
        essai_bande.update(info)
        if poids_bande is None:
            essai_bande["motif"] = "aucune frontière entre os non contigus"
        else:
            calcul = _finir(prep, *_quatre_influences(poids_bande, prep["os"], np.ones(len(poids_bande), dtype=bool)))
            del poids_bande
            provisoire_bande = ecrire_et_mesurer(essai_bande, calcul, None)
            del calcul
            if provisoire_bande is not None:
                essai_bande["admis"] = _meilleur(bilan_avant, essai_bande["bilan"])
                if essai_bande["admis"] and (not admis_lois
                                             or _prefere(bilan_avant, meilleur["bilan"], essai_bande["bilan"])):
                    essai_bande["retenue"] = True
                elif not essai_bande["admis"]:
                    essai_bande["motif"] = _motif_de_refus(bilan_avant, essai_bande["bilan"])
                else:
                    essai_bande["motif"] = "admise, mais le vecteur des rapports du tenant est plus petit"
    except Exception as erreur:  # noqa: BLE001 - la passe qui échoue est rapportée, le tenant reste
        essai_bande["motif"] = "bande interrompue : %s: %s" % (type(erreur).__name__, erreur)
    finally:
        essai_bande.pop("_t0", None)
    if meilleur is not None:
        meilleur.pop("soudes", None)
    if essai_bande["retenue"]:
        if meilleur is not None and os.path.exists(meilleur["provisoire"]):
            os.unlink(meilleur["provisoire"])
        meilleur = dict(essai_bande, loi=essai_bande["base"] if admis_lois else "origine",
                        parametre=meilleur["parametre"] if admis_lois else None, provisoire=provisoire_bande)
    elif provisoire_bande is not None and os.path.exists(provisoire_bande):
        os.unlink(provisoire_bande)
    rapport["bande_harmonique"] = {k: v for k, v in essai_bande.items() if k not in ("bilan", "calcul")}
    if "bilan" in essai_bande:
        rapport["bande_harmonique"]["rapports_au_seuil"] = {l["controle"]: l["rapport_au_seuil"]
                                                            for l in essai_bande["bilan"]["controles"]}
    rapport["candidats"] = [{"loi": e["loi"], "parametre": e["parametre"], "motif": e.get("motif"),
                             "echecs": e["bilan"]["echecs"] if "bilan" in e else None,
                             "depassement_total": round(e["bilan"]["depassement_total"], 6) if "bilan" in e else None,
                             "somme_des_rapports": round(e["bilan"]["somme_des_rapports"], 6) if "bilan" in e else None,
                             "manques": [l["controle"] for l in e["bilan"]["controles"] if not l["respecte"]]
                             if "bilan" in e else None,
                             "rapports_au_seuil": {l["controle"]: l["rapport_au_seuil"]
                                                   for l in e["bilan"]["controles"]} if "bilan" in e else None,
                             "admis": _meilleur(bilan_avant, e["bilan"]) if "bilan" in e else None,
                             "apres": e.get("apres")} for e in essais]
    try:
        if meilleur is None:
            rapport["motif"] = "aucun candidat mesurable : fichier d'origine gardé (%s)" % "; ".join(
                str(e.get("motif")) for e in essais)
        else:
            loi_retenue = {"loi": meilleur["loi"], "parametre": meilleur["parametre"]}
            if meilleur.get("retenue"):
                loi_retenue["bande_harmonique"] = True
            rapport.update({"loi_retenue": loi_retenue,
                            "calcul": meilleur["calcul"], "apres": meilleur["apres"],
                            "controles": {"avant": bilan_avant, "apres": meilleur["bilan"]}})
            if not _meilleur(bilan_avant, meilleur["bilan"]):
                b = meilleur["bilan"]
                rapport["motif"] = ("mesure d'après non meilleure (%s ; pire contrôle en échec %.4g → %.4g fois son "
                                    "seuil, échecs %d → %d) : fichier d'origine gardé"
                                    % (_motif_de_refus(bilan_avant, b), _pire_en_echec(bilan_avant),
                                       _pire_en_echec(b), bilan_avant["echecs"], b["echecs"]))
                if bilan_avant["echecs"] == 0:
                    avant_par = {l["controle"]: l["rapport_au_seuil"] for l in bilan_avant["controles"]}
                    reculs = ["%s %.4g → %.4g" % (l["controle"], avant_par[l["controle"]], l["rapport_au_seuil"])
                              for l in b["controles"] if l["rapport_au_seuil"] is not None
                              and avant_par.get(l["controle"]) is not None
                              and l["rapport_au_seuil"] > avant_par[l["controle"]] + TOLERANCE_COMPARAISON]
                    if reculs:
                        rapport["motif"] += " ; l'origine tient tous ses contrôles et celui-ci recule (rapport au " \
                                            "seuil) : " + ", ".join(reculs)
            else:
                os.replace(meilleur["provisoire"], cible)
                rapport.update({"modifie": True, "sortie": str(cible)})
    except Exception as erreur:  # noqa: BLE001 - le remplacement échoue : l'origine reste intacte
        rapport["motif"] = "remplacement interrompu, fichier d'origine gardé : %s: %s" % (type(erreur).__name__, erreur)
    finally:
        if meilleur is not None and os.path.exists(meilleur["provisoire"]):
            os.unlink(meilleur["provisoire"])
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


# --------------------------------------------------------------------------- localisation (diagnostic)

FACE_A_FACE = -0.5                # deux nappes se font face quand leurs normales font plus de 120° (définition)
MARGE_SUR_LA_BORNE = 2.0          # définition : une transition est « plus raide que la géométrie ne l'impose » au-delà
                                  # de deux fois la pente minimale du chemin qui la traverse (diagnostic seulement)
SEUIL_DIAGNOSTIC = 0.75           # repli si le registre des seuils est illisible : seuil de base du contrôle
                                  # rig.epreuve_etirement_median (`juge_3d.controles`) ; sinon le seuil en vigueur


def _maillage_du_juge(source: Path) -> dict[str, Any]:
    """Maillage soudé, poids et repères lus EXACTEMENT comme `juge_3d.rig` les lit (mêmes sommets, mêmes arêtes,
    même pose de liaison), pour que chaque grandeur localisée ici soit celle que le juge agrège."""
    from juge_3d import rig

    lu = rig._lire(Path(source))
    nj = len(lu["noms"])
    statique, faces_brutes = lu["statique"], lu["faces"]
    j, w, lie = lu["articulation"], lu["poids"], lu["lie_liaison"]
    repos_fichier = np.einsum("nk,nkd->nd", w, lie)
    affiche_fichier = np.einsum("nk,nkd->nd", w, lu["lie"])
    premier, inverse = rig._souder(statique, float(np.linalg.norm(np.ptp(statique, axis=0))) * rig.SOUDURE_RELATIVE)
    faces = inverse[faces_brutes]
    faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])]
    faces = faces[(w[premier].sum(axis=1) > 0)[faces].all(axis=1)]
    utilises = np.unique(faces)
    compact = np.full(len(premier), -1, dtype=np.int64)
    compact[utilises] = np.arange(len(utilises))
    faces, premier = compact[faces], premier[utilises]
    repos = repos_fichier[premier]
    t = repos[faces]
    aire_f = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    nw = len(premier)
    aretes, _, face_aretes = rig._aretes_et_incidence(faces, nw)
    longueur = np.linalg.norm(repos[aretes[:, 0]] - repos[aretes[:, 1]], axis=1)
    j_s, w_s = j[premier], w[premier]
    total = rig._total_par_articulation(j_s, w_s, nj)
    centres = lu["reperes_liaison"][:, :3, 3]
    profondeur = _profondeurs(lu["parent"])
    rang = np.empty(nj + 1, dtype=np.int64)
    rang[sorted(range(nj), key=lambda i: (lu["noms"][i], int(profondeur[i]), i))] = np.arange(nj)
    rang[nj] = nj
    centres_sentinelle = np.vstack([centres, np.zeros((1, 3))])
    dominant = rig._dominant(total, j_s, repos, centres_sentinelle, rang)
    return {"noms": lu["noms"], "rang": rang, "dominant": dominant, "pondere": w_s.sum(axis=1) > 0, "parent": lu["parent"], "reperes": lu["reperes"],
            "reperes_liaison": lu["reperes_liaison"], "centres": lu["reperes_liaison"][:, :3, 3],
            "repos": repos, "affiche": affiche_fichier[premier], "faces": faces, "aretes": aretes,
            "face_aretes": face_aretes, "aire_face": aire_f,
            "aire_sommet": np.bincount(faces.reshape(-1), weights=np.repeat(aire_f / 3.0, 3), minlength=nw),
            "aire_arete": np.bincount(face_aretes.reshape(-1), weights=np.repeat(aire_f / 3.0, 3),
                                      minlength=len(aretes)),
            "longueur": longueur, "diagonale": float(np.linalg.norm(np.ptp(repos, axis=0))),
            "pas": float(np.median(longueur)) if len(longueur) else 0.0, "j_s": j_s, "w_s": w_s, "lie_s": lie[premier],
            "total": total, "sous_arbres": rig._sous_arbres(lu["parent"]),
            "composante": rig._composantes(nw, aretes)}


def _queue_de_l_epreuve(m: dict[str, Any], jt: int) -> dict[str, Any]:
    """L'épreuve de l'articulation `jt` refaite comme le juge la fait (mêmes douze rotations, même masse d'arête) ;
    rend la pire épreuve, son 99e centile et les arêtes de sa queue (étirement au moins égal au centile)."""
    from juge_3d import rig

    repos, aretes, faces = m["repos"], m["aretes"], m["faces"]
    masque = m["sous_arbres"][jt][m["j_s"]]
    ws = (m["w_s"] * masque).sum(axis=1)
    c = m["centres"][jt]
    qrel = np.einsum("nk,nkd->nd", m["w_s"] * masque, m["lie_s"]) - ws[:, None] * c
    l0 = m["longueur"]
    deforme_s = ~((ws <= rig.PRECISION_POIDS) | (np.abs(ws - 1.0) <= rig.PRECISION_POIDS))
    bouge = ws > rig.PRECISION_POIDS
    wa, wb = ws[aretes[:, 0]], ws[aretes[:, 1]]
    arete_mobile = bouge[aretes[:, 0]] | bouge[aretes[:, 1]]
    arete_deforme = (deforme_s[aretes[:, 0]] | deforme_s[aretes[:, 1]] | (np.abs(wa - wb) > rig.PRECISION_POIDS)) \
        & (l0 > 0)
    wf = ws[faces]
    face_deforme = deforme_s[faces].any(axis=1) | ((wf.max(axis=1) - wf.min(axis=1)) > rig.PRECISION_POIDS)
    idx_a, idx_f = np.flatnonzero(arete_deforme), np.flatnonzero(face_deforme)
    masse_nulle = float(m["aire_arete"][arete_mobile & ~arete_deforme].sum())
    rang_a = np.full(len(aretes), -1, dtype=np.int64)
    rang_a[idx_a] = np.arange(len(idx_a))
    des_faces = rang_a[m["face_aretes"][idx_f]].reshape(-1)
    utile = des_faces >= 0
    ea, eb = aretes[idx_a, 0], aretes[idx_a, 1]
    d_repos, d_q = repos[ea] - repos[eb], qrel[ea] - qrel[eb]
    tri = faces[idx_f]
    coin_repos, coin_q = repos[tri] - c, qrel[tri]
    axes = rig._orthonorme(m["reperes_liaison"][jt][:3, :3])
    pire, retournes = None, None
    for k in range(3):
        for angle in rig.ANGLES_DEG:
            for signe in (1.0, -1.0):
                r = rig._rotation(axes[:, k], np.radians(signe * angle)) - np.eye(3)
                coin = coin_repos + coin_q @ r.T
                a1f = 0.5 * np.linalg.norm(np.cross(coin[:, 1] - coin[:, 0], coin[:, 2] - coin[:, 0]), axis=1)
                d = d_repos + d_q @ r.T
                etirement = np.abs(np.linalg.norm(d, axis=1) / l0[idx_a] - 1.0)
                masse = np.bincount(des_faces[utile], weights=np.repeat(a1f / 3.0, 3)[utile], minlength=len(idx_a))
                e99 = rig._queue_ponderee(etirement, masse, 0.01, masse_nulle) if len(idx_a) else 0.0
                if pire is None or e99 > pire["p99"]:
                    pire = {"p99": e99, "axe": k, "angle": signe * angle, "etirement": etirement, "masse": masse}
                n1 = np.cross(coin[:, 1] - coin[:, 0], coin[:, 2] - coin[:, 0])
                n0 = np.cross(coin_repos[:, 1] - coin_repos[:, 0], coin_repos[:, 2] - coin_repos[:, 0])
                retourne = np.einsum("ij,ij->i", n0, n1) < 0
                a0 = 0.5 * np.linalg.norm(n0, axis=1)
                part = float(a0[retourne].sum())
                if retournes is None or part > retournes["aire"]:
                    retournes = {"aire": part, "axe": k, "angle": signe * angle, "faces": idx_f[retourne]}
    queue = pire["etirement"] >= pire["p99"] if pire["p99"] > 0 else np.zeros(len(idx_a), dtype=bool)
    aire_region = float(m["aire_face"][(ws[faces] > rig.PRECISION_POIDS).any(axis=1)].sum()) or 1.0
    return {"p99": float(pire["p99"]), "axe": pire["axe"], "angle_deg": pire["angle"], "ws": ws,
            "retournes": {"part": retournes["aire"] / aire_region, "axe": retournes["axe"],
                          "angle_deg": retournes["angle"], "faces": retournes["faces"]},
            "aretes_queue": idx_a[queue], "etirement_queue": pire["etirement"][queue],
            "masse_queue": pire["masse"][queue]}


def _appuis(m: dict[str, Any], deformants: np.ndarray, segments: dict[int, list[tuple[np.ndarray, np.ndarray]]],
            etiquette: np.ndarray, os_: np.ndarray) -> dict[int, np.ndarray]:
    """Sommets d'appui de chaque os : le plus proche de chaque point pris au quart, à la moitié et aux trois quarts
    de chacun de ses segments (les points du juge, `rig.FRACTIONS_DU_SEGMENT`), gardé s'il voit cet os (l'os le plus
    proche de lui dans l'espace est bien celui-là)."""
    from juge_3d import rig
    from scipy.spatial import cKDTree

    arbre = cKDTree(m["repos"])
    rang = {int(b): k for k, b in enumerate(os_)}
    appuis = {}
    for b in os_:
        points = np.array([a + f * (c - a) for a, c in segments[int(b)] for f in rig.FRACTIONS_DU_SEGMENT])
        distances, _ = arbre.query(points)
        # Ex aequo compris : sur une section symétrique (anneau autour de l'os), tous les sommets de l'anneau sont
        # « le plus proche ». N'en garder qu'un laissait l'arrondi de la machine choisir lequel, et la borne Φ qui
        # en découle variait d'une machine à l'autre (2,095 attendu, 2,424 mesuré sur macOS arm64 le 06/12/2026).
        tolerance = 1e-9 * float(m.get("diagonale") or 1.0) + 1e-12
        proches = np.unique(np.concatenate([np.asarray(arbre.query_ball_point(p, d * (1.0 + 1e-9) + tolerance),
                                                       dtype=np.int64)
                                            for p, d in zip(points, distances)]))
        appuis[int(b)] = proches[etiquette[proches] == rang[int(b)]]
    return appuis


def _parente(parent: np.ndarray, a: int, b: int) -> str:
    """Lien de b vu de a dans la hiérarchie : « même », « parent », « enfant », « ancêtre », « descendant » ou
    « sans lien » (aucun n'est l'ancêtre de l'autre : un mélange entre eux ne suit aucune articulation)."""
    if a == b:
        return "même"
    if int(parent[a]) == b:
        return "parent"
    if int(parent[b]) == a:
        return "enfant"
    x = int(parent[a])
    while x >= 0:
        if x == b:
            return "ancêtre"
        x = int(parent[x])
    x = int(parent[b])
    while x >= 0:
        if x == a:
            return "descendant"
        x = int(parent[x])
    return "sans lien"


def _decrire_lieu(m: dict[str, Any], sommets: np.ndarray, masses: np.ndarray) -> dict[str, Any]:
    """OÙ se trouve un ensemble de sommets : les articulations dont le centre (pose de liaison) est le plus proche,
    en parts de la masse donnée, et la part portée par une pièce de surface séparée du corps (la composante connexe
    de plus grande aire)."""
    from scipy.spatial import cKDTree

    if "_arbre_centres" not in m:
        m["_arbre_centres"] = cKDTree(m["centres"])
        aire_c = np.bincount(m["composante"], weights=m["aire_sommet"])
        m["_corps"] = int(np.argmax(aire_c))
        m["_aire_piece"] = aire_c / (float(aire_c.sum()) or 1.0)
    total = float(masses.sum()) or 1.0
    _, proche = m["_arbre_centres"].query(m["repos"][sommets])
    par = np.bincount(proche, weights=masses, minlength=len(m["centres"]))
    pieces = m["composante"][sommets]
    hors_corps = pieces != m["_corps"]
    return {"articulations_les_plus_proches": [{"articulation": m["noms"][int(b)], "part": round(float(par[b]) / total, 4)}
                                               for b in np.argsort(-par)[:3] if par[b] > 0],
            "part_sur_une_piece_separee": round(float(masses[hors_corps].sum()) / total, 4),
            "pieces_separees": [{"piece": int(c), "part_aire_de_la_piece": round(float(m["_aire_piece"][c]), 6)}
                                for c in np.unique(pieces[hors_corps])[:5]]}


def _deux_plus_forts(m: dict[str, Any], sommets: np.ndarray, masses: np.ndarray) -> list[dict[str, Any]]:
    """Paires (os le plus fort, second) sur des sommets, en parts de la masse, avec leur lien de parenté : un
    mélange entre deux os sans lien se déchire sous toute rotation de l'un des deux."""
    nj = len(m["noms"])
    tri = np.argsort(-m["total"][sommets], axis=1)
    premier = m["j_s"][sommets, tri[:, 0]]
    second = np.where(m["total"][sommets, tri[:, 1]] > 0, m["j_s"][sommets, tri[:, 1]], nj) \
        if tri.shape[1] > 1 else np.full(len(sommets), nj)
    cle = premier * (nj + 1) + second
    valeurs, rangs = np.unique(cle, return_inverse=True)
    par = np.bincount(rangs, weights=masses)
    total = float(masses.sum()) or 1.0
    sortie = []
    for k in np.argsort(-par)[:4]:
        a, b = divmod(int(valeurs[k]), nj + 1)
        sortie.append({"os": m["noms"][a], "second": m["noms"][b] if b < nj else None,
                       "parente": _parente(m["parent"], a, b) if b < nj else None,
                       "part": round(float(par[k]) / total, 4)})
    return sortie


def _parasite_de_l_articulation(m: dict[str, Any], jt: int, ws: np.ndarray, contact: float) -> dict[str, Any]:
    """Le déplacement parasite de l'articulation `jt` découpé comme le juge le découpe (`juge_3d.rig`, épreuve) :
    morceaux de la région emportée (ws ≥ POIDS_MOBILE) séparés de son morceau principal, rangés par cas (même pièce,
    pièce séparée emportée en partie, pièce séparée emportée entière à distance), avec leur aire, leur lieu, et la
    borne |q|·2 sin(θ/2) de leur déplacement à 60° (|q| : distance au centre, pondérée par ws comme la pose)."""
    from juge_3d import rig
    from scipy.spatial import cKDTree

    nw = len(m["repos"])
    aretes, aire_v, composante = m["aretes"], m["aire_sommet"], m["composante"]
    aire_totale = float(aire_v.sum()) or 1.0
    mobile = ws >= rig.POIDS_MOBILE
    sm = np.flatnonzero(mobile)
    if not len(sm):
        return {"morceaux": []}
    morceau = rig._composantes(nw, aretes[mobile[aretes[:, 0]] & mobile[aretes[:, 1]]])
    etiquettes, rangs = np.unique(morceau[sm], return_inverse=True)
    principal = int(np.argmax(np.bincount(rangs, weights=aire_v[sm] * ws[sm])))
    taille = np.bincount(composante, minlength=int(composante.max()) + 1)
    mobiles = np.bincount(composante[sm], minlength=len(taille))
    c_principal = int(composante[sm[rangs == principal][0]])
    entiere_principale = mobiles[c_principal] == taille[c_principal]
    arbre = cKDTree(m["repos"][sm[rangs == principal]])
    s_principal = sm[rangs == principal]
    masse_principale = float((aire_v[s_principal] * ws[s_principal]).sum())
    # Ce qu'une articulation peut emporter sur une pièce sans emporter la région d'un os hors de son sous-arbre :
    # l'aire de cette pièce dans les régions (partition du juge) des os de son sous-arbre, à ws = 1. Si elle pèse
    # moins que le morceau principal, ce morceau reste second quels que soient les poids de la pièce.
    proche = m.get("_proche")
    dans_regions = (proche >= 0) & m["sous_arbres"][jt][np.maximum(proche, 0)] if proche is not None else None
    masque = m["sous_arbres"][jt][m["j_s"]]
    q = np.einsum("nk,nkd->nd", m["w_s"] * masque, m["lie_s"]) - ws[:, None] * m["centres"][jt]
    morceaux = []
    for k in range(len(etiquettes)):
        if k == principal:
            continue
        s = sm[rangs == k]
        c = int(composante[s[0]])
        if c == c_principal:
            cas = "meme_piece"
        elif mobiles[c] < taille[c]:
            cas = "piece_separee_en_partie"
        else:
            ecart = float(arbre.query(m["repos"][s])[0].min())
            if entiere_principale or ecart <= contact:
                continue                                  # porté par ce qu'il touche : pas parasite pour le juge
            cas = "piece_separee_entiere_a_distance"
        masse_possible = None
        if dans_regions is not None:
            sur_la_piece = composante == c
            masse_possible = round(float(aire_v[sur_la_piece & dans_regions].sum()) / aire_totale, 6)
        morceaux.append({"cas": cas, "part_aire": round(float(aire_v[s].sum()) / aire_totale, 6),
                         "masse_du_morceau_principal": round(masse_principale / aire_totale, 6),
                         "masse_possible_sur_sa_piece": masse_possible,
                         "deplacement_max_a_60_deg_borne": round(float(np.linalg.norm(q[s], axis=1).max())
                                                                 / m["diagonale"], 6),
                         "ws_max": round(float(ws[s].max()), 4), "lieu": _decrire_lieu(m, s, aire_v[s]),
                         "os_les_plus_forts": _deux_plus_forts(m, s, aire_v[s])})
    morceaux.sort(key=lambda x: -x["deplacement_max_a_60_deg_borne"])
    return {"morceaux": morceaux[:5], "nombre": len(morceaux)}


def _pose_livree_rigide(m: dict[str, Any]) -> dict[str, Any]:
    """Ce que les triangles retournés de la pose livrée doivent à la pose elle-même, et non aux poids.

    Le juge compte un triangle retourné quand sa normale affichée fait plus de 90° avec sa normale de liaison
    (n₀·n₁ < 0), sans retirer la rotation de l'os qui le porte. Une face portée RIGIDEMENT par un os dont la pose
    livrée est la rotation R a pour normale R·n₀ : elle est comptée retournée dès que n₀·R·n₀ < 0, quels que soient
    les poids voisins. Deux grandeurs : la part d'aire retournée si chaque face suivait rigidement l'os qui la
    domine (ce que la pose fait seule, sans aucune transition) ; la part retournée pour TOUT os déformant
    (n₀·R_b·n₀ < 0 pour chaque b) : aucune attribution rigide de la face à un seul os ne l'évite ; et la part
    retournée pour tout os de son MEMBRE, l'os de sa région le long de la surface (partition du juge, `proche`) et
    ses descendants : une face qui doit suivre son membre (sans quoi le membre ne bouge pas avec son os) est
    retournée par la pose quelle que soit l'attribution rigide choisie dans ce membre."""
    nj = len(m["noms"])
    proche = m.get("_proche")
    f = m["faces"]
    t = m["repos"][f]
    n0 = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    a0 = 0.5 * np.linalg.norm(n0, axis=1)
    total = float(a0.sum()) or 1.0
    transfo = np.einsum("jab,jbc->jac", m["reperes"], np.linalg.inv(m["reperes_liaison"]))[:, :3, :3]
    deformants = np.unique(m["j_s"][(m["w_s"] > 0) & (m["j_s"] < nj)])
    dominant = m["j_s"][np.arange(len(m["repos"])), np.argmax(m["total"], axis=1)][f[:, 0]]
    rigide = np.einsum("fi,fij,fj->f", n0, transfo[dominant], n0) < 0
    pour_tout = np.ones(len(f), dtype=bool)
    evite = np.zeros((len(f), nj), dtype=bool)                     # [face, os] : l'os porté rigidement l'évite
    for b in deformants:
        retourne_b = np.einsum("fi,ij,fj->f", n0, transfo[b], n0) < 0
        pour_tout &= retourne_b
        evite[:, b] = ~retourne_b
    membre = None
    if proche is not None:
        region_f = proche[f[:, 0]]
        dans_le_membre = np.zeros(len(f), dtype=bool)
        for b in np.unique(region_f[region_f >= 0]):
            sel = region_f == b
            dans_le_membre[sel] = ~evite[sel][:, m["sous_arbres"][b, :nj]].any(axis=1)
        membre = round(float(a0[dans_le_membre].sum()) / total, 6)
    par_os = np.bincount(dominant[rigide], weights=a0[rigide], minlength=nj)
    # Faces déjà portées rigidement par un seul os dans le fichier (les trois sommets à au moins rig.RIGIDE de ce
    # même os) : leur normale affichée est R·n₀, sans aucun mélange ; elles ne cessent d'être retournées qu'en
    # cessant de suivre cet os. Retournées dans la pose livrée, elles le sont par la pose seule.
    from juge_3d import rig

    sommet_max = np.argmax(m["total"], axis=1)
    os_rigide = np.where(m["total"][np.arange(len(m["repos"])), sommet_max] >= rig.RIGIDE,
                         m["j_s"][np.arange(len(m["repos"])), sommet_max], -1)
    face_rigide = (os_rigide[f[:, 0]] >= 0) & (os_rigide[f] == os_rigide[f[:, :1]]).all(axis=1)
    os_face = np.maximum(os_rigide[f[:, 0]], 0)
    retourne_rigide = face_rigide & (np.einsum("fi,fij,fj->f", n0, transfo[os_face], n0) < 0)
    return {"part_retournee_si_chaque_face_suivait_rigidement_son_os_dominant": round(float(a0[rigide].sum()) / total, 6),
            "part_aire_portee_rigidement_par_un_seul_os": round(float(a0[face_rigide].sum()) / total, 6),
            "part_retournee_parmi_les_faces_portees_rigidement": round(float(a0[retourne_rigide].sum()) / total, 6),
            "part_retournee_pour_tout_os": round(float(a0[pour_tout].sum()) / total, 6),
            "part_retournee_pour_tout_os_de_son_membre": membre,
            "par_os_dominant": [{"os": m["noms"][int(b)], "part_aire": round(float(par_os[b]) / total, 6)}
                                for b in np.argsort(-par_os)[:6] if par_os[b] > 0]}


def _axe_de_l_os(centres: np.ndarray, parent: np.ndarray, k: int) -> np.ndarray | None:
    """Direction de l'os `k` en pose de liaison : de son centre vers le centre moyen de ses enfants ; un os terminal
    prolonge son parent. None si l'os n'a pas de longueur."""
    enfants = np.flatnonzero(parent == k)
    if len(enfants):
        axe = centres[enfants].mean(axis=0) - centres[k]
    elif parent[k] >= 0:
        axe = centres[k] - centres[parent[k]]
    else:
        return None
    norme = float(np.linalg.norm(axe))
    return axe / norme if norme > 1e-12 * (float(np.linalg.norm(np.ptp(centres, axis=0))) or 1.0) else None


def _torsion_flexion(rotation: np.ndarray, axe: np.ndarray | None) -> tuple[float | None, float | None]:
    """Décomposition « flexion-torsion » d'une rotation R = Flexion·Torsion autour de l'axe unitaire a de l'os :
    la torsion est la rotation autour de a (quaternion (w, v) : angle 2·atan2(v·a, w)), la flexion le reste, une
    rotation d'axe orthogonal à a. Une torsion de plus de 90° retourne, rigidement, une moitié de la surface d'un
    membre cylindrique (n·R·n < 0 pour sa normale n ⟂ a) sans plier quoi que ce soit : c'est l'orientation de l'os
    dans la pose, et non les poids. Angles en degrés, dans [0, 180] ; (None, None) sans axe."""
    if axe is None:
        return None, None
    from scipy.spatial.transform import Rotation

    x, y, z, w = Rotation.from_matrix(rotation).as_quat()
    projection = float(np.dot([x, y, z], axe))
    torsion = 2.0 * np.arctan2(abs(projection), abs(w))
    # Torsion seule : (cos(τ/2), sin(τ/2)·a), du signe de la projection ; la flexion est R·Torsion⁻¹.
    demi = np.arctan2(projection, w)
    q_torsion = np.concatenate([np.sin(demi) * axe, [np.cos(demi)]])
    flexion = (Rotation.from_quat([x, y, z, w]) * Rotation.from_quat(q_torsion).inv()).magnitude()
    return float(np.degrees(torsion)), float(np.degrees(flexion))


def localiser(source: str | Path) -> dict[str, Any]:
    """OÙ et POURQUOI les contrôles du rig manquent, sur le fichier tel qu'il est (ses poids actuels).

    Pour chaque articulation éprouvée par le juge : la pire des douze épreuves, la queue de son 99e centile
    (arêtes, aire, os qui la dominent, distance au centre rapportée à la distance au squelette) et la part de
    cette queue attribuée à chaque cause :

    - **géométrie** : la pente minimale qu'impose le chemin le plus court entre ce qui doit rester immobile et
      ce qui doit suivre l'articulation dépasse déjà le seuil. Borne linéarisée : sous une rotation d'angle θ,
      une arête de longueur |e| à la distance r du centre s'étire d'environ |Δws|·r/|e| × 2 sin(θ/2) (= 1 à 60°),
      où ws est le poids du sous-arbre. Le long de tout chemin d'un appui hors du sous-arbre (ws = 0) à un appui
      du sous-arbre (ws = 1), Σ|Δws| ≥ 1, donc max |Δws|·r/|e| ≥ 1/Φ, Φ = Σ |e|/r : la longueur du chemin dans
      la métrique conforme ds/r (un angle vu depuis le centre). Φ(v) = D₀(v) + D₁(v) est le plus court de ces
      chemins passant par v ; si 1/Φ(v) dépasse le seuil, AUCUN poids ne fait mieux sur ce chemin (contacts,
      doigts soudés, pont, double paroi, os dont les appuis sont trop proches). Sous-catégories : « face à face »
      (une autre nappe, de normale opposée, à moins de la distance de contact du juge) et « sans parenté » (le
      sommet porte deux os dont aucun n'est l'ancêtre de l'autre).
    - **poids** : la pente réelle |Δws|·r/|e| dépasse MARGE_SUR_LA_BORNE fois la pente minimale 1/Φ(v) du
      chemin : la transition est plus raide que la géométrie ne l'impose.
    - **autre** : ni l'un ni l'autre (bascule du mélange linéaire, effondrement local).

    Et pour la pose livrée (celle des nœuds) : ce que chaque articulation y fait subir, par sa transformation
    T = G·B⁻¹ (repère affiché sur repère de liaison) : échelle (valeurs singulières), et luxation, l'écart au centre
    d'un enfant entre la transformation de son parent et la sienne (rapporté à la diagonale). Une luxation non
    nulle étire toute transition entre ces deux os quels que soient les poids ; une échelle non uniforme aussi.
    """
    from juge_3d import rig
    from juge_3d.solidite import CONTACT_RELATIF
    from scipy.sparse.csgraph import dijkstra
    from scipy.spatial import cKDTree

    debut = time.monotonic()
    source = Path(source)
    m = _maillage_du_juge(source)
    nw, nj = len(m["repos"]), len(m["noms"])
    noms, parent, diag = m["noms"], m["parent"], m["diagonale"]
    repos, aretes = m["repos"], m["aretes"]
    aire_totale = float(m["aire_sommet"].sum()) or 1.0
    sous_arbres = m["sous_arbres"]

    # Os déformants : ceux qui portent un poids (comme le recalcul).
    deformants = np.zeros(nj, dtype=bool)
    deformants[np.unique(m["j_s"][(m["w_s"] > 0) & (m["j_s"] < nj)])] = True
    os_ = np.flatnonzero(deformants)
    segments = _segments(m["centres"], parent, deformants, repos, m["faces"])
    euclide = np.stack([np.min([_distance_segment(repos, a, c) for a, c in segments[int(b)]], axis=0) for b in os_])
    etiquette = np.argmin(euclide, axis=0)
    d_squelette = euclide.min(axis=0)
    del euclide
    appuis = _appuis(m, deformants, segments, etiquette, os_)

    # Normales des sommets (pour « face à face ») et arbre des sommets.
    t = repos[m["faces"]]
    n_f = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    normale = np.zeros_like(repos)
    for k in range(3):
        np.add.at(normale, m["faces"][:, k], n_f)
    normale /= np.maximum(np.linalg.norm(normale, axis=1, keepdims=True), 1e-30)
    arbre = cKDTree(repos)
    contact = max(CONTACT_RELATIF * diag, 2.0 * m["pas"])

    # Pilotage, comme le juge.
    pilotage = np.zeros(nj + 1)
    np.add.at(pilotage, m["j_s"].reshape(-1), (m["w_s"] * m["aire_sommet"][:, None]).reshape(-1))
    pilotage = pilotage[:nj] / aire_totale
    eprouvees = [int(i) for i in np.flatnonzero(pilotage >= rig.PART_PILOTEE)]
    milieu = 0.5 * (repos[aretes[:, 0]] + repos[aretes[:, 1]])
    plancher = 1e-12 * diag
    seuil_med = next((s for c, s in _controles() if c.cle == "rig.epreuve_etirement_median"), SEUIL_DIAGNOSTIC)
    # Partition du juge (os le plus proche le long de la surface depuis les colliers des os qui dominent) : elle
    # sert à la captation, et à borner ce que chaque articulation peut emporter sur une pièce.
    ctx = dict(m, diagonale=diag)
    partition = rig._partition_geodesique(ctx)
    m["_proche"] = partition["proche"]
    articulations = []
    for jt in eprouvees:
        e = _queue_de_l_epreuve(m, jt)
        ligne: dict[str, Any] = {"articulation": noms[jt], "p99": round(e["p99"], 6),
                                 "pire_epreuve": {"axe_local": e["axe"], "angle_deg": e["angle_deg"]},
                                 "part_aire_emportee": round(float(m["aire_sommet"][e["ws"] >= rig.POIDS_MOBILE].sum())
                                                             / aire_totale, 6)}
        ret = e["retournes"]
        if len(ret["faces"]):
            fr = m["faces"][ret["faces"]]
            a_fr = m["aire_face"][ret["faces"]]
            dom_f = m["dominant"][fr[:, 0]]
            par_os_f = np.bincount(dom_f, weights=a_fr, minlength=nj + 1)[:nj]
            ws_f = e["ws"][fr].mean(axis=1)
            ligne["retournes"] = {
                "part": round(ret["part"], 6), "pire_epreuve": {"axe_local": ret["axe"], "angle_deg": ret["angle_deg"]},
                "os_dominants": [{"os": noms[int(b)], "part": round(float(par_os_f[b]) / float(a_fr.sum()), 4)}
                                 for b in np.argsort(-par_os_f)[:3] if par_os_f[b] > 0],
                "part_rigide_ws_1": round(float(a_fr[ws_f >= 1.0 - rig.PRECISION_POIDS].sum()) / float(a_fr.sum()), 4),
                "ws_median": round(float(np.median(ws_f)), 4),
                "distance_au_centre_relative_mediane": round(float(np.median(
                    np.linalg.norm(repos[fr].mean(axis=1) - m["centres"][jt], axis=1))) / diag, 4),
                "lieu": _decrire_lieu(m, fr[:, 0], a_fr),
                "os_les_plus_forts": _deux_plus_forts(m, fr[:, 0], a_fr)}
        parasite = _parasite_de_l_articulation(m, jt, e["ws"], contact)
        if parasite["morceaux"]:
            ligne["deplacement_parasite"] = parasite
        dans = [int(b) for b in os_ if sous_arbres[jt, b]]
        hors = [int(b) for b in os_ if not sous_arbres[jt, b]]
        z1 = np.unique(np.concatenate([appuis[b] for b in dans])) if dans else np.zeros(0, np.int64)
        z0 = np.unique(np.concatenate([appuis[b] for b in hors])) if hors else np.zeros(0, np.int64)
        z0 = np.setdiff1d(z0, z1)
        if not len(e["aretes_queue"]) or not len(z0) or not len(z1):
            ligne["motif"] = ("aucune arête en queue" if not len(e["aretes_queue"]) else
                              "aucun appui hors du sous-arbre ou dans le sous-arbre : borne non définie")
            articulations.append(ligne)
            continue
        c = m["centres"][jt]
        r_arete = np.maximum(np.linalg.norm(milieu - c, axis=1), m["pas"])
        graphe = rig._graphe_longueurs(nw, aretes, m["longueur"] / r_arete, plancher)
        d0 = dijkstra(graphe, directed=False, indices=z0, min_only=True)
        d1 = dijkstra(graphe, directed=False, indices=z1, min_only=True)
        phi_v = d0 + d1
        phi_min = float(phi_v[np.isfinite(phi_v)].min()) if np.isfinite(phi_v).any() else float("inf")
        qa = e["aretes_queue"]
        a_, b_ = aretes[qa, 0], aretes[qa, 1]
        masse = e["masse_queue"]
        masse_tot = float(masse.sum()) or 1.0
        pente = np.abs(e["ws"][a_] - e["ws"][b_]) * r_arete[qa] / np.maximum(m["longueur"][qa], plancher)
        pente_min = 1.0 / np.maximum(np.minimum(phi_v[a_], phi_v[b_]), plancher)
        geometrie = pente_min > seuil_med
        poids = ~geometrie & (pente > MARGE_SUR_LA_BORNE * pente_min)
        # Face à face : une autre nappe, de normale opposée, devant le sommet à moins de la distance de contact.
        sommets_q = np.unique(np.concatenate([a_, b_]))
        face = np.zeros(nw, dtype=bool)
        for s, voisins in zip(sommets_q, arbre.query_ball_point(repos[sommets_q], contact)):
            v = np.asarray(voisins, dtype=np.int64)
            if len(v):
                devant = (normale[v] @ normale[s] < FACE_A_FACE) & (((repos[v] - repos[s]) @ normale[s]) > 0)
                face[s] = bool(devant.any())
        face_a = face[a_] | face[b_]
        significatif = (m["w_s"] >= rig.POIDS_MOBILE) & (m["j_s"] < nj)
        sans_parente = np.zeros(nw, dtype=bool)
        for s in sommets_q:
            os_s = np.unique(m["j_s"][s][significatif[s]])
            for i in range(len(os_s)):
                for k in range(i + 1, len(os_s)):
                    if not (sous_arbres[os_s[i], os_s[k]] or sous_arbres[os_s[k], os_s[i]]):
                        sans_parente[s] = True
        sans_a = sans_parente[a_] | sans_parente[b_]
        dominant = np.argmax(m["total"], axis=1)
        dom_q = m["j_s"][a_, dominant[a_]]
        par_os = np.bincount(dom_q, weights=masse, minlength=nj + 1)[:nj]
        haut = np.argsort(-par_os)[:3]
        ligne.update({
            "queue": {"aretes": int(len(qa)), "part_aire": round(masse_tot / aire_totale, 6),
                      "os_dominants": [{"os": noms[int(b)], "part": round(float(par_os[b]) / masse_tot, 4)}
                                       for b in haut if par_os[b] > 0],
                      "distance_au_centre_sur_distance_au_squelette_mediane": round(float(np.median(
                          r_arete[qa] / np.maximum(d_squelette[a_], m["pas"]))), 3),
                      "pente_mediane": round(float(np.median(pente)), 4),
                      "pente_minimale_mediane": round(float(np.median(pente_min)), 4),
                      # Une pente forte vient d'un saut |Δws| (marche) ou d'une arête courte : les deux sont dits.
                      "saut_ws_median": round(float(np.median(np.abs(e["ws"][a_] - e["ws"][b_]))), 4),
                      "longueur_d_arete_mediane_sur_pas": round(float(np.median(m["longueur"][qa])) / max(m["pas"],
                                                                                                      plancher), 4),
                      "os_significatifs_par_sommet_median": float(np.median(
                          np.maximum(significatif[a_].sum(axis=1), significatif[b_].sum(axis=1)))),
                      "lieu": _decrire_lieu(m, a_, masse)},
            "borne": {"phi_min": round(phi_min, 4), "pente_minimale_max": round(1.0 / phi_min, 4)
                      if phi_min > 0 else None,
                      "part_aire_ou_la_geometrie_impose_plus_que_le_seuil": round(float(
                          m["aire_sommet"][1.0 / np.maximum(phi_v, plancher) > seuil_med].sum()) / aire_totale, 6)},
            "causes": {"geometrie": round(float(masse[geometrie].sum()) / masse_tot, 4),
                       "geometrie_face_a_face": round(float(masse[geometrie & face_a].sum()) / masse_tot, 4),
                       "geometrie_sans_parente": round(float(masse[geometrie & sans_a].sum()) / masse_tot, 4),
                       "poids": round(float(masse[poids].sum()) / masse_tot, 4),
                       "poids_face_a_face": round(float(masse[poids & face_a].sum()) / masse_tot, 4),
                       "poids_sans_parente": round(float(masse[poids & sans_a].sum()) / masse_tot, 4),
                       "autre": round(float(masse[~geometrie & ~poids].sum()) / masse_tot, 4)}})
        articulations.append(ligne)

    # Captation au repos : les morceaux dominés par un os qui ne rejoignent pas sa région dans la partition
    # géodésique du juge (même calcul que `rig._captation_repos`), rangés par os dominant et par os le plus proche,
    # avec la marge de la dominance (écart entre le plus fort poids et le second) qui dit si elle est franche.
    proche = partition["proche"]
    pondere, dominant_j = m["pondere"], m["dominant"]
    meme = pondere[aretes[:, 0]] & pondere[aretes[:, 1]] & (dominant_j[aretes[:, 0]] == dominant_j[aretes[:, 1]])
    morceau = rig._composantes(nw, aretes[meme])
    rejoint = np.zeros(int(morceau.max()) + 1, dtype=bool)
    rejoint[morceau[pondere & (proche == dominant_j)]] = True
    for a, b in ((0, 1), (1, 0)):
        ok = pondere[aretes[:, a]] & (proche[aretes[:, b]] == dominant_j[aretes[:, a]])
        rejoint[morceau[aretes[ok, a]]] = True
    g, og = partition["graines"], partition["os_graine"]
    rejoint[morceau[g[dominant_j[g] == og]]] = True
    hors = pondere & ~rejoint[morceau]
    aire_v = m["aire_sommet"]
    tri = np.sort(m["total"], axis=1)
    marge = tri[:, -1] - tri[:, -2] if tri.shape[1] > 1 else tri[:, -1]
    captation: dict[str, Any] = {"part_aire": round(float(aire_v[hors].sum()) / aire_totale, 6)}
    # Borne indépendante des poids : un sommet qu'aucun collier d'aucun os n'atteint le long de la surface (pièce
    # sans aucun sommet près d'un os) n'a pas de région ; son morceau ne rejoint jamais celle de son os dominant,
    # quel qu'il soit. Les colliers de TOUTES les articulations de la peau (chaque os pouvant dominer quelque part)
    # en atteignent le plus possible : l'aire qu'ils laissent hors d'atteinte minore la captation de tout poids.
    tous = rig._partition_geodesique(dict(ctx, dominant=np.resize(np.arange(nj), nw),
                                          pondere=np.ones(nw, dtype=bool)))
    jamais = pondere & ~tous["atteint"]
    captation["borne_inferieure_quels_que_soient_les_poids"] = round(float(aire_v[jamais].sum()) / aire_totale, 6)
    captation["pieces_hors_d_atteinte_de_tout_os"] = int(len(np.unique(m["composante"][jamais]))) if jamais.any() \
        else 0
    if hors.any():
        par_dom = np.bincount(dominant_j[hors], weights=aire_v[hors], minlength=nj + 1)[:nj]
        par_proche = np.bincount(np.maximum(proche[hors], 0), weights=aire_v[hors], minlength=nj)[:nj]
        captation.update({
            "par_os_dominant": [{"os": noms[int(b)], "part_aire": round(float(par_dom[b]) / aire_totale, 6)}
                                for b in np.argsort(-par_dom)[:5] if par_dom[b] > 0],
            "par_os_le_plus_proche": [{"os": noms[int(b)], "part_aire": round(float(par_proche[b]) / aire_totale, 6)}
                                      for b in np.argsort(-par_proche)[:5] if par_proche[b] > 0],
            "marge_de_dominance_mediane": round(float(np.median(marge[hors])), 4),
            "part_ou_le_dominant_porte_moins_de_la_moitie": round(float(aire_v[hors & (tri[:, -1] < 0.5)].sum())
                                                                  / max(float(aire_v[hors].sum()), 1e-30), 4),
            "morceaux": int(len(np.unique(morceau[hors])))})
        # Les plus grands morceaux captés : os dominant, os dont c'est la région, lien entre eux, lieu.
        sh = np.flatnonzero(hors)
        etiq, rg = np.unique(morceau[sh], return_inverse=True)
        aire_m = np.bincount(rg, weights=aire_v[sh])
        detail = []
        for k in np.argsort(-aire_m)[:5]:
            s = sh[rg == k]
            dom = int(dominant_j[s[0]])
            reg = proche[s][proche[s] >= 0]
            region_os = int(np.argmax(np.bincount(reg, weights=aire_v[s][proche[s] >= 0], minlength=nj))) \
                if len(reg) else -1
            detail.append({"part_aire": round(float(aire_m[k]) / aire_totale, 6), "os_dominant": noms[dom],
                           "os_de_la_region": noms[region_os] if region_os >= 0 else None,
                           "parente": _parente(parent, dom, region_os) if region_os >= 0 else None,
                           "marge_de_dominance_mediane": round(float(np.median(marge[s])), 4),
                           "lieu": _decrire_lieu(m, s, aire_v[s])})
        captation["plus_grands_morceaux"] = detail

    # Pose livrée : transformation de chaque articulation, luxations et échelles.
    transfo = np.einsum("jab,jbc->jac", m["reperes"], np.linalg.inv(m["reperes_liaison"]))
    luxations = []
    for k in range(nj):
        p = parent[k]
        if p < 0:
            continue
        ck = np.append(m["centres"][k], 1.0)
        ecart = float(np.linalg.norm((transfo[p] @ ck - transfo[k] @ ck)[:3])) / diag
        sv_p = np.linalg.svd(transfo[p][:3, :3], compute_uv=False)
        sv_k = np.linalg.svd(transfo[k][:3, :3], compute_uv=False)
        relative = np.linalg.inv(transfo[p][:3, :3]) @ transfo[k][:3, :3]
        angle = float(np.degrees(np.arccos(np.clip((np.trace(rig._orthonorme(relative)) - 1.0) / 2.0, -1.0, 1.0))))
        torsion, flexion = _torsion_flexion(rig._orthonorme(relative), _axe_de_l_os(m["centres"], parent, k))
        luxations.append({"articulation": noms[k], "parent": noms[p], "luxation_relative": round(ecart, 6),
                          "angle_par_rapport_au_parent_deg": round(angle, 2),
                          "torsion_deg": None if torsion is None else round(torsion, 2),
                          "flexion_deg": None if flexion is None else round(flexion, 2),
                          "echelle_rapport": round(float(sv_k.max() / max(sv_p.min(), 1e-30)), 6),
                          "anisotropie": round(float(sv_k.max() / max(sv_k.min(), 1e-30)), 6),
                          "pilote": bool(pilotage[k] > 0)})
    luxations.sort(key=lambda x: (-x["luxation_relative"], -x["angle_par_rapport_au_parent_deg"]))
    # Triangles retournés de la pose livrée, rangés par os dominant.
    f = m["faces"]
    n0 = np.cross(repos[f[:, 1]] - repos[f[:, 0]], repos[f[:, 2]] - repos[f[:, 0]])
    aff = m["affiche"]
    n1 = np.cross(aff[f[:, 1]] - aff[f[:, 0]], aff[f[:, 2]] - aff[f[:, 0]])
    retourne = np.einsum("ij,ij->i", n0, n1) < 0
    dominant_v = m["j_s"][np.arange(nw), np.argmax(m["total"], axis=1)]
    aire0 = 0.5 * np.linalg.norm(n0, axis=1)
    par_os_ret = np.bincount(dominant_v[f[:, 0]][retourne], weights=aire0[retourne], minlength=nj + 1)[:nj]
    haut = np.argsort(-par_os_ret)[:8]
    return {"schema": SCHEMA + ".localisation", "fichier": str(source), "sommets_soudes": int(nw),
            "aretes": int(len(aretes)), "os_deformants": int(len(os_)), "articulations_eprouvees": len(eprouvees),
            "distance_de_contact_relative": round(contact / diag, 6),
            "epreuve": sorted(articulations, key=lambda x: -x["p99"]), "captation": captation,
            "pose_livree": {"luxations": luxations[:12], "ce_que_la_pose_impose": _pose_livree_rigide(m),
                            "part_triangles_retournes": round(float(aire0[retourne].sum()) / (float(aire0.sum()) or 1.0), 6),
                            "retournes_par_os_dominant": [{"os": noms[int(b)], "part_aire": round(
                                float(par_os_ret[b]) / (float(aire0.sum()) or 1.0), 6)} for b in haut if par_os_ret[b] > 0]},
            "duree_s": round(time.monotonic() - debut, 2), "memoire_max_mo": round(_memoire_max_mo(), 1)}


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description="Recalculer les poids de peau d'un GLB skinné par la distance le long "
                                            "de la surface")
    a.add_argument("fichier")
    a.add_argument("--sortie", help="fichier réparé (par défaut : remplace l'entrée)")
    a.add_argument("--controle-complet", action="store_true",
                   help="mesure aussi solidité et texture avant et après (elles doivent être identiques)")
    a.add_argument("--candidats", help="lois candidates « loi[:paramètre] » séparées par des virgules (par défaut : "
                                       "%s)" % ",".join(l if p is None else "%s:%g" % (l, p) for l, p in CANDIDATS))
    a.add_argument("--dossier-candidats", help="diagnostic : garde le fichier de chaque candidat dans ce dossier")
    a.add_argument("--localiser", action="store_true",
                   help="ne répare rien : dit où et pourquoi les contrôles du rig manquent sur le fichier tel qu'il est")
    args = a.parse_args(arguments)
    if args.localiser:
        print(json.dumps(localiser(args.fichier), ensure_ascii=False, indent=1, default=str))
        return 0
    candidats = None
    if args.candidats:
        candidats = tuple((x.split(":")[0], float(x.split(":")[1]) if ":" in x else None)
                          for x in args.candidats.split(","))
    rapport = recalculer(args.fichier, args.sortie, candidats, args.dossier_candidats)
    if args.controle_complet and rapport.get("modifie"):
        rapport["controle_complet"] = _controle_complet(Path(args.fichier), Path(rapport["sortie"]))
    print(json.dumps(rapport, ensure_ascii=False, indent=1, default=str))
    return 0 if rapport.get("modifie") else 2


if __name__ == "__main__":
    raise SystemExit(main())
