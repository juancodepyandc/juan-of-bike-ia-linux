"""Graphe d'assemblage : des pièces (nœuds) reliées par des liaisons typées (arêtes).

Ce module fait le travail d'un ingénieur avant le premier perçage :
  1. il normalise les exigences (pièces, matières, procédés, positions, liaisons) ;
  2. il développe les motifs (quatre bras disposés en croix, n pieds alignés) et décompose une
     pièce que le procédé ne sait pas faire d'un bloc (un bac en bois devient cinq panneaux
     assemblés, avec les liaisons d'angle qui conviennent) ;
  3. il place chaque pièce par contact (« dessus », « derrière », « centré sur », « en rayon »),
     comme les contraintes d'un logiciel de CAO, sans coordonnées dictées par la demande ;
  4. il mesure sur les solides les interfaces réelles entre deux pièces (faces en contact ou face à
     face avec un écart), là où les liaisons pourront poser leurs usinages ;
  5. il prépare les MÉCANISMES : une pièce peut en traverser une autre (« traverse » : vis dans un
     écrou, axe dans un palier, tige dans un guide), le moteur perce l'alésage à l'ajustement qui
     convient (ISO 286, ou jeu du procédé s'il est plus large) ; les liaisons de mouvement
     (glissière, pivot, hélicoïdale) sont résolues ensemble comme une chaîne cinématique, leurs
     courses et butées sont mesurées en faisant réellement bouger les solides.

Repère de conception : millimètres, Z vers le haut, X vers la droite vue de face, la face avant
regarde −Y. L'export glTF le convertit (+Y haut, face avant +Z, droite +X : convention du moteur
articulé `python-services/articulated_motion.py`).

Aucune règle ne dépend d'un sujet : seulement de la géométrie, des matières et des procédés.
"""
from __future__ import annotations

import copy
import math
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from application import engineering_standards as normes

SCHEMA_GRAPHE = "aurora.graphe-assemblage.v1"
FORMES = ("bloc", "cylindre", "tube", "bac", "equerre")
SYNONYMES_FORMES = {"plaque": "bloc", "panneau": "bloc", "barre": "bloc", "bras": "bloc", "planche": "bloc",
                    "disque": "cylindre", "axe": "cylindre", "rond": "cylindre", "boitier": "bac", "caisse": "bac",
                    "boite": "bac", "contenant": "bac", "cornière": "equerre", "corniere": "equerre"}
# Liaisons de mouvement : un degré de liberté chacune (translation, rotation, ou les deux liées par le pas).
TYPES_MOUVEMENT = ("glissiere", "pivot", "helicoidale")
# Liaisons qui ne solidarisent pas deux pièces (elles bougent l'une par rapport à l'autre, ou se défont à la main) :
# une pièce suit celle à laquelle une liaison RIGIDE la fixe, pas celle qu'elle verrouille ou autour de laquelle elle
# tourne.
LIAISONS_NON_RIGIDES = TYPES_MOUVEMENT + ("charniere", "aimant", "clip", "loquet")
TYPES_LIAISON = ("vis", "boulon_ecrou", "emmanchement", "clip", "charniere", "colle", "soudure", "queue_aronde",
                 "aimant", "sangle", "loquet") + TYPES_MOUVEMENT
# Fermetures à loquet visibles, posées en façade sur le joint (moraillon, grenouillère, loquet à crochet).
VARIANTES_LOQUET = {"moraillon": "moraillon", "porte_cadenas": "moraillon", "grenouillere": "grenouillere",
                    "attache_rapide": "grenouillere", "sauterelle": "grenouillere", "crochet": "crochet",
                    "loquet_a_crochet": "crochet", "crochet_de_fermeture": "crochet"}
# Types qui disent qu'une pièce repose sur une autre sans aucune fixation (pose par gravité)
APPUIS_SANS_FIXATION = frozenset({"appui", "appui_simple", "simple_appui", "pose", "posee", "pose_libre", "repos",
                                  "gravite", "par_gravite", "contact", "contact_simple", "aucune", "sans_fixation"})

SYNONYMES_LIAISON = {"visse": "vis", "vissage": "vis", "boulon": "boulon_ecrou", "boulonnage": "boulon_ecrou",
                     "tourillon": "emmanchement", "goupille": "emmanchement", "chevillage": "emmanchement",
                     "ajustement_serre": "emmanchement", "clips": "clip", "clipsage": "clip", "encliquetage": "clip",
                     "loquet_clip": "clip", "charnière": "charniere", "collage": "colle",
                     # fermetures : un loquet, un fermoir, un verrou, un moraillon, une grenouillère ou un crochet
                     # sont des fermetures VISIBLES posées en façade ; une agrafe se clipse ; seule une fermeture
                     # dite invisible, cachée ou magnétique devient des aimants
                     "loquet": "loquet", "fermoir": "loquet", "verrou": "loquet", "loqueteau": "loquet",
                     "fermeture": "loquet", "fermeture_a_loquet": "loquet", "targette": "loquet",
                     "agrafe": "clip", "fermeture_magnetique": "aimant", "aimante": "aimant",
                     "fermeture_invisible": "aimant", "fermeture_cachee": "aimant", "loquet_invisible": "aimant",
                     "loquet_cache": "aimant", "loquet_magnetique": "aimant",
                     **{v: "loquet" for v in VARIANTES_LOQUET},
                     "charnieres": "charniere", "gond": "charniere", "paumelle": "charniere", "penture": "charniere",
                     "adhesif": "colle", "queue_d_aronde": "queue_aronde", "queue d'aronde": "queue_aronde",
                     "magnetique": "aimant", "aimants": "aimant",
                     "sangles": "sangle", "velcro": "sangle", "scratch": "sangle", "auto_agrippant": "sangle",
                     "sangle_velcro": "sangle", "strap": "sangle",
                     "glissement": "glissiere", "coulisse": "glissiere", "coulissement": "glissiere",
                     "coulissante": "glissiere", "prismatique": "glissiere", "glissiere_lineaire": "glissiere",
                     "rotation": "pivot", "pivotante": "pivot", "rotoide": "pivot", "palier": "pivot",
                     "helicoidal": "helicoidale", "vis_ecrou": "helicoidale", "vis_mere": "helicoidale",
                     "taraudage": "helicoidale", "filetage": "helicoidale", "visserie_de_manoeuvre": "helicoidale"}
COTES = {"dessus": np.array([0.0, 0.0, 1.0]), "dessous": np.array([0.0, 0.0, -1.0]),
         "avant": np.array([0.0, -1.0, 0.0]), "arriere": np.array([0.0, 1.0, 0.0]),
         "gauche": np.array([-1.0, 0.0, 0.0]), "droite": np.array([1.0, 0.0, 0.0])}
SYNONYMES_COTES = {"devant": "avant", "derriere": "arriere", "derrière": "arriere", "haut": "dessus", "bas": "dessous",
                   "sur": "dessus", "sous": "dessous", "face": "avant", "dos": "arriere", "interieur": "dedans",
                   "dans": "dedans", "dedans": "dedans", "autour": "dessus",
                   "traverse": "traverse", "traversant": "traverse", "traversante": "traverse", "travers": "traverse",
                   "a_travers": "traverse", "au_travers": "traverse", "traversee": "traverse", "passe_dans": "traverse"}
# Positions qui ne sont pas un contact sur une face : « dedans » un bac, « traverse » une pièce pleine le long d'un axe.
POSITIONS_SPECIALES = ("dedans", "traverse")
# Côtés qui disent « rayonne autour du centre » (bras d'un châssis, rayons d'une roue)
COTES_RAYONNANTS = ("radial", "radiale", "rayonnant", "rayonnante", "en_etoile", "etoile")
OPPOSE = {"dessus": "dessous", "dessous": "dessus", "avant": "arriere", "arriere": "avant", "gauche": "droite",
          "droite": "gauche"}
MAX_PIECES = 400
TOL = 1e-4


def _decalage_depuis_le_coin(p, ref, c, dv, cote, voulu, decal_motif, angle_motif, decisions) -> np.ndarray:
    """Pièce posée « dedans » un bac avec un décalage plan positif : lu depuis le centre du bac, il la fait sortir de
    la cavité ; lu depuis le coin (x min, y min) de la boîte du bac, elle y tient entière. C'est alors la position du
    coin de la pièce, l'écriture « coordonnées depuis l'angle » des plans (lectures réelles du 06/12 : carte de
    80 × 50 à « [10, 10] » dans un bac de 100 × 70, centrée une fois lue depuis le coin, dans la paroi sinon).
    Ni motif, ni alignement plan écrit, ni bac tourné : rien n'est réinterprété hors de ce cas."""
    if cote != "dedans" or decal_motif or angle_motif is not None or voulu.get("x") or voulu.get("y"):
        return dv
    if abs(float(ref.orientation_deg) % 360.0) > 1e-6 or abs(float(p.orientation_deg) % 360.0) > 1e-6:
        return dv
    if dv[0] < 0 or dv[1] < 0 or dv[0] + dv[1] <= 0:
        return dv
    bb = _englobante(ref)
    paroi = float(ref.paroi or 0.0)
    cav0, cav1 = bb[0][:2] + paroi, bb[1][:2] - paroi
    demi = np.array([demi_etendue(p, np.eye(3)[i]) for i in range(2)])
    centre_lu = np.asarray(c, dtype=float)[:2] + dv[:2]
    if np.all(centre_lu - demi >= cav0 - 1e-6) and np.all(centre_lu + demi <= cav1 + 1e-6):
        return dv                                         # lu depuis le centre, il tient : rien à réinterpréter
    coin = bb[0][:2] + dv[:2] + demi
    if not (np.all(coin - demi >= cav0 - 1e-6) and np.all(coin + demi <= cav1 + 1e-6)):
        return dv                                         # aucune des deux lectures ne tient : l'écart reste au modèle
    nouveau = dv.copy()
    nouveau[:2] = coin - np.asarray(c, dtype=float)[:2]
    decisions.append({"sujet": p.id, "decision": f"décalage {[float(x) for x in dv[:2]]} lu depuis le coin de {ref.id} : "
                      f"centre en ({coin[0]:.1f}, {coin[1]:.1f})", "hypothese": True,
                      "raison": f"lu depuis le centre de {ref.id}, {p.id} sortirait de sa cavité ; lu depuis son coin, "
                                "elle y tient entière"})
    return nouveau


class ErreurConception(ValueError):
    """Exigence inexploitable ou conception impossible : le message dit pourquoi, en français.

    `remede` (facultatif) : la seule réparation possible quand elle ne fait qu'agrandir des cotes d'une pièce
    fabriquée pour respecter une règle de conception ({"piece", "cotes": {indice: valeur}, "raison"}). Le vérificateur
    l'applique comme hypothèse tracée si la demande ne fixe pas ces cotes (réparation déterministe)."""

    def __init__(self, message: str = "", remede: dict[str, Any] | None = None):
        super().__init__(message)
        self.remede = remede


def remede_chape(q: "Piece", o: np.ndarray, a: np.ndarray, r_b: float, lig: float) -> dict[str, Any] | None:
    """Paroi trop mince autour d'un alésage d'axe a passant par o : les cotes de q (pavé fabriqué, tourné d'un
    multiple de 90° autour de z) qui portent l'axe en leur milieu sont portées à 2 (r_b + lig), arrondi au 0,5 mm
    supérieur. Un axe excentré dans une direction trop mince n'a pas de remède unique (agrandir de quel côté ?)."""
    if q.forme != "bloc" or q.origine != "fabrique" or len(q.dims) < 3:
        return None
    ang = float(q.orientation_deg) % 90.0
    if min(ang, 90.0 - ang) > 1e-6:
        return None
    R = rotation_z(q.orientation_deg)[:3, :3]
    a_loc = R.T @ np.asarray(a, dtype=float)
    k = int(np.argmax(np.abs(a_loc)))
    if abs(float(a_loc[k])) < 0.9999:
        return None
    taille = q.taille_locale()
    d_loc = R.T @ (np.asarray(o, dtype=float) - np.asarray(q.centre, dtype=float))
    besoin = 2.0 * (r_b + lig)
    cotes: dict[int, float] = {}
    for i in range(3):
        if i == k:
            continue
        mur = float(taille[i]) / 2.0 - abs(float(d_loc[i])) - r_b
        if mur + 1e-6 >= lig:
            continue
        if abs(float(d_loc[i])) > 0.5:
            return None
        cotes[i] = math.ceil((besoin + 0.2) * 2.0) / 2.0
    if not cotes:
        return None
    return {"piece": q.base_id or q.id, "cotes": cotes,
            "raison": f"paroi de {lig:.1f} mm exigée autour de l'alésage Ø{2 * r_b:.2f} mm (ligament minimal du procédé)"}


# --------------------------------------------------------------------------- géométrie de base

def manifold():
    import manifold3d
    return manifold3d


def segments(rayon: float) -> int:
    return int(min(96, max(24, round(2 * math.pi * rayon / 0.6))))


def boite(taille, centre=(0.0, 0.0, 0.0)):
    m3 = manifold()
    taille = [float(x) for x in taille]
    return m3.Manifold.cube(taille, True).translate(tuple(float(c) for c in centre))


def cylindre(rayon: float, hauteur: float, axe, centre, nseg: int | None = None):
    """Cylindre d'axe quelconque, centré sur `centre`."""
    m3 = manifold()
    c = m3.Manifold.cylinder(float(hauteur), float(rayon), float(rayon), nseg or segments(rayon), True)
    return c.transform(matrice_vers_3x4(alignement_z_vers(axe, centre)))


def cone(r_bas: float, r_haut: float, hauteur: float, axe, base, nseg: int | None = None):
    """Tronc de cône dont la base (rayon r_bas) est sur `base`, s'élevant selon `axe`."""
    m3 = manifold()
    c = m3.Manifold.cylinder(float(hauteur), float(r_bas), float(r_haut), nseg or segments(max(r_bas, r_haut)), False)
    return c.transform(matrice_vers_3x4(alignement_z_vers(axe, base)))


def prisme_hexagonal(sur_plats: float, hauteur: float, axe, centre, rotation_deg: float = 0.0):
    m3 = manifold()
    r = sur_plats / math.sqrt(3.0)
    pts = [(r * math.cos(math.radians(60 * k + rotation_deg)), r * math.sin(math.radians(60 * k + rotation_deg)))
           for k in range(6)]
    p = m3.Manifold.extrude(m3.CrossSection([pts]), float(hauteur)).translate((0.0, 0.0, -hauteur / 2.0))
    return p.transform(matrice_vers_3x4(alignement_z_vers(axe, centre)))


def extrusion_profil(points_2d, longueur: float, repere: np.ndarray):
    """Profil 2D (x, y) extrudé sur z ∈ [0, longueur], puis posé par la matrice 4×4 `repere`."""
    m3 = manifold()
    pts = [(float(x), float(y)) for x, y in points_2d]
    if _aire_signee(pts) < 0:
        pts = pts[::-1]
    p = m3.Manifold.extrude(m3.CrossSection([pts]), float(longueur))
    return p.transform(matrice_vers_3x4(repere))


def _aire_signee(pts) -> float:
    return 0.5 * sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                     for i in range(len(pts)))


def matrice_vers_3x4(M: np.ndarray):
    return [[float(M[i, j]) for j in range(4)] for i in range(3)]


def alignement_z_vers(axe, origine) -> np.ndarray:
    """Matrice 4×4 qui envoie +Z sur `axe` et l'origine sur `origine`."""
    a = np.asarray(axe, dtype=float)
    a = a / np.linalg.norm(a)
    z = np.array([0.0, 0.0, 1.0])
    M = np.eye(4)
    c = float(np.dot(z, a))
    if c > 1 - 1e-12:
        R = np.eye(3)
    elif c < -1 + 1e-12:
        R = np.diag([1.0, -1.0, -1.0])
    else:
        v = np.cross(z, a)
        s = np.linalg.norm(v)
        K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
        R = np.eye(3) + K + K @ K * ((1 - c) / (s * s))
    M[:3, :3] = R
    M[:3, 3] = np.asarray(origine, dtype=float)
    return M


def rotation_z(angle_deg: float) -> np.ndarray:
    a = math.radians(angle_deg)
    M = np.eye(4)
    M[:2, :2] = [[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]
    return M


def translation(v) -> np.ndarray:
    M = np.eye(4)
    M[:3, 3] = np.asarray(v, dtype=float)
    return M


def rotation_axe(axe, angle_rad: float, pivot) -> np.ndarray:
    a = np.asarray(axe, dtype=float)
    a = a / np.linalg.norm(a)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    R = np.eye(3) + math.sin(angle_rad) * K + (1 - math.cos(angle_rad)) * K @ K
    M = np.eye(4)
    M[:3, :3] = R
    p = np.asarray(pivot, dtype=float)
    M[:3, 3] = p - R @ p
    return M


def vers_trimesh(solide):
    import trimesh
    m = solide.to_mesh64()
    sommets = np.asarray(m.vert_properties, dtype=np.float64)[:, :3]
    faces = np.asarray(m.tri_verts, dtype=np.int64)
    return trimesh.Trimesh(vertices=sommets, faces=faces, process=True)


def volume(solide) -> float:
    return float(solide.volume()) if not solide.is_empty() else 0.0


def boite_englobante(solide) -> np.ndarray:
    b = solide.bounding_box()
    return np.array([b[:3], b[3:]], dtype=float)


def union(solides):
    m3 = manifold()
    solides = [s for s in solides if s is not None and not s.is_empty()]
    if not solides:
        return m3.Manifold()
    if len(solides) == 1:
        return solides[0]
    return m3.Manifold.batch_boolean(solides, m3.OpType.Add)


# --------------------------------------------------------------------------- pièces

@dataclass
class Piece:
    id: str
    nom: str
    forme: str
    dims: list[float]
    matiere: str
    procede: str
    origine: str = "fabrique"            # fabrique | achete | standard (quincaillerie normalisée) | procede
    fonction: str = ""
    reference: str = ""
    paroi: float | None = None
    fond: float | None = None
    ouverture: str = "dessus"
    axe: str = "z"
    position: dict[str, Any] | None = None
    motif: dict[str, Any] | None = None
    trous_existants: dict[str, Any] | None = None
    base_id: str | None = None           # pièce d'origine d'une instance de motif ou d'un panneau
    instance: int | None = None
    orientation_deg: float = 0.0         # rotation autour de Z (repère de conception)
    centre: np.ndarray = field(default_factory=lambda: np.zeros(3))
    solide: Any = None                   # solide de base, repère monde
    ajouts: list[Any] = field(default_factory=list)
    retraits: list[Any] = field(default_factory=list)
    final: Any = None
    article: dict[str, Any] | None = None    # quincaillerie : norme, d, longueur, désignation…
    hote: str | None = None              # pièce qui porte la quincaillerie (prémontage, vue éclatée)
    approche: np.ndarray | None = None   # direction d'où la pièce arrive (quincaillerie)
    liaison: str | None = None           # liaison qui a créé la quincaillerie
    teinte: float = 1.0
    traversees: dict[str, dict[str, Any]] = field(default_factory=dict)   # pièce traversée ou traversante → alésage
    parametres: dict[str, Any] = field(default_factory=dict)   # composant acheté : pas_mm, nombre_pales…
    categorie: str | None = None         # composant acheté : type du commerce (rendu détaillé, engineering_composants)
    arrondi: bool = True                 # arêtes verticales adoucies selon le procédé (pas les panneaux d'un bac)
    pose_defaite: Any = None             # solide d'un organe pivotant (loquet) en position défaite, pour le balayage
    defaite: dict[str, Any] | None = None  # son mouvement pour l'animer : axe, point de l'axe (mm), angle (degrés)
    usinages: Any = None                 # union des retraits de la pièce (pour usiner aussi son modèle de rendu)

    @property
    def est_quincaillerie(self) -> bool:
        return self.origine in ("standard", "procede")

    def taille_locale(self) -> np.ndarray:
        if self.forme in ("bloc", "bac"):
            return np.asarray(self.dims[:3], dtype=float)
        if self.forme == "equerre":
            longueur, aile_a, aile_b, _ = self.dims
            return np.array([longueur, aile_a, aile_b], dtype=float)
        d, h = (self.dims[0], self.dims[-1])
        axe = "xyz".index(self.axe)
        taille = np.array([d, d, d], dtype=float)
        taille[axe] = h
        return taille

    def repere(self) -> np.ndarray:
        return translation(self.centre) @ rotation_z(self.orientation_deg)


# Rayon des arêtes verticales d'une pièce fabriquée, selon ce que le procédé laisse naturellement (ou exige) :
# fraise de rayon 1 mm en usinage, découpe laser/jet d'eau et impression FDM qui n'ont pas d'angle vif net, chant
# poncé en menuiserie. Plafonné à 15 % du plus petit côté pour ne pas changer la forme. Seulement pour une pièce
# posée à plat (épaisseur selon Z) : ce sont alors les coins de son contour.
RAYON_ARETE_PROCEDE = {"impression_fdm": 2.0, "impression_resine": 1.0, "impression_sls": 1.5, "usinage": 1.0,
                       "decoupe_plaque": 2.0, "tolerie": 1.0, "bois": 0.8, "moulage": 1.5}


def rayon_d_arete(p: Piece) -> float:
    if p.origine != "fabrique" or not p.arrondi or p.forme != "bloc":
        return 0.0
    t = p.taille_locale()
    if float(t[2]) > float(min(t[0], t[1])):
        # pièce posée sur chant (âme, cloison) : ses arêtes verticales traversent l'épaisseur, on ne les adoucit pas
        return 0.0
    r = min(RAYON_ARETE_PROCEDE.get(p.procede, 0.0), 0.15 * float(min(t[0], t[1])))
    return r if r >= 0.3 else 0.0


def solide_de_forme(p: Piece):
    """Solide de base dans le repère local (centré sur sa boîte englobante), puis posé."""
    t = p.taille_locale()
    rayon = rayon_d_arete(p) if p.forme == "bloc" else 0.0
    if p.forme == "bloc" and rayon > 0.0:
        m3 = manifold()
        sec = m3.CrossSection.square([float(t[0] - 2 * rayon), float(t[1] - 2 * rayon)], True).offset(
            float(rayon), m3.JoinType.Round, 2.0, segments(rayon))
        local = m3.Manifold.extrude(sec, float(t[2])).translate((0.0, 0.0, -float(t[2]) / 2.0))
    elif p.forme == "bloc":
        local = boite(t)
    elif p.forme == "cylindre":
        local = cylindre(p.dims[0] / 2.0, p.dims[-1], np.eye(3)["xyz".index(p.axe)], (0, 0, 0))
    elif p.forme == "tube":
        d_ext, d_int, h = p.dims
        axe = np.eye(3)["xyz".index(p.axe)]
        local = cylindre(d_ext / 2.0, h, axe, (0, 0, 0)) - cylindre(d_int / 2.0, h + 2.0, axe, (0, 0, 0))
    elif p.forme == "bac":
        paroi = float(p.paroi)
        fond = float(p.fond if p.fond is not None else paroi)
        ouvert = COTES[p.ouverture]
        k = int(np.argmax(np.abs(ouvert)))
        interieur = t - 2 * paroi
        interieur[k] = t[k] - fond + 2.0
        decal = np.zeros(3)
        decal[k] = np.sign(ouvert[k]) * (fond / 2.0 + 1.0)
        local = boite(t) - boite(interieur, decal)
    elif p.forme == "equerre":
        longueur, aile_a, aile_b, ep = p.dims
        # aile horizontale (Y) et aile verticale (Z), extrudées le long de X, coin en (y_min, z_min)
        h1 = boite([longueur, aile_a, ep], (0, 0, -aile_b / 2.0 + ep / 2.0))
        h2 = boite([longueur, ep, aile_b], (0, -aile_a / 2.0 + ep / 2.0, 0))
        local = h1 + h2
    else:
        raise ErreurConception(f"forme inconnue : {p.forme}")
    return local.transform(matrice_vers_3x4(p.repere()))


# --------------------------------------------------------------------------- normalisation

def _slug(texte: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(texte)).encode("ascii", "ignore").decode()
    t = re.sub(r"[^a-zA-Z0-9]+", "_", t).strip("_").lower()
    return t[:48] or "piece"


def _nombre(valeur, bas: float, haut: float, defaut: float | None = None, nom: str = "valeur") -> float:
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)) or not math.isfinite(valeur):
        if defaut is None:
            raise ErreurConception(f"{nom} : nombre requis")
        return float(defaut)
    if not bas <= valeur <= haut:
        raise ErreurConception(f"{nom} = {valeur} hors de l'intervalle [{bas}, {haut}]")
    return float(valeur)


def normaliser_cote(cote: Any) -> str | None:
    if not isinstance(cote, str):
        return None
    c = _slug(cote)
    c = SYNONYMES_COTES.get(c, c)
    return c if c in COTES or c in POSITIONS_SPECIALES else None


def message_dedans(pid: str, ref: str, forme: str) -> str:
    """Refus de « dedans » sur une pièce pleine, avec l'écriture qui convient (le modèle la répétait faute de mieux)."""
    return (f"{pid} : « dedans » exige une référence creuse (bac) ; {ref} est une pièce pleine ({forme}). Si {pid} passe "
            f"À TRAVERS {ref} (vis dans un écrou ou un taraudage, axe dans un palier, tige dans un guide), écris "
            f"\"position\": {{\"par_rapport_a\": \"{ref}\", \"cote\": \"traverse\", \"axe\": \"x|y|z\", \"sortie\": "
            f"\"<côté par où elle dépasse>\", \"depassement_mm\": <longueur qui dépasse>}} et une liaison entre {pid} et "
            f"{ref} : helicoidale (vis et écrou), pivot (elle y tourne), glissiere (elle y coulisse), emmanchement "
            f"(serrée) ou colle. Le moteur perce lui-même l'alésage au bon ajustement")


FIXATIONS_COMPTABLES = {"vis": "vis", "boulon": "boulon_ecrou", "boulons": "boulon_ecrou", "rivet": "rivet",
                        "rivets": "rivet", "cheville": "vis", "chevilles": "vis", "goujon": "vis", "goujons": "vis"}
_NOMBRES_FIXATIONS = {"deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "huit": 8, "dix": 10, "douze": 12}


def fixations_comptees(demande: str, exigences: dict[str, Any]) -> dict[str, int]:
    """Nombre de fixations écrit dans la demande (« fixé au mur par deux vis ») attribué à la seule liaison de ce type
    qui ne porte pas de nombre : {id brut de liaison (index) : n}. Les vis sont réalisées par une liaison, pas par une
    pièce : leur nombre se porte sur la liaison. Run réel du 06/12 (support mural) : « deux vis » refusé au premier
    tour faute de pièce en deux exemplaires."""
    if not demande:
        return {}
    t = unicodedata.normalize("NFKD", demande.lower()).encode("ascii", "ignore").decode()
    voulus: dict[str, int] = {}
    for m in re.finditer(r"\b(\d{1,2}|" + "|".join(_NOMBRES_FIXATIONS) + r")\s+(" + "|".join(FIXATIONS_COMPTABLES)
                         + r")\b", t):
        n = int(m.group(1)) if m.group(1).isdigit() else _NOMBRES_FIXATIONS[m.group(1)]
        if 2 <= n <= 64:
            voulus[FIXATIONS_COMPTABLES[m.group(2)]] = n
    attribues: dict[str, int] = {}
    liaisons = _liaisons_declarees(exigences)
    for type_, n in voulus.items():
        candidates = [k for k, l in enumerate(liaisons) if isinstance(l, dict)
                      and SYNONYMES_LIAISON.get(_slug(str(l.get("type") or "")), _slug(str(l.get("type") or ""))) == type_
                      and not isinstance(l.get("nombre"), (int, float))]
        if len(candidates) == 1:
            attribues[str(candidates[0])] = n
    return attribues


def _liaisons_declarees(exigences: dict[str, Any]) -> list[Any]:
    """Liaisons de la lecture, qu'elles soient écrites à part (« liaisons » : [{"entre": [a, b]…}]) ou dans chaque pièce
    (« pieces » : [{"nom": a, "liaisons": [{"avec": b, "type"…}]}]). Une liaison déclarée des deux côtés (a avec b et
    b avec a, même type) n'est comptée qu'une fois : la première déclaration fait foi, la justification de l'autre
    s'ajoute. Run réel du 06/12 (étagère, pince) : toutes les liaisons étaient dans les pièces et la lecture était
    refusée quatre fois de suite pour « aucune liaison »."""
    brutes: list[Any] = list(exigences.get("liaisons") or []) if isinstance(exigences.get("liaisons"), list) else []
    vues: dict[tuple, dict] = {}
    for b in brutes:
        if isinstance(b, dict) and isinstance(b.get("entre"), list) and len(b["entre"]) == 2:
            vues[(frozenset(_slug(str(x)) for x in b["entre"]), _slug(str(b.get("type") or "")))] = b
    for piece in exigences.get("pieces") or []:
        if not isinstance(piece, dict) or not isinstance(piece.get("liaisons"), list):
            continue
        nom = piece.get("id") or piece.get("nom")
        for l in piece["liaisons"]:
            if not isinstance(l, dict):
                continue
            autre = l.get("avec") or l.get("piece") or l.get("vers")
            if not nom or not autre or l.get("entre"):
                brutes.append(l)
                continue
            cle = (frozenset((_slug(str(nom)), _slug(str(autre)))), _slug(str(l.get("type") or "")))
            if cle in vues:
                deja = vues[cle]
                if l.get("justification") and l.get("justification") != deja.get("justification"):
                    deja["justification"] = f"{deja.get('justification') or ''} {l['justification']}".strip()
                continue
            ajout = {k: v for k, v in l.items() if k not in ("avec", "piece", "vers")}
            ajout["entre"] = [nom, autre]
            vues[cle] = ajout
            brutes.append(ajout)
    return brutes


def _decalage_plan(dec: Any) -> tuple[float, float] | None:
    """Composantes x, y d'un décalage écrit en liste [x, y(, z)] ou en objet {"x":…, "y":…}."""
    if isinstance(dec, dict):
        dec = [dec.get("x", 0.0), dec.get("y", 0.0)]
    if isinstance(dec, list) and len(dec) >= 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                         for v in dec[:2]):
        return float(dec[0]), float(dec[1])
    return None


def _images_symetriques(plan: tuple[float, float]) -> list[tuple[float, float]]:
    """Images distinctes d'un point par les symétries des plans médians x = 0 et y = 0 (1, 2 ou 4 points)."""
    x, y = plan
    images: list[tuple[float, float]] = []
    for sx, sy in ((1, 1), (-1, 1), (-1, -1), (1, -1)):
        q = (sx * x, sy * y)
        if all(math.dist(q, r) > 1e-9 for r in images):
            images.append(q)
    return images


def _voisins_declares(exigences: dict[str, Any], pid: str, resoudre) -> list[str]:
    """Pièces qu'une liaison déclarée relie à pid, dans l'ordre des déclarations."""
    voisins: list[str] = []
    for l in _liaisons_declarees(exigences):
        if not isinstance(l, dict):
            continue
        noms = l.get("entre") or l.get("pieces") or [v for k, v in sorted(l.items())
                                                     if re.fullmatch(r"pieces?_?[0-9a-z]", _slug(str(k))) and isinstance(v, str)]
        ids_l = [resoudre(n) for n in noms or [] if isinstance(n, str)]
        if pid in ids_l:
            voisins += [e for e in ids_l if e and e != pid and e not in voisins]
    return voisins


def _types_entre(exigences: dict[str, Any], a: str, b: str, resoudre) -> set[str]:
    """Types (normalisés) des liaisons déclarées entre a et b."""
    types: set[str] = set()
    for l in _liaisons_declarees(exigences):
        if not isinstance(l, dict):
            continue
        noms = l.get("entre") or l.get("pieces") or [v for k, v in sorted(l.items())
                                                     if re.fullmatch(r"pieces?_?[0-9a-z]", _slug(str(k))) and isinstance(v, str)]
        ids_l = {resoudre(n) for n in noms or [] if isinstance(n, str)}
        if {a, b} <= ids_l:
            t = _slug(str(l.get("type") or ""))
            types.add(SYNONYMES_LIAISON.get(t, t))
    return types


def _fixee_a(exigences: dict[str, Any], a: str, b: str, resoudre) -> bool:
    """a et b sont solidarisées par une liaison déclarée rigide (vis, colle, soudure…) : elles se touchent."""
    return any(t and t not in LIAISONS_NON_RIGIDES for t in _types_entre(exigences, a, b, resoudre))


def normaliser(exigences: dict[str, Any]) -> dict[str, Any]:
    """Contrôle et complète les exigences ; lève ErreurConception avec la liste des écarts."""
    if not isinstance(exigences, dict):
        raise ErreurConception("exigences : objet requis")
    ecarts: list[str] = []
    procede_general = normes.resoudre_procede(exigences.get("procede"))
    matiere_generale = normes.resoudre_matiere(exigences.get("matiere"))
    pieces_brutes = exigences.get("pieces")
    if not isinstance(pieces_brutes, list) or not pieces_brutes:
        raise ErreurConception("aucune pièce décrite")
    if len(pieces_brutes) > 64:
        raise ErreurConception("plus de 64 pièces décrites : décomposer en sous-ensembles")
    pieces: list[dict[str, Any]] = []
    ids: set[str] = set()
    alias: dict[str, str] = {}
    hypotheses_moteur: list[str] = []
    for i, brut in enumerate(pieces_brutes):
        if not isinstance(brut, dict):
            ecarts.append(f"pièce {i + 1} : objet requis")
            continue
        pid = _slug(brut.get("id") or brut.get("nom") or f"piece_{i + 1}")
        base = pid
        k = 2
        while pid in ids:
            pid = f"{base}_{k}"
            k += 1
        ids.add(pid)
        for cle in (brut.get("id"), brut.get("nom")):
            if isinstance(cle, str) and cle.strip():
                alias.setdefault(_slug(cle), pid)
        forme = _slug(brut.get("forme") or "bloc")
        forme = SYNONYMES_FORMES.get(forme, forme)
        if forme == "bac" and _slug(str(brut.get("origine", ""))) in ("achete", "achat", "commerce", "purchased", "acheter"):
            # un composant du commerce se décrit par son enveloppe : il n'est jamais une pièce creuse à concevoir
            forme = "bloc"
            hypotheses_moteur.append(f"{pid} : composant acheté décrit en bac, retenu comme son enveloppe pleine")
        if forme not in FORMES:
            ecarts.append(f"{pid} : forme « {brut.get('forme')} » inconnue (formes : {', '.join(FORMES)})")
            continue
        dims = brut.get("dimensions_mm")
        attendu = {"bloc": 3, "bac": 3, "cylindre": 2, "tube": 3, "equerre": 4}[forme]
        if not isinstance(dims, list) or len(dims) != attendu or not all(
                isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and 0.3 <= x <= 5000 for x in dims):
            ecarts.append(f"{pid} : dimensions_mm doit contenir {attendu} nombres entre 0,3 et 5000 mm pour la forme {forme}")
            continue
        origine = brut.get("origine", "fabrique")
        origine = "achete" if _slug(str(origine)) in ("achete", "achat", "commerce", "purchased", "acheter") else "fabrique"
        mat = normes.resoudre_matiere(brut.get("matiere"))
        if origine == "achete" and mat is None:
            mat = "composant"
        mat = mat or matiere_generale or "pla"
        proc = normes.resoudre_procede(brut.get("procede"))
        if origine == "achete":
            proc = "achat"
        proc = proc or (procede_general if procede_general and procede_general != "achat" else None) \
            or normes.PROCEDE_PAR_FAMILLE[normes.MATIERES[mat]["famille"]]
        piece = {"id": pid, "nom": str(brut.get("nom") or pid)[:80], "fonction": str(brut.get("fonction") or "")[:200],
                 "forme": forme, "dims": [float(x) for x in dims], "matiere": mat, "procede": proc, "origine": origine,
                 "reference": str(brut.get("reference") or "")[:120]}
        if forme == "tube" and not dims[1] < dims[0]:
            ecarts.append(f"{pid} : le diamètre intérieur d'un tube doit être inférieur à l'extérieur")
        if forme == "bac":
            paroi = brut.get("paroi_mm")
            if not isinstance(paroi, (int, float)) or isinstance(paroi, bool) or not 0.4 <= paroi <= min(dims) / 2.5:
                # non précisée (ou impossible) : règle d'ingénierie, consignée comme hypothèse
                valeur, regle = normes.paroi_par_defaut(dims, proc, mat)
                paroi = min(valeur, min(dims) / 2.5)
                hypotheses_moteur.append(f"{pid} : épaisseur de paroi non précisée, {paroi:g} mm retenus ({regle})")
            piece["paroi"] = round(float(paroi), 2)
            fond = brut.get("fond_mm")
            piece["fond"] = round(float(fond), 2) if isinstance(fond, (int, float)) and 0.4 <= fond < dims[2] / 2 else piece["paroi"]
            ouverture = normaliser_cote(brut.get("ouverture") or "dessus")
            piece["ouverture"] = ouverture if ouverture in COTES else "dessus"
            angles = brut.get("assemblage_angles")
            if isinstance(angles, str) and angles.strip():
                t = _slug(angles)
                piece["assemblage_angles"] = SYNONYMES_LIAISON.get(t, t)
        if forme in ("cylindre", "tube"):
            axe = str(brut.get("axe") or "z").lower()
            piece["axe"] = axe if axe in ("x", "y", "z") else "z"
            if not brut.get("axe"):
                piece["_axe_par_defaut"] = True
        if forme == "equerre" and not dims[3] < min(dims[1], dims[2]):
            ecarts.append(f"{pid} : l'épaisseur d'une équerre doit être inférieure à ses ailes")
        if brut.get("base") is True:
            piece["base"] = True
        if isinstance(brut.get("position"), dict):
            piece["position"] = dict(brut["position"])
        motif = brut.get("motif")
        if not isinstance(motif, dict):
            # clé de motif mal orthographiée par la lecture (« motif_repition ») : jamais un motif de trous de fixation
            motif = next((v for k, v in brut.items() if isinstance(v, dict) and _slug(str(k)).startswith("motif")
                          and not any(w in _slug(str(k)) for w in ("fix", "trou", "percage"))), None)
            if isinstance(motif, dict) and isinstance(motif.get("nombre"), (int, float)):
                hypotheses_moteur.append(f"{pid} : motif lu sous la clé « {next(k for k, v in brut.items() if v is motif)} »")
        quantite = brut.get("quantite", brut.get("nombre"))
        if isinstance(motif, dict) and isinstance(motif.get("nombre"), (int, float)) and motif["nombre"] >= 2:
            piece["motif"] = dict(motif)
        elif isinstance(quantite, int) and not isinstance(quantite, bool) and 2 <= quantite <= 64:
            # quantité sans disposition : en couronne autour de la référence (bras, pieds, plots), alignée sinon
            pos = brut.get("position") if isinstance(brut.get("position"), dict) else {}
            cote = normaliser_cote(pos.get("cote")) if pos else None
            plan = _decalage_plan(pos.get("decalage_mm")) if pos else None
            images = _images_symetriques(plan) if plan else []
            if len(images) == quantite and quantite > 1:
                # un décalage plan et autant d'exemplaires que ses images par les plans médians de la référence :
                # posés symétriquement (4 entretoises à ±x, ±y d'une carte). Run réel du 06/12 (boîtier) : les quatre
                # entretoises étaient superposées au même point.
                piece["motif"] = {"type": "symetrique", "nombre": quantite, "images": images}
                hypotheses_moteur.append(f"{pid} : {quantite} exemplaires posés symétriquement aux décalages "
                                         + ", ".join(f"({x:g}, {y:g})" for x, y in images))
        if piece.get("motif"):
            pass
        elif isinstance(quantite, int) and not isinstance(quantite, bool) and 2 <= quantite <= 64:
            pos = brut.get("position") if isinstance(brut.get("position"), dict) else {}
            cote = normaliser_cote(pos.get("cote")) if pos else None
            piece["motif"] = ({"type": "polaire", "nombre": quantite, "angle_depart_deg": 0.0}
                              if cote in ("dessus", "dessous", None) else
                              {"type": "lineaire", "nombre": quantite, "pas_mm": float(dims[0]) * 1.5, "direction": "x"})
            hypotheses_moteur.append(f"{pid} : {quantite} exemplaires sans disposition précisée, "
                                     + ("en couronne" if piece["motif"]["type"] == "polaire" else "alignés"))
        if origine == "achete":
            from application.engineering_composants import deduire_categorie, resoudre_categorie
            categorie = resoudre_categorie(brut.get("categorie"), forme) or deduire_categorie(
                forme, piece["nom"], piece["reference"], piece["fonction"])
            if categorie:
                piece["categorie"] = categorie
            par = brut.get("parametres")
            if isinstance(par, dict):
                piece["parametres"] = {str(k)[:30]: float(v) for k, v in par.items() if isinstance(v, (int, float))
                                       and not isinstance(v, bool) and math.isfinite(v) and v > 0}
        trous = brut.get("trous_existants")
        if origine == "achete" and isinstance(trous, dict) and (
                (isinstance(trous.get("entraxe_mm"), list) and len(trous["entraxe_mm"]) == 2 and all(
                    isinstance(x, (int, float)) and x > 0 for x in trous["entraxe_mm"]))
                or (isinstance(trous.get("diametre_cercle_mm"), (int, float)) and trous["diametre_cercle_mm"] > 0)):
            piece["trous_existants"] = dict(trous)
        elif origine == "fabrique" and isinstance(trous, dict) and trous.get("vis"):
            # trous d'une pièce fabriquée : aucune liaison de l'assemblage ne les sert (le moteur usine les siens), ils
            # fixent l'objet à un support non modélisé (« fixé au mur par deux vis ») — lus par la validation physique
            piece["fixation_exterieure"] = dict(trous)
        if origine == "achete" and piece.get("categorie") and "trous_existants" not in piece:
            from application.engineering_composants import motif_fixation_usuel
            usuel = motif_fixation_usuel(piece["categorie"], forme, piece["dims"])
            if usuel:
                piece["trous_existants"] = usuel[0]
                hypotheses_moteur.append(f"{pid} : trous de fixation non déclarés, {usuel[1]}")
        # masse réelle déclarée (objet porté, composant pesé) : prime sur volume × densité dans les calculs physiques
        for cle_m, facteur in (("masse_kg", 1000.0), ("masse_g", 1.0)):
            v = brut.get(cle_m)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0:
                piece["masse_g"] = float(v) * facteur
                break
        orient = brut.get("orientation_deg")
        if isinstance(orient, (int, float)) and math.isfinite(orient):
            piece.setdefault("position", {})["orientation_deg"] = float(orient)
        pieces.append(piece)
    if ecarts:
        raise ErreurConception(" ; ".join(ecarts))

    def resoudre(ref: Any) -> str | None:
        if not isinstance(ref, str) or not ref.strip():
            return None
        s = _slug(ref)
        if s in ids:
            return s
        return alias.get(s)

    racines = [p for p in pieces if p.get("base")] or [p for p in pieces if not p.get("position")]
    racine = racines[0] if racines else pieces[0]
    racine.pop("position", None)
    # décalages en nombre seul de signes opposés sur la même face d'une même référence (roues avant +100 et arrière
    # −100 sur le flanc gauche du châssis) : une disposition le long de la face, pas un écart qui s'en éloigne (un
    # écart négatif ferait pénétrer la pièce). Run réel du 06/12 (voiture RC).
    valeurs_face: dict[tuple, set[float]] = {}
    for p in pieces:
        pos = p.get("position") or {}
        d = pos.get("decalage_mm")
        if isinstance(d, (int, float)) and not isinstance(d, bool) and d:
            cle = (resoudre(pos.get("par_rapport_a") or pos.get("sur") or pos.get("reference") or pos.get("centre_sur")),
                   normaliser_cote(pos.get("cote") or "dessus"))
            valeurs_face.setdefault(cle, set()).add(float(d))
    faces_reparties = {k for k, vs in valeurs_face.items() if any(-v in vs for v in vs)}
    for p in pieces:
        pos = p.get("position")
        if p is racine:
            continue
        if not pos:
            pos = {"par_rapport_a": racine["id"], "cote": "dessus"}
            p["position"] = pos
        # variantes d'écriture d'une lecture libre : « sur », « reference » pour la pièce de référence
        ref = resoudre(pos.get("par_rapport_a") or pos.get("sur") or pos.get("reference"))
        if ref is None and resoudre(pos.get("centre_sur")) not in (None, p["id"]):
            # seule pièce nommée par la position : elle est aussi la référence du contact
            ref = resoudre(pos.get("centre_sur"))
            hypotheses_moteur.append(f"{p['id']} : posée contre {ref}, seule pièce que nomme sa position")
        if ref is None and not any(pos.get(k) for k in ("par_rapport_a", "sur", "reference")):
            # aucune référence écrite : la pièce à laquelle une liaison la relie, prise parmi celles décrites avant elle
            # (sinon la base) — elle est posée contre ce qui la tient. Runs réels du 06/12 : couvercle « dessus » et
            # mâchoire « droite » sans référence, refusés au premier tour alors que leur liaison la nommait.
            rang = {q["id"]: k for k, q in enumerate(pieces)}
            liees = [e for e in _voisins_declares(exigences, p["id"], resoudre) if rang.get(e, 1e9) < rang[p["id"]]]
            if liees:
                # parmi elles, celle qui la FIXE (colle, vis…) avant celle qu'elle verrouille ou autour de laquelle
                # elle tourne : la languette d'un loquet collée au couvercle suit le couvercle, pas le coffre
                # (run réel du 06/12, boîte : posée sur le coffre, à 10 mm du couvercle auquel elle est collée)
                fixantes = [e for e in liees if _fixee_a(exigences, p["id"], e, resoudre)] or liees
                ref = racine["id"] if racine["id"] in fixantes else fixantes[0]
                hypotheses_moteur.append(f"{p['id']} : position sans référence, posée contre {ref} à laquelle sa "
                                         "liaison la relie")
        if ref is None or ref == p["id"]:
            ecarts.append(f"{p['id']} : position « par_rapport_a » doit nommer une autre pièce")
            continue
        pos["par_rapport_a"] = ref
        if _slug(str(pos.get("cote") or "")) in COTES_RAYONNANTS:
            # « radial » : une pièce qui rayonne autour du centre de sa référence, posée sur sa face supérieure
            radial = dict(pos.get("radial") or {}) if isinstance(pos.get("radial"), dict) else {}
            for cle in ("rayon_extremite_mm", "recouvrement_mm"):
                if isinstance(pos.get(cle), (int, float)) and cle not in radial:
                    radial[cle] = float(pos[cle])
            pos["radial"], pos["cote"] = radial, "dessus"
            hypotheses_moteur.append(f"{p['id']} : côté « radial » lu comme une pièce qui rayonne sur le dessus de {ref}")
        cote = normaliser_cote(pos.get("cote") or "dessus")
        if cote is None:
            ecarts.append(f"{p['id']} : côté « {pos.get('cote')} » inconnu (dessus, dessous, avant, arriere, gauche, "
                          "droite, dedans pour l'intérieur d'un bac, traverse pour passer à travers une pièce pleine)")
            continue
        pos["cote"] = cote
        ref_d = next(q for q in pieces if q["id"] == ref)
        # décalage écrit autrement qu'en liste [x, y, z] (repère de la référence) : il était ignoré en silence
        dec = pos.get("decalage_mm")
        if isinstance(dec, dict):
            vals = [dec.get(k, 0.0) for k in ("x", "y", "z")]
            if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
                pos["decalage_mm"] = [float(v) for v in vals]
        dec = pos.get("decalage_mm")
        if cote in COTES and cote not in ("dessus", "dessous") and isinstance(dec, list) and len(dec) >= 2 \
                and ref_d.get("forme") in ("plaque", "bloc", "barre", "bac") and len(ref_d.get("dims") or []) >= 3 \
                and not float(ref_d.get("orientation_deg") or 0.0) % 360:
            # la composante le long de la normale du côté écrit vaut la demi-épaisseur de la référence : la lecture
            # recopie la coordonnée de la face (porte-moyeu « gauche, décalage [175, 100, 0] » sur un châssis de 350),
            # pas un écart de plus qui l'enfoncerait dans la référence. Run réel du 06/12 (voiture RC).
            i = int(np.argmax(np.abs(COTES[cote])))
            if i < len(dec) and isinstance(dec[i], (int, float)) and dec[i] \
                    and abs(abs(float(dec[i])) - float(ref_d["dims"][i]) / 2.0) <= 0.5:
                pos["decalage_mm"] = [0.0 if k == i else float(v) for k, v in enumerate(dec)]
                hypotheses_moteur.append(f"{p['id']} : décalage de {float(dec[i]):g} mm selon {'xyz'[i]} = la "
                                         f"demi-épaisseur de {ref} : c'est la face « {cote} » elle-même")
        elif isinstance(dec, (int, float)) and not isinstance(dec, bool) and cote in COTES and dec:
            cle_face = (resoudre(pos.get("par_rapport_a") or pos.get("sur") or pos.get("reference") or pos.get("centre_sur")),
                        cote)
            al = pos.get("alignement")
            if isinstance(al, dict) and "axe" in al:
                al = {str(al["axe"]).lower(): next((al[k] for k in ("valeur", "bord", "type", "sens", "cote") if k in al), None)}
            normale = next(a for a, v in zip("xyz", COTES[cote]) if v)
            bords = [(a, _slug(str(al.get(a)))) for a in ("x", "y", "z") if isinstance(al, dict) and a != normale
                     and _slug(str(al.get(a))) in ("min", "max")]
            tiers = [q for q in _voisins_declares(exigences, p["id"], resoudre) if q != ref
                     and _fixee_a(exigences, p["id"], q, resoudre) and _fixee_a(exigences, ref, q, resoudre)]
            if cle_face not in faces_reparties and _fixee_a(exigences, p["id"], ref, resoudre) and dec > 0 and not tiers:
                # (sans tiers fixé aux deux : deux montants vissés chacun aux tablettes restent écartés de la
                # longueur des tablettes, la liaison est portée par elles — étagère réelle du 06/12)
                # un écart le long de la normale décollerait la pièce de celle à laquelle elle est collée ou vissée :
                # le nombre est un retrait depuis le bord sur lequel elle est alignée (horizontal d'abord), sinon un
                # décalage le long de la face. Run réel du 06/12 (boîte) : languette collée au couvercle, « avant,
                # décalage 10, alignée x max », posée à 10 mm devant lui.
                bords.sort(key=lambda b: b[0] == "z")
                axe, sens = bords[0] if bords else (("y" if cote in ("gauche", "droite") else "x"), "min")
                vec = [0.0, 0.0, 0.0]
                vec["xyz".index(axe)] = float(dec) * (-1.0 if sens == "max" else 1.0)
                pos["decalage_mm"] = vec
                hypotheses_moteur.append(f"{p['id']} : fixée à {ref}, son décalage de {float(dec):g} mm est un retrait "
                                         f"depuis le bord {sens} selon {axe}, pas un écart qui la décolle")
            elif cle_face in faces_reparties:
                axe = "y" if cote in ("gauche", "droite") else "x"
                pos["decalage_mm"] = [float(dec), 0.0, 0.0] if axe == "x" else [0.0, float(dec), 0.0]
                hypotheses_moteur.append(f"{p['id']} : décalage de {float(dec):g} mm lu le long de la face « {cote} » "
                                         f"(selon {axe}), ses voisines y sont décalées en sens opposé")
            else:
                # un nombre seul : l'écart le long de la normale du côté écrit (« à droite, décalé de 400 mm »)
                pos["decalage_mm"] = [float(x) * float(dec) for x in COTES[cote]]
                hypotheses_moteur.append(f"{p['id']} : décalage de {float(dec):g} mm lu le long du côté « {cote} » de {ref}")
        if cote == "dedans" and ref_d["forme"] != "bac" and not pos.get("axe") and not pos.get("sortie"):
            # « dedans » une pièce pleine, la pièce étant aussi liée à une autre posée sur un flanc de la même
            # référence : elle est ENTRE les deux (tablette entre deux montants), contre la face tournée vers l'autre,
            # à la hauteur écrite. Run réel du 06/12 (étagère) : tablettes « dedans » le montant gauche, hauteurs 0,
            # 200, 400 mm, chacune vissée aux deux montants.
            for q in _voisins_declares(exigences, p["id"], resoudre):
                q_d = next((x for x in pieces if x["id"] == q), None)
                q_pos = (q_d or {}).get("position") or {}
                q_ref = resoudre(q_pos.get("par_rapport_a") or q_pos.get("sur") or q_pos.get("reference"))
                q_cote = normaliser_cote(q_pos.get("cote")) if q_pos.get("cote") else None
                if q_ref == ref and q_cote in ("gauche", "droite", "avant", "arriere"):
                    h = pos.pop("hauteur_mm", None)
                    pos["cote"] = cote = q_cote
                    if isinstance(h, (int, float)) and not isinstance(h, bool) and not pos.get("decalage_mm"):
                        pos["decalage_mm"] = [0.0, 0.0, float(h)]
                    hypotheses_moteur.append(f"{p['id']} : « dedans » {ref} et liée à {q}, posée sur son flanc "
                                             f"« {q_cote} » : entre {ref} et {q}" + (f", à {h:g} mm du bas"
                                                                                    if isinstance(h, (int, float)) else ""))
                    break
        trapu = p["forme"] in ("cylindre", "tube") and float(p["dims"][-1]) <= 1.5 * float(p["dims"][0])
        if cote == "dedans" and ref_d["forme"] != "bac" and (p["forme"] not in ("cylindre", "tube") or trapu) \
                and not pos.get("axe") and not pos.get("sortie") and not pos.get("depassement_mm"):
            # (un cylindre TRAPU — moteur, roulement, plot, h ≤ 1,5 D — ne traverse pas : il repose, comme un pavé ;
            # run réel du 06/12, drone : moteur « dedans » son support plein, refusé au premier tour)
            # une pièce pleine ne contient rien : un pavé posé « dans » une plaque y repose (le seul sens physique) ;
            # une tige garde le refus explicatif, elle peut vouloir traverser
            pos["cote"] = cote = "dessus"
            pos.pop("hauteur_mm", None)
            hypotheses_moteur.append(f"{p['id']} : « dedans » une pièce pleine ({ref}) lu comme posée dessus")
        if cote == "dedans" and ref_d["forme"] != "bac":
            ecarts.append(message_dedans(p["id"], ref, ref_d["forme"]))
            continue
        if cote == "traverse":
            ecart = _normaliser_traversee(p, pos)
            if ecart:
                ecarts.append(ecart)
                continue
        if pos.get("centre_sur") is not None:
            centre = resoudre(pos.get("centre_sur"))
            if centre is None:
                ecarts.append(f"{p['id']} : « centre_sur » nomme une pièce inconnue")
            else:
                pos["centre_sur"] = centre
    # Chaîne de liaison : une pièce posée sur la face d'une référence à laquelle aucune liaison ne la relie, mais liée
    # à une voisine posée sur la MÊME face de la même référence, se pose contre cette voisine, du même côté (la roue
    # contre son porte-moyeu, lui-même vissé au châssis). Run réel du 06/12 (voiture RC) : roue et porte-moyeu posés
    # tous deux sur le flanc du châssis, au même point, se croisaient.
    par_id_pos = {p["id"]: p for p in pieces}
    for p in pieces:
        pos = p.get("position") or {}
        R, C = pos.get("par_rapport_a"), pos.get("cote")
        if not R or C in (None, "dedans", "traverse"):
            continue
        voisins = _voisins_declares(exigences, p["id"], resoudre)
        if R in voisins:
            continue
        for q in voisins:
            qpos = (par_id_pos.get(q) or {}).get("position") or {}
            if (par_id_pos.get(q) or {}).get("motif") and not p.get("motif"):
                continue        # une pièce unique ne se pose pas contre le seul premier exemplaire d'une pièce répétée
            if qpos.get("par_rapport_a") == R and qpos.get("cote") == C and R in _voisins_declares(exigences, q, resoudre):
                pos["par_rapport_a"] = q
                if pos.get("centre_sur") == R:
                    pos.pop("centre_sur")
                dp, dq = pos.get("decalage_mm"), qpos.get("decalage_mm")
                if isinstance(dp, list) and isinstance(dq, list):
                    reste = [float(a) - float(b) for a, b in zip(dp + [0.0] * 3, dq + [0.0] * 3)][:3]
                    # l'écart le long de la normale était compté depuis R ; la voisine en occupe déjà son épaisseur
                    # (le montant droit « à 400 mm » du gauche, les tablettes de 400 mm entre eux : il les touche).
                    # Runs réels du 06/12 (étagère, deux passes) : montant posé 400 mm AU-DELÀ des tablettes.
                    q_d = par_id_pos.get(q) or {}
                    normale = COTES.get(C)
                    if normale is not None and q_d.get("forme") in ("plaque", "bloc", "barre") and len(q_d.get("dims") or []) >= 3:
                        i = int(np.argmax(np.abs(normale)))
                        sens = float(np.sign(normale[i]))
                        epaisseur = float(q_d["dims"][i])
                        if reste[i] * sens >= epaisseur - 0.5:
                            reste[i] -= sens * epaisseur
                            if abs(reste[i]) <= 0.5:
                                reste[i] = 0.0
                    pos["decalage_mm"] = reste if any(abs(x) > 1e-9 for x in reste) else None
                    if pos["decalage_mm"] is None:
                        pos.pop("decalage_mm")
                hypotheses_moteur.append(f"{p['id']} : liée à {q} et non à {R}, posée contre {q} sur sa face « {C} »")
                break
    # Une pièce de révolution posée contre un FLANC et qui y tourne (liaison pivot) a son axe selon la normale de ce
    # flanc : une roue contre son porte-moyeu tourne autour de l'axe qui le traverse, elle n'est pas couchée à plat.
    # Run réel du 06/12 (voiture RC) : roues d'axe z (par défaut) posées contre le flanc, tangentes sans face commune.
    tournantes = {e for l in _liaisons_declarees(exigences) if isinstance(l, dict)
                  and SYNONYMES_LIAISON.get(_slug(str(l.get("type") or "")), _slug(str(l.get("type") or ""))) == "pivot"
                  for e in [resoudre(n) for n in (l.get("entre") or l.get("pieces") or [v for k, v in sorted(l.items())
                            if re.fullmatch(r"pieces?_?[0-9a-z]", _slug(str(k))) and isinstance(v, str)]) if isinstance(n, str)]}
    for p in pieces:
        pos = p.get("position") or {}
        if p.pop("_axe_par_defaut", False) and p["id"] in tournantes and pos.get("cote") in ("gauche", "droite", "avant", "arriere") \
                and pos.get("par_rapport_a") in tournantes:
            p["axe"] = "x" if pos["cote"] in ("gauche", "droite") else "y"
            hypotheses_moteur.append(f"{p['id']} : tourne contre le flanc « {pos['cote']} » de {pos['par_rapport_a']}, "
                                     f"axe {p['axe']}")
    for p in pieces:
        p.pop("_axe_par_defaut", None)
    # Les positions doivent former un arbre enraciné (pas de cycle).
    parents = {p["id"]: (p.get("position") or {}).get("par_rapport_a") for p in pieces}
    for pid in parents:
        vus = set()
        n = pid
        while parents.get(n):
            if n in vus:
                ecarts.append(f"positions circulaires autour de {pid}")
                break
            vus.add(n)
            n = parents[n]
    liaisons = []
    comptees = fixations_comptees(str(exigences.get("_demande") or ""), exigences)
    for j, brut in enumerate(_liaisons_declarees(exigences)):
        if not isinstance(brut, dict):
            ecarts.append(f"liaison {j + 1} : objet requis")
            continue
        if str(j) in comptees:
            brut = dict(brut, nombre=comptees[str(j)])
            hypotheses_moteur.append(f"liaison {j + 1} ({brut.get('type')}) : {comptees[str(j)]} fixations, nombre "
                                     "écrit dans la demande")
        noms_entre = brut.get("entre") or brut.get("pieces")
        if not noms_entre:
            # pièces écrites une par clé (« piece_1 », « piece_2 », « piece_a »…), dans l'ordre des clés
            noms_entre = [v for k, v in sorted(brut.items()) if re.fullmatch(r"pieces?_?[0-9a-z]", _slug(str(k)))
                          and isinstance(v, str)]
        entre = [resoudre(r) for r in (noms_entre or [])]
        if len(entre) < 2 or any(e is None for e in entre) or len(set(entre)) != len(entre):
            ecarts.append(f"liaison {j + 1} : « entre » doit nommer au moins deux pièces distinctes connues "
                          f"(reçu {brut.get('entre')}, pièces : {', '.join(sorted(ids))})")
            continue
        type_brut = _slug(brut.get("type") or "")
        type_brut = type_brut[len("liaison_"):] if type_brut.startswith("liaison_") else type_brut
        type_ = SYNONYMES_LIAISON.get(type_brut, type_brut)
        if type_ in APPUIS_SANS_FIXATION:
            # « posé par gravité » (passe réelle du 06/12, support mural : enceinte « appui » sur son bras) : ce n'est
            # pas une fixation, il n'y a rien à usiner. La liaison est retirée ; l'appui réel est mesuré sur la matière
            # par le contrôle des objets portés et par celui des contacts.
            hypotheses_moteur.append(f"liaison {j + 1} ({brut.get('type')}) entre {' et '.join(entre)} : pose par "
                                     "gravité, sans fixation ; l'appui est mesuré, aucune pièce n'est usinée")
            continue
        if type_ not in TYPES_LIAISON:
            ecarts.append(f"liaison {j + 1} : type « {brut.get('type')} » inconnu ({', '.join(TYPES_LIAISON)})")
            continue
        variante = VARIANTES_LOQUET.get(_slug(brut.get("variante") or "")) or VARIANTES_LOQUET.get(type_brut)
        if type_ != "boulon_ecrou" and len(entre) != 2:
            ecarts.append(f"liaison {j + 1} : une liaison {type_} relie exactement deux pièces")
            continue
        liaison = {"id": _slug(brut.get("id") or f"{type_}_{'_'.join(entre)}")[:60], "type": type_, "entre": entre,
                   "demontable": bool(brut.get("demontable", type_ in ("vis", "boulon_ecrou", "aimant", "clip",
                                                                     "loquet") + TYPES_MOUVEMENT)),
                   "justification": str(brut.get("justification") or "")[:300]}
        if type_ in TYPES_MOUVEMENT + ("emmanchement", "colle"):
            ecart = _normaliser_mouvement(liaison, brut, j + 1)
            if ecart:
                ecarts.append(ecart)
                continue
        if type_ == "loquet":
            # loquet déclaré entre A et une pièce L qui n'est que fixée à B, B étant articulé sur A (charnière, pivot) :
            # L est l'organe du loquet porté par B ; la fermeture verrouille l'ouvrant B sur A, à cheval sur LEUR joint.
            # Run réel du 06/12 (boîte) : « loquet coffre–languette », languette collée au couvercle à charnière.
            for k_l, L in enumerate(entre):
                A = entre[1 - k_l]
                porteurs = [b for b in _voisins_declares(exigences, L, resoudre) if b != A
                            and _fixee_a(exigences, L, b, resoudre) and not _fixee_a(exigences, L, A, resoudre)
                            and _types_entre(exigences, A, b, resoudre) & {"charniere", "pivot"}]
                if len(porteurs) == 1:
                    entre = [A, porteurs[0]]
                    liaison["entre"] = entre
                    liaison["id"] = _slug(f"loquet_{A}_{porteurs[0]}")[:60]
                    hypotheses_moteur.append(f"liaison {j + 1} (loquet) : {L} est fixée à {porteurs[0]}, articulé sur "
                                             f"{A} : le loquet verrouille {porteurs[0]} sur {A}")
                    break
            if variante:
                liaison["variante"] = variante
        bord = normaliser_cote(brut.get("bord")) if brut.get("bord") else None
        if bord in COTES:
            liaison["bord"] = bord
        for cle, bas, haut in (("effort_N", 0.0, 1e6), ("amplitude_deg", 5.0, 270.0), ("nombre", 1, 64)):
            v = brut.get(cle)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and bas <= v <= haut:
                liaison[cle] = float(v) if cle != "nombre" else int(v)
        liaisons.append(liaison)
    # Un composant qui se monte sur l'arbre d'un moteur (hélice) et qu'aucune liaison ne retient tient par l'écrou
    # d'arbre de son fabricant : la liaison est posée et consignée, sinon la pièce flotterait.
    from application.engineering_composants import MOTEURS, SUR_ARBRE
    par_id = {p["id"]: p for p in pieces}
    lies = {e for l in liaisons for e in l["entre"]}
    for p in pieces:
        porteur = par_id.get((p.get("position") or {}).get("par_rapport_a"))
        if p.get("categorie") in SUR_ARBRE and p["id"] not in lies and porteur is not None \
                and porteur.get("categorie") in MOTEURS:
            liaisons.append({"id": f"arbre_{p['id']}_{porteur['id']}"[:60], "type": "vis", "entre": [p["id"], porteur["id"]],
                             "demontable": True, "justification": "écrou d'arbre du fabricant"})
            hypotheses_moteur.append(f"{p['id']} : aucune liaison déclarée, montée sur l'arbre de {porteur['id']} "
                                     "par l'écrou d'arbre du fabricant")
    if not ecarts:
        ecarts.extend(_normaliser_filetages(pieces, liaisons, hypotheses_moteur))
    if ecarts:
        raise ErreurConception(" ; ".join(ecarts))
    vus_ids: set[str] = set()
    for l in liaisons:
        base = l["id"]
        k = 2
        while l["id"] in vus_ids:
            l["id"] = f"{base}_{k}"
            k += 1
        vus_ids.add(l["id"])
    return {"schema": SCHEMA_GRAPHE, "titre": str(exigences.get("titre") or "Assemblage")[:120],
            "fonctions": [str(f)[:160] for f in (exigences.get("fonctions") or []) if isinstance(f, str)][:12],
            "hypotheses": [str(h)[:240] for h in (exigences.get("hypotheses") or []) if isinstance(h, str)][:20] + hypotheses_moteur,
            "contraintes": [str(c)[:240] for c in (exigences.get("contraintes") or []) if isinstance(c, str)][:20],
            "racine": racine["id"], "pieces": pieces, "liaisons": liaisons,
            "charges": _normaliser_charges(exigences.get("charges"), resoudre),
            # la phrase de l'utilisateur : ce qu'elle fixe (une taille d'hélice) ne se change pas sans le dire
            "demande": str(exigences.get("_demande") or "")[:2000]}


DIRECTIONS_CHARGE = {"bas": (0, 0, -1), "haut": (0, 0, 1), "avant": (-1, 0, 0), "arriere": (1, 0, 0),
                     "gauche": (0, -1, 0), "droite": (0, 1, 0)}


def _normaliser_charges(brutes: Any, resoudre) -> list[dict[str, Any]]:
    """Charges de service déclarées par la lecture : [{"sur": pièce, "masse_kg" | "force_n", "direction", "nature"}].

    Une masse devient son poids (9,81 N/kg), vers le bas par défaut. Une entrée illisible est ignorée (la lecture
    reste valable ; la validation physique applique alors les charges d'usage de son contexte)."""
    sortie: list[dict[str, Any]] = []
    for c in brutes if isinstance(brutes, list) else []:
        if not isinstance(c, dict):
            continue
        cible = resoudre(c.get("sur") or c.get("piece"))
        force = c.get("force_n")
        if not isinstance(force, (int, float)) or isinstance(force, bool):
            m = c.get("masse_kg")
            force = 9.81 * float(m) if isinstance(m, (int, float)) and not isinstance(m, bool) else None
        if cible is None or force is None or not math.isfinite(force) or force <= 0:
            continue
        d = DIRECTIONS_CHARGE.get(normaliser_cote(c.get("direction")) or _slug(str(c.get("direction") or "bas")),
                                  DIRECTIONS_CHARGE["bas"])
        sortie.append({"sur": cible, "force_n": round(float(force), 2), "direction": list(d),
                       "nature": str(c.get("nature") or c.get("description") or "charge de service")[:120]})
    return sortie[:24]


# --------------------------------------------------------------------------- motifs et décomposition

FORMES_PAVE = ("plaque", "bloc", "barre", "bac")


def _motif_aux_coins(p: dict[str, Any], ref: dict[str, Any] | None, n: int, decisions: list[dict[str, Any]]) -> bool:
    """Un motif (polaire ou linéaire) dont des exemplaires sortent de la face de leur référence rectangulaire, alors que
    le premier exemplaire est désigné par un alignement sur un bord et un décalage, et que ses images par les plans
    médians de la référence sont exactement n positions qui y tiennent toutes : ce sont les coins (pieds d'une table,
    plots d'un socle). Le motif devient ces images ; sinon rien ne change. Runs réels du 06/12 (table, deux passes) :
    4 pieds « x min, y min, décalage 50 » en motif polaire de rayon 500, ou linéaire au pas de 1000 mm, hors du plateau
    de 1200 × 700."""
    pos = p.get("position") or {}
    m = p.get("motif") or {}
    type_m = _slug(m.get("type") or "polaire")
    cote = pos.get("cote")
    # « dedans » un bac : le fond de la cavité est la face qui porte (entretoises d'un boîtier, 06/12, p6e0_t1)
    dans_bac = cote == "dedans" and (ref or {}).get("forme") == "bac"
    cylindre_debout = p.get("forme") == "cylindre" and len(p.get("dims") or []) >= 2 \
        and str((pos.get("axe") or "z")).lower() == "z"
    if ref is None or pos.get("radial") or (cote not in ("dessus", "dessous") and not dans_bac) \
            or type_m.startswith("sym") or ref.get("forme") not in FORMES_PAVE \
            or (p.get("forme") not in FORMES_PAVE and not cylindre_debout) \
            or float(ref.get("orientation_deg") or 0.0) % 360 or len(ref.get("dims") or []) < 3:
        return False
    al = pos.get("alignement") or {}
    if isinstance(al, dict) and "axe" in al:
        al = {str(al["axe"]).lower(): next((al[k] for k in ("valeur", "bord", "type", "sens", "cote") if k in al), None)}
    dec = _decalage_plan(pos.get("decalage_mm"))
    if not isinstance(al, dict):
        al = {}
    if not any(_slug(str(al.get(a))) in ("min", "max") for a in ("x", "y")) and not (dec and dec[0] and dec[1]):
        return False                    # premier exemplaire désigné ni par un bord ni par un décalage plan
    dec = dec or (0.0, 0.0)
    demi_r = [float(ref["dims"][0]) / 2.0, float(ref["dims"][1]) / 2.0]
    if dans_bac:                        # la cavité, pas la boîte extérieure
        paroi = float(ref.get("paroi") or 0.0)
        demi_r = [d - paroi for d in demi_r]
    if cylindre_debout:
        demi_p = [float(p["dims"][0]) / 2.0, float(p["dims"][0]) / 2.0]
    else:
        demi_p = [float(p["dims"][0]) / 2.0, float(p["dims"][1]) / 2.0]
    premier = []
    for i, a in enumerate("xy"):
        v = _slug(str(al.get(a)))
        if v == "min":          # retrait du bord bas
            premier.append(-demi_r[i] + demi_p[i] + dec[i])
        elif v == "max":        # retrait du bord haut
            premier.append(demi_r[i] - demi_p[i] - abs(dec[i]))
        else:
            premier.append(dec[i])
    # positions que le motif écrit donnerait (centres dans le plan de la référence)
    if type_m.startswith("lin"):
        pas = float(m.get("pas_mm") or 0.0) or float(p["dims"][0]) * 1.5
        i = 1 if str(m.get("direction") or "x").lower() == "y" else 0
        centres = [[premier[0], premier[1]] for _ in range(n)]
        for k in range(n):
            centres[k][i] = premier[i] + (k - (n - 1) / 2.0) * pas
    else:
        r = float(m.get("rayon_mm") or 0.0) or math.hypot(*premier)
        a0 = float(m.get("angle_depart_deg") or 0.0)
        centres = [[r * math.cos(math.radians(a0 + k * 360.0 / n)), r * math.sin(math.radians(a0 + k * 360.0 / n))]
                   for k in range(n)]
    rayon_p = math.hypot(*demi_p) if not type_m.startswith("lin") else None
    def sort(c):
        if rayon_p is not None:            # exemplaire tourné avec le motif : son empreinte la plus large
            return any(abs(c[i]) + min(rayon_p, max(demi_p)) > demi_r[i] + 0.5 for i in range(2))
        return any(abs(c[i]) + demi_p[i] > demi_r[i] + 0.5 for i in range(2))
    # Quatre exemplaires en polaire dont le premier est écrit hors d'une diagonale (|dx| ≠ |dy|) sur un support
    # rectangulaire non carré : un quart de tour de ce point n'est pas une symétrie du support (seuls ses deux plans
    # médians le sont). Les images par ces plans sont les quatre « coins » écrits (entretoises « polaire, 4, 45°,
    # [30, 20] » sous une carte de 80 × 50 : en (±30, ±20), pas en (25,5 ; 25,5) tournés).
    hors_diagonale = (not type_m.startswith("lin") and n == 4 and abs(premier[0]) > 1e-6 and abs(premier[1]) > 1e-6
                      and abs(abs(premier[0]) - abs(premier[1])) > 0.5 and abs(demi_r[0] - demi_r[1]) > 0.5
                      and max(demi_p) <= 2.0 * min(demi_p))
    if not any(sort(c) for c in centres) and not hors_diagonale:
        return False
    images = _images_symetriques((premier[0], premier[1]))
    if len(images) != n or any(abs(x) + demi_p[0] > demi_r[0] + 0.5 or abs(y) + demi_p[1] > demi_r[1] + 0.5
                               for x, y in images):
        return False
    z = pos.get("decalage_mm")
    z = float(z[2]) if isinstance(z, list) and len(z) > 2 and isinstance(z[2], (int, float)) else 0.0
    p["motif"] = {"type": "symetrique", "nombre": n, "images": images}
    pos["alignement"] = {k: v for k, v in al.items() if k not in ("x", "y")}
    pos["decalage_mm"] = [images[0][0], images[0][1], z]
    decisions.append({"sujet": p["id"], "decision": f"{n} exemplaires aux coins de {ref['id']} : "
                      + ", ".join(f"({x:g}, {y:g})" for x, y in images), "hypothese": True,
                      "raison": (f"le motif {type_m} écrit sortait de {ref['id']}" if any(sort(c) for c in centres) else
                                 f"quatre exemplaires d'un point hors diagonale : un quart de tour n'est pas une symétrie "
                                 f"de {ref['id']} rectangulaire")
                                + " ; le premier exemplaire et ses images par les plans médians tiennent tous sur la face"})
    return True


def developper_motifs(graphe: dict[str, Any], decisions: list[dict[str, Any]]) -> dict[str, Any]:
    """Une pièce à motif devient n instances ; ce qui se place sur elle et ses liaisons suivent."""
    g = copy.deepcopy(graphe)
    pieces = {p["id"]: p for p in g["pieces"]}
    instances: dict[str, list[str]] = {}

    def nombre_motif(p) -> int:
        m = p.get("motif") or {}
        n = m.get("nombre")
        return int(n) if isinstance(n, (int, float)) and not isinstance(n, bool) and 2 <= n <= 64 else 0

    def aire_empreinte(d) -> float:
        if d["forme"] in ("cylindre", "tube") and d.get("axe", "z") == "z":
            return math.pi * d["dims"][0] ** 2 / 4.0
        if d["forme"] == "equerre":
            return d["dims"][0] * d["dims"][1]
        if d["forme"] in ("cylindre", "tube"):
            return d["dims"][0] * d["dims"][-1]
        return d["dims"][0] * d["dims"][1]

    # Pièce répétée reliée une à une à autant de pièces homologues distinctes (un support par bras, chaque bras
    # nommé à part) : un exemplaire par homologue, posé sur lui comme la lecture l'a posé sur le premier, une liaison
    # par paire — et non un motif autour d'un centre dont chaque exemplaire serait relié à tous les homologues.
    liens: dict[str, list[tuple[dict, str]]] = {}
    for l in g["liaisons"]:
        if len(l["entre"]) == 2:
            for x, y in (l["entre"], l["entre"][::-1]):
                liens.setdefault(x, []).append((l, y))
    repartition: dict[str, list[str]] = {}
    liaison_exemplaire: dict[str, tuple[str, int]] = {}
    for pid, p in pieces.items():
        n = nombre_motif(p)
        if not n:
            continue
        autres = [(l, y) for l, y in liens.get(pid, []) if y in pieces and not nombre_motif(pieces[y])
                  and not pieces[y].get("_panneau_de")]
        homologues = [y for _, y in autres]
        pos = p.get("position") or {}
        if (len(autres) != n or len(set(homologues)) != n or len({l["type"] for l, _ in autres}) != 1
                or not ({pos.get("par_rapport_a"), pos.get("centre_sur")} & set(homologues))
                or len({(pieces[y]["forme"], tuple(round(float(x), 1) for x in pieces[y]["dims"])) for y in homologues}) != 1):
            continue
        repartition[pid] = homologues
        for k, (l, _) in enumerate(autres):
            liaison_exemplaire[l["id"]] = (pid, k)

    ordre = _ordre_positions(g)
    nouvelles: list[dict[str, Any]] = []
    angle_de: dict[str, float] = {}          # angle de chaque exemplaire d'un motif polaire
    hote_de: dict[str, str] = {}             # exemplaire réparti par angle → exemplaire d'hôte qui le porte

    def ecart_angle(a: float, b: float) -> float:
        return abs((a - b + 180.0) % 360.0 - 180.0)

    def repartir_par_angle(p, n) -> list[tuple[float, str]] | None:
        """Motif polaire de n exemplaires relié à des pièces répétées dont les exemplaires, réunis, sont n aux
        mêmes angles (quatre supports reliés à deux paires de bras) : chaque exemplaire va sur l'exemplaire
        d'hôte de même angle."""
        m = p.get("motif") or {}
        if _slug(m.get("type") or "polaire").startswith("lin"):
            return None
        hotes = sorted({y for _, y in liens.get(p["id"], []) if y in instances})
        ref = (p.get("position") or {}).get("par_rapport_a")
        if ref not in hotes or len(hotes) < 2 or sum(len(instances[h]) for h in hotes) != n:
            return None
        exemplaires = [i for h in hotes for i in instances[h]]
        if any(i not in angle_de for i in exemplaires):
            return None
        depart = float(m.get("angle_depart_deg") or 0.0)
        voulus = [depart + k * 360.0 / n for k in range(n)]
        paires, libres = [], list(exemplaires)
        for a in voulus:
            i = min(libres, key=lambda x: ecart_angle(angle_de[x], a))
            if ecart_angle(angle_de[i], a) > 1.0:
                return None
            libres.remove(i)
            paires.append((a, i))
        return paires

    for pid in ordre:
        p = pieces[pid]
        n_p = nombre_motif(p)
        paires = repartir_par_angle(p, n_p) if n_p and pid not in repartition else None
        if paires:
            copies = []
            for k, (a, h) in enumerate(paires):
                c = copy.deepcopy(p)
                c["id"] = f"{pid}_{k + 1}"
                c["base_id"] = pid
                c["instance"] = k + 1
                c.pop("motif", None)
                cpos = c.setdefault("position", {})
                cpos["par_rapport_a"] = h
                if cpos.get("centre_sur") in (None, (p.get("position") or {}).get("par_rapport_a")) or \
                        any(cpos.get("centre_sur") in instances.get(x, ()) or cpos.get("centre_sur") == x
                            for x in {y for _, y in liens.get(pid, [])}):
                    cpos["centre_sur"] = h
                angle_de[c["id"]] = a
                hote_de[c["id"]] = h
                copies.append(c)
            instances[pid] = [c["id"] for c in copies]
            nouvelles.extend(copies)
            hotes = sorted({h.rsplit("_", 1)[0] for _, h in paires})
            decisions.append({"sujet": pid, "decision": f"{n_p} exemplaires répartis par angle sur les exemplaires de "
                                                        f"{', '.join(hotes)}",
                              "raison": "motif polaire relié à plusieurs pièces répétées dont les exemplaires, réunis, "
                                        "occupent les mêmes angles : chacun sur celui de même angle"})
            continue
        if pid in repartition:
            homologues = repartition[pid]
            copies = []
            for k, h in enumerate(homologues):
                c = copy.deepcopy(p)
                c["id"] = f"{pid}_{k + 1}"
                c["base_id"] = pid
                c["instance"] = k + 1
                c.pop("motif", None)
                cpos = c.setdefault("position", {})
                if cpos.get("par_rapport_a") in homologues or not cpos.get("par_rapport_a"):
                    cpos["par_rapport_a"] = h
                if cpos.get("centre_sur") in homologues:
                    cpos["centre_sur"] = h
                copies.append(c)
            instances[pid] = [c["id"] for c in copies]
            nouvelles.extend(copies)
            decisions.append({"sujet": pid, "decision": f"un exemplaire sur chacun de : {', '.join(homologues)}",
                              "raison": f"{len(homologues)} exemplaires reliés un à un à {len(homologues)} pièces "
                                        "homologues : chacun posé sur la sienne comme sur la première"})
            continue
        ref = (p.get("position") or {}).get("par_rapport_a")
        pos = p.get("position") or {}
        if ref in instances and not pos.get("centre_sur") and not nombre_motif(p) \
                and aire_empreinte(p) > 1.5 * aire_empreinte(pieces[ref]):
            # plus grande qu'une instance : une seule pièce, centrée sur le centre du motif
            centre_motif = (pieces[ref].get("position") or {}).get("par_rapport_a")
            if centre_motif:
                pos["centre_sur"] = centre_motif
                decisions.append({"sujet": pid, "decision": f"pièce unique posée sur les {len(instances[ref])} {ref}",
                                  "raison": f"son empreinte dépasse celle d'un {ref} : elle les couvre tous, centrée sur {centre_motif}"})
        n = nombre_motif(p)
        if n and ref in instances and n == len(instances[ref]) and pos.get("centre_sur") in (None, ref):
            # posée sur une pièce répétée avec un motif du même nombre : une par instance, pas une ronde autour de la première
            decisions.append({"sujet": pid, "decision": f"suit les {n} {ref} (une par instance)",
                              "raison": "motif de même nombre que la pièce répétée qui la porte"})
            p.pop("motif", None)
            n = 0
        if n and _motif_aux_coins(p, pieces.get(ref), n, decisions):
            pass
        if n:
            m = p["motif"]
            type_m = _slug(m.get("type") or "polaire")
            copies = []
            for k in range(n):
                c = copy.deepcopy(p)
                c["id"] = f"{pid}_{k + 1}"
                c["base_id"] = pid
                c["instance"] = k + 1
                c.pop("motif", None)
                if type_m.startswith("sym"):
                    x, y = m["images"][k]
                    dec = c["position"].get("decalage_mm")
                    z = float(dec[2]) if isinstance(dec, list) and len(dec) > 2 and isinstance(dec[2], (int, float)) \
                        else float(dec.get("z", 0.0)) if isinstance(dec, dict) else 0.0
                    c["position"]["decalage_mm"] = [x, y, z]
                elif type_m.startswith("lin"):
                    pas = float(m.get("pas_mm") or 0.0) or (p["dims"][0] * 1.5)
                    direction = str(m.get("direction") or "x").lower()
                    c["_motif_decalage"] = {"axe": direction if direction in ("x", "y", "z") else "x",
                                            "valeur": (k - (n - 1) / 2.0) * pas}
                else:
                    depart = float(m.get("angle_depart_deg") or 0.0)
                    c["_motif_angle"] = depart + k * 360.0 / n
                    c["_motif_nombre"] = n
                    angle_de[c["id"]] = c["_motif_angle"]
                    if isinstance(m.get("rayon_mm"), (int, float)) and m["rayon_mm"] > 0:
                        c["_motif_rayon"] = float(m["rayon_mm"])
                copies.append(c)
            instances[pid] = [c["id"] for c in copies]
            nouvelles.extend(copies)
            decisions.append({"sujet": pid, "decision": f"motif {type_m} de {n} exemplaires",
                              "raison": "la demande décrit des pièces identiques répétées"})
        elif ref in instances and not ((p.get("position") or {}).get("centre_sur") not in (None, ref)
                                       and (p.get("position") or {}).get("centre_sur") not in instances):
            # posée sur une pièce répétée et centrée sur elle : répétée avec elle (un moteur par bras) ;
            # centrée sur une pièce unique, elle reste unique et s'appuie sur toutes les instances
            copies = []
            for k, ref_k in enumerate(instances[ref]):
                c = copy.deepcopy(p)
                c["id"] = f"{pid}_{k + 1}"
                if ref_k in angle_de:
                    angle_de[c["id"]] = angle_de[ref_k]
                c["base_id"] = pid
                c["instance"] = k + 1
                c["position"]["par_rapport_a"] = ref_k
                if c["position"].get("centre_sur") == ref:
                    c["position"]["centre_sur"] = ref_k          # centré sur SA propre instance
                copies.append(c)
            instances[pid] = [c["id"] for c in copies]
            nouvelles.extend(copies)
        else:
            nouvelles.append(p)
    # positions qui visent une pièce démultipliée sans la suivre : la première instance porte le contact
    for p in nouvelles:
        pos = p.get("position")
        if pos and pos.get("par_rapport_a") in instances:
            pos["_contact_multiple"] = instances[pos["par_rapport_a"]]
            pos["par_rapport_a"] = instances[pos["par_rapport_a"]][0]
        if pos and pos.get("centre_sur") in instances:
            pos["centre_sur"] = instances[pos["centre_sur"]][0]
    g["pieces"] = nouvelles
    liaisons = []
    for l in g["liaisons"]:
        if l["id"] in liaison_exemplaire:
            base, k = liaison_exemplaire[l["id"]]
            c = copy.deepcopy(l)
            c["base_id"] = l.get("base_id") or l["id"]
            c["entre"] = [instances[base][k] if e == base else e for e in l["entre"]]
            liaisons.append(c)
            continue
        multiples = [e for e in l["entre"] if e in instances]
        if not multiples:
            liaisons.append(l)
            continue
        n = len(instances[multiples[0]])
        repartis = [e for e in multiples if all(i in hote_de for i in instances[e])]
        if len(multiples) == 2 and len(repartis) == 1 and len({len(instances[e]) for e in multiples}) > 1:
            # exemplaires répartis par angle : une liaison par exemplaire posé sur un exemplaire de l'autre pièce
            r_, h_ = repartis[0], next(e for e in multiples if e != repartis[0])
            for i in instances[r_]:
                if hote_de[i] in instances[h_]:
                    c = copy.deepcopy(l)
                    c["id"] = f"{l['id']}_{i.rsplit('_', 1)[1]}"
                    c["base_id"] = l.get("base_id") or l["id"]
                    c["entre"] = [hote_de[i] if e == h_ else i if e == r_ else e for e in l["entre"]]
                    liaisons.append(c)
            continue
        if any(len(instances[e]) != n for e in multiples):
            tailles = ", ".join(f"{e} : {len(instances[e])}" for e in multiples)
            raise ErreurConception(
                f"liaison {l['id']} : relie des pièces répétées en nombres différents ({tailles}) ; chaque exemplaire "
                "ne peut être relié qu'à un exemplaire de l'autre. Donne-leur le même nombre (une seule pièce pour "
                "tous les bras, par exemple), ou un motif polaire dont les angles tombent sur ceux de ses hôtes")
        for k in range(n):
            c = copy.deepcopy(l)
            c["id"] = f"{l['id']}_{k + 1}"
            c["base_id"] = l.get("base_id") or l["id"]      # liaison écrite par la lecture (messages au modèle)
            c["entre"] = [instances[e][k] if e in instances else e for e in l["entre"]]
            liaisons.append(c)
    g["liaisons"] = liaisons
    return g


def _ordre_positions(g: dict[str, Any]) -> list[str]:
    pieces = {p["id"]: p for p in g["pieces"]}
    ordre: list[str] = []
    vus: set[str] = set()

    def visiter(pid: str) -> None:
        if pid in vus:
            return
        vus.add(pid)
        pos = pieces[pid].get("position") or {}
        for cle in ("par_rapport_a", "centre_sur"):
            if pos.get(cle) in pieces:
                visiter(pos[cle])
        ordre.append(pid)

    for pid in pieces:
        visiter(pid)
    return ordre


def decomposer_contenants(graphe: dict[str, Any], decisions: list[dict[str, Any]]) -> dict[str, Any]:
    """Un bac que son procédé ne sait pas produire d'un bloc devient des panneaux assemblés.

    Règle de fabrication : on imprime ou on moule un bac d'une pièce ; on l'usine d'une pièce s'il
    est petit ; en bois, en plaque découpée ou en tôle, on l'assemble à partir de panneaux. Les
    liaisons d'angle sont choisies pour que le montage reste possible pièce par pièce.
    """
    g = copy.deepcopy(graphe)
    nouvelles: list[dict[str, Any]] = []
    nouvelles_liaisons: list[dict[str, Any]] = []
    for p in g["pieces"]:
        if p["forme"] != "bac" or p["origine"] != "fabrique":
            nouvelles.append(p)
            continue
        proc = p["procede"]
        monobloc = normes.PROCEDES[proc]["imprime"] or proc == "moulage" or (proc == "usinage" and max(p["dims"]) <= 250)
        if monobloc:
            nouvelles.append(p)
            continue
        if p["ouverture"] != "dessus":
            raise ErreurConception(f"{p['id']} : décomposition en panneaux disponible pour un bac ouvert sur le dessus")
        W, D, H = p["dims"]
        t = float(p["paroi"])
        tf = float(p["fond"])
        famille = normes.MATIERES[p["matiere"]]["famille"]
        demande = p.get("assemblage_angles")
        angle = demande if demande in ("queue_aronde", "emmanchement", "vis", "colle", "soudure") else (
            "soudure" if famille == "metal" and proc == "tolerie" else "vis" if famille == "metal" else "emmanchement")
        base = p["id"]
        paroi_min = float(normes.PROCEDES[proc]["paroi_min"])
        # règles de menuiserie : une vis dans la tranche exige ~3 fois son avant-trou en largeur, un tourillon
        # Ø5 deux parois minimales autour de lui ; sous ces épaisseurs, l'assemblage est collé
        vissable = t >= max(9.0, 2 * paroi_min + 3.0)
        chevillable = t >= 2 * paroi_min + 5.0
        if angle == "emmanchement" and not chevillable:
            angle = "colle"
        if angle == "queue_aronde" and t < 2 * paroi_min + 6.0:
            angle = "colle"
        panneaux = {
            "fond": ([W, D, tf], [0.0, 0.0, -H / 2 + tf / 2], "fond"),
            "avant": ([W, t, H - tf], [0.0, -D / 2 + t / 2, tf / 2], "face avant"),
            "arriere": ([W, t, H - tf], [0.0, D / 2 - t / 2, tf / 2], "face arrière"),
            "gauche": ([t, D - 2 * t, H - tf], [-W / 2 + t / 2, 0.0, tf / 2], "côté gauche"),
            "droite": ([t, D - 2 * t, H - tf], [W / 2 - t / 2, 0.0, tf / 2], "côté droit"),
        }
        for cle, (taille, decalage, nom) in panneaux.items():
            nouvelles.append({"id": f"{base}_{cle}", "nom": f"{p['nom']} — {nom}", "forme": "bloc", "dims": taille,
                              "matiere": p["matiere"], "procede": proc, "origine": "fabrique",
                              "fonction": f"panneau du {p['nom']}", "reference": "", "base_id": base,
                              "_panneau_de": base, "_decalage_panneau": decalage, "arrondi": False,
                              "position": p.get("position"), "base": p.get("base", False)})
        for mur in ("avant", "arriere", "gauche", "droite"):
            if vissable or angle == "soudure":
                nouvelles_liaisons.append({"id": f"{base}_fond_{mur}_{'vis' if angle != 'soudure' else 'soudure'}",
                                           "type": "vis" if angle != "soudure" else "soudure",
                                           "entre": [f"{base}_fond", f"{base}_{mur}"], "demontable": False,
                                           "justification": "fond vissé par-dessous dans la tranche du panneau (fil long)"})
            if angle != "soudure":
                nouvelles_liaisons.append({"id": f"{base}_fond_{mur}_colle", "type": "colle",
                                           "entre": [f"{base}_fond", f"{base}_{mur}"], "demontable": False,
                                           "justification": "collage du fond sur toute la tranche"})
        for cote in ("gauche", "droite"):
            for face in ("avant", "arriere"):
                if angle == "colle":
                    nouvelles_liaisons.append({"id": f"{base}_{face}_{cote}_colle", "type": "colle",
                                               "entre": [f"{base}_{face}", f"{base}_{cote}"], "demontable": False,
                                               "justification": f"angle {face}/{cote} collé (panneaux trop minces pour tourillons)"})
                    continue
                nouvelles_liaisons.append({"id": f"{base}_{face}_{cote}_{angle}", "type": angle,
                                           "entre": [f"{base}_{face}", f"{base}_{cote}"], "demontable": False,
                                           "justification": f"angle {face}/{cote}"})
                if angle in ("emmanchement", "queue_aronde"):
                    nouvelles_liaisons.append({"id": f"{base}_{face}_{cote}_colle", "type": "colle",
                                               "entre": [f"{base}_{face}", f"{base}_{cote}"], "demontable": False,
                                               "justification": "collage de l'angle"})
        decisions.append({"sujet": base, "decision": f"bac fabriqué en 5 panneaux, angles par {angle}",
                          "raison": f"le procédé « {normes.PROCEDES[proc]['nom']} » ne produit pas un bac d'un seul bloc ; "
                                    + ("fond soudé" if angle == "soudure" else "fond vissé et collé par-dessous" if vissable
                                       else f"panneaux de {t:g} mm : fond collé (trop mince pour une vis dans la tranche)")
                                    + ", angles " + ("soudés" if angle == "soudure" else "collés" if angle == "colle"
                                                     else "assemblés puis collés" if angle != "vis" else "vissés")})
    ids = {p["id"] for p in nouvelles}
    for p in nouvelles:
        pos = p.get("position")
        if pos and pos.get("par_rapport_a") not in ids:
            pos["_contenant"] = pos["par_rapport_a"]
        if pos and pos.get("centre_sur") and pos["centre_sur"] not in ids:
            pos["_centre_contenant"] = pos["centre_sur"]
    g["pieces"] = nouvelles
    g["liaisons"] = g["liaisons"] + nouvelles_liaisons
    return g


# --------------------------------------------------------------------------- placement

def _vers_piece(d: dict[str, Any]) -> Piece:
    p = Piece(id=d["id"], nom=d["nom"], forme=d["forme"], dims=list(d["dims"]), matiere=d["matiere"],
              procede=d["procede"], origine=d["origine"], fonction=d.get("fonction", ""),
              reference=d.get("reference", ""), paroi=d.get("paroi"), fond=d.get("fond"),
              ouverture=d.get("ouverture", "dessus"), axe=d.get("axe", "z"), position=d.get("position"),
              trous_existants=d.get("trous_existants"), base_id=d.get("base_id"), instance=d.get("instance"),
              categorie=d.get("categorie"), arrondi=d.get("arrondi", True), parametres=dict(d.get("parametres") or {}))
    return p


def _englobante(p: Piece) -> np.ndarray:
    return boite_englobante(p.solide)


def liaisons_portees_par_un_tiers(graphe: dict[str, Any], pieces: dict[str, Piece], decisions: list[dict[str, Any]],
                                  tol_mm: float = 0.5) -> None:
    """Une liaison entre deux pièces qui ne se touchent pas, alors qu'une troisième pièce les touche toutes les deux et
    est liée à chacune, est déjà réalisée par ce tiers : elle est retirée et la décision écrite. Run réel du 06/12
    (étagère) : « vis » entre deux montants à 400 mm l'un de l'autre, reliés par trois tablettes vissées à chacun ;
    sans cette loi le remède proposait de coller les montants, ce qui écrasait l'étagère."""
    def ecart(a: Piece, b: Piece) -> float:
        ba, bb = boite_englobante(a.solide), boite_englobante(b.solide)
        d = np.maximum(0.0, np.maximum(ba[0] - bb[1], bb[0] - ba[1]))
        return float(np.linalg.norm(d))
    gardees = []
    for l in graphe["liaisons"]:
        entre = l.get("entre") or []
        if len(entre) == 2 and all(e in pieces and pieces[e].solide is not None for e in entre):
            a, b = (pieces[e] for e in entre)
            if ecart(a, b) > tol_mm:
                voisins = lambda x: {e for m in graphe["liaisons"] if m is not l and x in (m.get("entre") or [])
                                     for e in m["entre"]} - {x}
                tiers = [c for c in voisins(a.id) & voisins(b.id) if c in pieces and pieces[c].solide is not None
                         and ecart(pieces[c], a) <= tol_mm and ecart(pieces[c], b) <= tol_mm]
                if tiers:
                    decisions.append({"sujet": l["id"], "hypothese": True,
                                      "decision": f"liaison {l['type']} entre {a.id} et {b.id} retirée : elles sont à "
                                                  f"{ecart(a, b):.0f} mm l'une de l'autre et déjà tenues par "
                                                  f"{', '.join(sorted(tiers))}, liée à chacune",
                                      "raison": "une fixation ne relie que des pièces en contact ; le tiers qui les "
                                                "touche toutes deux réalise déjà ce lien"})
                    continue
        gardees.append(l)
    graphe["liaisons"] = gardees


def placer(graphe: dict[str, Any], decisions: list[dict[str, Any]]) -> dict[str, Piece]:
    """Pose chaque pièce par contact avec sa référence. Rend les pièces placées (repère monde)."""
    tailles_des_designations(graphe, decisions)
    arbres_des_pivots(graphe, decisions)
    couronnes_rayonnantes(graphe, decisions)
    donnees = {d["id"]: d for d in graphe["pieces"]}
    enveloppes: dict[str, Piece] = {}     # enveloppe d'un contenant décomposé, pour s'y référer
    pieces: dict[str, Piece] = {}
    contenants: dict[str, dict[str, Any]] = {}
    for d in graphe["pieces"]:
        if d.get("_panneau_de"):
            contenants.setdefault(d["_panneau_de"], {"panneaux": [], "position": d.get("position"),
                                                     "base": d.get("base")})["panneaux"].append(d)

    def obtenir(ref: str) -> Piece:
        if ref in pieces:
            return pieces[ref]
        if ref in enveloppes:
            return enveloppes[ref]
        raise ErreurConception(f"référence de position inconnue : {ref}")

    def _ecart_rayonnant(pid: str, centre_id: str, cote: str, angle: float | None) -> float | None:
        """Plus petit écart angulaire entre cette pièce et les autres pièces de motif polaire centrées sur la même
        pièce, du même côté (un flanc lu comme le dessus compte avec le dessus)."""
        if angle is None:
            return None
        face = "dessous" if cote == "dessous" else "dessus"
        autres = []
        for q, dq in donnees.items():
            pq = dq.get("position") or {}
            if q == pid or dq.get("_motif_angle") is None or (pq.get("centre_sur") or pq.get("par_rapport_a")) != centre_id:
                continue
            if ("dessous" if pq.get("cote") == "dessous" else "dessus") == face:
                autres.append(float(dq["_motif_angle"]))
        if not autres:
            return None
        return min(abs((angle - a + 180.0) % 360.0 - 180.0) for a in autres) or None

    def _depart_hors_empreintes(p: Piece, centre_ref: Piece, cote: str, direction) -> float:
        """Distance au centre où une pièce rayonnante de cette largeur sort de l'empreinte (plus un jeu) des pièces
        posées sur la même face de la pièce centrale, à leur place réelle sur cette face (centrées, ou alignées sur un
        bord et décalées dans le repère de la pièce centrale : une batterie « x max » occupe le bord, pas le centre).
        0 s'il n'y en a pas."""
        largeur = float(p.taille_locale()[1])
        jeu = max(2.0, 0.1 * largeur)
        u = np.asarray(direction, dtype=float)
        u = u / (np.linalg.norm(u) or 1.0)
        v = np.array([-u[1], u[0], 0.0])
        depart = 0.0
        for q, dq in donnees.items():
            pq = dq.get("position") or {}
            if q == p.id or dq.get("_motif_angle") is not None or dq.get("_motif_decalage") or pq.get("radial") \
                    or pq.get("cote") != cote \
                    or pq.get("par_rapport_a") != centre_ref.id or pq.get("centre_sur") not in (None, centre_ref.id):
                continue                       # posée SUR cette face (une pièce posée sur les bras n'y est pas)
            dims = [float(x) for x in dq.get("dims") or []]
            if len(dims) < 2:
                continue
            R = rotation_z(centre_ref.orientation_deg + float(pq.get("orientation_deg") or 0.0))[:3, :3]
            ex, ey = R[:, 0], R[:, 1]
            if dq.get("forme") in ("cylindre", "tube") and dq.get("axe", "z") == "z":
                a = b = dims[0] / 2.0 + jeu
                demi = (dims[0] / 2.0, dims[0] / 2.0)
            else:
                a, b = dims[0] / 2.0 + jeu, dims[1] / 2.0 + jeu
                demi = (dims[0] / 2.0, dims[1] / 2.0)
            # place de la pièce sur la face, dans le repère de la pièce centrale : alignement sur un bord, décalage
            Rc_ = rotation_z(centre_ref.orientation_deg)[:3, :3]
            taille_c = centre_ref.taille_locale()
            o = np.zeros(3)
            al = pq.get("alignement") or {}
            if isinstance(al, dict) and "axe" in al:
                val = next((al[k] for k in ("valeur", "bord", "type", "sens", "cote") if k in al), None)
                al = {str(al["axe"]).lower(): val} if val is not None else {}
            for cle, val in (al.items() if isinstance(al, dict) else ()):
                i = "xy".find(str(cle).lower())
                sens = _slug(str(val))
                if i >= 0 and sens in ("min", "max"):
                    o[i] = (1.0 if sens == "max" else -1.0) * max(0.0, float(taille_c[i]) / 2.0 - demi[i])
            dec = pq.get("decalage_mm")
            if isinstance(dec, list) and all(isinstance(x, (int, float)) for x in dec[:2]):
                o[:len(dec[:2])] += np.asarray(dec[:2], dtype=float)
            o = Rc_ @ o
            t = 0.0
            while t < 2000.0:
                coins = [t * u + s_ * (largeur / 2.0) * v - o for s_ in (-1.0, 1.0)]
                if all(abs(float(c @ ex)) > a or abs(float(c @ ey)) > b for c in coins) and \
                        all(abs(float((c + u * 400.0) @ ex)) > a or abs(float((c + u * 400.0) @ ey)) > b for c in coins):
                    break
                t += 0.5
            depart = max(depart, t)
        return depart

    def poser(p: Piece, pos: dict[str, Any] | None, angle_motif: float | None, decal_motif: dict | None,
              rayon_motif: float | None = None, nombre_motif: int | None = None) -> None:
        """Contact selon la normale du côté choisi, alignements et décalages dans le repère local de la
        pièce de centrage (un bras tourné à 45° s'aligne sur sa propre longueur, pas sur les axes du monde)."""
        if not pos:
            p.orientation_deg = 0.0
            p.centre = np.array([0.0, 0.0, p.taille_locale()[2] / 2.0])
            p.solide = solide_de_forme(p)
            return
        ref = obtenir(pos["_contenant"] if pos.get("_contenant") else pos["par_rapport_a"])
        centre_ref = obtenir(pos["centre_sur"]) if pos.get("centre_sur") else (
            obtenir(pos["_centre_contenant"]) if pos.get("_centre_contenant") else ref)
        cote = pos["cote"]
        if angle_motif is not None and nombre_motif and nombre_motif >= 2 and cote in ("gauche", "droite", "avant", "arriere"):
            # un motif polaire tourne autour du centre de sa référence : ses exemplaires ne peuvent pas tous tenir
            # contre le même flanc (ils se superposeraient). Comme le côté « radial », il rayonne sur le dessus.
            decisions.append({"sujet": p.id, "decision": f"rayonne sur le dessus de {centre_ref.id} (côté « {cote} » lu "
                                                         "comme le départ du motif)",
                              "raison": f"motif polaire de {nombre_motif} exemplaires : contre un seul flanc, ils se "
                                        "superposeraient"})
            cote = "dessus"
        orientation = float(pos.get("orientation_deg") or 0.0)
        p.orientation_deg = centre_ref.orientation_deg + (angle_motif or 0.0) + orientation
        lateral_rayonnant = isinstance(pos.get("radial"), dict) and cote in ("gauche", "droite", "avant", "arriere") \
            and angle_motif is None
        if lateral_rayonnant and not pos.get("orientation_deg"):
            # déclarée rayonnante mais posée contre un flanc : sa longueur (X local) pointe vers l'extérieur, comme
            # une pièce rayonnante sur une face ; « x max » dans son repère désigne alors toujours son bout libre
            nn = rotation_z(ref.orientation_deg)[:3, :3] @ COTES[cote]
            p.orientation_deg = math.degrees(math.atan2(float(nn[1]), float(nn[0])))
        if (not lateral_rayonnant and cote in ("gauche", "droite", "avant", "arriere") and p.origine == "achete"
                and p.forme == "bloc" and not pos.get("orientation_deg")
                and float(p.dims[2]) <= 0.25 * min(float(p.dims[0]), float(p.dims[1]))):
            # composant plat du commerce (charnière, platine, loquet plat) contre un flanc : il s'applique contre la
            # face, son épaisseur selon la normale, et non à plat en saillie comme une tablette
            d0, d1, d2 = (float(x) for x in p.dims[:3])
            p.dims[:3] = [d0, d2, d1] if cote in ("avant", "arriere") else [d2, d0, d1]
            decisions.append({"sujet": p.id, "decision": f"appliquée contre la face « {cote} » de {ref.id} "
                                                         f"(épaisseur {d2:g} mm selon la normale)",
                              "raison": "composant plat du commerce posé contre un flanc : à plat, il serait en saillie"})
        Rc = rotation_z(centre_ref.orientation_deg)[:3, :3]
        refs_contact = [obtenir(r) for r in pos.get("_contact_multiple", [])] or [ref]
        alignement = pos.get("alignement") or {}
        if isinstance(alignement, str):
            alignement = {"_": alignement}
        if isinstance(alignement, dict) and "axe" in alignement:
            # variantes d'écriture d'une lecture libre : {"axe": "x", "valeur"|"bord"|"type"|"sens": "max"}
            valeur = next((alignement[k] for k in ("valeur", "bord", "type", "sens", "cote") if k in alignement), None)
            alignement = {str(alignement["axe"]).lower(): valeur} if valeur is not None else {}
        if cote == "traverse":
            _poser_traversant(p, ref, centre_ref, pos, decal_motif, angle_motif, rayon_motif)
            return
        # 1. normale de contact (monde) et position le long de cette normale
        if cote == "dedans":
            if ref.forme != "bac":
                raise ErreurConception(f"{p.id} : « dedans » exige une référence creuse (bac)")
            n_w = np.array([0.0, 0.0, 1.0])
            fond = float(ref.fond if ref.fond is not None else ref.paroi)
            le_long = float(_englobante(ref)[0][2]) + fond + float(pos.get("hauteur_mm") or 0.0) + demi_etendue(p, n_w)
        else:
            n_w = COTES[cote] if cote in ("dessus", "dessous") else rotation_z(ref.orientation_deg)[:3, :3] @ COTES[cote]
            le_long = max(projection_max(r, n_w) for r in refs_contact) + demi_etendue(p, n_w)
        # posée sur le bout d'une tige (côté le long de son axe) : coaxiale par défaut, pas au ras de son bas
        coaxial = cote != "dedans" and centre_ref is ref and ref.forme in ("cylindre", "tube") and abs(float(
            n_w @ (rotation_z(ref.orientation_deg)[:3, :3] @ np.eye(3)["xyz".index(ref.axe)]))) > 0.99
        # 2. axes du plan de contact dans le repère de centrage
        axes = [Rc @ np.eye(3)[i] for i in range(3)]
        noms = ["x", "y", "z"]
        plan = [(noms[i], a) for i, a in enumerate(axes) if abs(float(a @ n_w)) < 0.5]
        c = n_w * le_long
        cible_alignement = {"avant": ("y", "min"), "arriere": ("y", "max"), "gauche": ("x", "min"), "droite": ("x", "max"),
                            "dessus": ("z", "max"), "haut": ("z", "max"), "dessous": ("z", "min"), "bas": ("z", "min")}
        voulu: dict[str, str] = {}
        for cle, valeur in alignement.items():
            v = _slug(str(valeur))
            if cle in ("x", "y", "z") and v in ("min", "max", "centre"):
                voulu[cle] = v
            elif v in cible_alignement:
                axe, sens = cible_alignement[v]
                voulu[axe] = sens
        for nom, a in plan:
            centre_a = float(np.asarray(centre_ref.centre) @ a)
            if cote == "dedans":
                bb = _englobante(ref)
                centre_a = float(((bb[0] + bb[1]) / 2.0) @ a)
            sens = voulu.get(nom)
            if sens is None and nom == "z" and cote not in ("dessus", "dessous", "dedans") and not coaxial:
                sens = "min"                      # posé au même niveau que sa référence
            if sens == "max":
                pos_a = centre_a + demi_etendue(centre_ref, a) - demi_etendue(p, a)
            elif sens == "min":
                pos_a = centre_a - demi_etendue(centre_ref, a) + demi_etendue(p, a)
            else:
                pos_a = centre_a
            c = c + a * pos_a
        # Motif polaire et décalage plan écrit par la lecture (run réel n° 5, 05/12 : « decalage_mm: [100, 100] » et
        # 4 exemplaires à 45°) : le décalage place le PREMIER exemplaire, le motif le fait tourner. Son module est donc
        # le rayon du motif ; l'ajouter tel quel à chaque exemplaire le doublait (support à (208, 208), hors du plateau).
        decalage_lu = pos.get("decalage_mm")
        decalage_polaire = (angle_motif is not None and isinstance(decalage_lu, list) and len(decalage_lu) >= 2
                            and all(isinstance(x, (int, float)) for x in decalage_lu[:2])
                            and math.hypot(float(decalage_lu[0]), float(decalage_lu[1])) > 1e-6)
        if decalage_polaire and not rayon_motif:
            rayon_motif = math.hypot(float(decalage_lu[0]), float(decalage_lu[1]))
            if p.base_id and not any(d.get("sujet") == p.base_id and "rayon du motif" in d.get("decision", "")
                                     for d in decisions):
                decisions.append({"sujet": p.base_id, "decision": f"décalage {decalage_lu[:2]} lu comme le rayon du motif "
                                                                  f"polaire : {rayon_motif:.1f} mm du centre",
                                  "raison": "dans un motif polaire, le décalage place le premier exemplaire et le motif "
                                            "le fait tourner ; ajouté à chaque exemplaire, il les déplacerait tous du "
                                            "même vecteur"})
        # 3. disposition rayonnante (motif polaire) : la longueur locale X pointe vers l'extérieur
        radial = pos.get("radial") if isinstance(pos.get("radial"), dict) else None
        if angle_motif is not None and radial is None and cote in ("dessus", "dessous"):
            radial = {}
        if radial is not None and cote in ("dessus", "dessous"):
            direction = rotation_z(p.orientation_deg)[:3, :3] @ np.array([1.0, 0.0, 0.0])
            longueur = float(p.taille_locale()[0])
            sortie = _sortie_empreinte(centre_ref, direction)
            # rayon intérieur minimal : deux pièces voisines de cette largeur ne se chevauchent pas au centre. L'écart
            # angulaire compte TOUTES les pièces qui rayonnent autour du même centre sur la même face (deux paires de
            # bras écrites à part font quatre bras), pas seulement les exemplaires de ce motif
            r_min = 0.0
            ecart = _ecart_rayonnant(p.id, centre_ref.id, cote, angle_motif)
            if ecart is None and nombre_motif and nombre_motif >= 2:
                ecart = 360.0 / nombre_motif
            autour = round(360.0 / ecart) if ecart else nombre_motif
            if ecart and ecart < 180.0 and p.forme in ("bloc", "equerre"):
                r_min = (float(p.taille_locale()[1]) / 2.0) / math.tan(math.radians(ecart) / 2.0) + 0.5
            # le centre de la face appartient aux pièces qui y sont centrées (batterie, carte) : la pièce rayonnante
            # commence au-delà de leur empreinte, avec un jeu, tant qu'elle garde de quoi se fixer sur la pièce centrale
            t_libre = _depart_hors_empreintes(p, centre_ref, cote, direction)
            if t_libre > r_min:
                r_min_empreinte = t_libre
            else:
                r_min_empreinte = None
            if isinstance(radial.get("rayon_extremite_mm"), (int, float)) and radial["rayon_extremite_mm"] > 0:
                R = float(radial["rayon_extremite_mm"])
                if R - longueur < r_min:
                    nouvelle = R - r_min
                    if nouvelle < 0.3 * longueur:
                        raise ErreurConception(f"{p.id} : extrémité à {R:g} mm du centre impossible pour {autour} pièces de "
                                               f"{p.taille_locale()[1]:g} mm de large (rayon intérieur minimal {r_min:.1f} mm)")
                    decisions.append({"sujet": p.id, "decision": f"longueur ramenée de {longueur:g} à {nouvelle:.1f} mm",
                                      "raison": f"l'extrémité reste à {R:g} mm du centre (entraxe demandé) ; plus longues, les "
                                                f"{autour} pièces se chevaucheraient au centre (rayon intérieur ≥ {r_min:.1f} mm)"})
                    p.dims[0] = round(nouvelle, 2)
                    longueur = nouvelle
                # posée sur une face de la pièce centrale, elle doit la recouvrir pour y être fixée : si son bout
                # intérieur tombe au-delà du bord, elle est allongée vers le centre (l'extrémité demandée reste)
                recouvrement_min = min(max(2.0 * float(p.taille_locale()[1]), 0.25 * longueur), 0.6 * sortie)
                if R - longueur > sortie - recouvrement_min:
                    nouvelle = R - max(r_min, sortie - recouvrement_min)
                    decisions.append({"sujet": p.id, "decision": f"longueur portée de {longueur:g} à {nouvelle:.1f} mm",
                                      "raison": f"son bout intérieur ({R - longueur:.1f} mm du centre) ne recouvrait pas "
                                                f"{centre_ref.id} (bord à {sortie:.1f} mm) : recouvrement de "
                                                f"{recouvrement_min:.1f} mm pour la fixer, extrémité gardée à {R:g} mm"})
                    p.dims[0] = round(nouvelle, 2)
                    longueur = nouvelle
                if r_min_empreinte is not None and R - longueur < r_min_empreinte \
                        and sortie - r_min_empreinte >= recouvrement_min and R - r_min_empreinte >= 0.3 * longueur:
                    nouvelle = R - r_min_empreinte
                    decisions.append({"sujet": p.id, "decision": f"longueur ramenée de {longueur:g} à {nouvelle:.1f} mm",
                                      "raison": f"le centre de {centre_ref.id} porte une pièce centrée sur la même face : "
                                                f"la pièce rayonnante commence à {r_min_empreinte:.1f} mm du centre, hors de "
                                                f"son empreinte, et garde {sortie - r_min_empreinte:.1f} mm sur {centre_ref.id}"})
                    p.dims[0] = round(nouvelle, 2)
                    longueur = nouvelle
                r_centre = R - longueur / 2.0
            elif rayon_motif:
                r_centre = float(rayon_motif)
            elif p.forme in ("bloc", "equerre") and longueur >= 2.0 * float(p.taille_locale()[1]):
                recouvrement = radial.get("recouvrement_mm")
                if not isinstance(recouvrement, (int, float)) or recouvrement <= 0:
                    recouvrement = min(longueur * 0.3, sortie * 0.6)
                    decisions.append({"sujet": p.id, "decision": f"recouvrement de {recouvrement:.1f} mm sur {centre_ref.id}",
                                      "raison": "pièce rayonnante : environ un tiers de sa longueur pris sur la pièce centrale"})
                r_centre = max(sortie - float(recouvrement), r_min, r_min_empreinte or 0.0) + longueur / 2.0
            else:
                # pièce compacte répétée en cercle (pieds, plots) : à l'intérieur de l'empreinte, près du bord
                r_centre = max(0.0, sortie - float(max(p.taille_locale()[:2])) / 2.0 - 0.05 * sortie)
            vertical = n_w * float(c @ n_w)
            plan_c = np.asarray(centre_ref.centre, dtype=float)
            plan_c = plan_c - n_w * float(plan_c @ n_w)
            c = vertical + plan_c + direction * r_centre
        elif angle_motif is not None and cote == "dedans" and rayon_motif:
            # motif polaire « dedans » un bac (pieds, plots, entretoises sur le fond) : le rayon écrit place le premier
            # exemplaire et le motif le fait tourner autour du centre, comme sur une face. Avant, le décalage plan était
            # retiré (porté par le rayon) sans que la rotation soit faite : tous les exemplaires au centre (06/12).
            th = math.radians(float(angle_motif))
            c = c + Rc @ np.array([math.cos(th), math.sin(th), 0.0]) * float(rayon_motif)
        if decal_motif:
            c = c + Rc @ np.eye(3)["xyz".index(decal_motif["axe"])] * decal_motif["valeur"]
        decalage = pos.get("decalage_mm")
        if isinstance(decalage, list) and 1 <= len(decalage) <= 3 and all(isinstance(x, (int, float)) for x in decalage):
            dv = np.zeros(3)
            dv[:len(decalage)] = decalage
            if decalage_polaire:
                dv[:2] = 0.0                     # déjà porté par le rayon du motif ; seule la hauteur s'ajoute
            dv = _decalage_depuis_le_coin(p, ref, c, dv, cote, voulu, decal_motif, angle_motif, decisions)
            c = c + Rc @ dv
        if lateral_rayonnant and p.forme in ("bloc", "equerre") and cote != "dedans":
            # pièce rayonnante contre le flanc d'une autre : chant contre chant, rien ne s'y fixe. Elle passe sur la
            # face du dessus et recouvre la pièce centrale (comme une pièce rayonnante posée dessus), allongée vers
            # l'intérieur pour garder son bout libre là où la lecture l'a mis.
            longueur = float(p.taille_locale()[0])
            sortie = demi_etendue(ref, n_w)
            recouvrement = min(max(2.0 * float(p.taille_locale()[1]), 0.25 * longueur), 0.6 * sortie)
            if recouvrement > 0:
                p.dims[0] = round(longueur + recouvrement, 2)
                haut = np.array([0.0, 0.0, 1.0])
                c = c - n_w * (recouvrement / 2.0)
                c = c - haut * float(c @ haut) + haut * (projection_max(ref, haut) + demi_etendue(p, haut))
                decisions.append({"sujet": p.id, "decision": f"posée sur {ref.id} avec {recouvrement:.1f} mm de "
                                                             f"recouvrement, longueur portée à {p.dims[0]:g} mm",
                                  "raison": f"déclarée rayonnante contre le flanc « {cote} » de {ref.id} : chant contre "
                                            "chant, aucune fixation n'y tient ; son bout libre reste en place"})
        p.centre = c
        p.solide = solide_de_forme(p)

    ordre = _ordre_positions(graphe)
    faits: set[str] = set()
    for pid in ordre:
        d = donnees[pid]
        if d.get("_panneau_de"):
            base = d["_panneau_de"]
            if base not in enveloppes:
                info = contenants[base]
                env = Piece(id=base, nom=base, forme="bac", dims=[0, 0, 0], matiere=d["matiere"], procede=d["procede"])
                # enveloppe = boîte de tous les panneaux
                W = max(x["dims"][0] for x in info["panneaux"])
                D = max(x["dims"][1] for x in info["panneaux"])
                H = sum(x["dims"][2] for x in info["panneaux"] if x["id"].endswith("_fond")) + \
                    max(x["dims"][2] for x in info["panneaux"] if not x["id"].endswith("_fond"))
                env.dims = [W, D, H]
                fond_d = next(x for x in info["panneaux"] if x["id"].endswith("_fond"))
                env.paroi = next(x for x in info["panneaux"] if x["id"].endswith("_gauche"))["dims"][0]
                env.fond = fond_d["dims"][2]
                poser(env, info["position"], None, None)
                enveloppes[base] = env
            env = enveloppes[base]
            p = _vers_piece(d)
            p.orientation_deg = env.orientation_deg
            p.centre = env.centre + rotation_z(env.orientation_deg)[:3, :3] @ np.asarray(d["_decalage_panneau"], dtype=float)
            p.solide = solide_de_forme(p)
            pieces[pid] = p
            faits.add(pid)
            continue
        p = _vers_piece(d)
        poser(p, d.get("position"), d.get("_motif_angle"), d.get("_motif_decalage"), d.get("_motif_rayon"),
              d.get("_motif_nombre"))
        pieces[pid] = p
        faits.add(pid)
    _charge_au_bout_libre(donnees, pieces, decisions)
    _pieces_de_jonction(graphe, donnees, pieces, obtenir, decisions)
    _degager_pieces_posees(graphe, donnees, pieces, poser, obtenir, decisions)
    _jeu_des_rotors(graphe, donnees, pieces, decisions)
    preparer_mecanismes(graphe, pieces, decisions)
    for p in pieces.values():
        p.teinte = 0.94 + 0.12 * ((sum(map(ord, p.id)) % 7) / 6.0)
    return pieces


def _charge_au_bout_libre(donnees, pieces: dict[str, Piece], decisions: list[dict[str, Any]]) -> None:
    """Une pièce rayonnante (bras en porte-à-faux) qui ne porte qu'une pièce la porte à son bout libre : au-delà de
    la charge, la longueur ne porte rien (masse et flexion inutiles, bout qui accroche). Une pièce posée sans
    décalage ni alignement sur la face d'une pièce rayonnante glisse donc vers l'extérieur jusqu'au bout, en gardant
    une marge de matière égale à l'épaisseur de la pièce porteuse ; tout ce qu'elle porte la suit. Une position
    chiffrée par la lecture (décalage, alignement, motif) n'est jamais déplacée."""
    def parents(pid: str) -> set[str]:
        pos = (donnees.get(pid) or {}).get("position") or {}
        return {x for x in (pos.get("par_rapport_a"), pos.get("centre_sur")) if x}

    def descendants(pid: str) -> list[str]:
        sortie, pile = [], [pid]
        while pile:
            x = pile.pop()
            for q in pieces:
                if q not in sortie and q != pid and x in parents(q):
                    sortie.append(q)
                    pile.append(q)
        return sortie

    for rid, r in pieces.items():
        dr = donnees.get(rid) or {}
        pos_r = dr.get("position") or {}
        rayonnante = isinstance(pos_r.get("radial"), dict) or (dr.get("_motif_angle") is not None and dr.get("_motif_nombre"))
        if not rayonnante or r.forme not in ("bloc", "equerre") or r.solide is None:
            continue
        t = r.taille_locale()
        if float(t[0]) < 2.0 * float(t[1]):
            continue                                       # pas une pièce allongée : pas de bout libre
        portees = [q for q in pieces.values() if q.id != rid and not q.est_quincaillerie and rid in parents(q.id)]
        if len(portees) != 1:
            continue
        q = portees[0]
        pos_q = (donnees.get(q.id) or {}).get("position") or {}
        if _charge_au_rayon_ecrit(r, q, pos_r, pos_q, pieces, descendants, decisions):
            continue
        if (pos_q.get("cote") not in ("dessus", "dessous") or pos_q.get("decalage_mm") or pos_q.get("alignement")
                or pos_q.get("radial") or any((donnees.get(q.id) or {}).get(k) is not None
                                              for k in ("_motif_angle", "_motif_decalage", "_motif_rayon"))):
            continue
        direction = rotation_z(r.orientation_deg)[:3, :3] @ np.array([1.0, 0.0, 0.0])
        bout = float(np.asarray(r.centre, dtype=float) @ direction) + demi_etendue(r, direction)
        marge = max(2.0, float(t[2]))
        cible = bout - demi_etendue(q, direction) - marge
        decal = cible - float(np.asarray(q.centre, dtype=float) @ direction)
        if decal <= 1.0:
            continue
        for x in [q.id] + descendants(q.id):
            pieces[x].centre = np.asarray(pieces[x].centre, dtype=float) + direction * decal
            pieces[x].solide = solide_de_forme(pieces[x])
        decisions.append({"sujet": q.id, "decision": f"posé au bout libre de {rid} (déplacé de {decal:.1f} mm vers "
                                                     f"l'extérieur, {marge:g} mm de matière au-delà)",
                          "raison": f"{rid} est en porte-à-faux et ne porte que {q.id} : au-delà de sa charge, sa "
                                    "longueur ne porterait rien"})


def _charge_au_rayon_ecrit(r: Piece, q: Piece, pos_r: dict, pos_q: dict, pieces: dict[str, Piece], descendants,
                           decisions: list[dict[str, Any]]) -> bool:
    """Pièce posée dessus (ou dessous) une pièce rayonnante r, avec un décalage écrit le long de r qui la met
    au-delà de son bout : ce décalage est la distance au centre de rayonnement, la même mesure que le rayon
    d'extrémité de r. Run réel du 06/12 : support moteur « decalage [145, 0] » sur un bras dont le bout est à 150 mm du
    centre ; ajouté au centre du bras, il l'envoyait à 238 mm. Elle est reposée à cette distance si son centre est
    alors sur r ; sinon rien ne change, et l'écart revient au modèle. La décision est tracée comme hypothèse."""
    dec = pos_q.get("decalage_mm")
    if pos_q.get("cote") not in ("dessus", "dessous") or pos_q.get("alignement") or pos_q.get("radial") \
            or not isinstance(dec, list) or len(dec) < 2 or not all(isinstance(x, (int, float)) for x in dec[:2]):
        return False
    ref_id = next((pos_r.get(k) for k in ("par_rapport_a", "centre_sur", "reference") if pos_r.get(k) in pieces), None)
    if ref_id is None:
        return False
    direction = rotation_z(r.orientation_deg)[:3, :3] @ np.array([1.0, 0.0, 0.0])
    centre_r = float(np.asarray(r.centre, dtype=float) @ direction)
    debut, bout = centre_r - demi_etendue(r, direction), centre_r + demi_etendue(r, direction)
    cq = float(np.asarray(q.centre, dtype=float) @ direction)
    hq = demi_etendue(q, direction)
    if cq - hq <= bout + 1e-6:
        return False                                      # elle est déjà sur r
    rayon = math.hypot(float(dec[0]), float(dec[1]))
    cible = float(np.asarray(pieces[ref_id].centre, dtype=float) @ direction) + rayon
    if cible < debut + 1e-6 or cible > bout - 1e-6:
        return False                                      # son centre doit reposer sur r (la vis et l'appui sont contrôlés ensuite)
    decal = cible - cq
    for x in [q.id] + descendants(q.id):
        pieces[x].centre = np.asarray(pieces[x].centre, dtype=float) + direction * decal
        pieces[x].solide = solide_de_forme(pieces[x])
    decisions.append({"sujet": q.base_id or q.id, "decision": f"décalage {[float(x) for x in dec[:2]]} lu comme la "
                      f"distance au centre de {ref_id} : {rayon:.1f} mm, sur {r.base_id or r.id}", "hypothese": True,
                      "raison": f"ajouté au centre de {r.id}, il posait {q.id} au-delà de son bout ({bout - cq:.0f} mm) ; "
                                "le rayon d'une pièce rayonnante se compte depuis son centre de rayonnement"})
    return True


def _pieces_de_jonction(graphe, donnees, pieces: dict[str, Piece], obtenir, decisions: list[dict[str, Any]]) -> None:
    """Une pièce reliée à deux pièces qui se touchent (charnière, loquet, équerre d'angle) se pose à cheval sur leur
    joint : posée contre une face de l'une sans toucher l'autre, elle glisse dans le plan de cette face jusqu'à ce
    que son centre soit sur le joint. Seulement sans décalage ni alignement chiffrés par la lecture (un motif linéaire
    ne fixe que son propre axe), et
    seulement si elle touche alors les deux ; sinon elle reste où elle est et l'écart revient au modèle."""
    def touche(a: Piece, b: Piece) -> bool:
        return a.solide is not None and b.solide is not None and _chevauchent(
            boite_englobante(a.solide), boite_englobante(b.solide), 0.05)

    def bornes(x: Piece, u: np.ndarray) -> tuple[float, float]:
        c = float(np.asarray(x.centre, dtype=float) @ u)
        h = demi_etendue(x, u)
        return c - h, c + h

    for qid, q in pieces.items():
        d = donnees.get(qid) or {}
        pos = d.get("position") or {}
        if q.est_quincaillerie or not isinstance(pos, dict) or pos.get("decalage_mm") or pos.get("alignement") \
                or pos.get("radial") or any(d.get(k) is not None for k in ("_motif_angle", "_motif_rayon")):
            continue
        ref_id = pos.get("_contenant") or pos.get("par_rapport_a")
        cote = pos.get("cote")
        if cote not in COTES:
            continue
        try:
            a = obtenir(ref_id)
        except ErreurConception:
            continue
        # un contenant décomposé est désigné par son nom ou par l'un de ses panneaux
        membres = {ref_id, pos.get("par_rapport_a")} | {x.id for x in pieces.values() if x.base_id == ref_id}
        autres = {e for l in graphe.get("liaisons") or [] if qid in (l.get("entre") or []) for e in l["entre"]} - {qid} - membres
        if len(autres) != 1:
            continue
        b = pieces.get(next(iter(autres)))
        if b is None or b.est_quincaillerie or touche(q, b) or not touche(a, b):
            continue
        n = COTES[cote] if cote not in ("dessus", "dessous") else COTES[cote]
        vers_b = np.asarray(b.centre, dtype=float) - np.asarray(a.centre, dtype=float)
        vers_b = vers_b - n * float(vers_b @ n)
        if np.linalg.norm(vers_b) < 1e-6:
            continue
        u = np.eye(3)[int(np.argmax(np.abs(vers_b)))] * np.sign(vers_b[int(np.argmax(np.abs(vers_b)))])
        motif = d.get("_motif_decalage")
        if isinstance(motif, dict) and int(np.argmax(np.abs(u))) == "xyz".index(str(motif.get("axe", "x"))):
            continue                                        # le motif chiffre déjà la position selon cet axe
        a0, a1 = bornes(a, u)
        b0, b1 = bornes(b, u)
        joint = (a1 + b0) / 2.0 if b0 >= a1 - 0.05 else (a1 + b1) / 2.0 if b1 > a1 else None
        if joint is None:
            continue
        ancien = np.asarray(q.centre, dtype=float).copy()
        q.centre = ancien + u * (joint - float(ancien @ u))
        q.solide = solide_de_forme(q)
        if not (touche(q, a) and touche(q, b)):
            q.centre = ancien
            q.solide = solide_de_forme(q)
            continue
        decisions.append({"sujet": qid, "decision": f"posée à cheval sur le joint de {a.id} et {b.id}",
                          "raison": f"reliée à {a.id} et à {b.id}, qui se touchent : contre la face « {cote} » de {a.id} "
                                    f"seule, elle ne touchait pas {b.id}"})


def _degager_pieces_posees(graphe, donnees, pieces, poser, obtenir, decisions) -> None:
    """Un composant acheté posé librement sur une face (sans alignement, décalage ni motif demandés) ne doit pas
    s'y poser dans une autre : si la face est déjà occupée là où elle tombe (une batterie centrée sur un
    châssis que les bras recouvrent), elle glisse puis pivote sur la même face vers la place libre la plus
    proche, en gardant au moins 90 % de son appui ; à défaut, elle passe sur la face opposée de sa
    référence. Seuls les composants dont aucune pièce ne dépend sont déplacés ; la place d'une pièce fabriquée est
    une décision de conception : sa collision revient au modèle."""
    dependances: set[str] = set()
    for d in graphe["pieces"]:
        pos = d.get("position") or {}
        for cle in ("par_rapport_a", "centre_sur", "_contenant", "_centre_contenant"):
            if pos.get(cle):
                dependances.add(pos[cle])
        dependances.update(pos.get("_contact_multiple") or [])
    opposee = {"dessus": "dessous", "dessous": "dessus"}

    def gene(p: Piece, ref_id: str, marge: float = 0.0) -> float:
        solide = p.solide
        if marge > 0 and p.forme in ("bloc", "cylindre", "bac"):
            # encombrement de pose : la pièce élargie dans le plan de ce qu'il faut à côté d'elle (boucle de sangle)
            q_ = copy.copy(p)
            q_.dims = list(p.dims)
            q_.dims[0] += 2 * marge
            if p.forme != "cylindre":
                q_.dims[1] += 2 * marge
            solide = solide_de_forme(q_)
        bp = boite_englobante(solide)
        v = 0.0
        for q in pieces.values():
            if q is p or q.id == ref_id or q.solide is None or not _chevauchent(bp, boite_englobante(q.solide), -0.01):
                continue
            v += volume(solide ^ q.solide)
        return v

    sanglees = {m for l in graphe.get("liaisons") or [] if l.get("type") == "sangle" for m in l.get("entre") or []}

    for pid, p in list(pieces.items()):
        d = donnees.get(pid) or {}
        pos = d.get("position")
        if (not isinstance(pos, dict) or p.origine != "achete" or d.get("_panneau_de") or pid in dependances or (d.get("base") in dependances)
                or pos.get("cote") not in opposee or pos.get("alignement") or pos.get("decalage_mm") or pos.get("radial")
                or any(d.get(k) is not None for k in ("_motif_angle", "_motif_decalage", "_motif_rayon"))):
            continue
        ref_id = pos.get("par_rapport_a")
        if ref_id not in pieces or gene(p, ref_id) <= 0.5:
            continue
        # tenue par une sangle : la boucle passe juste à côté d'elle, il lui faut cette place libre
        marge = (normes.SANGLE_EPAISSEUR + 1.5) if (pid in sanglees or d.get("base") in sanglees) else 0.5
        ref = pieces[ref_id]
        emp_ref = empreinte_horizontale(ref)
        t_ref = _englobante(ref)[1] - _englobante(ref)[0]
        pas = max(1.0, min(float(t_ref[0]), float(t_ref[1])) / 24.0)
        nx, ny = int(t_ref[0] / 2.0 / pas), int(t_ref[1] / 2.0 / pas)
        decalages = sorted(((i * pas, j * pas) for i in range(-nx, nx + 1) for j in range(-ny, ny + 1)),
                           key=lambda q: (q[0] ** 2 + q[1] ** 2, abs(q[1])))
        trouve = None
        orientation0 = float(pos.get("orientation_deg") or 0.0)
        for cote in (pos["cote"], opposee[pos["cote"]]):
            for rot in (0.0, 90.0):
                for dx, dy in decalages:
                    essai = dict(pos, cote=cote, orientation_deg=orientation0 + rot, decalage_mm=[dx, dy])
                    poser(p, essai, None, None)
                    emp = empreinte_horizontale(p)
                    if emp.area <= 0 or emp.intersection(emp_ref).area < 0.9 * emp.area:
                        continue
                    if gene(p, ref_id, marge) <= 0.5:
                        trouve = essai
                        break
                if trouve:
                    break
            if trouve:
                break
        if trouve is None:
            poser(p, pos, None, None)           # aucune place libre : la collision restera signalée par les contrôles
            continue
        d["position"] = trouve
        changement = []
        if trouve["cote"] != pos["cote"]:
            changement.append(f"posée {trouve['cote']} de {ref.nom}")
        if trouve["orientation_deg"] != orientation0:
            changement.append("tournée de 90°")
        if any(abs(x) > 1e-9 for x in trouve["decalage_mm"]):
            changement.append(f"décalée de ({trouve['decalage_mm'][0]:.1f}, {trouve['decalage_mm'][1]:.1f}) mm")
        decisions.append({"sujet": pid, "decision": ", ".join(changement),
                          "raison": f"la place demandée sur {ref.nom} est déjà occupée par d'autres pièces : "
                                    "place libre la plus proche, appui gardé sur au moins 90 % de sa surface"})


def conflits_de_rotors(pieces: dict[str, Piece]) -> list[dict[str, Any]]:
    """Paires de pièces tournantes (axes verticaux parallèles, même hauteur) dont les volumes balayés, jeu compris,
    se recouvrent : distance des axes inférieure à la somme des rayons plus le plus grand des deux jeux."""
    from application.engineering_composants import TOURNANTES, jeu_rotor
    rotors = [p for p in pieces.values() if not p.est_quincaillerie and p.categorie in TOURNANTES
              and p.forme in ("cylindre", "tube") and p.axe == "z"]
    sortie = []
    for i, a in enumerate(rotors):
        for b in rotors[i + 1:]:
            ca, cb = np.asarray(a.centre, dtype=float), np.asarray(b.centre, dtype=float)
            if abs(ca[2] - cb[2]) > (a.dims[-1] + b.dims[-1]) / 2.0:
                continue
            d = float(np.linalg.norm(ca[:2] - cb[:2]))
            jeu = max(jeu_rotor(a.dims[0]), jeu_rotor(b.dims[0]))
            besoin = a.dims[0] / 2.0 + b.dims[0] / 2.0 + jeu
            if d < besoin - 1e-6:
                sortie.append({"pieces": [a.id, b.id], "distance_mm": round(d, 2), "jeu_mm": round(jeu, 2),
                               "recouvrement_mm": round(besoin - d, 2)})
    return sortie


def _jeu_des_rotors(graphe, donnees, pieces: dict[str, Piece], decisions: list[dict[str, Any]]) -> None:
    """Les volumes balayés de pièces tournantes voisines (hélices) ne se recouvrent pas, jeu compris.

    1. Portées par une couronne de pièces rayonnantes (bras en motif polaire) : les bras s'allongent vers
       l'extérieur jusqu'au rayon où n disques de diamètre D tiennent, 2 ρ sin(π/n) ≥ D + jeu ; le bout intérieur
       reste en place et tout ce que porte chaque bras le suit.
    2. Sinon (écartement fixé par la lecture) : le diamètre est ramené à la plus grande taille du commerce qui
       laisse le jeu, s'il en reste au moins la moitié — seulement si ni la demande ni la lecture ne fixent une
       taille (chiffre, désignation « 5045 ») ; la réduction est alors une hypothèse, écrite comme telle. Une taille
       fixée est gardée : le contrôle des volumes balayés renvoie l'écart chiffré (écarter les supports).
    """
    from application.engineering_composants import TOURNANTES, diametres_commerce, jeu_rotor, taille_imposee
    conflits = conflits_de_rotors(pieces)
    if not conflits:
        return

    def parent(pid: str) -> str | None:
        pos = (donnees.get(pid) or {}).get("position") or {}
        return pos.get("par_rapport_a")

    def ancetres(pid: str) -> list[str]:
        chaine, vus, x = [], {pid}, parent(pid)
        while x and x not in vus and x in pieces:
            chaine.append(x)
            vus.add(x)
            x = parent(x)
        return chaine

    def descendants(pid: str) -> list[str]:
        return [q for q in pieces if q != pid and pid in ancetres(q)]

    impliques = {x for c in conflits for x in c["pieces"]}
    ancres: dict[str, str] = {}
    for r in impliques:
        a = next((x for x in ancetres(r) if (donnees.get(x) or {}).get("_motif_angle") is not None
                  and (donnees.get(x) or {}).get("_motif_nombre")), None)
        if a:
            ancres[r] = a
    groupes: dict[str, list[str]] = {}

    def couronne(a: str) -> str:
        # exemplaires d'un motif polaire, ou pièces nommées une à une réunies en couronne (couronnes_rayonnantes). Deux
        # paires de bras écrites à part (run réel n° 3 : deux motifs de 2 autour du même châssis) forment UNE couronne
        # de 4 : la clé est le centre commun, pas l'identifiant de chaque motif.
        da = donnees.get(a) or {}
        c = da.get("_couronne")
        if c:
            return f"couronne:{c}"
        pos = da.get("position") or {}
        centre_motif = pos.get("centre_sur") or pos.get("par_rapport_a")
        if da.get("_motif_angle") is not None and da.get("_motif_nombre") and centre_motif:
            return f"couronne:{centre_motif}"
        return pieces[a].base_id or a
    for r, a in ancres.items():
        groupes.setdefault(couronne(a), []).append(r)
    for base, rotors_g in groupes.items():
        bras = sorted({ancres[r] for r in rotors_g})
        tous = [q for q in pieces.values() if not q.est_quincaillerie and q.id in donnees and couronne(q.id) == base]
        n = max(int(donnees[bras[0]]["_motif_nombre"]), len(tous))     # tous les bras autour du même centre
        if len(bras) < 2 or n < 2:
            continue
        ids_tous = {q.id for q in tous}
        centre = np.mean([np.asarray(q.centre, dtype=float)[:2] for q in tous], axis=0)
        rotors_tous = [r for r in pieces if pieces[r].categorie in TOURNANTES and set(ancetres(r)) & ids_tous]
        D = max(pieces[r].dims[0] for r in rotors_tous)
        rho = min(float(np.linalg.norm(np.asarray(pieces[r].centre, dtype=float)[:2] - centre)) for r in rotors_tous)
        voulu = (D + jeu_rotor(D)) / (2.0 * math.sin(math.pi / n)) + 0.5
        delta = voulu - rho
        if delta <= 0:
            continue
        for q in tous:
            direction = np.zeros(3)
            v = np.asarray(q.centre, dtype=float)[:2] - centre
            if np.linalg.norm(v) < 1e-6:
                continue
            direction[:2] = v / np.linalg.norm(v)
            q.dims[0] = round(float(q.dims[0]) + delta, 2)
            q.centre = np.asarray(q.centre, dtype=float) + direction * (delta / 2.0)
            q.solide = solide_de_forme(q)
            for x in descendants(q.id):
                pieces[x].centre = np.asarray(pieces[x].centre, dtype=float) + direction * delta
                pieces[x].solide = solide_de_forme(pieces[x])
        noms = ", ".join(sorted({q.base_id or q.id for q in tous}))
        decisions.append({"sujet": noms, "decision": f"{len(tous)} pièces ({noms}) allongées de {delta:.1f} mm vers "
                                                     "l'extérieur",
                          "raison": f"{n} disques de Ø{D:.0f} mm (jeu {jeu_rotor(D):.0f} mm) ne tiennent qu'à "
                                    f"{voulu:.1f} mm du centre : 2·ρ·sin(π/{n}) ≥ D + jeu"})
    # 2. écartement imposé : diamètre du commerce qui laisse le jeu
    for c in conflits_de_rotors(pieces):
        a, b = (pieces[x] for x in c["pieces"])
        base = a.base_id or a.id
        if (b.base_id or b.id) != base:
            continue
        tailles = [t for t in diametres_commerce(a.categorie) if t + jeu_rotor(t) <= c["distance_mm"] + 1e-6]
        if not tailles or tailles[-1] < 0.5 * a.dims[0]:
            continue
        nouveau = tailles[-1]
        ancien = a.dims[0]
        if ancien <= nouveau:
            continue
        d_a = donnees.get(a.id) or donnees.get(base) or {}
        fixee = taille_imposee(a.categorie, graphe.get("demande") or "", d_a.get("nom"), d_a.get("reference"),
                               d_a.get("fonction"))
        if fixee:
            if not any(x.get("sujet") == base and "gardé" in x.get("decision", "") for x in decisions):
                decisions.append({"sujet": base, "taille_fixee": fixee,
                                  "decision": f"diamètre gardé à {ancien:g} mm (taille fixée : « {fixee} »)",
                                  "raison": f"axes voisins à {c['distance_mm']:.1f} mm : il faudrait {nouveau:.1f} mm pour "
                                            "le jeu, mais une taille fixée ne se réduit pas ; l'écart est renvoyé"})
            continue
        for q in pieces.values():
            if (q.base_id or q.id) == base and q.dims[0] > nouveau:
                q.dims[0] = round(nouveau, 2)
                q.solide = solide_de_forme(q)
        hypothese = (f"{base} : diamètre ramené de {ancien:g} à {nouveau:.1f} mm ({nouveau / 25.4:g} pouces), aucune taille "
                     "n'étant fixée, pour laisser le jeu entre volumes balayés")
        if hypothese not in graphe.setdefault("hypotheses", []):
            graphe["hypotheses"].append(hypothese)
        decisions.append({"sujet": base, "hypothese": True,
                          "decision": f"hypothèse : diamètre ramené de {ancien:g} à {nouveau:.1f} mm "
                                      f"({nouveau / 25.4:g} pouces), aucune taille n'étant fixée",
                          "raison": f"axes voisins à {c['distance_mm']:.1f} mm, fixés par la lecture : plus grande taille "
                                    f"du commerce qui laisse un jeu de {jeu_rotor(nouveau):.0f} mm entre volumes balayés"})


def demi_etendue(p: Piece, direction) -> float:
    """Demi-étendue de la boîte locale de p selon une direction du monde."""
    R = rotation_z(p.orientation_deg)[:3, :3]
    d = R.T @ np.asarray(direction, dtype=float)
    return float(np.abs(d) @ (p.taille_locale() / 2.0))


def projection_max(p: Piece, direction) -> float:
    return float(np.asarray(p.centre, dtype=float) @ np.asarray(direction, dtype=float)) + demi_etendue(p, direction)


def _sortie_empreinte(p: Piece, direction: np.ndarray) -> float:
    """Distance du centre de `p` au bord de son empreinte horizontale, selon `direction`."""
    from shapely.geometry import LineString
    emp = empreinte_horizontale(p)
    c = np.asarray(p.centre[:2])
    grand = float(np.linalg.norm(_englobante(p)[1] - _englobante(p)[0])) * 2 + 10
    ligne = LineString([tuple(c), tuple(c + direction[:2] * grand)])
    inter = emp.boundary.intersection(ligne)
    if inter.is_empty:
        return 0.0
    pts = [inter] if inter.geom_type == "Point" else list(getattr(inter, "geoms", []))
    distances = [float(np.linalg.norm(np.array([q.x, q.y]) - c)) for q in pts if q.geom_type == "Point"]
    return max(distances) if distances else 0.0


def empreinte_horizontale(p: Piece):
    from shapely.geometry import Polygon
    t = p.taille_locale()
    R = rotation_z(p.orientation_deg)[:3, :3]
    coins = [np.array(p.centre) + R @ np.array([sx * t[0] / 2, sy * t[1] / 2, 0.0])
             for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    if p.forme in ("cylindre", "tube") and p.axe == "z":
        from shapely.geometry import Point
        return Point(p.centre[0], p.centre[1]).buffer(p.dims[0] / 2.0, 64)
    return Polygon([(q[0], q[1]) for q in coins])


# --------------------------------------------------------------------------- interfaces

@dataclass
class Interface:
    a: str
    b: str
    normale: np.ndarray        # de A vers B
    origine: np.ndarray        # point du plan de la face de A
    e1: np.ndarray
    e2: np.ndarray
    polygone: Any              # shapely, coordonnées (e1, e2) relatives à `origine`
    ecart: float               # 0 = contact
    face_a: Any = None         # polygone complet de la face de A (même repère)
    face_b: Any = None

    @property
    def aire(self) -> float:
        return float(self.polygone.area)

    def monde(self, u: float, v: float, w: float = 0.0) -> np.ndarray:
        return self.origine + self.e1 * u + self.e2 * v + self.normale * w

    def plan(self, point) -> tuple[float, float]:
        d = np.asarray(point, dtype=float) - self.origine
        return float(d @ self.e1), float(d @ self.e2)


def base_plan(n: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    ref = np.array([0.0, 0.0, 1.0]) if abs(n[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    e1 = np.cross(ref, n)
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(n, e1)
    return e1, e2


def faces_planes(solide) -> list[dict[str, Any]]:
    """Faces planes d'un solide : normale, point, polygone 2D (union de ses triangles)."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    m = vers_trimesh(solide)
    # tableaux lus une fois : chaque accès à un attribut mis en cache par trimesh revérifie son empreinte
    normales, aires, V, F = np.asarray(m.face_normals), np.asarray(m.area_faces), np.asarray(m.vertices), np.asarray(m.faces)
    groupes = [list(f) for f in m.facets]
    dans = set(i for g in groupes for i in g)
    groupes += [[i] for i in range(len(F)) if i not in dans and aires[i] >= 0.5]
    faces = []
    for g in groupes:
        n = normales[g[0]]
        if not np.isfinite(n).all():
            continue
        n = n / np.linalg.norm(n)
        aire = float(aires[g].sum())
        if aire < 0.5:
            continue
        p0 = V[F[g[0]][0]]
        e1, e2 = base_plan(n)
        tris = []
        for i in g:
            pts = V[F[i]] - p0
            poly = Polygon([(float(q @ e1), float(q @ e2)) for q in pts])
            if poly.area > 1e-9:
                tris.append(poly)
        if not tris:
            continue
        faces.append({"normale": n, "point": p0, "e1": e1, "e2": e2, "polygone": unary_union(tris).buffer(0)})
    return faces


def interfaces(a: Piece, b: Piece, ecart_max: float = 60.0, solide_a=None, solide_b=None) -> list[Interface]:
    """Faces planes de A et B qui se regardent (normales opposées) et se recouvrent."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    sa, sb = solide_a or a.solide, solide_b or b.solide
    ba, bb = boite_englobante(sa), boite_englobante(sb)
    marge = ecart_max
    if np.any(ba[0] - marge > bb[1]) or np.any(bb[0] - marge > ba[1]):
        return []
    fa, fb = faces_planes(sa), faces_planes(sb)
    resultat: list[Interface] = []
    for x in fa:
        for y in fb:
            if float(x["normale"] @ y["normale"]) > -0.9995:
                continue
            ecart = float((y["point"] - x["point"]) @ x["normale"])
            if ecart < -1e-3 or ecart > ecart_max:
                continue
            # polygone de B dans le repère de la face de A
            coords = []
            for poly in getattr(y["polygone"], "geoms", [y["polygone"]]):
                ext = [y["point"] + y["e1"] * u + y["e2"] * v for u, v in poly.exterior.coords]
                trous = [[y["point"] + y["e1"] * u + y["e2"] * v for u, v in r.coords] for r in poly.interiors]
                proj = lambda P: [(float((q - x["point"]) @ x["e1"]), float((q - x["point"]) @ x["e2"])) for q in P]
                coords.append(Polygon(proj(ext), [proj(t) for t in trous]))
            poly_b = unary_union(coords).buffer(0)
            commun = x["polygone"].intersection(poly_b)
            if commun.is_empty or commun.area < 1.0:
                continue
            resultat.append(Interface(a=a.id, b=b.id, normale=x["normale"].copy(), origine=x["point"].copy(),
                                      e1=x["e1"].copy(), e2=x["e2"].copy(), polygone=commun.buffer(0),
                                      ecart=max(0.0, ecart), face_a=x["polygone"], face_b=poly_b))
    resultat.sort(key=lambda i: (i.ecart > 1e-3, -i.aire))
    return resultat


def interface_principale(a: Piece, b: Piece, bord: str | None = None, solide_a=None, solide_b=None) -> Interface | None:
    """Plus grande interface en contact, sinon la plus proche face à face (écart).

    Une pièce qui en traverse une autre la touche par la paroi de son alésage, une surface cylindrique qu'aucune
    face plane ne représente : l'interface rendue est alors la portée de l'alésage (surface projetée L × D,
    normale radiale), en contact."""
    traversee = a.traversees.get(b.id) or b.traversees.get(a.id)
    if traversee is not None:
        return interface_de_traversee(a, b, traversee)
    cands = interfaces(a, b, solide_a=solide_a, solide_b=solide_b)
    if not cands:
        return None
    contacts = [c for c in cands if c.ecart <= 1e-3]
    if contacts:
        return max(contacts, key=lambda c: c.aire)
    # face à face : la grande face d'une carte au-dessus d'un fond, pas son chant près d'une paroi
    return max(cands, key=lambda c: c.aire / (1.0 + c.ecart / 5.0))


def profondeur(solide, point, direction, maximum: float = 2000.0) -> float:
    """Épaisseur de matière traversée depuis `point` (sur la surface) le long de `direction`."""
    d = np.asarray(direction, dtype=float)
    d = d / np.linalg.norm(d)
    p0 = np.asarray(point, dtype=float) + d * 1e-3
    p1 = p0 + d * maximum
    hits = solide.ray_cast(tuple(map(float, p0)), tuple(map(float, p1)))
    if not hits:
        return 0.0
    return float(hits[0].distance) * maximum + 1e-3


# =========================================================================== mécanismes
#
# Une pièce peut en TRAVERSER une autre le long d'un axe (« traverse ») : le moteur trouve toutes les pièces
# qu'elle rencontre, exige une liaison avec chacune, perce l'alésage à l'ajustement de cette liaison et
# vérifie qu'il reste de la matière autour. Les liaisons de mouvement (glissière, pivot, hélicoïdale) forment
# une chaîne cinématique : ses équations sont résolues ensemble (une vis qui tourne fait avancer le mors
# qu'elle porte au pas près), les courses sont mesurées en faisant réellement bouger les solides, et une
# chaîne incohérente (axes non parallèles, course insuffisante, vis qui sort de son écrou, collision en cours
# de course) est refusée avec ce qu'il faut écrire à la place.

# ISO 286-1:2010, tableau 1 : degrés de tolérance normalisés IT (µm), par tranche de dimension (borne haute
# incluse, mm). ISO 286-2:2010 : écarts fondamentaux des arbres (µm) — g et f : écart supérieur es ;
# p : écart inférieur ei. Les alésages sont en H (écart inférieur nul).
TRANCHES_ISO286 = (3, 6, 10, 18, 30, 50, 80, 120, 180)
IT_ISO286 = {6: (6, 8, 9, 11, 13, 16, 19, 22, 25), 7: (10, 12, 15, 18, 21, 25, 30, 35, 40),
             8: (14, 18, 22, 27, 33, 39, 46, 54, 63)}
ECARTS_ARBRE_ISO286 = {"g": (-2, -4, -5, -6, -7, -9, -10, -12, -14), "f": (-6, -10, -13, -16, -20, -25, -30, -36, -43),
                       "p": (6, 12, 15, 18, 22, 26, 32, 37, 43)}
# Ajustements recommandés du système de l'alésage normal (ISO 286-1, annexe ; NF E 02-100) : glissant juste,
# tournant, serré (montage à la presse).
AJUSTEMENTS_ISO286 = {"glissant": ("H7", "g6"), "tournant": ("H8", "f7"), "serre": ("H7", "p6")}
# Nature de l'ajustement selon la liaison entre la pièce traversante et la pièce traversée.
NATURE_PAR_LIAISON = {"glissiere": "glissant", "pivot": "tournant", "helicoidale": "filete", "emmanchement": "serre",
                      "colle": "colle"}
# Jeu du procédé correspondant (engineering_standards.PROCEDES : cotes à MODÉLISER, compensation du procédé incluse).
CLE_JEU_PROCEDE = {"glissant": "glissant", "tournant": "rotation", "serre": "serrage", "colle": "colle", "filete": "rotation"}

# ISO 2904:2020 (filetage trapézoïdal métrique ISO, profil ISO 2901) : diamètre nominal → pas de la série ; le
# premier est le pas moyen recommandé. Filetage de TRANSMISSION de mouvement, retenu par défaut pour une liaison
# hélicoïdale (le filet triangulaire ISO 261 est un filet de fixation).
TRAPEZOIDAL_ISO2904 = {8.0: (1.5,), 10.0: (2.0, 1.5), 12.0: (3.0, 2.0), 14.0: (3.0, 2.0), 16.0: (4.0, 2.0),
                       18.0: (4.0, 2.0), 20.0: (4.0, 2.0), 22.0: (5.0, 3.0, 8.0), 24.0: (5.0, 3.0, 8.0),
                       26.0: (5.0, 3.0, 8.0), 28.0: (5.0, 3.0, 8.0), 30.0: (6.0, 3.0, 10.0), 32.0: (6.0, 3.0, 10.0),
                       36.0: (6.0, 3.0, 10.0), 40.0: (7.0, 3.0, 10.0)}
# ISO 261 (gros pas) : jusqu'à M12 la table du moteur (engineering_standards.FILETAGE), au-delà ISO 261 tableau 1.
GROS_PAS_ISO261 = {**{float(d): v[0] for d, v in normes.FILETAGE.items()}, 14.0: 2.0, 16.0: 2.0, 18.0: 2.5,
                   20.0: 2.5, 22.0: 2.5, 24.0: 3.0}
# Longueur en prise minimale d'un écrou de manœuvre : Shigley (vis de transmission) donne 1,5 à 2,5 d pour un écrou
# de transmission ; 1,5 d retenu pour un écrou en polymère, bois ou composite. Écrou métallique : hauteur ISO 4032
# m ≈ 0,8 d.
PRISE_MIN_PAR_FAMILLE = {"polymere": 1.5, "bois": 1.5, "composite": 1.5, "metal": 0.8}
# Frottement sec de glissement, ordres de grandeur usuels (estimation NON mesurée) : sert à l'irréversibilité d'une
# vis et à l'arc-boutement d'un coulisseau, toujours présentés comme estimations.
FROTTEMENT_SEC = {"metal-metal": 0.15, "metal-polymere": 0.20, "polymere-polymere": 0.25, "bois": 0.30, "autre": 0.25}
# Queue d'aronde de glissière : flancs à 60° du plan d'appui (angle courant des glissières de machine-outil, 55 ou 60°).
ANGLE_QUEUE_ARONDE_DEG = 60.0
# Proportions du rail (choix de conception du moteur, PAS une norme : à confirmer par un essai) : largeur de base
# 0,3 × la largeur du coulisseau, hauteur ≤ 1/4 de cette largeur de base — un rail bas laisse la place aux pièces qui
# passent au-dessus pendant la course (épaulements, goupilles) et garde la rainure loin des alésages du coulisseau.
RAIL_LARGEUR_RELATIVE = 0.3
RAIL_HAUTEUR_RELATIVE = 0.25
# Volume en dessous duquel deux solides se touchent sans se pénétrer (contact numérique) : même ordre que le
# balayage des charnières (engineering_assembly_checks, 0,05 mm³).
TOL_PENETRATION_MM3 = 0.05
# Échantillons au plus par sens de balayage : au-delà le pas s'élargit et le rapport le dit.
ECHANTILLONS_MAX = 400


def ajustement_iso286(d: float, nature: str) -> dict[str, Any] | None:
    """Jeux d'un ajustement ISO 286 (mm, diamétraux ; négatif = serrage) au diamètre nominal d."""
    if nature not in AJUSTEMENTS_ISO286 or not 0 < d <= TRANCHES_ISO286[-1]:
        return None
    k = next(i for i, borne in enumerate(TRANCHES_ISO286) if d <= borne)
    trou, arbre = AJUSTEMENTS_ISO286[nature]
    it_trou, it_arbre = IT_ISO286[int(trou[1:])][k], IT_ISO286[int(arbre[1:])][k]
    e = ECARTS_ARBRE_ISO286[arbre[0]][k]
    es, ei = (e, e - it_arbre) if arbre[0] in "gf" else (e + it_arbre, e)
    jmin, jmax = (0 - es) / 1000.0, (it_trou - ei) / 1000.0
    return {"ajustement": f"{trou}/{arbre}", "jeu_min_mm": round(jmin, 4), "jeu_max_mm": round(jmax, 4),
            "jeu_moyen_mm": round((jmin + jmax) / 2.0, 4), "norme": "ISO 286-1/-2"}


def jeu_fonctionnel(d: float, nature: str, procedes: list[str]) -> tuple[float, dict[str, Any]]:
    """Jeu diamétral à modéliser (négatif = serrage) : le plus large de l'ajustement ISO 286 et du procédé.

    Usinée, une pièce tient l'ajustement ISO (quelques centièmes) ; imprimée, ces centièmes sont sous la
    précision du procédé, dont le jeu propre (à calibrer par un essai) l'emporte."""
    cle = CLE_JEU_PROCEDE[nature]
    valeurs = [float(normes.PROCEDES[p][cle]) for p in procedes if normes.PROCEDES.get(p, {}).get(cle) is not None]
    procede = max(valeurs) if valeurs else 0.0
    iso = ajustement_iso286(d, nature)
    if nature == "colle":
        return procede, {"nature": nature, "jeu_procede_mm": procede, "retenu_mm": procede,
                         "origine": "épaisseur de joint de colle du procédé (engineering_standards.PROCEDES)"}
    if nature == "serre":
        serrage_iso = -iso["jeu_moyen_mm"] if iso else 0.0
        s = max(serrage_iso, procede)
        return -s, {"nature": nature, "ajustement": iso["ajustement"] if iso else None, "serrage_iso_mm": serrage_iso,
                    "serrage_procede_mm": procede, "retenu_mm": -s,
                    "origine": "serrage moyen ISO 286 H7/p6 ou serrage du procédé, le plus fort"}
    j_iso = iso["jeu_moyen_mm"] if iso else 0.0
    j = max(j_iso, procede)
    return j, {"nature": nature, "ajustement": iso["ajustement"] if iso else None, "jeu_iso_mm": j_iso,
               "jeu_procede_mm": procede, "retenu_mm": j,
               "origine": ("jeu moyen ISO 286 " + (iso["ajustement"] if iso else "") + " ou jeu du procédé "
                           "(engineering_standards.PROCEDES), le plus large")}


def jeu_sommet_iso2904(pas: float) -> float:
    """ISO 2904 : jeu au sommet ac selon le pas."""
    return 0.15 if pas <= 1.5 else 0.25 if pas <= 5.0 else 0.5 if pas <= 12.0 else 1.0


def specification_filetage(diametre: float, type_: str | None = None, pas: float | None = None,
                           sens: int | None = None) -> dict[str, Any]:
    """Filetage normalisé le plus proche du diamètre demandé, avec son profil de base."""
    metrique = type_ == "metrique"
    table = {d: (p,) for d, p in GROS_PAS_ISO261.items()} if metrique else TRAPEZOIDAL_ISO2904
    d = min(table, key=lambda x: (abs(x - float(diametre)), x))
    possibles = table[d]
    P = possibles[0] if not pas else min(possibles, key=lambda x: (abs(x - float(pas)), x))
    sens = -1 if sens == -1 else 1
    if metrique:
        ac, demi_angle = 0.0, 30.0
        d2, d3, D1, D4 = d - 0.649519 * P, d - 1.226869 * P, d - 1.082532 * P, d
        norme = "ISO 261 / ISO 68-1 (filet triangulaire 60°)"
        designation = f"M{normes.format_mm(d)}" + ("" if abs(P - GROS_PAS_ISO261[d]) < 1e-9 else f"×{normes.format_mm(P)}")
    else:
        ac, demi_angle = jeu_sommet_iso2904(P), 15.0
        d2, d3, D1, D4 = d - 0.5 * P, d - 2.0 * (0.5 * P + jeu_sommet_iso2904(P)), d - P, d + 2.0 * jeu_sommet_iso2904(P)
        norme = "ISO 2904 (profil ISO 2901, filet trapézoïdal 30°)"
        designation = f"Tr{normes.format_mm(d)}×{normes.format_mm(P)}"
    if sens < 0:
        designation += " LH"
    return {"norme": norme, "designation": designation, "type": "metrique" if metrique else "trapezoidal",
            "d": d, "pas": P, "sens": sens, "ac": ac, "demi_angle_deg": demi_angle, "d2": round(d2, 4),
            "d3": round(d3, 4), "D1": round(D1, 4), "D4": round(D4, 4), "pas_possibles": list(possibles)}


def rayon_profil_filet(spec: dict[str, Any], t: float) -> float:
    """Rayon de la vis à la position axiale t (profil de base, dent centrée sur t = 0 modulo le pas)."""
    P = spec["pas"]
    tb = math.tan(math.radians(spec["demi_angle_deg"]))
    tt = ((t + P / 2.0) % P) - P / 2.0
    r = spec["d2"] / 2.0 + (P / 4.0 - abs(tt)) / tb
    return min(spec["d"] / 2.0, max(spec["d3"] / 2.0, r))


def solide_filete(spec: dict[str, Any], longueur: float, origine, axe, jeu_radial: float = 0.0,
                  pas_angulaire_deg: float = 10.0):
    """Filet hélicoïdal réel : section polaire r(φ) extrudée avec une torsion d'un tour par pas.

    Le solide est {r ≤ R(φ − 2π z/P)} : une rotation de α autour de l'axe suivie d'une translation de P·α/2π
    le laisse identique (filet à droite ; à gauche, torsion inverse). `jeu_radial` gonfle le profil (écrou)."""
    m3 = manifold()
    P = spec["pas"]
    tb = math.tan(math.radians(spec["demi_angle_deg"]))
    r2 = spec["d2"] / 2.0
    cassures = [P / 4.0 - (spec["d"] / 2.0 - r2) * tb, P / 4.0 + (r2 - spec["d3"] / 2.0) * tb]
    ts = set(round(x, 9) for x in np.linspace(0.0, P, 96, endpoint=False))
    for c in cassures:
        for x in (c, -c):
            ts.add(round(x % P, 9))
    ts = sorted(ts)
    pts = []
    for t in ts:
        phi = 2.0 * math.pi * t / P
        r = rayon_profil_filet(spec, t) + jeu_radial
        pts.append((r * math.cos(phi), r * math.sin(phi)))
    tours = float(longueur) / P
    divisions = max(1, int(math.ceil(tours * 360.0 / pas_angulaire_deg)) - 1)
    s = m3.Manifold.extrude(m3.CrossSection([pts]), float(longueur), divisions, float(spec["sens"]) * 360.0 * tours)
    return s.transform(matrice_vers_3x4(alignement_z_vers(axe, origine)))


def frottement(m1: str, m2: str) -> tuple[float, str]:
    fam = sorted((normes.MATIERES[m1]["famille"], normes.MATIERES[m2]["famille"]))
    if "bois" in fam:
        cle = "bois"
    elif fam == ["metal", "metal"]:
        cle = "metal-metal"
    elif fam == ["metal", "polymere"]:
        cle = "metal-polymere"
    elif fam == ["polymere", "polymere"]:
        cle = "polymere-polymere"
    else:
        cle = "autre"
    return FROTTEMENT_SEC[cle], f"frottement sec {cle} ≈ {FROTTEMENT_SEC[cle]} (estimation, non mesuré)"


def _radial(a: np.ndarray) -> np.ndarray:
    """Direction perpendiculaire à l'axe, la plus verticale possible (sinon la plus proche de X)."""
    for ref in (np.array([0.0, 0.0, 1.0]), np.array([1.0, 0.0, 0.0])):
        w = ref - a * float(ref @ a)
        if np.linalg.norm(w) > 0.3:
            return w / np.linalg.norm(w)
    w = np.cross(a, [0.0, 1.0, 0.0])
    return w / np.linalg.norm(w)


def _chevauchent(ba: np.ndarray, bb: np.ndarray, marge: float = 0.0) -> bool:
    return bool(np.all(ba[0] - marge <= bb[1]) and np.all(bb[0] - marge <= ba[1]))


def _membres_de(ref: str, pieces: dict[str, Piece]) -> list[str]:
    if ref in pieces:
        return [ref]
    return [p.id for p in pieces.values() if p.base_id == ref and not p.est_quincaillerie]


def _liaisons_de_paire(liaisons: list[dict[str, Any]], x: Piece, y: Piece) -> list[dict[str, Any]]:
    ix, iy = {x.id, x.base_id} - {None}, {y.id, y.base_id} - {None}
    return [l for l in liaisons if len(l["entre"]) == 2 and (
        (l["entre"][0] in ix and l["entre"][1] in iy) or (l["entre"][0] in iy and l["entre"][1] in ix))]


# --------------------------------------------------------------------------- lecture : positions et liaisons

_AXES_COTES = {"x": ("gauche", "droite"), "y": ("avant", "arriere"), "z": ("dessous", "dessus")}


def _normaliser_traversee(p: dict[str, Any], pos: dict[str, Any]) -> str | None:
    axe = pos.get("axe")
    lettre = str(axe).strip().lower() if isinstance(axe, str) else None
    if lettre not in ("x", "y", "z"):
        lettre = p.get("axe") if p["forme"] in ("cylindre", "tube") else None
    if lettre not in ("x", "y", "z"):
        return (f"{p['id']} : « traverse » demande l'axe de la traversée : \"axe\": \"x\", \"y\" ou \"z\" "
                "(dans le repère de la pièce traversée)")
    if p["forme"] not in ("cylindre", "tube", "bloc"):
        return f"{p['id']} : seule une tige (cylindre, tube) ou une barre (bloc) peut traverser une pièce"
    pos["axe"] = lettre
    if p["forme"] in ("cylindre", "tube"):
        p["axe"] = lettre
    if pos.get("sortie") is not None:
        s = normaliser_cote(pos.get("sortie"))
        if s not in _AXES_COTES[lettre]:
            return (f"{p['id']} : sortie « {pos.get('sortie')} » n'est pas un côté le long de l'axe {lettre} "
                    f"(écris {' ou '.join(_AXES_COTES[lettre])})")
        pos["sortie"] = s
    dep = pos.get("depassement_mm")
    if dep is not None and (isinstance(dep, bool) or not isinstance(dep, (int, float)) or not math.isfinite(dep)
                            or not -5000 <= dep <= 5000):
        return f"{p['id']} : depassement_mm doit être un nombre de millimètres"
    return None


def _normaliser_mouvement(liaison: dict[str, Any], brut: dict[str, Any], numero: int) -> str | None:
    type_ = liaison["type"]
    axe = brut.get("axe")
    if isinstance(axe, str) and axe.strip().lower() in ("x", "y", "z"):
        liaison["axe"] = axe.strip().lower()
    for cle, bas, haut in (("course_mm", 0.1, 5000.0), ("pas_mm", 0.2, 50.0), ("amplitude_deg", 1.0, 36000.0)):
        v = brut.get(cle)
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not bas <= v <= haut:
            return f"liaison {numero} ({type_}) : {cle} = {v} hors de [{bas:g}, {haut:g}]"
        liaison[cle] = float(v)
    s = _slug(str(brut.get("sens") or ""))
    liaison["sens"] = -1 if s in ("gauche", "a_gauche", "lh", "inverse", "senestre") else 1
    f = _slug(str(brut.get("filetage") or ""))
    if f in ("metrique", "iso", "m", "iso_metrique", "triangulaire"):
        liaison["filetage"] = "metrique"
    elif f:
        liaison["filetage"] = "trapezoidal"
    if isinstance(brut.get("arret_axial"), bool):
        liaison["arret_axial"] = brut["arret_axial"]
    if type_ == "glissiere" and "course_mm" not in liaison:
        return (f"liaison {numero} (glissiere entre {', '.join(liaison['entre'])}) : course_mm requise (déplacement voulu "
                "de la pièce qui coulisse, en mm), avec axe (x, y ou z) : la direction du coulissement")
    return None


def _normaliser_filetages(pieces: list[dict[str, Any]], liaisons: list[dict[str, Any]],
                          hypotheses: list[str]) -> list[str]:
    """Une liaison hélicoïdale reçoit son filetage normalisé ; la vis prend le diamètre nominal de la norme."""
    ecarts = []
    par_id = {p["id"]: p for p in pieces}
    for l in liaisons:
        if l["type"] != "helicoidale":
            continue
        duo = [par_id[e] for e in l["entre"]]
        cylindres = [p for p in duo if p["forme"] == "cylindre"]
        traversants = [p for p in cylindres if (p.get("position") or {}).get("cote") == "traverse"]
        if len(traversants) == 1:
            vis = traversants[0]
        elif len(cylindres) == 1:
            vis = cylindres[0]
        elif len(cylindres) == 2:
            vis = min(cylindres, key=lambda p: p["dims"][0])
        else:
            ecarts.append(f"liaison {l['id']} (helicoidale) : la vis est une pièce cylindre qui traverse l'autre pièce "
                          "(position cote traverse) ; l'autre pièce reçoit le taraudage")
            continue
        spec = specification_filetage(vis["dims"][0], l.get("filetage"), l.get("pas_mm"), l.get("sens"))
        if abs(spec["d"] - vis["dims"][0]) > 1e-6:
            hypotheses.append(f"{vis['id']} : diamètre {vis['dims'][0]:g} mm ramené à {spec['d']:g} mm, diamètre nominal "
                              f"normalisé le plus proche ({spec['norme']}, {spec['designation']})")
            vis["dims"][0] = spec["d"]
        if l.get("pas_mm") and abs(spec["pas"] - l["pas_mm"]) > 1e-9:
            hypotheses.append(f"{l['id']} : pas {l['pas_mm']:g} mm hors série pour Ø{spec['d']:g}, pas {spec['pas']:g} mm "
                              f"retenu ({spec['norme']} : {', '.join(f'{x:g}' for x in spec['pas_possibles'])})")
        l["_filetage"] = spec
        l["_vis"] = vis["id"]
    return ecarts


# --------------------------------------------------------------------------- placement traversant

def _axe_tige(p: Piece) -> tuple[np.ndarray, int]:
    lettre = p.axe if p.forme in ("cylindre", "tube") else (p.position or {}).get("axe", "z")
    k = "xyz".index(lettre)
    return rotation_z(p.orientation_deg)[:3, :3] @ np.eye(3)[k], k


def _poser_traversant(p: Piece, ref: Piece, centre_ref: Piece, pos: dict[str, Any], decal_motif: dict | None,
                      angle_motif: float | None = None, rayon_motif: float | None = None) -> None:
    """Tige le long d'un axe de sa référence : centrée dans le plan (décalages permis), et le long de l'axe soit
    centrée, soit dépassant de `depassement_mm` du côté `sortie` (par défaut, entrée affleurante de l'autre côté)."""
    lettre = pos["axe"]
    p.orientation_deg = ref.orientation_deg
    if p.forme in ("cylindre", "tube"):
        p.axe = lettre
    a, k = _axe_tige(p)
    L = float(p.taille_locale()[k])
    Rc = rotation_z(centre_ref.orientation_deg)[:3, :3]
    c = np.asarray(centre_ref.centre, dtype=float).copy()
    dv = np.zeros(3)
    decalage = pos.get("decalage_mm")
    if isinstance(decalage, list) and 1 <= len(decalage) <= 3 and all(isinstance(x, (int, float)) for x in decalage):
        dv[:len(decalage)] = decalage
    if decal_motif:
        dv["xyz".index(decal_motif["axe"])] += decal_motif["valeur"]
    if angle_motif is not None:
        # motif polaire de tiges traversantes (entretoises, goujons) autour de l'axe de traversée : le rayon écrit, ou
        # le module du décalage plan, tourné de l'angle de l'exemplaire. Run réel du 06/12 (boîtier) : sans cela les
        # quatre entretoises d'un motif polaire étaient posées au même point.
        u = Rc @ np.eye(3)[(k + 1) % 3]
        v = np.cross(Rc @ np.eye(3)[k], u)
        plan = dv - (Rc.T @ a) * float(dv @ (Rc.T @ a))
        r = float(rayon_motif) if rayon_motif else float(np.linalg.norm(plan))
        if r > 1e-9:
            th = math.radians(float(angle_motif))
            dv = dv - plan + Rc.T @ (r * (math.cos(th) * u + math.sin(th) * v))
    c = c + Rc @ dv
    haut, bas = projection_max(ref, a), -projection_max(ref, -a)
    if pos.get("sortie"):
        s = 1.0 if float(COTES[pos["sortie"]][k]) > 0 else -1.0
        face = haut if s > 0 else bas
        if ref.solide is not None:
            # le dépassement se compte depuis la face de MATIÈRE que la tige traverse sur sa ligne, pas depuis la boîte
            # englobante : dans un bac (ouvert du côté de la sortie), c'est le fond. Run réel du 06/12 : entretoises
            # « traverse » d'un boîtier, dépassant de 10 mm, posées au-dessus de l'ouverture, sans rien rencontrer.
            segs = _segments_sur_axe(ref.solide, c, a, bas, haut)
            if segs:
                face = max(f for _, f in segs) if s > 0 else min(d for d, _ in segs)
        dep = pos.get("depassement_mm")
        dep = float(dep) if isinstance(dep, (int, float)) else L - (haut - bas)
        axial = face + s * dep - s * L / 2.0 + float((Rc @ dv) @ a)
    else:
        axial = float(c @ a)
    p.centre = c + a * (axial - float(c @ a))
    p.solide = solide_de_forme(p)


def _segments_sur_axe(solide, point, a, t0: float, t1: float) -> list[tuple[float, float]]:
    """Segments de matière du solide sur la droite (point, a), en abscisses le long de a."""
    b = boite_englobante(solide)
    grand = float(np.linalg.norm(b[1] - b[0])) + abs(t1 - t0) + 10.0
    o = np.asarray(point, dtype=float)
    s0 = float(o @ a)
    debut, fin = o + a * (min(t0, s0) - grand - s0), o + a * (max(t1, s0) + grand - s0)
    longueur = float(np.linalg.norm(fin - debut))
    hits = solide.ray_cast(tuple(map(float, debut)), tuple(map(float, fin)))
    abscisses = [float(debut @ a) + float(h.distance) * longueur for h in hits]
    if len(abscisses) % 2:
        sommets = np.asarray(solide.to_mesh64().vert_properties, dtype=float)[:, :3] @ a
        return [(float(sommets.min()), float(sommets.max()))]
    return [(abscisses[i], abscisses[i + 1]) for i in range(0, len(abscisses), 2)]


def _paroi_autour(solide, point, a, rayon_dans, stations: list[float], n_dir: int = 16) -> float:
    """Plus petite épaisseur de matière autour d'un alésage : rayons lancés depuis sa paroi, vers l'extérieur."""
    o = np.asarray(point, dtype=float)
    w0 = _radial(a)
    w1 = np.cross(a, w0)
    b = boite_englobante(solide)
    grand = float(np.linalg.norm(b[1] - b[0])) + 10.0
    mini = math.inf
    for s in stations:
        x0 = o + a * (s - float(o @ a))
        for i in range(n_dir):
            ang = 2.0 * math.pi * i / n_dir
            w = w0 * math.cos(ang) + w1 * math.sin(ang)
            depart = x0 + w * rayon_dans(w)
            hits = solide.ray_cast(tuple(map(float, depart)), tuple(map(float, depart + w * grand)))
            # dans la matière si la première face rencontrée est une sortie (normale dans le sens du rayon) ; la
            # parité du nombre d'impacts se trompe quand le rayon frôle une arête partagée par deux triangles
            sortie = bool(hits) and float(np.asarray(hits[0].normal, dtype=float) @ w) > 0.0
            mur = float(hits[0].distance) * grand if sortie else 0.0
            mini = min(mini, mur)
    return 0.0 if mini is math.inf else mini


def _dans_alesage_existant(t: Piece, q: Piece) -> bool:
    """Tige cylindrique coaxiale à l'alésage d'un composant acheté en tube (roue, roulement), qu'elle traverse sans
    toucher sa matière : elle le « rencontre » sans qu'on perce rien."""
    if q.origine != "achete" or q.forme != "tube" or t.forme != "cylindre" or t.solide is None or q.solide is None:
        return False
    a, k = _axe_tige(t)
    aq, kq = _axe_tige(q)
    if abs(abs(float(a @ aq)) - 1.0) > 1e-6 or float(t.dims[0]) > float(q.dims[1]) + 1e-9:
        return False
    dv = np.asarray(q.centre, dtype=float) - np.asarray(t.centre, dtype=float)
    if float(np.linalg.norm(dv - a * float(dv @ a))) > 0.05:
        return False
    return abs(float(dv @ a)) < (float(t.taille_locale()[k]) + float(q.taille_locale()[kq])) / 2.0 - 1e-6


def _portee_dans_alesage_existant(t: Piece, q: Piece, l: dict[str, Any], nature: str) -> dict[str, Any]:
    if nature not in ("tournant", "glissant"):
        raise ErreurConception(f"{t.id} dans l'alésage du composant acheté {q.id} : une liaison {l['type']} y exigerait un "
                               "usinage (taraudage, serrage) qu'on ne fait pas sur un achat — écris pivot ou glissiere")
    a, k = _axe_tige(t)
    aq, kq = _axe_tige(q)
    o = np.asarray(t.centre, dtype=float)
    L = float(t.taille_locale()[k])
    t0, t1 = float(o @ a) - L / 2.0, float(o @ a) + L / 2.0
    cq, Lq = float(np.asarray(q.centre, dtype=float) @ a), float(q.taille_locale()[kq])
    e, x = max(t0, cq - Lq / 2.0), min(t1, cq + Lq / 2.0)
    D, bore = float(t.dims[0]), float(q.dims[1])
    return {"tige": t.id, "piece": q.id, "liaison": l["id"], "type": l["type"], "nature": nature, "axe": a.tolist(),
            "point": o.tolist(), "intervalle_tige": [t0, t1], "intervalle_alesage": [e, x], "matiere": [[e, x]],
            "diametre_nominal_mm": D, "alesage_mm": round(bore, 4), "jeu_mm": round(bore - D, 4),
            "ajustement": {"nature": nature, "retenu_mm": round(bore - D, 4),
                           "origine": "alésage du fabricant du composant (rien n'est usiné dans un achat)"},
            "paroi_mesuree_mm": round((float(q.dims[0]) - bore) / 2.0, 2), "ligament_exige_mm": 0.0,
            "borgne": [False, False], "alesage_existant": True}


def _traversees(graphe: dict[str, Any], pieces: dict[str, Piece], decisions: list[dict[str, Any]]) -> None:
    """Pour chaque tige traversante : pièces rencontrées, liaison avec chacune, alésage percé au bon jeu."""
    from application.engineering_mates import ligament_min
    traversants = [p for p in pieces.values() if (p.position or {}).get("cote") == "traverse"]
    paires: dict[frozenset, tuple[Piece, Piece]] = {}
    for t in traversants:
        ref_ids = set(_membres_de(t.position.get("_contenant") or t.position["par_rapport_a"], pieces))
        bt = boite_englobante(t.solide)
        rencontrees = []
        for q in pieces.values():
            if q is t or q.est_quincaillerie or not _chevauchent(bt, boite_englobante(q.solide)):
                continue
            if volume(t.solide ^ q.solide) > TOL_PENETRATION_MM3 or _dans_alesage_existant(t, q):
                rencontrees.append(q)
        if not ref_ids & {q.id for q in rencontrees}:
            raise ErreurConception(f"{t.id} : placée « traverse » de {t.position['par_rapport_a']} mais ne la rencontre pas "
                                   "(décalage ou dépassement hors de la pièce) : corrige decalage_mm ou depassement_mm")
        for q in rencontrees:
            cle = frozenset((t.id, q.id))
            if cle in paires:
                # deux traversantes qui se croisent : la tige est celle qui se réfère à l'autre
                autre_t, autre_q = paires[cle]
                if (autre_t.position or {}).get("par_rapport_a") in (autre_q.id, autre_q.base_id):
                    continue
            paires[cle] = (t, q)
    for t, q in paires.values():
        ls = _liaisons_de_paire(graphe["liaisons"], t, q)
        admises = [l for l in ls if l["type"] in NATURE_PAR_LIAISON]
        autres = [l for l in ls if l["type"] not in NATURE_PAR_LIAISON]
        if autres:
            raise ErreurConception(
                f"{t.id} traverse {q.id} : une liaison {autres[0]['type']} ne convient pas à une pièce traversante ; écris "
                "pivot (elle y tourne), glissiere (elle y coulisse), helicoidale (vis dans un taraudage), emmanchement "
                "(serrée) ou colle")
        if not admises:
            raise ErreurConception(
                f"{t.id} traverse {q.id} sans liaison entre elles : ajoute une liaison pivot (elle y tourne), glissiere "
                f"(elle y coulisse), helicoidale (vis dans un taraudage), emmanchement (serrée) ou colle — ou décale {t.id} "
                f"pour qu'elle ne rencontre pas {q.id}")
        if len(admises) > 1:
            raise ErreurConception(f"{t.id} et {q.id} : une seule liaison par traversée "
                                   f"(reçu {', '.join(l['type'] for l in admises)})")
        l = admises[0]
        nature = NATURE_PAR_LIAISON[l["type"]]
        if _dans_alesage_existant(t, q):
            info = _portee_dans_alesage_existant(t, q, l, nature)
            t.traversees[q.id] = info
            q.traversees[t.id] = info
            l.setdefault("_traversees", []).append(info)
            decisions.append({"sujet": f"{t.id}/{q.id}",
                              "decision": f"{t.id} dans l'alésage Ø{info['alesage_mm']:g} du fabricant de {q.id} ({l['type']})",
                              "raison": f"composant acheté alésé : rien à percer ; jeu {info['jeu_mm']:+.3f} mm"})
            continue
        if q.origine == "achete":
            raise ErreurConception(f"{t.id} traverse le composant acheté {q.id}, qu'on ne perce pas : décris-le en tube "
                                   "(forme tube, son alésage existe) ou fais passer la tige ailleurs")
        if nature in ("tournant", "filete") and t.forme != "cylindre":
            raise ErreurConception(f"{t.id} doit être un cylindre pour tourner dans {q.id} ({l['type']})")
        if nature == "filete" and l.get("_vis") not in (t.id, t.base_id):
            raise ErreurConception(f"liaison {l['id']} : la vis est {l.get('_vis')}, mais c'est {t.id} qui traverse {q.id}")
        a, k = _axe_tige(t)
        o = np.asarray(t.centre, dtype=float)
        L = float(t.taille_locale()[k])
        t0, t1 = float(o @ a) - L / 2.0, float(o @ a) + L / 2.0
        segments = [(e, x) for e, x in _segments_sur_axe(q.solide, o, a, t0, t1) if x > t0 + 1e-6 and e < t1 - 1e-6]
        if not segments:
            sommets = np.asarray(q.solide.to_mesh64().vert_properties, dtype=float)[:, :3] @ a
            segments = [(max(float(sommets.min()), t0), min(float(sommets.max()), t1))]
        paroi_q = float(normes.PROCEDES[q.procede]["paroi_min"])
        b0, b1 = t0, t1
        borgne = [False, False]
        for e, x in segments:
            if e < t0 < x and e < t1 < x:
                raise ErreurConception(f"{t.id} est noyée dans {q.id} (ses deux bouts dans la matière) : impossible à monter ; "
                                       f"fais-la dépasser d'un côté (sortie, depassement_mm)")
            if nature == "filete" and (e < t0 < x or e < t1 < x):
                # un écrou de manœuvre est taraudé de part en part : la vis y avance ; un fond l'arrêterait au premier tour
                b0, b1 = min(b0, e - 1.0), max(b1, x + 1.0)
                decisions.append({"sujet": f"{t.id}/{q.id}", "decision": "taraudage débouchant",
                                  "raison": f"{t.id} finit dans {q.id}, mais une vis de manœuvre doit pouvoir y avancer"})
                continue
            if e < t0 < x:
                borgne[0] = True
                if t0 - e < paroi_q:
                    b0 = e - 1.0
                    borgne[0] = False
                    decisions.append({"sujet": f"{t.id}/{q.id}", "decision": "alésage débouchant",
                                      "raison": f"il ne resterait que {t0 - e:.1f} mm au fond (< {paroi_q:g} mm de paroi minimale)"})
            if e < t1 < x:
                borgne[1] = True
                if x - t1 < paroi_q:
                    b1 = x + 1.0
                    borgne[1] = False
                    decisions.append({"sujet": f"{t.id}/{q.id}", "decision": "alésage débouchant",
                                      "raison": f"il ne resterait que {x - t1:.1f} mm au fond (< {paroi_q:g} mm de paroi minimale)"})
        if nature == "filete":
            spec = l["_filetage"]
            jeu_rot = max(float(normes.PROCEDES[pp]["rotation"]) for pp in (t.procede, q.procede))
            j = 2.0 * spec["ac"] + jeu_rot
            detail = {"nature": nature, "filetage": spec["designation"], "norme": spec["norme"], "jeu_sommet_ac_mm": spec["ac"],
                      "jeu_rotation_procede_mm": jeu_rot, "retenu_mm": j,
                      "origine": "D4 = d + 2 ac (ISO 2904) plus le jeu de rotation du procédé ; filet cosmétique dans "
                                 "l'assemblage, filet réel dans le fichier du mécanisme"}
            d_nom = spec["d"]
        else:
            d_nom = float(t.dims[0]) if t.forme in ("cylindre", "tube") else float(
                min(np.delete(t.taille_locale(), k)))
            j, detail = jeu_fonctionnel(d_nom, nature, [t.procede, q.procede])
        if t.forme in ("cylindre", "tube"):
            r_b = (float(t.dims[0]) + j) / 2.0

            def rayon_dans(w, r_b=r_b):
                return r_b
            alesage = cylindre(r_b, b1 - b0, a, o + a * ((b0 + b1) / 2.0 - float(o @ a)))
        else:
            R = rotation_z(t.orientation_deg)[:3, :3]
            demi = t.taille_locale() / 2.0 + j / 2.0
            demi[k] = (b1 - b0) / 2.0

            def rayon_dans(w, R=R, demi=demi, k=k):
                loc = np.abs(R.T @ w)
                return min(float(demi[i] / loc[i]) for i in range(3) if i != k and loc[i] > 1e-9)
            centre_b = o + a * ((b0 + b1) / 2.0 - float(o @ a))
            alesage = boite(2.0 * demi).transform(matrice_vers_3x4(translation(centre_b) @ rotation_z(t.orientation_deg)))
            r_b = float(min(np.delete(demi, k)))
        lig = float(ligament_min(q, 2.0 * r_b))
        stations = []
        for e, x in segments:
            lo, hi = max(e, b0), min(x, b1)
            if hi - lo > 1.0:
                stations += [lo + 0.5, (lo + hi) / 2.0, hi - 0.5]
        mur = _paroi_autour(q.solide, o, a, rayon_dans, stations) if stations else 0.0
        if mur + 1e-6 < lig:
            raise ErreurConception(
                f"{t.id} traverse {q.id} : alésage Ø{2 * r_b:.2f} mm, il ne reste que {mur:.1f} mm de matière autour "
                f"(≥ {lig:.1f} mm exigés : paroi minimale du procédé ou proportion du diamètre, engineering_mates.ligament_min) : "
                f"agrandis {q.id}, éloigne l'axe de son bord (decalage_mm) ou réduis le diamètre de {t.id}",
                remede=remede_chape(q, o, a, r_b, lig))
        q.solide = q.solide - alesage
        info = {"tige": t.id, "piece": q.id, "liaison": l["id"], "type": l["type"], "nature": nature,
                "axe": a.tolist(), "point": o.tolist(), "intervalle_tige": [t0, t1], "intervalle_alesage": [b0, b1],
                "matiere": [[float(e), float(x)] for e, x in segments], "diametre_nominal_mm": d_nom,
                "alesage_mm": round(2.0 * r_b, 4), "jeu_mm": round(j, 4), "ajustement": detail,
                "paroi_mesuree_mm": round(mur, 2), "ligament_exige_mm": round(lig, 2), "borgne": borgne}
        t.traversees[q.id] = info
        q.traversees[t.id] = info
        l.setdefault("_traversees", []).append(info)
        decisions.append({"sujet": f"{t.id}/{q.id}",
                          "decision": f"alésage Ø{2 * r_b:.2f} mm ({'borgne' if any(borgne) else 'débouchant'}) pour "
                                      f"{l['type']}" + (f", {detail.get('ajustement')}" if detail.get("ajustement") else ""),
                          "raison": f"{t.id} traverse {q.id} ; jeu {j:+.3f} mm — {detail['origine']} ; paroi restante "
                                    f"{mur:.1f} mm ≥ {lig:.1f} mm"})


def interface_de_traversee(a: Piece, b: Piece, info: dict[str, Any]) -> Interface:
    """Portée d'un alésage : rectangle longueur en prise × diamètre, normale radiale, en contact."""
    from shapely.geometry import Polygon
    ax = np.asarray(info["axe"], dtype=float)
    o = np.asarray(info["point"], dtype=float)
    w = _radial(ax)
    n = w if a.id == info["piece"] else -w
    b0, b1 = info["intervalle_alesage"]
    lo = max(b0, min(e for e, _ in info["matiere"]))
    hi = min(b1, max(x for _, x in info["matiere"]))
    if hi <= lo:
        lo, hi = b0, b1
    m = np.cross(n, ax)
    origine = o + ax * (lo - float(o @ ax))
    e1, e2 = base_plan(n)
    r = info["alesage_mm"] / 2.0
    coins = [origine + m * (-r), origine + m * r, origine + ax * (hi - lo) + m * r, origine + ax * (hi - lo) - m * r]
    poly = Polygon([(float((q - origine) @ e1), float((q - origine) @ e2)) for q in coins]).buffer(0)
    return Interface(a=a.id, b=b.id, normale=n, origine=origine, e1=e1, e2=e2, polygone=poly, ecart=0.0,
                     face_a=poly, face_b=poly)


def couronnes_rayonnantes(graphe: dict[str, Any], decisions: list[dict[str, Any]]) -> None:
    """Pièces identiques déclarées rayonnantes (« radial ») contre les flancs d'un même centre, nommées une à une
    (bras avant gauche, avant droit…) : une COURONNE régulière, comme un motif polaire.

    Posées telles quelles, chacune pointe selon la normale de son flanc : deux bras du même flanc sont parallèles
    (cadre en H) et leurs bouts restent à l'écartement du flanc, quelle que soit leur longueur. Rayonner, c'est
    partir du centre : chaque pièce prend l'angle de la couronne régulière de n pièces (360/n) le plus proche de
    son rayon lu (du centre vers son point d'attache : flanc et alignement), l'ordre autour du centre étant gardé.
    La couronne est ensuite traitée comme un motif polaire (pose sur la face, rayon intérieur, écartement des
    pièces tournantes qu'elle porte)."""
    groupes: dict[tuple, list[dict[str, Any]]] = {}
    for d in graphe["pieces"]:
        pos = d.get("position") or {}
        if d.get("_motif_angle") is not None or not isinstance(pos.get("radial"), dict) \
                or pos.get("cote") not in ("gauche", "droite", "avant", "arriere") or pos.get("orientation_deg"):
            continue
        centre = pos.get("centre_sur") or pos.get("par_rapport_a")
        groupes.setdefault((centre, d["forme"], tuple(d["dims"])), []).append(d)
    for (centre, _f, _dims), membres in groupes.items():
        n = len(membres)
        if n < 2:
            continue
        rayons = []
        for d in membres:
            pos = d["position"]
            normale = COTES[pos["cote"]][:2].copy()
            tangente = np.array([-normale[1], normale[0]])
            al = pos.get("alignement") or {}
            if isinstance(al, dict) and "axe" in al:
                al = {str(al["axe"]).lower(): next((al[k] for k in ("valeur", "bord", "type", "sens", "cote") if k in al), None)}
            s = 0.0
            for axe, valeur in (al.items() if isinstance(al, dict) else []):
                if axe in ("x", "y") and abs(tangente["xy".index(axe)]) > 0.5:
                    v = _slug(str(valeur))
                    signe = 1.0 if v in ("max", "arriere", "droite") else (-1.0 if v in ("min", "avant", "gauche") else 0.0)
                    s = signe * float(np.sign(tangente["xy".index(axe)]))
            r = normale + 0.5 * s * tangente
            rayons.append(math.degrees(math.atan2(r[1], r[0])) % 360.0)
        ordre = sorted(range(n), key=lambda i: rayons[i])
        pas = 360.0 / n
        # décalage commun de la couronne : moyenne circulaire des écarts au pas régulier, ordre gardé
        ecarts = [math.radians(rayons[i] - k * pas) for k, i in enumerate(ordre)]
        depart = math.degrees(math.atan2(sum(math.sin(e) for e in ecarts), sum(math.cos(e) for e in ecarts))) % 360.0
        angles = {}
        for k, i in enumerate(ordre):
            d = membres[i]
            angle = (depart + k * pas) % 360.0
            d["_motif_angle"] = angle
            d["_motif_nombre"] = n
            d["_couronne"] = centre
            angles[d["id"]] = round(angle, 1)
        decisions.append({"sujet": centre, "decision": f"{n} pièces rayonnantes en couronne régulière autour de {centre} : "
                                                       + ", ".join(f"{k} {v:g}°" for k, v in angles.items()),
                          "raison": "déclarées rayonnantes contre ses flancs : chacune part du centre à l'angle régulier "
                                    "le plus proche de son rayon lu (flanc et alignement), au lieu d'être parallèle à la "
                                    "normale de son flanc"})


# --------------------------------------------------------------------------- pivot sur arbre (roue, roulement, disque)

LETTRE_DU_COTE = {"gauche": "x", "droite": "x", "avant": "y", "arriere": "y", "dessus": "z", "dessous": "z"}


def _etendue_selon(d: dict[str, Any], lettre: str) -> float | None:
    """Épaisseur d'une pièce du graphe le long d'un de ses axes locaux (None pour une forme sans réponse simple)."""
    if d["forme"] in ("cylindre", "tube"):
        return float(d["dims"][-1] if d.get("axe", "z") == lettre else d["dims"][0])
    if d["forme"] in ("bloc", "bac"):
        return float(d["dims"]["xyz".index(lettre)])
    return None


def _axe_dans_repere_porteur(d: dict[str, Any]) -> str:
    """Axe d'une pièce tournante exprimé dans le repère de sa référence (un quart de tour échange x et y)."""
    lettre = d.get("axe", "z")
    quarts = int(round(float((d.get("position") or {}).get("orientation_deg") or 0.0) / 90.0)) % 2
    if quarts and lettre in ("x", "y"):
        lettre = "y" if lettre == "x" else "x"
    return lettre


def tailles_des_designations(graphe: dict[str, Any], decisions: list[dict[str, Any]]) -> None:
    """Le diamètre d'une pièce tournante du commerce suit sa désignation (« 10x4.5 » = hélice de 10 pouces, 254 mm).

    Observé sur les runs réels du drone (05/12, tours 1 des runs 2, 3 et 4) : le modèle choisit une hélice « 10x4.5 »
    et écrit 100 mm de diamètre. Une désignation du commerce est un fait sur la pièce, la cote écrite à côté une
    approximation. Quand la DEMANDE ne fixe aucune taille, la cote est donc ramenée au diamètre que la désignation
    annonce (le plus proche s'il y en a plusieurs), décision écrite comme une hypothèse. Si la demande fixe une
    taille, rien n'est changé : la contradiction reste un écart renvoyé au modèle (ecarts_de_conception)."""
    from application.engineering_composants import TOURNANTES, diametres_de_taille, taille_imposee
    demande = graphe.get("demande") or ""
    faites: set[str] = set()
    for d in graphe["pieces"]:
        cat = d.get("categorie")
        dims = d.get("dims") or []
        if cat not in TOURNANTES or not dims or taille_imposee(cat, demande):
            continue
        designee = taille_imposee(cat, "", d.get("nom"), d.get("reference"), d.get("fonction"))
        annonces = diametres_de_taille(designee) if designee else []
        lu = float(dims[0])
        if not annonces or any(abs(x - lu) <= 0.15 * x for x in annonces):
            continue
        nouveau = round(min(annonces, key=lambda x: abs(x - lu)), 1)
        dims[0] = nouveau
        base = d.get("base_id") or d["id"]
        if base not in faites:
            faites.add(base)
            texte = f"hypothèse : diamètre de {base} pris de sa désignation « {designee} » : {nouveau:g} mm (lu {lu:g} mm)"
            decisions.append({"sujet": base, "decision": texte, "hypothese": True,
                              "raison": "une désignation du commerce fixe le diamètre ; la demande n'en fixe aucun"})
            graphe.setdefault("hypotheses", []).append(texte)


def arbres_des_pivots(graphe: dict[str, Any], decisions: list[dict[str, Any]]) -> None:
    """Une pièce ronde qui tourne (pivot) sur la pièce contre laquelle elle est posée, sans tige déclarée, tourne sur
    un ARBRE : le moteur le crée, emmanché dans le porteur et sortant par la face où la pièce est posée, la pièce
    centrée sur lui, et choisit l'arrêt axial en bout d'arbre selon ce qui tourne.

    - composant du commerce (engineering_composants.SUR_AXE) : il arrive avec l'alésage de son fabricant (tube) ;
      une roue est retenue par un écrou autofreiné ISO 10511 sur rondelle ISO 7089, un roulement par un anneau
      élastique DIN 471 dans une gorge de l'arbre ;
    - pièce fabriquée (disque, poulie, volant) : percée au jeu tournant, retenue par une goupille ISO 2338 transversale.

    Dans tous les cas une rondelle d'appui sépare la pièce de la face du porteur, avec le jeu axial du procédé : la
    pièce frotte sur la rondelle, jamais sur le porteur. Sans cette loi, un pivot sans tige devenait une charnière
    posée sur un bord, ce qui n'a pas de sens pour une roue."""
    from application.engineering_composants import SUR_AXE, arbre_de_rotation
    donnees = {d["id"]: d for d in graphe["pieces"]}
    traversees = {frozenset((d["id"], (d.get("position") or {}).get("par_rapport_a"))) for d in graphe["pieces"]
                  if (d.get("position") or {}).get("cote") == "traverse"}
    ids_liaisons = {l["id"] for l in graphe["liaisons"]}
    for l in list(graphe["liaisons"]):
        if l["type"] != "pivot" or l.get("_arret_bout") or len(l["entre"]) != 2:
            continue
        a, b = l["entre"]
        if a not in donnees or b not in donnees or frozenset((a, b)) in traversees:
            continue
        tournant = porteur = None
        for r, p_ in ((a, b), (b, a)):
            dr = donnees[r]
            pos = dr.get("position") or {}
            if pos.get("par_rapport_a") == p_ and pos.get("cote") in LETTRE_DU_COTE and dr["forme"] in ("cylindre", "tube") \
                    and not pos.get("centre_sur") and (dr["origine"] == "fabrique" or dr.get("categorie") in SUR_AXE):
                tournant, porteur = dr, donnees[p_]
                break
        if tournant is None:
            continue
        pos = tournant["position"]
        cote = pos["cote"]
        lettre = LETTRE_DU_COTE[cote]
        if _axe_dans_repere_porteur(tournant) != lettre or (l.get("axe") and l["axe"] != lettre):
            if tournant.get("categorie") in SUR_AXE:
                raise ErreurConception(
                    f"{tournant['id']} tourne (pivot) sur {porteur['id']}, mais son axe ({tournant.get('axe', 'z')}) ne "
                    f"traverse pas la face « {cote} » contre laquelle elle est posée : pose-la contre la face que son axe "
                    f"traverse ({', '.join(c for c, x in LETTRE_DU_COTE.items() if x == tournant.get('axe', 'z'))})")
            continue                       # pièce fabriquée posée de chant : un pivot de bord (charnière)
        if porteur["origine"] == "achete":
            raise ErreurConception(f"{tournant['id']} tourne sur le composant acheté {porteur['id']}, qu'on ne perce pas "
                                   "pour y emmancher un arbre : porte-la par une pièce fabriquée (porte-moyeu, palier)")
        T = _etendue_selon(porteur, lettre)
        if T is None:
            continue
        cat = tournant.get("categorie")
        d, regle = arbre_de_rotation(cat, tournant["forme"], tournant["dims"])
        W = float(tournant["dims"][-1])
        procedes = ["usinage", tournant["procede"]]
        jeu_ax = max(float(normes.PROCEDES[pp]["axial"]) for pp in procedes)
        rondelle = normes.ISO7089.get(d)
        h_r = float(rondelle[2]) if rondelle else 0.0
        arret = SUR_AXE.get(cat, "goupille")
        if arret == "ecrou":
            s_e, m_e = normes.ISO10511[d]
            apres = jeu_ax + h_r + m_e + max(1.0, 0.3 * d)
            texte_arret = f"écrou autofreiné ISO 10511 M{normes.format_mm(d)} sur rondelle ISO 7089"
        elif arret == "circlip":
            if d not in normes.DIN471:
                raise ErreurConception(f"{tournant['id']} : aucun anneau élastique DIN 471 pour un arbre Ø{d:g}")
            _d2, m_g, _s = normes.DIN471[d]
            apres = jeu_ax + m_g + max(1.5 * m_g, 1.0)
            texte_arret = f"anneau élastique DIN 471 {normes.format_mm(d)}×{normes.format_mm(_s)}"
        else:
            d_g = next((x for x in sorted(normes.ISO2338) if x >= 0.25 * d), max(normes.ISO2338))
            apres = jeu_ax + h_r + d_g + max(d_g, 1.5)
            texte_arret = f"goupille ISO 2338 Ø{normes.format_mm(d_g)} transversale"
        j_tour, _ = jeu_fonctionnel(d, "tournant", procedes)
        ecart = h_r + jeu_ax
        depasse = round(ecart + W + apres, 2)
        aid = f"arbre_{tournant['id']}"[:60]
        while aid in donnees:
            aid = aid + "_"
        signe = float(COTES[cote]["xyz".index(lettre)])
        donnees[aid] = {"id": aid, "nom": f"Arbre de {tournant['nom']}"[:80], "fonction": f"porter {tournant['nom']} en rotation",
                        "forme": "cylindre", "dims": [float(d), round(T + depasse, 2)], "matiere": "acier",
                        "procede": "usinage", "origine": "fabrique", "reference": "", "axe": lettre,
                        "position": {"par_rapport_a": porteur["id"], "cote": "traverse", "axe": lettre, "sortie": cote,
                                     "depassement_mm": depasse}}
        graphe["pieces"].append(donnees[aid])
        if tournant["origine"] == "achete" and tournant["forme"] == "cylindre":
            # le composant arrive alésé par son fabricant pour cet arbre : son enveloppe devient un tube
            tournant["forme"] = "tube"
            tournant["dims"] = [float(tournant["dims"][0]), round(d + j_tour, 3), W]
        # centrée sur l'arbre dans le plan de la face, écartée de la rondelle d'appui et du jeu axial
        plan = [x for x in "xyz" if x != lettre]
        ancien = pos.get("alignement")
        pos["alignement"] = {x: "centre" for x in plan}
        dv = list(pos.get("decalage_mm") or [0.0, 0.0, 0.0]) + [0.0, 0.0, 0.0]
        dv = [0.0 if x in plan else float(dv[i]) for i, x in enumerate("xyz")]
        dv["xyz".index(lettre)] += signe * ecart
        pos["decalage_mm"] = dv
        eid = f"{aid}_{porteur['id']}"[:60]
        while eid in ids_liaisons:
            eid = eid + "_"
        ids_liaisons.add(eid)
        graphe["liaisons"].append({"id": eid, "type": "emmanchement", "entre": [aid, porteur["id"]], "demontable": False,
                                   "justification": f"arbre de {tournant['id']} emmanché dans son porteur"})
        l["entre"] = [aid, tournant["id"]]
        l["_arret_bout"] = {"type": arret, "porteur": porteur["id"], "rondelle": d if rondelle else None,
                            "jeu_axial_mm": jeu_ax, "liaison_appui": eid}
        decisions.append({"sujet": l["id"], "decision": f"{tournant['id']} tourne sur un arbre acier Ø{d:g} emmanché dans "
                                                        f"{porteur['id']}, arrêté par {texte_arret}",
                          "raison": f"pivot sans tige déclarée entre une pièce ronde et la face de {porteur['id']} que son "
                                    f"axe traverse : arbre Ø{d:g} ({regle}) ; rondelle d'appui contre {porteur['id']} et "
                                    f"jeu axial {jeu_ax:g} mm (procédé) ; "
                                    + ("alésage du fabricant au jeu tournant " f"{j_tour:+.2f} mm ; " if tournant["origine"] == "achete" else "")
                                    + ("centrage imposé par l'arbre (alignement lu : " f"{ancien}) ; " if ancien else "")
                                    + "une charnière de bord n'a pas de sens pour une pièce qui tourne sur son axe"})


# --------------------------------------------------------------------------- arrêt axial d'un pivot

def _anneau(r_in: float, r_out: float, s0: float, s1: float, a, o):
    """Anneau d'axe a entre les abscisses s0 et s1 (le long de a), autour de la droite (o, a)."""
    o = np.asarray(o, dtype=float)
    p0, p1 = o + a * (min(s0, s1) - float(o @ a)), o + a * (max(s0, s1) - float(o @ a))
    from application.engineering_mates import cyl_entre
    return cyl_entre(p0, p1, r_out) - cyl_entre(p0 - a * 0.5, p1 + a * 0.5, r_in)


def _arret_en_bout(l: dict[str, Any], pieces: dict[str, Piece], decisions: list[dict[str, Any]]) -> None:
    """Arrêt axial d'une pièce qui tourne sur un arbre fixe (posé par `arbres_des_pivots`) : rondelle d'appui contre le
    porteur, et en bout d'arbre l'organe que la catégorie appelle (écrou autofreiné, anneau élastique ou goupille)."""
    from application.engineering_mates import ligament_min
    spec = l["_arret_bout"]
    info = l["_traversees"][0]
    t, q = pieces[info["tige"]], pieces[info["piece"]]
    porteur = pieces[spec["porteur"]]
    a = np.asarray(info["axe"], dtype=float)
    o = np.asarray(info["point"], dtype=float)
    e = min(s for s, _ in info["matiere"])
    x = max(s for _, s in info["matiere"])
    sortant = 1.0 if float(np.asarray(porteur.centre, dtype=float) @ a) < e else -1.0
    u = a * sortant                                         # du porteur vers le bout libre de l'arbre
    face = x if sortant > 0 else e                          # face extérieure de la pièce qui tourne
    face_porteur = sortant * projection_max(porteur, u)     # face du porteur d'où sort l'arbre
    t0, t1 = info["intervalle_tige"]
    bout = t1 if sortant > 0 else t0
    D = float(t.dims[0])
    jeu = float(spec["jeu_axial_mm"])
    articles: list[dict[str, Any]] = []
    sur_arbre: list[Any] = []
    minces: list[float] = []
    if spec.get("rondelle"):
        d1, d2, h = normes.ISO7089[spec["rondelle"]]
        for nom, s0, liaison_r, rang in (("appui", face_porteur, spec["liaison_appui"], 0),
                                         ("exterieure", face + sortant * jeu, l["id"], 0)):
            if nom == "exterieure" and spec["type"] == "circlip":
                continue
            solide = _anneau(d1 / 2.0, d2 / 2.0, s0, s0 + sortant * h, a, o)
            art_r = {"norme": "ISO 7089", "d": spec["rondelle"], "longueur": None,
                     "designation": f"rondelle plate ISO 7089 – {normes.format_mm(spec['rondelle'])} – acier"}
            articles.append({"suffixe": f"rondelle_{nom}", "nom": f"rondelle {'d’appui' if nom == 'appui' else 'extérieure'}",
                             "solide": solide, "article": art_r, "liaison": liaison_r, "rang": rang})
            sur_arbre.append(solide)
            minces.append(h)
        h_r = h
    else:
        h_r = 0.0
    if spec["type"] == "ecrou":
        s_e, m_e = normes.ISO10511[spec["rondelle"] or D]
        s0 = face + sortant * (jeu + h_r)
        c = o + a * (s0 + sortant * m_e / 2.0 - float(o @ a))
        ecrou = prisme_hexagonal(s_e, m_e, a, c) - cylindre(D / 2.0, m_e + 2.0, a, c)
        reste = sortant * (bout - (s0 + sortant * m_e))
        if reste < -1e-6:
            raise ErreurConception(f"pivot {l['id']} : {t.id} ne dépasse pas de l'écrou d'arrêt ({reste:.1f} mm)")
        articles.append({"suffixe": "ecrou", "nom": f"écrou autofreiné M{normes.format_mm(D)}", "solide": ecrou,
                         "article": {"norme": "ISO 10511", "d": D, "longueur": None,
                                     "designation": f"écrou hexagonal bas autofreiné ISO 10511 – M{normes.format_mm(D)} – acier"},
                         "liaison": l["id"], "rang": 1})
        sur_arbre.append(ecrou)
        minces.append(m_e)
        texte = (f"écrou autofreiné ISO 10511 M{normes.format_mm(D)} (s {s_e:g}, m {m_e:g}) sur rondelle, filet "
                 f"cosmétique en bout d'arbre ({reste:.1f} mm de saillie)")
        etape = f"Visser l'écrou autofreiné M{normes.format_mm(D)} sur sa rondelle, sans bloquer la rotation."
    elif spec["type"] == "circlip":
        d2g, m_g, s_a = normes.DIN471[D]
        g0 = face + sortant * jeu
        g1 = g0 + sortant * m_g
        n = sortant * (bout - g1)
        if n < 1.5 * m_g - 1e-6:
            raise ErreurConception(f"pivot {l['id']} : il ne reste que {n:.1f} mm d'arbre après la gorge DIN 471 "
                                   f"(≥ {1.5 * m_g:.1f} exigés) : allonge {t.id}")
        gorge = _anneau(d2g / 2.0, D / 2.0 + 1.0, g0, g1, a, o)
        t.solide = t.solide - gorge
        b = 0.15 * D + 0.6                                  # section radiale du dessin (encombrement, non normative)
        r_ext = D / 2.0 + b
        if r_ext >= float(q.dims[0]) / 2.0:
            raise ErreurConception(f"pivot {l['id']} : l'anneau DIN 471 Ø{2 * r_ext:.1f} déborde de {q.id}")
        anneau = _anneau(d2g / 2.0, r_ext, g0, g0 + sortant * s_a, a, o)
        w = _radial(a)
        ouverture = cylindre(0.12 * D + 0.3, 4.0 * s_a + 2.0, a, o + a * (g0 - float(o @ a)) + w * (D / 2.0 + b / 2.0))
        anneau = anneau - ouverture                     # un anneau élastique est ouvert
        articles.append({"suffixe": "circlip", "nom": f"anneau élastique {normes.format_mm(D)}", "solide": anneau,
                         "article": {"norme": "DIN 471", "d": D, "longueur": None,
                                     "designation": f"anneau élastique pour arbre DIN 471 – {normes.format_mm(D)}×{normes.format_mm(s_a)} – acier ressort"},
                         "liaison": l["id"], "rang": 1})
        sur_arbre.append(anneau)
        minces.append(s_a)
        texte = (f"anneau élastique DIN 471 {normes.format_mm(D)}×{normes.format_mm(s_a)} dans une gorge Ø{d2g:g}×{m_g:g} mm, "
                 f"{n:.1f} mm d'arbre au-delà")
        etape = f"Clipser l'anneau élastique DIN 471 {normes.format_mm(D)} dans sa gorge à la pince."
    else:
        candidats = [d for d in sorted(normes.ISO2338) if (D - d) / 2.0 >= ligament_min(t, d)]
        if not candidats:
            raise ErreurConception(f"pivot {l['id']} : {t.id} (Ø{D:g}) trop fine pour une goupille d'arrêt ISO 2338")
        d_g = next((d for d in candidats if d >= 0.25 * D), candidats[-1])
        L_g = normes.longueur_normalisee(normes.SERIE_GOUPILLES, D + 2.0 * d_g, None, normes.ISO2338[d_g])
        if L_g is None:
            raise ErreurConception(f"pivot {l['id']} : aucune goupille ISO 2338 Ø{d_g:g} assez longue pour Ø{D:g}")
        s_g = face + sortant * (jeu + h_r + d_g / 2.0)
        reste = sortant * (bout - s_g) - d_g / 2.0
        lig_g = float(ligament_min(t, d_g))
        if reste < lig_g - 1e-6:
            raise ErreurConception(f"pivot {l['id']} : {t.id} ne dépasse pas assez pour sa goupille d'arrêt "
                                   f"({reste:.1f} mm au-delà du trou, ≥ {lig_g:.1f} exigés) : allonge {t.id}")
        w = _radial(a)
        c_g = o + a * (s_g - float(o @ a))
        serrage = float(normes.PROCEDES[t.procede]["serrage"])
        goupille = cylindre(d_g / 2.0, float(L_g), w, c_g)
        t.solide = t.solide - cylindre((d_g - serrage) / 2.0, D + 2.0, w, c_g)
        articles.append({"suffixe": "goupille", "nom": f"goupille d'arrêt Ø{d_g:g}×{L_g}", "solide": goupille,
                         "article": {"norme": "ISO 2338", "d": d_g, "longueur": L_g,
                                     "designation": f"goupille cylindrique ISO 2338 – {normes.format_mm(d_g)} m6 × {L_g} – acier (arrêt axial)"},
                         "liaison": l["id"], "rang": 1, "approche": w.tolist(), "serrage": True})
        sur_arbre.append(goupille)
        minces.append(d_g)
        texte = f"goupille ISO 2338 Ø{normes.format_mm(d_g)}×{L_g} en travers de l'arbre, sur rondelle"
        etape = f"Enfoncer la goupille d'arrêt Ø{d_g:g} en travers de {t.nom}."
    l["_arret"] = {"type": spec["type"], "articles": articles, "solides_corps": sur_arbre, "d": min(minces),
                   "jeu_axial_mm": jeu, "approche": u.tolist(), "etape": etape, "texte": texte}
    l["_unilateral"] = False
    decisions.append({"sujet": l["id"], "decision": f"arrêt axial en bout d'arbre : {texte}",
                      "raison": f"{q.id} tourne sur {t.id}, fixe dans {porteur.id} ; il appuie d'un côté sur la rondelle "
                                f"contre {porteur.id}, de l'autre sur l'arrêt, avec {jeu:g} mm de jeu axial"})


def _arrets_axiaux(graphe: dict[str, Any], pieces: dict[str, Piece], decisions: list[dict[str, Any]]) -> None:
    """Un pivot à arrêt axial : épaulement contre une face de la pièce, goupille ISO 2338 transversale contre l'autre.

    L'épaulement est du côté où la tige ne traverse rien d'autre (il ne pourrait pas passer dans les autres
    alésages au montage) ; la goupille, posée après, retient de l'autre côté avec le jeu axial du procédé."""
    from application.engineering_mates import ligament_min
    for l in graphe["liaisons"]:
        if l["type"] != "pivot" or not l.get("_traversees"):
            continue
        if l.get("_arret_bout"):
            _arret_en_bout(l, pieces, decisions)
            continue
        info = l["_traversees"][0]
        t, q = pieces[info["tige"]], pieces[info["piece"]]
        if l.get("arret_axial") is False or any(info["borgne"]):
            l["_arret"] = None
            l["_unilateral"] = any(info["borgne"])
            if any(info["borgne"]):
                decisions.append({"sujet": l["id"], "decision": "pivot sans goupille d'arrêt : la tige pousse par le fond de l'alésage",
                                  "raison": f"{t.id} finit dans {q.id} (alésage borgne) ; l'entraînement n'agit qu'en poussée"})
            continue
        a = np.asarray(info["axe"], dtype=float)
        o = np.asarray(info["point"], dtype=float)
        t0, t1 = info["intervalle_tige"]
        e = min(s for s, _ in info["matiere"])
        x = max(s for _, s in info["matiere"])
        autres = []
        for inf in t.traversees.values():
            if inf is info:
                continue
            if inf["tige"] == t.id:
                autres.append(sum(inf["intervalle_alesage"]) / 2.0)
            else:
                autres.append(float(np.asarray(inf["point"], dtype=float) @ a))
        if autres and all(m > x for m in autres):
            cote = -1
        elif autres and all(m < e for m in autres):
            cote = 1
        elif not autres:
            cote = -1 if (e - t0) >= (t1 - x) else 1
        else:
            raise ErreurConception(f"pivot {l['id']} : {t.id} traverse d'autres pièces des deux côtés de {q.id} ; un épaulement "
                                   "d'arrêt ne pourrait pas passer au montage — déclare arret_axial false (la tige pousse) "
                                   "ou réorganise les pièces")
        D = float(t.dims[0])
        lig = float(ligament_min(t, D))
        ep = lig
        D_c = D + 2.0 * lig
        face_ep = e if cote < 0 else x
        if (face_ep - t0 if cote < 0 else t1 - face_ep) < ep - 1e-6:
            raise ErreurConception(f"pivot {l['id']} : {t.id} ne dépasse de {q.id} que de "
                                   f"{(face_ep - t0 if cote < 0 else t1 - face_ep):.1f} mm côté épaulement ; l'épaulement "
                                   f"d'arrêt en exige {ep:.1f} (allonge {t.id} : depassement_mm)")
        c_ep = o + a * (face_ep + cote * ep / 2.0 - float(o @ a))
        collet = cylindre(D_c / 2.0, ep, a, c_ep)
        jeu_ax = max(float(normes.PROCEDES[pp]["axial"]) for pp in (t.procede, q.procede))
        candidats = [d for d in sorted(normes.ISO2338) if (D - d) / 2.0 >= ligament_min(t, d)]
        if not candidats:
            raise ErreurConception(f"pivot {l['id']} : {t.id} (Ø{D:g}) trop fine pour une goupille d'arrêt ISO 2338")
        d_g = next((d for d in candidats if d >= 0.25 * D), candidats[-1])
        L_g = normes.longueur_normalisee(normes.SERIE_GOUPILLES, D + 2.0 * d_g, None, normes.ISO2338[d_g])
        if L_g is None:
            raise ErreurConception(f"pivot {l['id']} : aucune goupille ISO 2338 Ø{d_g:g} assez longue pour Ø{D:g}")
        face_g = x if cote < 0 else e
        s_g = face_g - cote * (jeu_ax + d_g / 2.0)
        reste = (t1 - (s_g + d_g / 2.0)) if cote < 0 else ((s_g - d_g / 2.0) - t0)
        lig_g = float(ligament_min(t, d_g))
        if reste < lig_g - 1e-6:
            raise ErreurConception(f"pivot {l['id']} : {t.id} ne dépasse pas assez de {q.id} pour sa goupille d'arrêt "
                                   f"({reste:.1f} mm au-delà du trou, ≥ {lig_g:.1f} exigés) : allonge {t.id}")
        w = _radial(a)
        c_g = o + a * (s_g - float(o @ a))
        serrage = float(normes.PROCEDES[t.procede]["serrage"])
        goupille = cylindre(d_g / 2.0, float(L_g), w, c_g)
        trou = cylindre((d_g - serrage) / 2.0, D + 2.0, w, c_g)
        t.solide = (t.solide + collet) - trou
        tau = float(normes.MATIERES["acier"]["cisaillement"])
        capacite = 2.0 * math.pi * d_g ** 2 / 4.0 * tau
        l["_arret"] = {"goupille": goupille, "d": d_g, "L": int(L_g), "direction": w.tolist(), "centre": c_g.tolist(),
                       "serrage_mm": serrage, "jeu_axial_mm": jeu_ax, "epaulement_mm": [round(D_c, 2), round(ep, 2)],
                       "cote_epaulement": cote, "double_cisaillement_N": round(capacite, 0)}
        decisions.append({"sujet": l["id"], "decision": f"arrêt axial : épaulement Ø{D_c:.1f}×{ep:.1f} et goupille ISO 2338 "
                                                        f"Ø{normes.format_mm(d_g)}×{L_g}",
                          "raison": f"épaulement côté {'−' if cote < 0 else '+'} (la tige ne traverse rien d'autre de ce côté) ; "
                                    f"portée et épaisseur = ligament minimal ({lig:.1f} mm) ; goupille Ø ≈ D/4 laissant "
                                    f"{(D - d_g) / 2:.1f} mm de matière de chaque côté ; jeu axial {jeu_ax:g} mm ; "
                                    f"double cisaillement ≈ {capacite:.0f} N (acier, estimation)"})


# --------------------------------------------------------------------------- chaîne cinématique

def _corps(graphe: dict[str, Any], pieces: dict[str, Piece], avec_quincaillerie: bool = False) -> dict[str, str]:
    """Corps rigides : pièces unies par toute liaison qui n'est ni un mouvement, ni une articulation, ni une fermeture."""
    parent = {p: p for p in pieces}

    def trouver(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for l in graphe["liaisons"]:
        if l["type"] in LIAISONS_NON_RIGIDES:
            continue
        membres = [m for e in l["entre"] for m in _membres_de(e, pieces)]
        for m in membres[1:]:
            ra, rb = trouver(membres[0]), trouver(m)
            if ra != rb:
                parent[rb] = ra
    for p in pieces.values():
        if avec_quincaillerie and p.est_quincaillerie and p.hote in pieces:
            ra, rb = trouver(p.hote), trouver(p.id)
            if ra != rb:
                parent[rb] = ra
    return {p: trouver(p) for p in pieces}


def _paire_de(l: dict[str, Any], pieces: dict[str, Piece]) -> tuple[str, str]:
    if l.get("_traversees"):
        inf = l["_traversees"][0]
        ordre = [inf["piece"], inf["tige"]]
        if l["entre"][0] in (inf["tige"], pieces[inf["tige"]].base_id):
            ordre.reverse()
        return ordre[0], ordre[1]
    ma, mb = _membres_de(l["entre"][0], pieces), _membres_de(l["entre"][1], pieces)
    for x in ma:
        for y in mb:
            itf = interface_principale(pieces[x], pieces[y])
            if itf is not None and itf.ecart <= 1e-3:
                return x, y
    return ma[0], mb[0]


def _transformation(u: np.ndarray, s: float, theta_deg: float, ligne) -> np.ndarray:
    M = translation(u * s)
    if abs(theta_deg) > 1e-12:
        M = M @ rotation_axe(u, math.radians(theta_deg), ligne)
    return M


def _boite_deplacee(b: np.ndarray, M: np.ndarray) -> np.ndarray:
    coins = np.array([[b[i][0], b[j][1], b[k][2]] for i in (0, 1) for j in (0, 1) for k in (0, 1)])
    c = coins @ M[:3, :3].T + M[:3, 3]
    return np.array([c.min(axis=0), c.max(axis=0)])


class _Balayage:
    """Solides par corps et mouvement linéaire de chaque corps en fonction d'un pilote : s = S·d, θ = Θ·d."""

    def __init__(self, solides: dict[str, Any], fixes, mouvements: dict[str, tuple[float, float, np.ndarray]], u,
                 noms: dict[str, str]):
        self.solides = solides
        self.u = np.asarray(u, dtype=float)
        self.mouvements = {b: m for b, m in mouvements.items() if abs(m[0]) > 1e-12 or abs(m[1]) > 1e-12}
        # `fixes` : liste (nom, solide) des pièces hors de la chaîne ; les corps de la chaîne qui ne bougent pas s'y ajoutent
        self.fixes = list(fixes) + [(noms[b], s) for b, s in solides.items() if b not in self.mouvements]
        self.fixe = union([s for _, s in self.fixes])
        self.noms = noms
        self.boites = {b: boite_englobante(s) for b, s in solides.items() if not s.is_empty()}
        self.boite_fixe = boite_englobante(self.fixe) if not self.fixe.is_empty() else None
        mobiles = list(self.mouvements)
        self.paires = [(b, None) for b in mobiles] + [
            (x, y) for i, x in enumerate(mobiles) for y in mobiles[i + 1:]
            if abs(self.mouvements[x][0] - self.mouvements[y][0]) > 1e-12 or abs(self.mouvements[x][1] - self.mouvements[y][1]) > 1e-12]
        self.repos = {pa: self._volume(pa, 0.0) for pa in self.paires}

    def M(self, b, d):
        S, T, ligne = self.mouvements[b]
        return _transformation(self.u, S * d, T * d, ligne)

    def _volume(self, paire, d) -> float:
        x, y = paire
        Mx = self.M(x, d)
        bx = _boite_deplacee(self.boites[x], Mx)
        if y is None:
            if self.boite_fixe is None or not _chevauchent(bx, self.boite_fixe):
                return 0.0
            return volume(self.solides[x].transform(matrice_vers_3x4(Mx)) ^ self.fixe)
        My = self.M(y, d)
        if not _chevauchent(bx, _boite_deplacee(self.boites[y], My)):
            return 0.0
        return volume(self.solides[x].transform(matrice_vers_3x4(Mx)) ^ self.solides[y].transform(matrice_vers_3x4(My)))

    def collision(self, d) -> dict[str, Any] | None:
        for pa in self.paires:
            v = self._volume(pa, d)
            if v > self.repos[pa] + TOL_PENETRATION_MM3:
                autre = "parties fixes" if pa[1] is None else self.noms[pa[1]]
                if pa[1] is None:
                    deplace = self.solides[pa[0]].transform(matrice_vers_3x4(self.M(pa[0], d)))
                    touches = [nom for nom, s in self.fixes if volume(deplace ^ s) > TOL_PENETRATION_MM3]
                    autre = ", ".join(touches) or autre
                return {"corps": [self.noms[pa[0]], autre], "pilote": round(float(d), 3),
                        "volume_mm3": round(v - self.repos[pa], 3)}
        return None

    def pas(self, epaisseur_min: float) -> float:
        """Pas du pilote tel qu'aucun point ne se déplace de plus de 0,45 × la plus petite épaisseur (règle de
        `engineering_assembly_checks._trajet_libre`) : une pièce ne peut pas en sauter une autre entre deux essais."""
        deplacement = max(0.3, min(2.0, 0.45 * epaisseur_min))
        taux = 0.0
        for b, (S, T, ligne) in self.mouvements.items():
            r = 0.0
            if abs(T) > 1e-12:
                v = np.asarray(self.solides[b].to_mesh64().vert_properties, dtype=float)[:, :3] - np.asarray(ligne)
                v = v - np.outer(v @ self.u, self.u)
                r = float(np.linalg.norm(v, axis=1).max()) if len(v) else 0.0
            taux = max(taux, abs(S) + r * abs(T) * math.pi / 180.0)
        return deplacement / taux if taux > 0 else 1.0

    def course_libre(self, signe: int, maximum: float, pas: float) -> tuple[float, dict[str, Any] | None, float]:
        n = int(math.ceil(maximum / pas)) if maximum > 0 else 0
        if n > ECHANTILLONS_MAX:
            pas = maximum / ECHANTILLONS_MAX
            n = ECHANTILLONS_MAX
        libre = 0.0
        for k in range(1, n + 1):
            d = signe * min(k * pas, maximum)
            c = self.collision(d)
            if c is not None:
                return libre, c, pas
            libre = abs(d)
        return libre, None, pas

    def verifier(self, bas: float, haut: float, pas: float) -> tuple[dict[str, Any] | None, int]:
        n = max(2, int(math.ceil((haut - bas) / pas)) + 1)
        n = min(n, 2 * ECHANTILLONS_MAX)
        for d in np.linspace(bas, haut, n):
            c = self.collision(float(d))
            if c is not None:
                return c, n
        return None, n


def _analyser_chaines(graphe: dict[str, Any], pieces: dict[str, Piece], decisions: list[dict[str, Any]]) -> None:
    corps_de = _corps(graphe, pieces)
    racines = _membres_de(graphe["racine"], pieces)
    sol_global = corps_de[racines[0]] if racines else None
    joints = []
    for l in graphe["liaisons"]:
        if l["type"] not in TYPES_MOUVEMENT:
            continue
        pa, pb = _paire_de(l, pieces)
        A, B = corps_de[pa], corps_de[pb]
        if A == B:
            raise ErreurConception(
                f"liaison {l['type']} {l['id']} : {pa} et {pb} sont déjà rendues solidaires par d'autres liaisons (fixations "
                "entre les mêmes corps) ; une liaison de mouvement ne pourrait pas bouger — retire la fixation entre elles")
        j = {"liaison": l, "type": l["type"], "A": A, "B": B, "pa": pa, "pb": pb, "tige": None}
        if l.get("_traversees"):
            inf = l["_traversees"][0]
            j["a"] = np.asarray(inf["axe"], dtype=float)
            j["o"] = np.asarray(inf["point"], dtype=float)
            j["tige"] = inf["tige"]
            if l["type"] == "glissiere" and l.get("axe"):
                donne = rotation_z(pieces[pa].orientation_deg)[:3, :3] @ np.eye(3)["xyz".index(l["axe"])]
                if np.linalg.norm(np.cross(donne, j["a"])) > 1e-3:
                    raise ErreurConception(f"glissiere {l['id']} : axe {l['axe']} non parallèle à la tige {inf['tige']} qui "
                                           "coulisse dans son alésage ; une glissière par tige suit l'axe de la tige")
        else:
            if l["type"] != "glissiere":
                raise ErreurConception(f"liaison {l['type']} {l['id']} : l'une des deux pièces doit traverser l'autre "
                                       "(position cote traverse, avec axe)")
            if not l.get("axe"):
                raise ErreurConception(f"glissiere {l['id']} : donne axe (x, y ou z), la direction du coulissement")
            itf = interface_principale(pieces[pa], pieces[pb])
            if itf is None or itf.ecart > 1e-3:
                raise ErreurConception(f"glissiere {l['id']} : la pièce qui coulisse doit reposer sur son guidage (contact "
                                       f"entre {pa} et {pb}) ; pose-la dessus (cote dessus) ou fais-la traverser une tige")
            a = rotation_z(pieces[pa].orientation_deg)[:3, :3] @ np.eye(3)["xyz".index(l["axe"])]
            if abs(float(a @ itf.normale)) > 1e-3:
                raise ErreurConception(f"glissiere {l['id']} : l'axe {l['axe']} n'est pas parallèle à la face d'appui entre "
                                       f"{pa} et {pb} (il la traverse) ; choisis un axe dans le plan de contact")
            j["a"], j["o"], j["itf"] = a, np.asarray(itf.origine, dtype=float), itf
            # la pièce qui coulisse : celle qui est posée sur l'autre
            ref_a = (pieces[pa].position or {}).get("par_rapport_a")
            j["coulisseau"], j["guide"] = (pa, pb) if ref_a is not None and ref_a in (pb, pieces[pb].base_id) else (pb, pa)
        if l["type"] == "helicoidale":
            if corps_de[j["tige"]] == A:
                j["A"], j["B"], j["pa"], j["pb"] = B, A, pb, pa
            j["spec"] = l["_filetage"]
        joints.append(j)
    graphe["_mecanismes"] = []
    vus: set[str] = set()
    adj: dict[str, list] = {}
    for j in joints:
        adj.setdefault(j["A"], []).append(j)
        adj.setdefault(j["B"], []).append(j)
    for depart in list(adj):
        if depart in vus:
            continue
        comp, pile = set(), [depart]
        while pile:
            b = pile.pop()
            if b in comp:
                continue
            comp.add(b)
            for j in adj[b]:
                pile.extend([j["A"], j["B"]])
        vus |= comp
        js = [j for j in joints if j["A"] in comp]
        graphe["_mecanismes"].append(_resoudre_chaine(graphe, pieces, corps_de, comp, js, sol_global, decisions))


def _resoudre_chaine(graphe, pieces, corps_de, comp, js, sol_global, decisions) -> dict[str, Any]:
    u = js[0]["a"] / np.linalg.norm(js[0]["a"])
    for j in js:
        if np.linalg.norm(np.cross(j["a"], u)) > 1e-3:
            lettres = lambda v: "xyz"[int(np.argmax(np.abs(v)))]  # noqa: E731
            raise ErreurConception(
                f"chaîne de mouvement : {js[0]['type']} {js[0]['liaison']['id']} (axe {lettres(u)}) et {j['type']} "
                f"{j['liaison']['id']} (axe {lettres(j['a'])}) ne sont pas parallèles ; une vis qui entraîne une pièce, "
                "et la glissière qui la guide, doivent avoir le même axe — corrige l'axe de l'une des deux")
        if float(j["a"] @ u) < 0:
            j["a"] = -j["a"]
    sol = sol_global if sol_global in comp else max(comp, key=lambda b: sum(
        volume(pieces[p].solide) for p, c in corps_de.items() if c == b))
    corps = sorted(b for b in comp if b != sol)
    idx = {b: i for i, b in enumerate(corps)}
    n = len(corps)

    def vec(termes):
        v = np.zeros(2 * n)
        for b, var, coef in termes:
            if b != sol:
                v[2 * idx[b] + var] += coef
        return v
    lignes, G = [], []
    for j in js:
        rs = vec([(j["B"], 0, 1.0), (j["A"], 0, -1.0)])
        rt = vec([(j["B"], 1, 1.0), (j["A"], 1, -1.0)])
        if j["type"] == "glissiere":
            lignes.append(rt)
            G.append(rs)
        elif j["type"] == "pivot":
            lignes.append(rs)
            G.append(rt)
        else:
            j["k"] = j["spec"]["sens"] * j["spec"]["pas"] / 360.0          # mm par degré
            lignes.append(rs - j["k"] * rt)
            G.append(rt)
    A = np.array(lignes)
    G = np.array(G)
    _, sv, vt = np.linalg.svd(A) if len(A) else (None, np.zeros(0), np.eye(2 * n))
    rang = int(np.sum(sv > 1e-9))
    N = vt[rang:].T
    mobilite = N.shape[1]
    noms_j = ", ".join(f"{j['type']} {j['liaison']['id']}" for j in js)
    if mobilite == 0:
        raise ErreurConception(f"mécanisme bloqué : les liaisons {noms_j} se contredisent (aucun mouvement possible) ; "
                               "retire la liaison en trop")
    Q = G @ N
    priorite = {"helicoidale": 0, "glissiere": 1, "pivot": 2}
    ordre = sorted(range(len(js)), key=lambda i: priorite[js[i]["type"]])
    choisis: list[int] = []
    for i in ordre:
        if np.linalg.matrix_rank(Q[choisis + [i]], tol=1e-9) > len(choisis):
            choisis.append(i)
        if len(choisis) == mobilite:
            break
    X = N @ np.linalg.inv(Q[choisis])           # inconnues des corps pour un pilote unitaire
    lam = G @ X                                 # coordonnée de chaque liaison pour un pilote unitaire
    # ligne de rotation de chaque corps qui tourne : celle de ses liaisons tournantes, toutes coaxiales
    lignes_rot: dict[str, np.ndarray] = {}
    for b in corps:
        if np.max(np.abs(X[2 * idx[b] + 1])) < 1e-12:
            continue
        axes = [j["o"] for i, j in enumerate(js) if j["type"] in ("pivot", "helicoidale") and b in (j["A"], j["B"])
                and np.max(np.abs(lam[i])) > 1e-12]
        if not axes:
            raise ErreurConception(f"le corps de {b} tournerait sans pivot ni vis qui le porte : rotation transmise par une "
                                   "glissière, non gérée")
        for o in axes[1:]:
            d = (o - axes[0]) - u * float((o - axes[0]) @ u)
            if np.linalg.norm(d) > 0.05:
                raise ErreurConception(f"les axes de rotation de {b} ne sont pas confondus (écart {np.linalg.norm(d):.2f} mm) : "
                                       "ses pivots et sa vis doivent être coaxiaux")
        lignes_rot[b] = axes[0]
    membres = {b: [p for p, c in corps_de.items() if c == b] for b in comp}
    noms = {b: "+".join(sorted(membres[b])) for b in comp}
    extras: dict[str, list] = {}
    for j in js:
        arret = j["liaison"].get("_arret")
        if arret:
            extras.setdefault(corps_de[j["liaison"]["_traversees"][0]["tige"]], []).extend(
                arret.get("solides_corps") or [arret["goupille"]])

    def solides_corps():
        return {b: union([pieces[p].solide for p in membres[b]] + extras.get(b, [])) for b in comp}
    fixes = [(p.id, p.solide) for p in pieces.values() if corps_de.get(p.id) not in comp and not p.est_quincaillerie]
    epaisseur = min([float(min(pieces[p].taille_locale())) for b in comp if b != sol for p in membres[b]]
                    + [float(e["d"]) for j in js for e in [j["liaison"].get("_arret") or {"d": math.inf}]])
    pilotes = []
    for i_p, i_j in enumerate(choisis):
        jp = js[i_j]
        unite = "mm" if jp["type"] == "glissiere" else "deg"
        besoins = []
        for i, j in enumerate(js):
            li = abs(float(lam[i, i_p]))
            if li < 1e-12:
                continue
            l = j["liaison"]
            if j["type"] == "glissiere":
                besoins.append((l["course_mm"] / li, f"glissiere {l['id']} : course {l['course_mm']:g} mm"))
            elif j["type"] == "helicoidale" and l.get("course_mm"):
                besoins.append((l["course_mm"] / (abs(j["k"]) * li), f"helicoidale {l['id']} : course {l['course_mm']:g} mm"))
            elif j["type"] == "pivot" and l.get("amplitude_deg"):
                besoins.append((l["amplitude_deg"] / li, f"pivot {l['id']} : amplitude {l['amplitude_deg']:g}°"))
        if not besoins:
            besoins = [(360.0 / abs(float(lam[i_j, i_p])), f"{jp['type']} {jp['liaison']['id']} : un tour complet")]
        requis, motif_requis = max(besoins, key=lambda b: b[0])
        mouvements = {b: (float(X[2 * idx[b], i_p]), float(X[2 * idx[b] + 1, i_p]), lignes_rot.get(b, jp["o"]))
                      for b in corps}
        bal = _Balayage(solides_corps(), fixes, mouvements, u, noms)
        for pa, v0 in bal.repos.items():
            if v0 > TOL_PENETRATION_MM3:
                raise ErreurConception(f"au repos, {noms[pa[0]]} pénètre {'les parties fixes' if pa[1] is None else noms[pa[1]]} "
                                       f"de {v0:.1f} mm³ : corrige les positions")
        pas = bal.pas(epaisseur)
        # bout du guidage : un coulisseau posé reste entièrement sur son guide (au-delà, il n'est plus guidé)
        bornes = {+1: (requis, None), -1: (requis, None)}
        for i, j in enumerate(js):
            li = float(lam[i, i_p])
            if j["type"] != "glissiere" or j["liaison"].get("_traversees") or abs(li) < 1e-12:
                continue
            s_c = li * (1.0 if corps_de_piece(j, "coulisseau") == j["B"] else -1.0)   # mm du coulisseau par unité
            pc = np.asarray(pieces[j["coulisseau"]].solide.to_mesh64().vert_properties, dtype=float)[:, :3] @ u
            pg = np.asarray(pieces[j["guide"]].solide.to_mesh64().vert_properties, dtype=float)[:, :3] @ u
            avant, arriere = float(pg.max() - pc.max()), float(pc.min() - pg.min())   # place libre en +u et en −u
            for signe in (+1, -1):
                place = avant if signe * s_c > 0 else arriere
                cap = max(0.0, place) / abs(s_c)
                if cap < bornes[signe][0]:
                    bornes[signe] = (cap, {"corps": [j["coulisseau"], f"bout du guidage {j['guide']}"],
                                           "pilote": round(signe * cap, 3), "volume_mm3": 0.0})
        plus, butee_plus, pas_p = bal.course_libre(+1, bornes[+1][0], pas)
        if butee_plus is None and bornes[+1][1] is not None and plus < requis - 1e-9:
            butee_plus = bornes[+1][1]
        moins, butee_moins, pas_m = (0.0, None, pas)
        if plus < requis - 1e-9:
            moins, butee_moins, pas_m = bal.course_libre(-1, min(requis - plus, bornes[-1][0]), pas)
            if butee_moins is None and bornes[-1][1] is not None and moins < requis - plus - 1e-9:
                butee_moins = bornes[-1][1]
        haut, bas = plus, -min(moins, requis - plus)
        if haut - bas < requis * (1 - 1e-6) - 1e-9:
            def dire(b):
                return "libre" if b is None else f"{b['corps'][0]} heurte {b['corps'][1]}"
            libre_j = (haut - bas)
            details = []
            for i, j in enumerate(js):
                li = abs(float(lam[i, i_p]))
                if j["type"] == "glissiere" and li > 1e-12:
                    details.append(f"{li * libre_j:.1f} mm pour la glissiere {j['liaison']['id']}")
            raise ErreurConception(
                f"course insuffisante : {motif_requis}, mais le mouvement n'est libre que sur "
                f"{'; '.join(details) or f'{libre_j:.1f} {unite}'} (sens + : {dire(butee_plus)} ; sens − : {dire(butee_moins)}) "
                "— réduis course_mm, allonge le guidage ou écarte ce qui gêne")
        _controles_extremes(js, lam, i_p, (bas, haut), pieces, u, decisions)
        pilotes.append({"liaison": jp["liaison"]["id"], "type": jp["type"], "unite": unite, "intervalle": [bas, haut],
                        "requis": requis, "motif": motif_requis, "butee_plus": butee_plus, "butee_moins": butee_moins,
                        "pas": min(pas_p, pas_m), "_balayage": bal})
    # rails des glissières posées : le long de la course réellement retenue
    for i, j in enumerate(js):
        if j["type"] == "glissiere" and not j["liaison"].get("_traversees"):
            intervalles = [sorted((float(lam[i, k]) * p["intervalle"][0], float(lam[i, k]) * p["intervalle"][1]))
                           for k, p in enumerate(pilotes)]
            q_bas = sum(v[0] for v in intervalles)
            q_haut = sum(v[1] for v in intervalles)
            _rail_queue_aronde(j, (q_bas, q_haut), pieces, decisions)
    # vérification de toute la course avec les rails, goupilles et épaulements : rien ne se traverse
    extras_rails: dict[str, list] = {}
    for j in js:
        rail = (j["liaison"].get("_glissiere") or {}).get("rail_rapporte")
        if rail is not None:
            extras_rails.setdefault(corps_de[j["guide"]], []).append(rail)
    for b, s in extras_rails.items():
        extras.setdefault(b, []).extend(s)
    resultat = {"corps": membres, "sol": sol, "axe": u.tolist(), "pilotes": [], "liaisons": [j["liaison"]["id"] for j in js],
                "mobilite": mobilite}
    for i_p, p in enumerate(pilotes):
        mouvements = {b: (float(X[2 * idx[b], i_p]), float(X[2 * idx[b] + 1, i_p]), lignes_rot.get(b, js[choisis[i_p]]["o"]))
                      for b in corps}
        bal = _Balayage(solides_corps(), fixes, mouvements, u, noms)
        coll, n_ech = bal.verifier(p["intervalle"][0], p["intervalle"][1], p["pas"])
        if coll is not None:
            raise ErreurConception(f"en cours de course ({p['type']} {p['liaison']} à {coll['pilote']:g} {p['unite']}), "
                                   f"{coll['corps'][0]} pénètre {coll['corps'][1]} de {coll['volume_mm3']:.1f} mm³ : rien ne doit "
                                   "se traverser sur toute la course — réduis la course ou écarte ces pièces")
        p.pop("_balayage", None)
        p["echantillons_verifies"] = n_ech
        p["mouvements"] = {b: {"translation_par_unite_mm": m[0], "rotation_par_unite_deg": m[1],
                               "ligne": np.asarray(m[2], dtype=float).tolist()} for b, m in mouvements.items()}
        resultat["pilotes"].append(p)
    for i, j in enumerate(js):
        l = j["liaison"]
        coords = [sorted((float(lam[i, k]) * p["intervalle"][0], float(lam[i, k]) * p["intervalle"][1]))
                  for k, p in enumerate(resultat["pilotes"])]
        meca = {"type": j["type"], "degre_de_liberte": {"glissiere": "translation", "pivot": "rotation",
                                                        "helicoidale": "rotation et translation liées par le pas"}[j["type"]],
                "axe": u.tolist(), "point": j["o"].tolist(), "corps_fixe": noms[j["A"]], "corps_mobile": noms[j["B"]],
                "unite": "mm" if j["type"] == "glissiere" else "deg",
                "intervalle": [sum(c[0] for c in coords), sum(c[1] for c in coords)],
                "pilotes": {p["liaison"]: float(lam[i, k]) for k, p in enumerate(resultat["pilotes"])}}
        if j["type"] == "helicoidale":
            meca["pas_mm"] = j["spec"]["pas"]
            meca["avance_par_tour_mm"] = round(j["k"] * 360.0, 6)
            meca["course_mm"] = round(abs(j["k"]) * (meca["intervalle"][1] - meca["intervalle"][0]), 3)
        if j["type"] == "glissiere":
            meca["course_mm"] = round(meca["intervalle"][1] - meca["intervalle"][0], 3)
        if l.get("_unilateral"):
            meca["entrainement"] = "unilatéral (poussée par le fond de l'alésage)"
        l["_mecanisme"] = meca
    for p in resultat["pilotes"]:
        decisions.append({"sujet": p["liaison"], "decision": f"course retenue [{p['intervalle'][0]:.1f} ; {p['intervalle'][1]:.1f}] "
                                                             f"{p['unite']} ({p['echantillons_verifies']} positions vérifiées)",
                          "raison": f"{p['motif']} ; butée + : "
                                    + ("aucune avant la course" if p["butee_plus"] is None else
                                       f"{p['butee_plus']['corps'][0]} contre {p['butee_plus']['corps'][1]}")})
    return resultat


def _controles_extremes(js, lam, i_p, bornes, pieces, u, decisions) -> None:
    """En butée de chaque côté : la vis reste en prise, le coulisseau reste sur son guidage sans s'arc-bouter."""
    helices = [j for j in js if j["type"] == "helicoidale"]
    for d in (0.0, bornes[0], bornes[1]):
        for i, j in enumerate(js):
            q = float(lam[i, i_p]) * d
            l = j["liaison"]
            if j["type"] == "helicoidale":
                inf = l["_traversees"][0]
                sig = 1.0 if float(np.asarray(inf["axe"]) @ u) > 0 else -1.0
                delta = j["k"] * q * sig                  # déplacement de la vis le long de SON axe
                t0, t1 = inf["intervalle_tige"]
                prise = sum(max(0.0, min(x, t1 + delta) - max(e, t0 + delta)) for e, x in inf["matiere"])
                ecrou = pieces[inf["piece"]]
                fam = normes.MATIERES[ecrou.matiere]["famille"]
                mini = PRISE_MIN_PAR_FAMILLE[fam] * j["spec"]["d"]
                longueur_ecrou = sum(x - e for e, x in inf["matiere"])
                if longueur_ecrou < mini - 1e-6:
                    raise ErreurConception(f"{inf['piece']} : écrou de {longueur_ecrou:.1f} mm de long pour {j['spec']['designation']} ; "
                                           f"une prise ≥ {mini:.1f} mm est exigée ({PRISE_MIN_PAR_FAMILLE[fam]:g} d en {fam}, "
                                           "règle des écrous de transmission) : épaissis-le le long de l'axe")
                if prise < mini - 1e-6:
                    raise ErreurConception(f"{inf['tige']} ne reste en prise que sur {prise:.1f} mm dans {inf['piece']} "
                                           + (f"en butée ({d:.0f} {'mm' if j['type'] == 'glissiere' else 'deg'} du pilote)"
                                              if d else "au repos") + f" (≥ {mini:.1f} mm exigés, "
                                           f"{PRISE_MIN_PAR_FAMILLE[fam]:g} d en {fam}) : la course de la vis ne couvre pas celle "
                                           "du mouvement — allonge la vis (depassement_mm) ou réduis la course")
            elif j["type"] == "glissiere" and not l.get("_traversees"):
                s_c = 1.0 if corps_de_piece(j, "coulisseau") == j["B"] else -1.0
                dep = q * s_c
                pc = np.asarray(pieces[j["coulisseau"]].solide.to_mesh64().vert_properties, dtype=float)[:, :3] @ u
                pg = np.asarray(pieces[j["guide"]].solide.to_mesh64().vert_properties, dtype=float)[:, :3] @ u
                guide_l = min(pc.max() + dep, pg.max()) - max(pc.min() + dep, pg.min())
                if guide_l <= 0:
                    raise ErreurConception(f"glissiere {l['id']} : {j['coulisseau']} quitte son guidage {j['guide']} en fin de "
                                           "course : allonge le guidage ou réduis la course")
                for h in helices:
                    n = j["itf"].normale
                    e = abs(float((h["o"] - j["o"]) @ n))
                    mu, origine = frottement(pieces[j["coulisseau"]].matiere, pieces[j["guide"]].matiere)
                    if guide_l < 2.0 * mu * e:
                        raise ErreurConception(
                            f"glissiere {l['id']} : longueur guidée {guide_l:.1f} mm < 2·μ·e = {2 * mu * e:.1f} mm (vis à "
                            f"{e:.1f} mm du plan de guidage, {origine}) : le coulisseau s'arc-bouterait — rapproche la vis "
                            "du guidage ou allonge le coulisseau")
            elif j["type"] == "glissiere":
                inf = l["_traversees"][0]
                sig = 1.0 if float(np.asarray(inf["axe"]) @ u) > 0 else -1.0
                delta = q * sig * (1.0 if inf["tige"] in (j["pb"],) else -1.0)
                t0, t1 = inf["intervalle_tige"]
                prise = sum(max(0.0, min(x, t1 + delta) - max(e, t0 + delta)) for e, x in inf["matiere"])
                if prise <= 0:
                    raise ErreurConception(f"glissiere {l['id']} : {inf['tige']} sort de son alésage dans {inf['piece']} en fin "
                                           "de course : allonge-la ou réduis la course")


def corps_de_piece(j: dict[str, Any], role: str) -> str:
    return j["B"] if j[role] == j["pb"] else j["A"]


def _rail_queue_aronde(j: dict[str, Any], intervalle: tuple[float, float], pieces: dict[str, Piece],
                       decisions: list[dict[str, Any]]) -> None:
    """Glissière posée : rail en queue d'aronde sur le guidage, rainure au jeu glissant dans le coulisseau."""
    from application.engineering_mates import dans_la_masse
    l = j["liaison"]
    guide, cour = pieces[j["guide"]], pieces[j["coulisseau"]]
    itf = interface_principale(guide, cour)
    n = np.asarray(itf.normale, dtype=float)                # du guide vers le coulisseau
    u = np.asarray(j["a"], dtype=float)
    v = np.cross(n, u)
    v /= np.linalg.norm(v)
    s_c = 1.0 if corps_de_piece(j, "coulisseau") == j["B"] else -1.0
    q_bas, q_haut = sorted((intervalle[0] * s_c, intervalle[1] * s_c))
    vc = np.asarray(cour.solide.to_mesh64().vert_properties, dtype=float)[:, :3]
    vg = np.asarray(guide.solide.to_mesh64().vert_properties, dtype=float)[:, :3]
    cu, cv = vc @ u, vc @ v
    W = float(cv.max() - cv.min())
    v_mil = float(cv.max() + cv.min()) / 2.0
    h0 = float(np.asarray(itf.origine) @ n)
    debut = max(float((vg @ u).min()), float(cu.min()) + q_bas)
    fin = min(float((vg @ u).max()), float(cu.max()) + q_haut)
    pc_c, pc_g = normes.PROCEDES[cour.procede], normes.PROCEDES[guide.procede]
    paroi = max(float(pc_c["paroi_min"]), float(pc_g["paroi_min"]))
    w_b = RAIL_LARGEUR_RELATIVE * W
    c, detail = jeu_fonctionnel(w_b, "glissant", [guide.procede, cour.procede])
    # profondeur de matière disponible au-dessus du plan d'appui, dans le coulisseau (alésages compris)
    dispo = math.inf
    for fu in np.linspace(0.1, 0.9, 5):
        for fv in (-0.5, 0.0, 0.5):
            p0 = u * (float(cu.min()) + fu * float(cu.max() - cu.min())) + v * (v_mil + fv * w_b) + n * (h0 + 1e-3)
            p1 = p0 + n * (float((vc @ n).max() - h0) + 1.0)
            hits = cour.solide.ray_cast(tuple(map(float, p0)), tuple(map(float, p1)))
            if hits:
                dispo = min(dispo, float(hits[0].distance) * float(np.linalg.norm(p1 - p0)))
    tan_f = 1.0 / math.tan(math.radians(ANGLE_QUEUE_ARONDE_DEG))
    h = min(RAIL_HAUTEUR_RELATIVE * w_b, dispo - c - paroi)
    detail_min = max(float(pc_c["detail_min"]), float(pc_g["detail_min"]))
    if h < max(1.0, 2.0 * detail_min):
        raise ErreurConception(f"glissiere {l['id']} : {cour.id} trop mince au-dessus de son appui pour une rainure de guidage "
                               f"({dispo:.1f} mm de matière, il faut ≥ {max(1.0, 2 * detail_min) + c + paroi:.1f}) : épaissis-le")
    w_t = w_b + 2.0 * h * tan_f
    if (W - w_t - c) / 2.0 < paroi:
        raise ErreurConception(f"glissiere {l['id']} : {cour.id} trop étroit ({W:.1f} mm) pour une queue d'aronde de guidage")
    if fin - debut < 1.0:
        raise ErreurConception(f"glissiere {l['id']} : aucun recouvrement entre {cour.id} et {guide.id} le long de l'axe")
    rail_pts = [(-w_b / 2, -0.5), (w_b / 2, -0.5), (w_b / 2, 0.0), (w_t / 2, h), (-w_t / 2, h), (-w_b / 2, 0.0)]
    dh = (c / 2.0) / math.sin(math.radians(ANGLE_QUEUE_ARONDE_DEG))
    rainure_pts = [(-(w_b / 2 + dh), -0.5), (w_b / 2 + dh, -0.5), (w_t / 2 + dh + (c / 2) * tan_f, h + c / 2.0),
                   (-(w_t / 2 + dh + (c / 2) * tan_f), h + c / 2.0)]

    def repere(depart):
        M = np.eye(4)
        M[:3, 0], M[:3, 1], M[:3, 2] = v, n, u
        M[:3, 3] = u * depart + v * v_mil + n * h0
        return M
    rail = extrusion_profil(rail_pts, fin - debut, repere(debut))
    rainure = extrusion_profil(rainure_pts, float(cu.max() - cu.min()) + 2.0, repere(float(cu.min()) - 1.0))
    cour.solide = cour.solide - rainure
    rapporte = None
    if dans_la_masse(guide):
        guide.solide = guide.solide + rail
    else:
        rapporte = rail
    l["_glissiere"] = {"guidage": f"queue d'aronde {ANGLE_QUEUE_ARONDE_DEG:g}°", "largeur_base_mm": round(w_b, 2),
                       "largeur_haut_mm": round(w_t, 2), "hauteur_mm": round(h, 2), "longueur_rail_mm": round(fin - debut, 2),
                       "jeu_mm": round(c, 3), "ajustement": detail, "rail_rapporte": rapporte, "direction": u.tolist(),
                       "coulisseau": cour.id, "guide": guide.id}
    decisions.append({"sujet": l["id"], "decision": f"glissière en queue d'aronde {ANGLE_QUEUE_ARONDE_DEG:g}° : rail "
                                                    f"{w_b:.1f}→{w_t:.1f} × {h:.1f} mm sur {fin - debut:.1f} mm",
                      "raison": f"rail sur {guide.id} " + ("(dans la masse)" if rapporte is None else "(rapporté, collé)")
                                + f", rainure dans {cour.id} au jeu {c:.2f} mm ({detail['origine']}) ; la queue d'aronde "
                                  "retient le coulisseau contre le basculement"})


def preparer_mecanismes(graphe: dict[str, Any], pieces: dict[str, Piece], decisions: list[dict[str, Any]]) -> None:
    """Traversées percées, pivots arrêtés, chaînes de mouvement résolues et balayées ; annotations pour les liaisons."""
    _brancher_liaisons_de_mouvement()
    graphe["_mecanismes"] = []
    traversants = [p for p in pieces.values() if (p.position or {}).get("cote") == "traverse"]
    mouvement = [l for l in graphe["liaisons"] if l["type"] in TYPES_MOUVEMENT]
    if not traversants and not mouvement:
        return
    for l in graphe["liaisons"]:
        for cle in ("_traversees", "_arret", "_mecanisme", "_glissiere"):
            l.pop(cle, None)
    _traversees(graphe, pieces, decisions)
    for l in mouvement:
        if l.get("_traversees"):
            continue
        if l["type"] == "pivot":
            l["type"] = "charniere"
            decisions.append({"sujet": l["id"], "decision": "pivot réalisé en charnière",
                              "raison": "aucune des deux pièces ne traverse l'autre : l'axe est posé sur leur bord commun"})
        elif l["type"] == "helicoidale":
            raise ErreurConception(f"helicoidale {l['id']} : la vis doit traverser la pièce taraudée — écris pour la vis "
                                   f"\"position\": {{\"par_rapport_a\": \"<pièce taraudée>\", \"cote\": \"traverse\", \"axe\": "
                                   "\"x|y|z\"}}")
    _arrets_axiaux(graphe, pieces, decisions)
    if any(l["type"] in TYPES_MOUVEMENT for l in graphe["liaisons"]):
        _analyser_chaines(graphe, pieces, decisions)


# --------------------------------------------------------------------------- réalisation des liaisons

def _json_sur(v):
    if isinstance(v, dict):
        return {k: _json_sur(x) for k, x in v.items() if not k.startswith("_") and not hasattr(x, "is_empty")}
    if isinstance(v, (list, tuple)):
        return [_json_sur(x) for x in v]
    if isinstance(v, np.ndarray):
        return v.tolist()
    if isinstance(v, (np.floating, np.integer)):
        return v.item()
    return v


def realiser_liaison_mouvement(liaison: dict[str, Any], pieces: dict[str, Piece]):
    """Liaison de mouvement, ou fixation d'une tige traversante : les usinages sont déjà dans les pièces (le placement
    les a percés) ; on rend la quincaillerie, les serrages voulus, les sens de montage et les calculs."""
    from application import engineering_mates as em
    type_ = liaison["type"]
    infos = liaison.get("_traversees") or []
    entre = [infos[0]["tige"], infos[0]["piece"]] if infos else [m for e in liaison["entre"] for m in _membres_de(e, pieces)[:1]]
    r = em.Resultat(liaison["id"], type_, entre)
    if not infos and type_ in ("pivot", "helicoidale"):
        raise ErreurConception(f"{liaison['id']} : liaison {type_} non préparée par le placement (aucune traversée)")
    for inf in infos:
        a = np.asarray(inf["axe"], dtype=float)
        r.contraintes.append({"piece": inf["tige"], "par_rapport_a": inf["piece"], "glissement": a.tolist()})
        r.contraintes.append({"piece": inf["piece"], "par_rapport_a": inf["tige"], "glissement": a.tolist()})
        if inf["nature"] == "serre":
            v = volume(pieces[inf["tige"]].solide ^ pieces[inf["piece"]].solide)
            r.interferences.append({"pieces": [inf["tige"], inf["piece"]], "nature": "serrage", "volume_attendu_mm3": v,
                                    "liaison": liaison["id"]})
        r.interface = {"type": "traversee", "alesage_mm": inf["alesage_mm"], "jeu_mm": inf["jeu_mm"],
                       "portee_mm": round(sum(min(x, inf["intervalle_alesage"][1]) - max(e, inf["intervalle_alesage"][0])
                                              for e, x in inf["matiere"]), 2),
                       "paroi_mesuree_mm": inf["paroi_mesuree_mm"], "ligament_exige_mm": inf["ligament_exige_mm"]}
        r.calculs.update({"alesage_mm": inf["alesage_mm"], "jeu_mm": inf["jeu_mm"], "ajustement": _json_sur(inf["ajustement"]),
                          "borgne": any(inf["borgne"])})
        r.etapes.append(f"Engager {pieces[inf['tige']].nom} dans {pieces[inf['piece']].nom} le long de son axe.")
    arret = liaison.get("_arret")
    if arret and arret.get("articles"):
        tige = infos[0]["tige"]
        for k_a, art in enumerate(arret["articles"]):
            g = em.quincaillerie(f"{liaison['id']}_{art['suffixe']}", art["nom"], art["solide"], "acier", art["article"],
                                 tige, art.get("approche") or arret["approche"], art["liaison"],
                                 groupe=f"{liaison['id']}_arret_{art['liaison']}", rang=art["rang"])
            r.quincaillerie.append(g)
            if art.get("serrage"):
                v = volume(art["solide"] ^ pieces[tige].solide)
                if v > 0:
                    r.interferences.append({"pieces": [g.id, tige], "nature": "serrage", "volume_attendu_mm3": v,
                                            "liaison": liaison["id"]})
        r.calculs["arret_axial"] = _json_sur({k: v for k, v in arret.items() if k not in ("articles", "solides_corps")})
        r.etapes.append(arret["etape"])
    elif arret:
        tige = infos[0]["tige"]
        art = em.article(f"goupille cylindrique ISO 2338 – {normes.format_mm(arret['d'])} m6 × {arret['L']} – acier (arrêt axial)",
                         "ISO 2338", arret["d"], arret["L"])
        g = em.quincaillerie(f"{liaison['id']}_goupille", f"goupille d'arrêt Ø{arret['d']:g}×{arret['L']}", arret["goupille"],
                             "acier", art, tige, arret["direction"], liaison["id"])
        r.quincaillerie.append(g)
        v = volume(arret["goupille"] ^ pieces[tige].solide)
        if v > 0:
            r.interferences.append({"pieces": [g.id, tige], "nature": "serrage", "volume_attendu_mm3": v,
                                    "liaison": liaison["id"]})
        r.calculs["arret_axial"] = _json_sur(arret)
        r.etapes.append(f"Enfoncer la goupille d'arrêt Ø{arret['d']:g} en travers de {pieces[tige].nom}.")
    gl = liaison.get("_glissiere")
    if gl:
        r.contraintes.append({"piece": gl["coulisseau"], "par_rapport_a": gl["guide"], "glissement": gl["direction"]})
        if gl.get("rail_rapporte") is not None:
            r.quincaillerie.append(em.piece_rapportee(f"{liaison['id']}_rail", "rail de glissière", gl["rail_rapporte"],
                                                      pieces[gl["guide"]], [0.0, 0.0, 1.0], liaison["id"]))
        r.calculs["guidage"] = _json_sur(gl)
        r.etapes.append(f"Faire glisser {pieces[gl['coulisseau']].nom} sur son rail.")
        r.entre = [gl["guide"], gl["coulisseau"]]
    meca = liaison.get("_mecanisme")
    if meca:
        r.calculs["mecanisme"] = _json_sur(meca)
    spec = liaison.get("_filetage")
    if type_ == "helicoidale" and spec:
        r.calculs["filetage"] = _json_sur(spec)
        ecrou = pieces[infos[0]["piece"]]
        vis = pieces[infos[0]["tige"]]
        mu, origine = frottement(vis.matiere, ecrou.matiere)
        lam = math.atan(spec["pas"] / (math.pi * spec["d2"]))
        phi = math.atan(mu / math.cos(math.radians(spec["demi_angle_deg"])))
        r.calculs["irreversible"] = lam < phi
        r.calculs["angle_helice_deg"] = round(math.degrees(lam), 2)
        r.calculs["angle_frottement_deg"] = round(math.degrees(phi), 2)
        r.calculs["rendement_estime"] = round(math.tan(lam) / math.tan(lam + phi), 3)
        r.calculs["frottement"] = origine
        if liaison.get("effort_N"):
            r.calculs["couple_pour_effort_Nm"] = round(liaison["effort_N"] * spec["d2"] / 2.0 * math.tan(lam + phi) / 1000.0, 3)
        r.decisions.append({"sujet": liaison["id"], "decision": f"vis {spec['designation']} ({spec['norme']})",
                            "raison": f"hélice {math.degrees(lam):.1f}° {'<' if lam < phi else '≥'} frottement "
                                      f"{math.degrees(phi):.1f}° : {'irréversible (tient seule en serrage)' if lam < phi else 'réversible'} "
                                      f"— {origine}"})
    return em._sans_usiner_les_achats(r, pieces)


def _brancher_liaisons_de_mouvement() -> None:
    """Branche la réalisation des liaisons de mouvement et des fixations traversantes dans le répartiteur de
    `engineering_mates` (qui exige sinon une interface plane, qu'une tige dans un alésage n'a pas).

    Point d'extension temporaire : la place naturelle de cet aiguillage est `engineering_mates._generer_type`."""
    from application import engineering_mates as em
    if getattr(em._generer_type, "_mouvement", False):
        return
    precedent = em._generer_type

    def _generer_type(liaison, pieces):
        if liaison["type"] in TYPES_MOUVEMENT or liaison.get("_traversees"):
            return realiser_liaison_mouvement(liaison, pieces)
        return precedent(liaison, pieces)
    _generer_type._mouvement = True
    em._generer_type = _generer_type
    for t in TYPES_MOUVEMENT:
        em.REPLIS.setdefault(t, [])


# --------------------------------------------------------------------------- contrôle final et fichier animé

def _mouvements_pilote(meca: dict[str, Any], pilote: dict[str, Any]) -> dict[str, tuple[float, float, np.ndarray]]:
    corps_par_nom = {"+".join(sorted(m)): b for b, m in meca["corps"].items()}
    return {corps_par_nom.get(b, b): (m["translation_par_unite_mm"], m["rotation_par_unite_deg"], np.asarray(m["ligne"]))
            for b, m in pilote["mouvements"].items()}


def controle_mecanismes(graphe: dict[str, Any], pieces: dict[str, Piece], solides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Balayage de toute la course sur les solides FINAUX (usinages de toutes les liaisons, quincaillerie portée)."""
    solides = solides or {p.id: (p.final if p.final is not None else p.solide) for p in pieces.values()}
    corps_de = _corps(graphe, pieces, avec_quincaillerie=True)
    sortie = []
    for meca in graphe.get("_mecanismes") or []:
        comp = set(meca["corps"])
        membres = {b: [p for p, c in corps_de.items() if c == b] for b in comp}
        noms = {b: "+".join(sorted(m for m in membres[b] if not pieces[m].est_quincaillerie)) for b in comp}
        u = np.asarray(meca["axe"])
        fixes = [(p, solides[p]) for p in pieces if corps_de[p] not in comp]
        solides_c = {b: union([solides[p] for p in membres[b]]) for b in comp}
        epaisseur = min(float(min(boite_englobante(solides[p])[1] - boite_englobante(solides[p])[0]))
                        for b in comp if b != meca["sol"] for p in membres[b])
        for pil in meca["pilotes"]:
            bal = _Balayage(solides_c, fixes, _mouvements_pilote(meca, pil), u, noms)
            repos = {f"{noms[a]}/{'fixe' if b is None else noms[b]}": round(v, 3) for (a, b), v in bal.repos.items()}
            coll, n = bal.verifier(pil["intervalle"][0], pil["intervalle"][1], bal.pas(epaisseur))
            sortie.append({"pilote": pil["liaison"], "unite": pil["unite"], "intervalle": pil["intervalle"],
                           "positions_verifiees": n, "collision": coll, "volumes_au_repos_mm3": repos})
    return {"ok": all(s["collision"] is None for s in sortie), "balayages": sortie}


def _filets_geometriques(graphe: dict[str, Any], pieces: dict[str, Piece], solides: dict[str, Any]) -> list[dict[str, Any]]:
    """Remplace, dans les solides du fichier de mécanisme, le filet cosmétique par le filet réel (vis et écrou)."""
    faits = []
    for meca in graphe.get("_mecanismes") or []:
        for lid in meca["liaisons"]:
            l = next(x for x in graphe["liaisons"] if x["id"] == lid)
            if l["type"] != "helicoidale" or not l.get("_traversees"):
                continue
            inf = l["_traversees"][0]
            spec = l["_filetage"]
            a = np.asarray(inf["axe"], dtype=float)
            o = np.asarray(inf["point"], dtype=float)
            sig = 1.0 if float(a @ np.asarray(meca["axe"])) > 0 else -1.0
            m = l["_mecanisme"]
            deltas = [sig * m["avance_par_tour_mm"] / 360.0 * q for q in m["intervalle"]]
            e = min(s for s, _ in inf["matiere"])
            x = max(s for _, s in inf["matiere"])
            t0, t1 = inf["intervalle_tige"]
            z0 = max(t0 + 0.01, e - max(deltas) - spec["pas"])
            z1 = min(t1 - 0.01, x - min(deltas) + spec["pas"])
            if z1 - z0 < spec["pas"]:
                continue
            P = spec["pas"]
            jeu_rot = max(float(normes.PROCEDES[pieces[p].procede]["rotation"]) for p in (inf["tige"], inf["piece"]))
            c_r = spec["ac"] + jeu_rot / 2.0
            base = o + a * (z0 - float(o @ a))
            filet = solide_filete(spec, z1 - z0, base, a)
            tige = solides[inf["tige"]]
            zone = cylindre(spec["d"] / 2.0 + 0.05, z1 - z0, a, o + a * ((z0 + z1) / 2.0 - float(o @ a)))
            solides[inf["tige"]] = (tige - zone) + filet
            k0 = math.floor((e - 1.0 - z0) / P)
            k1 = math.ceil((x + 1.0 - z0) / P)
            interieur = solide_filete(spec, (k1 - k0) * P, o + a * (z0 + k0 * P - float(o @ a)), a, jeu_radial=c_r)
            r_b = inf["alesage_mm"] / 2.0
            remplissage = union([cylindre(r_b + 0.01, xx - ee, a, o + a * ((ee + xx) / 2.0 - float(o @ a)))
                                 for ee, xx in inf["matiere"]])
            solides[inf["piece"]] = (solides[inf["piece"]] + remplissage) - interieur
            faits.append({"liaison": lid, "filetage": spec["designation"], "zone_vis_mm": [round(z0, 2), round(z1, 2)],
                          "jeu_radial_mm": round(c_r, 3)})
    return faits


def ecrire_mecanisme_gltf(chemin, graphe: dict[str, Any], pieces: dict[str, Piece], *, filets_reels: bool = True,
                          secondes_par_tour: float = 0.8, mm_par_seconde: float = 20.0) -> dict[str, Any]:
    """GLB du mécanisme en mouvement : chaque corps mobile porté par un nœud sur sa ligne de rotation ; une animation
    « mecanisme » parcourt chaque pilote de 0 à sa butée haute, puis basse, puis revient. Les clés sont uniformes dans
    le pilote : translation et angle y sont linéaires, l'interpolation LINEAR (slerp pour l'angle) reproduit donc
    exactement le mouvement hélicoïdal entre deux clés — une vis tourne d'un tour et avance d'un pas à tout instant."""
    from pathlib import Path
    from application import engineering_assembly_export as ex
    chemin = Path(chemin)
    solides = {p.id: (p.final if p.final is not None else p.solide) for p in pieces.values()}
    filets = _filets_geometriques(graphe, pieces, solides) if filets_reels else []
    corps_de = _corps(graphe, pieces, avec_quincaillerie=True)
    tampon = ex._Tampon()
    materiaux, index_mat = [], {}
    noeuds: list[dict[str, Any]] = [{"name": "mecanisme", "children": []}]
    maillages = []
    porteurs: dict[str, int] = {}
    lignes: dict[str, np.ndarray] = {}
    mecas = graphe.get("_mecanismes") or []
    for meca in mecas:
        for pil in meca["pilotes"]:
            for b, (S, T, ligne) in _mouvements_pilote(meca, pil).items():
                if abs(S) > 1e-12 or abs(T) > 1e-12:
                    lignes.setdefault(b, np.asarray(ligne, dtype=float))
    for b, ligne in lignes.items():
        noeuds.append({"name": f"corps:{b}", "translation": [float(x) for x in ex.vers_gltf(ligne)], "children": [],
                       "extras": {"aurora_corps_mobile": {"ligne_cad_mm": ligne.tolist(), "pieces": sorted(
                           p for p, c in corps_de.items() if c == b)}}})
        porteurs[b] = len(noeuds) - 1
        noeuds[0]["children"].append(len(noeuds) - 1)
    for pid, p in pieces.items():
        cle = f"{p.matiere}:{p.id if not p.est_quincaillerie else ''}"
        if cle not in index_mat:
            materiaux.append(ex._materiau(p))
            index_mat[cle] = len(materiaux) - 1
        m = ex._maillage_lisse(solides[pid])
        # les booléens du filet réel laissent quelques triangles d'aire nulle : sans eux, et normales renormées, chaque
        # normale est unitaire (glTF 2.0 l'exige ; mesuré par juge_3d.fichier le 21/11/2026 : 8 normales nulles sur 116 403)
        m.update_faces(m.nondegenerate_faces(height=1e-9))
        m.remove_unreferenced_vertices()
        normales = np.asarray(m.vertex_normals, dtype=float).copy()
        longueurs = np.linalg.norm(normales, axis=1)
        nulles = longueurs < 1e-6
        if nulles.any():
            # sommet sans face d'aire utile autour : normale de la face qui le porte
            for i in np.nonzero(nulles)[0]:
                faces_i = np.nonzero((m.faces == i).any(axis=1))[0]
                normales[i] = m.face_normals[faces_i[0]] if len(faces_i) else np.array([0.0, 0.0, 1.0])
            longueurs = np.linalg.norm(normales, axis=1)
        normales = normales / longueurs[:, None]
        b = corps_de[pid]
        origine = lignes.get(b, np.zeros(3))
        a_pos = tampon.ajouter(ex.vers_gltf(m.vertices - origine).astype(np.float32), "VEC3", 5126, 34962, bornes=True)
        a_nor = tampon.ajouter((ex.C @ normales.T).T.astype(np.float32), "VEC3", 5126, 34962)
        a_ind = tampon.ajouter(np.asarray(m.faces, dtype=np.uint32).reshape(-1), "SCALAR", 5125, 34963)
        maillages.append({"name": pid, "primitives": [{"attributes": {"POSITION": a_pos, "NORMAL": a_nor}, "indices": a_ind,
                                                        "material": index_mat[cle]}]})
        noeuds.append({"name": pid, "mesh": len(maillages) - 1,
                       "extras": {"aurora_piece": {"id": pid, "nom": p.nom, "matiere": normes.MATIERES[p.matiere]["nom"],
                                                   "corps": b, "designation": (p.article or {}).get("designation")}}})
        noeuds[porteurs.get(b, 0)]["children"].append(len(noeuds) - 1)
    # chronologie : pilotes l'un après l'autre, 0 → haut → bas → 0
    cles: dict[str, list] = {b: [] for b in lignes}
    t = 0.0
    chrono = []
    for meca in mecas:
        u = np.asarray(meca["axe"], dtype=float)
        for pil in meca["pilotes"]:
            mv = _mouvements_pilote(meca, pil)
            bas, haut = pil["intervalle"]
            vitesse = 360.0 / secondes_par_tour if pil["unite"] == "deg" else mm_par_seconde
            rot_max = max([abs(T) for (S, T, _) in mv.values()] + [1e-12])
            for d0, d1 in ((0.0, haut), (haut, bas), (bas, 0.0)):
                if abs(d1 - d0) < 1e-9:
                    continue
                duree = abs(d1 - d0) / vitesse
                n = max(2, int(math.ceil(abs(d1 - d0) * rot_max / 15.0)) + 1, int(math.ceil(duree * 12)) + 1)
                for kk, d in enumerate(np.linspace(d0, d1, n)):
                    if kk == 0 and t > 0:
                        continue             # clé déjà posée à la fin du segment précédent
                    tt = t + duree * kk / (n - 1)
                    for b in lignes:
                        S, T, ligne = mv.get(b, (0.0, 0.0, lignes[b]))
                        pos = ex.vers_gltf(lignes[b] + u * S * d)
                        ax_g = ex.vecteur_gltf(u)
                        ang = math.radians(T * d)
                        cles[b].append((tt, [float(x) for x in pos],
                                        [*(float(x) for x in ax_g * math.sin(ang / 2.0)), float(math.cos(ang / 2.0))]))
                chrono.append({"pilote": pil["liaison"], "de": d0, "a": d1, "debut_s": round(t, 3), "fin_s": round(t + duree, 3),
                               "unite": pil["unite"]})
                t += duree
    canaux, echant = [], []
    for b, ks in cles.items():
        if not ks:
            continue
        temps = np.asarray([k[0] for k in ks], dtype=np.float32)
        a_t = tampon.ajouter(temps, "SCALAR", 5126, bornes=True)
        a_p = tampon.ajouter(np.asarray([k[1] for k in ks], dtype=np.float32), "VEC3", 5126)
        a_r = tampon.ajouter(np.asarray([k[2] for k in ks], dtype=np.float32), "VEC4", 5126)
        echant += [{"input": a_t, "output": a_p, "interpolation": "LINEAR"}, {"input": a_t, "output": a_r, "interpolation": "LINEAR"}]
        canaux += [{"sampler": len(echant) - 2, "target": {"node": porteurs[b], "path": "translation"}},
                   {"sampler": len(echant) - 1, "target": {"node": porteurs[b], "path": "rotation"}}]
    liaisons_doc = [{"id": l["id"], **_json_sur(l["_mecanisme"])} for l in graphe["liaisons"] if l.get("_mecanisme")]
    doc = {"asset": {"version": "2.0", "generator": "AuroraIA engineering_assembly (mécanisme)"}, "scene": 0,
           "scenes": [{"name": "mecanisme", "nodes": [0]}], "nodes": noeuds, "meshes": maillages, "materials": materiaux}
    if canaux:
        doc["animations"] = [{"name": "mecanisme", "channels": canaux, "samplers": echant}]
    doc["accessors"] = tampon.accesseurs
    doc["bufferViews"] = tampon.vues
    while len(tampon.donnees) % 4:
        tampon.donnees.append(0)
    doc["buffers"] = [{"byteLength": len(tampon.donnees)}]
    doc["extras"] = {"aurora_mecanisme": {"schema": "aurora.mecanisme.v1", "liaisons": liaisons_doc, "chronologie": chrono,
                                          "filets_reels": filets, "unites": "glTF en mètres ; cotes en mm",
                                          "convention": "+Y haut, face avant +Z, droite vue de face +X"}}
    ex._ecrire_glb(chemin, doc, bytes(tampon.donnees))
    return {"chemin": str(chemin), "duree_s": round(t, 3), "chronologie": chrono, "filets_reels": filets,
            "corps_mobiles": len(lignes)}


def concevoir_mecanisme(exigences: dict[str, Any], dossier, *, demande: str = "", rendre_f3d: bool = True) -> dict[str, Any]:
    """Conception complète par le pipeline d'assemblage, puis contrôle de course sur les solides finaux et fichier
    du mécanisme animé (filets réels). `concevoir` ne rendant que son rapport, les solides sont reconstruits par
    les mêmes étapes, déterministes."""
    import json as _json
    import shutil
    import subprocess
    from pathlib import Path
    from application import engineering_assembly_pipeline as pl
    from application.engineering_assembly_checks import construire
    dossier = Path(dossier)
    rapport = pl.concevoir(copy.deepcopy(exigences), dossier, demande=demande, rendre_f3d=rendre_f3d)
    decisions: list[dict[str, Any]] = []
    g = pl.fermetures_sans_outil(normaliser(copy.deepcopy(exigences)), decisions)
    g = decomposer_contenants(developper_motifs(g, decisions), decisions)
    pieces = placer(g, decisions)
    resultats, _ = pl.generer_liaisons(g, pieces, decisions)
    construire(pieces, resultats)
    controle = controle_mecanismes(g, pieces)
    fichier = ecrire_mecanisme_gltf(dossier / "modele" / "mecanisme.glb", g, pieces) if g.get("_mecanismes") else None
    rapport["controles"]["mecanisme"] = {**controle, "chaines": _json_sur([{k: v for k, v in m.items()} for m in g["_mecanismes"]])}
    rapport["verdict"] = "conforme" if all(c["ok"] for c in rapport["controles"].values()) else "non_conforme"
    rapport["fichiers"]["mecanisme"] = fichier["chemin"] if fichier else None
    rapport["mecanisme"] = fichier
    if fichier and rendre_f3d:
        f3d = str(Path.home() / ".local" / "bin" / "f3d")
        if Path(f3d).is_file() or shutil.which("f3d"):
            f3d = f3d if Path(f3d).is_file() else shutil.which("f3d")
            apercus = dossier / "apercus"
            apercus.mkdir(parents=True, exist_ok=True)
            from application import engineering_assembly_export as ex
            studio = ex.environnement_studio(dossier / "travail" / "studio.png")
            rendus = {}
            for nom, tt in (("f3d_07_mecanisme_repos.png", 0.0), ("f3d_08_mecanisme_butee.png", (fichier["chronologie"] or [{}])[0].get("fin_s", 0.0))):
                sortie = apercus / nom
                subprocess.run([f3d, fichier["chemin"], f"--output={sortie}", "--camera-direction=-1,-0.78,-1.3",
                                "--resolution=1100,858", "--up=+Y", "--ambient-occlusion=true", "--anti-aliasing=true",
                                "--tone-mapping=true", "--grid=false", "--axis=false", "--filename=false",
                                "--bg-color=0.86,0.88,0.91", "--animation-progress=false", "--progress=false",
                                f"--hdri-file={studio}", "--hdri-ambient=true", "--animation-index=0",
                                f"--animation-time={tt}"], check=False, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=180)
                if sortie.is_file():
                    rendus[nom] = str(sortie)
            rapport["fichiers"]["apercus"] = {**(rapport["fichiers"].get("apercus") or {}), **rendus}
    (dossier / "rapport.json").write_text(_json.dumps(rapport, ensure_ascii=False, indent=2, default=pl._json), encoding="utf-8")
    return rapport
