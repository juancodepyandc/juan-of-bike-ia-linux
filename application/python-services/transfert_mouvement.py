"""transfert_mouvement — la loi du transfert d'un mouvement d'un squelette à un autre, et sa mesure.

21/11/2026. Le banc de l'escrimeuse (« qui salue puis se met en garde ») a livré un mouvement faux : une image de
pose en T en tête du clip, une torsion constante de 150 à 170° sur les bras, les avant-bras et les mains, des
doigts figés à 40–94° de la liaison, le salut amplifié comme une marche (×1,6) et joué 1,5 fois trop vite (un BVH
à 20 images/s posé image pour image sur une scène à 30). La cause de la torsion : l'outil de transfert met chaque
squelette dans une « pose en T » canonique dont le roulis est imposé par une table, puis annule une composante
d'Euler ; le squelette cible (pose de repos en A, roulis propres) porte alors une torsion que tout le clip garde.

Ce module pose une loi qui ne sait rien du sujet ni du squelette, et l'instrument qui la vérifie.

LOI DU TRANSFERT (loi « repère rigide depuis une correspondance minimale »)
  0. Monde commun. Les deux squelettes sont comparés dans le monde de la cible (+Y vertical en glTF). Un BVH
     n'écrit pas sa convention d'axes (+Y vertical pour la plupart, +Z pour d'autres) : elle se lit sur les
     squelettes (`alignement_des_mondes` : la rotation de Wahba qui aligne tous les segments appariés, arrondie à
     la rotation du cube la plus proche — une convention d'axes, jamais un écart de pose). Sans elle, la pose de
     correspondance absorbait le quart de tour d'une source +Z et livrait le personnage couché (contre-preuve du
     21/11/2026). Seule la verticale en est retenue (`redresser_la_verticale`, arc minimal) : la pesanteur et le
     sol sont ceux de la cible ; le lacet reste à la pose de correspondance (voir la fonction pour la mesure qui
     l'a imposé).
  1. Pose de correspondance. Pour chaque articulation appariée, ses directions vers ses enfants appariés (de la
     tête de l'os à la tête de l'enfant : une direction de jointures, indépendante des conventions de roulis des
     deux logiciels) sont connues au repos de la source et à la liaison de la cible. La cible est tournée, os par
     os et dans le monde, de la rotation la plus petite qui amène ses directions sur celles de la source :
       - un enfant : l'arc minimal (axe perpendiculaire aux deux directions) — aucune torsion n'est ajoutée à la
         pose de liaison ;
       - plusieurs enfants (bassin, poitrine) : la rotation de Wahba (moindres carrés, propre) qui les aligne
         ensemble, ce qui fixe aussi l'orientation de ce qu'un seul vecteur laisse libre ;
       - aucun enfant (main, tête, extrémités) : la rotation de son plus proche ancêtre apparié (l'os suit son
         parent sans rien ajouter).
  2. Mouvement. À chaque instant, chaque os cible prend la rotation monde de la source depuis son repos,
     appliquée à sa pose de correspondance : W_cible(t) = W_source(t) · W_source(repos)⁻¹ · S · W_cible(liaison).
     Le repère de chaque os suit donc celui de la source : même direction, même torsion relative.
  3. Le clip est le temps de la source : une image de la source = une image du clip, à la cadence de la source ; la
     pose de correspondance n'est jamais une clé du clip ; la pose des nœuds du fichier est la liaison.

  Loi écartée par la mesure (voir `transferer_balancement_torsion` et `mesurer_fidelite(comparer_lois=True)`) :
  transférer la direction de chaque os puis sa torsion mesurée par rapport à SA pose de repos (« torsion nulle
  par rapport à la liaison quand la source n'en porte pas »). Quand les poses de repos diffèrent (source en T,
  cible en A), la torsion d'un os par rapport à son repos dépend du chemin : un bras amené devant le corps depuis
  la pose en T ou depuis la pose en A n'a pas la même torsion (holonomie : l'aire du triangle sphérique entre les
  deux directions de repos et la direction visée, 66° pour un bras à l'horizontale devant le corps quand le repos
  est à 66° sous l'horizontale). Cette loi ne reproduit donc pas le repère de la source ; la loi retenue, si.
  La torsion par rapport à la liaison n'est donc pas l'invariant d'un transfert juste (elle reste rapportée, c'est
  la mesure qui a révélé le défaut) : l'invariant est l'écart de rotation à la source, os par os.

INSTRUMENT DE FIDÉLITÉ (`mesurer_fidelite`, numpy seul, hors de Blender)
  Sur le BVH source et le GLB livré : appariement des os par leur nom normalisé (ou par un appariement donné),
  correspondance recalculée par la même définition, puis au cours du temps et dans le repère de la racine :
  écart angulaire des directions d'os, écart de rotation complet (le repère entier), écart de torsion, torsion
  par rapport à la liaison ; médiane, 95e centile, maximum, par os et global ; déplacement de la racine rapporté à
  la taille ; nombre d'images, cadence et durée. Il conclut, ou dit pourquoi il ne le peut pas (motif).
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import numpy as np

SCHEMA = "aurora.transfert-mouvement.fidelite.v1"

# Définitions numériques (pas des seuils de qualité).
EPS_DIRECTION = 1e-9        # longueur au-dessous de laquelle un segment d'os n'a pas de direction définie
EPS_ANTIPARALLELE = 1e-9    # 1 + cos(angle) au-dessous duquel deux directions sont opposées (arc minimal non unique)
RANG_RELATIF = 1e-6         # valeur singulière relative sous laquelle des directions sont colinéaires (Wahba indéterminé)
APPARIEMENT_MINIMAL = 2     # il faut au moins deux articulations appariées pour qu'un segment existe


# --------------------------------------------------------------------------- rotations

def _unitaire(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=np.float64)
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.where(n > EPS_DIRECTION, n, 1.0)


def rotation_axe_angle(axe: np.ndarray, angle: np.ndarray | float) -> np.ndarray:
    """Rotation de Rodrigues (..., 3, 3) d'angle `angle` (radians) autour de l'axe unitaire `axe`."""
    u = _unitaire(axe)
    a = np.asarray(angle, dtype=np.float64)
    u, a = np.broadcast_arrays(u, a[..., None])
    a = a[..., 0]
    x, y, z = u[..., 0], u[..., 1], u[..., 2]
    c, s = np.cos(a), np.sin(a)
    t = 1.0 - c
    r = np.empty(u.shape[:-1] + (3, 3))
    r[..., 0, 0] = c + x * x * t
    r[..., 0, 1] = x * y * t - z * s
    r[..., 0, 2] = x * z * t + y * s
    r[..., 1, 0] = y * x * t + z * s
    r[..., 1, 1] = c + y * y * t
    r[..., 1, 2] = y * z * t - x * s
    r[..., 2, 0] = z * x * t - y * s
    r[..., 2, 1] = z * y * t + x * s
    r[..., 2, 2] = c + z * z * t
    return r


def arc_minimal(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Rotation la plus petite (axe ⊥ aux deux) qui amène la direction `a` sur la direction `b`, (..., 3, 3).

    Directions opposées : l'arc minimal n'est pas unique (tout axe perpendiculaire convient) ; l'axe pris est le
    produit vectoriel de `a` avec l'axe du repère le moins aligné sur `a` — un choix déterministe, signalé par
    `directions_opposees`.
    """
    a, b = np.broadcast_arrays(_unitaire(a), _unitaire(b))
    v = np.cross(a, b)
    c = np.einsum("...i,...i->...", a, b)
    k = np.zeros(a.shape[:-1] + (3, 3))
    k[..., 0, 1], k[..., 0, 2] = -v[..., 2], v[..., 1]
    k[..., 1, 0], k[..., 1, 2] = v[..., 2], -v[..., 0]
    k[..., 2, 0], k[..., 2, 1] = -v[..., 1], v[..., 0]
    oppose = (1.0 + c) < EPS_ANTIPARALLELE
    facteur = 1.0 / np.where(oppose, 1.0, 1.0 + c)
    r = np.eye(3) + k + (k @ k) * facteur[..., None, None]
    if np.any(oppose):
        base = np.eye(3)[np.argmin(np.abs(a), axis=-1)]
        axe = _unitaire(np.cross(a, base))
        demi_tour = 2.0 * axe[..., :, None] * axe[..., None, :] - np.eye(3)
        r = np.where(oppose[..., None, None], demi_tour, r)
    return r


def directions_opposees(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return (1.0 + np.einsum("...i,...i->...", _unitaire(a), _unitaire(b))) < EPS_ANTIPARALLELE


def rotation_de_wahba(a: np.ndarray, b: np.ndarray, poids: np.ndarray | None = None) -> np.ndarray:
    """Rotation propre R minimisant Σ wᵢ |R aᵢ − bᵢ|² (Kabsch). Un seul couple, ou des couples colinéaires :
    l'arc minimal (la seule rotation qui ne tourne pas autour de l'axe que rien ne contraint)."""
    a = _unitaire(np.atleast_2d(a))
    b = _unitaire(np.atleast_2d(b))
    w = np.ones(len(a)) if poids is None else np.asarray(poids, dtype=np.float64)
    if len(a) == 1:
        return arc_minimal(a[0], b[0])
    h = (w[:, None, None] * a[:, :, None] * b[:, None, :]).sum(axis=0)
    u, s, vt = np.linalg.svd(h)
    if s[0] <= 0 or s[1] < RANG_RELATIF * s[0]:
        return arc_minimal((w[:, None] * a).sum(axis=0), (w[:, None] * b).sum(axis=0))
    d = float(np.sign(np.linalg.det(vt.T @ u.T))) or 1.0
    return vt.T @ np.diag([1.0, 1.0, d]) @ u.T


def orthonormer(m: np.ndarray) -> np.ndarray:
    """Rotation propre la plus proche (décomposition polaire) : retire l'échelle d'un repère monde."""
    u, _, vt = np.linalg.svd(np.asarray(m, dtype=np.float64))
    d = np.sign(np.linalg.det(u @ vt))
    u = u.copy()
    u[..., :, 2] *= d[..., None]
    return u @ vt


def quaternion(r: np.ndarray) -> np.ndarray:
    """Quaternion (w, x, y, z), w ≥ 0, d'une rotation (..., 3, 3) (méthode de Shepperd, stable partout)."""
    r = np.asarray(r, dtype=np.float64)
    tr = np.trace(r, axis1=-2, axis2=-1)
    diag = np.stack([tr, r[..., 0, 0], r[..., 1, 1], r[..., 2, 2]], axis=-1)
    choix = np.argmax(diag, axis=-1)
    q = np.empty(r.shape[:-2] + (4,))
    for k in range(4):
        m = choix == k
        if not np.any(m):
            continue
        rr = r[m]
        if k == 0:
            s = 2.0 * np.sqrt(np.maximum(1.0 + tr[m], 0.0))
            q[m] = np.stack([0.25 * s, (rr[:, 2, 1] - rr[:, 1, 2]) / s, (rr[:, 0, 2] - rr[:, 2, 0]) / s,
                             (rr[:, 1, 0] - rr[:, 0, 1]) / s], axis=-1)
        else:
            i = k - 1
            j, l = (i + 1) % 3, (i + 2) % 3
            s = 2.0 * np.sqrt(np.maximum(1.0 + rr[:, i, i] - rr[:, j, j] - rr[:, l, l], 0.0))
            v = np.empty((len(rr), 4))
            v[:, 0] = (rr[:, l, j] - rr[:, j, l]) / s
            v[:, 1 + i] = 0.25 * s
            v[:, 1 + j] = (rr[:, j, i] + rr[:, i, j]) / s
            v[:, 1 + l] = (rr[:, l, i] + rr[:, i, l]) / s
            q[m] = v
    q *= np.where(q[..., :1] < 0, -1.0, 1.0)
    return q / np.linalg.norm(q, axis=-1, keepdims=True)


def angle_de_rotation(r: np.ndarray) -> np.ndarray:
    """Angle (radians, dans [0, π]) d'une rotation (..., 3, 3)."""
    q = quaternion(r)
    return 2.0 * np.arctan2(np.linalg.norm(q[..., 1:], axis=-1), np.abs(q[..., 0]))


def torsion(r: np.ndarray, axe: np.ndarray) -> np.ndarray:
    """Angle signé (radians, dans ]−π, π]) de la torsion de `r` autour de `axe`.

    Décomposition balancement-torsion : r = balancement · torsion, la torsion tournant autour de `axe` (elle le
    laisse fixe) et le balancement étant l'arc minimal qui amène `axe` sur r·axe.
    """
    q = quaternion(r)
    u = _unitaire(axe)
    proj = np.einsum("...i,...i->...", q[..., 1:], np.broadcast_to(u, q[..., 1:].shape))
    tau = 2.0 * np.arctan2(proj, q[..., 0])
    return (tau + math.pi) % (2.0 * math.pi) - math.pi


def decomposer_balancement_torsion(r: np.ndarray, axe: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(balancement, angle de torsion) avec r = balancement · rotation(axe, torsion)."""
    tau = torsion(r, axe)
    return np.asarray(r) @ np.swapaxes(rotation_axe_angle(axe, tau), -1, -2), tau


def _ecart_signe(a: np.ndarray) -> np.ndarray:
    return (a + math.pi) % (2.0 * math.pi) - math.pi


def matrice_des_canaux(angles_deg: np.ndarray, axes: str) -> np.ndarray:
    """Rotation (..., 3, 3) de canaux BVH : produit des rotations dans l'ordre des canaux (« ZYX » → Rz·Ry·Rx)."""
    a = np.radians(np.asarray(angles_deg, dtype=np.float64))
    r = np.broadcast_to(np.eye(3), a.shape[:-1] + (3, 3)).copy()
    for k, axe in enumerate(axes.upper()):
        r = r @ rotation_axe_angle(_AXES[axe], a[..., k])
    return r


def euler_depuis_matrice(r: np.ndarray, axes: str) -> np.ndarray:
    """Angles (..., 3) en degrés, dans l'ordre des canaux `axes` (trois axes distincts), tels que
    matrice_des_canaux(angles, axes) == r. Au blocage de cardan (|cos θ₂| nul), θ₃ = 0 et θ₁ porte la rotation.

    Pour r = R_i(θ₁)·R_j(θ₂)·R_k(θ₃), e = +1 si (i, j, k) est une permutation circulaire de (X, Y, Z), −1 sinon :
    sin θ₂ = e·r[i,k], cos θ₂ = √(r[i,i]² + r[i,j]²) ; θ₁ = atan2(−e·r[j,k], r[k,k]) ; θ₃ = atan2(−e·r[i,j], r[i,i]).
    cos θ₂ se lit sur les deux termes qui le portent, pas sur √(1 − sin²) : près du blocage, arcsin perdait la
    moitié des chiffres (1,5·10⁻⁸ d'écart de recomposition, tests_agi/test_mouvement_transfert.py).
    """
    axes = axes.upper()
    if len(axes) != 3 or len(set(axes)) != 3 or set(axes) - set("XYZ"):
        raise ValueError("ordre de canaux de rotation non géré : %r (trois axes distincts attendus)" % axes)
    i, j, k = ("XYZ".index(c) for c in axes)
    e = 1.0 if (i, j, k) in ((0, 1, 2), (1, 2, 0), (2, 0, 1)) else -1.0
    r = np.asarray(r, dtype=np.float64)
    s2 = e * r[..., i, k]
    c2 = np.hypot(r[..., i, i], r[..., i, j])
    t2 = np.arctan2(s2, c2)
    bloque = c2 < EPS_DIRECTION
    t1 = np.where(bloque, np.arctan2(e * r[..., k, j], r[..., j, j]), np.arctan2(-e * r[..., j, k], r[..., k, k]))
    t3 = np.where(bloque, 0.0, np.arctan2(-e * r[..., i, j], r[..., i, i]))
    return np.degrees(np.stack([t1, t2, t3], axis=-1))


# --------------------------------------------------------------------------- la loi

def ordre_parent_d_abord(parents: list[int]) -> list[int]:
    n = len(parents)
    enfants: dict[int, list[int]] = {}
    for i, p in enumerate(parents):
        enfants.setdefault(p, []).append(i)
    ordre, pile = [], list(reversed(enfants.get(-1, [])))
    while pile:
        i = pile.pop()
        ordre.append(i)
        pile.extend(reversed(enfants.get(i, [])))
    if len(ordre) != n:
        raise ValueError("hiérarchie des articulations appariées cyclique ou incomplète")
    return ordre


def correspondance(parents: list[int], directions_cible: list[list[np.ndarray]],
                   directions_source: list[list[np.ndarray]]) -> tuple[np.ndarray, list[str]]:
    """Rotations monde S (J, 3, 3) de la pose de correspondance, et la règle appliquée à chaque articulation.

    `parents[j]` : indice de l'articulation appariée parente (−1 pour une racine). `directions_cible[j]` et
    `directions_source[j]` : directions de j vers chacun de ses enfants appariés, dans le même ordre, à la liaison
    de la cible et au repos de la source.
    """
    n = len(parents)
    s = np.repeat(np.eye(3)[None], n, axis=0)
    regles = [""] * n
    for j in ordre_parent_d_abord(parents):
        dc, ds = directions_cible[j], directions_source[j]
        valides = [(a, b) for a, b in zip(dc, ds)
                   if np.linalg.norm(a) > EPS_DIRECTION and np.linalg.norm(b) > EPS_DIRECTION]
        if len(valides) == 1:
            s[j] = arc_minimal(valides[0][0], valides[0][1])
            regles[j] = "arc_minimal" + ("_oppose" if directions_opposees(*valides[0]) else "")
        elif len(valides) > 1:
            s[j] = rotation_de_wahba(np.array([a for a, _ in valides]), np.array([b for _, b in valides]))
            regles[j] = "wahba"
        elif parents[j] >= 0:
            s[j] = s[parents[j]]
            regles[j] = "herite_du_parent"
        else:
            regles[j] = "identite"
    return s, regles


def rotations_du_cube() -> np.ndarray:
    """Les 24 rotations propres qui permutent les axes du repère, au signe près (24, 3, 3) : les changements de
    convention d'axes entre fichiers (+Y vertical en glTF et dans la plupart des BVH, +Z dans d'autres)."""
    import itertools

    out = []
    for perm in itertools.permutations(range(3)):
        for signes in itertools.product((1.0, -1.0), repeat=3):
            m = np.zeros((3, 3))
            for ligne, (col, sg) in enumerate(zip(perm, signes)):
                m[ligne, col] = sg
            if np.linalg.det(m) > 0:
                out.append(m)
    return np.array(out)


# Les rotations du cube sont à 90° au moins l'une de l'autre : un alignement plus loin que 45° de la plus proche
# ne désigne aucune convention d'axes (définition).
ALIGNEMENT_AMBIGU_DEG = 45.0
_NOMS_AXES = {(0, 1.0): "X", (0, -1.0): "-X", (1, 1.0): "Y", (1, -1.0): "-Y", (2, 1.0): "Z", (2, -1.0): "-Z"}


def _nom_axe(v: np.ndarray) -> str:
    k = int(np.argmax(np.abs(v)))
    return _NOMS_AXES[(k, float(np.sign(v[k]) or 1.0))]


def alignement_des_mondes(segments_source: np.ndarray, segments_cible: np.ndarray) -> dict[str, Any]:
    """Changement de convention d'axes qui ramène le monde de la source sur celui de la cible.

    Loi : la rotation de Wahba qui aligne au mieux, ensemble, les segments appariés (parent → enfant) de la source
    au repos sur ceux de la cible à la liaison, arrondie à la rotation du cube la plus proche. Deux fichiers ne
    diffèrent que par une convention d'axes (verticale +Y ou +Z, face vers +Z ou −Z) ; ce qui reste (bras en T
    contre bras en A, proportions) est la différence des poses, laissée à la pose de correspondance. Rend la
    rotation `G` (source → cible, (3, 3)), son angle, l'écart de Wahba à `G`, l'axe vertical et l'axe avant de la
    source (ceux que `G` amène sur +Y et −Z de la cible), et `ambigu` quand l'écart dépasse 45°.
    """
    a = np.asarray(segments_source, dtype=np.float64).reshape(-1, 3)
    b = np.asarray(segments_cible, dtype=np.float64).reshape(-1, 3)
    garde = (np.linalg.norm(a, axis=1) > EPS_DIRECTION) & (np.linalg.norm(b, axis=1) > EPS_DIRECTION)
    sortie: dict[str, Any] = {"segments": int(garde.sum())}
    if garde.sum() < 2:
        sortie.update({"G": np.eye(3), "estime": False, "ambigu": True, "rotation_deg": 0.0, "residu_deg": None,
                       "axe_vertical_source": "Y", "axe_avant_source": "-Z",
                       "motif": "moins de deux segments appariés : convention d'axes non estimée"})
        return sortie
    w = rotation_de_wahba(a[garde], b[garde])
    cube = rotations_du_cube()
    ecarts = angle_de_rotation(np.swapaxes(cube, -1, -2) @ w[None])
    g = cube[int(np.argmin(ecarts))]
    residu = float(np.degrees(ecarts.min()))
    sortie.update({"G": g, "estime": True, "ambigu": residu > ALIGNEMENT_AMBIGU_DEG,
                   "rotation_deg": round(float(np.degrees(angle_de_rotation(g))), 3),
                   "wahba_deg": round(float(np.degrees(angle_de_rotation(w))), 3), "residu_deg": round(residu, 3),
                   "axe_vertical_source": _nom_axe(g.T @ np.array([0.0, 1.0, 0.0])),
                   "axe_avant_source": _nom_axe(g.T @ np.array([0.0, 0.0, -1.0])), "motif": None})
    return sortie


def segments_apparies(paires: list[tuple[int, int]], pos_source: np.ndarray, parents_source: list[int],
                      pos_cible: np.ndarray, parents_cible: list[int]) -> tuple[np.ndarray, np.ndarray]:
    """Segments (parent apparié → enfant apparié) des deux squelettes, dans le même ordre."""
    parents, _, _ = _structure(paires, parents_source, parents_cible)
    seg_s, seg_c = [], []
    for k, p in enumerate(parents):
        if p < 0:
            continue
        seg_s.append(pos_source[paires[k][0]] - pos_source[paires[p][0]])
        seg_c.append(pos_cible[paires[k][1]] - pos_cible[paires[p][1]])
    return np.array(seg_s).reshape(-1, 3), np.array(seg_c).reshape(-1, 3)


def alignement_bvh_squelette(bvh: dict[str, Any], noms_cible: list[str], parents_cible: list[int],
                             positions_cible: np.ndarray) -> dict[str, Any]:
    """`alignement_des_mondes` entre un BVH lu (`lire_bvh`) et un squelette cible (têtes d'os à la liaison, monde
    +Y vertical), appariés par leurs noms (`apparier`)."""
    fk = cinematique_bvh(bvh)
    paires = apparier(bvh["noms"], noms_cible, parents_source=bvh["parents"], parents_cible=parents_cible,
                      positions_source=fk["positions_repos"], positions_cible=positions_cible)
    if len(paires) < APPARIEMENT_MINIMAL:
        al = alignement_des_mondes(np.zeros((0, 3)), np.zeros((0, 3)))
        al["motif"] = "os non appariés par leurs noms (%d paire(s)) : convention d'axes non estimée" % len(paires)
        al["paires"] = len(paires)
        return al
    seg_s, seg_c = segments_apparies(paires, fk["positions_repos"], bvh["parents"],
                                     np.asarray(positions_cible, dtype=np.float64), parents_cible)
    al = alignement_des_mondes(seg_s, seg_c)
    al["paires"] = len(paires)
    return al


def vecteur_axe(nom: str) -> np.ndarray:
    """Vecteur unitaire d'un nom d'axe (« X », « -Z », …)."""
    nom = str(nom).strip().upper()
    v = np.zeros(3)
    v["XYZ".index(nom[-1])] = -1.0 if nom.startswith("-") else 1.0
    return v


def rotation_d_import(avant: str, haut: str, avant_arrivee=(0.0, 1.0, 0.0), haut_arrivee=(0.0, 0.0, 1.0)
                      ) -> np.ndarray:
    """Rotation (3, 3) qui amène les axes `avant` et `haut` d'un fichier sur l'avant et le haut d'arrivée (par défaut
    ceux de Blender, +Y et +Z) : la conversion qu'applique un import réglé sur ces axes (inverse d'`axes_d_import`).
    `rotation_d_import("-Z", "Y")` est la conversion par défaut de l'import BVH de Blender."""
    a, h = vecteur_axe(avant), vecteur_axe(haut)
    depart = np.stack([a, h, np.cross(a, h)], axis=1)
    aa, ha = np.asarray(avant_arrivee, dtype=np.float64), np.asarray(haut_arrivee, dtype=np.float64)
    arrivee = np.stack([aa, ha, np.cross(aa, ha)], axis=1)
    return arrivee @ depart.T


def redresser_la_verticale(g: np.ndarray, haut_arrivee=(0.0, 1.0, 0.0), defaut: np.ndarray | None = None
                           ) -> np.ndarray:
    """Seule la VERTICALE est une convention à aligner (loi 0) : rotation qui amène la verticale de la source sur
    celle du monde d'arrivée par l'arc minimal, appliqué après la conversion `defaut` (l'import tel qu'il est
    réglé ; identité par défaut), arrondie à la rotation du cube la plus proche.

    `g` (alignement_des_mondes : source → arrivée, lacet compris) ne sert qu'à lire la verticale de la source :
    gᵀ·haut. Le lacet (vers où le personnage regarde) n'est pas une convention que l'on peut retirer sans risque :
    l'outil de transfert reconnaît la gauche et la droite de la source par leur position une fois importée (une
    source tournée d'un demi-tour à l'import avait ses côtés échangés : banc Blender du 28/11/2026, os « hand.L »
    posé sur la main droite du BVH). Il reste à la pose de correspondance (le lacet de la racine), comme avant."""
    h = np.asarray(haut_arrivee, dtype=np.float64)
    d = np.eye(3) if defaut is None else np.asarray(defaut, dtype=np.float64)
    u_source = np.asarray(g, dtype=np.float64).T @ h
    r = arc_minimal(d @ u_source, h) @ d
    cube = rotations_du_cube()
    return cube[int(np.argmin(angle_de_rotation(np.swapaxes(cube, -1, -2) @ r[None])))]


def axes_d_import(g: np.ndarray, avant_arrivee=(0.0, 1.0, 0.0), haut_arrivee=(0.0, 0.0, 1.0)) -> tuple[str, str]:
    """Axes (avant, haut) du fichier source que la rotation `g` (fichier → monde d'arrivée) amène sur l'avant et le
    haut du monde d'arrivée. Par défaut (avant +Y, haut +Z : la convention de `bpy_extras.io_utils.axis_conversion`,
    dont l'import BVH de Blender se sert), ce sont les `axis_forward` / `axis_up` qui font appliquer exactement `g`
    par l'import : un BVH +Y vertical rend (−Z, Y), les valeurs par défaut de l'import ; un BVH +Z vertical (Y, Z)."""
    g = np.asarray(g, dtype=np.float64)
    return _nom_axe(g.T @ np.asarray(avant_arrivee, dtype=np.float64)), _nom_axe(
        g.T @ np.asarray(haut_arrivee, dtype=np.float64))


def changer_de_monde(fk: dict[str, np.ndarray], g: np.ndarray) -> dict[str, np.ndarray]:
    """Cinématique exprimée dans un autre monde (rotation `g`) : positions g·p, rotations g·W·gᵀ (le mouvement est
    le même, seule la convention d'axes change)."""
    gt = g.T
    return {"positions": fk["positions"] @ gt, "rotations": g @ fk["rotations"] @ gt,
            "positions_repos": fk["positions_repos"] @ gt, "rotations_repos": g @ fk["rotations_repos"] @ gt}


def transferer_rotations(w_source: np.ndarray, w_source_repos: np.ndarray, s: np.ndarray,
                         w_cible_liaison: np.ndarray) -> np.ndarray:
    """Loi retenue : W_cible(t) = W_source(t) · W_source(repos)ᵀ · S · W_cible(liaison), (T, J, 3, 3)."""
    return w_source @ np.swapaxes(w_source_repos, -1, -2)[None] @ (s @ w_cible_liaison)[None]


def transferer_balancement_torsion(w_source: np.ndarray, w_source_repos: np.ndarray, d_source_repos: np.ndarray,
                                   d_cible_liaison: np.ndarray, w_cible_liaison: np.ndarray) -> np.ndarray:
    """Loi ÉCARTÉE, gardée pour la mesurer : direction de la source, torsion de la source rapportée au repos de
    chaque squelette. W_cible(t) = arc(d_liaison → d_source(t)) · rot(d_liaison, τ_source(t)) · W_cible(liaison)."""
    delta = w_source @ np.swapaxes(w_source_repos, -1, -2)[None]
    tau = torsion(delta, d_source_repos[None])
    d_t = np.einsum("tjab,jb->tja", delta, _unitaire(d_source_repos))
    arc = arc_minimal(np.broadcast_to(d_cible_liaison[None], d_t.shape), d_t)
    return arc @ rotation_axe_angle(np.broadcast_to(d_cible_liaison[None], d_t.shape), tau) @ w_cible_liaison[None]


def locales_depuis_monde(w: np.ndarray, parents: list[int]) -> np.ndarray:
    """Rotations relatives au parent (…, J, 3, 3) depuis des rotations monde."""
    out = np.empty_like(w)
    for j, p in enumerate(parents):
        out[..., j, :, :] = w[..., j, :, :] if p < 0 else np.swapaxes(w[..., p, :, :], -1, -2) @ w[..., j, :, :]
    return out


def nom_du_clip(nom_donne: str | None, chemin_source: str | None) -> str:
    """Le nom du clip dit le mouvement : celui que l'appelant donne, à défaut le nom du fichier source d'origine
    (jamais celui d'un fichier intermédiaire : l'appelant passe le chemin d'origine)."""
    nom = " ".join(str(nom_donne or "").split())
    if nom:
        return nom[:120]
    if chemin_source:
        return Path(chemin_source).stem[:120] or "mouvement"
    return "mouvement"


# --------------------------------------------------------------------------- BVH

def lire_bvh(chemin: str | Path) -> dict[str, Any]:
    """Hiérarchie, décalages, canaux et mouvement d'un BVH. Lève ValueError avec un motif lisible."""
    jetons = Path(chemin).read_text(encoding="utf-8", errors="replace").split()
    i = 0
    noms: list[str] = []
    parents: list[int] = []
    decalages: list[list[float]] = []
    canaux: list[list[str]] = []
    bouts: dict[int, list[float]] = {}
    pile: list[int] = []
    courant = -1
    while i < len(jetons) and jetons[i] != "MOTION":
        t = jetons[i]
        if t in ("ROOT", "JOINT"):
            noms.append(jetons[i + 1])
            parents.append(pile[-1] if pile else -1)
            decalages.append([0.0, 0.0, 0.0])
            canaux.append([])
            courant = len(noms) - 1
            i += 2
        elif t == "End":
            i += 2  # « End Site »
            courant = -2
        elif t == "{":
            pile.append(courant)
            i += 1
        elif t == "}":
            pile.pop()
            i += 1
        elif t == "OFFSET":
            v = [float(x) for x in jetons[i + 1:i + 4]]
            if courant >= 0:
                decalages[courant] = v
            elif pile and len(pile) >= 2 and pile[-2] >= 0:
                bouts[pile[-2]] = v
            i += 4
        elif t == "CHANNELS":
            k = int(jetons[i + 1])
            canaux[courant] = jetons[i + 2:i + 2 + k]
            i += 2 + k
        else:
            i += 1
    # Les « End Site » empilent −2 : `parents` doit ne voir que des articulations.
    parents = [p if p >= 0 else -1 for p in parents]
    if not noms:
        raise ValueError("BVH sans articulation")
    if i >= len(jetons):
        raise ValueError("BVH sans section MOTION")
    try:
        k = jetons.index("Frames:", i)
        n_images = int(jetons[k + 1])
        k2 = jetons.index("Time:", k)
        pas = float(jetons[k2 + 1])
    except (ValueError, IndexError) as exc:
        raise ValueError("BVH : en-tête MOTION illisible (%s)" % exc) from exc
    largeur = sum(len(c) for c in canaux)
    valeurs = np.asarray([float(x) for x in jetons[k2 + 2:]], dtype=np.float64)
    if largeur == 0 or len(valeurs) < largeur:
        raise ValueError("BVH : mouvement vide")
    n_lus = len(valeurs) // largeur
    mouvement = valeurs[:n_lus * largeur].reshape(n_lus, largeur)
    reste = len(valeurs) - n_lus * largeur
    # Un fichier dont les lignes ne font pas le compte déclaré (« Frames: ») est tronqué ou corrompu : il est lu
    # tel qu'il est, et l'écart est rendu pour être DIT (jamais attribué au fichier livré).
    ecart = None
    if n_lus != n_images or reste:
        ecart = ("BVH tronqué ou incomplet : %d image(s) lue(s) pour %d déclarée(s) (« Frames: »)%s"
                 % (n_lus, n_images, ", %d valeur(s) d'une ligne incomplète ignorée(s)" % reste if reste else ""))
    return {"chemin": str(chemin), "noms": noms, "parents": parents, "decalages": np.asarray(decalages),
            "canaux": canaux, "bouts": bouts, "mouvement": mouvement, "images_declarees": n_images,
            "images_lues": n_lus, "ecart_images": ecart, "pas_s": pas}


_AXES = {"X": np.array([1.0, 0.0, 0.0]), "Y": np.array([0.0, 1.0, 0.0]), "Z": np.array([0.0, 0.0, 1.0])}


def cinematique_bvh(bvh: dict[str, Any]) -> dict[str, np.ndarray]:
    """Positions (T, J, 3) et rotations monde (T, J, 3, 3) de chaque articulation, et le repos (rotations nulles).

    Convention BVH : la rotation locale est le produit des rotations dans l'ordre des canaux (Zrot Yrot Xrot →
    Rz·Ry·Rx) ; la position d'une articulation est celle de son parent plus son décalage tourné par le parent,
    plus ses canaux de position.
    """
    m = bvh["mouvement"]
    t_n = len(m)
    noms, parents, dec = bvh["noms"], bvh["parents"], bvh["decalages"]
    j_n = len(noms)
    rot = np.repeat(np.eye(3)[None, None], t_n, axis=0).repeat(j_n, axis=1)
    pos = np.zeros((t_n, j_n, 3))
    col = 0
    for j in range(j_n):
        locale = np.repeat(np.eye(3)[None], t_n, axis=0)
        translation = np.zeros((t_n, 3))
        for c in bvh["canaux"][j]:
            v = m[:, col]
            col += 1
            axe = c[0].upper()
            if c.lower().endswith("rotation"):
                locale = locale @ rotation_axe_angle(_AXES[axe], np.radians(v))
            elif c.lower().endswith("position"):
                translation[:, "XYZ".index(axe)] = v
        p = parents[j]
        if p < 0:
            rot[:, j] = locale
            pos[:, j] = dec[j] + translation
        else:
            rot[:, j] = rot[:, p] @ locale
            pos[:, j] = pos[:, p] + np.einsum("tab,tb->ta", rot[:, p], dec[j] + translation)
    repos = np.zeros((j_n, 3))
    for j in range(j_n):
        p = parents[j]
        repos[j] = dec[j] if p < 0 else repos[p] + dec[j]
    return {"positions": pos, "rotations": rot, "positions_repos": repos,
            "rotations_repos": np.repeat(np.eye(3)[None], j_n, axis=0)}


# --------------------------------------------------------------------------- GLB

def _parents_articulations(gltf: dict, articulations: list[int]) -> list[int]:
    parent_noeud: dict[int, int] = {}
    for i, n in enumerate(gltf.get("nodes", [])):
        for c in n.get("children", []) or []:
            parent_noeud[int(c)] = i
    rang = {n: k for k, n in enumerate(articulations)}
    out = []
    for n in articulations:
        p = parent_noeud.get(n)
        while p is not None and p not in rang:
            p = parent_noeud.get(p)
        out.append(rang[p] if p is not None else -1)
    return out


def lire_squelette_glb(chemin: str | Path, animation: int = 0, instants: np.ndarray | None = None,
                       limites: list[str] | None = None) -> dict[str, Any]:
    """Articulations de la première peau, liaison (matrices de liaison inverses), et repères monde aux instants
    demandés du clip `animation` (par défaut : les instants de ses clés). Lève ValueError avec un motif."""
    from juge_3d import mouvement as jm  # lecture et jeu d'un clip selon glTF 2.0 (même code que le juge)
    from monde import glb_lecture

    limites = [] if limites is None else limites
    gltf, binaire = glb_lecture.lire(chemin)
    peaux = gltf.get("skins", [])
    if not peaux:
        raise ValueError("aucune peau (skin) dans le fichier")
    peau = peaux[0]
    if len(peaux) > 1:
        limites.append("%d peaux : seule la première est mesurée" % len(peaux))
    arts = [int(j) for j in peau["joints"]]
    if "inverseBindMatrices" in peau:
        ibm = glb_lecture.accesseur(gltf, binaire, int(peau["inverseBindMatrices"])).reshape(-1, 4, 4)
        liaison = np.linalg.inv(np.transpose(ibm, (0, 2, 1)))
    else:
        mm = glb_lecture.matrices_monde(gltf)
        liaison = np.stack([mm[j] for j in arts])
        limites.append("peau sans matrices de liaison inverses : liaison = pose des nœuds")
    noms = [gltf["nodes"][j].get("name") or ("noeud_%d" % j) for j in arts]
    sortie: dict[str, Any] = {"noms": noms, "noeuds": arts, "parents": _parents_articulations(gltf, arts),
                              "liaison": liaison, "animations": len(gltf.get("animations", [])), "gltf": gltf}
    anims = gltf.get("animations", [])
    if not anims or animation >= len(anims):
        sortie.update({"nom_clip": None, "instants": np.zeros(0), "monde": None, "cles": np.zeros(0)})
        return sortie
    pistes = jm._pistes(gltf, binaire, anims[animation], limites)
    cles = np.unique(np.concatenate([p["entree"] for p in pistes])) if pistes else np.zeros(0)
    t = cles if instants is None else np.asarray(instants, dtype=np.float64)
    scene = jm._Scene(gltf, limites)
    monde = scene.monde(pistes, t, garder=set(arts)) if len(t) else None
    if monde is not None:
        monde = np.stack([np.broadcast_to(monde[j], (len(t), 4, 4)) if monde[j].ndim == 2 else monde[j]
                          for j in arts], axis=1)
    sortie.update({"nom_clip": anims[animation].get("name"), "instants": t, "monde": monde, "cles": cles,
                   "pistes": len(pistes)})
    return sortie


def _trs_depuis_matrice(m: np.ndarray) -> tuple[list[float], list[float], list[float]]:
    """(translation, rotation (x, y, z, w), échelle) avec T·R·S = m (sans cisaillement).

    Déterminant négatif (articulation liée en miroir) : le miroir est porté par l'échelle X (s₀ < 0) et la rotation
    est celle de m·diag(−1, 1, 1), propre ; prendre la rotation propre la plus proche de m elle-même retournait
    une colonne arbitraire (contre-preuve du 21/11/2026 : écart de recomposition jusqu'à 1,98)."""
    t = np.asarray(m, dtype=np.float64)[:3, 3]
    a = np.asarray(m, dtype=np.float64)[:3, :3].copy()
    s = np.linalg.norm(a, axis=0)
    if np.linalg.det(a) < 0:
        a[:, 0] = -a[:, 0]
        s[0] = -s[0]
    r = orthonormer(a / np.where(np.abs(s) > 0, np.abs(s), 1.0))
    w, x, y, z = quaternion(r)
    return [float(v) for v in t], [float(x), float(y), float(z), float(w)], [float(v) for v in s]


def ranger_liaison_dans_les_noeuds(gltf: dict, binaire: bytes) -> int:
    """Range dans les nœuds des articulations de chaque peau la pose de liaison (voir la convention ci-dessous).

    Convention retenue : un logiciel qui affiche le fichier sans jouer l'animation montre le maillage tel qu'il a
    été lié, sans déformation ; une image du clip rangée dans les nœuds ferait juger la pose d'un instant comme la
    pose du modèle (le banc du 21/11/2026 y a lu 22 % de triangles retournés, ceux d'une pose en T que le clip ne
    montrait jamais). Modifie `gltf` en place ; rend le nombre de nœuds réécrits.
    """
    from monde import glb_lecture

    parent_noeud: dict[int, int] = {}
    for i, n in enumerate(gltf.get("nodes", [])):
        for c in n.get("children", []) or []:
            parent_noeud[int(c)] = i
    voulu: dict[int, np.ndarray] = {}
    for peau in gltf.get("skins", []):
        if "inverseBindMatrices" not in peau:
            continue
        ibm = glb_lecture.accesseur(gltf, binaire, int(peau["inverseBindMatrices"])).reshape(-1, 4, 4)
        for j, m in zip(peau["joints"], ibm):
            voulu.setdefault(int(j), np.linalg.inv(m.T))
    if not voulu:
        return 0
    nouveau: dict[int, np.ndarray] = {}

    def monde(i: int) -> np.ndarray:
        if i in voulu:
            return voulu[i]
        if i in nouveau:
            return nouveau[i]
        p = parent_noeud.get(i)
        m = glb_lecture._trs(gltf["nodes"][i])
        nouveau[i] = m if p is None else monde(p) @ m
        return nouveau[i]

    ecrits = 0
    for j, w in voulu.items():
        p = parent_noeud.get(j)
        locale = w if p is None else np.linalg.inv(monde(p)) @ w
        noeud = gltf["nodes"][j]
        noeud.pop("matrix", None)
        t, q, s = _trs_depuis_matrice(locale)
        noeud["translation"], noeud["rotation"], noeud["scale"] = t, q, s
        ecrits += 1
    return ecrits


def ranger_liaison_dans_le_fichier(glb_entree: str | Path, glb_sortie: str | Path) -> dict[str, Any]:
    """Copie d'un GLB dont les nœuds sont rangés en pose de liaison, animations gardées : mesurer la déformation
    d'un clip depuis la liaison, quand le fichier rangeait une autre pose dans ses nœuds."""
    import glb_io

    gltf, blob = glb_io.load(str(glb_entree))
    ecrits = ranger_liaison_dans_les_noeuds(gltf, blob)
    Path(glb_sortie).parent.mkdir(parents=True, exist_ok=True)
    glb_io.save(str(glb_sortie), gltf, blob)
    return {"entree": str(glb_entree), "sortie": str(glb_sortie), "noeuds_en_liaison": ecrits}


def preparer_sans_animation(glb_entree: str | Path, glb_sortie: str | Path) -> dict[str, Any]:
    """Copie d'un GLB riggé sans ses animations, nœuds rangés en pose de liaison : l'entrée d'un nouveau transfert."""
    import glb_io

    gltf, blob = glb_io.load(str(glb_entree))
    n_anim = len(gltf.get("animations", []))
    gltf.pop("animations", None)
    ecrits = ranger_liaison_dans_les_noeuds(gltf, blob)
    Path(glb_sortie).parent.mkdir(parents=True, exist_ok=True)
    glb_io.save(str(glb_sortie), gltf, blob)
    return {"entree": str(glb_entree), "sortie": str(glb_sortie), "animations_retirees": n_anim,
            "noeuds_en_liaison": ecrits}


# --------------------------------------------------------------------------- appariement

def normaliser_nom(nom: str) -> str:
    """Nom d'os sans espace de noms (« mixamorig: »), séparateurs ni casse."""
    return re.sub(r"[^a-z0-9]", "", str(nom).split(":")[-1].split("|")[-1].lower())


def _prolongement_meme_os(court: str, long: str) -> bool:
    """`long` prolonge `court` (noms normalisés) en désignant le même os. Un prolongement qui porte un numéro
    désigne un autre maillon d'une chaîne numérotée (Spine → Spine1, Spine2 ; LeftHand → LeftHandIndex1, première
    phalange de l'index), jamais le même os : il est refusé. Un prolongement sans numéro (LeftToe ↔ LeftToeBase)
    est une autre écriture du même os."""
    return long != court and long.startswith(court) and not re.search(r"\d", long[len(court):])


def _ancetre_apparie(i: int, parents: list[int], pris: dict[int, int]) -> int:
    """Indice (dans l'autre squelette) de l'ancêtre apparié le plus proche de l'os i, −1 s'il n'y en a pas."""
    p = parents[i] if 0 <= i < len(parents) else -1
    while p >= 0 and p not in pris:
        p = parents[p]
    return pris[p] if p >= 0 else -1


# Longueurs de segments lues en simple précision (≈ 1e-7 relatif, fichiers glTF) : 1e-5 en logarithme est l'arrondi
# ×100, définition numérique et non tolérance de qualité.
PROPORTION_NUMERIQUE = 1e-5


def _log_proportions(paires: list[tuple[int, int]], parents_s: list[int], parents_c: list[int],
                     pos_s: np.ndarray, pos_c: np.ndarray) -> list[float]:
    """log(|segment cible| / |segment source|) des segments (ancêtre apparié → os) dont les deux ancêtres sont appariés
    ensemble : l'échelle de la cible et l'écart de ses proportions, mesurés sur les os appariés."""
    s_vers_c = dict(paires)
    pris_c = {c: c for c in s_vers_c.values()}
    out = []
    for s, c in paires:
        a_c = _ancetre_apparie(s, parents_s, s_vers_c)
        if a_c < 0 or a_c != _ancetre_apparie(c, parents_c, pris_c):
            continue
        a_s = parents_s[s]
        while a_s >= 0 and a_s not in s_vers_c:
            a_s = parents_s[a_s]
        ls, lc = float(np.linalg.norm(pos_s[s] - pos_s[a_s])), float(np.linalg.norm(pos_c[c] - pos_c[a_c]))
        if ls > EPS_DIRECTION and lc > EPS_DIRECTION:
            out.append(math.log(lc / ls))
    return out


def apparier(noms_source: list[str], noms_cible: list[str],
             appariement: dict[str, str] | None = None, parents_source: list[int] | None = None,
             parents_cible: list[int] | None = None, positions_source: np.ndarray | None = None,
             positions_cible: np.ndarray | None = None) -> list[tuple[int, int]]:
    """Paires (indice source, indice cible). Un appariement donné (nom source → nom cible) l'emporte ; sinon les
    noms normalisés identiques, puis un nom qui prolonge l'autre quand un seul candidat reste (`_prolongement_meme_os`
    : jamais un prolongement numéroté, LeftHand ↔ LeftHandIndex1).

    Un prolongement SANS numéro est ambigu par le nom seul : LeftToe ↔ LeftToeBase désigne le même os, LeftHand ↔
    LeftHandIndex la première phalange d'une cible qui n'a pas de main (contre-preuve du 28/11/2026). Les noms ne
    tranchent pas ; la hiérarchie non plus (les deux os sont sous le même ancêtre apparié). Quand les deux hiérarchies
    sont données, la paire n'est gardée que si (1) les ancêtres appariés les plus proches des deux os sont appariés
    ensemble (même endroit des deux chaînes) et (2) la longueur du segment qui y mène suit l'échelle des os appariés
    par nom exact : |log(l_cible / l_source) − m| ≤ e + PROPORTION_NUMERIQUE, m et e étant la médiane et l'écart
    maximal à la médiane de ces mêmes logarithmes sur les segments exacts (les proportions de CES deux squelettes,
    mesurées, pas un seuil réglé). Un doigt pris pour la main est plus loin que la main d'une paume entière. Sans
    positions (ou sans deux segments exacts pour mesurer l'échelle), le prolongement n'est pas confirmé : il est
    refusé. Sans hiérarchie, la règle de nom seule s'applique (appariement non vérifié)."""
    if appariement:
        rs = {n: i for i, n in enumerate(noms_source)}
        rc = {n: i for i, n in enumerate(noms_cible)}
        return [(rs[a], rc[b]) for a, b in appariement.items() if a in rs and b in rc]
    ns = [normaliser_nom(n) for n in noms_source]
    nc = [normaliser_nom(n) for n in noms_cible]
    paires, pris_s, pris_c = [], set(), set()
    index_c: dict[str, list[int]] = {}
    for k, n in enumerate(nc):
        index_c.setdefault(n, []).append(k)
    for i, n in enumerate(ns):
        cands = [k for k in index_c.get(n, []) if k not in pris_c]
        if len(cands) == 1 and n:
            paires.append((i, cands[0]))
            pris_s.add(i)
            pris_c.add(cands[0])
    hierarchie = parents_source is not None and parents_cible is not None
    mesure = None
    if hierarchie and positions_source is not None and positions_cible is not None:
        ps = np.asarray(positions_source, dtype=np.float64).reshape(-1, 3)
        pc = np.asarray(positions_cible, dtype=np.float64).reshape(-1, 3)
        logs = _log_proportions(paires, parents_source, parents_cible, ps, pc)
        if len(logs) >= APPARIEMENT_MINIMAL:
            m = float(np.median(logs))
            mesure = (ps, pc, m, float(np.max(np.abs(np.asarray(logs) - m))))
    for i, n in enumerate(ns):
        if i in pris_s or not n:
            continue
        cands = [k for k, m_ in enumerate(nc) if k not in pris_c and m_
                 and (_prolongement_meme_os(n, m_) or _prolongement_meme_os(m_, n))]
        if len(cands) != 1:
            continue
        k = cands[0]
        if hierarchie:
            # Les deux ancêtres comparés dans le squelette cible : celui de la source par son appariement, celui du
            # candidat tel quel.
            a_c = _ancetre_apparie(i, parents_source, dict(paires))
            if a_c != _ancetre_apparie(k, parents_cible, {c: c for c in pris_c}) or a_c < 0 or mesure is None:
                continue
            ps, pc, m, e = mesure
            a_s = parents_source[i]
            while a_s >= 0 and a_s not in pris_s:
                a_s = parents_source[a_s]
            ls, lc = float(np.linalg.norm(ps[i] - ps[a_s])), float(np.linalg.norm(pc[k] - pc[a_c]))
            if not (ls > EPS_DIRECTION and lc > EPS_DIRECTION) or abs(math.log(lc / ls) - m) > e + PROPORTION_NUMERIQUE:
                continue
        paires.append((i, k))
        pris_s.add(i)
        pris_c.add(k)
    return sorted(paires)


# --------------------------------------------------------------------------- instrument

def _stats_deg(v: np.ndarray) -> dict[str, float | None]:
    v = np.degrees(np.abs(np.asarray(v, dtype=np.float64)).reshape(-1))
    v = v[np.isfinite(v)]
    if not len(v):
        return {"p50": None, "p95": None, "max": None}
    return {"p50": round(float(np.percentile(v, 50)), 3), "p95": round(float(np.percentile(v, 95)), 3),
            "max": round(float(v.max()), 3)}


def _stats(v: np.ndarray, chiffres: int = 5) -> dict[str, float | None]:
    v = np.abs(np.asarray(v, dtype=np.float64)).reshape(-1)
    v = v[np.isfinite(v)]
    if not len(v):
        return {"p50": None, "p95": None, "max": None}
    return {"p50": round(float(np.percentile(v, 50)), chiffres), "p95": round(float(np.percentile(v, 95)), chiffres),
            "max": round(float(v.max()), chiffres)}


def _structure(paires: list[tuple[int, int]], parents_s: list[int], parents_c: list[int]
               ) -> tuple[list[int], list[list[int]], list[str]]:
    """Parent apparié de chaque paire et enfants appariés ; les incohérences (un enfant dont l'ancêtre apparié
    diffère d'un squelette à l'autre) sont écartées et rapportées."""
    par_s = {s: k for k, (s, _) in enumerate(paires)}
    par_c = {c: k for k, (_, c) in enumerate(paires)}

    def ancetre(i: int, parents: list[int], rang: dict[int, int]) -> int:
        p = parents[i]
        while p >= 0 and p not in rang:
            p = parents[p]
        return rang[p] if p >= 0 else -1

    parents, ecarts = [], []
    for k, (s, c) in enumerate(paires):
        ps, pc = ancetre(s, parents_s, par_s), ancetre(c, parents_c, par_c)
        if ps != pc:
            ecarts.append("paire %d : ancêtre apparié différent (source %d, cible %d) — rattachée à la source" %
                          (k, ps, pc))
        parents.append(ps)
    enfants: list[list[int]] = [[] for _ in paires]
    for k, p in enumerate(parents):
        if p >= 0:
            enfants[p].append(k)
    return parents, enfants, ecarts


def _couples_de_jumeaux(paires: list[tuple[int, int]], parents_source: list[int], parents_cible: list[int]
                        ) -> list[tuple[int, list[int], list[int]]]:
    """Couples de membres jumeaux : deux enfants appariés d'un même os apparié dont les sous-arbres appariés ont la
    même forme (nombre d'os et profondeur). Rend (paire parente, sous-arbre a, sous-arbre b), sous-arbres en indices
    de paires, parcourus en profondeur (l'os d'abord, puis ses enfants dans l'ordre des paires), du haut vers le bas."""
    parents, enfants, _ = _structure(paires, parents_source, parents_cible)
    n = len(paires)
    desc: list[list[int]] = [[] for _ in range(n)]
    forme: list[tuple[int, int]] = [(0, 0)] * n
    ordre = ordre_parent_d_abord(parents)
    for k in reversed(ordre):
        desc[k] = [k] + [d for e in enfants[k] for d in desc[e]]
        forme[k] = (len(desc[k]), 1 + max((forme[e][1] for e in enfants[k]), default=0))
    out = []
    for k in ordre:
        for x in range(len(enfants[k])):
            for y in range(x + 1, len(enfants[k])):
                a, b = enfants[k][x], enfants[k][y]
                if forme[a] == forme[b]:
                    out.append((k, desc[a], desc[b]))
    return out


def lateralite(pos_source: np.ndarray, parents_source: list[int], pos_cible: np.ndarray, parents_cible: list[int],
               paires: list[tuple[int, int]], haut) -> dict[str, Any]:
    """Les membres jumeaux sont-ils rangés du même côté dans les deux squelettes ?

    Jumeaux (`_couples_de_jumeaux`) : les deux jambes sous le bassin, les deux épaules sous la poitrine, reconnues
    par la hiérarchie et la forme de leurs sous-arbres, quels que soient les noms. Pour chaque couple (a, b) et chaque
    instant, u = centre(sous-arbre a) − centre(sous-arbre b), projeté sur le plan horizontal (perpendiculaire à
    `haut`, vecteur du monde commun aux deux squelettes) ; cos(u_source, u_cible). Des membres échangés (gauche de la
    source portée par la droite de la cible), ou un corps livré dos à la source, rangent les jumeaux à l'opposé : le
    cosinus médian sur le temps est négatif. Le signe est la mesure (définition : moitié opposée de l'espace), aucun
    seuil. `pos_*` : (T, J, 3) ou (J, 3), monde commun ; rend les couples mesurés et `inversee` ; sans couple de
    jumeaux mesurable, `mesurable` est faux et le motif le dit."""
    ps = np.asarray(pos_source, dtype=np.float64)
    pc = np.asarray(pos_cible, dtype=np.float64)
    ps, pc = (ps[None] if ps.ndim == 2 else ps), (pc[None] if pc.ndim == 2 else pc)
    if len(ps) != len(pc):
        raise ValueError("lateralite : %d instants source pour %d instants cible" % (len(ps), len(pc)))
    h = _unitaire(np.asarray(haut, dtype=np.float64))

    def horizontal(u: np.ndarray) -> np.ndarray:
        return u - np.einsum("ti,i->t", u, h)[:, None] * h[None]

    couples = []
    for k, da, db in _couples_de_jumeaux(paires, parents_source, parents_cible):
        us = horizontal(ps[:, [paires[d][0] for d in da]].mean(1) - ps[:, [paires[d][0] for d in db]].mean(1))
        uc = horizontal(pc[:, [paires[d][1] for d in da]].mean(1) - pc[:, [paires[d][1] for d in db]].mean(1))
        ns_, nc_ = np.linalg.norm(us, axis=1), np.linalg.norm(uc, axis=1)
        ok = (ns_ > EPS_DIRECTION) & (nc_ > EPS_DIRECTION)
        if not ok.any():
            continue
        cos = np.einsum("ti,ti->t", us[ok], uc[ok]) / (ns_[ok] * nc_[ok])
        couples.append({"parent": paires[k][1], "jumeaux_cible": [paires[da[0]][1], paires[db[0]][1]],
                        "jumeaux_source": [paires[da[0]][0], paires[db[0]][0]], "instants": int(ok.sum()),
                        "cos_median": round(float(np.median(cos)), 5), "cos_min": round(float(cos.min()), 5)})
    if not couples:
        return {"mesurable": False, "inversee": False, "couples": [],
                "motif": "aucun couple de membres jumeaux apparié (gauche/droite non vérifiable)"}
    return {"mesurable": True, "inversee": any(c["cos_median"] < 0.0 for c in couples), "couples": couples,
            "motif": None}


def corriger_la_lateralite(pos_source: np.ndarray, parents_source: list[int], pos_cible: np.ndarray,
                           parents_cible: list[int], paires: list[tuple[int, int]], haut
                           ) -> tuple[list[tuple[int, int]], dict[str, Any]]:
    """Gauche et droite décidées par la géométrie : un couple de jumeaux rangé à l'opposé (`lateralite`, au repos, dans
    un monde où les deux squelettes regardent du même côté) est échangé — chaque os cible du sous-arbre a reçoit l'os
    source qu'avait l'os de même rang (parcours en profondeur) du sous-arbre b, et réciproquement. L'échange n'est
    gardé que s'il range ce couple du même côté sans ajouter d'incohérence de hiérarchie (`_structure`) ; du haut
    vers le bas, un couple à la fois. Rend les paires (cible inchangée, source décidée) et ce qui a été fait ; ce qui
    reste inversé est dit (`inversee`), jamais caché."""
    paires = [tuple(p) for p in paires]
    echanges, refus = [], []
    essais = set()
    for _ in range(len(paires)):
        mes = lateralite(pos_source, parents_source, pos_cible, parents_cible, paires, haut)
        jumeaux = {(paires[da[0]][1], paires[db[0]][1]): (da, db)
                   for _, da, db in _couples_de_jumeaux(paires, parents_source, parents_cible)}
        a_faire = [c for c in mes["couples"] if c["cos_median"] < 0.0
                   and tuple(c["jumeaux_cible"]) not in essais and tuple(c["jumeaux_cible"]) in jumeaux]
        if not a_faire:
            break
        c = a_faire[0]
        cle = tuple(c["jumeaux_cible"])
        essais.add(cle)
        da, db = jumeaux[cle]
        nouvelles = list(paires)
        for x, y in zip(da, db):
            nouvelles[x] = (paires[y][0], paires[x][1])
            nouvelles[y] = (paires[x][0], paires[y][1])
        ecarts_avant = len(_structure(paires, parents_source, parents_cible)[2])
        ecarts_apres = len(_structure(nouvelles, parents_source, parents_cible)[2])
        apres = lateralite(pos_source, parents_source, pos_cible, parents_cible, nouvelles, haut)
        ce_couple = [k for k in apres["couples"] if tuple(k["jumeaux_cible"]) == cle]
        if ecarts_apres <= ecarts_avant and ce_couple and ce_couple[0]["cos_median"] >= 0.0:
            paires = nouvelles
            echanges.append({"jumeaux_cible": list(cle), "cos_median_avant": c["cos_median"],
                             "cos_median_apres": ce_couple[0]["cos_median"]})
        else:
            refus.append({"jumeaux_cible": list(cle), "cos_median": c["cos_median"],
                          "motif": "l'échange ne range pas ce couple du même côté ou casse la hiérarchie"})
    final = lateralite(pos_source, parents_source, pos_cible, parents_cible, paires, haut)
    return paires, {"echanges": echanges, "refus": refus, "inversee": final["inversee"],
                    "mesurable": final["mesurable"], "motif": final["motif"], "couples": final["couples"]}


def mesurer_fidelite(bvh: str | Path, glb: str | Path, animation: int = 0,
                     appariement: dict[str, str] | None = None, comparer_lois: bool = False) -> dict[str, Any]:
    """Écart entre le mouvement livré (GLB) et le mouvement source (BVH). Voir la docstring du module."""
    rapport: dict[str, Any] = {"schema": SCHEMA, "bvh": str(bvh), "glb": str(glb), "animation": animation,
                               "mesurable": False, "motif": None, "limites": []}
    try:
        src = lire_bvh(bvh)
        fk = cinematique_bvh(src)
    except (OSError, ValueError) as exc:
        rapport["motif"] = "BVH illisible : %s" % exc
        return rapport
    try:
        cib = lire_squelette_glb(glb, animation, limites=rapport["limites"])
    except (OSError, ValueError, KeyError, IndexError) as exc:
        rapport["motif"] = "GLB illisible : %s" % exc
        return rapport
    if cib["monde"] is None or len(cib["cles"]) == 0:
        rapport["motif"] = ("clip vide : le fichier ne porte pas d'animation %d (%d animation(s))"
                            % (animation, cib["animations"]))
        return rapport
    if src.get("ecart_images"):
        rapport["limites"].append(src["ecart_images"] + " : la source mesurée est ce qui est lu ; un écart d'images "
                                  "avec le clip vient d'abord du fichier source, pas du transfert")
    paires = apparier(src["noms"], cib["noms"], appariement, parents_source=src["parents"],
                      parents_cible=cib["parents"], positions_source=fk["positions_repos"],
                      positions_cible=cib["liaison"][:, :3, 3])
    rapport["appariement"] = {
        "paires": [[src["noms"][s], cib["noms"][c]] for s, c in paires],
        "non_apparies_source": [n for i, n in enumerate(src["noms"]) if i not in {s for s, _ in paires}],
        "non_apparies_cible": len(cib["noms"]) - len(paires)}
    if len(paires) < APPARIEMENT_MINIMAL:
        rapport["motif"] = ("os non appariés : %d paire(s) entre %d os source et %d os cible (donner un "
                            "appariement)" % (len(paires), len(src["noms"]), len(cib["noms"])))
        return rapport
    parents, enfants, ecarts = _structure(paires, src["parents"], cib["parents"])
    rapport["limites"] += ecarts
    racines = [k for k, p in enumerate(parents) if p < 0]
    if len(racines) != 1:
        rapport["motif"] = "appariement sans racine unique (%d racines)" % len(racines)
        return rapport
    racine = racines[0]
    js = np.array([s for s, _ in paires])
    jc = np.array([c for _, c in paires])

    # Monde commun (loi 0) : la convention d'axes de la source se lit sur les deux squelettes ; elle est ramenée sur
    # celle de la cible avant toute mesure. Sans elle, la correspondance de l'instrument absorbait le quart de tour
    # d'une source +Z et concluait « 0° » sur un personnage livré couché (contre-preuve du 21/11/2026).
    seg_s, seg_c = segments_apparies(paires, fk["positions_repos"], src["parents"], cib["liaison"][:, :3, 3],
                                     cib["parents"])
    al = alignement_des_mondes(seg_s, seg_c)
    rapport["monde"] = dict({k: v for k, v in al.items() if k != "G"}, G=np.asarray(al["G"]).round(6).tolist())
    if not al["estime"] or al["ambigu"]:
        rapport["limites"].append(
            "convention d'axes de la source non identifiable (%s) : mesure faite dans le monde du fichier source, "
            "verticale supposée commune" % (al["motif"] or "écart de Wahba à %.1f° de la rotation d'axes la plus "
                                            "proche" % (al["residu_deg"] or 0.0)))
    else:
        # Seule la verticale est redressée (redresser_la_verticale) ; un lacet reste à la correspondance, comme dans
        # le transfert lui-même.
        g_v = redresser_la_verticale(al["G"], (0.0, 1.0, 0.0))
        rapport["monde"]["redressement_vertical"] = g_v.round(6).tolist()
        rapport["monde"]["lacet_laisse_a_la_correspondance_deg"] = round(
            float(np.degrees(angle_de_rotation(g_v.T @ al["G"]))), 3)
        if not np.allclose(g_v, np.eye(3)):
            fk = changer_de_monde(fk, g_v)
            rapport["limites"].append(
                "verticale de la source selon %s dans son fichier (convention d'axes, pas un écart de pose) : "
                "ramenée sur +Y avant la mesure ; un transfert qui l'ignore livre le personnage couché ou à "
                "l'envers (voir l'orientation de la racine)" % al["axe_vertical_source"])

    # Repos de la source, liaison de la cible (monde commun +Y).
    ps_repos = fk["positions_repos"][js]
    lia = cib["liaison"][jc]
    pc_lia = lia[:, :3, 3]
    wc_lia = orthonormer(lia[:, :3, :3])
    ws_repos = fk["rotations_repos"][js]
    dirs_c = [[pc_lia[e] - pc_lia[k] for e in enfants[k]] for k in range(len(paires))]
    dirs_s = [[ps_repos[e] - ps_repos[k] for e in enfants[k]] for k in range(len(paires))]
    s_corr, regles = correspondance(parents, dirs_c, dirs_s)
    rapport["correspondance"] = {
        "rotation_racine_deg": round(float(np.degrees(angle_de_rotation(s_corr[racine]))), 3),
        "par_os": {cib["noms"][c]: {"regle": regles[k],
                                    "rotation_deg": round(float(np.degrees(angle_de_rotation(s_corr[k]))), 3)}
                   for k, (_, c) in enumerate(paires)}}

    # Temps : la source à sa cadence ; la cible à ses clés.
    pas = float(src["pas_s"])
    n_src = len(src["mouvement"])
    cles = cib["cles"]
    t0 = float(cles[0])
    duree_cible = float(cles[-1] - cles[0])
    rapport["temps"] = {
        "images_source": n_src, "images_declarees_source": int(src["images_declarees"]),
        "cadence_source": round(1.0 / pas, 6) if pas > 0 else None,
        "duree_source_s": round((n_src - 1) * pas, 6), "images_cible": int(len(cles)),
        "duree_cible_s": round(duree_cible, 6), "debut_du_clip_s": round(t0, 6),
        "rapport_des_durees": (round(duree_cible / ((n_src - 1) * pas), 6)
                               if n_src > 1 and pas > 0 and len(cles) > 1 else None),
        "images_en_trop": int(len(cles)) - n_src, "nom_du_clip": cib["nom_clip"]}
    if n_src < 2 or len(cles) < 2:
        rapport["limites"].append(
            "une seule image (source : %d, clip : %d) : la mesure ne porte que sur une pose, pas sur un mouvement "
            "(durée et cadence non définies)" % (n_src, len(cles)))
    # Convention livrée : le clip commence à 0 s. Moins d'une demi-image de la source, c'est la même image
    # (définition) ; au-delà, l'instrument cale la source sur la première clé et le DIT.
    if abs(t0) > 0.5 * pas:
        rapport["limites"].append(
            "le clip commence à %.3f s et non à 0 s : la source est calée sur sa première clé ; un lecteur qui joue "
            "le clip depuis 0 s montre %.3f s de pose figée avant le mouvement" % (t0, t0))

    def mesurer(w_c_monde: np.ndarray, idx_src: np.ndarray) -> dict[str, Any]:
        """Écarts à la source pour des repères cible (T, J, 4, 4) mis en face des images source `idx_src`."""
        # Latéralité (monde commun +Y vertical) : jumeaux gauche/droite rangés du même côté que la source.
        cote = lateralite(fk["positions"][idx_src], src["parents"], w_c_monde[:, :, :3, 3], cib["parents"], paires,
                          (0.0, 1.0, 0.0))
        ws = fk["rotations"][idx_src][:, js]
        pos_s = fk["positions"][idx_src][:, js]
        w_c_monde = w_c_monde[:, jc]
        wc = orthonormer(w_c_monde[:, :, :3, :3])
        pos_c = w_c_monde[:, :, :3, 3]
        # Deltas monde : source depuis son repos, cible depuis sa correspondance (et depuis sa liaison).
        d_s = ws @ np.swapaxes(ws_repos, -1, -2)[None]
        ref_c = s_corr @ wc_lia
        d_c = wc @ np.swapaxes(ref_c, -1, -2)[None]
        d_c_lia = wc @ np.swapaxes(wc_lia, -1, -2)[None]
        f_s, f_c = d_s[:, racine], d_c[:, racine]
        inv_fs, inv_fc = np.swapaxes(f_s, -1, -2)[:, None], np.swapaxes(f_c, -1, -2)[:, None]
        # Écart de rotation complet dans le repère de la racine, et de la racine elle-même.
        rel_s = inv_fs @ d_s
        rel_c = inv_fc @ d_c
        rel_lia = np.swapaxes(d_c_lia[:, racine], -1, -2)[:, None] @ d_c_lia
        ecart_rot = angle_de_rotation(np.swapaxes(rel_s, -1, -2) @ rel_c)
        ecart_racine = angle_de_rotation(np.swapaxes(f_s, -1, -2) @ f_c)
        par_os: dict[str, Any] = {}
        tous_dir, tous_rot, tous_tor, exacts, residus = [], [], [], [], []
        for k, (s_i, c_i) in enumerate(paires):
            entree: dict[str, Any] = {"source": src["noms"][s_i]}
            if k != racine:
                entree["rotation_deg"] = _stats_deg(ecart_rot[:, k])
                tous_rot.append(ecart_rot[:, k])
            for e in enfants[k]:
                vs = pos_s[:, e] - pos_s[:, k]
                vc = pos_c[:, e] - pos_c[:, k]
                vs = np.einsum("tab,tb->ta", np.swapaxes(f_s, -1, -2), vs)
                vc = np.einsum("tab,tb->ta", np.swapaxes(f_c, -1, -2), vc)
                cosv = np.clip(np.einsum("ti,ti->t", _unitaire(vs), _unitaire(vc)), -1.0, 1.0)
                ang = np.arccos(cosv)
                nom_e = cib["noms"][paires[e][1]]
                entree.setdefault("direction_deg", {})[nom_e] = _stats_deg(ang)
                tous_dir.append(ang)
                if len(enfants[k]) == 1:
                    exacts.append(ang)
                else:
                    # Plusieurs enfants : la rotation de Wahba ne peut pas aligner des directions que les proportions
                    # écartent (hanches plus basses, épaules plus larges). Ce résidu constant n'est pas du mouvement.
                    residu = float(np.arccos(np.clip(_unitaire(s_corr[k] @ (pc_lia[e] - pc_lia[k]))
                                                     @ _unitaire(ps_repos[e] - ps_repos[k]), -1.0, 1.0)))
                    entree.setdefault("residu_de_correspondance_deg", {})[nom_e] = round(math.degrees(residu), 3)
                    residus.append(np.abs(ang - residu))
            if len(enfants[k]) == 1:
                e = enfants[k][0]
                axe_s = _unitaire(ps_repos[e] - ps_repos[k])
                axe_l = _unitaire(pc_lia[e] - pc_lia[k])
                axe_c = _unitaire(s_corr[k] @ axe_l)
                # Torsions dans le repère de la racine : un demi-tour du corps entier n'est la torsion d'aucun os.
                tau_s = torsion(rel_s[:, k], axe_s)
                tau_c = torsion(rel_c[:, k], axe_c)
                tau_l = torsion(rel_lia[:, k], axe_l)
                ecart = _ecart_signe(tau_c - tau_s)
                n = len(tau_l)
                entree["torsion_source_deg"] = _stats_deg(tau_s)
                entree["ecart_de_torsion_deg"] = _stats_deg(ecart)
                entree["torsion_liaison_deg"] = dict(_stats_deg(tau_l), **{
                    "image_0": round(float(np.degrees(tau_l[0])), 2),
                    "milieu": round(float(np.degrees(tau_l[n // 2])), 2),
                    "fin": round(float(np.degrees(tau_l[-1])), 2)})
                tous_tor.append(ecart)
            par_os[cib["noms"][c_i]] = entree
        # Racine : déplacement depuis la première image, rapporté à la taille de chaque squelette (étendue
        # verticale des articulations au repos), et à la hauteur de la racine au-dessus de l'articulation la plus
        # basse (la longueur de jambe pour un bipède) : c'est elle qui fixe la foulée, un transfert qui garde le pied
        # d'appui immobile met la course à l'échelle de cette hauteur, pas de la taille, quand les proportions
        # diffèrent. Les deux sont rapportés ; ni l'un ni l'autre n'est un seuil.
        rep_s, rep_c = fk["positions_repos"], cib["liaison"][:, :3, 3]
        h_s = float(np.ptp(rep_s[:, 1])) or 1.0
        h_c = float(np.ptp(rep_c[:, 1])) or 1.0
        b_s = float(rep_s[js[racine], 1] - rep_s[:, 1].min()) or h_s
        b_c = float(rep_c[jc[racine], 1] - rep_c[:, 1].min()) or h_c
        dep_s = pos_s[:, racine] - pos_s[:1, racine]
        dep_c = pos_c[:, racine] - pos_c[:1, racine]
        dp_s, dp_c = dep_s / h_s, dep_c / h_c
        concat = (lambda l: np.concatenate(l) if l else np.zeros(0))
        # Image 0 : les os à un enfant (ceux de plusieurs enfants portent un résidu de proportions constant).
        image0 = {"direction_deg_max": round(float(np.degrees(max((a[0] for a in exacts), default=0.0))), 3),
                  "rotation_deg_max": round(float(np.degrees(max((a[0] for a in tous_rot), default=0.0))), 3)}
        return {"instants": int(len(idx_src)), "lateralite": cote,
                "global": {"direction_deg": _stats_deg(concat(tous_dir)),
                           "direction_os_a_un_enfant_deg": _stats_deg(concat(exacts)),
                           "direction_os_a_plusieurs_enfants_hors_residu_deg": _stats_deg(concat(residus)),
                           "rotation_deg": _stats_deg(concat(tous_rot)),
                           "ecart_de_torsion_deg": _stats_deg(concat(tous_tor))},
                "image_0": image0,
                "racine": {"orientation_deg": _stats_deg(ecart_racine),
                           "deplacement_sur_taille": _stats(np.linalg.norm(dp_s - dp_c, axis=1)),
                           "deplacement_sur_hauteur_de_racine": _stats(np.linalg.norm(dep_s / b_s - dep_c / b_c,
                                                                                      axis=1)),
                           "course_source_sur_taille": round(float(np.linalg.norm(dp_s, axis=1).max()), 5),
                           "course_cible_sur_taille": round(float(np.linalg.norm(dp_c, axis=1).max()), 5)},
                "par_os": par_os}

    # Par le temps : chaque image source à son instant (le clip commence à sa première clé).
    t_src = t0 + pas * np.arange(n_src)
    w_temps = lire_squelette_glb(glb, animation, instants=t_src, limites=[])["monde"]
    rapport["par_le_temps"] = mesurer(w_temps, np.arange(n_src))
    # Par l'image : la k-ième clé du clip face à la k-ième image source (sépare la pose de la cadence).
    n_k = min(n_src, len(cles))
    rapport["par_l_image"] = mesurer(cib["monde"][:n_k], np.arange(n_k))
    for cle in ("par_l_image",):
        rapport[cle].pop("par_os", None)

    if comparer_lois:
        # Écart, au repère de la source, de la loi écartée (direction + torsion rapportée au repos de chacun).
        simples = [k for k in range(len(paires)) if len(enfants[k]) == 1]
        ws = fk["rotations"][:, js]
        d_src = np.array([ps_repos[enfants[k][0]] - ps_repos[k] if len(enfants[k]) == 1 else [0, 1, 0]
                          for k in range(len(paires))], dtype=np.float64)
        d_lia = np.array([pc_lia[enfants[k][0]] - pc_lia[k] if len(enfants[k]) == 1 else [0, 1, 0]
                          for k in range(len(paires))], dtype=np.float64)
        w_a = transferer_rotations(ws, ws_repos, s_corr, wc_lia)
        w_b = transferer_balancement_torsion(ws, ws_repos, d_src, d_lia, wc_lia)
        ecart = angle_de_rotation(np.swapaxes(w_a, -1, -2) @ w_b)
        rapport["loi_ecartee_balancement_torsion"] = {
            "ecart_au_repere_source_deg": _stats_deg(ecart[:, simples]),
            "par_os": {cib["noms"][paires[k][1]]: _stats_deg(ecart[:, k]) for k in simples}}

    cote = rapport["par_le_temps"]["lateralite"]
    if cote["inversee"]:
        rapport["limites"].append(
            "latéralité inversée : %s — membres jumeaux de la cible rangés à l'opposé de ceux de la source (gauche et "
            "droite échangées, ou corps livré dos à la source)" % "; ".join(
                "%s/%s sous %s (cos médian %.3f)" % (cib["noms"][c["jumeaux_cible"][0]], cib["noms"][c["jumeaux_cible"][1]],
                                                    cib["noms"][c["parent"]], c["cos_median"])
                for c in cote["couples"] if c["cos_median"] < 0.0))
    g = rapport["par_le_temps"]["global"]
    o = rapport["par_le_temps"]["racine"]["orientation_deg"]
    t = rapport["temps"]
    rapport["mesurable"] = True
    rapport["conclusion"] = (
        "%d os appariés ; au même instant, direction des os à un enfant à %.2f° de la source au 95e centile (max "
        "%.2f°), repère complet à %.2f° (max %.2f°), écart de torsion %.2f°, orientation de la racine à %.2f° (max) ; "
        "clip de %d images pour %d (%s)"
        % (len(paires), g["direction_os_a_un_enfant_deg"]["p95"] or 0.0, g["direction_os_a_un_enfant_deg"]["max"] or 0.0,
           g["rotation_deg"]["p95"] or 0.0, g["rotation_deg"]["max"] or 0.0,
           g["ecart_de_torsion_deg"]["p95"] or 0.0, o["max"] or 0.0, t["images_cible"], t["images_source"],
           "durée ×%.3f" % t["rapport_des_durees"] if t["rapport_des_durees"] is not None else "durée non définie"))
    if rapport["limites"]:
        rapport["conclusion"] += " ; limites : %d (voir « limites »)" % len(rapport["limites"])
    return rapport


def comparer_bvh(source: str | Path, retouche: str | Path) -> dict[str, Any]:
    """Écart d'une retouche appliquée au BVH lui-même (même squelette) : pour chaque articulation, l'angle de la
    rotation qui sépare son repère retouché de son repère source dans le repère de la racine (la racine : son
    orientation monde), image par image ; et le déplacement de la racine rapporté à la taille. Une retouche qui
    n'éloigne rien rend 0°. Rend un motif quand les deux fichiers ne sont pas comparables."""
    rapport: dict[str, Any] = {"schema": SCHEMA.replace("fidelite", "retouche-bvh"), "source": str(source),
                               "retouche": str(retouche), "mesurable": False, "motif": None}
    try:
        a, b = lire_bvh(source), lire_bvh(retouche)
    except (OSError, ValueError) as exc:
        rapport["motif"] = "BVH illisible : %s" % exc
        return rapport
    if a["noms"] != b["noms"] or len(a["mouvement"]) != len(b["mouvement"]):
        rapport["motif"] = ("squelettes ou nombres d'images différents (%d/%d os, %d/%d images)"
                            % (len(a["noms"]), len(b["noms"]), len(a["mouvement"]), len(b["mouvement"])))
        return rapport
    fa, fb = cinematique_bvh(a), cinematique_bvh(b)
    racine = a["parents"].index(-1)
    ra, rb = fa["rotations"], fb["rotations"]
    rel_a = np.swapaxes(ra[:, racine:racine + 1], -1, -2) @ ra
    rel_b = np.swapaxes(rb[:, racine:racine + 1], -1, -2) @ rb
    ecart = angle_de_rotation(np.swapaxes(rel_a, -1, -2) @ rel_b)
    ecart[:, racine] = angle_de_rotation(np.swapaxes(ra[:, racine], -1, -2) @ rb[:, racine])
    h = float(np.ptp(fa["positions_repos"][:, 1])) or 1.0
    dep = np.linalg.norm(fa["positions"][:, racine] - fb["positions"][:, racine], axis=1) / h
    par_os = {n: _stats_deg(ecart[:, j]) for j, n in enumerate(a["noms"]) if np.any(ecart[:, j] > 0)}
    rapport.update({"mesurable": True, "images": int(len(ecart)), "global_deg": _stats_deg(ecart),
                    "os_touches": len(par_os), "par_os": par_os, "racine_deplacement_sur_taille": _stats(dep)})
    return rapport


def main(arguments: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Fidélité d'un mouvement livré (GLB) à son mouvement source (BVH).")
    ap.add_argument("bvh")
    ap.add_argument("glb")
    ap.add_argument("--animation", type=int, default=0)
    ap.add_argument("--appariement", help="fichier JSON {nom source: nom cible}")
    ap.add_argument("--comparer-lois", action="store_true")
    ap.add_argument("--sortie")
    ap.add_argument("--contre-bvh", action="store_true",
                    help="le second fichier est un BVH retouché du même squelette (écart d'une retouche)")
    a = ap.parse_args(arguments)
    if a.contre_bvh:
        r = comparer_bvh(a.bvh, a.glb)
        texte = json.dumps(r, ensure_ascii=False, indent=1)
        if a.sortie:
            Path(a.sortie).parent.mkdir(parents=True, exist_ok=True)
            Path(a.sortie).write_text(texte, encoding="utf-8")
        print(texte)
        return 0 if r.get("mesurable") else 2
    app = json.loads(Path(a.appariement).read_text(encoding="utf-8")) if a.appariement else None
    r = mesurer_fidelite(a.bvh, a.glb, a.animation, app, comparer_lois=a.comparer_lois)
    texte = json.dumps(r, ensure_ascii=False, indent=1)
    if a.sortie:
        Path(a.sortie).parent.mkdir(parents=True, exist_ok=True)
        Path(a.sortie).write_text(texte, encoding="utf-8")
    print(texte)
    return 0 if r.get("mesurable") else 2


if __name__ == "__main__":
    raise SystemExit(main())
