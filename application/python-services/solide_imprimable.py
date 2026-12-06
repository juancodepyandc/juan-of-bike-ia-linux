"""Faire d'un GLB livré un solide imprimable : un STL binaire en millimètres, fermé, orienté, sans auto-intersection.

Le défaut (21/11/2026). L'instrument `juge_3d.impression` a mesuré qu'aucune livraison n'est un solide : cinq sur
sept sont des coques doubles (deux feuillets à 0,02 à 0,2 % de la taille l'un de l'autre, des couches internes,
un intérieur creux), toutes portent des arêtes multiples, des sommets non variétés et des auto-intersections
(courbe de coupe de 0,005 à 270 × la taille). Une trancheuse ne sait pas où est la matière.

La loi, sans rien savoir du sujet : **la matière est tout ce que l'extérieur n'atteint pas**.

1. Une grille de nœuds couvre l'objet ; son pas vient de la taille et d'un budget de mémoire écrit
   (`BUDGET_MEMOIRE_GRILLE`, `OCTETS_PAR_NOEUD`). Au voisinage de la surface, chaque nœud reçoit sa distance
   exacte à la surface d'ORIGINE et le triangle qui la porte (point le plus proche sur un triangle, régions de
   Voronoï d'Ericson).
2. Les trous de la surface sont mesurés : composantes d'arêtes libres. Chacun est bouché par un éventail tendu
   sur son bord, son propre rayon, et rien ailleurs : un trou n'impose pas sa taille au reste de l'objet. Au-delà
   de `DIAMETRE_DE_TROU_MAX` (fraction de la taille), un bord n'est pas un défaut mais une ouverture de l'objet :
   il reste ouvert, et une surface ouverte sans épaisseur n'enferme rien.
3. Un nœud est bloqué quand il est à moins d'un rayon de blocage de la surface. L'extérieur est la composante
   des nœuds libres qui touche le bord de la grille (6-voisinage). Un demi-pas suffit contre une surface fermée :
   deux nœuds voisins de part et d'autre d'elle sont à des distances qui se somment au plus à un pas, l'un des
   deux est donc bloqué. Mais une fente que ne borde aucune arête libre (couture d'arêtes multiples) peut laisser
   passer l'extérieur : le rayon retenu est le plus petit d'une échelle ×√2, plafonnée à une demi-arête du
   fichier, qui enferme autant que le plafond (`choisir_le_rayon`) — il n'est élargi que sur une fuite mesurée.
   Ce qui n'est pas extérieur est matière : une coque double sans ouverture sort pleine, ses couches internes
   disparaissent dans la matière. Un récipient ouvert reste creux : l'extérieur y entre par l'ouverture.
4. Les triangles les plus proches des nœuds libres atteints depuis le bord définissent la frontière échantillonnée.
   La distance est recalculée aux seuls triangles de cette frontière, pour les deux côtés. Un nœud bloqué est
   extérieur quand sa projection au-delà de la bande, depuis le triangle de frontière le plus proche, tombe dans
   l'extérieur trouvé à l'étape 3. Un feuillet enfermé ne décide donc ni du signe ni de la distance. L'isosurface
   zéro (marching cubes de Lewiner) est extraite de ce champ. Si elle dépasse `FACES_VERIFIABLES`, la grille est
   refaite au pas qui la ramène sous ce nombre.
5. Les morceaux plus petits qu'une boule d'un pas, que la grille ne résout pas, sont retirés ; l'orientation est
   rendue sortante ; l'objet est posé Z haut (convention des trancheuses ; glTF est Y haut), en millimètres (glTF
   compte en mètres, la demande peut imposer la plus grande dimension), puis écrit en STL binaire.
6. Le fichier écrit est VÉRIFIÉ par `juge_3d.impression.mesurer` : solide fermé orienté et aucune paire de
   triangles qui se coupent, sinon il n'est pas présenté comme imprimable (renommé `.refuse.stl`). Chaque paire
   que l'instrument signale est rejugée en arithmétique exacte (`contre_expertise_des_coupes`) : sa tolérance
   est sous la résolution d'un STL en simple précision et il signale des coupes entre triangles presque
   coplanaires d'une même face plane ; seule une coupe confirmée exactement refuse le fichier. L'écart au fichier d'origine est
   mesuré dans les deux sens (médiane, 95e centile, maximum) sur la surface extérieure d'origine.

Une paroi plus mince que la grille ne se représente pas : un feuillet sans épaisseur disparaît, une coque trop
mince sort en lambeaux. Le module le mesure (épaisseur médiane du résultat sous `EPAISSEUR_RESOLUE` pas) et le
dit au lieu de livrer un faux solide.

    python solide_imprimable.py ENTREE.glb SORTIE.stl [--mm 120] [--budget-go 0.8] [--apercus]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

SCHEMA = "aurora.solide-imprimable.v1"
# Mémoire accordée aux tableaux denses de la grille. Huit gigaoctets au plus pour tout le calcul (consigne du
# 21/11/2026), et une isosurface que l'instrument vérifie entière (`FACES_VERIFIABLES`). Mesuré le 21/11/2026 sur
# la sculpture : 3 Go de grille donnent 5,04 millions de faces ; le nombre de faces suit le budget à la
# puissance 2/3, donc 0,8 Go en donne environ 2,1 millions. Au-delà, une seconde grille est refaite plus lâche.
BUDGET_MEMOIRE_GRILLE = 0.8e9
# Tableaux vivants au pic, par nœud : distance (float32, 4), triangle le plus proche (int32, 4), enfermés au
# plafond (bool, 1), nœuds libres (bool, 1), étiquettes de composantes (int32, 4), extérieur (bool, 1). Compté
# sur le code, pas estimé.
OCTETS_PAR_NOEUD = 15
# En pas de grille. Définition : deux nœuds voisins (distance d'un pas) de part et d'autre d'une surface ont des
# distances à elle qui se somment au plus à un pas ; avec un rayon de blocage d'un demi-pas, l'un des deux est
# bloqué. La marge relative de 1e-3 absorbe l'arrondi flottant du cas d'égalité.
RAYON_DE_BLOCAGE = 0.5 * (1.0 + 1e-3)
# En pas : demi-diagonale d'une cellule. Le point de contrôle du signe est placé à RAYON_DE_BLOCAGE + cette
# distance de la surface : son nœud le plus proche (à moins d'une demi-diagonale) est alors hors de la bande de
# blocage, donc libre, du même côté que lui.
DEMI_DIAGONALE = 0.5 * math.sqrt(3.0)
# En pas : diagonale d'une cellule. Un nœud dont une cellule voisine est traversée par la surface est à moins
# d'une diagonale d'elle ; au-delà, seul le signe compte pour l'isosurface.
BANDE = math.sqrt(3.0)
# Diamètre au-delà duquel un bord libre n'est pas bouché (fraction de la taille). Étalonnage du 21/11/2026 sur
# cinq livraisons du banc (sculpture, étau, personnage, buste, récipient) : 3 896 composantes d'arêtes libres, la
# plus grande mesure 0,056 × la taille (boîte englobante de ses sommets : 0,068) ; ce sont des fentes le long
# d'arêtes multiples. Une ouverture de l'objet (goulot, dessous ou dos d'un buste) mesure une part notable de sa
# taille. Un dixième : une fois et demie le pire défaut mesuré, loin sous une ouverture.
DIAMETRE_DE_TROU_MAX = 0.1
# Part de la surface extérieure d'origine absente du solide (à plus de blocage + demi-diagonale de lui) au-delà
# de laquelle le solide ne représente plus l'objet : une paroi plus mince que la grille a disparu (coque double
# ouverte, feuillet). Mesuré le 22/11/2026 : solides fidèles 0,08 % (sculpture) et 0,44 % (personnage trié) ;
# coques doubles percées non triées 29 %, 49 %, 52 %. Cinq pour cent : dix fois le pire cas fidèle.
PART_PERDUE_MAX = 0.05
# Part de la surface du solide à plus de blocage + demi-diagonale de la surface d'origine au-delà de laquelle le
# solide invente l'objet au lieu de le représenter : la loi d'enroulement tend une face sur chaque ouverture (sous
# l'ourlet d'une veste, c'est la matière cachée que le tri a retirée ; sur un bol d'un seul feuillet, c'est une
# lentille dont la face plane n'existe nulle part). Définition par symétrie avec `PART_PERDUE_MAX` : le solide ne
# doit pas plus ajouter de surface qu'il n'a le droit d'en perdre. Mesuré le 06/12/2026 : voir le rapport du
# chantier (r1_tri, sphère fendue, bol, feuille).
PART_INVENTEE_MAX = PART_PERDUE_MAX
# Un morceau d'isosurface dont le volume est sous celui d'une boule d'un pas n'est pas résolu par la grille.
VOLUME_RESOLU = 4.0 / 3.0 * math.pi
# Épaisseur médiane du résultat, en pas, sous laquelle la paroi est un artefact de la grille : il faut au moins un
# nœud de matière entre deux faces pour qu'une paroi existe, et un nœud n'est garanti dans une paroi de toute
# orientation qu'au-delà d'une diagonale (√3 ≈ 1,73) ; deux pas.
EPAISSEUR_RESOLUE = 2.0
# Un sommet de l'isosurface ne doit pas être soudé à son voisin par l'instrument, qui réunit les sommets à moins
# de 1e-6 × la diagonale (`juge_3d.maillage.souder`) : aucune valeur du champ n'est laissée plus près de zéro que
# dix fois cette tolérance.
ECART_A_ZERO = 10.0 * 1e-6
# Plafond du rayon de blocage, en longueurs d'arête du fichier (médiane des arêtes uniques). Une fente plus
# étroite qu'une facette n'est pas une forme que le maillage sait représenter : c'est un défaut (couture d'arêtes
# multiples, feuillet replié) que ne borde aucune arête libre. Mesuré le 21/11/2026 sur la sculpture du banc
# (arête médiane 0,0041 × la taille) : avec un blocage d'un demi-pas à 0,0013 × la taille, l'extérieur entre dans
# la coque par une telle fente (intérieur fermé : 3,4e-6 × taille³) ; à 0,00096 × la taille il ne passe plus
# (0,147). Le rayon retenu est le plus petit d'une échelle (×√2 depuis le demi-pas) qui enferme autant que ce
# plafond : il n'est élargi que si une fuite est mesurée.
FERMETURE_EN_ARETES = 0.5
# Plafond du même rayon en pas : la distance exacte doit être calculée jusqu'à lui. Mesuré le 21/11/2026 sur la
# sculpture (600 000 faces) : bande de 1,73 pas en 24 s, de 4 pas en 98 s.
RAYON_MAX_EN_PAS = 4.0
# Paires (nœud, triangle) examinées par lot : 1,5 million × ~40 tableaux float32 ≈ 240 Mo.
PAIRES_PAR_LOT = 1_500_000
# Mesure de l'écart : points tirés sur la surface de départ, échantillons de la surface d'arrivée, et candidats
# exacts par point. L'écart rendu est majoré d'au plus l'espacement des échantillons (rendu).
POINTS_D_ECART = 200_000
ECHANTILLONS_D_ARRIVEE = 2_000_000
CANDIDATS = 4
# Faces au-delà desquelles la grille est refaite plus lâche : l'instrument n'examine toutes les paires de
# triangles que jusqu'à 160 millions de paires candidates (`PAIRES_EXAMINEES_MAX`) ; mesuré le 21/11/2026 sur
# l'isosurface de la sculpture, 5,04 millions de faces en demandent deux fois plus (une cellule sur deux
# examinée), 1,0 million passe entier. Deux millions : sous la limite, avec marge. Simplifier au lieu de
# refaire la grille a été mesuré et écarté : les quadriques de fast_simplification (5,04 → 2 millions) ont
# rendu 8 466 arêtes multiples, 135 sommets non variétés et 42 coques — plus un solide.
FACES_VERIFIABLES = 2_000_000
# Loi d'enroulement (`enroulement`), appliquée en plus de la loi de l'extérieur quand la surface est orientée de
# façon cohérente. Définition : le nombre d'enroulement généralisé vaut 1 dans la matière d'une surface fermée
# orientée vers l'extérieur et 0 dehors ; à travers une ouverture il passe continûment de l'un à l'autre, et la
# frontière naturelle est sa valeur moyenne, 1/2 (Jacobson et al. 2013).
SEUIL_D_ENROULEMENT = 0.5
# Définition : le nombre d'enroulement n'indique la matière que si chaque face est tournée du même côté que ses
# voisines ; une face retournée y compte en négatif et fait, de l'autre côté d'elle, une bosse de w ≈ 1 hors de
# l'objet. La loi ne s'applique que si toutes les arêtes à deux faces sont parcourues en sens opposés (la paroi
# extérieure triée par `paroi_exterieure` l'est par construction ; mesuré le 06/12/2026 sur r1_tri : 913 309 sur
# 913 309).
COHERENCE_REQUISE = 1.0
# Demi-épaisseur minimale d'une paroi mince épaissie, en pas, quand la loi d'enroulement s'applique. Définition :
# l'épaisseur que le module tient pour résolue (`EPAISSEUR_RESOLUE`, deux pas), partagée des deux côtés de la
# surface ; elle dépasse la demi-diagonale de cellule, donc une telle paroi contient toujours un nœud.
DEMI_EPAISSEUR_MINIMALE = EPAISSEUR_RESOLUE / 2.0
# Profondeur de la sonde qui dit si une paroi est mince, en pas : une diagonale de cellule. Une paroi plus épaisse
# contient au moins un nœud sur toute normale (définition, comme `BANDE`) ; le nœud le plus proche d'une sonde à une
# diagonale sous la surface est à au moins une diagonale moins une demi-diagonale de la surface, dans la paroi si
# elle est épaisse.
SONDE_DE_PAROI = math.sqrt(3.0)
# Profondeur, en pas, à laquelle w est lu sous une face pour savoir si elle borde de la matière : assez près pour
# qu'aucune autre surface ne s'interpose (mille fois sous le pas), assez loin pour que l'arrondi du point le plus
# proche ne le pose pas sur la face (le pas vaut au moins 1e-4 de la taille, l'arrondi double précision 1e-16).
SOUS_LA_FACE = 1e-3
# Majorant de l'erreur du développement hiérarchique de w (`enroulement.BETA` = 3) : mesuré le 06/12/2026, 0,034 au
# pire sur une sphère, 0,020 sur r1_tri ; arrondi à 0,05. Un nœud dont w approché est à moins de cette marge de 1/2
# est recalculé exactement (somme sur tous les triangles) : derrière une feuille ouverte, w exact reste sous 1/2
# (l'angle solide d'une surface ouverte vue d'un côté est sous 2π), et l'erreur d'approximation ne doit pas en
# faire de la matière.
ERREUR_D_APPROXIMATION = 0.05
# La grille de la loi d'enroulement est un booléen par nœud (w ≥ 1/2), alloué après la libération des étiquettes
# de composantes (int32) de `exterieur` : il ne dépasse pas le pic compté par `OCTETS_PAR_NOEUD`. w lui-même n'est
# tenu que par lots.
# Nœuds par lot pour l'évaluation de w (coordonnées float64 : 24 octets par nœud, ~200 Mo par lot).
NOEUDS_PAR_LOT_D_ENROULEMENT = 8_000_000

# Carte graphique : le tri de visibilité ne la prend que si elle est libre (consigne du 21/11/2026), les rendus
# f3d sous 12 Go occupés.
CARTE_LIBRE_TRI_MO = 10_000

# Rotation qui pose un fichier glTF (Y haut) sur le plateau d'une trancheuse (Z haut) : +90° autour de X.
VERS_Z_HAUT = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])


# ------------------------------------------------------------------------------------------------- géométrie

def plus_proches_sur_triangles(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Point le plus proche de chaque `p[i]` sur le triangle (a[i], b[i], c[i]) — régions de Voronoï des
    sommets, des arêtes et de la face (Ericson, Real-Time Collision Detection, § 5.1.5). Tableaux (N, 3)."""
    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = np.einsum("ij,ij->i", ab, ap), np.einsum("ij,ij->i", ac, ap)
    bp = p - b
    d3, d4 = np.einsum("ij,ij->i", ab, bp), np.einsum("ij,ij->i", ac, bp)
    cp = p - c
    d5, d6 = np.einsum("ij,ij->i", ab, cp), np.einsum("ij,ij->i", ac, cp)
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2
    with np.errstate(divide="ignore", invalid="ignore"):
        somme = va + vb + vc
        v, w = vb / somme, vc / somme
        q = a + ab * v[:, None] + ac * w[:, None]
        # Ordre inverse de la priorité : chaque région écrase les précédentes.
        t = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        m = (va <= 0) & (d4 - d3 >= 0) & (d5 - d6 >= 0)
        q[m] = b[m] + (c[m] - b[m]) * t[m, None]
        t = d2 / (d2 - d6)
        m = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
        q[m] = a[m] + ac[m] * t[m, None]
        t = d1 / (d1 - d3)
        m = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
        q[m] = a[m] + ab[m] * t[m, None]
    m = (d6 >= 0) & (d5 <= d6)
    q[m] = c[m]
    m = (d3 >= 0) & (d4 <= d3)
    q[m] = b[m]
    m = (d1 <= 0) & (d2 <= 0)
    q[m] = a[m]
    # Triangle dégénéré (aire nulle à l'arrondi près) : le plus proche de ses trois sommets.
    reste = ~np.isfinite(q).all(axis=1)
    if reste.any():
        coins = np.stack([a[reste], b[reste], c[reste]], axis=1)
        k = np.argmin(((coins - p[reste, None]) ** 2).sum(axis=2), axis=1)
        q[reste] = coins[np.arange(len(k)), k]
    return q


def taille_posee(sommets: np.ndarray, haut: np.ndarray) -> float:
    """Plus grande des trois dimensions de l'objet posé selon `haut` : hauteur, longueur et largeur du plus petit
    rectangle qui contient l'emprise au sol — la définition de `juge_3d.impression`."""
    import trimesh

    haut = np.asarray(haut, dtype=np.float64) / np.linalg.norm(haut)
    appui = np.array([1.0, 0.0, 0.0]) if abs(haut[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    e1 = np.cross(haut, appui)
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(haut, e1)
    h = sommets @ haut
    plan = np.column_stack([sommets @ e1, sommets @ e2])
    try:
        _, etendue = trimesh.bounds.oriented_bounds_2D(plan)
        longueur = float(np.max(etendue))
    except Exception:  # noqa: BLE001 - emprise dégénérée (segment, point) : boîte des axes
        longueur = float(np.ptp(plan, axis=0).max())
    return max(float(np.ptp(h)), longueur)


def _aretes(faces: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Arêtes non orientées uniques et nombre de faces qui portent chacune."""
    e = np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
    uniques, compte = np.unique(e, axis=0, return_counts=True)
    return uniques, compte


def mesurer_trous(sommets: np.ndarray, faces: np.ndarray, taille: float) -> list[dict[str, Any]]:
    """Composantes d'arêtes libres (portées par une seule face), avec leurs sommets, leur diamètre (diagonale de
    la boîte de leurs sommets : majorant du diamètre vrai) et leur périmètre, rapportés à la taille."""
    import scipy.sparse as creux
    from scipy.sparse.csgraph import connected_components

    aretes, compte = _aretes(faces)
    libres = aretes[compte == 1]
    if len(libres) == 0:
        return []
    n = len(sommets)
    graphe = creux.coo_matrix((np.ones(len(libres)), (libres[:, 0], libres[:, 1])), shape=(n, n))
    _, etiquette = connected_components(graphe, directed=False)
    composante = etiquette[libres[:, 0]]
    ordre = np.argsort(composante, kind="stable")
    bornes = np.flatnonzero(np.diff(composante[ordre])) + 1
    trous = []
    for groupe in np.split(ordre, bornes):
        a = libres[groupe]
        pts = sommets[np.unique(a)]
        trous.append({"aretes": a, "diametre": float(np.linalg.norm(np.ptp(pts, axis=0))) / taille,
                      "perimetre": float(np.linalg.norm(sommets[a[:, 0]] - sommets[a[:, 1]], axis=1).sum()) / taille})
    trous.sort(key=lambda t: -t["diametre"])
    return trous


def eventails(sommets: np.ndarray, trous: list[dict[str, Any]]) -> tuple[np.ndarray, np.ndarray]:
    """Un éventail par trou, tendu depuis le barycentre de son bord : un triangle par arête libre, plus, pour un
    bord qui n'est pas une boucle (arêtes multiples en chemin), un triangle par paire de bouts consécutifs autour
    du barycentre — l'éventail referme alors le polygone. Rend (sommets ajoutés, faces indexées dans
    `sommets` + sommets ajoutés)."""
    nouveaux, faces = [], []
    n = len(sommets)
    for trou in trous:
        a = trou["aretes"]
        g = sommets[np.unique(a)].mean(axis=0)
        indice = n + len(nouveaux)
        nouveaux.append(g)
        faces.append(np.column_stack([np.full(len(a), indice), a[:, 0], a[:, 1]]))
        degre = np.bincount(a.reshape(-1))
        bouts = np.flatnonzero(degre % 2 == 1)
        if len(bouts) >= 2:
            # Bouts rangés par angle autour du barycentre, dans le plan moyen du bord.
            pts = sommets[bouts] - g
            _, _, base = np.linalg.svd(sommets[np.unique(a)] - g, full_matrices=False)
            angle = np.arctan2(pts @ base[1], pts @ base[0])
            b = bouts[np.argsort(angle)]
            faces.append(np.column_stack([np.full(len(b), indice), b, np.roll(b, -1)]))
    if not nouveaux:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    return np.asarray(nouveaux), np.concatenate(faces).astype(np.int64)


# ------------------------------------------------------------------------------------------------- la grille

def choisir_le_pas(etendue: np.ndarray, noeuds_max: float, marge_en_pas: int) -> tuple[float, np.ndarray]:
    """Plus petit pas (à 1 % près) tel que la grille, élargie de `marge_en_pas` nœuds de chaque côté, tienne
    dans `noeuds_max` nœuds."""
    etendue = np.maximum(np.asarray(etendue, dtype=np.float64), 0.0)
    diagonale = float(np.linalg.norm(etendue))
    utile = np.maximum(etendue, 1e-9 * diagonale)
    pas = (float(np.prod(utile)) / noeuds_max) ** (1.0 / 3.0)
    while True:
        dims = np.ceil(etendue / pas).astype(np.int64) + 1 + 2 * marge_en_pas
        if float(np.prod(dims.astype(np.float64))) <= noeuds_max:
            return pas, dims
        pas *= 1.01


def distances_en_bande(sommets: np.ndarray, faces: np.ndarray, dims: np.ndarray,
                       bande: float, avec_triangle: bool = True) -> tuple[np.ndarray, np.ndarray | None]:
    """Distance exacte à la surface (en pas) et triangle le plus proche, pour chaque nœud à moins de `bande` pas.
    `sommets` est déjà dans le repère de la grille (nœud (i, j, k) en (i, j, k)). Ailleurs : inf et -1.

    Chaque triangle énumère les nœuds de sa boîte élargie de la bande ; une tranche autour de son plan écarte
    d'abord, à peu de frais, les nœuds trop loin ; la distance exacte n'est calculée que sur les autres. Les
    triangles sont groupés par forme de boîte pour que l'énumération soit vectorielle."""
    nx, ny, nz = (int(d) for d in dims)
    u = np.full(nx * ny * nz, np.inf, dtype=np.float32)
    plus_proche = np.full(nx * ny * nz, -1, dtype=np.int32) if avec_triangle else None
    t = sommets[faces].astype(np.float64)
    bas = np.clip(np.ceil(t.min(axis=1) - bande), 0, dims - 1).astype(np.int64)
    haut = np.clip(np.floor(t.max(axis=1) + bande), 0, dims - 1).astype(np.int64)
    forme = haut - bas + 1
    valides = (forme > 0).all(axis=1)
    normale = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    longueur = np.linalg.norm(normale, axis=1)
    normale = np.where(longueur[:, None] > 0, normale / np.maximum(longueur, 1e-300)[:, None], 0.0)
    plat = longueur <= 0
    t32 = t.astype(np.float32)
    n32 = normale.astype(np.float32)
    indices = np.flatnonzero(valides)
    cles = forme[indices]
    ordre = np.lexsort((cles[:, 2], cles[:, 1], cles[:, 0]))
    indices, cles = indices[ordre], cles[ordre]
    coupures = np.flatnonzero((np.diff(cles, axis=0) != 0).any(axis=1)) + 1
    for groupe in np.split(indices, coupures):
        fx, fy, fz = (int(v) for v in forme[groupe[0]])
        k = fx * fy * fz
        decalages = np.stack(np.meshgrid(np.arange(fx), np.arange(fy), np.arange(fz), indexing="ij"),
                             axis=-1).reshape(-1, 3).astype(np.int32)
        par_lot = max(1, PAIRES_PAR_LOT // k)
        morceaux = [decalages] if k <= PAIRES_PAR_LOT else np.array_split(decalages, math.ceil(k / PAIRES_PAR_LOT))
        for debut in range(0, len(groupe), par_lot):
            lot = groupe[debut:debut + par_lot]
            for dec in morceaux:
                noeuds = (bas[lot][:, None, :].astype(np.int32) + dec[None]).reshape(-1, 3)
                quel = np.repeat(lot, len(dec))
                p = noeuds.astype(np.float32)
                a = t32[quel, 0]
                tranche = np.abs(np.einsum("ij,ij->i", p - a, n32[quel])) <= bande
                tranche |= plat[quel]
                if not tranche.any():
                    continue
                p, quel, noeuds = p[tranche], quel[tranche], noeuds[tranche]
                q = plus_proches_sur_triangles(p, t32[quel, 0], t32[quel, 1], t32[quel, 2])
                d = np.sqrt(((p - q) ** 2).sum(axis=1)).astype(np.float32)
                garde = d <= bande
                if not garde.any():
                    continue
                d, quel, noeuds = d[garde], quel[garde], noeuds[garde]
                lin = (noeuds[:, 0].astype(np.int64) * ny + noeuds[:, 1]) * nz + noeuds[:, 2]
                np.minimum.at(u, lin, d)
                if plus_proche is not None:
                    gagne = u[lin] == d
                    plus_proche[lin[gagne]] = quel[gagne]
    return u.reshape(nx, ny, nz), None if plus_proche is None else plus_proche.reshape(nx, ny, nz)


def exterieur(libres: np.ndarray) -> np.ndarray:
    """Nœuds libres reliés au bord de la grille par des nœuds libres (6-voisinage)."""
    from scipy import ndimage

    etiquettes, _ = ndimage.label(libres)
    bord = np.unique(np.concatenate([etiquettes[0].ravel(), etiquettes[-1].ravel(), etiquettes[:, 0].ravel(),
                                     etiquettes[:, -1].ravel(), etiquettes[:, :, 0].ravel(),
                                     etiquettes[:, :, -1].ravel()]))
    table = np.zeros(int(etiquettes.max()) + 1, dtype=bool)
    table[bord[bord > 0]] = True
    resultat = table[etiquettes]
    del etiquettes
    return resultat


def choisir_le_rayon(u: np.ndarray, plafond: float) -> tuple[float, np.ndarray, list[dict[str, Any]]]:
    """Plus petit rayon de blocage (échelle ×√2 depuis le demi-pas, jusqu'au plafond) qui enferme tout ce que le
    plafond enferme. Les nœuds témoins sont ceux qui, au plafond, sont libres (plus loin que lui de la surface) et
    enfermés : un rayon plus petit qui en laisse atteindre plus que le volume d'une boule d'un pas laisse passer
    l'extérieur par une fente qu'aucune arête libre ne borde. Rend (rayon, extérieur à ce rayon, essais)."""
    echelle = [RAYON_DE_BLOCAGE]
    while echelle[-1] * math.sqrt(2.0) < plafond:
        echelle.append(echelle[-1] * math.sqrt(2.0))
    if plafond > echelle[-1] * (1.0 + 1e-6):
        echelle.append(plafond)
    if len(echelle) == 1:
        return echelle[0], exterieur(~(u <= echelle[0])), [{"rayon_pas": round(echelle[0], 4)}]
    ext_plafond = exterieur(~(u <= plafond))
    temoins = ~ext_plafond & (u > plafond)
    del ext_plafond
    nombre = int(np.count_nonzero(temoins))
    essais: list[dict[str, Any]] = [{"rayon_pas": round(plafond, 4), "temoins_enfermes": nombre}]
    if nombre == 0:
        del temoins
        return echelle[0], exterieur(~(u <= echelle[0])), essais
    for r in echelle[:-1]:
        ext = exterieur(~(u <= r))
        atteints = int(np.count_nonzero(ext & temoins))
        essais.append({"rayon_pas": round(r, 4), "temoins_atteints": atteints})
        if atteints <= VOLUME_RESOLU:
            return r, ext, essais
        del ext
    del temoins
    return plafond, exterieur(~(u <= plafond)), essais


def enroulements_decides(arbre: Any, points: np.ndarray) -> np.ndarray:
    """w aux points, recalculé exactement là où l'approximation est à moins de `ERREUR_D_APPROXIMATION` de 1/2."""
    import enroulement

    w = enroulement.enroulements(arbre, points)
    douteux = np.flatnonzero(np.abs(w - SEUIL_D_ENROULEMENT) <= ERREUR_D_APPROXIMATION)
    if len(douteux):
        w[douteux] = enroulement.enroulements(arbre, points[douteux], beta=np.inf)
    return w


def grille_d_enroulement(arbre: Any, dims: np.ndarray, origine: np.ndarray, pas: float
                         ) -> tuple[np.ndarray, dict[str, Any]]:
    """Nœuds de la grille où le nombre d'enroulement généralisé de la surface de `arbre` (repère source) atteint
    `SEUIL_D_ENROULEMENT`, et la répartition de w (évalué par lots, jamais tenu en entier)."""
    import enroulement

    nx, ny, nz = (int(d) for d in dims)
    dedans = np.empty((nx, ny, nz), dtype=bool)
    ambigus, exacts, w_min, w_max = 0, 0, math.inf, -math.inf
    jk = np.stack(np.meshgrid(np.arange(ny), np.arange(nz), indexing="ij"), axis=-1).reshape(-1, 2)
    tranches = max(1, NOEUDS_PAR_LOT_D_ENROULEMENT // (ny * nz))
    for i0 in range(0, nx, tranches):
        i1 = min(nx, i0 + tranches)
        ii = np.repeat(np.arange(i0, i1), len(jk))
        points = np.column_stack([ii, np.tile(jk[:, 0], i1 - i0), np.tile(jk[:, 1], i1 - i0)]).astype(np.float64)
        points = points * pas + origine
        w = enroulement.enroulements(arbre, points)
        douteux = np.flatnonzero(np.abs(w - SEUIL_D_ENROULEMENT) <= ERREUR_D_APPROXIMATION)
        if len(douteux):
            w[douteux] = enroulement.enroulements(arbre, points[douteux], beta=np.inf)
            exacts += len(douteux)
        dedans[i0:i1] = (w >= SEUIL_D_ENROULEMENT).reshape(i1 - i0, ny, nz)
        ambigus += int(np.count_nonzero((w > 0.25) & (w < 0.75)))
        w_min, w_max = min(w_min, float(w.min())), max(w_max, float(w.max()))
    return dedans, {"noeuds_recalcules_exactement": exacts, "noeuds_ambigus_0_25_0_75": ambigus, "w_min": round(w_min, 4), "w_max": round(w_max, 4)}


def champ_signe(u: np.ndarray, plus_proche: np.ndarray, ext: np.ndarray, sommets: np.ndarray, faces: np.ndarray,
                rayon: float, bande: float, ecart_a_zero: float, matiere_enroulee: np.ndarray | None = None,
                arbre: Any = None, origine: np.ndarray | None = None, pas: float | None = None) -> dict[str, Any]:
    """Signe la distance à la frontière, positive dehors et négative dans la matière. `matiere_enroulee` (booléen
    de la grille, w ≥ 1/2) : ces nœuds sont matière quoi que dise la projection (union des deux lois)."""
    forme = u.shape
    plat = u.reshape(-1)
    proche = plus_proche.reshape(-1)
    dehors = ext.reshape(-1)
    bloques = np.flatnonzero(plat <= rayon)
    d_bloques = plat[bloques].copy()
    np.minimum(plat, bande, out=plat)
    plat[~dehors] *= -1.0
    ny, nz = forme[1], forme[2]
    pas_de_controle = rayon + DEMI_DIAGONALE * (1.0 + 1e-3)
    exterieurs = 0
    for debut in range(0, len(bloques), PAIRES_PAR_LOT):
        lot = bloques[debut:debut + PAIRES_PAR_LOT]
        d = d_bloques[debut:debut + PAIRES_PAR_LOT]
        i = lot // (ny * nz)
        j = (lot // nz) % ny
        k = lot % nz
        x = np.column_stack([i, j, k]).astype(np.float64)
        tri = sommets[faces[proche[lot]]]
        q = plus_proches_sur_triangles(x, tri[:, 0], tri[:, 1], tri[:, 2])
        v = x - q
        n = np.linalg.norm(v, axis=1)
        sur = n <= 0
        direction = v / np.maximum(n, 1e-300)[:, None]
        z = np.rint(q + direction * pas_de_controle).astype(np.int64)
        z = np.clip(z, 0, np.array(forme) - 1)
        dehors_ici = dehors[(z[:, 0] * ny + z[:, 1]) * nz + z[:, 2]] | sur
        exterieurs += int(dehors_ici.sum())
        plat[lot] = np.where(dehors_ici, d, -d)
    forces = 0
    if matiere_enroulee is not None:
        m = matiere_enroulee.reshape(-1)
        forces = int(np.count_nonzero(m & (plat > 0)))
        np.negative(np.abs(plat, where=m, out=plat), where=m, out=plat)
    epaissis = 0
    if matiere_enroulee is not None and arbre is not None:
        epaissis = _epaissir_les_parois_minces(plat, proche, forme, sommets, faces, arbre, origine, pas)
    proche_zero = np.abs(plat) < ecart_a_zero
    plat[proche_zero] = np.where(plat[proche_zero] < 0, -ecart_a_zero, ecart_a_zero)
    return {"noeuds_bloques": int(len(bloques)), "bloques_du_cote_exterieur": exterieurs,
            "noeuds_rendus_matiere_par_l_enroulement": forces,
            "noeuds_de_paroi_mince_epaissie": epaissis, "demi_epaisseur_minimale_pas": round(DEMI_EPAISSEUR_MINIMALE, 4),
            "sonde_de_paroi_pas": round(SONDE_DE_PAROI, 4)}


def _epaissir_les_parois_minces(plat: np.ndarray, proche: np.ndarray, forme: tuple[int, ...], sommets: np.ndarray,
                                faces: np.ndarray, arbre: Any, origine: np.ndarray, pas: float) -> int:
    """Une paroi plus mince que la grille ne contient aucun nœud : l'isosurface la perd et l'objet imprimé est
    percé là (capuche, ourlet, mèche). Sur une surface orientée de façon cohérente, chaque nœud extérieur de la bande sonde la matière derrière son
    triangle le plus proche, à `SONDE_DE_PAROI` sous lui le
    long de sa normale : si le nœud le plus proche de la sonde n'est pas matière, la paroi est mince. Elle n'est
    épaissie que si elle borde de la matière : w juste sous le triangle (à `SOUS_LA_FACE` pas) atteint 1/2 — une
    paroi fermée mince (capuche : deux faces, de la matière entre elles) l'est, une feuille d'un seul feuillet (w
    juste derrière elle sous 1/2) ne l'est pas, elle reste une feuille sans épaisseur. Le nœud prend alors la valeur u − demi-épaisseur
    (`DEMI_EPAISSEUR_MINIMALE`) : l'isosurface passe à la demi-épaisseur minimale de la surface, des deux côtés
    d'une paroi mince. Une paroi épaisse n'est pas touchée : sa sonde tombe dans la
    matière. Rend le nombre de nœuds épaissis."""
    ny, nz = forme[1], forme[2]
    # Tous les nœuds extérieurs de la bande (et pas seulement ceux à moins de la demi-épaisseur) : le champ entier y
    # est décalé, sinon l'isosurface s'interpolerait entre u - e et u' (sans décalage) et la paroi sortirait plus mince.
    candidats = np.flatnonzero((plat > 0) & (plat < plat.max()) & (proche >= 0))
    dehors = plat > 0                                  # signe avant épaississement : les sondes ne se lisent pas entre elles
    epaissis = 0
    for debut in range(0, len(candidats), PAIRES_PAR_LOT):
        lot = candidats[debut:debut + PAIRES_PAR_LOT]
        i, j, k = lot // (ny * nz), (lot // nz) % ny, lot % nz
        x = np.column_stack([i, j, k]).astype(np.float64)
        tri = sommets[faces[proche[lot]]]
        q = plus_proches_sur_triangles(x, tri[:, 0], tri[:, 1], tri[:, 2])
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
        sonde = np.clip(np.rint(q - n * SONDE_DE_PAROI).astype(np.int64), 0, np.array(forme) - 1)
        mince = dehors[(sonde[:, 0] * ny + sonde[:, 1]) * nz + sonde[:, 2]]
        if mince.any():
            sous = (q[mince] - n[mince] * SOUS_LA_FACE) * pas + origine
            mince[np.flatnonzero(mince)] = enroulements_decides(arbre, sous) >= SEUIL_D_ENROULEMENT
        plat[lot[mince]] -= DEMI_EPAISSEUR_MINIMALE
        epaissis += int(mince.sum())
    return epaissis


# ---------------------------------------------------------------------------------------------- le maillage

def composantes(faces: np.ndarray, nombre_de_sommets: int) -> np.ndarray:
    """Étiquette de composante connexe (par les sommets) de chaque face."""
    import scipy.sparse as creux
    from scipy.sparse.csgraph import connected_components

    lignes = np.repeat(np.arange(len(faces)), 3)
    graphe = creux.coo_matrix((np.ones(len(lignes)), (lignes, faces.reshape(-1))),
                              shape=(len(faces), nombre_de_sommets)).tocsr()
    _, etiquette = connected_components(graphe @ graphe.T, directed=False)
    return etiquette


def volumes_signes(sommets: np.ndarray, faces: np.ndarray, etiquette: np.ndarray) -> np.ndarray:
    """Volume signé enfermé par chaque composante (théorème de flux, exact)."""
    t = sommets[faces]
    v = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])) / 6.0
    return np.bincount(etiquette, weights=v)


def ecrire_stl(chemin: Path, sommets: np.ndarray, faces: np.ndarray) -> None:
    """STL binaire : en-tête de 80 octets, nombre de triangles, puis normale et trois sommets en float32."""
    t = sommets[faces]
    normale = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    normale /= np.maximum(np.linalg.norm(normale, axis=1, keepdims=True), 1e-300)
    enregistrement = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("attribut", "<u2")])
    donnees = np.zeros(len(faces), dtype=enregistrement)
    donnees["n"] = normale
    donnees["v"] = t
    chemin.parent.mkdir(parents=True, exist_ok=True)
    provisoire = chemin.with_name(chemin.name + ".provisoire")
    with open(provisoire, "wb") as sortie:
        sortie.write(b"aurora solide imprimable - millimetres - Z haut".ljust(80, b" "))
        sortie.write(struct.pack("<I", len(faces)))
        sortie.write(donnees.tobytes())
    os.replace(provisoire, chemin)


def echantillonner(sommets: np.ndarray, faces: np.ndarray, nombre: int, graine: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """`nombre` points tirés uniformément en aire (tirage déterministe), et la face de chacun."""
    t = sommets[faces]
    aire = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    hasard = np.random.default_rng(graine)
    quelle = hasard.choice(len(faces), size=nombre, p=aire / aire.sum())
    r1, r2 = hasard.random(nombre), hasard.random(nombre)
    s = np.sqrt(r1)
    a, b, c = (1.0 - s), s * (1.0 - r2), s * r2
    tq = t[quelle]
    return tq[:, 0] * a[:, None] + tq[:, 1] * b[:, None] + tq[:, 2] * c[:, None], quelle


def distances_a_une_surface(points: np.ndarray, sommets: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, float]:
    """Distance de chaque point à la surface (sommets, faces) : les `CANDIDATS` échantillons les plus proches
    désignent leurs triangles, la distance exacte à ces triangles est prise. Rend aussi l'espacement des
    échantillons, qui majore l'erreur (le vrai triangle le plus proche porte un échantillon à moins d'un
    espacement du point le plus proche)."""
    from scipy.spatial import cKDTree

    t = sommets[faces]
    aire = float(0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum())
    nombre = ECHANTILLONS_D_ARRIVEE
    ech, face = echantillonner(sommets, faces, nombre, graine=1)
    arbre = cKDTree(ech)
    _, voisins = arbre.query(points, k=CANDIDATS, workers=int(os.environ.get("OMP_NUM_THREADS", "4") or 4))
    meilleure = np.full(len(points), np.inf)
    for colonne in range(CANDIDATS):
        f = faces[face[voisins[:, colonne]]]
        q = plus_proches_sur_triangles(points, sommets[f[:, 0]], sommets[f[:, 1]], sommets[f[:, 2]])
        meilleure = np.minimum(meilleure, np.linalg.norm(points - q, axis=1))
    return meilleure, math.sqrt(aire / nombre)


def _statistiques(d: np.ndarray, taille: float, mm_par_unite: float) -> dict[str, Any]:
    if len(d) == 0:
        return {"mesurable": False, "motif": "aucun point"}
    q = np.quantile(d, [0.5, 0.95, 1.0])
    return {"mesurable": True, "points": int(len(d)),
            "mediane_relative": round(float(q[0]) / taille, 7), "p95_relative": round(float(q[1]) / taille, 7),
            "max_relative": round(float(q[2]) / taille, 7),
            "mediane_mm": round(float(q[0]) * mm_par_unite, 4), "p95_mm": round(float(q[1]) * mm_par_unite, 4),
            "max_mm": round(float(q[2]) * mm_par_unite, 4)}


# --------------------------------------------------------------------------------------------- carte et f3d

def _carte_occupee_mo() -> int | None:
    try:
        sortie = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, timeout=20, check=True).stdout
        return max(int(ligne.strip()) for ligne in sortie.splitlines() if ligne.strip())
    except Exception:  # noqa: BLE001 - pas de carte, pas de pilote : réponse « inconnu »
        return None


def trier_le_visible(sommets: np.ndarray, faces: np.ndarray, *, processeur: bool = False,
                     liberer_la_carte: bool = False) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Retire les faces qu'aucune direction de vue ne montre (`paroi_exterieure.garder_le_visible`).

    Sur la carte graphique, seulement si elle est libre (moins de `CARTE_LIBRE_TRI_MO` occupés) ; avec
    `liberer_la_carte`, la mémoire tenue par d'autres programmes est d'abord rendue par `memoire_gpu.faire_place`
    (jamais en tuant un processus). `processeur` : dessinateur numpy de `paroi_exterieure`, exact mais lent, pour
    les petits maillages (tests) — 64 directions, 256 pixels. Une panne ou une carte occupée laisse la surface
    entière et le dit."""
    import paroi_exterieure

    try:
        if processeur:
            tri = paroi_exterieure.garder_le_visible(sommets, faces, directions=64, resolution=256)
            rapport = {"fait": bool(tri["rapport"].get("retire")), "dessinateur": "processeur (numpy)",
                       **{k: tri["rapport"].get(k) for k in ("faces", "part_des_faces_vues", "faces_gardees",
                                                             "motif", "duree_s")}}
            return np.asarray(tri["sommets"], dtype=np.float64), np.asarray(tri["faces"], dtype=np.int64), rapport
        occupee = _carte_occupee_mo()
        liberation = None
        if liberer_la_carte and occupee is not None and occupee >= CARTE_LIBRE_TRI_MO:
            import memoire_gpu

            total = _carte_totale_mo() or 0
            liberation = memoire_gpu.faire_place(max(total - CARTE_LIBRE_TRI_MO, 0))
            occupee = _carte_occupee_mo()
        if occupee is None or occupee >= CARTE_LIBRE_TRI_MO:
            return sommets, faces, {"fait": False, "motif": "carte graphique absente ou occupée (%s Mo)" % occupee,
                                    "liberation": liberation}
        import torch

        if not torch.cuda.is_available():
            return sommets, faces, {"fait": False, "motif": "torch ne voit aucune carte graphique"}
        v = torch.from_numpy(np.ascontiguousarray(sommets, dtype=np.float32)).cuda()
        f = torch.from_numpy(np.ascontiguousarray(faces, dtype=np.int32)).cuda()
        tri = paroi_exterieure.garder_le_visible(v, f)
        rapport = {"fait": bool(tri["rapport"].get("retire")), "dessinateur": "carte graphique (nvdiffrast)",
                   "carte_occupee_mo": occupee, "liberation": liberation,
                   **{k: tri["rapport"].get(k) for k in ("faces", "part_des_faces_vues", "faces_gardees", "motif",
                                                         "duree_s")}}
        s2 = tri["sommets"].detach().cpu().numpy().astype(np.float64)
        f2 = tri["faces"].detach().cpu().numpy().astype(np.int64)
        del v, f, tri
        torch.cuda.empty_cache()
        return s2, f2, rapport
    except Exception as erreur:  # noqa: BLE001 - une panne du tri laisse la surface entière, et le dit
        return sommets, faces, {"fait": False, "motif": "tri en panne : %s: %s" % (type(erreur).__name__, erreur)}


def _carte_totale_mo() -> int | None:
    try:
        sortie = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, timeout=20, check=True).stdout
        return max(int(ligne.strip()) for ligne in sortie.splitlines() if ligne.strip())
    except Exception:  # noqa: BLE001
        return None


# Direction du regard de la caméra, repère du STL (Z haut). La face d'un glTF regarde +Z ; posée Z haut, elle
# regarde -Y : on la voit en regardant vers +Y. Dessus et dessous sont inclinés d'un cinquième : un regard
# parallèle à l'axe haut ne définit pas de caméra (f3d rend une image vide).
VUES = {"face": "0,1,0", "dos": "0,-1,0", "profil_gauche": "1,0,0", "profil_droit": "-1,0,0",
        "dessus": "0,0.2,-1", "dessous": "0,0.2,1", "trois_quarts": "-0.8,1,-0.5"}


def apercus(fichier: str | Path, dossier: str | Path, *, z_haut: bool = True, prefixe: str | None = None) -> dict[str, Any]:
    """Rendus f3d séquentiels en logiciel, avec le repère haut du format."""
    from milieu_scene import ENV_RENDU_LOGICIEL, F3D
    fichier, dossier = Path(fichier), Path(dossier)
    executable = os.environ.get("AURORA_F3D") or (str(F3D) if F3D.is_file() else shutil.which("f3d"))
    if not executable:
        return {"fait": False, "motif": "exécutable f3d introuvable"}
    environnement = {**os.environ, **ENV_RENDU_LOGICIEL}
    dossier.mkdir(parents=True, exist_ok=True)
    rendus = []
    for nom, direction in VUES.items():
        if not z_haut:
            x, y, z = (float(c) for c in direction.split(","))
            direction = "%g,%g,%g" % (x, z, -y)          # rotation inverse de VERS_Z_HAUT
        cible = dossier / ("%s_%s.png" % (prefixe or fichier.stem, nom))
        commande = [executable, str(fichier), "--output", str(cible), "--resolution", "900,900", "--bg-color",
                    "0.16,0.17,0.2", "--up", "+Z" if z_haut else "+Y", "--camera-direction", direction,
                    "--color", "0.82,0.78,0.7", "--grid"]
        try:
            subprocess.run(commande, env=environnement, capture_output=True, timeout=300, check=True)
            if not cible.is_file():
                return {"fait": False, "rendus": rendus, "motif": "f3d n’a pas écrit le rendu"}
            rendus.append(str(cible))
        except Exception as erreur:  # noqa: BLE001 - un rendu raté est rapporté
            return {"fait": False, "rendus": rendus, "motif": "f3d : %s" % erreur}
    return {"fait": True, "rendus": rendus}


# ------------------------------------------------------------------------------------------------- l'instrument

def resume_impression(mesure: dict[str, Any]) -> dict[str, Any]:
    """Les champs de `juge_3d.impression` qu'une décision d'impression lit."""
    if not mesure.get("mesurable", True) and "etancheite" not in mesure:
        return {"mesurable": False, "motif": mesure.get("motif")}
    e = mesure.get("etancheite") or {}
    a = mesure.get("auto_intersections") or {}
    p = mesure.get("epaisseur_de_paroi") or {}
    m = mesure.get("matiere", {}).get("volume", {})
    pf = mesure.get("porte_a_faux") or {}
    eq = mesure.get("equilibre") or {}
    pmm = p.get("millimetres") or {}
    return {
        "mesurable": mesure.get("mesurable", True),
        "faces": (mesure.get("lecture") or {}).get("faces"),
        "solide_ferme_oriente": e.get("solide_ferme_oriente"), "ferme": e.get("ferme"),
        "aretes_libres": e.get("aretes_libres"), "aretes_multiples": e.get("aretes_multiples"),
        "sommets_non_varietes": e.get("sommets_non_varietes"),
        "paires_qui_se_coupent": a.get("paires_qui_se_coupent"),
        "longueur_de_coupe_relative": a.get("longueur_de_coupe_relative"),
        "coques": (mesure.get("coques") or {}).get("nombre"),
        "epaisseur_relative": {k: p.get(k) for k in ("centile_1", "centile_5", "mediane")},
        "epaisseur_mm": ({k: pmm.get(k) for k in ("centile_1", "centile_5", "mediane")}
                         if pmm.get("mesurable") else None),
        "volume_relatif": m.get("volume_relatif"), "methode_de_volume": m.get("methode"),
        "volume_exact_par_coques_relatif": m.get("volume_exact_par_coques_relatif"),
        "volume_cm3": (m.get("cm3") or {}).get("valeur") if (m.get("cm3") or {}).get("mesurable") else None,
        "porte_a_faux_45": (pf.get("part_aire") or {}).get("45"),
        "ilots_suspendus": pf.get("ilots_suspendus"),
        "orientation_la_moins_en_porte_a_faux": pf.get("orientation_la_moins_en_porte_a_faux"),
        "equilibre": eq.get("centre_de_masse"),
    }


# ------------------------------------------------------------------------------------ contre-expertise exacte

def _o3(a, b, c, d) -> int:
    """Signe exact du déterminant (b - a, c - a, d - a), en rationnels (coordonnées flottantes lues exactement)."""
    from fractions import Fraction as Q

    u = [Q(b[i]) - Q(a[i]) for i in range(3)]
    v = [Q(c[i]) - Q(a[i]) for i in range(3)]
    w = [Q(d[i]) - Q(a[i]) for i in range(3)]
    det = (u[0] * (v[1] * w[2] - v[2] * w[1]) - u[1] * (v[0] * w[2] - v[2] * w[0])
           + u[2] * (v[0] * w[1] - v[1] * w[0]))
    return (det > 0) - (det < 0)


def _o2(p, q, r) -> int:
    from fractions import Fraction as Q

    det = (Q(q[0]) - Q(p[0])) * (Q(r[1]) - Q(p[1])) - (Q(q[1]) - Q(p[1])) * (Q(r[0]) - Q(p[0]))
    return (det > 0) - (det < 0)


def triangles_se_coupent_exactement(A: np.ndarray, B: np.ndarray) -> bool:
    """Deux triangles se coupent-ils, en arithmétique exacte sur leurs coordonnées flottantes ? Une arête de l'un
    traverse strictement l'intérieur de l'autre ; ou, coplanaires, leurs intérieurs se recouvrent. Un contact en
    un point ou le long d'un bord n'est pas une coupe (longueur ou aire nulle)."""
    def traverse(p, q, T):
        s1, s2 = _o3(T[0], T[1], T[2], p), _o3(T[0], T[1], T[2], q)
        if s1 * s2 >= 0:
            return False
        t = (_o3(p, q, T[0], T[1]), _o3(p, q, T[1], T[2]), _o3(p, q, T[2], T[0]))
        return all(x > 0 for x in t) or all(x < 0 for x in t)

    for T, U in ((A, B), (B, A)):
        for i in range(3):
            if traverse(T[i], T[(i + 1) % 3], U):
                return True
    if all(_o3(A[0], A[1], A[2], b) == 0 for b in B):
        n = np.abs(np.cross(A[1] - A[0], A[2] - A[0]))
        garde = [k for k in range(3) if k != int(np.argmax(n))]
        a2, b2 = A[:, garde], B[:, garde]
        for i in range(3):
            for j in range(3):
                p1, p2, q1, q2 = a2[i], a2[(i + 1) % 3], b2[j], b2[(j + 1) % 3]
                if _o2(q1, q2, p1) * _o2(q1, q2, p2) < 0 and _o2(p1, p2, q1) * _o2(p1, p2, q2) < 0:
                    return True
        for T, U in ((a2, b2), (b2, a2)):
            sens = _o2(U[0], U[1], U[2])
            for i in range(3):
                if all(sens * _o2(U[k], U[(k + 1) % 3], T[i]) > 0 for k in range(3)):
                    return True
    return False


def contre_expertise_des_coupes(fichier: str | Path, exemples: int = 5) -> dict[str, Any]:
    """Rejoue la recherche de paires de `juge_3d.impression` sur le fichier écrit et refait, en arithmétique
    exacte, le test de chaque paire qu'elle signale. Défaut de l'instrument constaté le 21/11/2026 : sa tolérance
    (1e-9 × la taille) est sous la résolution d'un STL en simple précision (1e-7 relative), si bien que deux
    triangles d'une même face plane, séparés par un troisième, sont presque coplanaires sans l'être à sa
    tolérance ; la droite d'intersection de leurs plans est alors mal conditionnée et l'instrument annonce une
    coupe de quelques microns qui n'existe pas. Rend les paires signalées et celles que le test exact confirme."""
    from juge_3d import impression
    from juge_3d import maillage as lecture

    soude = lecture.souder(lecture.lire(fichier))
    utiles, local = np.unique(soude.faces, return_inverse=True)
    sommets, faces = soude.sommets[utiles], local.reshape(-1, 3)
    triangles = sommets[faces]
    taille = float(np.ptp(sommets, axis=0).max())
    grille = impression._Grille(triangles, impression.CELLULES_PAR_FACE * len(faces))
    trouve = impression._auto_intersections(grille, triangles, faces, np.zeros(len(faces), np.int64), taille)
    confirmees, details = 0, []
    for a, b in zip(trouve["a"], trouve["b"]):
        if triangles_se_coupent_exactement(triangles[a], triangles[b]):
            confirmees += 1
            if len(details) < exemples:
                details.append({"a": int(a), "b": int(b)})
    return {"paires_signalees": int(len(trouve["a"])), "paires_confirmees": confirmees,
            "part_examinee": round(float(trouve["part_examinee"]), 6), "exemples_confirmes": details}


# ---------------------------------------------------------------------------------------------- la fabrique

def _memoire_pic_go() -> float | None:
    try:
        import resource
    except ImportError:
        return None
    pic = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    octets = pic if sys.platform == "darwin" else pic * 1024
    return round(octets / 1e9, 2)


def fabriquer(source: str | Path, sortie_stl: str | Path, *, plus_grande_dimension_mm: float | None = None,
              budget_memoire_octets: float | None = None, tri_visible: bool | str | None = None,
              liberer_la_carte: bool = False,
              mesurer_avant: bool = True, ecart: bool = True, couleur: bool = False,
              pas_mm: float | None = None, depassement: str = "elargir") -> dict[str, Any]:
    """Écrit `sortie_stl`, solide imprimable tiré de `source`, et rend le rapport : étapes, mesures avant et après
    (`juge_3d.impression`), écart au fichier d'origine, limites, durée, mémoire. `imprimable` n'est vrai que si
    l'instrument a vérifié le fichier écrit. Quand rien n'est écrit, `motif` dit pourquoi. Ne lève jamais
    d'exception sur un fichier.

    `plus_grande_dimension_mm` impose l'échelle (sinon : glTF en mètres). `budget_memoire_octets` remplace
    `BUDGET_MEMOIRE_GRILLE` (les tests en donnent un petit). `tri_visible` : None (défaut) retire d'abord les
    faces invisibles sur la carte graphique si elle est libre, sinon continue sans et le dit ; False ne trie pas ;
    "processeur" trie avec le dessinateur numpy (petits maillages). `liberer_la_carte` rend d'abord la mémoire
    graphique tenue par d'autres programmes (`memoire_gpu.faire_place`).

    `pas_mm` impose le pas de la grille en millimètres (le budget de mémoire ne le choisit plus ; il n'est plus une
    borne). `depassement` dit que faire quand l'isosurface dépasse `FACES_VERIFIABLES`, la limite de ce que
    l'instrument vérifie entièrement : « elargir » (défaut) refait la grille plus lâche ; « decimer » garde la grille
    et réduit l'isosurface à la limite par effondrement d'arêtes quadrique à topologie préservée (`decimer`), puis
    tout (écart, couleur, vérification) porte sur le fichier réduit, celui qui est écrit."""
    debut = time.monotonic()
    source, cible = Path(source), Path(sortie_stl)
    rapport: dict[str, Any] = {"schema": SCHEMA, "source": str(source), "sortie": None, "imprimable": False,
                               "etapes": {}, "limites": []}
    try:
        if depassement not in DEPASSEMENTS:
            raise ValueError("depassement inconnu : %r (%s)" % (depassement, ", ".join(DEPASSEMENTS)))
        if pas_mm is not None and not (isinstance(pas_mm, (int, float)) and math.isfinite(pas_mm) and pas_mm > 0):
            raise ValueError("pas de grille invalide : %r" % (pas_mm,))
        _fabriquer(source, cible, rapport, plus_grande_dimension_mm, budget_memoire_octets, tri_visible, liberer_la_carte,
                   mesurer_avant, ecart, couleur, pas_mm, depassement)
    except MemoryError:
        rapport["motif"] = "mémoire insuffisante pour la grille : réduire budget_memoire_octets"
    except Exception as erreur:  # noqa: BLE001 - un fichier qui fait échouer la loi est rapporté, jamais levé
        rapport["motif"] = "calcul interrompu : %s: %s" % (type(erreur).__name__, erreur)
    rapport["duree_s"] = round(time.monotonic() - debut, 1)
    rapport["memoire_pic_go"] = _memoire_pic_go()
    return rapport


DEPASSEMENTS = ("elargir", "decimer")


def decimer(sommets: np.ndarray, faces: np.ndarray, faces_cible: int) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Réduit un maillage fermé à `faces_cible` faces : effondrement d'arêtes quadrique (Garland-Heckbert, MeshLab)
    à topologie préservée (genre et coques gardés, aucun bord créé), normales préservées (aucun triangle retourné),
    placement optimal des sommets. Rend (sommets, faces, étape). L'écart à l'origine et la vérification de
    l'instrument portent ensuite sur le fichier réduit : la réduction ne peut rien cacher."""
    import pymeshlab

    ms = pymeshlab.MeshSet()
    ms.add_mesh(pymeshlab.Mesh(vertex_matrix=np.asarray(sommets, np.float64), face_matrix=np.asarray(faces, np.int32)))
    ms.meshing_decimation_quadric_edge_collapse(targetfacenum=int(faces_cible), preservetopology=True,
                                                preserveboundary=True, preservenormal=True, optimalplacement=True,
                                                planarquadric=True, autoclean=True)
    m = ms.current_mesh()
    v, f = np.asarray(m.vertex_matrix(), np.float64), np.asarray(m.face_matrix(), np.int64)
    return v, f, {"methode": "effondrement d'arêtes quadrique, topologie préservée (pymeshlab)",
                  "faces_avant": int(len(faces)), "faces_apres": int(len(f)), "faces_cible": int(faces_cible),
                  "origine_de_la_cible": "FACES_VERIFIABLES : limite de vérification entière de l'instrument"}


def _solidifier(tous_s: np.ndarray, tous_f: np.ndarray, arete_mediane: float, taille: float, mm_par_unite: float,
                noeuds_max: float, pas_impose: float | None, arbre: Any = None) -> dict[str, Any]:
    """Grille, extérieur, champ signé, isosurface. Rend les étapes, et soit `motif`, soit l'isosurface (repère
    source) avec ce qui sert à mesurer l'écart."""
    etapes: dict[str, Any] = {}
    bas = tous_s.min(axis=0)
    etendue = tous_s.max(axis=0) - bas
    plafond = RAYON_DE_BLOCAGE
    for _ in range(3):
        marge = int(math.ceil(max(BANDE, plafond) + plafond + DEMI_DIAGONALE)) + 2
        if pas_impose is None:
            pas, dims = choisir_le_pas(etendue, noeuds_max, marge)
        else:
            pas = float(pas_impose)
            dims = np.ceil(np.maximum(etendue, 0.0) / pas).astype(np.int64) + 1 + 2 * marge
        nouveau = min(RAYON_MAX_EN_PAS, max(RAYON_DE_BLOCAGE, FERMETURE_EN_ARETES * arete_mediane / pas))
        suffit = int(math.ceil(max(BANDE, nouveau) + nouveau + DEMI_DIAGONALE)) + 2 <= marge
        plafond = nouveau
        if suffit:
            break
    # Les nœuds libres doivent pouvoir voter sur la frontière au-delà du rayon de blocage,
    # sur une diagonale complète pour toutes les orientations de la grille.
    bande = plafond + BANDE
    origine = bas - marge * pas
    ecart_a_zero = ECART_A_ZERO * float(np.linalg.norm(dims.astype(np.float64)))
    etapes["grille"] = {"pas_relatif": round(pas / taille, 7), "pas_mm": round(pas * mm_par_unite, 5),
                        "dimensions": [int(d) for d in dims], "noeuds": int(np.prod(dims.astype(np.int64))),
                        "noeuds_max": int(noeuds_max),
                        "octets_par_noeud": OCTETS_PAR_NOEUD,
                        "origine_du_pas": "budget de mémoire" if pas_impose is None else
                        "élargi pour que l'isosurface tienne sous %d faces" % FACES_VERIFIABLES,
                        "arete_mediane_relative": round(arete_mediane / taille, 7), "bande_pas": round(bande, 4)}
    dans_grille = (tous_s - origine) / pas
    t0 = time.monotonic()
    u, plus_proche = distances_en_bande(dans_grille, tous_f, dims, bande)
    etapes["grille"]["duree_s"] = round(time.monotonic() - t0, 1)
    t0 = time.monotonic()
    rayon, ext, echelle_r = choisir_le_rayon(u, plafond)
    bloques = u <= rayon
    interieur_libre = int(np.count_nonzero(~ext & ~bloques))
    del bloques
    etapes["exterieur"] = {"rayon_de_blocage_pas": round(rayon, 4),
                           "rayon_de_blocage_relatif": round(rayon * pas / taille, 7),
                           "plafond_pas": round(plafond, 4), "echelle_essayee": echelle_r,
                           "part_des_noeuds": round(float(ext.mean()), 6),
                           "matiere_hors_bande_relatif": round(interieur_libre * pas ** 3 / taille ** 3, 7),
                           "duree_s": round(time.monotonic() - t0, 1)}
    matiere_enroulee = None
    if arbre is not None:
        # Union des deux lois : est matière ce que l'extérieur n'atteint pas, OU ce que la surface enroule (w ≥ 1/2).
        # Une ouverture que l'extérieur traverse (bord libre trop grand pour être bouché, fente sans arête libre)
        # ne vide plus l'objet : w y passe continûment de 1 à 0 et la frontière s'y tend d'elle-même.
        t0 = time.monotonic()
        matiere_enroulee, repartition = grille_d_enroulement(arbre, dims, origine, pas)
        etapes["enroulement"] = {
            "part_des_noeuds_enroules": round(float(matiere_enroulee.mean()), 6),
            "noeuds_exterieurs_rendus_matiere": int(np.count_nonzero(ext & matiere_enroulee)),
            **repartition, "duree_s": round(time.monotonic() - t0, 1)}
        ext &= ~matiere_enroulee
    if ext.all():
        return {"etapes": etapes, "motif": "aucune matière : l'extérieur atteint tous les nœuds (surface vide)"}
    t0 = time.monotonic()
    bord = np.unique(plus_proche[ext & (plus_proche >= 0)])
    if 0 < len(bord) < len(tous_f):
        del u, plus_proche
        faces_bord = tous_f[bord]
        u, plus_proche = distances_en_bande(dans_grille, faces_bord, dims, bande)
    else:
        faces_bord = tous_f
    signe = champ_signe(u, plus_proche, ext, dans_grille, faces_bord, rayon, bande, ecart_a_zero, matiere_enroulee,
                        arbre, origine, pas)
    del plus_proche, matiere_enroulee
    signe["triangles_du_bord"] = int(len(bord))
    signe["part_des_triangles_au_bord"] = round(len(bord) / len(tous_f), 6)
    signe["duree_s"] = round(time.monotonic() - t0, 1)
    etapes["signe"] = signe
    if not (u < 0).any():
        return {"etapes": etapes, "motif": "aucun solide : la surface n'enferme aucun volume et ses parois sont plus "
                                           "minces que la grille (feuille ouverte ou coque sans épaisseur)"}
    from skimage import measure

    t0 = time.monotonic()
    v_iso, f_iso, _, _ = measure.marching_cubes(u, level=0.0, gradient_direction="ascent", allow_degenerate=False)
    del u
    f_iso = f_iso.astype(np.int64)
    v_iso = v_iso.astype(np.float64) * pas + origine
    etiquette = composantes(f_iso, len(v_iso))
    vol = volumes_signes(v_iso, f_iso, etiquette)
    gardees = np.abs(vol) >= VOLUME_RESOLU * pas ** 3
    if vol[gardees].sum() < 0:
        f_iso = f_iso[:, ::-1]
        vol = -vol
    retirees = int((~gardees).sum())
    f_iso = f_iso[gardees[etiquette]]
    utiles, local = np.unique(f_iso, return_inverse=True)
    v_iso, f_iso = v_iso[utiles], local.reshape(-1, 3)
    etapes["isosurface"] = {"faces": int(len(f_iso)), "sommets": int(len(v_iso)),
                            "morceaux": int(gardees.sum()), "morceaux_non_resolus_retires": retirees,
                            "cavites_inversees": int((vol[gardees] < 0).sum()),
                            "duree_s": round(time.monotonic() - t0, 1)}
    if len(f_iso) == 0 or vol[gardees].sum() <= 0:
        return {"etapes": etapes, "motif": "aucun solide résolu par la grille (parois plus minces qu'un pas)"}
    return {"etapes": etapes, "faces": int(len(f_iso)), "v_iso": v_iso, "f_iso": f_iso, "ext": ext,
            "origine": origine, "pas": pas, "rayon": rayon, "bande": bande}


def _fabriquer(source: Path, cible: Path, rapport: dict[str, Any], mm: float | None, budget: float | None,
               tri_visible: bool | str | None, liberer_la_carte: bool, mesurer_avant: bool, ecart: bool,
               couleur: bool = False, pas_mm: float | None = None, depassement: str = "elargir") -> None:
    from juge_3d import impression
    from juge_3d import maillage as lecture

    etapes, limites = rapport["etapes"], rapport["limites"]
    if not source.is_file():
        rapport["motif"] = "fichier absent : %s" % source
        return
    if source.suffix.lower() not in (".glb", ".stl", ".obj", ".ply"):
        rapport["motif"] = "format non lu (%s) : GLB, STL, OBJ ou PLY" % source.suffix
        return
    if mm is not None and not (isinstance(mm, (int, float)) and math.isfinite(mm) and mm > 0):
        rapport["motif"] = "dimension demandée invalide : %r" % (mm,)
        return
    try:
        brut = lecture.lire(source)
    except Exception as erreur:  # noqa: BLE001 - fichier illisible : motif
        rapport["motif"] = "fichier illisible : %s: %s" % (type(erreur).__name__, erreur)
        return
    if len(brut.faces) == 0:
        rapport["motif"] = "aucun triangle dans le fichier"
        return
    soude = lecture.souder(brut)
    sommets = np.asarray(soude.sommets, dtype=np.float64)
    faces = np.asarray(soude.faces, dtype=np.int64)
    utiles, local = np.unique(faces, return_inverse=True)
    sommets, faces = sommets[utiles], local.reshape(-1, 3)
    rapport["lecture"] = {"faces_fichier": int(len(brut.faces)), "faces": int(len(faces)),
                          "sommets": int(len(sommets))}
    if len(faces) == 0 or not np.isfinite(sommets).all():
        rapport["motif"] = "aucun triangle d'aire non nulle après soudure"
        return
    gltf = source.suffix.lower() == ".glb"
    haut_source = np.array([0.0, 1.0, 0.0]) if gltf else np.array([0.0, 0.0, 1.0])
    taille = taille_posee(sommets, haut_source)
    if not taille > 0:
        rapport["motif"] = "objet réduit à un point"
        return
    if mm is not None:
        mm_par_unite = float(mm) / taille
        etapes["echelle"] = {"origine": "plus grande dimension imposée par la demande", "plus_grande_dimension_mm": mm}
    elif gltf:
        mm_par_unite = 1000.0
        etapes["echelle"] = {"origine": "glTF 2.0 compte en mètres", "plus_grande_dimension_mm": round(taille * 1000, 3)}
    else:
        mm_par_unite = 1.0
        etapes["echelle"] = {"origine": "unité du fichier supposée millimètre (aucune n'est normalisée)",
                             "plus_grande_dimension_mm": round(taille, 3)}
        limites.append("unité de %s supposée millimètre et Z haut" % source.suffix.upper().lstrip("."))
    taille_mm = taille * mm_par_unite
    rapport["taille_source"] = round(taille, 7)

    if mesurer_avant:
        avant = impression.mesurer(source, taille_mm, tuple(haut_source))
        rapport["avant"] = resume_impression(avant)
        rapport["_mesure_avant"] = avant

    # ---- tri de visibilité : le feuillet intérieur d'une coque double ne se voit pas ; retiré, un trou du
    # feuillet extérieur devient un bord libre mesurable, que l'étape suivante bouche.
    if tri_visible is False:
        etapes["tri_visible"] = {"fait": False, "motif": "non demandé"}
    else:
        sommets, faces, etapes["tri_visible"] = trier_le_visible(
            sommets, faces, processeur=tri_visible == "processeur", liberer_la_carte=liberer_la_carte)
        if not etapes["tri_visible"]["fait"] and etapes["tri_visible"].get("motif", "").startswith("carte"):
            limites.append("tri de visibilité non fait (%s) : une coque double dont le feuillet extérieur est "
                           "percé laisse entrer l'extérieur et perd sa paroi" % etapes["tri_visible"]["motif"])

    # ---- trous : mesurés, bouchés un à un
    trous = mesurer_trous(sommets, faces, taille)
    petits = [t for t in trous if t["diametre"] <= DIAMETRE_DE_TROU_MAX]
    grands = [t for t in trous if t["diametre"] > DIAMETRE_DE_TROU_MAX]
    ajout_s, ajout_f = eventails(sommets, petits)
    etapes["trous"] = {
        "composantes_d_aretes_libres": len(trous), "bouchees": len(petits), "laissees_ouvertes": len(grands),
        "aretes_libres": int(sum(len(t["aretes"]) for t in trous)),
        "plus_grand_diametre_bouche_relatif": round(max((t["diametre"] for t in petits), default=0.0), 6),
        "ouvertures_relatives": [round(t["diametre"], 5) for t in grands[:10]],
        "triangles_d_eventail": int(len(ajout_f)), "diametre_max_bouche": DIAMETRE_DE_TROU_MAX}
    if grands:
        limites.append("%d bord(s) libre(s) de plus de %g × la taille laissé(s) ouvert(s) (le plus grand : %.3g) : "
                       "une ouverture de l'objet n'est pas un défaut à boucher" % (
                           len(grands), DIAMETRE_DE_TROU_MAX, grands[0]["diametre"]))
    # ---- loi d'enroulement : seulement sur une surface orientée de façon cohérente (sans les éventails, dont
    # l'orientation n'est pas définie ; w franchit les trous de lui-même).
    import enroulement

    coherence = enroulement.coherence_d_orientation(faces)
    arbre = None
    if coherence["aretes_a_deux_faces"] and coherence["part_coherente"] >= COHERENCE_REQUISE:
        t0 = time.monotonic()
        arbre = enroulement.construire(sommets, faces)
        coherence["arbre_s"] = round(time.monotonic() - t0, 1)
    etapes["loi_d_enroulement"] = {"appliquee": arbre is not None, "coherence_d_orientation": coherence,
                                   "coherence_requise": COHERENCE_REQUISE, "beta": enroulement.BETA}
    if arbre is None:
        limites.append("orientation non cohérente (%.6f des arêtes à deux faces) : loi de l'extérieur seule, une "
                       "ouverture non bouchée vide l'objet" % coherence["part_coherente"])
    tous_s = np.concatenate([sommets, ajout_s]) if len(ajout_s) else sommets
    tous_f = np.concatenate([faces, ajout_f]) if len(ajout_f) else faces

    # ---- grille, champ signé, isosurface ; une seconde grille plus lâche si l'isosurface dépasse ce que
    # l'instrument vérifie entièrement (le nombre de faces suit l'inverse du carré du pas).
    budget = BUDGET_MEMOIRE_GRILLE if budget is None else float(budget)
    aretes, _ = _aretes(faces)
    arete_mediane = float(np.median(np.linalg.norm(sommets[aretes[:, 0]] - sommets[aretes[:, 1]], axis=1)))
    octets = OCTETS_PAR_NOEUD
    pas_impose = None if pas_mm is None else float(pas_mm) / mm_par_unite
    res = _solidifier(tous_s, tous_f, arete_mediane, taille, mm_par_unite, budget / octets, pas_impose, arbre)
    if pas_impose is not None:
        res["etapes"]["grille"]["origine_du_pas"] = "imposé par la demande (%g mm)" % pas_mm
    if res.get("faces", 0) > FACES_VERIFIABLES and depassement == "decimer":
        t0 = time.monotonic()
        res["v_iso"], res["f_iso"], res["etapes"]["decimation"] = decimer(res["v_iso"], res["f_iso"], FACES_VERIFIABLES)
        res["etapes"]["decimation"]["duree_s"] = round(time.monotonic() - t0, 1)
        res["faces"] = int(len(res["f_iso"]))
    if res.get("faces", 0) > FACES_VERIFIABLES:
        premier = {"pas_relatif": res["etapes"]["grille"]["pas_relatif"], "faces": res["faces"],
                   "duree_s": round(sum(e.get("duree_s", 0) or 0 for e in res["etapes"].values()
                                        if isinstance(e, dict)), 1)}
        pas_lache = res["pas"] * math.sqrt(res["faces"] / FACES_VERIFIABLES) * 1.02
        del res
        res = _solidifier(tous_s, tous_f, arete_mediane, taille, mm_par_unite, budget / octets, pas_lache, arbre)
        res["etapes"]["grille"]["premier_essai_trop_fin"] = premier
    etapes.update(res["etapes"])
    if "motif" in res:
        rapport["motif"] = res["motif"]
        return
    v_iso, f_iso, ext, origine, pas, rayon, bande = (res[k] for k in (
        "v_iso", "f_iso", "ext", "origine", "pas", "rayon", "bande"))
    del res

    # ---- écart à la surface d'origine (dans le repère source)
    if ecart:
        t0 = time.monotonic()
        rapport["ecart"] = _ecart(sommets, faces, v_iso, f_iso, ext, origine, pas, taille, mm_par_unite, rayon, bande)
        rapport["ecart"]["duree_s"] = round(time.monotonic() - t0, 1)
    del ext

    # ---- pose et écriture
    # ---- couleur : le même solide, repère et unité de la source, en GLB texturé depuis le fichier livré (jamais à
    # sa place) ; il porte le nom du STL avec l'extension .glb.
    if couleur and gltf:
        rapport["couleur"] = _colorer(source, v_iso, f_iso, cible.with_suffix(".glb"))
    rotation = VERS_Z_HAUT if gltf else np.eye(3)
    pose = (v_iso @ rotation.T) * mm_par_unite
    centre = 0.5 * (pose.min(axis=0) + pose.max(axis=0))
    pose -= np.array([centre[0], centre[1], pose[:, 2].min()])
    ecrire_stl(cible, pose, f_iso)
    rapport["sortie"] = str(cible)
    rapport["volume_cm3"] = round(float(volumes_signes(pose, f_iso, np.zeros(len(f_iso), np.int64)).sum()) / 1000.0, 4)
    etapes["pose"] = {"repere": "Z haut (glTF Y haut tourné de +90° autour de X)" if gltf else "repère du fichier",
                      "mm_par_unite_source": mm_par_unite, "plus_grande_dimension_mm": round(taille_mm, 3),
                      "octets": cible.stat().st_size}

    # ---- vérification par l'instrument
    apres = impression.mesurer(cible, taille_mm, (0.0, 0.0, 1.0))
    rapport["apres"] = resume_impression(apres)
    rapport["_mesure_apres"] = apres
    ferme_oriente = bool(apres.get("etancheite", {}).get("solide_ferme_oriente"))
    coupes = apres.get("auto_intersections") or {}
    rapport["verification"] = {"solide_ferme_oriente": ferme_oriente,
                               "auto_intersections_mesurables": bool(coupes.get("mesurable")),
                               "paires_qui_se_coupent_selon_l_instrument": coupes.get("paires_qui_se_coupent")}
    sans_coupe = coupes.get("mesurable") is True and coupes.get("paires_qui_se_coupent") == 0
    if ferme_oriente and coupes.get("mesurable") is True and coupes.get("paires_qui_se_coupent"):
        expertise = contre_expertise_des_coupes(cible)
        rapport["verification"]["contre_expertise_exacte"] = expertise
        sans_coupe = expertise["paires_confirmees"] == 0 and expertise["part_examinee"] >= 1.0
        if sans_coupe:
            limites.append("juge_3d.impression signale %d paire(s) de triangles qui se coupent ; le test exact en "
                           "rationnels n'en confirme aucune (triangles presque coplanaires d'une face plane, sous la "
                           "résolution du STL en simple précision)" % expertise["paires_signalees"])
    verifie = ferme_oriente and sans_coupe
    rapport["verification"]["verifie"] = verifie
    epaisseur = (apres.get("epaisseur_de_paroi") or {}).get("mediane")
    pas_relatif = pas / taille
    if not verifie:
        _refuser(rapport, cible, "vérification par juge_3d.impression échouée : le fichier écrit n'est pas un "
                                 "solide propre : %s" % json.dumps(rapport["verification"], ensure_ascii=False))
        return
    if epaisseur is None or epaisseur < EPAISSEUR_RESOLUE * pas_relatif:
        _refuser(rapport, cible, "coque trop mince : épaisseur médiane %s × la taille, sous %g pas de grille (%.3g) "
                                 "— la paroi est un artefact de la grille, pas un solide" % (
                                     "non mesurable" if epaisseur is None else "%.3g" % epaisseur,
                                     EPAISSEUR_RESOLUE, EPAISSEUR_RESOLUE * pas_relatif))
        return
    perdue = (rapport.get("ecart") or {}).get("part_exterieure_perdue")
    if perdue is not None and perdue > PART_PERDUE_MAX:
        _refuser(rapport, cible, "le solide ne représente plus l'objet : %.1f %% de la surface extérieure d'origine "
                                 "en est absente (plus de %g %%) — parois plus minces que la grille : coque double "
                                 "percée%s, feuillet ou paroi trop mince" % (
                                     100 * perdue, 100 * PART_PERDUE_MAX,
                                     "" if etapes["tri_visible"].get("fait") else " non triée"))
        return
    inventee = (rapport.get("ecart") or {}).get("part_du_solide_inventee")
    if inventee is not None and inventee > PART_INVENTEE_MAX:
        _refuser(rapport, cible, "le solide invente l'objet : %.1f %% de sa surface est loin de toute surface d'origine "
                                 "(plus de %g %%) — une ouverture d'un seul feuillet (bol, feuille) a été refermée par "
                                 "une face qui n'existe pas" % (100 * inventee, 100 * PART_INVENTEE_MAX))
        return
    if perdue:
        limites.append("%.2f %% de la surface extérieure d'origine est à plus de blocage + demi-diagonale du solide "
                       "(parois plus minces que la grille, ailettes sans épaisseur, fentes comblées)" % (100 * perdue))
    limites.append("détails plus fins qu'un pas de grille (%.3g mm) non représentés ; fentes et creux plus étroits "
                   "qu'environ 2 × (blocage + demi-diagonale) = %.3g mm comblés" % (
                       pas * mm_par_unite, 2 * (rayon + DEMI_DIAGONALE) * pas * mm_par_unite))
    rapport["imprimable"] = True


def _colorer(source: Path, sommets: np.ndarray, faces: np.ndarray, cible: Path) -> dict[str, Any]:
    try:
        import report_de_couleur

        return report_de_couleur.reporter(source, sommets, faces, cible)
    except Exception as erreur:  # noqa: BLE001 - la couleur ratée est rapportée, le solide reste jugé
        return {"sortie": None, "motif": "report de couleur interrompu : %s: %s" % (type(erreur).__name__, erreur)}


def _refuser(rapport: dict[str, Any], cible: Path, motif: str) -> None:
    """Le fichier écrit n'est pas présenté comme imprimable : il est renommé `<nom>.refuse.stl` (gardé pour
    l'inspection) et `sortie` redevient vide."""
    refuse = cible.with_name(cible.stem + ".refuse" + cible.suffix)
    try:
        os.replace(cible, refuse)
        rapport["fichier_refuse"] = str(refuse)
    except OSError:
        rapport["fichier_refuse"] = str(cible)
    colore = (rapport.get("couleur") or {}).get("sortie")
    if colore and Path(colore).is_file():
        refuse_glb = Path(colore).with_name(Path(colore).stem + ".refuse.glb")
        os.replace(colore, refuse_glb)
        rapport["couleur"]["sortie"] = None
        rapport["couleur"]["fichier_refuse"] = str(refuse_glb)
    rapport["sortie"] = None
    rapport["motif"] = motif


def _ecart(sommets: np.ndarray, faces: np.ndarray, v_iso: np.ndarray, f_iso: np.ndarray, ext: np.ndarray,
           origine: np.ndarray, pas: float, taille: float, mm_par_unite: float, rayon_de_blocage: float,
           bande: float) -> dict[str, Any]:
    """Écart entre le solide et la surface d'origine, dans les deux sens. Côté origine, seuls comptent les points
    au bord de l'extérieur (un nœud extérieur à moins de blocage + diagonale) : une couche interne ou le feuillet
    intérieur d'une coque double, enfermés dans la matière, ne sont pas des surfaces de l'objet imprimé."""
    points, _ = echantillonner(sommets, faces, POINTS_D_ECART, graine=2)
    rayon = int(math.ceil(rayon_de_blocage + bande))
    g = np.rint((points - origine) / pas).astype(np.int64)
    forme = np.array(ext.shape)
    au_bord = np.zeros(len(points), dtype=bool)
    plage = np.arange(-rayon, rayon + 1)
    for dx in plage:
        for dy in plage:
            for dz in plage:
                if dx * dx + dy * dy + dz * dz > (rayon_de_blocage + bande + DEMI_DIAGONALE) ** 2:
                    continue
                c = np.clip(g + np.array([dx, dy, dz]), 0, forme - 1)
                au_bord |= ext[c[:, 0], c[:, 1], c[:, 2]]
    vers_solide, espacement_solide = distances_a_une_surface(points[au_bord], v_iso, f_iso)
    pts_solide, _ = echantillonner(v_iso, f_iso, POINTS_D_ECART, graine=3)
    vers_origine, espacement_origine = distances_a_une_surface(pts_solide, sommets, faces)
    diagonale = (rayon_de_blocage + DEMI_DIAGONALE) * pas
    return {"origine_vers_solide": _statistiques(vers_solide, taille, mm_par_unite),
            "solide_vers_origine": _statistiques(vers_origine, taille, mm_par_unite),
            "part_de_l_origine_au_bord": round(float(au_bord.mean()), 6),
            "part_exterieure_perdue": round(float((vers_solide > diagonale).mean()), 6) if len(vers_solide) else None,
            "part_du_solide_inventee": round(float((vers_origine > diagonale).mean()), 6),
            "seuil_de_perte_relatif": round(diagonale / taille, 7),
            "majorant_d_erreur_relatif": round(max(espacement_solide, espacement_origine) / taille, 7)}


def ecrire_preuves(rapport: dict[str, Any], dossier: str | Path, nom: str) -> dict[str, str]:
    """Écrit le rapport et les deux mesures complètes de l'instrument à côté du STL."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    chemins = {}
    for cle, suffixe in (("_mesure_avant", ".impression_avant.json"), ("_mesure_apres", ".impression_apres.json")):
        if cle in rapport:
            chemin = dossier / (nom + suffixe)
            chemin.write_text(json.dumps(rapport[cle], ensure_ascii=False, indent=1), encoding="utf-8")
            chemins[cle.strip("_")] = str(chemin)
    sans = {k: v for k, v in rapport.items() if not k.startswith("_")}
    sans["preuves"] = chemins
    chemin = dossier / (nom + ".rapport.json")
    chemin.write_text(json.dumps(sans, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    chemins["rapport"] = str(chemin)
    return chemins


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description="Faire d'un GLB livré un solide imprimable (STL binaire en mm)")
    a.add_argument("source")
    a.add_argument("sortie", help="fichier STL écrit")
    a.add_argument("--mm", type=float, default=None, help="plus grande dimension réelle demandée, en millimètres")
    a.add_argument("--budget-go", type=float, default=None, help="mémoire de la grille, en gigaoctets")
    a.add_argument("--sans-tri", action="store_true", help="ne pas retirer les faces invisibles")
    a.add_argument("--liberer-la-carte", action="store_true",
                   help="rendre la mémoire graphique tenue par d'autres programmes avant le tri (memoire_gpu)")
    a.add_argument("--sans-couleur", action="store_true", help="ne pas écrire le GLB coloré à côté du STL")
    a.add_argument("--pas-mm", type=float, default=None, help="pas de grille imposé, en millimètres")
    a.add_argument("--depassement", choices=DEPASSEMENTS, default="elargir",
                   help="au-delà de FACES_VERIFIABLES : élargir la grille (défaut) ou décimer l'isosurface")
    a.add_argument("--apercus", action="store_true", help="rendus f3d de la source et du STL dans apercus/")
    a.add_argument("--seulement-apercus", action="store_true",
                   help="ne rien fabriquer : rendre la source et le STL déjà écrit")
    args = a.parse_args(arguments)
    sortie = Path(args.sortie)
    if args.seulement_apercus:
        bilan = {"source": apercus(args.source, sortie.parent / "apercus", z_haut=False, prefixe=sortie.stem + "_avant")}
        refuse = sortie.with_name(sortie.stem + ".refuse" + sortie.suffix)
        fichier = sortie if sortie.is_file() else refuse if refuse.is_file() else None
        if fichier:
            bilan["solide"] = apercus(fichier, sortie.parent / "apercus", prefixe=sortie.stem + "_apres")
        print(json.dumps(bilan, ensure_ascii=False, indent=1))
        return 0
    rapport = fabriquer(args.source, sortie, plus_grande_dimension_mm=args.mm,
                        budget_memoire_octets=None if args.budget_go is None else args.budget_go * 1e9,
                        tri_visible=False if args.sans_tri else None, liberer_la_carte=args.liberer_la_carte,
                        couleur=not args.sans_couleur, pas_mm=args.pas_mm, depassement=args.depassement)
    if args.apercus:
        fichier = rapport.get("sortie") or rapport.get("fichier_refuse")
        rapport["apercus"] = {"source": apercus(args.source, sortie.parent / "apercus", z_haut=False,
                                                prefixe=sortie.stem + "_avant")}
        if fichier:
            rapport["apercus"]["solide"] = apercus(fichier, sortie.parent / "apercus", prefixe=sortie.stem + "_apres")
    rapport["preuves"] = ecrire_preuves(rapport, sortie.parent, sortie.stem)
    print(json.dumps({k: v for k, v in rapport.items() if not k.startswith("_")}, ensure_ascii=False, indent=1,
                     default=str))
    return 0 if rapport.get("imprimable") else 2


if __name__ == "__main__":
    raise SystemExit(main())
