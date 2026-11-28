"""Tenir le budget de triangles d'un usage sur un GLB livré, sans perdre la silhouette ni la texture.

Le défaut corrigé (banc du 28/11/2026, contrôle `jeu.triangles` du juge mesuré, plafond 135 000 triangles
dessinés) : le personnage riggé et la lanterne livrés pour un moteur de jeu dessinaient 626 110 et 560 280
triangles. Aucun usage n'était dit dans la demande : le générateur exportait à son plafond par défaut et rien,
en aval, ne ramenait le fichier livré au budget de l'usage qu'il sert.

La loi, sans rien savoir du sujet ni de l'étape qui a écrit le fichier — un fichier livré pour un usage tient le
budget de cet usage, et la réduction n'invente ni n'interpole aucune donnée :

1. le budget se compte comme le juge le mesure : faces dessinées × instances du nœud qui les dessine ;
2. chaque réduction est un effondrement de demi-arête : un sommet rejoint un voisin EXISTANT. Chaque sommet gardé
   garde ses octets (position, normale, tangente, coordonnées de texture, couleurs, articulations et poids de peau,
   cibles de morphing) ; les textures ne changent pas d'un octet ;
3. chaque face garde sa primitive, donc sa matière : les frontières entre zones de matière, les coutures UV et les
   bords ouverts sont des lignes de caractère. Un sommet posé sur une telle ligne ne la quitte pas : il ne glisse
   que le long d'elle, vers un voisin de la même ligne, et chacun de ses coins (un par côté de couture) rejoint le
   coin du même côté. Un sommet où plusieurs lignes se croisent ne bouge pas ;
4. l'ordre des effondrements suit l'erreur quadrique (Garland et Heckbert 1997 : somme des carrés des distances aux
   plans des faces d'origine, pondérées par leur aire), à laquelle s'ajoutent des plans de bord perpendiculaires
   aux lignes de caractère et l'écart des poids de peau entre les deux sommets (un sommet ne rejoint pas un voisin
   qui se déforme autrement) ;
5. un effondrement est refusé s'il retourne une face (en 3D ou dans l'atlas), la rend dégénérée, étire la texture
   au-delà de l'anisotropie admise, ou rompt la condition de lien (deux surfaces collées par un sommet) ;
6. le fichier récrit est MESURÉ par l'instrument du juge (`juge_3d.fichier`) avant de remplacer l'original : s'il
   dessine encore plus que le budget, ou si une donnée a changé de nature, l'original reste et le motif est dit ;
7. les pièces qui se touchent gardent leur appui : pour chaque paire de morceaux à portée du contact du juge
   (`juge_3d.solidite`, 0,5 % de la diagonale), les deux sommets les plus proches l'un de l'autre ne bougent pas.
   Mesuré le 28/11 sur la lanterne : sans appui, le verre (5,3 % de la surface, à 0,46 % de la diagonale de sa
   monture) s'en écartait à 0,63 % et le juge comptait quatre pièces flottantes, l'inclusion qu'il enfermait
   comprise. L'appui borne l'écart géométrique ; l'écart que le juge MESURE dépend aussi de son échantillonnage
   (un point par face au moins), et c'est le rattachement (`fragments_flottants.rattacher`), appliqué APRÈS
   cette réduction dans le pipeline, qui remet au contact une pièce restée juste au-delà ;
8. l'écart est borné dans les DEUX sens, sur toute la surface : tout point de la surface d'origine reste à moins de
   la tolérance de la surface réduite, et tout point de la surface réduite à moins de la tolérance de l'origine.
   La tolérance d'une pièce (composante connexe) est la plus grande de deux mesures du juge : sa distance de
   contact (`juge_3d.solidite.CONTACT_RELATIF` de la diagonale) prise sur la boîte de la PIÈCE elle-même (en
   deçà, le juge tient deux surfaces pour une seule : la pièce vue seule ne change pas pour lui), et une couche
   de sa trame sur l'OBJET que forme la pièce avec celles qu'il tient en contact (`juge_3d.solidite._vue` : la
   première surface d'un rayon réunit ce qui se trouve à 1,5 pixel derrière elle, sur `RESOLUTION` rayons par
   côté du rayon englobant) : une nappe qui reste dans sa couche est lue au même endroit sur l'objet. Une pièce
   isolée d'une grande scène est son propre objet : la couche d'une scène de 500 m (3 m) ne s'applique pas à
   un rocher posé seul. Là où une nappe tournée à l'opposé est à moins d'une couche (paroi mince), la tolérance
   est une demi-couche au plus : les deux nappes ne se croisent jamais, l'envers d'une paroi ne passe pas devant
   l'endroit. Cette recherche se fait sur une grille par octave de couche, arrêtée au premier voisin opposé
   trouvé (`_parois_minces`). L'écart se
   mesure à la surface d'ORIGINE, jamais à une surface déjà réduite : chaque point d'origine (sommets et centres
   des faces denses) est porté par la face réduite la plus proche que la réduction lui a trouvée ; quand u rejoint
   v, les points que portaient les faces de u cherchent leur face d'après (distance point–triangle exacte) et
   l'effondrement est refusé si l'un d'eux reste au-delà de la tolérance ; dans l'autre sens, le centre de chaque
   face d'après et le milieu de ses arêtes neuves doivent avoir une face d'origine à moins de la tolérance (grille
   des faces denses). Une ligne de bord ne recule donc pas et un coin ne se coupe pas au-delà de la tolérance, ce
   que la quadrique seule ne voit pas : une pièce plate et ouverte n'a aucune erreur dans son plan, et ses bords
   glissaient le long d'eux-mêmes jusqu'à ce qu'elle disparaisse (mesuré le 28/11 sur la scène du phare,
   `tour3/diag_sol_eau_avant`). Une borne CUMULÉE (écart local de chaque effondrement ajouté à celui de
   l'éventail) a été essayée et rejetée sur la mesure : elle surestimait l'écart réel et la lanterne s'arrêtait à
   260 464 triangles pour 135 000 (`tour3/temps/lanterne_apres_borne_cumulee_rejetee.json`).
   La borne de paroi mince d'avant (`reparation/R2_*.json`, demi-couche) est gardée ; sa recherche réunissait
   tous les voisins à moins d'une couche en mémoire, 157 millions de paires (9,3 Go) sur un maillage de 336
   pièces étalées sur 500 m (`tour3/diag_memoire_phare_avant.json`) ; la grille ne réunit plus rien ;
9. aucune pièce ne disparaît : un effondrement qui retirerait la dernière face d'une composante connexe ou d'une
   primitive est refusé. Un budget qui ne peut pas être tenu sans vider ou rétrécir une pièce ne l'est pas, et le
   rapport le dit (`atteint: False`, motif) ;
10. aucun fichier écrit ne porte de primitive sans triangle, d'accesseur de compte nul ni de vue vide, ni plus de
   manquements à la norme glTF 2.0 que l'original selon l'instrument du juge (`juge_3d.fichier`) : sinon le
   palier n'est pas retenu, l'original reste et le motif est dit.

Second palier (`recuisson`), seulement quand les coutures d'un atlas morcelé retiennent plus de sommets que le
budget n'en permet : les mêmes effondrements, coutures d'atlas ignorées (matières, bords, contacts et peau tenus),
puis un atlas neuf et des textures recuites depuis le dense (voir `_recuire`). Quand même ce palier ne tient pas
le budget, la loi le dit (`atteint: False`, nombre de faces atteint) au lieu de détruire matières ou poids.

    python budget_d_usage.py ENTREE.glb --budget 135000 [--sortie SORTIE.glb]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

try:  # numba est dans l'environnement du module 3D ; sans lui la loi dit qu'elle ne peut pas s'appliquer
    from numba import njit
except Exception:  # noqa: BLE001
    njit = None

SCHEMA = "aurora.budget-d-usage.v1"

# Constantes de la loi (définitions, pas des étalonnages sur un sujet).
SOUDURE_RELATIVE = 1e-7          # deux positions plus proches que 1e-7 de la diagonale sont le même point
COS_RETOURNEMENT = 0.2           # une face qui tourne de plus de ~78° en un effondrement est retournée
QUALITE_MINIMALE = 0.05          # 4√3·A / Σl² : sous 0,05 (angle ~ 3°), une face nouvelle est une aiguille
ANISOTROPIE_UV = 4.0             # étirement admis de la texture sur une face (rapport des valeurs singulières)
DENSITE_UV = 2.0                 # facteur admis de variation de la densité de texels d'une face en un effondrement
POIDS_DES_BORDS = 10.0           # plans de bord : une ligne de caractère pèse dix fois une face
POIDS_DE_LA_PEAU = 1.0           # écart des poids de peau, en unités de l'erreur quadrique
PART_PAR_PASSE = 0.12            # chaque passe retire au plus 12 % des faces vivantes (ordre global respecté)
DEGRE_MAXIMAL = 192              # un sommet de plus de 192 faces n'est pas touché (tableaux locaux bornés)
CONTACT_RELATIF = 0.005          # repli si le juge est illisible : sa définition du contact (0,5 % de la diagonale)
VOISINS_DE_CONTACT_MAX = 4096    # recherche des autres morceaux : au-delà, le voisinage est dit indéterminé
VOISINS_PAR_TRANCHE = 4_000_000  # recherche des autres morceaux : voisins demandés ensemble (mémoire bornée, ~64 Mo)
COUCHE_DU_JUGE_PX = 1.5          # définition du juge (`juge_3d.solidite._vue`) : la première surface d'un rayon
#                                  réunit ce qui se trouve à 1,5 pixel derrière elle
RESOLUTION_DU_JUGE = 256         # repli si le juge est illisible : `juge_3d.solidite.RESOLUTION`
COUCHES_ADMISES = 1.0            # point 8 : une nappe qui reste dans sa couche du juge est vue au même endroit
TOLERANCE_EN_COUCHES = 0.5       # point 8 : en paroi mince, l'écart admis est la moitié d'une couche du juge
CELLULES_PAR_FACE = 64           # une face d'origine qui couvre plus de 64 cellules de la grille est lue à part
EXTENSIONS_REFUSEES = ("KHR_draco_mesh_compression", "EXT_meshopt_compression", "EXT_mesh_gpu_instancing")

TYPES = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
COMPOSANTES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}


# ------------------------------------------------------------------------------------------------ noyaux numba

if njit is None:  # le module reste importable ; `tenir` dit que la loi ne s'exécute pas
    def njit(*_a, **_k):
        def envelopper(fonction):
            return fonction
        return envelopper
    _NUMBA = False
else:
    _NUMBA = True


@njit(cache=True)
def _croix(ax, ay, az, bx, by, bz):
    return ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx


@njit(cache=True)
def _plan(Q, i, a, b, c, d, w):
    Q[i, 0] += w * a * a
    Q[i, 1] += w * a * b
    Q[i, 2] += w * a * c
    Q[i, 3] += w * a * d
    Q[i, 4] += w * b * b
    Q[i, 5] += w * b * c
    Q[i, 6] += w * b * d
    Q[i, 7] += w * c * c
    Q[i, 8] += w * c * d
    Q[i, 9] += w * d * d


@njit(cache=True)
def _evaluer(Q, i, j, x, y, z):
    return ((Q[i, 0] + Q[j, 0]) * x * x + 2 * (Q[i, 1] + Q[j, 1]) * x * y + 2 * (Q[i, 2] + Q[j, 2]) * x * z
            + 2 * (Q[i, 3] + Q[j, 3]) * x + (Q[i, 4] + Q[j, 4]) * y * y + 2 * (Q[i, 5] + Q[j, 5]) * y * z
            + 2 * (Q[i, 6] + Q[j, 6]) * y + (Q[i, 7] + Q[j, 7]) * z * z + 2 * (Q[i, 8] + Q[j, 8]) * z
            + (Q[i, 9] + Q[j, 9]))


@njit(cache=True)
def _normale(X, a, b, c):
    return _croix(X[b, 0] - X[a, 0], X[b, 1] - X[a, 1], X[b, 2] - X[a, 2],
                  X[c, 0] - X[a, 0], X[c, 1] - X[a, 1], X[c, 2] - X[a, 2])


@njit(cache=True)
def _quadriques(X, F, vivant, bords_f, bords_k, poids_bords):
    """Quadriques des plans des faces (pondérés par l'aire) et des plans de bord des lignes de caractère."""
    Q = np.zeros((X.shape[0], 10))
    for f in range(F.shape[0]):
        if not vivant[f]:
            continue
        a, b, c = F[f, 0], F[f, 1], F[f, 2]
        nx, ny, nz = _normale(X, a, b, c)
        l = np.sqrt(nx * nx + ny * ny + nz * nz)
        if l == 0.0:
            continue
        nx, ny, nz = nx / l, ny / l, nz / l
        d = -(nx * X[a, 0] + ny * X[a, 1] + nz * X[a, 2])
        for s in range(3):
            _plan(Q, F[f, s], nx, ny, nz, d, 0.5 * l)
    for t in range(bords_f.shape[0]):
        f = bords_f[t]
        k = bords_k[t]
        nx, ny, nz = _normale(X, F[f, 0], F[f, 1], F[f, 2])
        l = np.sqrt(nx * nx + ny * ny + nz * nz)
        if l == 0.0:
            continue
        nx, ny, nz = nx / l, ny / l, nz / l
        p = F[f, k]
        q = F[f, (k + 1) % 3]
        ex, ey, ez = X[q, 0] - X[p, 0], X[q, 1] - X[p, 1], X[q, 2] - X[p, 2]
        le2 = ex * ex + ey * ey + ez * ez
        mx, my, mz = _croix(ex, ey, ez, nx, ny, nz)
        lm = np.sqrt(mx * mx + my * my + mz * mz)
        if lm == 0.0:
            continue
        mx, my, mz = mx / lm, my / lm, mz / lm
        d = -(mx * X[p, 0] + my * X[p, 1] + mz * X[p, 2])
        _plan(Q, p, mx, my, mz, d, poids_bords * le2)
        _plan(Q, q, mx, my, mz, d, poids_bords * le2)
    return Q


@njit(cache=True)
def _csr(F, vivant, nv):
    ptr = np.zeros(nv + 1, np.int64)
    for f in range(F.shape[0]):
        if vivant[f]:
            for k in range(3):
                ptr[F[f, k] + 1] += 1
    for i in range(nv):
        ptr[i + 1] += ptr[i]
    idx = np.empty(ptr[nv], np.int64)
    pos = ptr[:-1].copy()
    for f in range(F.shape[0]):
        if vivant[f]:
            for k in range(3):
                a = F[f, k]
                idx[pos[a]] = f
                pos[a] += 1
    return ptr, idx


@njit(cache=True)
def _ecart_peau(Jw, Ww, u, v):
    """Moitié de la distance L1 entre les poids de peau de deux sommets (0 : même déformation, 1 : disjointes)."""
    n = Jw.shape[1]
    s = 0.0
    for i in range(n):
        if Ww[u, i] == 0.0:
            continue
        wv = 0.0
        for j in range(n):
            if Jw[v, j] == Jw[u, i]:
                wv += Ww[v, j]
        s += abs(Ww[u, i] - wv)
    for j in range(n):
        if Ww[v, j] == 0.0:
            continue
        present = False
        for i in range(n):
            if Jw[u, i] == Jw[v, j] and Ww[u, i] != 0.0:
                present = True
        if not present:
            s += Ww[v, j]
    return 0.5 * s


@njit(cache=True)
def _candidats(X, F, vivant, Q, Jw, Ww, poids_peau):
    n = 0
    for f in range(F.shape[0]):
        if vivant[f]:
            n += 1
    cu = np.empty(6 * n, np.int64)
    cv = np.empty(6 * n, np.int64)
    cout = np.empty(6 * n)
    t = 0
    for f in range(F.shape[0]):
        if not vivant[f]:
            continue
        for k in range(3):
            a = F[f, k]
            b = F[f, (k + 1) % 3]
            ex, ey, ez = X[b, 0] - X[a, 0], X[b, 1] - X[a, 1], X[b, 2] - X[a, 2]
            l2 = ex * ex + ey * ey + ez * ez
            for s in range(2):
                u = a if s == 0 else b
                v = b if s == 0 else a
                c = _evaluer(Q, u, v, X[v, 0], X[v, 1], X[v, 2])
                if poids_peau > 0.0 and Jw.shape[1] > 0:
                    dw = _ecart_peau(Jw, Ww, u, v)
                    c += poids_peau * dw * dw * l2 * l2
                cu[t] = u
                cv[t] = v
                cout[t] = max(c, 0.0)
                t += 1
    return cu, cv, cout


@njit(cache=True)
def _rang(F, f, s):
    for k in range(3):
        if F[f, k] == s:
            return k
    return -1


@njit(cache=True)
def _anisotropie(p, t):
    """(rapport des valeurs singulières, |déterminant|) de l'application face 3D → atlas. p : 3×3, t : 3×2."""
    e1x, e1y, e1z = p[1, 0] - p[0, 0], p[1, 1] - p[0, 1], p[1, 2] - p[0, 2]
    e2x, e2y, e2z = p[2, 0] - p[0, 0], p[2, 1] - p[0, 1], p[2, 2] - p[0, 2]
    l1 = np.sqrt(e1x * e1x + e1y * e1y + e1z * e1z)
    if l1 == 0.0:
        return np.inf, 0.0
    bx = (e2x * e1x + e2y * e1y + e2z * e1z) / l1
    rx, ry, rz = e2x - bx * e1x / l1, e2y - bx * e1y / l1, e2z - bx * e1z / l1
    by = np.sqrt(rx * rx + ry * ry + rz * rz)
    if by == 0.0:
        return np.inf, 0.0
    j00 = (t[1, 0] - t[0, 0]) / l1
    j10 = (t[1, 1] - t[0, 1]) / l1
    j01 = (t[2, 0] - t[0, 0] - j00 * bx) / by
    j11 = (t[2, 1] - t[0, 1] - j10 * bx) / by
    tr = j00 * j00 + j01 * j01 + j10 * j10 + j11 * j11
    det = j00 * j11 - j01 * j10
    disc = np.sqrt(max(tr * tr - 4.0 * det * det, 0.0))
    s1 = np.sqrt(max((tr + disc) * 0.5, 0.0))
    s2 = np.sqrt(max((tr - disc) * 0.5, 0.0))
    if s2 <= 0.0:
        return np.inf, abs(det)
    return s1 / s2, abs(det)


@njit(cache=True)
def _qualite(p):
    nx, ny, nz = _croix(p[1, 0] - p[0, 0], p[1, 1] - p[0, 1], p[1, 2] - p[0, 2],
                        p[2, 0] - p[0, 0], p[2, 1] - p[0, 1], p[2, 2] - p[0, 2])
    a = 0.5 * np.sqrt(nx * nx + ny * ny + nz * nz)
    s = 0.0
    for i in range(3):
        j = (i + 1) % 3
        for c in range(3):
            s += (p[j, c] - p[i, c]) ** 2
    if s == 0.0:
        return 0.0
    return 4.0 * np.sqrt(3.0) * a / s


@njit(cache=True)
def _point_segment(px, py, pz, ax, ay, az, bx, by, bz):
    """Carré de la distance d'un point à un segment."""
    ex, ey, ez = bx - ax, by - ay, bz - az
    l2 = ex * ex + ey * ey + ez * ez
    t = 0.0
    if l2 > 0.0:
        t = min(max(((px - ax) * ex + (py - ay) * ey + (pz - az) * ez) / l2, 0.0), 1.0)
    dx, dy, dz = px - (ax + t * ex), py - (ay + t * ey), pz - (az + t * ez)
    return dx * dx + dy * dy + dz * dz


@njit(cache=True)
def _point_face(X, a, b, c, px, py, pz):
    """Carré de la distance d'un point au triangle (a, b, c) ; un triangle sans aire est lu par ses côtés."""
    nx, ny, nz = _normale(X, a, b, c)
    if nx * nx + ny * ny + nz * nz == 0.0:
        d = _point_segment(px, py, pz, X[a, 0], X[a, 1], X[a, 2], X[b, 0], X[b, 1], X[b, 2])
        d = min(d, _point_segment(px, py, pz, X[b, 0], X[b, 1], X[b, 2], X[c, 0], X[c, 1], X[c, 2]))
        return min(d, _point_segment(px, py, pz, X[c, 0], X[c, 1], X[c, 2], X[a, 0], X[a, 1], X[a, 2]))
    return _point_triangle(px, py, pz, X[a, 0], X[a, 1], X[a, 2], X[b, 0], X[b, 1], X[b, 2],
                           X[c, 0], X[c, 1], X[c, 2])[0]


@njit(cache=True)
def _chainer(portee_par, tete, suivant):
    """Listes chaînées des points d'origine par face porteuse."""
    for s in range(portee_par.shape[0] - 1, -1, -1):
        f = portee_par[s]
        suivant[s] = tete[f]
        tete[f] = s


@njit(cache=True)
def _cellule(x, o, h, n):
    c = int(np.floor((x - o) / h))
    return min(max(c, 0), n - 1)


@njit(cache=True)
def _grille_de_l_origine(X, F, vivant, o, h, dims, kmax):
    """Grille des faces d'origine (point 8 : l'écart se mesure à la surface d'ORIGINE, jamais à une surface déjà
    réduite) : (clés de cellule triées, face de chaque entrée, faces trop grandes pour la grille, lues à part)."""
    total = 0
    n_gros = 0
    for f in range(F.shape[0]):
        if not vivant[f]:
            continue
        compte = 1
        for c in range(3):
            lo = min(X[F[f, 0], c], X[F[f, 1], c], X[F[f, 2], c])
            hi = max(X[F[f, 0], c], X[F[f, 1], c], X[F[f, 2], c])
            compte *= _cellule(hi, o[c], h, dims[c]) - _cellule(lo, o[c], h, dims[c]) + 1
        if compte <= kmax:
            total += compte
        else:
            n_gros += 1
    cles = np.empty(total, np.int64)
    faces = np.empty(total, np.int64)
    gros = np.empty(n_gros, np.int64)
    t = 0
    g = 0
    lo = np.empty(3, np.int64)
    hi = np.empty(3, np.int64)
    for f in range(F.shape[0]):
        if not vivant[f]:
            continue
        compte = 1
        for c in range(3):
            lo[c] = _cellule(min(X[F[f, 0], c], X[F[f, 1], c], X[F[f, 2], c]), o[c], h, dims[c])
            hi[c] = _cellule(max(X[F[f, 0], c], X[F[f, 1], c], X[F[f, 2], c]), o[c], h, dims[c])
            compte *= hi[c] - lo[c] + 1
        if compte > kmax:
            gros[g] = f
            g += 1
            continue
        for i in range(lo[0], hi[0] + 1):
            for j in range(lo[1], hi[1] + 1):
                for k in range(lo[2], hi[2] + 1):
                    cles[t] = i + dims[0] * (j + dims[1] * k)
                    faces[t] = f
                    t += 1
    ordre = np.argsort(cles, kind="mergesort")
    return cles[ordre], faces[ordre], gros


@njit(cache=True)
def _pres_de_l_origine(X, F0, cles, faces, gros, o, h, dims, px, py, pz, r, nx, ny, nz):
    """Vrai si une face d'origine tournée du même côté que (nx, ny, nz) passe à moins de r du point : la nappe
    opposée d'une paroi mince ne compte pas, une face qui passerait sur elle s'est écartée de la sienne. La
    recherche couvre les cellules voisines : r est pris au plus égal au pas h de la grille, ce qui ne peut que
    refuser davantage."""
    r = min(r, h)
    r2 = r * r
    i0, i1 = _cellule(px - r, o[0], h, dims[0]), _cellule(px + r, o[0], h, dims[0])
    j0, j1 = _cellule(py - r, o[1], h, dims[1]), _cellule(py + r, o[1], h, dims[1])
    k0, k1 = _cellule(pz - r, o[2], h, dims[2]), _cellule(pz + r, o[2], h, dims[2])
    for i in range(i0, i1 + 1):
        for j in range(j0, j1 + 1):
            for k in range(k0, k1 + 1):
                cle = i + dims[0] * (j + dims[1] * k)
                a = np.searchsorted(cles, cle)
                while a < cles.shape[0] and cles[a] == cle:
                    f = faces[a]
                    mx, my, mz = _normale(X, F0[f, 0], F0[f, 1], F0[f, 2])
                    if mx * nx + my * ny + mz * nz > 0.0 and \
                            _point_face(X, F0[f, 0], F0[f, 1], F0[f, 2], px, py, pz) <= r2:
                        return True
                    a += 1
    for t in range(gros.shape[0]):
        f = gros[t]
        mx, my, mz = _normale(X, F0[f, 0], F0[f, 1], F0[f, 2])
        if mx * nx + my * ny + mz * nz > 0.0 and _point_face(X, F0[f, 0], F0[f, 1], F0[f, 2], px, py, pz) <= r2:
            return True
    return False


@njit(cache=True)
def _parois_minces(X, N0, cherches, cellules, portee, rangs, cles, dims):
    """Vrai pour chaque sommet `cherches[t]` qu'un sommet d'orientation opposée (produit des normales négatif)
    approche à moins de `portee[t]`. Tous les sommets sont rangés par cellules (`cles` triées, `rangs`) d'un côté au
    moins égal à chaque portée : les 27 cellules voisines couvrent la boule, la recherche s'arrête au premier
    trouvé et rien n'est réuni en mémoire, quel que soit le nombre de voisins."""
    n = cherches.shape[0]
    marque = np.zeros(n, np.bool_)
    for t in range(n):
        u = cherches[t]
        c2 = portee[t] * portee[t]
        trouve = False
        for di in range(-1, 2):
            i = cellules[t, 0] + di
            if i < 0 or i >= dims[0] or trouve:
                continue
            for dj in range(-1, 2):
                j = cellules[t, 1] + dj
                if j < 0 or j >= dims[1] or trouve:
                    continue
                for dk in range(-1, 2):
                    k = cellules[t, 2] + dk
                    if k < 0 or k >= dims[2] or trouve:
                        continue
                    cle = i + dims[0] * (j + dims[1] * k)
                    q = np.searchsorted(cles, cle)
                    while q < cles.shape[0] and cles[q] == cle:
                        w = rangs[q]
                        q += 1
                        if N0[u, 0] * N0[w, 0] + N0[u, 1] * N0[w, 1] + N0[u, 2] * N0[w, 2] >= 0.0:
                            continue
                        dx, dy, dz = X[u, 0] - X[w, 0], X[u, 1] - X[w, 1], X[u, 2] - X[w, 2]
                        if dx * dx + dy * dy + dz * dz <= c2:
                            trouve = True
                            break
                    if trouve:
                        break
        marque[t] = trouve
    return marque


@njit(cache=True)
def _passe(X, F, C, vivant, Q, UV, a_uv, ptr, idx, cu, cv, ordre, a_retirer,
           cos_ret, q_min, aniso_max, densite_max, degre_max, fixe, comp_f, prim_f, viv_comp, viv_prim,
           T, P, Ts, tete, suivant, tampon_s, tampon_f, F0, cles, faces_g, gros, origine, h, dims):
    """Une passe d'effondrements dans l'ordre des coûts ; un sommet touché attend la passe suivante ; un sommet
    `fixe` (contact avec un autre morceau) ne bouge jamais, mais un voisin peut le rejoindre.

    Écart (point 8 de l'en-tête), mesuré à la surface d'ORIGINE dans les deux sens. Côté d'origine : chaque point
    d'origine `P[s]` (sommets et centres des faces denses) est porté par une face vivante (`tete`/`suivant` : listes
    chaînées par face) ; quand u rejoint v, chaque point que portaient les faces de u cherche la plus proche des
    faces d'après (faces de u, u remplacé par v, et autres faces de v) et l'effondrement est refusé si l'une est
    au-delà de la tolérance `Ts[s]` de sa pièce. Côté réduit : le centre de chaque face d'après et le milieu de ses
    arêtes issues de v doivent avoir une face d'origine à moins de la tolérance `T[v]` (grille `cles`/`faces_g`,
    faces trop grandes `gros`). Pièces (point 9) : `viv_comp` et `viv_prim` comptent les faces vivantes de chaque
    composante (`comp_f`) et de chaque primitive (`prim_f`) ; aucune ne perd sa dernière face."""
    nv = X.shape[0]
    touche = np.zeros(nv, np.bool_)
    retire = 0
    effondres = 0
    D = degre_max
    nb = np.empty(2 * D, np.int64)
    nb_n = np.empty(2 * D, np.int64)
    nb_f = np.empty((2 * D, 2), np.int64)
    nb_s = np.empty((2 * D, 2), np.int64)
    mk = np.empty(D, np.int64)
    mv = np.empty(D, np.int64)
    tiers = np.empty(D, np.int64)
    voisins_v = np.empty(2 * D + 2, np.int64)
    p = np.empty((3, 3))
    t = np.empty((3, 2))
    for o in range(ordre.shape[0]):
        if retire >= a_retirer:
            break
        u = cu[ordre[o]]
        v = cv[ordre[o]]
        if touche[u] or touche[v] or u == v or fixe[u]:
            continue
        du = ptr[u + 1] - ptr[u]
        dv = ptr[v + 1] - ptr[v]
        if du > D or dv > D or du == 0:
            continue
        # voisins de u ; pour chaque arête (u, x) : ses faces et le sens où chacune la parcourt
        m = 0
        for q in range(ptr[u], ptr[u + 1]):
            f = idx[q]
            k = _rang(F, f, u)
            for s in range(2):
                x = F[f, (k + 1) % 3] if s == 0 else F[f, (k + 2) % 3]
                j = -1
                for i in range(m):
                    if nb[i] == x:
                        j = i
                        break
                if j < 0:
                    j = m
                    nb[m] = x
                    nb_n[m] = 0
                    m += 1
                if nb_n[j] < 2:
                    nb_f[j, nb_n[j]] = f
                    nb_s[j, nb_n[j]] = s
                nb_n[j] += 1
        iv = -1
        n_lignes = 0
        ligne_v = False
        for j in range(m):
            ligne = nb_n[j] != 2
            if not ligne:
                f1 = nb_f[j, 0]
                f2 = nb_f[j, 1]
                x = nb[j]
                if nb_s[j, 0] == nb_s[j, 1]:
                    ligne = True                      # deux faces parcourent l'arête dans le même sens
                elif C[f1, _rang(F, f1, u)] != C[f2, _rang(F, f2, u)] or \
                        C[f1, _rang(F, f1, x)] != C[f2, _rang(F, f2, x)]:
                    ligne = True                      # couture UV ou frontière de matière
            if ligne:
                n_lignes += 1
            if nb[j] == v:
                iv = j
                ligne_v = ligne
        if iv < 0:
            continue
        if n_lignes == 2:
            if not ligne_v:
                continue                              # un sommet de ligne ne glisse que le long de sa ligne
        elif n_lignes != 0:
            continue                                  # croisement de lignes : immobile
        # coins : chaque coin de u rejoint le coin de v de la même face
        nm = 0
        nt = 0
        ok = True
        for q in range(ptr[u], ptr[u + 1]):
            f = idx[q]
            kv = _rang(F, f, v)
            if kv < 0:
                continue
            c_u = C[f, _rang(F, f, u)]
            c_v = C[f, kv]
            trouve = False
            for i in range(nm):
                if mk[i] == c_u:
                    trouve = True
                    if mv[i] != c_v:
                        ok = False
            if not trouve:
                mk[nm] = c_u
                mv[nm] = c_v
                nm += 1
            for k in range(3):
                w = F[f, k]
                if w != u and w != v:
                    for i in range(nt):
                        if tiers[i] == w:
                            ok = False
                    tiers[nt] = w
                    nt += 1
        if not ok or nt == 0:
            continue
        for q in range(ptr[u], ptr[u + 1]):
            f = idx[q]
            if _rang(F, f, v) >= 0:
                continue
            c_u = C[f, _rang(F, f, u)]
            trouve = False
            for i in range(nm):
                if mk[i] == c_u:
                    trouve = True
            if not trouve:
                ok = False
                break
        if not ok:
            continue
        # condition de lien : les voisins communs de u et v sont exactement les sommets tiers
        mvv = 0
        for q in range(ptr[v], ptr[v + 1]):
            f = idx[q]
            for k in range(3):
                w = F[f, k]
                if w == v:
                    continue
                deja = False
                for i in range(mvv):
                    if voisins_v[i] == w:
                        deja = True
                        break
                if not deja:
                    voisins_v[mvv] = w
                    mvv += 1
        communs = 0
        for j in range(m):
            if nb[j] == v:
                continue
            for i in range(mvv):
                if voisins_v[i] == nb[j]:
                    communs += 1
                    break
        if communs != nt:
            continue
        # géométrie et atlas des faces qui restent autour de u
        for q in range(ptr[u], ptr[u + 1]):
            f = idx[q]
            if _rang(F, f, v) >= 0:
                continue
            k = _rang(F, f, u)
            for i in range(3):
                for c in range(3):
                    p[i, c] = X[F[f, i], c]
            n0x, n0y, n0z = _normale(X, F[f, 0], F[f, 1], F[f, 2])
            q_av = _qualite(p)
            a_av, d_av = 0.0, 0.0
            if a_uv:
                for i in range(3):
                    t[i, 0] = UV[C[f, i], 0]
                    t[i, 1] = UV[C[f, i], 1]
                s_av = (t[1, 0] - t[0, 0]) * (t[2, 1] - t[0, 1]) - (t[1, 1] - t[0, 1]) * (t[2, 0] - t[0, 0])
                a_av, d_av = _anisotropie(p, t)
            for c in range(3):
                p[k, c] = X[v, c]
            n1x, n1y, n1z = _croix(p[1, 0] - p[0, 0], p[1, 1] - p[0, 1], p[1, 2] - p[0, 2],
                                   p[2, 0] - p[0, 0], p[2, 1] - p[0, 1], p[2, 2] - p[0, 2])
            l0 = np.sqrt(n0x * n0x + n0y * n0y + n0z * n0z)
            l1 = np.sqrt(n1x * n1x + n1y * n1y + n1z * n1z)
            if l1 == 0.0 or l0 == 0.0:
                ok = False
                break
            if (n0x * n1x + n0y * n1y + n0z * n1z) / (l0 * l1) < cos_ret:
                ok = False
                break
            q_ap = _qualite(p)
            if q_ap < q_min and q_ap < q_av:
                ok = False
                break
            if a_uv:
                c_n = C[f, k]
                for i in range(nm):
                    if mk[i] == c_n:
                        c_n = mv[i]
                        break
                t[k, 0] = UV[c_n, 0]
                t[k, 1] = UV[c_n, 1]
                s_ap = (t[1, 0] - t[0, 0]) * (t[2, 1] - t[0, 1]) - (t[1, 1] - t[0, 1]) * (t[2, 0] - t[0, 0])
                if s_av != 0.0 and s_av * s_ap <= 0.0:
                    ok = False
                    break
                a_ap, d_ap = _anisotropie(p, t)
                if a_ap > max(aniso_max, a_av * 1.25):
                    ok = False
                    break
                if d_av > 0.0:
                    r = d_ap / d_av
                    if r > densite_max or r < 1.0 / densite_max:
                        ok = False
                        break
        if not ok:
            continue
        # point 9 : ni la composante ni une primitive ne perd sa dernière face
        retirees = 0
        for q in range(ptr[u], ptr[u + 1]):
            f = idx[q]
            if _rang(F, f, v) >= 0:
                retirees += 1
                meme_prim = 0
                for q2 in range(ptr[u], ptr[u + 1]):
                    f2 = idx[q2]
                    if prim_f[f2] == prim_f[f] and _rang(F, f2, v) >= 0:
                        meme_prim += 1
                if viv_prim[prim_f[f]] - meme_prim < 1:
                    ok = False
        if not ok or viv_comp[comp_f[idx[ptr[u]]]] - retirees < 1:
            continue
        # point 8, côté réduit : chaque face d'après reste près de la surface d'origine
        for q in range(ptr[u], ptr[u + 1]):
            f = idx[q]
            if _rang(F, f, v) >= 0:
                continue
            k = _rang(F, f, u)
            a = F[f, (k + 1) % 3]
            b = F[f, (k + 2) % 3]
            nx, ny, nz = _normale(X, v, a, b)
            for e in range(3):
                if e == 0:
                    px = (X[v, 0] + X[a, 0] + X[b, 0]) / 3.0
                    py = (X[v, 1] + X[a, 1] + X[b, 1]) / 3.0
                    pz = (X[v, 2] + X[a, 2] + X[b, 2]) / 3.0
                else:
                    w = a if e == 1 else b
                    px, py, pz = 0.5 * (X[v, 0] + X[w, 0]), 0.5 * (X[v, 1] + X[w, 1]), 0.5 * (X[v, 2] + X[w, 2])
                if not _pres_de_l_origine(X, F0, cles, faces_g, gros, origine, h, dims, px, py, pz, T[v],
                                          nx, ny, nz):
                    ok = False
                    break
            if not ok:
                break
        if not ok:
            continue
        # point 8, côté d'origine : chaque point que portaient les faces de u retrouve une face d'après assez proche
        n_tampon = 0
        for q in range(ptr[u], ptr[u + 1]):
            s = tete[idx[q]]
            while s >= 0:
                meilleur = np.inf
                quelle = -1
                for q2 in range(ptr[u], ptr[u + 1]):
                    g = idx[q2]
                    if _rang(F, g, v) >= 0:
                        continue
                    k = _rang(F, g, u)
                    d2 = _point_face(X, v, F[g, (k + 1) % 3], F[g, (k + 2) % 3], P[s, 0], P[s, 1], P[s, 2])
                    if d2 < meilleur:
                        meilleur, quelle = d2, g
                for q2 in range(ptr[v], ptr[v + 1]):
                    g = idx[q2]
                    if _rang(F, g, u) >= 0:
                        continue
                    d2 = _point_face(X, F[g, 0], F[g, 1], F[g, 2], P[s, 0], P[s, 1], P[s, 2])
                    if d2 < meilleur:
                        meilleur, quelle = d2, g
                if meilleur > Ts[s] * Ts[s]:
                    # le point a pu glisser vers une face voisine : faces vivantes des voisins de u (leurs listes
                    # datent du début de la passe ; une face qui y manque ne fait que refuser davantage)
                    for j in range(m):
                        x = nb[j]
                        for q2 in range(ptr[x], ptr[x + 1]):
                            g = idx[q2]
                            if not vivant[g] or _rang(F, g, u) >= 0:
                                continue
                            d2 = _point_face(X, F[g, 0], F[g, 1], F[g, 2], P[s, 0], P[s, 1], P[s, 2])
                            if d2 < meilleur:
                                meilleur, quelle = d2, g
                if quelle < 0 or meilleur > Ts[s] * Ts[s]:
                    ok = False
                    break
                tampon_s[n_tampon] = s
                tampon_f[n_tampon] = quelle
                n_tampon += 1
                s = suivant[s]
            if not ok:
                break
        if not ok:
            continue
        # effondrement u → v
        for q in range(ptr[u], ptr[u + 1]):
            f = idx[q]
            for k in range(3):
                touche[F[f, k]] = True
            if _rang(F, f, v) >= 0:
                vivant[f] = False
                viv_comp[comp_f[f]] -= 1
                viv_prim[prim_f[f]] -= 1
                retire += 1
                continue
            k = _rang(F, f, u)
            c_u = C[f, k]
            for i in range(nm):
                if mk[i] == c_u:
                    C[f, k] = mv[i]
                    break
            F[f, k] = v
        for q in range(ptr[v], ptr[v + 1]):
            f = idx[q]
            for k in range(3):
                touche[F[f, k]] = True
        for i in range(10):
            Q[v, i] += Q[u, i]
        for q in range(ptr[u], ptr[u + 1]):
            tete[idx[q]] = -1
        for i in range(n_tampon):
            s = tampon_s[i]
            suivant[s] = tete[tampon_f[i]]
            tete[tampon_f[i]] = s
        effondres += 1
    return retire, effondres


# ------------------------------------------------------------------------------------------------ lecture brute

def _brut(gltf: dict, binaire: bytes, index: int) -> np.ndarray:
    """Valeurs BRUTES d'un accesseur (type de composante d'origine, sans normalisation) : (count, composantes)."""
    acc = gltf["accessors"][index]
    if acc.get("sparse"):
        raise ValueError("accesseur %d creux (sparse) : non suivi" % index)
    n = int(acc["count"])
    k = COMPOSANTES[acc["type"]]
    dtype = np.dtype(TYPES[acc["componentType"]])
    if "bufferView" not in acc:
        return np.zeros((n, k), dtype)
    vue = gltf["bufferViews"][acc["bufferView"]]
    if vue.get("buffer", 0) != 0:
        raise ValueError("accesseur %d hors du tampon du GLB" % index)
    debut = int(vue.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    pas = int(vue.get("byteStride") or k * dtype.itemsize)
    if n == 0:
        return np.zeros((0, k), dtype)
    brut = np.frombuffer(bytes(binaire[debut:debut + pas * (n - 1) + k * dtype.itemsize]), dtype=np.uint8)
    lignes = np.lib.stride_tricks.as_strided(brut, shape=(n, k * dtype.itemsize), strides=(pas, 1))
    return np.ascontiguousarray(lignes).view(dtype).reshape(n, k)


def _reel(gltf: dict, brut: np.ndarray, index: int) -> np.ndarray:
    acc = gltf["accessors"][index]
    valeurs = brut.astype(np.float64)
    if acc.get("normalized") and np.issubdtype(brut.dtype, np.integer):
        valeurs /= float(np.iinfo(brut.dtype).max)
    return valeurs


def _entier(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _instances_par_maillage(gltf: dict) -> dict[int, int]:
    """Nombre de nœuds dessinés qui portent chaque maillage (scène par défaut, ou toutes les racines)."""
    noeuds = gltf.get("nodes", [])
    scenes = gltf.get("scenes", [])
    s = gltf.get("scene", 0 if scenes else None)
    if _entier(s) and 0 <= s < len(scenes):
        racines = list(scenes[s].get("nodes", []))
    else:
        enfants = {c for n in noeuds for c in n.get("children", [])}
        racines = [i for i in range(len(noeuds)) if i not in enfants]
    compte: dict[int, int] = {}
    pile, vus = list(racines), set()
    while pile:
        i = pile.pop()
        if not _entier(i) or i in vus or not 0 <= i < len(noeuds):
            continue
        vus.add(i)
        m = noeuds[i].get("mesh")
        if _entier(m):
            compte[m] = compte.get(m, 0) + 1
        pile.extend(noeuds[i].get("children", []))
    return compte


def _faces_de(gltf: dict, binaire: bytes, prim: dict, n_sommets: int) -> np.ndarray | None:
    if prim.get("mode", 4) != 4:
        return None
    if "indices" in prim:
        i = _brut(gltf, binaire, prim["indices"]).reshape(-1).astype(np.int64)
    else:
        i = np.arange(n_sommets, dtype=np.int64)
    return i[: len(i) - len(i) % 3].reshape(-1, 3)


# ------------------------------------------------------------------------------------------------ un maillage

def _canon(bruts: dict, cibles: list, n: int, garder: Callable[[str], bool]) -> np.ndarray:
    """Indice canonique de chaque sommet : le premier sommet aux mêmes octets sur les attributs gardés."""
    lignes = [bruts[nom].view(np.uint8).reshape(n, -1) for nom in sorted(bruts) if garder(nom)]
    lignes += [c[nom].view(np.uint8).reshape(n, -1) for c in cibles for nom in sorted(c) if garder(nom)]
    cle = np.ascontiguousarray(np.concatenate(lignes, axis=1))
    vue = cle.view(np.dtype((np.void, cle.shape[1]))).reshape(-1)
    _, premier, inverse = np.unique(vue, return_index=True, return_inverse=True)
    return premier[inverse.reshape(-1)]


class _Maillage:
    """Les primitives triangulaires d'un maillage, soudées en un seul graphe de positions.

    Un « coin » est un sommet glTF d'une primitive (après fusion des sommets aux octets identiques) ; deux coins de
    primitives différentes ne sont jamais le même coin, si bien qu'une frontière de matière se comporte comme une
    couture."""

    def __init__(self, gltf: dict, binaire: bytes, i_m: int, *, sans_atlas: bool = False,
                 laissees: frozenset = frozenset()):
        self.i_m = i_m
        self.sans_atlas = sans_atlas
        self.prims: list[dict[str, Any]] = []
        X_coins, F_coins, F_exacts, etiquettes, UV_coins, peau_j, peau_w = [], [], [], [], [], [], []
        decalage = 0
        self.a_uv = False          # une primitive sans coordonnées de texture a un atlas nul : contrôles sans objet
        self.a_peau = False
        for i_p, prim in enumerate(gltf["meshes"][i_m].get("primitives", [])):
            attrs = prim.get("attributes", {})
            if "POSITION" not in attrs or i_p in laissees:
                continue
            pos_brut = _brut(gltf, binaire, attrs["POSITION"])
            faces = _faces_de(gltf, binaire, prim, len(pos_brut))
            if faces is None or not len(faces):
                continue
            if faces.max() >= len(pos_brut) or faces.min() < 0:
                raise ValueError("primitive %d du maillage %d : indice hors des sommets" % (i_p, i_m))
            noms = sorted(attrs)
            bruts = {nom: _brut(gltf, binaire, attrs[nom]) for nom in noms}
            cibles = [{nom: _brut(gltf, binaire, t[nom]) for nom in sorted(t)} for t in prim.get("targets", [])]
            # fusion sans perte : deux sommets dont TOUS les octets (attributs et cibles) sont égaux n'en font qu'un ;
            # pour la recuisson, l'atlas (coordonnées de texture, tangentes) sera refait : il ne sépare plus rien
            canon_exact = _canon(bruts, cibles, len(pos_brut), lambda nom: True)
            canon = canon_exact if not sans_atlas else _canon(
                bruts, cibles, len(pos_brut), lambda nom: not (nom.startswith("TEXCOORD_") or nom == "TANGENT"))
            F_exacts.append(canon_exact[faces] + decalage)
            faces = canon[faces]
            self.prims.append({"indice": i_p, "decalage": decalage, "n": len(pos_brut), "bruts": bruts,
                               "cibles": cibles, "faces_avant": int(len(faces))})
            X_coins.append(_reel(gltf, pos_brut, attrs["POSITION"]))
            F_coins.append(faces + decalage)
            etiquettes.append(np.full(len(faces), len(self.prims) - 1, np.int64))
            if "TEXCOORD_0" in attrs:
                UV_coins.append(_reel(gltf, bruts["TEXCOORD_0"], attrs["TEXCOORD_0"])[:, :2])
                self.a_uv = True
            else:
                UV_coins.append(np.zeros((len(pos_brut), 2)))
            if "JOINTS_0" in attrs and "WEIGHTS_0" in attrs:
                peau_j.append(bruts["JOINTS_0"].astype(np.int64))
                peau_w.append(_reel(gltf, bruts["WEIGHTS_0"], attrs["WEIGHTS_0"]))
                self.a_peau = True
            else:
                peau_j.append(np.full((len(pos_brut), 4), -1, np.int64))
                peau_w.append(np.zeros((len(pos_brut), 4)))
            decalage += len(pos_brut)
        if not self.prims:
            self.vide = True
            return
        self.vide = False
        Xc = np.concatenate(X_coins)
        self.C = np.ascontiguousarray(np.concatenate(F_coins))
        self.C_exact = np.ascontiguousarray(np.concatenate(F_exacts))      # coins d'origine (atlas d'origine)
        self.etiquette = np.concatenate(etiquettes)
        self.UV = np.ascontiguousarray(np.concatenate(UV_coins))
        diag = float(np.linalg.norm(np.ptp(Xc, axis=0))) or 1.0
        cles = np.round((Xc - Xc.min(axis=0)) / (diag * SOUDURE_RELATIVE)).astype(np.int64)
        _, inverse = np.unique(cles, axis=0, return_inverse=True)
        inverse = inverse.reshape(-1)
        self.soude = inverse
        nv = int(inverse.max()) + 1
        X = np.zeros((nv, 3))
        X[inverse] = Xc
        self.X = X
        F = inverse[self.C]
        degeneree = (F[:, 0] == F[:, 1]) | (F[:, 1] == F[:, 2]) | (F[:, 0] == F[:, 2])
        # une primitive dont toutes les faces sont dégénérées (soudées en un point ou une ligne) serait récrite vide :
        # elle n'est pas suivie, ses octets restent (point 10)
        vides = frozenset(self.prims[r]["indice"] for r in range(len(self.prims))
                          if degeneree[self.etiquette == r].all())
        if vides:
            self.__init__(gltf, binaire, i_m, sans_atlas=sans_atlas, laissees=laissees | vides)
            return
        self.degenerees = int(degeneree.sum())
        self.F = np.ascontiguousarray(F)
        self.vivant = ~degeneree
        self.F0 = self.F.copy()                       # le maillage dense, gardé pour la recuisson
        self.vivant0 = self.vivant.copy()
        Jc = np.concatenate(peau_j)
        Wc = np.concatenate(peau_w)
        k = min(Jc.shape[1], Wc.shape[1])
        Jw = np.full((nv, k), -1, np.int64)
        Ww = np.zeros((nv, k))
        Jw[inverse] = Jc[:, :k]
        Ww[inverse] = Wc[:, :k]
        self.Jw = np.ascontiguousarray(Jw) if self.a_peau else np.zeros((nv, 0), np.int64)
        self.Ww = np.ascontiguousarray(Ww) if self.a_peau else np.zeros((nv, 0))
        self.diag = diag

    def faces_vivantes(self) -> int:
        return int(self.vivant.sum())

    def lignes(self) -> tuple[np.ndarray, np.ndarray]:
        """(face, rang) de chaque arête de face posée sur une ligne de caractère (bord, non-variété, couture,
        frontière de matière, sens incohérent)."""
        F, C = self.F[self.vivant], self.C[self.vivant]
        faces = np.flatnonzero(self.vivant)
        a = np.concatenate([F[:, 0], F[:, 1], F[:, 2]])
        b = np.concatenate([F[:, 1], F[:, 2], F[:, 0]])
        ca = np.concatenate([C[:, 0], C[:, 1], C[:, 2]])
        cb = np.concatenate([C[:, 1], C[:, 2], C[:, 0]])
        rangs = np.repeat(np.arange(3), len(F))
        f_of = np.tile(faces, 3)
        bas, haut = np.minimum(a, b), np.maximum(a, b)
        sens = a < b
        c_bas = np.where(sens, ca, cb)
        c_haut = np.where(sens, cb, ca)
        cle = bas * (int(self.X.shape[0]) + 1) + haut
        o = np.argsort(cle, kind="stable")
        ks = cle[o]
        debut = np.r_[0, np.flatnonzero(np.diff(ks)) + 1]
        compte = np.diff(np.r_[debut, len(ks)])
        ligne_groupe = compte != 2
        deux = np.flatnonzero(compte == 2)
        i0, i1 = o[debut[deux]], o[debut[deux] + 1]
        ligne_groupe[deux] = (c_bas[i0] != c_bas[i1]) | (c_haut[i0] != c_haut[i1]) | (sens[i0] == sens[i1])
        groupe = np.repeat(np.arange(len(debut)), compte)
        sur_ligne = np.empty(len(ks), bool)
        sur_ligne[o] = ligne_groupe[groupe]
        return f_of[sur_ligne].astype(np.int64), rangs[sur_ligne].astype(np.int64)

    def contacts(self) -> dict[str, Any]:
        """Sommets d'appui : pour chaque paire de morceaux (composantes connexes par les arêtes) à portée de contact,
        les deux sommets les plus proches l'un de l'autre restent fixes.

        Portée : le contact du juge (`juge_3d.solidite.CONTACT_RELATIF` de la diagonale) plus la longueur médiane
        des arêtes (le juge mesure entre surfaces, la recherche se fait entre sommets). Les deux sommets d'appui
        gardés, l'écart géométrique de la paire ne dépasse jamais celui qu'ils réalisent dans le dense. Figer toute
        la zone de contact est faux : mesuré le 28/11, les couches presque confondues d'une reconstruction
        immobilisaient ainsi 32 à 39 % des sommets de la lanterne et le budget n'était plus atteint."""
        if getattr(self, "_contacts", None) is not None:
            return self._contacts
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        from scipy.spatial import cKDTree

        try:
            from juge_3d import solidite as _solidite
            relatif = float(_solidite.CONTACT_RELATIF)
        except Exception:  # noqa: BLE001 — la définition du juge, recopiée, sert de repli dit
            relatif = CONTACT_RELATIF
        n = self.X.shape[0]
        Fv = self.F[self.vivant]
        a = np.concatenate([Fv[:, 0], Fv[:, 1], Fv[:, 2]])
        b = np.concatenate([Fv[:, 1], Fv[:, 2], Fv[:, 0]])
        _, etiquette = connected_components(coo_matrix((np.ones(len(a), np.int8), (a, b)), shape=(n, n)),
                                            directed=False)
        ids = np.unique(Fv.reshape(-1))
        morceaux = int(len(np.unique(etiquette[ids])))
        fixe = np.zeros(n, np.bool_)
        indetermines = 0
        paires = 0
        paires_de_morceaux = np.zeros((0, 2), np.int64)
        arete = float(np.median(np.linalg.norm(self.X[a] - self.X[b], axis=1))) if len(a) else 0.0
        rayon = relatif * self.diag + arete
        if morceaux > 1:
            # pour chaque sommet : le sommet le plus proche d'un AUTRE morceau dans la portée (distance, morceau)
            distance = np.full(len(ids), np.inf)
            voisin = np.full(len(ids), -1, np.int64)
            arbre = cKDTree(self.X[ids])
            a_traiter = np.arange(len(ids))
            k = 16
            while len(a_traiter):
                kk = min(k, len(ids))
                restants = []
                # par tranches de VOISINS_PAR_TRANCHE voisins : à k = 4096, tous les sommets d'un maillage dense
                # d'un seul tenant demandaient ensemble 221 664 × 4096 voisins (14 Go, scène du phare, 28/11)
                pas = max(1, VOISINS_PAR_TRANCHE // kk)
                for debut in range(0, len(a_traiter), pas):
                    tranche = a_traiter[debut:debut + pas]
                    d, j = arbre.query(self.X[ids[tranche]], k=kk, distance_upper_bound=rayon, workers=4)
                    d, j = d.reshape(len(tranche), -1), j.reshape(len(tranche), -1)
                    dans = np.isfinite(d)
                    lab = etiquette[ids[np.where(dans, j, 0)]]
                    autre = dans & (lab != etiquette[ids[tranche]][:, None])
                    trouve = autre.any(axis=1)
                    premier = np.argmax(autre, axis=1)          # voisins triés : le premier d'un autre morceau
                    ici = tranche[trouve]
                    distance[ici] = d[trouve, premier[trouve]]
                    voisin[ici] = lab[trouve, premier[trouve]]
                    # les kk voisins sont tous du même morceau et dans la portée : un autre morceau peut être plus loin
                    restants.append(tranche[~trouve & dans[:, -1]])
                a_traiter = np.concatenate(restants) if restants else a_traiter[:0]
                if kk == len(ids) or k >= VOISINS_DE_CONTACT_MAX:
                    indetermines = int(len(a_traiter)) if kk < len(ids) else 0
                    break
                k *= 4
            avec = np.flatnonzero(voisin >= 0)
            if len(avec):
                cle = etiquette[ids[avec]].astype(np.int64) * (int(etiquette.max()) + 1) + voisin[avec]
                cles, rang = np.unique(cle, return_inverse=True)
                ordre = np.lexsort((distance[avec], rang))           # par paire, du plus proche au plus loin
                premiers = ordre[np.r_[0, np.flatnonzero(np.diff(rang[ordre])) + 1]]
                fixe[ids[avec[premiers]]] = True                      # le sommet d'appui de chaque morceau
                paires = int(len(cles))
                base = int(etiquette.max()) + 1
                paires_de_morceaux = np.stack([cles // base, cles % base], axis=1).astype(np.int64)
        self._contacts = {"maillage": self.i_m, "morceaux": morceaux, "portee": rayon, "paires_en_contact": paires,
                          "fixe": fixe, "sommets_fixes": int(fixe.sum()), "indetermines": indetermines,
                          "composante": etiquette.astype(np.int64), "paires_de_morceaux": paires_de_morceaux}
        return self._contacts

    def pieces(self) -> dict[str, Any]:
        """Pièces, tolérances, points d'origine et grille de la surface d'origine (points 8 et 9 de l'en-tête).

        La tolérance d'une pièce (composante connexe) est la plus grande de deux mesures du juge : sa distance de
        contact (`juge_3d.solidite.CONTACT_RELATIF`) prise sur la diagonale de la boîte de la pièce, et
        `COUCHES_ADMISES` couche de sa trame sur l'objet (pièces en contact, paires de `contacts`) ; en paroi mince
        (nappe opposée à moins d'une couche), `TOLERANCE_EN_COUCHES` couche au plus. Les points d'origine sont les sommets et les centres des faces denses ; chacun est
        porté par une face vivante, d'abord la sienne. La grille range les faces denses par cellules de deux
        longueurs d'arête médianes (au moins 1/1024 de la diagonale, pour borner le nombre de cellules)."""
        if getattr(self, "_pieces", None) is not None:
            return self._pieces
        try:
            from juge_3d import solidite as _solidite
            resolution, contact = int(_solidite.RESOLUTION), float(_solidite.CONTACT_RELATIF)
        except Exception:  # noqa: BLE001 — la définition du juge, recopiée, sert de repli dit
            resolution, contact = RESOLUTION_DU_JUGE, CONTACT_RELATIF
        etiquette = self.contacts()["composante"]
        n_comp = int(etiquette.max()) + 1 if len(etiquette) else 0
        vivantes = np.flatnonzero(self.vivant)
        Fv = self.F[vivantes]
        dans_une_face = np.zeros(self.X.shape[0], bool)
        dans_une_face[Fv.reshape(-1)] = True
        bas = np.full((n_comp, 3), np.inf)
        haut = np.full((n_comp, 3), -np.inf)
        np.minimum.at(bas, etiquette[dans_une_face], self.X[dans_une_face])
        np.maximum.at(haut, etiquette[dans_une_face], self.X[dans_une_face])
        diagonale = np.where(np.isfinite(bas).all(axis=1), np.linalg.norm(haut - bas, axis=1), 0.0)
        # assemblages : les pièces que le juge tient en contact (paires d'appui de `contacts`) forment un objet ; la
        # couche du juge se prend sur l'objet (son rayon englobant, centre de sa boîte) : une nappe qui reste dans
        # sa couche est lue au même endroit. Une pièce isolée d'une grande scène est son propre objet.
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        paires_m = self.contacts()["paires_de_morceaux"]
        if n_comp:
            _, objet = connected_components(coo_matrix((np.ones(len(paires_m), np.int8),
                                                        (paires_m[:, 0], paires_m[:, 1])), shape=(n_comp, n_comp)),
                                            directed=False)
        else:
            objet = np.zeros(0, np.int64)
        ids = np.flatnonzero(dans_une_face)
        n_obj = int(objet.max()) + 1 if len(objet) else 0
        ob_s = objet[etiquette[ids]] if len(ids) else np.zeros(0, np.int64)
        bas_o = np.full((n_obj, 3), np.inf)
        haut_o = np.full((n_obj, 3), -np.inf)
        np.minimum.at(bas_o, ob_s, self.X[ids])
        np.maximum.at(haut_o, ob_s, self.X[ids])
        centre_o = np.where(np.isfinite(bas_o), 0.5 * (bas_o + haut_o), 0.0)
        rayon_o = np.zeros(n_obj)
        np.maximum.at(rayon_o, ob_s, np.linalg.norm(self.X[ids] - centre_o[ob_s], axis=1))
        couche_o = COUCHE_DU_JUGE_PX * 2.0 * rayon_o / max(resolution - 1, 1)
        couche_comp = couche_o[objet] if n_comp else np.zeros(0)
        tolerance_comp = np.maximum(contact * diagonale, COUCHES_ADMISES * couche_comp)
        comp_f = np.ascontiguousarray(etiquette[self.F[:, 0]])
        T = tolerance_comp[etiquette].copy()
        couche = float(couche_o.max()) if n_obj else 0.0
        # paroi mince : là où une nappe tournée à l'opposé est à moins d'une couche de son objet, chaque nappe
        # s'écarte d'une demi-couche au plus (l'envers ne passe jamais devant l'endroit). Recherche sur une grille
        # par octave de couche (une cellule couvre la couche de chaque sommet de l'octave), voisins de tout le
        # maillage, arrêtée au premier trouvé.
        en_paroi = 0
        rc = couche_comp[etiquette[ids]] if len(ids) else np.zeros(0)
        a_chercher = np.flatnonzero((T[ids] > TOLERANCE_EN_COUCHES * rc) & (rc > 0))
        if len(a_chercher):
            N0 = np.zeros_like(self.X)
            nf = np.cross(self.X[Fv[:, 1]] - self.X[Fv[:, 0]], self.X[Fv[:, 2]] - self.X[Fv[:, 0]])
            for k in range(3):
                np.add.at(N0, Fv[:, k], nf)
            N0 /= np.maximum(np.linalg.norm(N0, axis=1, keepdims=True), 1e-300)
            N0 = np.ascontiguousarray(N0)
            bas_m = self.X[ids].min(axis=0)
            etendue_m = float((self.X[ids].max(axis=0) - bas_m).max())
            octave = np.floor(np.log2(rc[a_chercher])).astype(np.int64)
            for oc in np.unique(octave):
                ici = a_chercher[octave == oc]
                cellule = max(float(2.0 ** (oc + 1)), etendue_m / 2.0e6)
                cel = np.floor((self.X[ids] - bas_m) / cellule).astype(np.int64)
                dims_m = (cel.max(axis=0) + 1).astype(np.int64)
                cles_m = cel[:, 0] + dims_m[0] * (cel[:, 1] + dims_m[1] * cel[:, 2])
                rang = np.argsort(cles_m, kind="stable")
                marque = _parois_minces(self.X, N0, np.ascontiguousarray(ids[ici]), np.ascontiguousarray(cel[ici]),
                                        np.ascontiguousarray(rc[ici]), np.ascontiguousarray(ids[rang]),
                                        np.ascontiguousarray(cles_m[rang]), dims_m)
                oppose = ids[ici][marque]
                T[oppose] = np.minimum(T[oppose], TOLERANCE_EN_COUCHES * rc[ici][marque])
                en_paroi += int(len(oppose))
        T = np.ascontiguousarray(T)
        # points d'origine : sommets des faces vivantes (portés par une de leurs faces) puis centres des faces
        porteuse = np.full(self.X.shape[0], -1, np.int64)
        for k in range(3):
            porteuse[Fv[:, k]] = vivantes
        sommets = np.flatnonzero(porteuse >= 0)
        P = np.ascontiguousarray(np.concatenate([self.X[sommets], self.X[Fv].mean(axis=1)]))
        portee_par = np.concatenate([porteuse[sommets], vivantes]).astype(np.int64)
        Ts = np.ascontiguousarray(np.concatenate([T[sommets], T[Fv].min(axis=1)]))
        tete = np.full(self.F.shape[0], -1, np.int64)
        suivant = np.full(len(P), -1, np.int64)
        _chainer(portee_par, tete, suivant)
        # grille de la surface d'origine
        aretes = np.linalg.norm(self.X[Fv[:, [1, 2, 0]]] - self.X[Fv], axis=2).reshape(-1) if len(Fv) else \
            np.zeros(1)
        o = self.X[sommets].min(axis=0) if len(sommets) else np.zeros(3)
        etendue = (self.X[sommets].max(axis=0) - o) if len(sommets) else np.zeros(3)
        h = max(2.0 * float(np.median(aretes)), float(np.linalg.norm(etendue)) / 1024.0, 1e-12)
        dims = np.maximum(np.ceil(etendue / h).astype(np.int64) + 1, 1)
        cles, faces_g, gros = _grille_de_l_origine(self.X, self.F0, self.vivant0, o, h, dims, CELLULES_PAR_FACE)
        self._pieces = {"comp_f": comp_f, "T": T, "tolerance_comp": tolerance_comp, "couche": couche,
                        "sommets_en_paroi_mince": int(en_paroi),
                        "viv_comp": np.bincount(comp_f[self.vivant], minlength=n_comp).astype(np.int64),
                        "viv_prim": np.bincount(self.etiquette[self.vivant],
                                                minlength=len(self.prims)).astype(np.int64),
                        "P": P, "Ts": Ts, "tete": tete, "suivant": suivant,
                        "tampon_s": np.empty(len(P), np.int64), "tampon_f": np.empty(len(P), np.int64),
                        "cles": cles, "faces_g": faces_g, "gros": gros, "o": o.astype(np.float64), "h": float(h),
                        "dims": dims.astype(np.int64)}
        return self._pieces

    def reduire(self, cible: int, journal: list) -> None:
        bf, bk = self.lignes()
        Q = _quadriques(self.X, self.F, self.vivant, bf, bk, POIDS_DES_BORDS)
        poids_peau = POIDS_DE_LA_PEAU if self.a_peau else 0.0
        fixe = self.contacts()["fixe"]
        p = self.pieces()
        prim_f = np.ascontiguousarray(self.etiquette.astype(np.int64))
        while True:
            vivantes = self.faces_vivantes()
            if vivantes <= cible:
                break
            ptr, idx = _csr(self.F, self.vivant, self.X.shape[0])
            cu, cv, cout = _candidats(self.X, self.F, self.vivant, Q, self.Jw, self.Ww, poids_peau)
            ordre = np.argsort(cout, kind="stable")
            a_retirer = int(min(vivantes - cible, max(1, PART_PAR_PASSE * vivantes)))
            retire, effondres = _passe(self.X, self.F, self.C, self.vivant, Q, self.UV, bool(self.a_uv and not self.sans_atlas), ptr, idx,
                                       cu, cv, ordre, a_retirer, COS_RETOURNEMENT, QUALITE_MINIMALE,
                                       ANISOTROPIE_UV, DENSITE_UV, DEGRE_MAXIMAL, fixe, p["comp_f"], prim_f,
                                       p["viv_comp"], p["viv_prim"], p["T"], p["P"], p["Ts"], p["tete"],
                                       p["suivant"], p["tampon_s"], p["tampon_f"], self.F0, p["cles"],
                                       p["faces_g"], p["gros"], p["o"], p["h"], p["dims"])
            journal.append({"maillage": self.i_m, "faces": vivantes, "retirees": int(retire),
                            "effondrements": int(effondres)})
            if retire < max(1, 0.002 * vivantes):
                break                                   # les lignes de caractère retiennent le reste


# ------------------------------------------------------------------------------------------------ écriture

def _ajouter_vue(gltf: dict, binaire: bytearray, octets: bytes, cible: int | None) -> int:
    while len(binaire) % 4:
        binaire.append(0)
    vue = {"buffer": 0, "byteOffset": len(binaire), "byteLength": len(octets)}
    if cible:
        vue["target"] = cible
    binaire.extend(octets)
    gltf["bufferViews"].append(vue)
    return len(gltf["bufferViews"]) - 1


def _ajouter_accesseur_brut(gltf: dict, binaire: bytearray, modele: dict, valeurs: np.ndarray,
                            bornes: bool, cible: int | None = 34962) -> int:
    """Accesseur de même nature que `modele` (type de composante, type, normalisation) aux valeurs données."""
    v = np.ascontiguousarray(valeurs)
    acc = {"bufferView": _ajouter_vue(gltf, binaire, v.tobytes(), cible), "componentType": modele["componentType"],
           "count": int(v.shape[0]), "type": modele["type"]}
    if modele.get("normalized"):
        acc["normalized"] = True
    if bornes and v.shape[0]:
        reel = v.astype(np.float64)
        if modele.get("normalized") and np.issubdtype(v.dtype, np.integer):
            reel = reel / float(np.iinfo(v.dtype).max)
        acc["min"] = [float(x) for x in reel.min(axis=0)]
        acc["max"] = [float(x) for x in reel.max(axis=0)]
        if np.issubdtype(v.dtype, np.integer) and not modele.get("normalized"):
            acc["min"] = [int(x) for x in v.min(axis=0)]
            acc["max"] = [int(x) for x in v.max(axis=0)]
    for cle in ("name",):
        if cle in modele:
            acc[cle] = modele[cle]
    gltf["accessors"].append(acc)
    return len(gltf["accessors"]) - 1


def _reecrire(gltf: dict, binaire: bytearray, maillages: list[_Maillage]) -> None:
    for mm in maillages:
        primitives = gltf["meshes"][mm.i_m]["primitives"]
        for r, p in enumerate(mm.prims):
            prim = primitives[p["indice"]]
            garde = mm.vivant & (mm.etiquette == r)
            coins = mm.C[garde] - p["decalage"]
            utiles, locales = np.unique(coins.reshape(-1), return_inverse=True)
            locales = locales.reshape(-1, 3)
            attrs = prim["attributes"]
            nouveaux = {}
            for nom in sorted(attrs):
                modele = gltf["accessors"][attrs[nom]]
                nouveaux[nom] = _ajouter_accesseur_brut(gltf, binaire, modele, p["bruts"][nom][utiles],
                                                        bornes=(nom == "POSITION"))
            attrs.update(nouveaux)
            for t, cible in enumerate(p["cibles"]):
                for nom in sorted(cible):
                    modele = gltf["accessors"][prim["targets"][t][nom]]
                    prim["targets"][t][nom] = _ajouter_accesseur_brut(
                        gltf, binaire, modele, cible[nom][utiles], bornes=(nom == "POSITION"))
            if len(utiles) <= 65535:
                indices = locales.reshape(-1).astype(np.uint16)
                modele = {"componentType": 5123, "type": "SCALAR"}
            else:
                indices = locales.reshape(-1).astype(np.uint32)
                modele = {"componentType": 5125, "type": "SCALAR"}
            prim["indices"] = _ajouter_accesseur_brut(gltf, binaire, modele, indices.reshape(-1, 1), bornes=False,
                                                      cible=34963)
            prim["mode"] = 4
    _retirer_accesseurs_orphelins(gltf)


def _retirer_accesseurs_orphelins(gltf: dict) -> None:
    """Retire les accesseurs que plus rien ne désigne et renumérote les références."""
    refs: list[tuple[dict, Any]] = []
    for m in gltf.get("meshes", []):
        for prim in m.get("primitives", []):
            refs += [(prim["attributes"], nom) for nom in prim.get("attributes", {})]
            if "indices" in prim:
                refs.append((prim, "indices"))
            for t in prim.get("targets", []):
                refs += [(t, nom) for nom in t]
    for peau in gltf.get("skins", []):
        if "inverseBindMatrices" in peau:
            refs.append((peau, "inverseBindMatrices"))
    for anim in gltf.get("animations", []):
        for s in anim.get("samplers", []):
            refs += [(s, "input"), (s, "output")]
    utilises = sorted({c[k] for c, k in refs if _entier(c[k])})
    nouvel = {a: i for i, a in enumerate(utilises)}
    gltf["accessors"] = [gltf["accessors"][a] for a in utilises]
    for c, k in refs:
        if _entier(c[k]):
            c[k] = nouvel[c[k]]


def compter(source: str | Path) -> dict[str, Any]:
    """Triangles dessinés (faces × instances), par maillage, lus dans le document."""
    from monde import glb_lecture
    gltf, binaire = glb_lecture.lire(source)
    instances = _instances_par_maillage(gltf)
    par_maillage = {}
    for i_m, n in instances.items():
        faces = 0
        for prim in gltf["meshes"][i_m].get("primitives", []):
            attrs = prim.get("attributes", {})
            if "POSITION" not in attrs or prim.get("mode", 4) not in (4, 5, 6):
                continue
            nombre = gltf["accessors"][prim["indices"]]["count"] if "indices" in prim else \
                gltf["accessors"][attrs["POSITION"]]["count"]
            faces += nombre // 3 if prim.get("mode", 4) == 4 else max(nombre - 2, 0)
        par_maillage[i_m] = {"faces": int(faces), "instances": int(n)}
    total = sum(v["faces"] * v["instances"] for v in par_maillage.values())
    return {"triangles_dessines": int(total), "maillages": par_maillage}


# ------------------------------------------------------------------------------------------------ recuisson
#
# Quand les coutures de l'atlas retiennent plus de sommets que le budget n'en permet, l'atlas est refait : la
# réduction ne garde alors que les lignes qui ne sont pas des coutures (bords, non-variétés, frontières de matière,
# sauts de normale ou de poids), un atlas neuf est déplié (xatlas), et chaque texture est recuite depuis le maillage
# DENSE, à sa taille d'origine : chaque texel du nouvel atlas lit le point le plus proche du dense dans la même zone
# de matière et du même côté de la surface, et y prend la couleur de l'atlas d'origine. Une carte de normales est
# réexprimée du repère tangent dense dans le repère tangent neuf (que le fichier porte en TANGENT), son relief
# reporté autour de la normale du maillage allégé. Les poids de peau, normales et couleurs des sommets restent ceux des
# sommets d'origine.

ROLE_NORMALE = "normalTexture"
REMPLISSAGE_ATLAS = 4            # texels de marge entre les îlots du nouvel atlas (filtrage bilinéaire et mipmaps)
VOISINS_DENSES = 16              # faces denses candidates par texel (centres les plus proches)


@njit(cache=True)
def _point_triangle(px, py, pz, ax, ay, az, bx, by, bz, cx, cy, cz):
    """Point le plus proche sur un triangle (Ericson, Real-Time Collision Detection 5.1.5) : (d², wa, wb, wc)."""
    abx, aby, abz = bx - ax, by - ay, bz - az
    acx, acy, acz = cx - ax, cy - ay, cz - az
    apx, apy, apz = px - ax, py - ay, pz - az
    d1 = abx * apx + aby * apy + abz * apz
    d2 = acx * apx + acy * apy + acz * apz
    wa, wb, wc = 1.0, 0.0, 0.0
    if d1 <= 0.0 and d2 <= 0.0:
        wa, wb, wc = 1.0, 0.0, 0.0
    else:
        bpx, bpy, bpz = px - bx, py - by, pz - bz
        d3 = abx * bpx + aby * bpy + abz * bpz
        d4 = acx * bpx + acy * bpy + acz * bpz
        if d3 >= 0.0 and d4 <= d3:
            wa, wb, wc = 0.0, 1.0, 0.0
        else:
            vc = d1 * d4 - d3 * d2
            if vc <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
                v = d1 / (d1 - d3)
                wa, wb, wc = 1.0 - v, v, 0.0
            else:
                cpx, cpy, cpz = px - cx, py - cy, pz - cz
                d5 = abx * cpx + aby * cpy + abz * cpz
                d6 = acx * cpx + acy * cpy + acz * cpz
                if d6 >= 0.0 and d5 <= d6:
                    wa, wb, wc = 0.0, 0.0, 1.0
                else:
                    vb = d5 * d2 - d1 * d6
                    if vb <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
                        w = d2 / (d2 - d6)
                        wa, wb, wc = 1.0 - w, 0.0, w
                    else:
                        va = d3 * d6 - d5 * d4
                        if va <= 0.0 and (d4 - d3) >= 0.0 and (d5 - d6) >= 0.0:
                            w = (d4 - d3) / ((d4 - d3) + (d5 - d6))
                            wa, wb, wc = 0.0, 1.0 - w, w
                        else:
                            den = 1.0 / (va + vb + vc)
                            v = vb * den
                            w = vc * den
                            wa, wb, wc = 1.0 - v - w, v, w
    qx = wa * ax + wb * bx + wc * cx
    qy = wa * ay + wb * by + wc * cy
    qz = wa * az + wb * bz + wc * cz
    return (px - qx) ** 2 + (py - qy) ** 2 + (pz - qz) ** 2, wa, wb, wc


@njit(cache=True)
def _tramer(uv, faces, W, H, face_texel, b0, b1, distance):
    """Texels d'une face de l'atlas : ceux dont le centre y tombe, et ceux dont le centre en est à moins de
    `MARGE_DE_TRAME` texel (tramage conservatif : une face plus fine qu'un texel a ses texels, que le filtrage
    bilinéaire lira). Coordonnées barycentriques du point de la face le plus proche du centre."""
    marge = 0.75
    for f in range(faces.shape[0]):
        a, b, c = faces[f, 0], faces[f, 1], faces[f, 2]
        x0, y0 = uv[a, 0] * W, uv[a, 1] * H
        x1, y1 = uv[b, 0] * W, uv[b, 1] * H
        x2, y2 = uv[c, 0] * W, uv[c, 1] * H
        det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if det == 0.0:
            continue
        i0 = max(int(np.floor(min(x0, min(x1, x2)) - 1.5)), 0)
        i1 = min(int(np.ceil(max(x0, max(x1, x2)) + 1.5)), W - 1)
        j0 = max(int(np.floor(min(y0, min(y1, y2)) - 1.5)), 0)
        j1 = min(int(np.ceil(max(y0, max(y1, y2)) + 1.5)), H - 1)
        for j in range(j0, j1 + 1):
            py = j + 0.5
            for i in range(i0, i1 + 1):
                px = i + 0.5
                l0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) / det
                l1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) / det
                l2 = 1.0 - l0 - l1
                d = 0.0
                if l0 < 0.0 or l1 < 0.0 or l2 < 0.0:
                    # point le plus proche sur le triangle (dans le plan de l'atlas)
                    d2, wa, wb, wc = _point_triangle(px, py, 0.0, x0, y0, 0.0, x1, y1, 0.0, x2, y2, 0.0)
                    d = np.sqrt(d2)
                    if d > marge:
                        continue
                    l0, l1 = wa, wb
                t = j * W + i
                if d < distance[t]:
                    distance[t] = d
                    face_texel[t] = f
                    b0[t] = l0
                    b1[t] = l1


@njit(cache=True)
def _choisir(P, Nr, candidats, faces, X, Nd):
    """Pour chaque point, la face dense candidate la plus proche tournée du même côté (sinon la plus proche)."""
    n = P.shape[0]
    sortie_f = np.full(n, -1, np.int64)
    sortie_b = np.zeros((n, 3))
    for i in range(n):
        meilleur, d_m = -1, np.inf
        repli, d_r = -1, np.inf
        bm = (0.0, 0.0, 0.0)
        br = (0.0, 0.0, 0.0)
        for j in range(candidats.shape[1]):
            f = candidats[i, j]
            if f < 0:
                continue
            a, b, c = faces[f, 0], faces[f, 1], faces[f, 2]
            d2, wa, wb, wc = _point_triangle(P[i, 0], P[i, 1], P[i, 2], X[a, 0], X[a, 1], X[a, 2],
                                             X[b, 0], X[b, 1], X[b, 2], X[c, 0], X[c, 1], X[c, 2])
            if d2 < d_r:
                d_r, repli, br = d2, f, (wa, wb, wc)
            if Nd[f, 0] * Nr[i, 0] + Nd[f, 1] * Nr[i, 1] + Nd[f, 2] * Nr[i, 2] > 0.0 and d2 < d_m:
                d_m, meilleur, bm = d2, f, (wa, wb, wc)
        if meilleur >= 0:
            sortie_f[i] = meilleur
            sortie_b[i, 0], sortie_b[i, 1], sortie_b[i, 2] = bm
        else:
            sortie_f[i] = repli
            sortie_b[i, 0], sortie_b[i, 1], sortie_b[i, 2] = br
    return sortie_f, sortie_b


@njit(cache=True)
def _bilineaire(image, u, v, mode_s, mode_t):
    """Échantillonnage bilinéaire (convention glTF : texel (0,0) en haut à gauche). 0 répète, 1 borne, 2 miroir."""
    H, W, K = image.shape
    n = u.shape[0]
    sortie = np.zeros((n, K), np.float32)
    for i in range(n):
        x = u[i] * W - 0.5
        y = v[i] * H - 0.5
        x0 = int(np.floor(x))
        y0 = int(np.floor(y))
        fx = x - x0
        fy = y - y0
        for dj in range(2):
            for di in range(2):
                xi = x0 + di
                yj = y0 + dj
                for axe in range(2):
                    m = mode_s if axe == 0 else mode_t
                    n_ax = W if axe == 0 else H
                    q = xi if axe == 0 else yj
                    if m == 1:
                        q = min(max(q, 0), n_ax - 1)
                    elif m == 2:
                        periode = 2 * n_ax
                        q = q % periode
                        if q >= n_ax:
                            q = periode - 1 - q
                    else:
                        q = q % n_ax
                    if axe == 0:
                        xi = q
                    else:
                        yj = q
                w = (fx if di == 1 else 1.0 - fx) * (fy if dj == 1 else 1.0 - fy)
                for k in range(K):
                    sortie[i, k] += w * image[yj, xi, k]
    return sortie


def _mode_enveloppe(valeur: Any) -> int:
    return {33071: 1, 33648: 2}.get(valeur, 0)


def _tangentes(P: np.ndarray, N: np.ndarray, UV: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Tangentes par sommet (Lengyel), sens glTF : bitangente = cross(N, T)·w ≈ −∂P/∂v (le haut de l'image)."""
    p0, p1, p2 = P[faces[:, 0]], P[faces[:, 1]], P[faces[:, 2]]
    t0, t1, t2 = UV[faces[:, 0]], UV[faces[:, 1]], UV[faces[:, 2]]
    e1, e2 = p1 - p0, p2 - p0
    du1, dv1 = t1[:, 0] - t0[:, 0], t1[:, 1] - t0[:, 1]
    du2, dv2 = t2[:, 0] - t0[:, 0], t2[:, 1] - t0[:, 1]
    r = du1 * dv2 - du2 * dv1
    r = np.where(np.abs(r) > 1e-20, 1.0 / np.where(np.abs(r) > 1e-20, r, 1.0), 0.0)[:, None]
    s_dir = (e1 * dv2[:, None] - e2 * dv1[:, None]) * r
    t_dir = (e2 * du1[:, None] - e1 * du2[:, None]) * r
    aire = 0.5 * np.linalg.norm(np.cross(e1, e2), axis=1)[:, None]
    norme_s = np.linalg.norm(s_dir, axis=1, keepdims=True)
    norme_t = np.linalg.norm(t_dir, axis=1, keepdims=True)
    s_dir = np.where(norme_s > 0, s_dir / np.where(norme_s > 0, norme_s, 1), 0) * aire
    t_dir = np.where(norme_t > 0, t_dir / np.where(norme_t > 0, norme_t, 1), 0) * aire
    T1 = np.zeros_like(P)
    T2 = np.zeros_like(P)
    for k in range(3):
        np.add.at(T1, faces[:, k], s_dir)
        np.add.at(T2, faces[:, k], t_dir)
    T = T1 - N * np.sum(N * T1, axis=1, keepdims=True)
    l = np.linalg.norm(T, axis=1, keepdims=True)
    # tangente indéfinie (atlas dégénéré au sommet) : un vecteur quelconque perpendiculaire à la normale
    secours = np.cross(N, np.where(np.abs(N[:, :1]) < 0.9, [[1.0, 0, 0]], [[0, 1.0, 0]]))
    T = np.where(l > 1e-12, T / np.where(l > 1e-12, l, 1), secours / np.maximum(
        np.linalg.norm(secours, axis=1, keepdims=True), 1e-12))
    w = np.where(np.sum(np.cross(N, T) * -T2, axis=1) < 0.0, -1.0, 1.0)
    return np.concatenate([T, w[:, None]], axis=1)


def _normales_par_coin(P: np.ndarray, faces: np.ndarray) -> np.ndarray:
    N = np.zeros_like(P)
    n = np.cross(P[faces[:, 1]] - P[faces[:, 0]], P[faces[:, 2]] - P[faces[:, 0]])
    for k in range(3):
        np.add.at(N, faces[:, k], n)
    l = np.linalg.norm(N, axis=1, keepdims=True)
    return np.where(l > 0, N / np.where(l > 0, l, 1), [[0, 1.0, 0]])


def _references_de_textures(gltf: dict) -> list[tuple[dict, str, tuple]]:
    """(référence, rôle, chemin) de chaque propriété de texture du document : une clé « …Texture » portant un index."""
    sortie = []

    def parcourir(noeud, chemin):
        if isinstance(noeud, dict):
            for cle, valeur in noeud.items():
                if isinstance(cle, str) and cle.lower().endswith("texture") and isinstance(valeur, dict) \
                        and _entier(valeur.get("index")):
                    sortie.append((valeur, cle, chemin + (cle,)))
                parcourir(valeur, chemin + (cle,))
        elif isinstance(noeud, list):
            for i, valeur in enumerate(noeud):
                parcourir(valeur, chemin + (i,))
    parcourir(gltf.get("materials", []), ("materials",))
    return sortie


def _image_de(gltf: dict, binaire: bytes, i_image: int) -> np.ndarray:
    import io
    from PIL import Image
    image = gltf["images"][i_image]
    if "bufferView" not in image:
        raise ValueError("image %d hors du fichier : non recuite" % i_image)
    vue = gltf["bufferViews"][image["bufferView"]]
    debut = int(vue.get("byteOffset", 0))
    im = Image.open(io.BytesIO(bytes(binaire[debut:debut + int(vue["byteLength"])])))
    if im.mode not in ("L", "LA", "RGB", "RGBA"):
        im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
    return np.asarray(im)


def _taille_image(gltf: dict, binaire: bytes, i_image: int) -> tuple[int, int]:
    import io
    from PIL import Image
    image = gltf["images"][i_image]
    vue = gltf["bufferViews"][image["bufferView"]]
    debut = int(vue.get("byteOffset", 0))
    with Image.open(io.BytesIO(bytes(binaire[debut:debut + int(vue["byteLength"])]))) as im:
        return im.size


def _encoder_png(pixels: np.ndarray) -> bytes:
    import io
    from PIL import Image
    tampon = io.BytesIO()
    Image.fromarray(pixels).save(tampon, "PNG", compress_level=6)
    return tampon.getvalue()


def _dilater(pixels: np.ndarray, couvert: np.ndarray) -> np.ndarray:
    """Chaque texel non couvert prend la valeur du texel couvert le plus proche (marges d'îlots, mipmaps)."""
    import cv2
    if couvert.all() or not couvert.any():
        return pixels
    _, etiquettes = cv2.distanceTransformWithLabels((~couvert).astype(np.uint8), cv2.DIST_L2, 5,
                                                    labelType=cv2.DIST_LABEL_PIXEL)
    plats = np.flatnonzero(couvert.ravel())
    table = np.zeros(int(etiquettes.max()) + 1, np.int64)
    table[etiquettes.ravel()[plats]] = plats
    source = pixels.reshape(-1, pixels.shape[-1]) if pixels.ndim == 3 else pixels.reshape(-1, 1)
    rempli = source[table[etiquettes.ravel()]]
    return rempli.reshape(pixels.shape)


def _recuire(gltf: dict, binaire: bytearray, maillages: list[_Maillage], rapport: dict) -> None:
    """Atlas neuf, attributs des sommets d'origine, textures recuites depuis le dense (voir l'en-tête)."""
    import xatlas
    from scipy.spatial import cKDTree

    refs = _references_de_textures(gltf)
    for ref, _role, _chemin in refs:
        if int(ref.get("texCoord", 0)) != 0 or "KHR_texture_transform" in (ref.get("extensions") or {}):
            raise ValueError("une texture lit un autre jeu de coordonnées ou les transforme : atlas non refait")
    materiaux_traites: dict[int, int] = {}
    autres = set()
    traites_ids = {(mm.i_m, p["indice"]) for mm in maillages for p in mm.prims}
    for i_m, m in enumerate(gltf.get("meshes", [])):
        for i_p, prim in enumerate(m.get("primitives", [])):
            if _entier(prim.get("material")) and (i_m, i_p) not in traites_ids:
                autres.add(prim["material"])
    textures = gltf.get("textures", [])
    nouvelles_images: dict[int, int] = {}
    recuites = []
    for mm in maillages:
        # ---- le dense : faces vivantes d'origine, coins exacts, normales et tangentes d'origine
        prims_mm = gltf["meshes"][mm.i_m]["primitives"]
        n_coins = mm.UV.shape[0]
        Pc = np.zeros((n_coins, 3))
        Nc = np.zeros((n_coins, 3))
        Tc = np.zeros((n_coins, 4))
        a_tangente = np.zeros(n_coins, bool)
        for p in mm.prims:
            attrs = prims_mm[p["indice"]]["attributes"]
            tranche = slice(p["decalage"], p["decalage"] + p["n"])
            Pc[tranche] = _reel(gltf, p["bruts"]["POSITION"], attrs["POSITION"])
            if "NORMAL" in attrs:
                Nc[tranche] = _reel(gltf, p["bruts"]["NORMAL"], attrs["NORMAL"])
            if "TANGENT" in attrs:
                Tc[tranche] = _reel(gltf, p["bruts"]["TANGENT"], attrs["TANGENT"])
                a_tangente[tranche] = True
        dense = mm.vivant0
        Fd_coins = mm.C_exact[dense]
        etiq_d = mm.etiquette[dense]
        sans_normale = np.linalg.norm(Nc, axis=1) == 0
        if sans_normale.any():
            Nc[sans_normale] = _normales_par_coin(Pc, Fd_coins)[sans_normale]
        Nc /= np.maximum(np.linalg.norm(Nc, axis=1, keepdims=True), 1e-12)
        T_calc = _tangentes(Pc, Nc, mm.UV, Fd_coins)
        Tc = np.where(a_tangente[:, None], Tc, T_calc)
        Xd = Pc
        nd = np.cross(Xd[Fd_coins[:, 1]] - Xd[Fd_coins[:, 0]], Xd[Fd_coins[:, 2]] - Xd[Fd_coins[:, 0]])
        nd /= np.maximum(np.linalg.norm(nd, axis=1, keepdims=True), 1e-30)
        # ---- le réduit : coins gardés (sans atlas), atlas neuf
        vivant = mm.vivant
        Fr_coins = mm.C[vivant]
        etiq_r = mm.etiquette[vivant]
        # Un sommet que plusieurs primitives lisent dans les MÊMES accesseurs (matières par zone d'un même
        # maillage) est un seul sommet pour le dépliage : les îlots franchissent les frontières de matière, que
        # chaque face garde par sa primitive. Sans cela, chaque îlot de matière d'une face devient un îlot d'atlas.
        signatures: dict[tuple, int] = {}
        base = int(max(p["n"] for p in mm.prims)) + 1
        sig_coin = np.zeros(n_coins, np.int64)
        for p in mm.prims:
            attrs = prims_mm[p["indice"]]["attributes"]
            sig = tuple((nom, attrs[nom]) for nom in sorted(attrs)
                        if not (nom.startswith("TEXCOORD_") or nom == "TANGENT"))
            sig_coin[p["decalage"]:p["decalage"] + p["n"]] = signatures.setdefault(sig, len(signatures))
        decalage_coin = np.zeros(n_coins, np.int64)
        for p in mm.prims:
            decalage_coin[p["decalage"]:p["decalage"] + p["n"]] = p["decalage"]
        cle_coin = sig_coin * base + (np.arange(n_coins) - decalage_coin)
        cles, premier, Fr = np.unique(cle_coin[Fr_coins.reshape(-1)], return_index=True, return_inverse=True)
        coins = Fr_coins.reshape(-1)[premier]                   # un coin représentant par sommet du dépliage
        Fr = Fr.reshape(-1, 3)
        Pr = Pc[coins]
        atlas = xatlas.Atlas()
        atlas.add_mesh(Pr.astype(np.float32), Fr.astype(np.uint32))
        tailles = []
        materiaux_mm = {prims_mm[p["indice"]].get("material") for p in mm.prims}
        for ref, _role, chemin in refs:
            if _entier(chemin[1]) and chemin[1] in materiaux_mm:
                source = textures[ref["index"]].get("source")
                if _entier(source):
                    tailles.append(max(_taille_image(gltf, binaire, source)))
        resolution = max(tailles) if tailles else 2048
        options_pack = xatlas.PackOptions()
        options_pack.resolution = int(resolution)
        options_pack.padding = REMPLISSAGE_ATLAS
        options_pack.bilinear = True
        options_pack.rotate_charts = True
        atlas.generate(xatlas.ChartOptions(), options_pack)
        vmap, Fn, UVn = atlas[0]
        Fn = Fn.astype(np.int64)
        if len(Fn) != len(Fr):
            raise ValueError("le dépliage n'a pas rendu une face par face (%d ≠ %d)" % (len(Fn), len(Fr)))
        coin_de = coins[vmap]                                   # sommet neuf → coin d'origine (sans atlas)
        local_de = cles[vmap] % base                            # son rang dans les accesseurs de sa signature
        Pn = Pc[coin_de]
        Nn = Nc[coin_de]
        Tn = _tangentes(Pn, Nn, UVn.astype(np.float64), Fn)
        nr = np.cross(Pn[Fn[:, 1]] - Pn[Fn[:, 0]], Pn[Fn[:, 2]] - Pn[Fn[:, 0]])
        nr /= np.maximum(np.linalg.norm(nr, axis=1, keepdims=True), 1e-30)
        rapport.setdefault("atlas", []).append({"maillage": mm.i_m, "resolution": int(resolution),
                                                "ilots": int(atlas.chart_count),
                                                "occupation": round(float(atlas.utilization[0]) if hasattr(
                                                    atlas.utilization, "__len__") else float(atlas.utilization), 4),
                                                "sommets": int(len(vmap)), "faces": int(len(Fn))})
        # ---- arbres des faces denses, par zone de matière
        arbres = {}
        for r in range(len(mm.prims)):
            ids = np.flatnonzero(etiq_d == r)
            if len(ids):
                centres = Xd[Fd_coins[ids]].mean(axis=1)
                arbres[r] = (ids, cKDTree(centres))
        # ---- recuisson de chaque image que lisent les matières de ces primitives
        images_du_maillage: dict[int, dict] = {}
        for ref, role, chemin in refs:
            i_mat = chemin[1] if _entier(chemin[1]) else None
            rangs = [r for r, p in enumerate(mm.prims) if prims_mm[p["indice"]].get("material") == i_mat]
            if not rangs:
                continue
            tex = textures[ref["index"]]
            if not _entier(tex.get("source")):
                raise ValueError("texture %d sans image lisible : atlas non refait" % ref["index"])
            entree = images_du_maillage.setdefault(tex["source"], {"rangs": set(), "roles": set(), "echelle": {},
                                                                   "sampler": tex.get("sampler")})
            entree["rangs"].update(rangs)
            entree["roles"].add("normale" if role == ROLE_NORMALE else "valeur")
            if role == ROLE_NORMALE:
                for r in rangs:
                    entree["echelle"][r] = float(ref.get("scale", 1.0))
        cache_points: dict[tuple, tuple] = {}
        for i_image, entree in images_du_maillage.items():
            if len(entree["roles"]) > 1:
                raise ValueError("image %d lue à la fois comme normales et comme valeurs : atlas non refait" % i_image)
            source = _image_de(gltf, binaire, i_image).astype(np.float32)
            if source.ndim == 2:
                source = source[:, :, None]
            H, W = source.shape[:2]
            echantillonneur = gltf.get("samplers", [{}])[entree["sampler"]] if _entier(entree["sampler"]) else {}
            mode_s = _mode_enveloppe(echantillonneur.get("wrapS"))
            mode_t = _mode_enveloppe(echantillonneur.get("wrapT"))
            cle = (W, H, tuple(sorted(entree["rangs"])))
            if cle not in cache_points:
                choisies = np.flatnonzero(np.isin(etiq_r, list(entree["rangs"])))
                face_texel = np.full(W * H, -1, np.int64)
                b0 = np.zeros(W * H, np.float32)
                b1 = np.zeros(W * H, np.float32)
                distance = np.full(W * H, np.inf, np.float32)
                _tramer(UVn.astype(np.float64), Fn[choisies], W, H, face_texel, b0, b1, distance)
                del distance
                texels = np.flatnonzero(face_texel >= 0)
                f_loc = choisies[face_texel[texels]]
                bary = np.stack([b0[texels], b1[texels], 1.0 - b0[texels] - b1[texels]], axis=1).astype(np.float64)
                fd_tout = np.full(len(texels), -1, np.int64)
                bd_tout = np.zeros((len(texels), 3))
                for r in sorted(entree["rangs"]):
                    if r not in arbres:
                        continue
                    sel = np.flatnonzero(etiq_r[f_loc] == r)
                    ids, arbre = arbres[r]
                    k = min(VOISINS_DENSES, len(ids))
                    for debut in range(0, len(sel), 1_000_000):
                        morceau = sel[debut:debut + 1_000_000]
                        fl = f_loc[morceau]
                        P = np.einsum("ij,ijk->ik", bary[morceau], Pn[Fn[fl]])
                        _, voisins = arbre.query(P, k=k, workers=4)
                        voisins = np.asarray(voisins).reshape(len(morceau), -1)
                        cand = ids[np.minimum(voisins, len(ids) - 1)]
                        f_choisie, b_choisie = _choisir(P, nr[fl], cand, Fd_coins, Xd, nd)
                        fd_tout[morceau] = f_choisie
                        bd_tout[morceau] = b_choisie
                cache_points[cle] = (texels, f_loc, bary, fd_tout, bd_tout)
            texels, f_loc, bary, fd_tout, bd_tout = cache_points[cle]
            ok = fd_tout >= 0
            uv_d = np.einsum("ij,ijk->ik", bd_tout[ok], mm.UV[Fd_coins[fd_tout[ok]]])
            valeurs = _bilineaire(source, uv_d[:, 0].copy(), uv_d[:, 1].copy(), mode_s, mode_t)
            if "normale" in entree["roles"]:
                echelles = np.array([entree["echelle"].get(r, 1.0) for r in range(len(mm.prims))])
                s = echelles[etiq_r[f_loc[ok]]][:, None]
                t_brut = valeurs[:, :3].astype(np.float64) / 255.0 * 2.0 - 1.0
                coins_d = Fd_coins[fd_tout[ok]]
                Nd_i = np.einsum("ij,ijk->ik", bd_tout[ok], Nc[coins_d])
                Nd_i /= np.maximum(np.linalg.norm(Nd_i, axis=1, keepdims=True), 1e-12)
                Td_i = np.einsum("ij,ijk->ik", bd_tout[ok], Tc[coins_d][:, :, :3])
                Td_i -= Nd_i * np.sum(Nd_i * Td_i, axis=1, keepdims=True)
                Td_i /= np.maximum(np.linalg.norm(Td_i, axis=1, keepdims=True), 1e-12)
                wd = np.where(np.einsum("ij,ij->i", bd_tout[ok], Tc[coins_d][:, :, 3]) < 0, -1.0, 1.0)[:, None]
                Bd_i = np.cross(Nd_i, Td_i) * wd
                n = Td_i * (s * t_brut[:, :1]) + Bd_i * (s * t_brut[:, 1:2]) + Nd_i * t_brut[:, 2:3]
                n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
                coins_r = Fn[f_loc[ok]]
                Nr_i = np.einsum("ij,ijk->ik", bary[ok], Nn[coins_r])
                Nr_i /= np.maximum(np.linalg.norm(Nr_i, axis=1, keepdims=True), 1e-12)
                Tr_i = np.einsum("ij,ijk->ik", bary[ok], Tn[coins_r][:, :, :3])
                Tr_i -= Nr_i * np.sum(Nr_i * Tr_i, axis=1, keepdims=True)
                Tr_i /= np.maximum(np.linalg.norm(Tr_i, axis=1, keepdims=True), 1e-12)
                wr = np.where(np.einsum("ij,ij->i", bary[ok], Tn[coins_r][:, :, 3]) < 0, -1.0, 1.0)[:, None]
                Br_i = np.cross(Nr_i, Tr_i) * wr
                # Le relief que la carte d'origine décrit autour de la normale dense est reporté autour de la
                # normale du maillage allégé (rotation minimale de l'une vers l'autre) : la carte garde son détail
                # sans inscrire l'écart de forme entre dense et allégé, que le point le plus proche ne lit pas sans
                # bruit (mesuré le 28/11 : reflets parasites sur une vitre, rendu f3d).
                axe = np.cross(Nd_i, Nr_i)
                cos = np.sum(Nd_i * Nr_i, axis=1, keepdims=True)
                n = n * cos + np.cross(axe, n) + axe * np.sum(axe * n, axis=1, keepdims=True) / np.maximum(1.0 + cos,
                                                                                                         1e-6)
                n = np.where(cos > -0.999, n, Nr_i)
                n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
                v = np.stack([np.sum(n * Tr_i, axis=1) / s[:, 0], np.sum(n * Br_i, axis=1) / s[:, 0],
                              np.sum(n * Nr_i, axis=1)], axis=1)
                v /= np.maximum(np.abs(v).max(axis=1, keepdims=True), 1.0)
                valeurs[:, :3] = ((v * 0.5 + 0.5) * 255.0).astype(np.float32)
            pixels = np.zeros((H * W, source.shape[2]), np.float32)
            pixels[texels[ok]] = valeurs
            couvert = np.zeros(H * W, bool)
            couvert[texels[ok]] = True
            pixels = np.clip(np.rint(pixels), 0, 255).astype(np.uint8).reshape(H, W, source.shape[2])
            pixels = _dilater(pixels, couvert.reshape(H, W))
            if pixels.shape[2] == 1:
                pixels = pixels[:, :, 0]
            ancienne = gltf["images"][i_image]
            nouvelle = {k: v for k, v in ancienne.items() if k not in ("bufferView", "uri")}
            nouvelle["bufferView"] = _ajouter_vue(gltf, binaire, _encoder_png(pixels), None)
            nouvelle["mimeType"] = "image/png"
            gltf["images"].append(nouvelle)
            nouvelles_images[i_image] = len(gltf["images"]) - 1
            recuites.append({"image": i_image, "taille": [int(W), int(H)], "texels_recuits": int(ok.sum()),
                             "role": sorted(entree["roles"])[0]})
        # ---- primitives récrites : sommets neufs, attributs des sommets d'origine, atlas et tangentes neufs
        a_carte_normale = {r for i_image, e in images_du_maillage.items() if "normale" in e["roles"] for r in e["rangs"]}
        for r, p in enumerate(mm.prims):
            prim = prims_mm[p["indice"]]
            faces_r = Fn[etiq_r == r]
            utiles, locales = np.unique(faces_r.reshape(-1), return_inverse=True)
            locales = locales.reshape(-1, 3)
            locaux = local_de[utiles]
            attrs = prim["attributes"]
            nouveaux = {}
            for nom in sorted(attrs):
                if nom.startswith("TEXCOORD_") or nom == "TANGENT":
                    continue
                nouveaux[nom] = _ajouter_accesseur_brut(gltf, binaire, gltf["accessors"][attrs[nom]],
                                                        p["bruts"][nom][locaux], bornes=(nom == "POSITION"))
            if "TEXCOORD_0" in attrs or r in a_carte_normale:
                nouveaux["TEXCOORD_0"] = _ajouter_accesseur_brut(
                    gltf, binaire, {"componentType": 5126, "type": "VEC2"}, UVn[utiles].astype(np.float32), False)
            if "TANGENT" in attrs or r in a_carte_normale:
                nouveaux["TANGENT"] = _ajouter_accesseur_brut(
                    gltf, binaire, {"componentType": 5126, "type": "VEC4"}, Tn[utiles].astype(np.float32), False)
            prim["attributes"] = nouveaux
            for t, cible in enumerate(p["cibles"]):
                prim["targets"][t] = {nom: _ajouter_accesseur_brut(gltf, binaire, gltf["accessors"][prim["targets"][t][nom]],
                                                                   cible[nom][locaux], bornes=(nom == "POSITION"))
                                      for nom in sorted(cible) if not (nom.startswith("TEXCOORD_") or nom == "TANGENT")}
            if len(utiles) <= 65535:
                modele, indices = {"componentType": 5123, "type": "SCALAR"}, locales.reshape(-1).astype(np.uint16)
            else:
                modele, indices = {"componentType": 5125, "type": "SCALAR"}, locales.reshape(-1).astype(np.uint32)
            prim["indices"] = _ajouter_accesseur_brut(gltf, binaire, modele, indices.reshape(-1, 1), bornes=False,
                                                      cible=34963)
            prim["mode"] = 4
            if _entier(prim.get("material")):
                materiaux_traites[prim["material"]] = materiaux_traites.get(prim["material"], 0) + 1
    # matières : leurs textures désignent les images recuites (une matière partagée avec un maillage non réduit
    # est dédoublée, pour que celui-ci garde son atlas)
    textures_neuves: dict[int, int] = {}
    clones: dict[int, int] = {}
    for i_mat in sorted(materiaux_traites):
        if i_mat in autres:
            copie = json.loads(json.dumps(gltf["materials"][i_mat]))
            copie["name"] = "%s_allege" % (copie.get("name") or "materiau_%d" % i_mat)
            gltf["materials"].append(copie)
            clones[i_mat] = len(gltf["materials"]) - 1
    for mm in maillages:
        for p in mm.prims:
            prim = gltf["meshes"][mm.i_m]["primitives"][p["indice"]]
            if _entier(prim.get("material")) and prim["material"] in clones:
                prim["material"] = clones[prim["material"]]
    cibles_mat = {clones.get(i, i) for i in materiaux_traites}
    for ref, _role, chemin in _references_de_textures(gltf):
        if not (_entier(chemin[1]) and chemin[1] in cibles_mat):
            continue
        ancienne = ref["index"]
        source = textures[ancienne].get("source")
        if source not in nouvelles_images:
            continue
        if ancienne not in textures_neuves:
            neuve = dict(textures[ancienne])
            neuve["source"] = nouvelles_images[source]
            textures.append(neuve)
            textures_neuves[ancienne] = len(textures) - 1
        ref["index"] = textures_neuves[ancienne]
    rapport["images_recuites"] = recuites


# ------------------------------------------------------------------------------------------------ la loi

def _reduire_document(source: Path, budget: int, compte: dict, sans_atlas: bool) -> tuple[dict, bytearray, int, dict]:
    """Lit `source`, réduit chaque maillage à sa part du budget et récrit le document en mémoire."""
    from monde import glb_lecture
    gltf, binaire = glb_lecture.lire(source)
    maillages = [_Maillage(gltf, binaire, i_m, sans_atlas=sans_atlas) for i_m in sorted(compte["maillages"])]
    maillages = [m for m in maillages if not m.vide]
    instances = {i: v["instances"] for i, v in compte["maillages"].items()}
    details: dict[str, Any] = {"palier": "recuisson" if sans_atlas else "exact", "passes": [],
                               "faces_degenerees_retirees": int(sum(m.degenerees for m in maillages))}
    # ce que dessinent les maillages non suivis ; les faces dégénérées d'un maillage suivi (pôles soudés) ne sont
    # pas « fixes » : la récriture les retire, elles ne comptent plus
    fixes = compte["triangles_dessines"] - sum(sum(p["faces_avant"] for p in m.prims) * instances[m.i_m]
                                                for m in maillages)
    # chaque maillage reçoit la part du budget de ce qu'il dessine ; ce qu'un maillage ne peut pas céder se reporte
    # sur les autres
    bloques: set[int] = set()
    for _tour in range(3):
        reste = budget - fixes - sum(m.faces_vivantes() * instances[m.i_m] for m in maillages if m.i_m in bloques)
        libres = [m for m in maillages if m.i_m not in bloques]
        total_libre = sum(m.faces_vivantes() * instances[m.i_m] for m in libres)
        if not libres or total_libre <= max(reste, 0):
            break
        for m in libres:
            part = max(reste, 0) * (m.faces_vivantes() * instances[m.i_m]) / max(total_libre, 1)
            cible = int(part // instances[m.i_m])
            m.reduire(cible, details["passes"])
            if m.faces_vivantes() > cible:
                bloques.add(m.i_m)
        if sum(m.faces_vivantes() * instances[m.i_m] for m in maillages) + fixes <= budget:
            break
    apres = sum(m.faces_vivantes() * instances[m.i_m] for m in maillages) + fixes
    details["contacts"] = [{k: v for k, v in m.contacts().items() if k not in ("fixe", "composante", "paires_de_morceaux")}
                           for m in maillages]
    details["pieces"] = [_resume_des_pieces(m) for m in maillages]
    if sans_atlas:
        if apres <= budget:
            _recuire(gltf, binaire, maillages, details)
        else:
            details["motif"] = "même sans les coutures de l'atlas, les lignes retiennent %d triangles" % apres
    else:
        _reecrire(gltf, binaire, maillages)
    if sans_atlas and apres <= budget:
        _retirer_accesseurs_orphelins(gltf)
    return gltf, binaire, apres, details


def _resume_des_pieces(m: _Maillage) -> dict[str, Any]:
    """Ce que les points 8 et 9 ont tenu sur un maillage : pièces, tolérances, points d'origine suivis."""
    p = m.pieces()
    vivantes = p["viv_comp"] > 0
    return {"maillage": m.i_m, "pieces": int(vivantes.sum()),
            "tolerance_min": float(p["tolerance_comp"][vivantes].min()) if vivantes.any() else None,
            "tolerance_max": float(p["tolerance_comp"][vivantes].max()) if vivantes.any() else None,
            "couche_du_juge": p["couche"], "sommets_en_paroi_mince": p["sommets_en_paroi_mince"],
            "points_d_origine": int(len(p["P"])), "pas_de_grille": p["h"],
            "faces_hors_grille": int(len(p["gros"])), "primitives_sans_face": int((p["viv_prim"] < 1).sum())}


def _manquements_d_ecriture(gltf: dict) -> list[str]:
    """Point 10 : ce qu'un fichier écrit ne porte jamais — primitive dessinée sans triangle, accesseur de compte nul,
    vue de longueur nulle."""
    manques = []
    for i, acc in enumerate(gltf.get("accessors", [])):
        if not _entier(acc.get("count")) or acc["count"] < 1:
            manques.append("accesseur %d de compte %r" % (i, acc.get("count")))
    for i, vue in enumerate(gltf.get("bufferViews", [])):
        if not _entier(vue.get("byteLength")) or vue["byteLength"] < 1:
            manques.append("vue %d de longueur %r" % (i, vue.get("byteLength")))
    accesseurs = gltf.get("accessors", [])
    for i_m, mesh in enumerate(gltf.get("meshes", [])):
        for i_p, prim in enumerate(mesh.get("primitives", [])):
            if prim.get("mode", 4) != 4:
                continue
            j = prim.get("indices", (prim.get("attributes") or {}).get("POSITION"))
            nombre = accesseurs[j].get("count", 0) if _entier(j) and 0 <= j < len(accesseurs) else 0
            if not _entier(nombre) or nombre < 3:
                manques.append("primitive %d du maillage %d sans triangle" % (i_p, i_m))
    return manques


def _norme_du_juge(chemin: Path) -> tuple[int | None, int | None, dict]:
    """(triangles dessinés, manquements à la norme glTF 2.0, manquements par famille) selon `juge_3d.fichier`."""
    try:
        from juge_3d import fichier as instrument_fichier
        rapport = instrument_fichier.mesurer(chemin)
    except Exception:  # noqa: BLE001 - instrument absent : la mesure est dite manquante
        return None, None, {}
    triangles = (rapport.get("contenu") or {}).get("triangles_dessines")
    validite = rapport.get("validite") or {}
    erreurs = validite.get("nombre_erreurs")
    familles = {k: int(n) for k, n in (validite.get("erreurs_par_famille") or {}).items() if n}
    return (int(triangles) if isinstance(triangles, (int, float)) else None,
            int(erreurs) if isinstance(erreurs, (int, float)) else None, familles)


def _ecrire_verifie(gltf: dict, binaire: bytearray, cible_fichier: Path, attendu: int,
                    norme_d_origine: int | None = None) -> tuple[Path | None, dict]:
    """Écrit un fichier provisoire à côté de la cible, l'allège des octets orphelins et le mesure ; refuse un
    fichier hors norme (point 10)."""
    from monde import animation_gltf, glb_lecture
    import fichier_allege
    cible_fichier.parent.mkdir(parents=True, exist_ok=True)
    descripteur, provisoire = tempfile.mkstemp(dir=str(cible_fichier.parent), prefix=cible_fichier.stem + ".",
                                               suffix=".provisoire.glb")
    os.close(descripteur)
    try:
        animation_gltf._ecrire(Path(provisoire), gltf, binaire)
        fichier_allege.alleger(provisoire)                 # vues, images et octets que plus rien ne désigne
        lu = compter(provisoire)["triangles_dessines"]
        triangles_juge, norme, familles = _norme_du_juge(Path(provisoire))
        mesure = {"triangles_apres": int(lu), "triangles_mesures_par_le_juge": triangles_juge,
                  "manquements_a_la_norme": norme, "manquements_a_la_norme_avant": norme_d_origine}
        motif = None
        manques = _manquements_d_ecriture(glb_lecture.lire(provisoire)[0])
        if manques:
            motif = "le fichier récrit sortirait de la norme glTF 2.0 (%d : %s)" % (
                len(manques), "; ".join(manques[:4]) + ("…" if len(manques) > 4 else ""))
        elif norme is not None and norme_d_origine is not None and norme > norme_d_origine:
            motif = ("le juge relève %d manquements à la norme glTF 2.0 dans le fichier récrit, %d dans l'original "
                     "(%s)" % (norme, norme_d_origine, ", ".join("%s %d" % kv for kv in sorted(familles.items()))))
        elif lu != attendu:
            motif = "le fichier récrit ne dessine pas ce que la réduction a laissé (%d ≠ %d)" % (lu, attendu)
        if motif:
            mesure["motif"] = motif
            os.unlink(provisoire)
            return None, mesure
        return Path(provisoire), mesure
    except Exception:
        if os.path.exists(provisoire):
            os.unlink(provisoire)
        raise


def tenir(source: str | Path, budget: int, sortie: str | Path | None = None, *,
          dire: Callable[[str], None] | None = None, recuisson: bool = True) -> dict[str, Any]:
    """Ramène `source` (ou écrit `sortie`) à `budget` triangles dessinés au plus. Premier palier : effondrements
    qui gardent chaque sommet et l'atlas intacts ; si les coutures de l'atlas retiennent trop de sommets, second
    palier : atlas neuf et textures recuites depuis le dense. Rend le rapport ; ne lève jamais d'exception."""
    from monde import glb_lecture

    debut = time.time()
    source = Path(source)
    cible_fichier = Path(sortie) if sortie else source
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(source), "sortie": None, "modifie": False,
                               "budget": int(budget), "atteint": False}
    if source.suffix.lower() != ".glb" or not source.is_file():
        rapport["motif"] = "seul un fichier GLB existant est réduit"
        return rapport
    try:
        gltf, _ = glb_lecture.lire(source)
        compte = compter(source)
    except Exception as erreur:  # noqa: BLE001
        rapport["motif"] = "fichier non lu : %s: %s" % (type(erreur).__name__, erreur)
        return rapport
    refusees = sorted(set(gltf.get("extensionsUsed", [])) & set(EXTENSIONS_REFUSEES))
    if refusees:
        rapport["motif"] = "géométrie décrite par %s : non réduite" % ", ".join(refusees)
        return rapport
    rapport["triangles_avant"] = compte["triangles_dessines"]
    if compte["triangles_dessines"] <= budget:
        rapport.update({"atteint": True, "motif": "le fichier tient déjà le budget"})
        return rapport
    if not _NUMBA:
        rapport["motif"] = "numba indisponible : la réduction ne s'exécute pas"
        return rapport
    paliers = [False, True] if recuisson else [False]
    retenu: tuple[Path, dict, dict] | None = None
    rapport["paliers"] = []
    # point 10 : un fichier récrit ne relève jamais plus de manquements à la norme que l'original
    _, rapport["manquements_a_la_norme_avant"], _ = _norme_du_juge(source)
    try:
        for sans_atlas in paliers:
            doc, binaire, apres, details = _reduire_document(source, budget, compte, sans_atlas)
            essai = {k: v for k, v in details.items() if k != "passes"}
            essai.update({"faces_apres_reduction": int(apres), "passes": len(details["passes"])})
            rapport["paliers"].append(essai)
            if sans_atlas and apres > budget:
                break                                       # le second palier n'écrit rien qui ne tienne pas
            provisoire, mesure = _ecrire_verifie(doc, binaire, cible_fichier, apres,
                                                 rapport["manquements_a_la_norme_avant"])
            essai.update(mesure)
            if provisoire is None:
                continue
            if retenu is not None:
                retenu[0].unlink(missing_ok=True)
            retenu = (provisoire, essai, details)
            if apres <= budget:
                break
    except Exception as erreur:  # noqa: BLE001 - document que la loi ne sait pas suivre : original intact
        if retenu is not None:
            retenu[0].unlink(missing_ok=True)
        rapport["motif"] = "réduction interrompue, fichier laissé intact : %s: %s" % (type(erreur).__name__, erreur)
        rapport["duree_s"] = round(time.time() - debut, 1)
        return rapport
    rapport["duree_s"] = round(time.time() - debut, 1)
    if retenu is None:
        rapport["motif"] = "aucun palier n'a produit un fichier vérifié : original gardé"
        return rapport
    provisoire, essai, details = retenu
    if essai["triangles_apres"] >= compte["triangles_dessines"]:
        provisoire.unlink(missing_ok=True)
        rapport["motif"] = ("aucune face n'a pu être retirée sans toucher une ligne de caractère, passer l'écart "
                            "admis ou vider une pièce : original gardé")
        return rapport
    shutil.copymode(source, provisoire)                    # mkstemp crée en 0600 : droits de l'original gardés
    os.replace(provisoire, cible_fichier)
    lu = int(essai["triangles_apres"])
    rapport.update({"modifie": True, "sortie": str(cible_fichier), "atteint": bool(lu <= budget),
                    "palier": details["palier"], "triangles_apres": lu,
                    "triangles_mesures_par_le_juge": essai.get("triangles_mesures_par_le_juge"),
                    "octets_apres": cible_fichier.stat().st_size})
    for cle in ("atlas", "images_recuites"):
        if cle in details:
            rapport[cle] = details[cle]
    if lu > budget:
        rapport["motif"] = ("les lignes de caractère (coutures, frontières de matière, bords), l'écart admis (le contact du "
                            "juge sur chaque pièce, au moins une couche de sa trame sur l'objet) et les pièces à garder retiennent %d triangles : budget "
                            "%d non atteint sans les détruire" % (lu, budget))
    if dire:
        dire("%s : %d → %d triangles dessinés (budget %d, palier %s%s)" % (
            source.name, compte["triangles_dessines"], lu, budget, details["palier"],
            "" if lu <= budget else ", NON atteint"))
    return rapport


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description="Ramener un GLB au budget de triangles d'un usage")
    a.add_argument("fichier")
    a.add_argument("--budget", type=int, required=True)
    a.add_argument("--sortie", help="fichier réduit (par défaut : remplace l'entrée)")
    args = a.parse_args(arguments)
    rapport = tenir(args.fichier, args.budget, args.sortie, dire=print)
    print(json.dumps(rapport, ensure_ascii=False, indent=1, default=str))
    return 0 if rapport.get("atteint") else 2


if __name__ == "__main__":
    raise SystemExit(main())
