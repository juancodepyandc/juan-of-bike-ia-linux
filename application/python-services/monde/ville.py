"""Villes procédurales du moteur « monde » : réseau de rues, îlots, zones, parcelles, bâtiments, mobilier.

Toutes les lois sont générales (aucune règle par sujet ni par lieu) et tirent leurs paramètres des
vocabulaires fermés (ZONES_VILLE, STYLES_ARCHI, MATERIAUX, CATEGORIES) :

- RÉSEAU selon la trame : « grille » (pas d'îlot déduit des parcelles des zones demandées), « grille_irreguliere »
  (nœuds décalés, rues supprimées donc îlots fusionnés), « radiale » (anneaux et rayons autour d'un centre,
  rayons dédoublés quand l'arc devient trop long), « organique » (rues germes sinueuses puis découpe
  récursive de tout îlot trop grand par une rue courbe raccordée aux rues existantes). Toute rue a un profil :
  deux trottoirs de 2 à 4 m, des voies de circulation, du stationnement si la chaussée le permet.
- ÎLOTS = rectangle de la ville moins l'emprise des rues (et de la rivière avec ses quais) ; chaque îlot
  touche une rue. ZONES : chaque zone reçoit sa part de surface (± 15 %), les plus intenses (étages × commerce)
  au centre, les moins intenses en périphérie, la place au cœur, les parcs en îlots entiers à mi-distance ;
  un îlot frontière est coupé pour tenir les parts. L'EAU est une rivière qui traverse la ville, bordée de
  quais et de rues de quai ; les rues qui la franchissent sont des ponts espacés, les autres s'arrêtent au quai.
- PARCELLES par découpe récursive orientée (perpendiculaire au grand axe) jusqu'à la surface de parcelle
  de la zone ; une parcelle sans façade sur rue reste un jardin ou une cour.
- BÂTIMENTS dans le repère de la façade sur rue : retrait de la zone, écarts latéraux, profondeur bâtie ;
  formes rectangle, L (toujours sur une parcelle d'angle mitoyenne), U, cour, tour (socle + fût en retrait).
  Étages tirés dans la fourchette de la zone (plus hauts vers le centre), hauteur d'étage, toits et façades
  du style ; rez-de-chaussée en « vitrine » selon la part de commerce de la zone.
- UV DE FAÇADE (exception volontaire à la convention « UV en mètres » de `monde.ir`) : un carreau de matériau
  de façade = une travée × un étage. On écrit v (en mètres-motif) = (y − y_ref) × taille_m / hauteur_d_étage et
  u part de 0 à chaque coin de façade, mis à l'échelle pour qu'une façade compte un nombre ENTIER de travées.
  L'exporteur divisant par taille_m, chaque étage occupe exactement une rangée de fenêtres.
- RUES : chaussée en asphalte, pointillés de voies, passages piétons aux carrefours, trottoirs surélevés
  avec bordures ; lampadaires tous les ~30 m en quinconce tournés vers la chaussée ; arbres d'alignement tous
  les ~12 m le long des îlots qui en portent ; bancs et corbeilles de loin en loin ; voitures garées le long
  des bordures à stationnement, dans le sens de la circulation. PARCS : herbe, allées en gravier, arbres,
  bancs, fontaine ; PLACES : pavés, fontaine, bancs tournés vers elle, arbres en bordure.

Le mobilier et la végétation sont fabriqués par `fabrique(categorie, graine, options) -> Objet` (le vrai
générateur d'objets à l'intégration, `objet_provisoire` sinon) ; un petit nombre de variantes par catégorie
est réutilisé et le budget de triangles est tenu en éclaircissant la végétation (rapporté).
"""
from __future__ import annotations

import colorsys
import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import trimesh
from shapely import contains_xy
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import linemerge, substring, unary_union
from shapely.strtree import STRtree

from monde import geometrie as g
from monde import vocabulaire as voc
from monde.ir import Instance, Noeud, Objet, Partie, Pose
from monde.paysage import (Espece, Fabrique, _graine, disperser_positions, maillage_brut, objet_provisoire,
                           triangles_objet)

__all__ = ["ZoneDemandee", "PlanVille", "concevoir_ville", "construire_ville", "objet_provisoire",
           "maillage_batiment", "profil_rue"]

HAUT_TROTTOIR = 0.15            # dessus des trottoirs, îlots, quais (m) ; chaussée à 0
NIVEAU_RIVIERE = -1.8           # surface de l'eau
FOND_RIVIERE = -3.4
LARGEUR_QUAI = 4.0              # promenade de quai entre l'eau et la rue de quai
BUDGET_VILLE = 1_500_000

# Connaissances générales sur les zones (une ligne par clé de ZONES_VILLE, testé) — ce que le vocabulaire
# ne dit pas encore : sol de l'îlot, écart latéral entre bâtiments, profondeur bâtie (None : toute la
# parcelle), largeur maximale d'une maison, formes possibles, rues bordées d'arbres.
GABARITS_ZONE: dict[str, dict[str, Any]] = {
    "pavillonnaire": {"sol": "herbe", "ecart_lateral": 3.0, "profondeur_bati": (9.0, 12.0), "largeur_max": 14.0,
                      "formes": ("rect", "L"), "arbres_rue": True, "jardin": True},
    "residentiel": {"sol": "herbe", "ecart_lateral": 0.0, "profondeur_bati": (12.0, 16.0), "largeur_max": None,
                    "formes": ("rect", "L", "U", "cour"), "arbres_rue": True, "jardin": True},
    "centre": {"sol": "paves", "ecart_lateral": 0.0, "profondeur_bati": (14.0, 20.0), "largeur_max": None,
               "formes": ("rect", "L", "cour"), "arbres_rue": True, "jardin": False},
    "affaires": {"sol": "paves", "ecart_lateral": 10.0, "profondeur_bati": None, "largeur_max": None,
                 "formes": ("tour",), "arbres_rue": False, "jardin": False},
    "industriel": {"sol": "asphalte", "ecart_lateral": 6.0, "profondeur_bati": None, "largeur_max": None,
                   "formes": ("rect",), "arbres_rue": False, "jardin": False},
    "parc": {"sol": "herbe", "arbres_rue": True},
    "place": {"sol": "paves", "arbres_rue": True},
    "eau": {"sol": "terre", "arbres_rue": False},
}

# Matériau uni d'un matériau de façade (acrotères, pignons, lucarnes) : même famille, sans fenêtres.
MATERIAU_UNI = {"facade_enduit": "platre_peint", "facade_brique": "brique", "facade_pierre": "pierre",
                "facade_beton": "beton_cire", "facade_bois": "lambris", "mur_rideau": "metal_noir",
                "vitrine": "metal_noir"}
FACADES_TEINTABLES = ("facade_enduit",)        # l'enduit se peint ; pierre, brique et béton restent naturels
PENTES_TOITURE = {"tuile": (28.0, 38.0), "ardoise": (38.0, 50.0), "zinc": (25.0, 35.0)}
TEINTES_AUTOMOBILES = ("blanc", "noir", "gris", "gris_clair", "anthracite", "bleu_marine", "rouge", "bordeaux",
                       "bleu_nuit", "beige")
VEGETATION_PARC = [("arbre", "feuillu", 70.0), ("arbre", "bouleau", 12.0), ("buisson", None, 50.0)]
VEGETATION_JARDIN = [("arbre", "fruitier", 35.0), ("arbre", "feuillu", 15.0), ("buisson", None, 80.0)]
ETAGES_TOUR = 9                 # à partir de là : toit plat, façade de tour, socle et fût


# ── Programme ──────────────────────────────────────────────────────────────────────────────────────
@dataclass
class ZoneDemandee:
    type: str
    part: float

    def __post_init__(self) -> None:
        if self.type not in voc.ZONES_VILLE:
            raise KeyError(f"zone de ville hors vocabulaire : {self.type!r}")
        if not (self.part > 0):
            raise ValueError(f"part de zone non positive : {self.part!r}")


def profil_rue(largeur: float) -> dict[str, Any]:
    """Profil en travers d'une rue de `largeur` m : trottoirs (2-4 m), chaussée, voies, stationnement."""
    trottoir = float(np.clip(largeur / 6.0, 2.0, 4.0))
    chaussee = max(3.0, largeur - 2.0 * trottoir)
    stationnement = 2 if chaussee >= 10.0 else (1 if chaussee >= 8.0 else 0)
    reste = chaussee - 2.1 * stationnement
    voies = max(1 if reste < 5.5 else 2, int(reste // 3.0))
    if voies > 2 and voies % 2:
        voies -= 1                                     # sens équilibrés
    return {"largeur": float(largeur), "trottoir": trottoir, "chaussee": chaussee, "voies": voies,
            "largeur_voie": reste / voies, "stationnement": stationnement}


# ── Plan ───────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Rue:
    ligne: LineString
    largeur: float
    rang: str = "secondaire"            # principale | secondaire | quai
    pont: bool = False

    @property
    def profil(self) -> dict[str, Any]:
        return profil_rue(self.largeur)


@dataclass
class Volume:
    """Pavé orienté d'un bâtiment : centre (cx, cz), axe u d'angle `theta` (longueur `lu`), axe v à +90°
    (profondeur `lv`), de y0 à y1, coiffé de `toit` (None : couvert par un autre volume).
    `libre` : prisme sur un polygone quelconque (bande bâtie le long d'une rue courbe, cour) — seuls les toits
    plat, terrasse et mansarde s'y appliquent ; les toits à pans exigent un pavé."""
    cx: float
    cz: float
    theta: float
    lu: float
    lv: float
    y0: float
    y1: float
    toit: str | None
    libre: Polygon | None = None

    @property
    def axes(self) -> tuple[np.ndarray, np.ndarray]:
        t = np.array([math.cos(self.theta), math.sin(self.theta)])
        return t, np.array([-t[1], t[0]])

    def coins(self) -> np.ndarray:
        t, n = self.axes
        c = np.array([self.cx, self.cz])
        hu, hv = self.lu / 2.0, self.lv / 2.0
        return np.array([c - hu * t - hv * n, c + hu * t - hv * n, c + hu * t + hv * n, c - hu * t + hv * n])

    @property
    def polygone(self) -> Polygon:
        return self.libre if self.libre is not None else Polygon(self.coins())


@dataclass
class Batiment:
    volumes: list[Volume]
    etages: int
    hauteur_etage: float
    hauteur_rdc: float
    facade: str
    toiture: str
    toit: str
    commerce: bool
    forme: str
    base: float = HAUT_TROTTOIR
    # maison VISITABLE (monde.univers) : un logement planifié et meublé, aux vrais murs percés, remplace
    # l'enveloppe ; seule la couverture reste dessinée ici
    visitable: bool = False
    style: str = ""

    @property
    def emprise(self) -> Polygon:
        return unary_union([v.polygone for v in self.volumes])

    @property
    def hauteur(self) -> float:
        return max(v.y1 for v in self.volumes) - self.base


@dataclass
class Lot:
    polygone: Polygon
    batiment: Batiment | None = None


@dataclass
class Ilot:
    polygone: Polygon
    zone: str = ""
    lots: list[Lot] = field(default_factory=list)
    distance: float = 0.0               # du centre de la ville (centroïde), en m


@dataclass
class Placement:
    """Objet à poser : catégorie du vocabulaire, position (x, z), lacet (face, voir monde.ir), options."""
    categorie: str
    x: float
    z: float
    lacet: float
    options: dict = field(default_factory=dict)
    y: float = HAUT_TROTTOIR


@dataclass
class PlanVille:
    taille: tuple[float, float]
    trame: str
    style: str
    graine: int
    rues: list[Rue]
    chaussee: BaseGeometry
    trottoirs: BaseGeometry
    emprise_rues: BaseGeometry
    ilots: list[Ilot]
    eau: Polygon | None
    quais: BaseGeometry | None
    ponts: list[dict]
    intersections: list[tuple[float, float]]
    segments: list[dict]
    passages: list[Polygon]
    marquages: list[Polygon]
    allees: BaseGeometry | None
    mobilier: list[Placement]
    parts_demandees: dict[str, float]
    parts_mesurees: dict[str, float]
    centre: tuple[float, float] = (0.0, 0.0)
    options: dict = field(default_factory=dict)
    rapport: dict = field(default_factory=dict)

    @property
    def rectangle(self) -> Polygon:
        w, d = self.taille
        return box(-w / 2.0, -d / 2.0, w / 2.0, d / 2.0)

    def batiments(self) -> list[tuple[Ilot, Lot, Batiment]]:
        return [(i, l, l.batiment) for i in self.ilots for l in i.lots if l.batiment is not None]


# ── Outils géométriques ────────────────────────────────────────────────────────────────────────────
def _polygones(geom) -> list[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    return [p for p in getattr(geom, "geoms", []) if isinstance(p, Polygon)]


def _lignes(geom) -> list[LineString]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom]
    sortie = []
    for p in getattr(geom, "geoms", []):
        sortie.extend(_lignes(p))
    return sortie


def _grand_axe(poly: Polygon) -> tuple[np.ndarray, float, float]:
    """Direction unitaire du grand côté du rectangle orienté minimal, longueur et largeur."""
    mrr = poly.minimum_rotated_rectangle
    c = np.asarray(mrr.exterior.coords)[:4]
    a, b = c[1] - c[0], c[2] - c[1]
    la, lb = float(np.hypot(*a)), float(np.hypot(*b))
    if la >= lb:
        return a / max(la, 1e-12), la, lb
    return b / max(lb, 1e-12), lb, la


def _demi_plan(point: np.ndarray, normale: np.ndarray, etendue: float) -> Polygon:
    """Demi-plan {p : (p − point)·normale ≥ 0} borné à `etendue`."""
    t = np.array([-normale[1], normale[0]])
    p = np.asarray(point)
    return Polygon([p - t * etendue, p + t * etendue, p + t * etendue + normale * etendue,
                    p - t * etendue + normale * etendue])


def _couper(poly: Polygon, fraction: float, axe: np.ndarray | None = None) -> tuple[Polygon, Polygon] | None:
    """Coupe perpendiculairement au grand axe pour que la première part fasse `fraction` de l'aire."""
    if axe is None:
        axe, _, _ = _grand_axe(poly)
    pts = np.asarray(poly.exterior.coords)
    proj = pts @ axe
    lo, hi = float(proj.min()), float(proj.max())
    etendue = 4.0 * (hi - lo + 10.0)
    centre = np.asarray(poly.centroid.coords[0])
    base = centre - (centre @ axe) * axe
    a, b = lo, hi
    for _ in range(32):
        m = 0.5 * (a + b)
        gauche = poly.difference(_demi_plan(base + m * axe, axe, etendue))
        if gauche.area / poly.area < fraction:
            a = m
        else:
            b = m
    m = 0.5 * (a + b)
    gauche = poly.difference(_demi_plan(base + m * axe, axe, etendue))
    droite = poly.intersection(_demi_plan(base + m * axe, axe, etendue))
    pg, pd = _polygones(gauche), _polygones(droite)
    if not pg or not pd:
        return None
    return max(pg, key=lambda p: p.area), max(pd, key=lambda p: p.area)


def _orienter_up(faces: np.ndarray, sommets: np.ndarray, normale: np.ndarray) -> np.ndarray:
    """Retourne les faces dont l'ordre ne donne pas la normale voulue."""
    faces = np.asarray(faces).copy()
    v = sommets[faces]
    nf = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])
    mauvais = (nf @ normale) < 0
    faces[mauvais] = faces[mauvais][:, ::-1]
    return faces


def dalle_plate(geom, y: float) -> trimesh.Trimesh:
    """Surface horizontale sans épaisseur (marquages, chaussée, toits) à y, normale +Y, UV (x, −z) m."""
    morceaux = []
    for poly in _polygones(geom):
        if poly.area < 1e-4:
            continue
        v2, f = trimesh.creation.triangulate_polygon(poly)
        v2 = np.asarray(v2, dtype=np.float64)
        if not len(f):
            continue
        v = np.column_stack([v2[:, 0], np.full(len(v2), y), v2[:, 1]])
        f = _orienter_up(np.asarray(f), v, np.array([0.0, 1.0, 0.0]))
        morceaux.append(maillage_brut(v, f, np.tile([0.0, 1.0, 0.0], (len(v), 1)), np.column_stack([v2[:, 0], -v2[:, 1]])))
    return g.fusionner(morceaux)


def dalle(geom, y_dessus: float, epaisseur: float) -> trimesh.Trimesh:
    """Dalle (trottoir, îlot, quai) : dessus à y_dessus, chants verticaux (les bordures)."""
    return g.fusionner([g.plaque(p, epaisseur, y=y_dessus) for p in _polygones(geom) if p.area > 1e-3])


def _quad(p0, p1, p2, p3, normale, uv) -> trimesh.Trimesh:
    v = np.array([p0, p1, p2, p3], dtype=np.float64)
    f = _orienter_up(np.array([[0, 1, 2], [0, 2, 3]]), v, np.asarray(normale, dtype=np.float64))
    return maillage_brut(v, f, np.tile(normale, (4, 1)), np.asarray(uv, dtype=np.float64))


def _repere(m: trimesh.Trimesh, cx: float, cz: float, theta: float) -> trimesh.Trimesh:
    """Local (x le long de u, z le long de v = u tourné de +90° dans le plan (x, z)) → monde. Rotation propre :
    l'ordre des faces et les normales restent cohérents."""
    if m is None or not len(m.faces):
        return m
    c, s = math.cos(theta), math.sin(theta)
    R = np.array([[c, 0.0, -s], [0.0, 1.0, 0.0], [s, 0.0, c]])     # colonnes : u, y, v  (v = (−s, c))
    v = np.asarray(m.vertices) @ R.T + np.array([cx, 0.0, cz])
    nrm = np.asarray(m.vertex_normals) @ R.T
    uv = getattr(m.visual, "uv", None)
    return maillage_brut(v, m.faces, nrm, np.zeros((len(v), 2)) if uv is None else uv)


# ── Réseaux de rues ────────────────────────────────────────────────────────────────────────────────
def _parcelle_moyenne(zones: list[ZoneDemandee]) -> float:
    """Moyenne GÉOMÉTRIQUE pondérée des parcelles des zones bâties : une zone à très grandes parcelles
    (tours, entrepôts) ne doit pas imposer ses îlots géants à toute la ville."""
    baties = [(z, voc.ZONES_VILLE[z.type]) for z in zones if voc.ZONES_VILLE[z.type]["batie"]]
    if not baties:
        return 900.0
    total = sum(z.part for z, _ in baties)
    return math.exp(sum(z.part * math.log(0.5 * (s["parcelle"][0] + s["parcelle"][1])) for z, s in baties) / total)


def dimensions_ilot(zones: list[ZoneDemandee]) -> tuple[float, float]:
    """(longueur, profondeur) d'îlot : deux rangées de parcelles moyennes (façade f, profondeur 1,25 f),
    bornées aux îlots urbains réels (40-110 m de profondeur, 60-170 m de longueur)."""
    a = _parcelle_moyenne(zones)
    facade = math.sqrt(a / 1.25)
    profondeur = float(np.clip(2.0 * 1.25 * facade, 40.0, 110.0))
    longueur = float(np.clip(1.6 * profondeur, 60.0, 170.0))
    return longueur, profondeur


def _trame_grille(W: float, D: float, lx: float, lz: float, largeur: float, rng: np.random.Generator,
                  irreguliere: bool) -> list[tuple[LineString, str]]:
    """Treillis de rues : chaque axe est divisé en un nombre ENTIER d'îlots (pas d'îlot rogné en bordure) ;
    la rue la plus proche du centre est principale. Irrégulière : nœuds décalés, rues retirées."""
    nx, nz = max(1, int(round(W / (lx + largeur)))), max(1, int(round(D / (lz + largeur))))
    xs = [-W / 2.0 + W * i / nx for i in range(nx + 1)]
    zs = [-D / 2.0 + D * j / nz for j in range(nz + 1)]
    i_princ = min(range(1, nx), key=lambda i: abs(xs[i]), default=-1)
    j_princ = min(range(1, nz), key=lambda j: abs(zs[j]), default=-1)
    noeuds = {}
    for i, x in enumerate(xs):
        for j, z in enumerate(zs):
            if irreguliere and 0 < i < nx and 0 < j < nz:
                x2, z2 = x + rng.normal(0.0, 0.1 * W / nx), z + rng.normal(0.0, 0.1 * D / nz)
            elif irreguliere and (0 < i < nx or 0 < j < nz):       # sur un bord : glisse le long du bord
                x2 = x + (rng.normal(0.0, 0.1 * W / nx) if 0 < i < nx else 0.0)
                z2 = z + (rng.normal(0.0, 0.1 * D / nz) if 0 < j < nz else 0.0)
            else:
                x2, z2 = x, z
            noeuds[(i, j)] = (x2, z2)
    aretes = []
    for (i, j) in noeuds:
        for di, dj in ((1, 0), (0, 1)):
            if (i + di, j + dj) not in noeuds:
                continue
            if (dj == 1 and i in (0, nx)) or (di == 1 and j in (0, nz)):
                continue                                        # pas de rue le long du bord de la ville
            principale = (di == 1 and j == j_princ) or (dj == 1 and i == i_princ)
            aretes.append(((i, j), (i + di, j + dj), principale))
    if irreguliere:
        import networkx as nx
        graphe = nx.Graph()
        graphe.add_edges_from((a, b) for a, b, _ in aretes)
        touches: set = set()
        retirees = set()
        ordre = rng.permutation(len(aretes))
        for k in ordre:
            a, b, principale = aretes[k]
            interieur = all(abs(noeuds[n][0]) < W / 2.0 - 10 and abs(noeuds[n][1]) < D / 2.0 - 10 for n in (a, b))
            if principale or not interieur or a in touches or b in touches or rng.random() > 0.22:
                continue
            graphe.remove_edge(a, b)
            if nx.is_connected(graphe) and graphe.degree(a) >= 2 and graphe.degree(b) >= 2:
                retirees.add(k)
                touches.update((a, b))
            else:
                graphe.add_edge(a, b)
        aretes = [a for k, a in enumerate(aretes) if k not in retirees]
    # Une rue = une ligne du treillis, d'un seul tenant tant qu'aucune arête n'en a été retirée.
    groupes: dict[tuple, list] = defaultdict(list)
    for a, b, p in aretes:
        cle = ("x", a[0]) if a[0] == b[0] else ("z", a[1])
        groupes[cle].append((a, b, p))
    sortie = []
    for cle, liste in groupes.items():
        fusion = linemerge([LineString([noeuds[a], noeuds[b]]) for a, b, _ in liste])
        rang = "principale" if any(p for _, _, p in liste) else "secondaire"
        sortie.extend((l, rang) for l in _lignes(fusion))
    return sortie


def _cercle(r: float, theta0: float = 0.0, pas: float = 8.0) -> LineString:
    n = max(16, int(2 * math.pi * r / pas))
    t = theta0 + np.linspace(0.0, 2 * math.pi, n + 1)
    return LineString(np.column_stack([r * np.cos(t), r * np.sin(t)]))


def _trame_radiale(W: float, D: float, longueur: float, profondeur: float, largeur: float,
                   rng: np.random.Generator) -> list[tuple[LineString, str]]:
    r_max = math.hypot(W, D) / 2.0 + largeur
    r0 = float(np.clip(0.45 * profondeur, 18.0, 40.0))
    pas = profondeur + largeur
    rayons = []
    r = r0
    while r < r_max:
        rayons.append(r)
        r += pas
    theta0 = rng.uniform(0.0, 2 * math.pi)
    lignes = [(_cercle(r, theta0), "secondaire") for r in rayons]
    n = 8 if 2 * math.pi * r0 / 8 > 0.0 else 6
    angles = [theta0 + 2 * math.pi * k / n for k in range(n)]
    debut = {a: r0 for a in angles}
    for r in rayons[1:]:
        if 2 * math.pi * r / len(angles) > 1.6 * longueur:
            nouveaux = [a + math.pi / len(angles) for a in angles]
            for a in nouveaux:
                debut[a] = r
            angles = sorted(angles + nouveaux)
    for a in angles:
        d = np.array([math.cos(a), math.sin(a)])
        lignes.append((LineString([d * debut[a], d * r_max]), "principale" if debut[a] == r0 else "secondaire"))
    return lignes


def _marche(depart: np.ndarray, cap: float, rect: Polygon, rng: np.random.Generator, pas: float = 20.0,
            bruit_deg: float = 7.0) -> list[np.ndarray]:
    pts = [depart]
    p = depart.copy()
    for _ in range(400):
        cap += math.radians(rng.normal(0.0, bruit_deg))
        p = p + pas * np.array([math.cos(cap), math.sin(cap)])
        pts.append(p.copy())
        if not rect.buffer(30.0).contains(Point(p)):
            break
    return pts


def _trame_organique(W: float, D: float, longueur: float, profondeur: float, largeur: float,
                     rng: np.random.Generator) -> list[tuple[LineString, str]]:
    rect = box(-W / 2.0, -D / 2.0, W / 2.0, D / 2.0)
    lignes: list[tuple[LineString, str]] = []
    cap0 = rng.uniform(0, math.pi)
    for k in range(2):
        cap = cap0 + k * math.pi / 2.0 + rng.normal(0, 0.2)
        depart = rng.normal(0.0, 0.08 * min(W, D), 2)
        aller = _marche(depart, cap, rect, rng)
        retour = _marche(depart, cap + math.pi, rect, rng)
        lignes.append((LineString(retour[::-1] + aller[1:]), "principale"))
    aire_max = longueur * profondeur
    reseau = unary_union([l for l, _ in lignes] + [rect.exterior])
    ilots = [p for p in _polygones(rect.difference(unary_union([l.buffer(largeur / 2.0) for l, _ in lignes])))]
    essais = 0
    while essais < 400:
        essais += 1
        facteurs = [0.75 + 0.6 * ((_graine(round(p.centroid.x), round(p.centroid.y)) % 1000) / 1000.0) for p in ilots]
        grands = [(p.area / f, p) for p, f in zip(ilots, facteurs) if p.area > aire_max * f]
        if not grands:
            break
        _, b = max(grands, key=lambda t: t[0])
        axe, la, lb = _grand_axe(b)
        perp = np.array([-axe[1], axe[0]])
        c = np.asarray(b.representative_point().coords[0]) if not b.contains(b.centroid) else np.asarray(b.centroid.coords[0])
        angle = math.radians(rng.normal(0.0, 12.0))
        d = perp * math.cos(angle) + axe * math.sin(angle)
        n = np.array([-d[1], d[0]])
        T = lb + 2.0 * largeur
        t = np.linspace(-1.6, 1.6, 17) * T
        courbure = rng.normal(0.0, 0.08) * T
        pts = c[None, :] + t[:, None] * d[None, :] + (courbure * (t / T) ** 2)[:, None] * n[None, :]
        longue = LineString(pts)
        inter = longue.intersection(reseau)
        candidats = [q for q in getattr(inter, "geoms", [inter]) if not q.is_empty]
        params = sorted(longue.project(Point(q.coords[0])) for q in candidats if hasattr(q, "coords"))
        milieu = longue.project(Point(c))
        avant = [p for p in params if p < milieu - 1.0]
        apres = [p for p in params if p > milieu + 1.0]
        ilots.remove(b)
        if not avant or not apres:
            continue
        rue = substring(longue, avant[-1], apres[0])
        if rue.length < 15.0:
            continue
        lignes.append((rue, "secondaire"))
        reseau = unary_union([reseau, rue])
        ilots.extend(p for p in _polygones(b.difference(rue.buffer(largeur / 2.0))) if p.area > 50.0)
    return lignes


# ── Rivière ────────────────────────────────────────────────────────────────────────────────────────
def _courbe_riviere(W: float, D: float, rng: np.random.Generator) -> LineString:
    long_x = rng.random() < 0.5
    L, l = (W, D) if long_x else (D, W)
    t = np.linspace(-0.7 * L, 0.7 * L, 80)
    angle = rng.normal(0.0, 0.25)
    amp = rng.uniform(0.05, 0.1) * l
    lam = rng.uniform(0.9, 1.4) * L
    ph = rng.uniform(0, 2 * math.pi)
    off = rng.uniform(-0.12, 0.12) * l + amp * np.sin(2 * math.pi * t / lam + ph)
    u = np.array([math.cos(angle), math.sin(angle)])
    v = np.array([-u[1], u[0]])
    pts = t[:, None] * u[None, :] + off[:, None] * v[None, :]
    if not long_x:
        pts = pts[:, ::-1]
    return LineString(pts)


# ── Zones ──────────────────────────────────────────────────────────────────────────────────────────
def intensite_zone(zone: str) -> float:
    """Intensité urbaine d'une zone bâtie (log des étages moyens + part de commerce) : plus c'est intense,
    plus près du centre. Place : cœur ; parc : mi-distance (traité à part) ; eau : hors classement."""
    s = voc.ZONES_VILLE[zone]
    if zone == "place":
        return 10.0
    if not s["batie"]:
        return -1.0
    return math.log1p(0.5 * (s["etages"][0] + s["etages"][1])) + s["commerce"]


def _affecter_zones(ilots: list[Ilot], cibles: dict[str, float], centre: np.ndarray, rmax: float,
                    rng: np.random.Generator) -> list[Ilot]:
    """Affecte une zone à chaque îlot pour approcher les aires cibles (m²). Îlots entiers d'abord ; un
    îlot frontière est coupé (perpendiculairement à son grand axe) quand cela rapproche de la cible."""
    libres = sorted(ilots, key=lambda i: i.distance)
    affectes: list[Ilot] = []
    reste = {z: a for z, a in cibles.items()}

    def prendre(ilot: Ilot, zone: str) -> None:
        ilot.zone = zone
        affectes.append(ilot)
        reste[zone] -= ilot.polygone.area
        libres.remove(ilot)

    def couper_et_prendre(ilot: Ilot, zone: str, besoin: float) -> bool:
        f = besoin / ilot.polygone.area
        if not (0.15 < f < 0.85) or besoin < 600.0:
            return False
        parts = _couper(ilot.polygone, f)
        if parts is None:
            return False
        a, b = parts
        # la part prise est la plus proche du centre de la zone voulue (près du centre si intense)
        da, db = Point(a.centroid).distance(Point(centre)), Point(b.centroid).distance(Point(centre))
        prise, laissee = (a, b) if (da <= db) == (intensite_zone(zone) >= 1.5) else (b, a)
        if prise is b:
            parts2 = _couper(ilot.polygone, 1.0 - f)
            if parts2 is None:
                return False
            laissee, prise = parts2
        i1 = Ilot(prise, zone, distance=Point(prise.centroid).distance(Point(centre)))
        i2 = Ilot(laissee, "", distance=Point(laissee.centroid).distance(Point(centre)))
        libres.remove(ilot)
        libres.append(i2)
        libres.sort(key=lambda i: i.distance)
        i1.zone = zone
        affectes.append(i1)
        reste[zone] -= prise.area
        return True

    # Place(s) : les îlots les plus centraux dont l'aire approche la cible.
    def entier_ou_coupe(ilot: Ilot, zone: str) -> bool:
        """Prend l'îlot entier s'il tient dans la cible (+10 %), sinon le coupe ; à défaut, le prend entier
        seulement si cela rapproche de la cible. Rend False quand la zone est servie."""
        a, besoin = ilot.polygone.area, reste[zone]
        if a <= 1.1 * besoin:
            prendre(ilot, zone)
            return True
        if couper_et_prendre(ilot, zone, besoin):
            return False
        if a - besoin < besoin:
            prendre(ilot, zone)
        return False

    if "place" in reste:
        while reste["place"] > 300.0 and libres:
            candidats = libres[: max(3, len(libres) // 6)]
            meilleur = min(candidats, key=lambda i: abs(i.polygone.area - reste["place"]) + 0.5 * i.distance)
            if not entier_ou_coupe(meilleur, "place"):
                break
    # Parcs : îlots ENTIERS à mi-distance, éloignés les uns des autres.
    if "parc" in reste:
        parcs: list[Ilot] = []
        while reste["parc"] > 0.08 * cibles["parc"] and libres:
            def score(i: Ilot) -> float:
                ecart = abs(i.polygone.area - reste["parc"]) / max(reste["parc"], 1.0)
                mi = abs(i.distance / max(rmax, 1.0) - 0.45)
                eloigne = min((Point(i.polygone.centroid).distance(p.polygone.centroid) for p in parcs), default=rmax)
                return ecart + mi - 0.5 * eloigne / max(rmax, 1.0)
            meilleur = min(libres, key=score)
            a_m, besoin = meilleur.polygone.area, reste["parc"]
            if a_m <= 1.15 * besoin:                          # un îlot entier tient dans la tolérance
                prendre(meilleur, "parc")
                parcs.append(meilleur)
                continue
            if couper_et_prendre(meilleur, "parc", besoin):   # sinon le parc ne prend qu'une part de l'îlot
                parcs.append(affectes[-1])
                break
            if a_m - besoin < besoin:
                prendre(meilleur, "parc")
                parcs.append(meilleur)
            break
    # Zones bâties : par intensité décroissante, du centre vers la périphérie.
    baties = sorted((z for z in reste if voc.ZONES_VILLE[z]["batie"]), key=lambda z: -intensite_zone(z))
    for k, zone in enumerate(baties):
        derniere = k == len(baties) - 1
        while libres and (derniere or reste[zone] > 0.05 * cibles[zone]):
            ilot = libres[0] if intensite_zone(zone) >= 1.0 or derniere else libres[-1]
            a = ilot.polygone.area
            if derniere or a <= reste[zone] + 0.08 * cibles[zone]:      # l'îlot entier reste dans la tolérance
                prendre(ilot, zone)
                continue
            if not couper_et_prendre(ilot, zone, reste[zone]) and a - reste[zone] < reste[zone]:
                prendre(ilot, zone)                                     # entier : plus juste que rien
            break
    # Reliquats : à la zone bâtie la plus déficitaire (ou à la plus intense).
    for ilot in list(libres):
        zone = max(baties, key=lambda z: reste[z]) if baties else next(iter(cibles))
        prendre(ilot, zone)
    return affectes


# ── Parcelles et bâtiments ─────────────────────────────────────────────────────────────────────────
def _lotir(ilot: Polygon, amin: float, amax: float, rng: np.random.Generator, profondeur: int = 0) -> list[Polygon]:
    if ilot.area <= amax or profondeur > 12:
        return [ilot]
    axe, la, lb = _grand_axe(ilot)
    f = float(np.clip(rng.normal(0.5, 0.08), 0.32, 0.68))
    parts = _couper(ilot, f, axe)
    if parts is None:
        return [ilot]
    a, b = parts
    if min(a.area, b.area) < 0.45 * amin:
        return [ilot]
    return _lotir(a, amin, amax, rng, profondeur + 1) + _lotir(b, amin, amax, rng, profondeur + 1)


def _facade_sur_rue(lot: Polygon, ilot: Polygon) -> list[tuple[np.ndarray, np.ndarray]]:
    """Segments du contour du lot qui bordent l'îlot (donc la rue), du plus long au plus court."""
    bord = ilot.exterior.buffer(0.6)
    segs = []
    c = np.asarray(lot.exterior.coords)
    for p, q in zip(c[:-1], c[1:]):
        if np.hypot(*(q - p)) < 0.5:
            continue
        s = LineString([p, q])
        if s.intersection(bord).length > 0.6 * s.length:
            segs.append((p, q))
    return sorted(segs, key=lambda pq: -np.hypot(*(pq[1] - pq[0])))


def _rect_cadre(m: np.ndarray, t: np.ndarray, n: np.ndarray, u0, u1, v0, v1) -> Polygon:
    return Polygon([m + u0 * t + v0 * n, m + u1 * t + v0 * n, m + u1 * t + v1 * n, m + u0 * t + v1 * n])


def _ajuster(m, t, n, u0, u1, v0, v1, permis: Polygon) -> tuple[float, float, float, float] | None:
    """Rétrécit le rectangle de cadre jusqu'à ce qu'il tienne dans `permis` (côté rue tenu le plus longtemps)."""
    for k in range(30):
        if u1 - u0 < 4.0 or v1 - v0 < 4.0:
            return None
        r = _rect_cadre(m, t, n, u0, u1, v0, v1)
        if r.within(permis):
            return u0, u1, v0, v1
        du, dv = 0.04 * (u1 - u0), 0.04 * (v1 - v0)
        u0, u1, v1 = u0 + du, u1 - du, v1 - dv
        if k > 10:
            v0 += dv
    return None


def _style_toit(style: dict, etages: int, rng: np.random.Generator) -> str:
    if etages >= ETAGES_TOUR:
        return "terrasse" if "terrasse" in style["toits"] else "plat"
    return str(rng.choice(style["toits"]))


def _teintes(rng: np.random.Generator, nombre: int = 5) -> list[str]:
    """Teintes de façade : couleurs claires et peu saturées de la palette (loi sur la couleur, pas une liste)."""
    choix = []
    for nom, hexa in voc.PALETTE.items():
        r, gg, b = (int(hexa[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
        h, s, v = colorsys.rgb_to_hsv(r, gg, b)
        if v > 0.72 and s < 0.38:
            choix.append(nom)
    rng.shuffle(choix)
    return choix[:nombre]


def _concevoir_batiment(lot: Polygon, ilot: Polygon, zone: str, style_cle: str, rng: np.random.Generator,
                        etages_force: tuple[int, int] | None, centralite: float, teintes: list[str]) -> Batiment | None:
    zs, gab, style = voc.ZONES_VILLE[zone], GABARITS_ZONE[zone], voc.STYLES_ARCHI[style_cle]
    facades = _facade_sur_rue(lot, ilot)
    if not facades:
        return None
    p, q = facades[0]
    t = (q - p) / np.hypot(*(q - p))
    n = np.array([-t[1], t[0]])
    m = 0.5 * (p + q)
    if (np.asarray(lot.centroid.coords[0]) - m) @ n < 0:          # v vers l'intérieur de la parcelle
        t, n = -t, -n
    c = np.asarray(lot.exterior.coords)
    us, vs = (c - m) @ t, (c - m) @ n
    umin, umax, vmax = float(us.min()), float(us.max()), float(vs.max())
    ecart = gab["ecart_lateral"] / 2.0 + 0.05
    permis = lot.buffer(-ecart, join_style=2) if ecart > 0.06 else lot.buffer(-0.05, join_style=2)
    if permis.is_empty:
        return None
    permis = max(_polygones(permis), key=lambda pp: pp.area)
    retrait = zs["retrait"] * (1.0 + 0.2 * rng.uniform(-1, 1)) if zs["retrait"] > 0 else 0.0
    lo, hi = etages_force or zs["etages"]
    etages = int(lo + math.floor((hi - lo + 1) * rng.random() ** (0.6 + 1.6 * (1.0 - centralite))))
    etages = int(np.clip(etages, lo, hi))
    he = float(style["hauteur_etage"])
    commerce = bool(rng.random() < zs["commerce"])
    hrdc = 1.3 * he if commerce else he
    toit = _style_toit(style, etages, rng)
    if etages >= ETAGES_TOUR:
        # Une tour est en mur-rideau ou en béton, quel que soit le style (structure porteuse) ; le style
        # garde la main s'il en propose une des deux.
        facade = str(rng.choice(["mur_rideau", "facade_beton"]))
    else:
        facade = str(rng.choice(style["facades"]))
    if facade in FACADES_TEINTABLES and teintes:
        facade = f"{facade}:{rng.choice(teintes)}"
    base = HAUT_TROTTOIR
    haut = base + hrdc + (etages - 1) * he
    prof = gab["profondeur_bati"]
    # Bâti continu (zones mitoyennes à toit plat ou mansardé) : la bande de profondeur bâtie le long du bord
    # de l'îlot, découpée par la parcelle. Elle suit les rues courbes et tourne aux angles d'elle-même ;
    # une grande parcelle peut porter un bâtiment sur cour (bande le long de tout son contour).
    if gab["ecart_lateral"] == 0.0 and prof and toit in ("plat", "terrasse", "mansarde") and etages < ETAGES_TOUR:
        p_bati = float(rng.uniform(*prof))
        lot_in = lot.buffer(-0.05, join_style=2)
        bord = ilot.exterior
        bande = bord.buffer(retrait + p_bati, quad_segs=3)
        forme = "bande"
        if "cour" in gab.get("formes", ()) and lot.area > 1100.0 and rng.random() < 0.5:
            interieur = lot_in.buffer(-p_bati, join_style=2)
            if interieur.area > 80.0:
                bande = lot_in.difference(interieur)
                forme = "cour"
        emprise = lot_in.intersection(bande)
        if retrait > 0:
            emprise = emprise.difference(bord.buffer(retrait))
        morceaux = []
        for pp in _polygones(emprise):
            if pp.area > 30.0:            # allégé, puis recoupé par la parcelle : jamais de débord
                morceaux.extend(_polygones(pp.simplify(0.15, preserve_topology=True).intersection(lot_in)))
        morceaux = [pp for pp in morceaux if pp.is_valid and pp.area > 30.0]
        if not morceaux:
            return None
        vols = []
        for pp in morceaux:
            x0, z0, x1, z1 = pp.bounds
            vols.append(Volume(float(pp.centroid.x), float(pp.centroid.y), 0.0, x1 - x0, z1 - z0, base, haut, toit, pp))
        return Batiment(vols, etages, he, hrdc, facade, style["toiture"], toit, commerce, forme, base, style=style_cle)
    # Rectangle de base dans le cadre de la façade.
    u0, u1 = umin + ecart, umax - ecart
    if gab.get("largeur_max") and u1 - u0 > gab["largeur_max"]:
        cu = 0.5 * (u0 + u1) + rng.uniform(-0.15, 0.15) * (u1 - u0 - gab["largeur_max"])
        u0, u1 = cu - gab["largeur_max"] / 2.0, cu + gab["largeur_max"] / 2.0
    v0 = max(retrait, 0.05)
    arriere = max(3.0, zs["retrait"])
    v1 = min(v0 + rng.uniform(*prof), vmax - arriere) if prof else vmax - max(arriere, 0.5 * zs["retrait"])
    rect = _ajuster(m, t, n, u0, u1, v0, v1, permis)
    if rect is None:
        return None
    u0, u1, v0, v1 = rect
    volumes: list[tuple[float, float, float, float, float, float, str | None]] = []   # u0,u1,v0,v1,y0,y1,toit
    formes_possibles = list(gab.get("formes", ("rect",)))
    angle = len(facades) > 1 and abs(float(np.dot((facades[1][1] - facades[1][0]) / max(1e-9, np.hypot(*(facades[1][1] - facades[1][0]))), t))) < 0.7
    forme = "rect"
    if "tour" in formes_possibles and etages >= ETAGES_TOUR:
        forme = "tour"
    elif prof:
        d = v1 - v0
        lot_prof = vmax - arriere
        options = ["rect"]
        if "L" in formes_possibles and lot_prof - v0 > 2.0 * d:
            options.append("L")
        if "U" in formes_possibles and lot_prof - v0 > 2.0 * d and u1 - u0 > 3.0 * d:
            options.append("U")
        if "cour" in formes_possibles and lot_prof - v0 > 2.0 * d + 8.0 and u1 - u0 > 2.0 * d + 8.0:
            options.append("cour")
        forme = "L" if (angle and "L" in options and gab["ecart_lateral"] == 0.0) else str(rng.choice(options))
    if forme == "tour":
        socle = int(min(3, max(1, etages // 6)))
        y_socle = base + hrdc + (socle - 1) * he
        volumes.append((u0, u1, v0, v1, base, y_socle, "plat"))
        retrait_fut = float(rng.uniform(3.0, 6.0))
        fu0, fu1, fv0, fv1 = u0 + retrait_fut, u1 - retrait_fut, v0 + retrait_fut, v1 - retrait_fut
        cote_max = 42.0
        if fu1 - fu0 > cote_max:
            cu = 0.5 * (fu0 + fu1)
            fu0, fu1 = cu - cote_max / 2.0, cu + cote_max / 2.0
        if fv1 - fv0 > cote_max:
            cv = 0.5 * (fv0 + fv1)
            fv0, fv1 = cv - cote_max / 2.0, cv + cote_max / 2.0
        if fu1 - fu0 >= 12.0 and fv1 - fv0 >= 12.0:
            coupure = int(round(etages * rng.uniform(0.62, 0.8)))
            if etages >= 16 and min(fu1 - fu0, fv1 - fv0) > 22.0:
                y_c = base + hrdc + (coupure - 1) * he
                volumes.append((fu0, fu1, fv0, fv1, y_socle, y_c, "plat"))
                r2 = float(rng.uniform(2.5, 4.0))
                volumes.append((fu0 + r2, fu1 - r2, fv0 + r2, fv1 - r2, y_c, haut, toit))
            else:
                volumes.append((fu0, fu1, fv0, fv1, y_socle, haut, toit))
        else:
            volumes[0] = (u0, u1, v0, v1, base, haut, toit)
    else:
        volumes.append((u0, u1, v0, v1, base, haut, toit))
        d = v1 - v0
        lot_prof = vmax - arriere
        if forme in ("L", "U"):
            cotes = [0, 1] if forme == "U" else [int(rng.integers(2))]
            if forme == "L" and angle:
                pa, qa = facades[1]
                cotes = [0 if (0.5 * (pa + qa) - m) @ t < 0.5 * (u0 + u1) else 1]
            for cote in cotes:
                a0, a1 = (u0, u0 + d) if cote == 0 else (u1 - d, u1)
                aile = _ajuster(m, t, n, a0, a1, v1 - 0.5, min(lot_prof, v1 + rng.uniform(1.0, 2.5) * d), permis)
                if aile is not None:
                    volumes.append((*aile, base, haut, toit))
        elif forme == "cour":
            fond = _ajuster(m, t, n, u0, u1, lot_prof - d, lot_prof, permis)
            if fond is not None:
                volumes.append((*fond, base, haut, toit))
                for a0, a1 in ((u0, u0 + d), (u1 - d, u1)):
                    aile = _ajuster(m, t, n, a0, a1, v1 - 0.5, fond[2] + 0.5, permis)
                    if aile is not None:
                        volumes.append((*aile, base, haut, toit))
    theta = math.atan2(t[1], t[0])
    vols = []
    for a0, a1, b0, b1, y0, y1, tt in volumes:
        cu, cv = 0.5 * (a0 + a1), 0.5 * (b0 + b1)
        centre = m + cu * t + cv * n
        vols.append(Volume(float(centre[0]), float(centre[1]), theta, a1 - a0, b1 - b0, y0, y1, tt))
    return Batiment(vols, etages, he, hrdc, facade, style["toiture"], toit, commerce, forme, base, style=style_cle)


# ── Conception ─────────────────────────────────────────────────────────────────────────────────────
def _rues_et_riviere(lignes: list[tuple[LineString, str]], rect: Polygon, largeur: float, riviere: LineString | None,
                     demi_riviere: float, espacement_ponts: float, centre: np.ndarray):
    rues: list[Rue] = []
    for ligne, rang in lignes:
        coupee = ligne.intersection(rect)
        for l in _lignes(coupee):
            if l.length > 1.0:
                rues.append(Rue(l, largeur * (1.4 if rang == "principale" else 1.0), rang))
    eau = quais = None
    ponts: list[dict] = []
    if riviere is not None:
        eau_brute = riviere.buffer(demi_riviere, cap_style=2)
        eau = eau_brute.intersection(rect)
        couloir_quai = riviere.buffer(demi_riviere + LARGEUR_QUAI, cap_style=2)
        # Franchissements, traversée par traversée (une rue en anneau franchit deux fois) : les principales et
        # les plus centrales d'abord, espacées le long de la rivière ; les autres s'arrêtent à la rue de quai.
        demi_coupe = demi_riviere + LARGEUR_QUAI + largeur / 2.0
        coupe = riviere.buffer(demi_coupe, cap_style=2)
        traversees = []
        for k, r in enumerate(rues):
            for j, morceau in enumerate(_lignes(r.ligne.intersection(coupe))):
                mouille = morceau.intersection(eau_brute)
                if mouille.length < demi_riviere or not morceau.intersects(riviere):
                    continue
                a, b = Point(morceau.coords[0]), Point(morceau.coords[-1])
                if eau_brute.contains(a) or eau_brute.contains(b):
                    continue                    # ne relie pas deux rives : rue qui longe l'eau
                p = mouille.interpolate(0.5, normalized=True)
                s_p = riviere.project(p)
                tangente = np.subtract(riviere.interpolate(s_p + 1.0).coords[0], riviere.interpolate(s_p - 1.0).coords[0])
                corde = np.subtract(b.coords[0], a.coords[0])
                cosinus = abs(float(tangente @ corde)) / max(np.hypot(*tangente) * np.hypot(*corde), 1e-9)
                if cosinus > math.cos(math.radians(40.0)):
                    continue                    # trop rasant pour un pont
                traversees.append((0 if r.rang == "principale" else 1, Point(p).distance(Point(centre)), k, j,
                                   riviere.project(p), morceau))
        traversees.sort(key=lambda t: (t[0], t[1]))
        gardees: list[float] = []
        garder: dict[int, list] = defaultdict(list)
        for rang, dist, k, j, s_riv, morceau in traversees:
            if all(abs(s_riv - s2) >= espacement_ponts for s2 in gardees):
                gardees.append(s_riv)
                garder[k].append(morceau)
        # Toute autre portion de rue dans le couloir (traversée écartée, rue qui longe l'eau) disparaît.
        nouvelles: list[Rue] = []
        for k, r in enumerate(rues):
            ponts_rue = garder.get(k, [])
            a_retirer = [m for m in _lignes(r.ligne.intersection(coupe))
                         if not any(m.equals_exact(pm, 1e-6) for pm in ponts_rue)]
            reste = r.ligne.difference(unary_union(a_retirer).buffer(0.01)) if a_retirer else r.ligne
            for l in _lignes(reste):
                pont = any(l.buffer(0.05).intersection(pm).length > 0.5 * pm.length for pm in ponts_rue)
                if l.length <= 12.0 and not pont:
                    continue
                nouvelles.append(Rue(l, r.largeur, r.rang, pont=pont))
            for pm in ponts_rue:
                for seg in _lignes(pm.intersection(eau_brute.buffer(0.8))):
                    ponts.append({"ligne": seg, "largeur": r.largeur,
                                  "polygone": seg.buffer(r.largeur / 2.0, cap_style=2)})
        rues = nouvelles
        for signe in (-1.0, 1.0):
            quai = riviere.offset_curve(signe * demi_coupe, quad_segs=4, join_style=2)
            for l in _lignes(quai.intersection(rect)):
                if l.length > 20.0:
                    rues.append(Rue(l, largeur, "quai"))
        quais = couloir_quai.difference(eau_brute).intersection(rect)
    return rues, eau, quais, ponts


def _segments(rues: list[Rue], rect: Polygon) -> tuple[list[dict], list[tuple[float, float]]]:
    """Réseau noué : segments entre carrefours (avec leur rue) et carrefours (degré ≥ 3)."""
    noue = unary_union([r.ligne for r in rues])
    segs = [s for s in _lignes(noue) if s.length > 0.5]
    arbre = STRtree([r.ligne for r in rues])
    degre: dict[tuple[float, float], int] = defaultdict(int)
    for s in segs:
        for p in (s.coords[0], s.coords[-1]):
            degre[(round(p[0], 2), round(p[1], 2))] += 1
    sortie = []
    for s in segs:
        milieu = s.interpolate(0.5, normalized=True)
        k = int(arbre.nearest(milieu))
        a, b = (round(s.coords[0][0], 2), round(s.coords[0][1], 2)), (round(s.coords[-1][0], 2), round(s.coords[-1][1], 2))
        sortie.append({"ligne": s, "rue": rues[k], "carrefour_debut": degre[a] >= 3, "carrefour_fin": degre[b] >= 3})
    carrefours = [p for p, d in degre.items() if d >= 3 and rect.buffer(-1.0).contains(Point(p))]
    return sortie, carrefours


def _point_cote(ligne: LineString, s: float, decalage: float) -> tuple[np.ndarray, np.ndarray]:
    """Point à l'abscisse s, décalé de `decalage` sur la normale gauche ; et la direction locale."""
    s = float(np.clip(s, 0.0, ligne.length))
    a = np.asarray(ligne.interpolate(max(0.0, s - 0.5)).coords[0])
    b = np.asarray(ligne.interpolate(min(ligne.length, s + 0.5)).coords[0])
    d = b - a
    d = d / max(np.hypot(*d), 1e-9)
    n = np.array([-d[1], d[0]])
    p = np.asarray(ligne.interpolate(s).coords[0])
    return p + decalage * n, d


def _lacet_vers(direction: np.ndarray) -> float:
    """Lacet tel que la face (sin l, cos l) regarde `direction` (x, z)."""
    return float(math.atan2(direction[0], direction[1]))


def concevoir_ville(*, taille: tuple[float, float] = (400.0, 400.0), trame: str = "grille",
                    zones: list[ZoneDemandee] | None = None, etages: tuple[int, int] | None = None,
                    largeur_rues: float = 12.0, style: str = "moderne", riviere: bool = False,
                    arbres_alignement: bool = True, voitures: bool = True, graine: int = 0) -> PlanVille:
    """Plan complet d'une ville (aucune géométrie 3D) : rues, îlots zonés, parcelles, bâtiments, mobilier."""
    if trame not in voc.TRAMES:
        raise KeyError(f"trame hors vocabulaire : {trame!r}")
    if style not in voc.STYLES_ARCHI:
        raise KeyError(f"style d'architecture hors vocabulaire : {style!r}")
    zones = list(zones or [ZoneDemandee("centre", 0.3), ZoneDemandee("residentiel", 0.5), ZoneDemandee("parc", 0.2)])
    if etages is not None and not (1 <= etages[0] <= etages[1]):
        raise ValueError(f"fourchette d'étages invalide : {etages!r}")
    fusion: dict[str, float] = defaultdict(float)
    for z in zones:
        fusion[z.type] += float(z.part)
    total = sum(fusion.values())
    parts = {k: v / total for k, v in fusion.items()}
    if not any(voc.ZONES_VILLE[k]["batie"] for k in parts) and not any(k in ("parc", "place") for k in parts):
        raise ValueError("aucune zone terrestre demandée")
    W, D = float(taille[0]), float(taille[1])
    rect = box(-W / 2.0, -D / 2.0, W / 2.0, D / 2.0)
    rng = np.random.default_rng(_graine("ville", graine, trame, style))
    centre = np.zeros(2)
    longueur, profondeur = dimensions_ilot(zones)
    avec_riviere = riviere or "eau" in parts
    part_eau = parts.get("eau", 0.0)
    if trame in ("grille", "grille_irreguliere"):
        lignes = _trame_grille(W, D, longueur, profondeur, largeur_rues, rng, trame == "grille_irreguliere")
    elif trame == "radiale":
        lignes = _trame_radiale(W, D, longueur, profondeur, largeur_rues, rng)
    else:
        lignes = _trame_organique(W, D, longueur, profondeur, largeur_rues, rng)
    courbe = _courbe_riviere(W, D, rng) if avec_riviere else None
    longueur_eau = courbe.intersection(rect).length if courbe is not None else 0.0
    demi = 0.0
    if courbe is not None:
        visee = part_eau if part_eau > 0 else 0.08
        demi = float(np.clip(visee * 0.75 * W * D / max(longueur_eau, 1.0) / 2.0, 7.0, 0.15 * min(W, D)))
    espacement_ponts = max(80.0, 0.9 * (longueur + largeur_rues))      # un pont tous les ~1 îlot

    def reseau(demi_r: float):
        rues, eau, quais, ponts = _rues_et_riviere(lignes, rect, largeur_rues, courbe, demi_r, espacement_ponts, centre)
        chaussee = unary_union([r.ligne.buffer(r.profil["chaussee"] / 2.0, quad_segs=3) for r in rues]).intersection(rect)
        emprise = unary_union([r.ligne.buffer(r.largeur / 2.0, quad_segs=3) for r in rues]).intersection(rect)
        reste = rect.difference(emprise)
        if eau is not None:
            reste = reste.difference(unary_union([eau, quais]).buffer(0.01))
        trottoirs = emprise.difference(chaussee)
        if eau is not None:
            ponts_poly = unary_union([p["polygone"] for p in ponts]) if ponts else Polygon()
            trottoirs = trottoirs.difference(eau.difference(ponts_poly.buffer(0.5)))
        return rues, eau, quais, ponts, chaussee, emprise, trottoirs, reste

    rues, eau, quais, ponts, chaussee, emprise, trottoirs, reste = reseau(demi)
    if courbe is not None and part_eau > 0:
        for _ in range(2):           # la largeur de la rivière tient la part d'eau demandée
            aire_terre = sum(p.area for p in _polygones(reste) if p.area >= 300.0)
            mesure = eau.area / max(aire_terre + eau.area, 1.0)
            if abs(mesure - part_eau) / part_eau < 0.05:
                break
            demi = float(np.clip(demi * part_eau / max(mesure, 1e-3) * (1 - mesure) / max(1 - part_eau, 1e-3),
                                 6.0, 0.2 * min(W, D)))
            rues, eau, quais, ponts, chaussee, emprise, trottoirs, reste = reseau(demi)
    segments, carrefours = _segments(rues, rect)
    # Îlots : touchent une rue (sinon : terrain vague, laissé au sol).
    ilots: list[Ilot] = []
    vagues = []
    trottoirs_b = trottoirs.buffer(0.8)
    for brut in _polygones(reste):
        # Contour allégé SANS déborder sur le trottoir : léger retrait, simplification, puis découpe par l'original.
        morceaux = _polygones(brut.buffer(-0.3, join_style=2).simplify(0.2, preserve_topology=True).intersection(brut))
        if not morceaux:
            continue
        p = max(morceaux, key=lambda q: q.area)
        if p.area < 300.0:
            continue
        if p.intersection(trottoirs_b).area < 2.0:
            vagues.append(p)
            continue
        ilots.append(Ilot(p, distance=Point(p.centroid).distance(Point(centre))))
    rmax = math.hypot(W, D) / 2.0
    aire_ilots = sum(i.polygone.area for i in ilots)
    terre = {k: v for k, v in parts.items() if k != "eau"}
    s_terre = sum(terre.values())
    cibles = {k: v / s_terre * aire_ilots for k, v in terre.items()}
    ilots = _affecter_zones(ilots, cibles, centre, rmax, rng)
    denominateur = aire_ilots + (eau.area if (eau is not None and part_eau > 0) else 0.0)
    mesurees: dict[str, float] = defaultdict(float)
    for i in ilots:
        mesurees[i.zone] += i.polygone.area / denominateur
    if eau is not None and part_eau > 0:
        mesurees["eau"] = eau.area / denominateur
    # Parcelles et bâtiments.
    teintes = _teintes(np.random.default_rng(_graine(graine, "teintes")))
    for i in ilots:
        zs = voc.ZONES_VILLE[i.zone]
        if not zs["batie"]:
            continue
        r_lot = np.random.default_rng(_graine(graine, "lots", round(i.polygone.centroid.x, 1), round(i.polygone.centroid.y, 1)))
        amin, amax = zs["parcelle"]
        for lp in _lotir(i.polygone, amin, amax, r_lot):
            lot = Lot(lp)
            centralite = float(np.clip(1.0 - Point(lp.centroid).distance(Point(centre)) / rmax, 0.0, 1.0))
            lot.batiment = _concevoir_batiment(lp, i.polygone, i.zone, style, r_lot, etages, centralite, teintes)
            i.lots.append(lot)
    plan = PlanVille(taille=(W, D), trame=trame, style=style, graine=graine, rues=rues, chaussee=chaussee,
                     trottoirs=trottoirs, emprise_rues=emprise, ilots=ilots, eau=eau, quais=quais, ponts=ponts,
                     intersections=carrefours, segments=segments, passages=[], marquages=[], allees=None, mobilier=[],
                     parts_demandees=parts, parts_mesurees=dict(mesurees), centre=(0.0, 0.0),
                     options={"arbres_alignement": arbres_alignement, "voitures": voitures, "largeur_rues": largeur_rues,
                              "etages": etages, "riviere": avec_riviere},
                     rapport={"dimensions_ilot": (longueur, profondeur), "terrains_vagues": len(vagues),
                              "demi_largeur_riviere": demi})
    _marquages(plan)
    _mobilier_rues(plan, rng)
    _amenager_espaces(plan, rng)
    return plan


# ── Marquages et mobilier ──────────────────────────────────────────────────────────────────────────
def _marge_carrefour(plan: PlanVille) -> float:
    return 0.5 * max((r.largeur for r in plan.rues), default=12.0) + 2.0


def _marquages(plan: PlanVille) -> None:
    """Pointillés de voies (3 m tous les 8 m), ligne de stationnement, passages piétons aux carrefours."""
    marge = _marge_carrefour(plan)
    marques, passages = [], []
    for seg in plan.segments:
        ligne, pr = seg["ligne"], seg["rue"].profil
        L = ligne.length
        s0 = marge + 3.5 if seg["carrefour_debut"] else 1.0
        s1 = L - (marge + 3.5 if seg["carrefour_fin"] else 1.0)
        if s1 - s0 < 4.0:
            continue
        ch, nv, lv, st = pr["chaussee"], pr["voies"], pr["largeur_voie"], pr["stationnement"]
        bord_gauche = ch / 2.0 - (2.1 if st >= 1 else 0.0)      # côté +n : stationnement si st ≥ 1
        bord_droit = -ch / 2.0 + (2.1 if st >= 2 else 0.0)
        decalages = [bord_droit + k * lv for k in range(1, nv)]
        for dec in decalages:
            s = s0
            while s + 3.0 <= s1:
                morceau = substring(ligne, s, s + 3.0)
                if morceau.length > 0.5:
                    m = morceau.offset_curve(dec) if abs(dec) > 1e-6 else morceau
                    if not m.is_empty:
                        marques.append(m.buffer(0.075, cap_style=2))
                s += 8.0
        for dec, actif in ((bord_gauche, st >= 1), (bord_droit, st >= 2)):
            if actif:
                m = substring(ligne, s0, s1).offset_curve(dec)
                if not m.is_empty:
                    marques.append(m.buffer(0.06, cap_style=2))
        # Passages piétons : bandes parallèles à la rue, juste avant chaque carrefour.
        for est_carrefour, s_centre in ((seg["carrefour_debut"], marge + 1.5), (seg["carrefour_fin"], L - marge - 1.5)):
            if not est_carrefour or L < 2 * marge + 6.0:
                continue
            p, d = _point_cote(ligne, s_centre, 0.0)
            n = np.array([-d[1], d[0]])
            k = -ch / 2.0 + 0.6
            while k + 0.5 <= ch / 2.0 - 0.4:
                c = p + (k + 0.25) * n
                passages.append(Polygon([c - 1.5 * d - 0.25 * n, c + 1.5 * d - 0.25 * n, c + 1.5 * d + 0.25 * n,
                                         c - 1.5 * d + 0.25 * n]))
                k += 1.0
    plan.marquages = marques
    plan.passages = passages


def _zone_du_cote(arbre: STRtree, ilots: list[Ilot], p: np.ndarray) -> str | None:
    pt = Point(p)
    for k in arbre.query(pt.buffer(1.5)):
        if ilots[int(k)].polygone.distance(pt) < 1.5:
            return ilots[int(k)].zone
    return None


def _mobilier_rues(plan: PlanVille, rng: np.random.Generator) -> None:
    arbre_ilots = STRtree([i.polygone for i in plan.ilots]) if plan.ilots else None
    marge = _marge_carrefour(plan)
    eau = plan.eau
    places: list[Placement] = []
    hauteur_lampe = 0.5 * sum(voc.CATEGORIES["lampadaire_rue"]["hauteur"])
    cote = 1.0
    for kseg, seg in enumerate(plan.segments):
        ligne, rue = seg["ligne"], seg["rue"]
        pr = rue.profil
        L = ligne.length
        s0 = marge if seg["carrefour_debut"] else 2.0
        s1 = L - (marge if seg["carrefour_fin"] else 2.0)
        if s1 - s0 < 3.0:
            continue
        ch, tr = pr["chaussee"], pr["trottoir"]

        def sur_eau(p: np.ndarray) -> bool:
            return eau is not None and eau.buffer(1.0).contains(Point(p))

        def sur_trottoir(p: np.ndarray) -> bool:
            pt = Point(p)
            return plan.trottoirs.buffer(0.05).contains(pt) and not plan.chaussee.contains(pt)

        lampes: list[np.ndarray] = []
        s = s0 + rng.uniform(0.0, 6.0)
        while s <= s1:
            p, d = _point_cote(ligne, s, cote * (ch / 2.0 + 0.5))
            if sur_trottoir(p) and not (rue.pont and sur_eau(p)):
                vers_rue = -cote * np.array([-d[1], d[0]])
                places.append(Placement("lampadaire_rue", float(p[0]), float(p[1]), _lacet_vers(vers_rue),
                                        {"hauteur": hauteur_lampe}))
                lampes.append(p)
                if len(lampes) % 3 == 0:
                    pb, _ = _point_cote(ligne, s + 1.2, cote * (ch / 2.0 + 0.5))
                    if sur_trottoir(pb):
                        places.append(Placement("poubelle_rue", float(pb[0]), float(pb[1]), _lacet_vers(vers_rue)))
            cote = -cote
            s += 30.0
        for c_side in (-1.0, 1.0):
            n_side = c_side * (ch / 2.0 + tr + 2.0)
            zone = _zone_du_cote(arbre_ilots, plan.ilots, _point_cote(ligne, 0.5 * L, n_side)[0]) if arbre_ilots else None
            gab = GABARITS_ZONE.get(zone or "", {})
            if plan.options["arbres_alignement"] and gab.get("arbres_rue") and tr >= 2.0 and not rue.pont:
                dec = c_side * (ch / 2.0 + min(1.3, 0.45 * tr))
                s = s0 + 4.0
                while s <= s1 - 2.0:
                    p, _ = _point_cote(ligne, s, dec)
                    if sur_trottoir(p) and all(np.hypot(*(p - q)) > 4.0 for q in lampes):
                        places.append(Placement("arbre", float(p[0]), float(p[1]), float(rng.uniform(0, 2 * math.pi)),
                                                {"style": "feuillu", "hauteur": float(rng.choice([7.0, 8.5, 10.0])),
                                                 "largeur": 4.5}))
                    s += 12.0
            if zone in ("centre", "residentiel", "parc", "place") and tr >= 2.5:
                s = s0 + rng.uniform(10.0, 40.0)
                while s <= s1 - 5.0:
                    p, d = _point_cote(ligne, s, c_side * (ch / 2.0 + tr - 0.6))
                    if sur_trottoir(p) and all(np.hypot(*(p - q)) > 3.0 for q in lampes):
                        vers_rue = -c_side * np.array([-d[1], d[0]])
                        places.append(Placement("banc_public", float(p[0]), float(p[1]), _lacet_vers(vers_rue)))
                    s += float(rng.uniform(60.0, 90.0))
        # Voitures garées : dans la file de stationnement, dans le sens de la circulation du côté.
        if plan.options["voitures"] and pr["stationnement"] > 0 and not rue.pont:
            cotes = [1.0] if pr["stationnement"] == 1 else [1.0, -1.0]
            for c_side in cotes:
                dec = c_side * (ch / 2.0 - 1.05)
                s = s0 + 3.0 + rng.uniform(0.0, 3.0)
                while s <= s1 - 3.0:
                    if rng.random() < 0.6:
                        p, d = _point_cote(ligne, s, dec)
                        if plan.chaussee.contains(Point(p)) and not sur_eau(p):
                            sens = d if c_side > 0 else -d
                            couleur = str(rng.choice(TEINTES_AUTOMOBILES))
                            places.append(Placement("voiture", float(p[0]), float(p[1]), _lacet_vers(sens),
                                                    {"materiaux": {"carrosserie": f"carrosserie:{couleur}"},
                                                     "couleur": couleur}, y=0.0))
                    s += float(rng.uniform(5.8, 6.6))
    plan.mobilier.extend(places)


def _amenager_espaces(plan: PlanVille, rng: np.random.Generator) -> None:
    """Parcs (allées, fontaine, bancs, arbres), places (fontaine, bancs, arbres en bordure), jardins."""
    allees = []
    fontaine = voc.CATEGORIES["fontaine"]
    for i in plan.ilots:
        poly = i.polygone
        if i.zone not in ("parc", "place"):
            continue
        axe, la, lb = _grand_axe(poly)
        perp = np.array([-axe[1], axe[0]])
        c = np.asarray(poly.representative_point().coords[0]) if not poly.contains(poly.centroid) else np.asarray(poly.centroid.coords[0])
        diam = float(np.clip(0.12 * lb, fontaine["largeur"][0], fontaine["largeur"][1]))
        avec_fontaine = lb > 25.0
        objets_fixes: list[tuple[float, float, float]] = []
        if avec_fontaine:
            plan.mobilier.append(Placement("fontaine", float(c[0]), float(c[1]), float(rng.uniform(0, 2 * math.pi)),
                                           {"largeur": diam, "profondeur": diam,
                                            "hauteur": float(np.clip(diam * 0.45, *fontaine["hauteur"]))}))
            objets_fixes.append((float(c[0]), float(c[1]), diam / 2.0 + 2.5))
        if i.zone == "parc":
            # Allées : une croix suivant les axes et une boucle intérieure.
            lignes = [LineString([c - axe * la, c + axe * la]), LineString([c - perp * lb, c + perp * lb])]
            interieur = poly.buffer(-min(14.0, 0.22 * lb))
            for p in _polygones(interieur):
                lignes.append(p.exterior)
            reseau = unary_union([l.buffer(1.6, quad_segs=2) for l in lignes])
            if avec_fontaine:
                reseau = unary_union([reseau, Point(c).buffer(diam / 2.0 + 3.0, quad_segs=6)])
            allee = reseau.intersection(poly.buffer(-0.5))
            allees.append(allee)
            # Bancs le long de la boucle, tournés vers l'allée.
            for p in _polygones(interieur):
                anneau = p.exterior
                s = rng.uniform(0.0, 10.0)
                while s < anneau.length:
                    q, d = _point_cote(anneau, s, 0.0)
                    nrm = np.array([-d[1], d[0]])
                    dehors = q + 2.4 * nrm if not p.contains(Point(q + 2.4 * nrm)) else q - 2.4 * nrm
                    vers = (q - dehors) / max(np.hypot(*(q - dehors)), 1e-9)
                    if poly.buffer(-1.0).contains(Point(dehors)):
                        plan.mobilier.append(Placement("banc_public", float(dehors[0]), float(dehors[1]), _lacet_vers(vers)))
                        objets_fixes.append((float(dehors[0]), float(dehors[1]), 1.5))
                    s += 28.0
                s = 5.0
                while s < anneau.length:
                    q, d = _point_cote(anneau, s, 2.2)
                    if poly.buffer(-1.0).contains(Point(q)) and not allee.contains(Point(q)):
                        plan.mobilier.append(Placement("lampadaire_rue", float(q[0]), float(q[1]),
                                                       float(rng.uniform(0, 2 * math.pi)), {"hauteur": 4.5}))
                        objets_fixes.append((float(q[0]), float(q[1]), 1.0))
                    s += 32.0
            allee_b = allee.buffer(1.0)
            positions = disperser_positions(poly.buffer(-1.0), [Espece(*e) for e in VEGETATION_PARC],
                                            graine=_graine(plan.graine, "parc", round(c[0]), round(c[1])),
                                            accepter=lambda x, z, a=allee_b: ~contains_xy(a, x, z),
                                            obstacles=objets_fixes)
            _ajouter_vegetation(plan, positions, rng)
        else:
            allees.append(poly.buffer(-0.01))
            # Bancs en couronne autour de la fontaine, tournés vers elle ; arbres en bordure.
            if avec_fontaine:
                r = diam / 2.0 + 4.0
                nb = max(4, int(2 * math.pi * r / 7.0))
                for k in range(nb):
                    a = 2 * math.pi * k / nb
                    q = c + r * np.array([math.cos(a), math.sin(a)])
                    if poly.buffer(-1.0).contains(Point(q)):
                        plan.mobilier.append(Placement("banc_public", float(q[0]), float(q[1]), _lacet_vers(c - q)))
            bord = poly.buffer(-3.5)
            for p in _polygones(bord):
                anneau = p.exterior
                s = 0.0
                while s < anneau.length:
                    q, _ = _point_cote(anneau, s, 0.0)
                    plan.mobilier.append(Placement("arbre", float(q[0]), float(q[1]), float(rng.uniform(0, 2 * math.pi)),
                                                   {"style": "feuillu", "hauteur": 7.0, "largeur": 4.0}))
                    s += 11.0
    plan.allees = unary_union(allees) if allees else None
    # Jardins : les parcelles des zones à jardin reçoivent arbres fruitiers et buissons derrière le bâti.
    for i in plan.ilots:
        if not GABARITS_ZONE[i.zone].get("jardin"):
            continue
        for lot in i.lots:
            libre = lot.polygone.buffer(-1.0)
            if lot.batiment is not None:
                libre = libre.difference(lot.batiment.emprise.buffer(2.5))
            if libre.is_empty or libre.area < 80.0:
                continue
            positions = disperser_positions(libre, [Espece(*e) for e in VEGETATION_JARDIN],
                                            graine=_graine(plan.graine, "jardin", round(lot.polygone.centroid.x, 1),
                                                           round(lot.polygone.centroid.y, 1)))
            _ajouter_vegetation(plan, positions, rng)


def _ajouter_vegetation(plan: PlanVille, positions: list[dict], rng: np.random.Generator) -> None:
    for p in positions:
        e = p["espece"]
        spec = voc.categorie(e.categorie)
        lo, hi = spec["hauteur"]
        for x, z in p["points"]:
            h = float(round(lo + rng.random() ** 1.3 * (hi - lo) * (0.75 if e.categorie == "arbre" else 1.0), 0))
            opts = {"hauteur": max(lo, h)}
            if e.style:
                opts["style"] = e.style
            plan.mobilier.append(Placement(e.categorie, float(x), float(z), float(rng.uniform(0, 2 * math.pi)), opts))


# ── Maillage des bâtiments ─────────────────────────────────────────────────────────────────────────
ANGLE_COIN_DEG = 28.0           # un changement de direction plus fort est un coin de façade (u repart de 0)


def _anneaux(poly: Polygon) -> list[np.ndarray]:
    """Anneaux (extérieur puis cours) sans point de fermeture répété."""
    return [np.asarray(r.coords)[:-1] for r in [poly.exterior, *poly.interiors]]


def _normales_dehors(poly: Polygon, anneau: np.ndarray) -> np.ndarray:
    """Normale horizontale sortante (hors de la matière) de chaque arête de l'anneau."""
    p, q = anneau, np.roll(anneau, -1, axis=0)
    d = q - p
    d /= np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-12)[:, None]
    n = np.column_stack([d[:, 1], -d[:, 0]])
    milieux = 0.5 * (p + q)
    eps = 0.02
    dedans = contains_xy(poly, milieux[:, 0] + eps * n[:, 0], milieux[:, 1] + eps * n[:, 1])
    n[dedans] = -n[dedans]
    return n


def _courses(anneau: np.ndarray) -> list[list[int]]:
    """Arêtes regroupées en façades continues : une nouvelle façade commence à chaque vrai coin."""
    p, q = anneau, np.roll(anneau, -1, axis=0)
    d = q - p
    ang = np.arctan2(d[:, 1], d[:, 0])
    virage = np.degrees(np.abs((ang - np.roll(ang, 1) + math.pi) % (2 * math.pi) - math.pi))
    coins = [k for k in range(len(anneau)) if virage[k] > ANGLE_COIN_DEG]
    if not coins:
        return [list(range(len(anneau)))]
    courses = []
    for a, b in zip(coins, coins[1:] + [coins[0] + len(anneau)]):
        courses.append([k % len(anneau) for k in range(a, b)])
    return courses


def _profil_archi(b: Batiment, *, detail: str = "riche") -> dict[str, Any]:
    """Profil architectural complet déduit uniquement du style et des matériaux du vocabulaire."""
    base_fac, _, _ = b.facade.partition(":")
    style_cle = b.style or ""
    if base_fac == "facade_pierre" or style_cle == "haussmannien":
        classe = "classique"
        trim, soub, menuis, gc, porte, chem = (
            "pierre", "pierre", "bois_peint:blanc_casse", "fonte", "bois_noyer", "pierre",
        )
    elif base_fac == "facade_brique" or style_cle == "industriel":
        classe = "brique"
        trim, soub, menuis, gc, porte, chem = (
            "pierre", "pierre", "bois_peint:blanc_casse" if b.etages <= 6 else "metal_noir",
            "metal_noir", "bois_chene", "brique",
        )
    elif base_fac in ("facade_beton", "mur_rideau") or style_cle in ("moderne", "futuriste"):
        classe = "contemporain"
        trim = "metal_noir" if base_fac == "mur_rideau" else "beton_cire:gris_clair"
        soub = "pierre" if b.commerce else "beton_cire:anthracite"
        menuis, gc, porte, chem = "metal_noir", "inox", "metal_noir", "beton_cire"
    elif base_fac == "facade_bois" or style_cle in ("medieval", "scandinave"):
        classe = "traditionnel"
        trim = "pierre" if style_cle == "medieval" else "bois_noyer"
        soub, menuis, gc, porte, chem = "pierre", "bois_noyer", "bois_noyer", "bois_chene", "pierre"
    else:
        classe = "traditionnel"
        trim, soub, menuis, gc, porte, chem = (
            "pierre", "pierre", "bois_peint:blanc_casse", "metal_noir", "bois_chene", "brique",
        )

    return {
        "classe": classe,
        "base_fac": base_fac,
        "trim": trim,
        "soubassement": soub,
        "menuiserie": menuis,
        "garde_corps": gc,
        "porte": porte,
        "cheminee": chem,
        "rive": "zinc" if b.toiture == "zinc" else ("bois_noyer" if classe in ("traditionnel", "brique") else trim),
        "avec_balcons": b.etages >= 2 and classe in ("classique", "contemporain", "brique"),
        "avec_chaines": detail == "riche" and classe in ("classique", "brique", "traditionnel") and b.etages >= 2,
        "avec_marquise": (not b.commerce) and detail == "riche" and classe in ("classique", "brique", "contemporain"),
    }


def _quads_en_maillage(quads: list[tuple[Any, Any, Any, Any, np.ndarray, list[tuple[float, float]]]]) -> trimesh.Trimesh:
    """Assemble efficacement une liste de quads (p0, p1, p2, p3, normale, uv4) en un seul Trimesh."""
    if not quads:
        return trimesh.Trimesh()
    n_q = len(quads)
    verts = np.empty((4 * n_q, 3), dtype=np.float64)
    nrms = np.empty((4 * n_q, 3), dtype=np.float64)
    uvs = np.empty((4 * n_q, 2), dtype=np.float64)
    faces = np.empty((2 * n_q, 3), dtype=np.int64)
    for idx, (p0, p1, p2, p3, nrm, uv) in enumerate(quads):
        b = 4 * idx
        verts[b] = p0
        verts[b + 1] = p1
        verts[b + 2] = p2
        verts[b + 3] = p3
        nrm_arr = np.asarray(nrm, dtype=np.float64)
        nrms[b:b + 4] = nrm_arr
        uvs[b:b + 4] = np.asarray(uv, dtype=np.float64)
        cr = np.cross(verts[b + 1] - verts[b], verts[b + 2] - verts[b])
        if float(cr @ nrm_arr) >= 0.0:
            faces[2 * idx] = (b, b + 1, b + 2)
            faces[2 * idx + 1] = (b, b + 2, b + 3)
        else:
            faces[2 * idx] = (b, b + 2, b + 1)
            faces[2 * idx + 1] = (b, b + 3, b + 2)
    return maillage_brut(verts, faces, nrms, uvs)


def _boites_repere(specs: list[tuple[float, float, float, float, float, float]],
                   origine: np.ndarray, axe_u: np.ndarray, normale: np.ndarray) -> trimesh.Trimesh:
    """Génère en vectorisé N boîtes (u0, u1, y0, y1, d0, d1) dans le repère d'une arête de façade."""
    if not specs:
        return trimesh.Trimesh()
    up = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    det_pos = float(np.cross(axe_u, up) @ normale) >= 0.0
    R = np.column_stack([axe_u, up, normale])  # 3 x 3
    n_b = len(specs)
    verts = np.empty((n_b, 24, 3), dtype=np.float64)
    nrms = np.empty((n_b, 24, 3), dtype=np.float64)
    uvs = np.empty((n_b, 24, 2), dtype=np.float64)

    # 6 faces par boîte : +D, -D, +U, -U, +Y, -Y (normales exactes en repère local)
    loc_n = np.repeat(
        np.array([[0, 0, 1], [0, 0, -1], [1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0]], dtype=np.float64),
        4,
        axis=0,
    )
    world_n = loc_n @ R.T
    base_tris = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64)
    if not det_pos:
        base_tris = base_tris[:, [0, 2, 1]]
    box_tris = np.vstack([base_tris + 4 * f_i for f_i in range(6)])  # (12, 3)

    for i, (u0, u1, y0, y1, d0, d1) in enumerate(specs):
        if u1 < u0:
            u0, u1 = u1, u0
        if y1 < y0:
            y0, y1 = y1, y0
        if d1 < d0:
            d0, d1 = d1, d0
        loc_v = np.array([
            # +D
            [u0, y0, d1], [u1, y0, d1], [u1, y1, d1], [u0, y1, d1],
            # -D
            [u1, y0, d0], [u0, y0, d0], [u0, y1, d0], [u1, y1, d0],
            # +U
            [u1, y0, d1], [u1, y0, d0], [u1, y1, d0], [u1, y1, d1],
            # -U
            [u0, y0, d0], [u0, y0, d1], [u0, y1, d1], [u0, y1, d0],
            # +Y
            [u0, y1, d1], [u1, y1, d1], [u1, y1, d0], [u0, y1, d0],
            # -Y
            [u0, y0, d0], [u1, y0, d0], [u1, y0, d1], [u0, y0, d1],
        ], dtype=np.float64)
        verts[i] = loc_v @ R.T + origine
        nrms[i] = world_n
        uvs[i] = np.array([
            [u0, y0], [u1, y0], [u1, y1], [u0, y1],
            [-u1, y0], [-u0, y0], [-u0, y1], [-u1, y1],
            [-d1, y0], [-d0, y0], [-d0, y1], [-d1, y1],
            [d0, y0], [d1, y0], [d1, y1], [d0, y1],
            [u0, -d1], [u1, -d1], [u1, -d0], [u0, -d0],
            [u0, d0], [u1, d0], [u1, d1], [u0, d1],
        ], dtype=np.float64)

    offsets = (np.arange(n_b, dtype=np.int64) * 24)[:, None, None]
    faces = (box_tris[None, :, :] + offsets).reshape(-1, 3)
    return maillage_brut(verts.reshape(-1, 3), faces, nrms.reshape(-1, 3), uvs.reshape(-1, 2))


def _quads_face_repere(specs: list[tuple[float, float, float, float, float]],
                       origine: np.ndarray, axe_u: np.ndarray, normale: np.ndarray) -> trimesh.Trimesh:
    """Génère en vectorisé N quads frontaux (+normale) (u0, u1, y0, y1, d) dans le repère d'une arête."""
    if not specs:
        return trimesh.Trimesh()
    up = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    det_pos = float(np.cross(axe_u, up) @ normale) >= 0.0
    R = np.column_stack([axe_u, up, normale])
    n_q = len(specs)
    verts = np.empty((n_q, 4, 3), dtype=np.float64)
    nrms = np.broadcast_to(normale, (n_q, 4, 3)).copy()
    uvs = np.empty((n_q, 4, 2), dtype=np.float64)
    base_tris = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64)
    if not det_pos:
        base_tris = base_tris[:, [0, 2, 1]]
    for i, (u0, u1, y0, y1, d) in enumerate(specs):
        if u1 < u0:
            u0, u1 = u1, u0
        if y1 < y0:
            y0, y1 = y1, y0
        loc_v = np.array([[u0, y0, d], [u1, y0, d], [u1, y1, d], [u0, y1, d]], dtype=np.float64)
        verts[i] = loc_v @ R.T + origine
        uvs[i] = np.array([[u0, y0], [u1, y0], [u1, y1], [u0, y1]], dtype=np.float64)
    offsets = (np.arange(n_q, dtype=np.int64) * 4)[:, None, None]
    faces = (base_tris[None, :, :] + offsets).reshape(-1, 3)
    return maillage_brut(verts.reshape(-1, 3), faces, nrms.reshape(-1, 3), uvs.reshape(-1, 2))


def _etages_bande(y0: float, y1: float, y_ref: float, h_etage: float) -> list[tuple[int, float, float]]:
    """Découpe une bande verticale [y0, y1] en niveaux d'étage cohérents avec `y_ref`."""
    if y1 - y0 < 1e-3:
        return []
    niveaux: list[tuple[int, float, float]] = []
    f_start = math.floor((y0 - y_ref) / max(h_etage, 1e-3) + 1e-6)
    ya = y0
    f_idx = f_start
    while ya < y1 - 1e-3:
        yb_nom = y_ref + (f_idx + 1) * h_etage
        yb = min(y1, yb_nom)
        if yb - ya < 0.05 and yb < y1 - 1e-3:
            f_idx += 1
            continue
        if y1 - yb < 0.12:
            yb = y1
        niveaux.append((f_idx, ya, yb))
        ya = yb
        f_idx += 1
    return niveaux


def _baies_arete(u_debut_course: float, L_edge: float, L_course: float, taille: float,
                 yf0: float, yf1: float, mat: str, b: Batiment, *,
                 est_rdc: bool, est_entree_edge: bool, avec_balcons: bool) -> list[dict[str, Any]]:
    """Calcule les baies architecturales (fenêtres, portes-fenêtres, vitrines, entrée) le long d'une arête."""
    h_n = yf1 - yf0
    if L_edge < 1.1 or h_n < 1.85:
        return []
    n_bays = max(1, int(round(L_course / taille)))
    bay_w = L_course / n_bays
    echelle_u = (n_bays * taille) / L_course
    marge_bord = 0.16
    baies: list[dict[str, Any]] = []

    b0_idx = max(0, int(math.floor(u_debut_course / bay_w)) - 1)
    b1_idx = min(n_bays - 1, int(math.ceil((u_debut_course + L_edge) / bay_w)))
    bays_dans_arete: list[tuple[int, float, float]] = []
    for bi in range(b0_idx, b1_idx + 1):
        if mat == "vitrine":
            f0, f1 = 0.08, 0.92
        elif mat == "mur_rideau":
            f0, f1 = 0.07, 0.93
        else:
            f0, f1 = 0.29, 0.71
        w0 = (bi + f0) * bay_w - u_debut_course
        w1 = (bi + f1) * bay_w - u_debut_course
        if w0 >= marge_bord and w1 <= L_edge - marge_bord and (w1 - w0) >= 0.44:
            bays_dans_arete.append((bi, w0, w1))

    if not bays_dans_arete:
        return []

    idx_entree = len(bays_dans_arete) // 2 if (est_rdc and est_entree_edge and not b.commerce) else -1
    base_fac = b.facade.partition(":")[0]
    niv_rel = round((yf0 - b.base) / max(b.hauteur_etage, 1e-3))

    for pos, (bi, w0, w1) in enumerate(bays_dans_arete):
        est_entree = (pos == idx_entree)
        balcon_filant = (
            avec_balcons and (mat not in ("vitrine", "mur_rideau"))
            and b.etages >= 3 and niv_rel == 1
        )
        balconnet = (
            avec_balcons and (mat not in ("vitrine", "mur_rideau"))
            and base_fac == "facade_pierre" and niv_rel >= 2 and (niv_rel % 2 == 1) and niv_rel < b.etages
        )
        if mat == "vitrine":
            yw0 = yf0 + 0.14
            yw1 = min(yf1 - 0.52, yf0 + 0.78 * h_n)
            kind = "vitrine"
        elif mat == "mur_rideau":
            yw0 = yf0 + 0.58
            yw1 = yf1 - 0.18
            kind = "mur_rideau"
        elif est_entree:
            yw0 = yf0 + 0.04
            yw1 = min(yf1 - 0.36, yf0 + 2.55)
            kind = "entree"
        elif balcon_filant or (base_fac == "facade_pierre" and balconnet):
            yw0 = yf0 + 0.16
            yw1 = min(yf1 - 0.36, yf0 + 0.82 * h_n)
            kind = "porte_fenetre"
        else:
            yw0 = yf0 + 0.82
            yw1 = min(yf1 - 0.34, yf0 + 0.82 * h_n)
            kind = "fenetre"
        if yw1 - yw0 < 0.70:
            continue
        baies.append({
            "bi": bi,
            "bay_w": bay_w,
            "echelle_u": echelle_u,
            "w0": w0,
            "w1": w1,
            "yw0": yw0,
            "yw1": yw1,
            "kind": kind,
            "balcon_filant": balcon_filant,
            "balconnet": balconnet,
        })
    return baies


def _choisir_arete_entree(longueurs: np.ndarray, normales: np.ndarray, course: list[int]) -> int:
    """Choisit l'arête d'entrée principale : la plus longue arête (>= 2.6 m), orientée vers +Z en cas d'égalité."""
    cands = [
        (round(float(longueurs[k]), 3), float(normales[k][1]), k)
        for k in course
        if longueurs[k] >= 2.6
    ]
    return max(cands)[2] if cands else -1


def _murs_volume(v: Volume, b: Batiment, mat_facade: str, *, detail: str = "riche") -> dict[str, list[trimesh.Trimesh]]:
    """Murs 3D d'un volume : façades percées de vraies embrasures en retrait (14-18 cm), normales sortantes,
    et UV métriques d'étage exacts (compatibles à 100 % avec le contrôle travées × étages)."""
    sortie: dict[str, list[trimesh.Trimesh]] = defaultdict(list)
    poly = v.polygone
    t_fac = voc.materiau(mat_facade)["taille_m"]
    t_vit = voc.materiau("vitrine")["taille_m"]
    y_ref = b.base + (b.hauteur_rdc if b.commerce else 0.0)
    bandes = []
    if b.commerce and v.y0 <= b.base + 1e-6:
        bandes.append((v.y0, b.base + b.hauteur_rdc, "vitrine", t_vit, lambda y: (y - b.base) * t_vit / b.hauteur_rdc))
        bandes.append((b.base + b.hauteur_rdc, v.y1, mat_facade, t_fac, lambda y: (y - y_ref) * t_fac / b.hauteur_etage))
    else:
        bandes.append((v.y0, v.y1, mat_facade, t_fac, lambda y: (y - y_ref) * t_fac / b.hauteur_etage))

    prof_emb = min(0.16, 0.25 * min(max(v.lu, 0.4), max(v.lv, 0.4)))
    if prof_emb < 0.08:
        prof_emb = 0.0

    profil = _profil_archi(b, detail=detail)
    avec_balc = profil["avec_balcons"]

    for r_idx, anneau in enumerate(_anneaux(poly)):
        if len(anneau) < 3:
            continue
        normales = _normales_dehors(poly, anneau)
        longueurs = np.hypot(*(np.roll(anneau, -1, axis=0) - anneau).T)
        courses = _courses(anneau)
        # L'arête d'entrée est la plus longue arête d'au moins 2.6 m (préfère +Z en cas d'égalité)
        entree_k = (
            _choisir_arete_entree(longueurs, normales, list(range(len(anneau))))
            if (r_idx == 0 and v.y0 <= b.base + 1e-6 and not b.commerce)
            else -1
        )

        for course in courses:
            L_course = float(sum(longueurs[k] for k in course))
            if L_course < 1e-3:
                continue
            for y0, y1, mat, taille, fv in bandes:
                if y1 - y0 < 1e-3:
                    continue
                h_etage = b.hauteur_rdc if mat == "vitrine" else b.hauteur_etage
                is_curtain = (mat.partition(":")[0] == "mur_rideau")
                echelle_u = max(1, int(round(L_course / taille))) * taille / L_course
                u = 0.0
                for k in course:
                    p, q = anneau[k], anneau[(k + 1) % len(anneau)]
                    L = float(longueurs[k])
                    if L < 1e-4:
                        continue
                    t_dir = (q - p) / L
                    n2 = normales[k]
                    normale = np.array([n2[0], 0.0, n2[1]], dtype=np.float64)
                    ua, ub = u * echelle_u, (u + L) * echelle_u
                    quads: list[tuple[Any, Any, Any, Any, np.ndarray, list[tuple[float, float]]]] = []

                    def pt(dist_s: float, y_val: float, d_val: float = 0.0) -> tuple[float, float, float]:
                        px = p[0] + t_dir[0] * dist_s + n2[0] * d_val
                        pz = p[1] + t_dir[1] * dist_s + n2[1] * d_val
                        return (float(px), float(y_val), float(pz))

                    def u_clair(baie: dict[str, Any]) -> tuple[float, float]:
                        # Mappe allèges/linteaux/jouées dans la bande pure de trumeau pour éviter tout artefact 2D
                        u0_pur = ua + ((baie["bi"] + 0.03) * baie["bay_w"] - u) * echelle_u
                        u1_pur = ua + ((baie["bi"] + 0.21) * baie["bay_w"] - u) * echelle_u
                        u0_c = min(ub, max(ua, u0_pur))
                        u1_c = min(ub, max(u0_c + 1e-3, u1_pur))
                        if u1_c > ub:
                            u1_c = ub
                            u0_c = max(ua, ub - 0.12 * taille)
                        return float(u0_c), float(u1_c)

                    niveaux = _etages_bande(y0, y1, b.base if mat == "vitrine" else y_ref, h_etage)
                    if not niveaux:
                        niveaux = [(0, y0, y1)]

                    for _, yf0, yf1 in niveaux:
                        est_rdc_band = (yf0 <= b.base + 0.35)
                        niv_rel = round((yf0 - b.base) / max(b.hauteur_etage, 1e-3))
                        percer = (
                            (prof_emb >= 0.08)
                            and (not is_curtain)
                            and (
                                detail == "riche"
                                or (detail == "allege" and (b.etages <= 8 or niv_rel <= 5))
                                or (detail == "urbain" and (mat == "vitrine" or est_rdc_band))
                            )
                        )
                        baies = _baies_arete(
                            u, L, L_course, taille, yf0, yf1, mat, b,
                            est_rdc=est_rdc_band, est_entree_edge=(k == entree_k), avec_balcons=avec_balc,
                        ) if percer else []

                        if not baies:
                            va, vb = float(fv(yf0)), float(fv(yf1))
                            quads.append((
                                pt(0.0, yf0), pt(L, yf0), pt(L, yf1), pt(0.0, yf1),
                                normale, [(ua, va), (ub, va), (ub, vb), (ua, vb)],
                            ))
                            continue

                        # Premier quad GARANTI sur le plan extérieur (normale sortante exacte pour face 0)
                        marge_pur = 0.07 if mat == "vitrine" else 0.18
                        s_cur = 0.0
                        bi_prev: int | None = None
                        for idx_b, baie in enumerate(baies):
                            w0, w1 = baie["w0"], baie["w1"]
                            yw0, yw1 = baie["yw0"], baie["yw1"]
                            prof_b = min(0.22, 0.30 * min(v.lu, v.lv)) if baie["kind"] == "entree" else prof_emb
                            if w0 - s_cur > 1e-4:
                                u_s = float(ua) if bi_prev is None else float((bi_prev + 1.0 - marge_pur) * taille)
                                u_w0 = float((baie["bi"] + marge_pur) * taille)
                                if u_w0 <= u_s + 1e-4:
                                    u_s = max(float(ua), u_w0 - 0.12 * taille)
                                ym_p = 0.5 * (yf0 + yf1)
                                # Deux quads verticaux sur le trumeau (UV 100 % en maçonnerie pure sans faux décor 2D)
                                quads.append((
                                    pt(s_cur, yf0), pt(w0, yf0), pt(w0, ym_p), pt(s_cur, ym_p),
                                    normale, [(u_s, float(fv(yf0))), (u_w0, float(fv(yf0))),
                                              (u_w0, float(fv(ym_p))), (u_s, float(fv(ym_p)))],
                                ))
                                quads.append((
                                    pt(s_cur, ym_p), pt(w0, ym_p), pt(w0, yf1), pt(s_cur, yf1),
                                    normale, [(u_s, float(fv(ym_p))), (u_w0, float(fv(ym_p))),
                                              (u_w0, float(fv(yf1))), (u_s, float(fv(yf1)))],
                                ))

                            uc0, uc1 = u_clair(baie)
                            # Allège (sous l'ouverture), scindée en 2 quads horizontaux pour préserver c + 0.05n dehors
                            if yw0 - yf0 > 1e-4:
                                wm = 0.5 * (w0 + w1)
                                um = 0.5 * (uc0 + uc1)
                                va0, va1 = float(fv(yf0)), float(fv(yw0))
                                quads.append((
                                    pt(w0, yf0), pt(wm, yf0), pt(wm, yw0), pt(w0, yw0),
                                    normale, [(uc0, va0), (um, va0), (um, va1), (uc0, va1)],
                                ))
                                quads.append((
                                    pt(wm, yf0), pt(w1, yf0), pt(w1, yw0), pt(wm, yw0),
                                    normale, [(um, va0), (uc1, va0), (uc1, va1), (um, va1)],
                                ))
                            # Linteau (au-dessus de l'ouverture), scindé en 2 quads
                            if yf1 - yw1 > 1e-4:
                                wm = 0.5 * (w0 + w1)
                                um = 0.5 * (uc0 + uc1)
                                vl0, vl1 = float(fv(yw1)), float(fv(yf1))
                                quads.append((
                                    pt(w0, yw1), pt(wm, yw1), pt(wm, yf1), pt(w0, yf1),
                                    normale, [(uc0, vl0), (um, vl0), (um, vl1), (uc0, vl1)],
                                ))
                                quads.append((
                                    pt(wm, yw1), pt(w1, yw1), pt(w1, yf1), pt(wm, yf1),
                                    normale, [(um, vl0), (uc1, vl0), (uc1, vl1), (um, vl1)],
                                ))

                            # Jouées verticales d'embrasure 3D dans `_murs_volume` (`y` varie → UV exact et non dégénéré) ;
                            # appuis & sous-linteaux horizontaux mappés en profondeur `z_local` dans `_modenature_volume`.
                            n_g = np.array([t_dir[0], 0.0, t_dir[1]], dtype=np.float64)
                            n_d = -n_g
                            vj0, vj1 = float(fv(yw0)), float(fv(yw1))
                            # Tableau gauche (regarde +t_dir)
                            quads.append((
                                pt(w0, yw0, -prof_b), pt(w0, yw0, 0.0), pt(w0, yw1, 0.0), pt(w0, yw1, -prof_b),
                                n_g, [(uc0, vj0), (uc1, vj0), (uc1, vj1), (uc0, vj1)],
                            ))
                            # Tableau droit (regarde -t_dir)
                            quads.append((
                                pt(w1, yw0, 0.0), pt(w1, yw0, -prof_b), pt(w1, yw1, -prof_b), pt(w1, yw1, 0.0),
                                n_d, [(uc0, vj0), (uc1, vj0), (uc1, vj1), (uc0, vj1)],
                            ))
                            s_cur = w1
                            bi_prev = int(baie["bi"])

                        if L - s_cur > 1e-4:
                            u_s = float(ua) if bi_prev is None else min(float(ub) - 1e-3, float((bi_prev + 1.0 - marge_pur) * taille))
                            ym_p = 0.5 * (yf0 + yf1)
                            quads.append((
                                pt(s_cur, yf0), pt(L, yf0), pt(L, ym_p), pt(s_cur, ym_p),
                                normale, [(u_s, float(fv(yf0))), (ub, float(fv(yf0))),
                                          (ub, float(fv(ym_p))), (u_s, float(fv(ym_p)))],
                            ))
                            quads.append((
                                pt(s_cur, ym_p), pt(L, ym_p), pt(L, yf1), pt(s_cur, yf1),
                                normale, [(u_s, float(fv(ym_p))), (ub, float(fv(ym_p))),
                                          (ub, float(fv(yf1))), (u_s, float(fv(yf1)))],
                            ))

                    if quads:
                        sortie[mat].append(_quads_en_maillage(quads))
                    u += L
    return sortie


def _modenature_volume(v: Volume, b: Batiment, mat_facade: str, *, detail: str = "riche") -> dict[str, list[trimesh.Trimesh]]:
    """Modénatures architecturales 3D autour des façades et dans les embrasures :
    soubassement RDC, portes + marquises, vitrages PBR verre + menuiseries, appuis/linteaux,
    bandeaux d'étage, chaînages d'angle, balcons à garde-corps ajourés, corniches sommitales."""
    sortie: dict[str, list[trimesh.Trimesh]] = defaultdict(list)
    poly = v.polygone
    t_fac = voc.materiau(mat_facade)["taille_m"]
    t_vit = voc.materiau("vitrine")["taille_m"]
    y_ref = b.base + (b.hauteur_rdc if b.commerce else 0.0)
    prof_emb = min(0.16, 0.25 * min(max(v.lu, 0.4), max(v.lv, 0.4)))
    if prof_emb < 0.08:
        return sortie

    cfg = _profil_archi(b, detail=detail)
    richesse = (detail == "riche")
    trim_m = cfg["trim"]
    soub_m = cfg["soubassement"]
    menu_m = cfg["menuiserie"]
    gc_m = cfg["garde_corps"]
    porte_m = cfg["porte"]
    fond_m = "beton_cire:anthracite"

    bandes = []
    if b.commerce and v.y0 <= b.base + 1e-6:
        bandes.append((v.y0, b.base + b.hauteur_rdc, "vitrine", t_vit))
        bandes.append((b.base + b.hauteur_rdc, v.y1, mat_facade, t_fac))
    else:
        bandes.append((v.y0, v.y1, mat_facade, t_fac))

    for r_idx, anneau in enumerate(_anneaux(poly)):
        if len(anneau) < 3:
            continue
        normales = _normales_dehors(poly, anneau)
        longueurs = np.hypot(*(np.roll(anneau, -1, axis=0) - anneau).T)
        courses = _courses(anneau)

        # Indices des arêtes situées à un coin franc (début de chaque course)
        coins_aretes = {course[0] for course in courses} if len(courses) > 1 else set()
        entree_k = (
            _choisir_arete_entree(longueurs, normales, list(range(len(anneau))))
            if (r_idx == 0 and v.y0 <= b.base + 1e-6 and not b.commerce)
            else -1
        )

        for course in courses:
            L_course = float(sum(longueurs[k] for k in course))
            if L_course < 1e-3:
                continue
            u_cumul = 0.0
            for k in course:
                p, q = anneau[k], anneau[(k + 1) % len(anneau)]
                L = float(longueurs[k])
                if L < 1e-4:
                    continue
                t2 = (q - p) / L
                n2 = normales[k]
                origine = np.array([p[0], 0.0, p[1]], dtype=np.float64)
                axe_u = np.array([t2[0], 0.0, t2[1]], dtype=np.float64)
                n_3d = np.array([n2[0], 0.0, n2[1]], dtype=np.float64)

                par_mat_boxes: dict[str, list[tuple[float, float, float, float, float, float]]] = defaultdict(list)
                par_mat_quads: dict[str, list[tuple[float, float, float, float, float]]] = defaultdict(list)
                par_mat_horiz_quads: dict[str, list[tuple[Any, Any, Any, Any, np.ndarray, list[tuple[float, float]]]]] = defaultdict(list)

                # 1. Corniche sommitale moulurée en saillie sous le toit
                y_haut = v.y1
                if y_haut - v.y0 >= 1.2:
                    proj_c = 0.22 if richesse else 0.16
                    par_mat_boxes[trim_m].append((-0.10, L + 0.10, y_haut - 0.24, y_haut - 0.14, -0.01, 0.10))
                    par_mat_boxes[trim_m].append((-proj_c, L + proj_c, y_haut - 0.14, y_haut, -0.01, proj_c))
                    if richesse and b.etages >= 3 and (y_haut - v.y0) > 6.0:
                        par_mat_boxes[trim_m].append((-0.05, L + 0.05, y_haut - 0.42, y_haut - 0.34, -0.01, 0.05))

                # 2. Soubassement RDC + bandeau d'étage + chaînages d'angle
                plinthe_traitee = False
                if v.y0 <= b.base + 1e-6 and (v.y1 - v.y0) >= 2.0:
                    y_plinthe = min(v.y0 + 0.56, v.y1 - 0.5)
                    if not b.commerce and k != entree_k:
                        par_mat_boxes[soub_m].append((-0.05, L + 0.05, v.y0, y_plinthe, -0.01, 0.050))
                        par_mat_boxes[trim_m].append((-0.06, L + 0.06, y_plinthe, y_plinthe + 0.065, -0.01, 0.068))
                        plinthe_traitee = True
                    y_band_rdc = v.y0 + b.hauteur_rdc
                    if y_band_rdc < v.y1 - 0.6:
                        par_mat_boxes[trim_m].append((-0.06, L + 0.06, y_band_rdc - 0.07, y_band_rdc + 0.06, -0.01, 0.075))
                        if b.commerce:
                            par_mat_boxes[menu_m].append((-0.05, L + 0.05, y_band_rdc - 0.44, y_band_rdc - 0.09, -0.01, 0.065))

                # Chaînes d'angle (harpage pierre aux coins) sur arêtes assez longues
                if cfg["avec_chaines"] and r_idx == 0 and L >= 2.5 and k in coins_aretes:
                    y_c0 = v.y0 + 0.62 if v.y0 <= b.base + 1e-6 else v.y0
                    y_c1 = v.y1 - 0.25
                    if y_c1 - y_c0 > 1.0:
                        yc = y_c0
                        grand = True
                        while yc + 0.28 < y_c1:
                            yh = min(y_c1, yc + 0.36)
                            w_q = 0.34 if grand else 0.22
                            par_mat_boxes[trim_m].append((-0.04, w_q, yc, yh, -0.005, 0.042))
                            yc = yh + 0.04
                            grand = not grand

                # 3. Baies, murs-rideaux continus, balcons et porte d'entrée
                for y0, y1, mat, taille in bandes:
                    if y1 - y0 < 1e-3:
                        continue
                    h_etage = b.hauteur_rdc if mat == "vitrine" else b.hauteur_etage
                    mat_base = mat.partition(":")[0]
                    niveaux = _etages_bande(y0, y1, b.base if mat == "vitrine" else y_ref, h_etage)
                    if not niveaux:
                        niveaux = [(0, y0, y1)]

                    # Mur-rideau : vitrage continu + meneaux verticaux pleine hauteur + allèges continues
                    if mat_base == "mur_rideau":
                        if L >= 1.2 and (y1 - y0) >= 1.5:
                            n_bays = max(1, int(round(L_course / taille)))
                            bay_w = L_course / n_bays
                            pas_col = 2 if detail == "urbain" else 1
                            b0_i = max(0, int(math.floor(u_cumul / bay_w)))
                            b1_i = min(n_bays, int(math.ceil((u_cumul + L) / bay_w)))
                            for bi in range(b0_i, b1_i + 1, pas_col):
                                xm = bi * bay_w - u_cumul
                                if 0.05 <= xm <= L - 0.05:
                                    par_mat_boxes[trim_m].append((xm - 0.035, xm + 0.035, y0, y1, -0.005, 0.068))
                            par_mat_quads["verre"].append((0.02, L - 0.02, y0 + 0.05, y1 - 0.05, 0.012))
                            for n_i, (_, yf0, yf1) in enumerate(niveaux):
                                if detail == "urbain" and n_i > 0 and (n_i % 2 == 1) and len(niveaux) > 6:
                                    continue
                                par_mat_boxes[trim_m].append((-0.02, L + 0.02, yf0, min(yf1, yf0 + 0.36), -0.005, 0.072))
                                if richesse and yf1 - yf0 >= 2.1:
                                    yt = yf0 + 0.68 * (yf1 - yf0)
                                    par_mat_boxes[menu_m].append((0.02, L - 0.02, yt - 0.018, yt + 0.018, 0.0, 0.038))
                        continue

                    for niv_i, yf0, yf1 in niveaux:
                        est_rdc_band = (yf0 <= b.base + 0.35)
                        niv_rel = round((yf0 - b.base) / max(b.hauteur_etage, 1e-3))

                        # Bandeaux horizontaux sur niveaux courants lorsque détaillés au niveau urbain/allégé
                        if detail == "urbain" and not est_rdc_band and mat != "vitrine":
                            if (niv_rel == 1 and cfg["avec_balcons"]) and L >= 2.4:
                                bu0, bu1 = 0.25, L - 0.25
                                par_mat_boxes[trim_m].append((bu0, bu1, yf0 - 0.04, yf0 + 0.10, -0.01, 0.36))
                                yg0, yg1 = yf0 + 0.10, yf0 + 1.00
                                par_mat_boxes[gc_m].extend([
                                    (bu0 + 0.02, bu1 - 0.02, yg1 - 0.035, yg1, 0.32, 0.355),
                                    (bu0 + 0.02, bu0 + 0.055, yg0, yg1, 0.0, 0.355),
                                    (bu1 - 0.055, bu1 - 0.02, yg0, yg1, 0.0, 0.355),
                                ])
                            elif niv_i > 0 and (niv_rel % 2 == 0 or cfg["classe"] == "classique"):
                                par_mat_boxes[trim_m].append((-0.03, L + 0.03, yf0 - 0.04, yf0 + 0.04, 0.0, 0.042))
                            continue

                        if detail == "allege" and b.etages > 8 and niv_rel > 5 and mat != "vitrine":
                            if niv_rel % 2 == 0:
                                par_mat_boxes[trim_m].append((-0.03, L + 0.03, yf0 - 0.04, yf0 + 0.04, 0.0, 0.042))
                            continue

                        baies = _baies_arete(
                            u_cumul, L, L_course, taille, yf0, yf1, mat, b,
                            est_rdc=est_rdc_band, est_entree_edge=(k == entree_k), avec_balcons=cfg["avec_balcons"],
                        )
                        if est_rdc_band and not b.commerce and (v.y1 - v.y0) >= 2.0:
                            y_plinthe = min(v.y0 + 0.56, v.y1 - 0.5)
                            if not plinthe_traitee:
                                ent_baies = [ba for ba in baies if ba["kind"] == "entree"]
                                s_p = -0.05
                                for eb in ent_baies:
                                    u_stop = eb["w0"] - 0.16
                                    if u_stop > s_p + 0.05:
                                        par_mat_boxes[soub_m].append((s_p, u_stop, v.y0, y_plinthe, -0.01, 0.050))
                                        par_mat_boxes[trim_m].append((s_p, u_stop, y_plinthe, y_plinthe + 0.065, -0.01, 0.068))
                                    s_p = eb["w1"] + 0.16
                                if L + 0.05 > s_p + 0.05:
                                    par_mat_boxes[soub_m].append((s_p, L + 0.05, v.y0, y_plinthe, -0.01, 0.050))
                                    par_mat_boxes[trim_m].append((s_p, L + 0.05, y_plinthe, y_plinthe + 0.065, -0.01, 0.068))
                                plinthe_traitee = True
                            if richesse and detail != "urbain" and cfg["classe"] in ("classique", "brique") and b.hauteur_rdc >= 2.6:
                                s_r = -0.025
                                segs_ref: list[tuple[float, float]] = []
                                for ba_r in baies:
                                    mrg_r = 0.16 if ba_r["kind"] == "entree" else 0.075
                                    if ba_r["w0"] - mrg_r > s_r + 0.08:
                                        segs_ref.append((s_r, ba_r["w0"] - mrg_r))
                                    s_r = ba_r["w1"] + mrg_r
                                if L + 0.025 > s_r + 0.08:
                                    segs_ref.append((s_r, L + 0.025))
                                for y_refend in (v.y0 + 1.15, v.y0 + 1.85, v.y0 + 2.55):
                                    if y_refend + 0.06 < v.y0 + b.hauteur_rdc - 0.20:
                                        for sa_r, sb_r in segs_ref:
                                            par_mat_boxes[soub_m].append((sa_r, sb_r, y_refend, y_refend + 0.045, 0.0, 0.025))
                        if not baies:
                            continue

                        # Balcon filant continu sur l'arête si ce niveau en porte un
                        if any(ba["balcon_filant"] for ba in baies) and L >= 2.4:
                            bu0 = max(0.20, baies[0]["w0"] - 0.35)
                            bu1 = min(L - 0.20, baies[-1]["w1"] + 0.35)
                            d_balc = 0.44 if richesse else 0.36
                            par_mat_boxes[trim_m].append((bu0, bu1, yf0 - 0.04, yf0 + 0.11, -0.01, d_balc))
                            if richesse:
                                par_mat_boxes[trim_m].append((bu0 - 0.03, bu1 + 0.03, yf0 + 0.08, yf0 + 0.125, -0.01, d_balc + 0.03))
                                for ba in baies:
                                    for cs in (ba["w0"] - 0.10, ba["w1"] + 0.02):
                                        par_mat_boxes[trim_m].append((cs, cs + 0.08, yf0 - 0.24, yf0 - 0.04, 0.0, d_balc * 0.72))
                            yg0, yg1 = yf0 + 0.125, yf0 + 1.04
                            par_mat_boxes[gc_m].extend([
                                (bu0 + 0.02, bu1 - 0.02, yg1 - 0.035, yg1, d_balc - 0.045, d_balc - 0.005),
                                (bu0 + 0.02, bu1 - 0.02, yg0 + 0.04, yg0 + 0.065, d_balc - 0.040, d_balc - 0.010),
                                (bu0 + 0.02, bu0 + 0.055, yg0, yg1, 0.0, d_balc - 0.010),
                                (bu1 - 0.055, bu1 - 0.02, yg0, yg1, 0.0, d_balc - 0.010),
                            ])
                            if richesse:
                                xb = bu0 + 0.14
                                while xb < bu1 - 0.10:
                                    par_mat_boxes[gc_m].append((xb - 0.009, xb + 0.009, yg0 + 0.06, yg1 - 0.03, d_balc - 0.035, d_balc - 0.015))
                                    xb += 0.16
                            else:
                                ym_gc = 0.5 * (yg0 + yg1)
                                par_mat_boxes[gc_m].append((bu0 + 0.03, bu1 - 0.03, ym_gc - 0.012, ym_gc + 0.012, d_balc - 0.035, d_balc - 0.015))

                        for ba in baies:
                            w0, w1 = ba["w0"], ba["w1"]
                            yw0, yw1 = ba["yw0"], ba["yw1"]
                            wb = w1 - w0
                            hb = yw1 - yw0
                            kind = ba["kind"]
                            prof_b = min(0.22, 0.30 * min(v.lu, v.lv)) if kind == "entree" else prof_emb

                            # Jouées horizontales d'embrasure (appui bas + sous-linteau) : UV sur profondeur `z_local`
                            # dans la bande de maçonnerie pure -> det(dUV) > 0 partout (aucune dérivée UV nulle).
                            u_h0, u_h1 = 0.02 * taille, 0.17 * taille
                            v_h0, v_h1 = 0.02 * taille, min(0.18 * taille, 0.02 * taille + prof_b)

                            def pt_h(dist_s: float, yy: float, dd: float) -> tuple[float, float, float]:
                                vec = origine + axe_u * dist_s + n_3d * dd
                                return (float(vec[0]), float(yy), float(vec[2]))

                            par_mat_horiz_quads[mat].extend([
                                (
                                    pt_h(w0, yw0, -prof_b), pt_h(w1, yw0, -prof_b), pt_h(w1, yw0, 0.0), pt_h(w0, yw0, 0.0),
                                    np.array([0.0, 1.0, 0.0], dtype=np.float64),
                                    [(u_h0, v_h0), (u_h1, v_h0), (u_h1, v_h1), (u_h0, v_h1)],
                                ),
                                (
                                    pt_h(w0, yw1, 0.0), pt_h(w1, yw1, 0.0), pt_h(w1, yw1, -prof_b), pt_h(w0, yw1, -prof_b),
                                    np.array([0.0, -1.0, 0.0], dtype=np.float64),
                                    [(u_h0, v_h1), (u_h1, v_h1), (u_h1, v_h0), (u_h0, v_h0)],
                                ),
                            ])

                            if kind == "entree":
                                prof_b = min(0.22, 0.30 * min(v.lu, v.lv))
                                d_p = -prof_b
                                par_mat_boxes[trim_m].append((w0 - 0.16, w1 + 0.16, yf0, yf0 + 0.12, -0.02, 0.42))
                                y_imp = max(yw0 + 1.85, yw1 - 0.42)
                                par_mat_boxes[porte_m].append((w0 + 0.03, w1 - 0.03, yw0, y_imp, d_p + 0.005, d_p + 0.060))
                                par_mat_quads[fond_m].append((w0 + 0.005, w1 - 0.005, y_imp, yw1, d_p + 0.002))
                                par_mat_quads["verre"].append((w0 + 0.04, w1 - 0.04, y_imp + 0.03, yw1 - 0.03, d_p + 0.018))
                                par_mat_boxes[menu_m].extend([
                                    (w0, w0 + 0.05, yw0, yw1, d_p + 0.005, d_p + 0.045),
                                    (w1 - 0.05, w1, yw0, yw1, d_p + 0.005, d_p + 0.045),
                                    (w0, w1, y_imp - 0.02, y_imp + 0.04, d_p + 0.005, d_p + 0.055),
                                    (w0, w1, yw1 - 0.05, yw1, d_p + 0.005, d_p + 0.045),
                                ])
                                xm = 0.5 * (w0 + w1)
                                if detail != "urbain":
                                    par_mat_boxes["laiton"].append((xm + 0.18, xm + 0.30, yw0 + 0.96, yw0 + 1.04, d_p + 0.06, d_p + 0.10))
                                par_mat_boxes[trim_m].extend([
                                    (w0 - 0.16, w0, yf0 + 0.12, yw1, -0.01, 0.085),
                                    (w1, w1 + 0.16, yf0 + 0.12, yw1, -0.01, 0.085),
                                    (w0 - 0.22, w1 + 0.22, yw1, yw1 + 0.18, -0.01, 0.10),
                                ])
                                if cfg["avec_marquise"]:
                                    ymq = yw1 + 0.19
                                    par_mat_boxes["metal_noir"].extend([
                                        (w0 - 0.18, w1 + 0.18, ymq, ymq + 0.04, 0.0, 0.72),
                                        (w0 - 0.15, w0 - 0.09, ymq - 0.22, ymq, 0.0, 0.45),
                                        (w1 + 0.09, w1 + 0.15, ymq - 0.22, ymq, 0.0, 0.45),
                                    ])
                                    par_mat_boxes["verre"].append((w0 - 0.14, w1 + 0.14, ymq + 0.035, ymq + 0.055, 0.04, 0.68))
                                continue

                            # Baies vitrées standards / portes-fenêtres / vitrines
                            d_v = -prof_emb + 0.020
                            par_mat_quads[fond_m].append((w0 + 0.002, w1 - 0.002, yw0 + 0.002, yw1 - 0.002, -prof_emb + 0.001))
                            par_mat_quads["verre"].append((w0 + 0.025, w1 - 0.025, yw0 + 0.025, yw1 - 0.025, d_v + 0.004))

                            cad = 0.050
                            par_mat_boxes[menu_m].extend([
                                (w0, w0 + cad, yw0, yw1, d_v - 0.008, d_v + 0.024),
                                (w1 - cad, w1, yw0, yw1, d_v - 0.008, d_v + 0.024),
                                (w0 + cad, w1 - cad, yw0, yw0 + cad, d_v - 0.008, d_v + 0.024),
                                (w0 + cad, w1 - cad, yw1 - cad, yw1, d_v - 0.008, d_v + 0.024),
                            ])
                            if detail != "urbain":
                                if wb >= 0.75:
                                    wm = 0.5 * (w0 + w1)
                                    par_mat_boxes[menu_m].append((wm - 0.022, wm + 0.022, yw0 + cad, yw1 - cad, d_v - 0.006, d_v + 0.028))
                                if hb >= 0.95:
                                    yt = yw0 + 0.66 * hb
                                    par_mat_boxes[menu_m].append((w0 + cad, w1 - cad, yt - 0.014, yt + 0.014, d_v - 0.004, d_v + 0.022))
                                if richesse and kind != "vitrine" and wb >= 1.0 and hb >= 1.15:
                                    yt2 = yw0 + 0.34 * hb
                                    par_mat_boxes[menu_m].append((w0 + cad, w1 - cad, yt2 - 0.010, yt2 + 0.010, d_v - 0.002, d_v + 0.018))

                            if not ba["balcon_filant"] and kind != "vitrine":
                                par_mat_boxes[trim_m].append((w0 - 0.065, w1 + 0.065, yw0 - 0.055, yw0 + 0.002, -0.02, 0.068))
                                if richesse:
                                    par_mat_boxes[trim_m].append((w0 - 0.045, w1 + 0.045, yw0 - 0.082, yw0 - 0.055, 0.0, 0.045))

                            if kind != "vitrine" and detail != "urbain":
                                par_mat_boxes[trim_m].append((w0 - 0.075, w1 + 0.075, yw1 - 0.005, yw1 + 0.095, -0.01, 0.052))
                                if richesse and cfg["classe"] in ("classique", "brique"):
                                    par_mat_boxes[trim_m].append((w0 - 0.105, w1 + 0.105, yw1 + 0.095, yw1 + 0.145, 0.0, 0.078))
                                    xm = 0.5 * (w0 + w1)
                                    par_mat_boxes[trim_m].append((xm - 0.06, xm + 0.06, yw1 + 0.01, yw1 + 0.13, 0.04, 0.085))
                                    par_mat_boxes[trim_m].extend([
                                        (w0 - 0.075, w0, yw0, yw1, -0.01, 0.032),
                                        (w1, w1 + 0.075, yw0, yw1, -0.01, 0.032),
                                    ])

                            if ba["balconnet"] and not ba["balcon_filant"] and detail != "urbain":
                                bu0, bu1 = w0 - 0.12, w1 + 0.12
                                d_bal = 0.28
                                par_mat_boxes[trim_m].append((bu0, bu1, yw0 - 0.06, yw0 + 0.03, -0.01, d_bal))
                                yg0, yg1 = yw0 + 0.03, yw0 + 0.98
                                par_mat_boxes[gc_m].extend([
                                    (bu0 + 0.02, bu1 - 0.02, yg1 - 0.03, yg1, d_bal - 0.04, d_bal - 0.008),
                                    (bu0 + 0.02, bu1 - 0.02, yg0 + 0.04, yg0 + 0.065, d_bal - 0.04, d_bal - 0.008),
                                    (bu0 + 0.02, bu0 + 0.05, yg0, yg1, 0.0, d_bal - 0.01),
                                    (bu1 - 0.05, bu1 - 0.02, yg0, yg1, 0.0, d_bal - 0.01),
                                ])
                                if richesse:
                                    xb = bu0 + 0.13
                                    while xb < bu1 - 0.09:
                                        par_mat_boxes[gc_m].append((xb - 0.008, xb + 0.008, yg0 + 0.06, yg1 - 0.03, d_bal - 0.03, d_bal - 0.015))
                                        xb += 0.15

                for mat_b, boxes in par_mat_boxes.items():
                    if boxes:
                        sortie[mat_b].append(_boites_repere(boxes, origine, axe_u, n_3d))
                for mat_q, q_specs in par_mat_quads.items():
                    if q_specs:
                        sortie[mat_q].append(_quads_face_repere(q_specs, origine, axe_u, n_3d))
                for mat_h, h_quads in par_mat_horiz_quads.items():
                    if h_quads:
                        sortie[mat_h].append(_quads_en_maillage(h_quads))
                u_cumul += L
    return sortie


def _decaler_anneau(poly: Polygon, anneau: np.ndarray, r: float) -> np.ndarray:
    """Décalage en onglet de chaque sommet de `r` vers l'intérieur de la matière (borné aux angles aigus)."""
    n_dehors = _normales_dehors(poly, anneau)
    n1, n2 = -np.roll(n_dehors, 1, axis=0), -n_dehors                 # normales entrantes des deux arêtes
    s = n1 + n2
    cos_demi = np.clip((1.0 + np.einsum("ij,ij->i", n1, n2)) / 2.0, 1e-6, 1.0)
    longueur = np.minimum(r / np.sqrt(cos_demi), 3.0 * r)
    s /= np.maximum(np.hypot(s[:, 0], s[:, 1]), 1e-12)[:, None]
    return anneau + s * longueur[:, None]


def _lucarne_3d(largeur: float = 1.05, hauteur: float = 1.45, prof: float = 1.15,
                *, mat_corps: str = "zinc", mat_toit: str = "zinc",
                mat_menuis: str = "bois_peint:blanc_casse", detail: str = "riche") -> dict[str, list[trimesh.Trimesh]]:
    """Lucarne architecturale 3D réelle : jouées latérales, fenêtre vitrée en retrait avec meneau,
    appui saillant et toiture à deux pans débordants (+Z = face vitrée vers l'extérieur)."""
    out: dict[str, list[trimesh.Trimesh]] = defaultdict(list)
    richesse = (detail == "riche")
    hw = largeur / 2.0
    h_mur = hauteur * 0.72
    ep_joue = 0.08
    z_av = 0.0
    z_ar = -prof
    recess = 0.14

    # Jouées latérales, linteau avant et appui bas (dans mat_corps)
    out[mat_corps].extend([
        g.boite(ep_joue, h_mur, prof, x=-hw + ep_joue / 2.0, y=0.0, z=-prof / 2.0),
        g.boite(ep_joue, h_mur, prof, x=hw - ep_joue / 2.0, y=0.0, z=-prof / 2.0),
        g.boite(largeur, 0.14, 0.14, x=0.0, y=h_mur - 0.14, z=z_av - 0.07),
        g.boite(largeur + 0.12, 0.08, 0.16, x=0.0, y=0.0, z=z_av - 0.03),
    ])

    # Fond sombre + vitrage PBR verre + menuiserie en retrait de 14 cm
    w_v = max(0.32, largeur - 2.0 * ep_joue - 0.04)
    h_v = max(0.45, h_mur - 0.24)
    z_v = z_av - recess
    out["beton_cire:anthracite"].append(g.boite(w_v + 0.02, h_v + 0.02, 0.02, x=0.0, y=0.08, z=z_v - 0.02))
    out["verre"].append(g.boite(w_v - 0.04, h_v - 0.04, 0.012, x=0.0, y=0.10, z=z_v))
    cad = 0.045
    menu_boxes = [
        g.boite(cad, h_v, 0.035, x=-w_v / 2.0 + cad / 2.0, y=0.08, z=z_v + 0.01),
        g.boite(cad, h_v, 0.035, x=w_v / 2.0 - cad / 2.0, y=0.08, z=z_v + 0.01),
        g.boite(w_v, cad, 0.035, x=0.0, y=0.08, z=z_v + 0.01),
        g.boite(w_v, cad, 0.035, x=0.0, y=0.08 + h_v - cad, z=z_v + 0.01),
        g.boite(0.032, h_v - 2.0 * cad, 0.032, x=0.0, y=0.08 + cad, z=z_v + 0.012),
    ]
    if richesse and h_v >= 0.70:
        menu_boxes.append(g.boite(w_v - 2.0 * cad, 0.022, 0.024, x=0.0, y=0.08 + h_v * 0.60, z=z_v + 0.012))
    out[mat_menuis].append(g.fusionner(menu_boxes))

    # Fronton triangulaire et toit à 2 pans débordants au-dessus de la lucarne
    deb_x, deb_z = 0.14, 0.16
    ex_l = hw + deb_x
    ez_av = z_av + deb_z
    ez_ar = z_ar - 0.10
    h_fait = h_mur + hauteur * 0.28
    ep_t = 0.06
    # Tympan pignon avant (dans mat_corps)
    pts_tymp = np.array([(-hw, h_mur, z_av), (hw, h_mur, z_av), (0.0, h_fait, z_av)], dtype=np.float64)
    n_tymp = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    out[mat_corps].append(maillage_brut(pts_tymp, _orienter_up(np.array([[0, 1, 2]]), pts_tymp, n_tymp),
                                        np.tile(n_tymp, (3, 1)), pts_tymp[:, [0, 1]]))
    # Deux pans inclinés épais de la toiture de lucarne (débord avant + latéral)
    for sx in (-1.0, 1.0):
        bx = sx * ex_l
        x_f = 0.0
        n_pan = np.array([sx * (h_fait - h_mur), ex_l, 0.0], dtype=np.float64)
        n_pan /= max(np.linalg.norm(n_pan), 1e-9)
        top_q = [
            (bx, h_mur + ep_t, ez_av), (x_f, h_fait + ep_t, ez_av),
            (x_f, h_fait + ep_t, ez_ar), (bx, h_mur + ep_t, ez_ar),
        ]
        bot_q = [
            (bx, h_mur, ez_ar), (x_f, h_fait, ez_ar),
            (x_f, h_fait, ez_av), (bx, h_mur, ez_av),
        ]
        out[mat_toit].append(_quads_en_maillage([
            (top_q[0], top_q[1], top_q[2], top_q[3], n_pan, [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]),
            (bot_q[0], bot_q[1], bot_q[2], bot_q[3], -n_pan, [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]),
            # Rive avant + rive latérale
            (bot_q[3], bot_q[2], top_q[1], top_q[0], np.array([0.0, 0.0, 1.0]), [(0.0, 0.0), (1.0, 0.0), (1.0, 0.1), (0.0, 0.1)]),
            (bot_q[0], bot_q[3], top_q[0], top_q[3], np.array([sx, 0.0, 0.0]), [(0.0, 0.0), (1.0, 0.0), (1.0, 0.1), (0.0, 0.1)]),
        ]))
    return out


def _souche_cheminee_3d(x: float, y_base: float, z: float, hauteur: float,
                        *, mat_corps: str = "brique", mat_chapeau: str = "pierre",
                        pots: int = 2, detail: str = "riche") -> dict[str, list[trimesh.Trimesh]]:
    """Souche de cheminée architecturale avec couronnement mouluré en pierre et mitres en terre cuite."""
    out: dict[str, list[trimesh.Trimesh]] = defaultdict(list)
    w, d = 0.72, 0.48
    out[mat_corps].append(g.boite(w, hauteur, d, x=x, y=y_base, z=z))
    y_top = y_base + hauteur
    out[mat_chapeau].append(g.boite(w + 0.14, 0.09, d + 0.14, x=x, y=y_top, z=z))
    if detail == "riche":
        out[mat_chapeau].append(g.boite(w + 0.06, 0.06, d + 0.06, x=x, y=y_top + 0.09, z=z))
        y_mitre = y_top + 0.15
    else:
        y_mitre = y_top + 0.09
    n_pots = max(1, pots) if detail == "riche" else 1
    xs = [x] if n_pots == 1 else [x - 0.16, x + 0.16]
    for xp in xs:
        out["terre_cuite"].append(g.tronc_de_cone(0.11, 0.085, 0.28, x=xp, y=y_mitre, z=z, sections=10))
    return out


def _poser_local_monde(local_dict: dict[str, list[trimesh.Trimesh]],
                       cx: float, cy: float, cz: float,
                       u_dir: np.ndarray, nrm_out: np.ndarray) -> dict[str, list[trimesh.Trimesh]]:
    """Transforme un dictionnaire de maillages locaux (+Z = vers nrm_out) vers le monde."""
    up = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    n3 = np.array([nrm_out[0], 0.0, nrm_out[1]], dtype=np.float64)
    x3 = np.cross(up, n3)
    x3 /= max(np.linalg.norm(x3), 1e-9)
    M = np.eye(4)
    M[:3, 0] = x3
    M[:3, 1] = up
    M[:3, 2] = n3
    M[:3, 3] = [cx, cy, cz]
    del u_dir
    out: dict[str, list[trimesh.Trimesh]] = defaultdict(list)
    for mat, ms in local_dict.items():
        for m in ms:
            if m is not None and len(m.faces):
                out[mat].append(g.transformer(m, M))
    return out


def _toit_libre(v: Volume, b: Batiment, rng: np.random.Generator, *, detail: str = "riche") -> dict[str, list[trimesh.Trimesh]]:
    """Toit plat/terrasse (acrotère à couvertine, garde-corps, édicule technique travaillé) ou mansarde
    (brisis + moulure de terrasson + lucarnes vitrées 3D + souches de cheminées)."""
    out: dict[str, list[trimesh.Trimesh]] = defaultdict(list)
    poly, y = v.polygone, v.y1
    cfg = _profil_archi(b, detail=detail)
    richesse = (detail == "riche")

    # Vérifie qu'aucun volume supérieur (fût de tour) n'occupe le toit
    a_volume_dessus = any(
        other is not v and other.y0 >= v.y1 - 0.1 and other.polygone.intersects(poly.buffer(-0.2))
        for other in b.volumes
    )

    if v.toit in ("plat", "terrasse"):
        out["terrasse"].append(dalle_plate(poly, y))
        h_ac = 1.0 if v.toit == "terrasse" else 0.45
        anneau = poly.difference(poly.buffer(-0.25, join_style=2))
        for pp in _polygones(anneau):
            out["uni"].append(g.extrusion(pp, h_ac, y=y))
        # Couvertine métallique/pierre en saillie au sommet de l'acrotère
        couv = poly.buffer(0.04, join_style=2).difference(poly.buffer(-0.29, join_style=2))
        for pp in _polygones(couv):
            out["zinc"].append(g.extrusion(pp, 0.06, y=y + h_ac))
        if v.toit == "terrasse" and richesse:
            # Garde-corps périphérique ajouré (lisse haute)
            rail = poly.buffer(-0.09, join_style=2).difference(poly.buffer(-0.14, join_style=2))
            for pp in _polygones(rail):
                out[cfg["garde_corps"]].append(g.extrusion(pp, 0.04, y=y + h_ac + 0.14))

        if b.etages >= 4 and poly.area > 150.0 and not a_volume_dessus:
            zone_ed = poly.buffer(-3.8)
            c = zone_ed.representative_point() if not zone_ed.is_empty else None
            if c is not None:
                ew, ed, eh = 3.8, 3.2, 2.5
                out["uni"].append(g.boite(ew, eh, ed, x=c.x, y=y, z=c.y))
                out["zinc"].append(g.boite(ew + 0.28, 0.10, ed + 0.28, x=c.x, y=y + eh, z=c.y))
                # Porte d'accès technique + ventelles 3D + unité CVC voisine
                out["metal_noir"].append(g.boite(0.95, 2.05, 0.08, x=c.x, y=y, z=c.y + ed / 2.0 + 0.02))
                for lv in range(4):
                    out["metal_noir"].append(g.boite(1.2, 0.05, 0.08, x=c.x + ew / 2.0 + 0.02, y=y + 1.15 + lv * 0.18, z=c.y))
                if richesse and not zone_ed.difference(Point(c).buffer(4.0)).is_empty:
                    # Unité CVC compacte
                    cvc_x, cvc_z = c.x - 2.6, c.y
                    if poly.buffer(-2.2).contains(Point(cvc_x, cvc_z)):
                        out["inox"].append(g.boite(1.4, 1.05, 0.9, x=cvc_x, y=y, z=cvc_z))
                        out["metal_noir"].append(g.cylindre(0.32, 0.06, x=cvc_x - 0.3, y=y + 1.05, z=cvc_z, sections=12))
                        out["metal_noir"].append(g.cylindre(0.32, 0.06, x=cvc_x + 0.3, y=y + 1.05, z=cvc_z, sections=12))
        return out

    # Mansarde : brisis, terrasson, moulure de couronnement, lucarnes vitrées 3D et cheminées
    h_m = 0.9 * b.hauteur_etage
    r = float(min(1.6, 0.18 * math.sqrt(poly.area) / 2.0 + 0.6))
    anneaux_bas = _anneaux(poly)
    anneaux_haut = [_decaler_anneau(poly, a, r) for a in anneaux_bas]
    for bas, haut in zip(anneaux_bas, anneaux_haut):
        m = len(bas)
        for k in range(m):
            a, bb = bas[k], bas[(k + 1) % m]
            c, d = haut[(k + 1) % m], haut[k]
            pts = np.array([(a[0], y, a[1]), (bb[0], y, bb[1]), (c[0], y + h_m, c[1]), (d[0], y + h_m, d[1])])
            nrm = np.cross(pts[1] - pts[0], pts[3] - pts[0])
            ln = np.linalg.norm(nrm)
            if ln < 1e-9:
                continue
            nrm /= ln
            dehors = np.array([0.5 * (a[0] + bb[0]) - 0.5 * (c[0] + d[0]), 0.0, 0.5 * (a[1] + bb[1]) - 0.5 * (c[1] + d[1])])
            if nrm @ dehors < 0:
                nrm = -nrm
            au = (pts[1] - pts[0]) / max(np.linalg.norm(pts[1] - pts[0]), 1e-12)
            av = np.cross(nrm, au)
            out["toiture"].append(maillage_brut(pts, _orienter_up(np.array([[0, 1, 2], [0, 2, 3]]), pts, nrm),
                                                np.tile(nrm, (4, 1)),
                                                np.column_stack([(pts - pts[0]) @ au, (pts - pts[0]) @ av])))
    try:
        dessus = Polygon(anneaux_haut[0], [a for a in anneaux_haut[1:]])
        if not dessus.is_valid:
            dessus = dessus.buffer(0)
        out["toiture"].append(dalle_plate(dessus, y + h_m))
        # Moulure zinc en couronnement du brisis
        bord_t = dessus.buffer(0.08, join_style=2).difference(dessus.buffer(-0.14, join_style=2))
        for pp in _polygones(bord_t):
            out["zinc"].append(g.extrusion(pp, 0.08, y=y + h_m - 0.02))
        if poly.area > 35.0 and not a_volume_dessus:
            ch_pt = dessus.representative_point() if not dessus.is_empty else None
            if ch_pt is not None:
                for mc, ms in _souche_cheminee_3d(ch_pt.x, y + h_m - 0.1, ch_pt.y, 1.35,
                                                  mat_corps=cfg["cheminee"], mat_chapeau=cfg["trim"],
                                                  pots=2, detail=detail).items():
                    out[mc].extend(ms)
    except Exception:  # noqa: BLE001 — terrasson dégénéré (parcelle en pointe) : brisis seul
        pass

    # Lucarnes architecturales 3D (jouées, vitrage verre, menuiserie, toit à 2 pans débordant)
    travee = voc.materiau(b.facade)["taille_m"]
    for anneau in anneaux_bas:
        normales = _normales_dehors(poly, anneau)
        for k in range(len(anneau)):
            p, q = anneau[k], anneau[(k + 1) % len(anneau)]
            L = float(np.hypot(*(q - p)))
            n_l = int((L - 1.5) // travee)
            if detail == "urbain":
                n_l = min(2, n_l)
            if n_l < 1:
                continue
            d_e = (q - p) / L
            nrm = normales[k]
            luc_loc = _lucarne_3d(
                largeur=1.02, hauteur=min(1.48, h_m * 0.68), prof=min(1.42, r + 0.65),
                mat_corps="zinc", mat_toit="zinc",
                mat_menuis=cfg["menuiserie"], detail=detail,
            )
            for j in range(n_l):
                s = (L - n_l * travee) / 2.0 + travee * (j + 0.5)
                c_pos = p + d_e * s - nrm * 0.22
                for ml, ms_l in _poser_local_monde(luc_loc, float(c_pos[0]), y + 0.16, float(c_pos[1]), d_e, nrm).items():
                    out[ml].extend(ms_l)
    return out


def _boite_locale(lx, ly, lz, x=0.0, y=0.0, z=0.0) -> trimesh.Trimesh:
    return g.boite(lx, ly, lz, x=x, y=y, z=z)


def _pente_toit(toiture: str, rng: np.random.Generator) -> float:
    lo, hi = PENTES_TOITURE.get(toiture.partition(":")[0], (30.0, 40.0))
    return math.radians(float(rng.uniform(lo, hi)))


def _pans(L: float, D: float, y: float, pente: float, debord: float, croupe: bool) -> tuple[list, list]:
    """Toit à deux pans (croupe=False) ou quatre pans à vraie épaisseur (rives fermées + débords 30–40 cm),
    faîtage selon x (L ≥ D), repère local centré. Rend (pans de toiture, pignons)."""
    debord = max(0.30, float(debord))
    h = D / 2.0 * math.tan(pente)
    ye = y - debord * math.tan(pente)
    ep = 0.11
    ex, ez = L / 2.0 + debord, D / 2.0 + debord
    r = (L - D) / 2.0 if croupe else ex
    toit, pignons = [], []

    def poly_plan(pts, normale_haut=True):
        pts = np.asarray(pts, dtype=np.float64)
        nrm = np.cross(pts[1] - pts[0], pts[2] - pts[0])
        nrm /= max(np.linalg.norm(nrm), 1e-12)
        if (nrm[1] < 0) == normale_haut:
            nrm = -nrm
        f = np.array([[0, k, k + 1] for k in range(1, len(pts) - 1)])
        f = _orienter_up(f, pts, nrm)
        axe_u = pts[1] - pts[0]
        axe_u /= max(np.linalg.norm(axe_u), 1e-12)
        axe_v = np.cross(nrm, axe_u)
        uv = np.column_stack([(pts - pts[0]) @ axe_u, (pts - pts[0]) @ axe_v])
        return maillage_brut(pts, f, np.tile(nrm, (len(pts), 1)), uv)

    if croupe and r <= 0.0:
        sommet_h = (0.0, y + h + ep, 0.0)
        sommet_b = (0.0, y + h, 0.0)
        coins_h = [(-ex, ye + ep, -ez), (ex, ye + ep, -ez), (ex, ye + ep, ez), (-ex, ye + ep, ez)]
        coins_b = [(-ex, ye, -ez), (ex, ye, -ez), (ex, ye, ez), (-ex, ye, ez)]
        for k in range(4):
            a_h, b_h = coins_h[k], coins_h[(k + 1) % 4]
            a_b, b_b = coins_b[k], coins_b[(k + 1) % 4]
            toit.append(poly_plan([a_h, b_h, sommet_h], True))
            toit.append(poly_plan([b_b, a_b, sommet_b], False))
            toit.append(poly_plan([a_b, b_b, b_h, a_h], True))
    else:
        # Pans nord (-Z) et sud (+Z) avec épaisseur réelle + rives fermées aux égouts/pignons
        pan_n_h = [(-ex, ye + ep, -ez), (ex, ye + ep, -ez), (r, y + h + ep, 0.0), (-r, y + h + ep, 0.0)]
        pan_n_b = [(-ex, ye, -ez), (ex, ye, -ez), (r, y + h, 0.0), (-r, y + h, 0.0)]
        pan_s_h = [(ex, ye + ep, ez), (-ex, ye + ep, ez), (-r, y + h + ep, 0.0), (r, y + h + ep, 0.0)]
        pan_s_b = [(ex, ye, ez), (-ex, ye, ez), (-r, y + h, 0.0), (r, y + h, 0.0)]
        toit.append(poly_plan(pan_n_h, True))
        toit.append(poly_plan(pan_n_b, False))
        toit.append(poly_plan(pan_s_h, True))
        toit.append(poly_plan(pan_s_b, False))
        # Rive égout nord (-Z) et sud (+Z)
        rive_n_n = np.array([0.0, 0.0, -1.0])
        rive_s_n = np.array([0.0, 0.0, 1.0])
        toit.append(_quads_en_maillage([
            (pan_n_b[0], pan_n_b[1], pan_n_h[1], pan_n_h[0], rive_n_n, [(0, 0), (1, 0), (1, 0.1), (0, 0.1)]),
            (pan_s_b[0], pan_s_b[1], pan_s_h[1], pan_s_h[0], rive_s_n, [(0, 0), (1, 0), (1, 0.1), (0, 0.1)]),
        ]))
        if croupe:
            cr_e_h = [(ex, ye + ep, -ez), (ex, ye + ep, ez), (r, y + h + ep, 0.0)]
            cr_e_b = [(ex, ye, -ez), (ex, ye, ez), (r, y + h, 0.0)]
            cr_o_h = [(-ex, ye + ep, ez), (-ex, ye + ep, -ez), (-r, y + h + ep, 0.0)]
            cr_o_b = [(-ex, ye, ez), (-ex, ye, -ez), (-r, y + h, 0.0)]
            toit.extend([
                poly_plan(cr_e_h, True), poly_plan(cr_e_b, False),
                poly_plan(cr_o_h, True), poly_plan(cr_o_b, False),
            ])
            toit.append(_quads_en_maillage([
                (cr_e_b[0], cr_e_b[1], cr_e_h[1], cr_e_h[0], np.array([1.0, 0.0, 0.0]), [(0, 0), (1, 0), (1, 0.1), (0, 0.1)]),
                (cr_o_b[0], cr_o_b[1], cr_o_h[1], cr_o_h[0], np.array([-1.0, 0.0, 0.0]), [(0, 0), (1, 0), (1, 0.1), (0, 0.1)]),
            ]))
        else:
            # Pignons triangulaires + planches de rive rampantes aux 2 pignons
            toit.append(_quads_en_maillage([
                (pan_n_b[1], pan_n_b[2], pan_n_h[2], pan_n_h[1], np.array([1.0, 0.0, 0.0]), [(0, 0), (1, 0), (1, 0.1), (0, 0.1)]),
                (pan_s_b[3], pan_s_b[0], pan_s_h[0], pan_s_h[3], np.array([1.0, 0.0, 0.0]), [(0, 0), (1, 0), (1, 0.1), (0, 0.1)]),
                (pan_n_b[3], pan_n_b[0], pan_n_h[0], pan_n_h[3], np.array([-1.0, 0.0, 0.0]), [(0, 0), (1, 0), (1, 0.1), (0, 0.1)]),
                (pan_s_b[1], pan_s_b[2], pan_s_h[2], pan_s_h[1], np.array([-1.0, 0.0, 0.0]), [(0, 0), (1, 0), (1, 0.1), (0, 0.1)]),
            ]))
            for sx in (-1.0, 1.0):
                x = sx * L / 2.0
                pts = np.array([(x, y, -D / 2.0), (x, y, D / 2.0), (x, y + h, 0.0)])
                nrm = np.array([sx, 0.0, 0.0])
                f = _orienter_up(np.array([[0, 1, 2]]), pts, nrm)
                pignons.append(maillage_brut(pts, f, np.tile(nrm, (3, 1)), pts[:, [2, 1]]))
    dessous = np.array([(-ex, ye, -ez), (ex, ye, -ez), (ex, ye, ez), (-ex, ye, ez)])
    f = _orienter_up(np.array([[0, 1, 2], [0, 2, 3]]), dessous, np.array([0.0, -1.0, 0.0]))
    toit.append(maillage_brut(dessous, f, np.tile([0.0, -1.0, 0.0], (4, 1)), dessous[:, [0, 2]]))
    return toit, pignons


def _tourner_local(m: trimesh.Trimesh) -> trimesh.Trimesh:
    """Rotation locale de +90° (x → z) : sert à mettre le faîtage le long du grand côté."""
    R = np.array([[0.0, 0.0, -1.0], [0.0, 1.0, 0.0], [1.0, 0.0, 0.0]])
    return maillage_brut(np.asarray(m.vertices) @ R.T, m.faces, np.asarray(m.vertex_normals) @ R.T, m.visual.uv)


def _toit_volume(v: Volume, b: Batiment, rng: np.random.Generator, *, detail: str = "riche") -> dict[str, list[trimesh.Trimesh]]:
    """Couverture haute définition : débords d'avant-toit, planches de rive, faîtage/arêtiers,
    gouttières + descentes EP, lucarnes 3D vitrées et souches de cheminées."""
    out: dict[str, list[trimesh.Trimesh]] = defaultdict(list)
    if v.toit is None:
        return out
    if v.libre is not None or v.toit in ("plat", "terrasse", "mansarde"):
        return _toit_libre(v, b, rng, detail=detail)

    L, D, y = v.lu, v.lv, v.y1
    cfg = _profil_archi(b, detail=detail)
    richesse = (detail == "riche")
    if v.toit in ("deux_pans", "quatre_pans"):
        tourne = D > L
        LL, DD = (D, L) if tourne else (L, D)
        pente = _pente_toit(b.toiture, rng)
        debord = 0.36
        croupe = (v.toit == "quatre_pans")
        toit, pignons = _pans(LL, DD, y, pente, debord, croupe)
        out["toiture"].extend(toit)
        out["uni"].extend(pignons)

        h_f = DD / 2.0 * math.tan(pente)
        ye = y - debord * math.tan(pente)
        ex, ez = LL / 2.0 + debord, DD / 2.0 + debord
        r_f = max(0.0, (LL - DD) / 2.0) if croupe else ex
        ep = 0.11

        # 1. Faîtage & arêtiers 3D en saillie
        fait_mat = "zinc" if b.toiture in ("ardoise", "zinc") else b.toiture
        if r_f > 0.05:
            out[fait_mat].append(g.segment((-r_f, y + h_f + ep + 0.03, 0.0), (r_f, y + h_f + ep + 0.03, 0.0),
                                           0.055, sections=6))
        if croupe:
            for sx in (-1.0, 1.0):
                for sz in (-1.0, 1.0):
                    out[fait_mat].append(g.segment(
                        (sx * r_f, y + h_f + ep + 0.02, 0.0), (sx * ex, ye + ep + 0.02, sz * ez),
                        0.042, sections=6,
                    ))

        # 2. Planche de rive / bandeau sous égouts + gouttières demi-rondes & descentes EP
        for sz in (-1.0, 1.0):
            z_g = sz * (ez + 0.03)
            out[cfg["rive"]].append(g.boite(2.0 * ex, 0.13, 0.03, x=0.0, y=ye - 0.02, z=sz * ez))
            out["zinc"].append(g.segment((-ex, ye - 0.035, z_g), (ex, ye - 0.035, z_g), 0.042, sections=6))
        if richesse:
            h_desc = max(0.5, ye - b.base - 0.05)
            for sx in (-1.0, 1.0):
                for sz in (-1.0, 1.0):
                    xw, zw = sx * (LL / 2.0 + 0.045), sz * (DD / 2.0 + 0.045)
                    zg_e = sz * (ez + 0.03)
                    out["zinc"].append(g.cylindre(0.036, h_desc, x=xw, y=b.base + 0.05, z=zw, sections=8))
                    out["zinc"].append(g.segment((xw, ye - 0.04, zg_e), (xw, ye - 0.18, zw), 0.034, sections=6))

        # 3. Souche de cheminée avec couronnement pierre et mitres terre cuite
        if LL >= 5.0 and DD >= 4.0:
            x_ch = min(LL * 0.24, r_f * 0.65) if r_f > 1.0 else 0.0
            z_ch = min(0.65, DD * 0.12)
            y_surf = y + (DD / 2.0 - z_ch) * math.tan(pente)
            y_sommet_voulu = max(y_surf + 0.85, y + h_f + 0.45)
            y_ancrage = y_surf - 0.45
            for mc, ms_c in _souche_cheminee_3d(
                x_ch, y_ancrage, z_ch, y_sommet_voulu - y_ancrage,
                mat_corps=cfg["cheminee"], mat_chapeau=cfg["trim"], pots=2, detail=detail,
            ).items():
                out[mc].extend(ms_c)

        # 4. Lucarnes architecturales vitrées sur les grands pans de toiture
        if LL >= 7.2 and DD >= 5.5 and b.etages >= 1:
            n_luc = min(1 if detail == "urbain" else 3, max(1, int((LL - 2.5) // 4.5)))
            z_luc = DD * 0.34
            y_luc = y + (DD / 2.0 - z_luc) * math.tan(pente)
            luc = _lucarne_3d(
                largeur=0.98, hauteur=1.25, prof=1.10,
                mat_corps=cfg["trim"] if richesse else cfg["rive"],
                mat_toit=b.toiture, mat_menuis=cfg["menuiserie"], detail=detail,
            )
            for j in range(n_luc):
                xl = (j - (n_luc - 1) / 2.0) * min(3.6, LL / (n_luc + 0.4))
                for sz in (-1.0, 1.0):
                    for ml, ms_l in luc.items():
                        for m_item in ms_l:
                            mm = m_item if sz > 0 else g.transformer(m_item, g.rotation_y(math.pi))
                            out[ml].append(g.translation(mm, dx=xl, dy=y_luc - 0.08, dz=sz * z_luc))

        if tourne:
            for role in list(out):
                out[role] = [_tourner_local(m) for m in out[role] if m is not None and len(m.faces)]

    monde: dict[str, list[trimesh.Trimesh]] = defaultdict(list)
    for role, ms in out.items():
        monde[role].extend(_repere(m, v.cx, v.cz, v.theta) for m in ms if m is not None and len(m.faces))
    return monde


def maillage_batiment(b: Batiment, graine: int = 0, *, detail: str = "riche") -> list[Partie]:
    """Parties d'un bâtiment : façades à embrasures 3D, modénatures architecturales, vitrines,
    couverture haute définition, toit-terrasse et matériau uni."""
    rng = np.random.default_rng(graine)
    base, _, teinte = b.facade.partition(":")
    uni = MATERIAU_UNI.get(base, "beton_cire")
    if teinte and voc.MATERIAUX[uni]["coloriable"]:
        uni = f"{uni}:{teinte}"
    roles = {"terrasse": "toit_terrasse", "toiture": b.toiture, "uni": uni}
    par_mat: dict[str, list[trimesh.Trimesh]] = defaultdict(list)
    for v in b.volumes:
        if not b.visitable:
            for mat, ms in _murs_volume(v, b, b.facade, detail=detail).items():
                par_mat[mat].extend(ms)
            for mat, ms in _modenature_volume(v, b, b.facade, detail=detail).items():
                par_mat[roles.get(mat, mat)].extend(ms)
        for role, ms in _toit_volume(v, b, rng, detail=detail).items():
            par_mat[roles.get(role, role)].extend(ms)
    return [Partie(g.fusionner(ms), mat, mat) for mat, ms in par_mat.items() if ms]


# ── Construction 3D ────────────────────────────────────────────────────────────────────────────────
def _cle_options(options: dict) -> tuple:
    return tuple(sorted((k, repr(v)) for k, v in options.items()))


def construire_ville(plan: PlanVille, *, fabrique: Fabrique = objet_provisoire,
                     budget_triangles: int = BUDGET_VILLE) -> Noeud:
    """Géométrie de la ville (nœuds en fusion, peu nombreux) : sol, voirie, eau, bâtiments par zone,
    végétation, mobilier, véhicules. Le budget de triangles est tenu en éclaircissant la végétation."""
    W, D = plan.taille
    rect = plan.rectangle
    enfants: list[Noeud] = []
    # Sol : prairie autour, îlots au niveau des trottoirs avec le sol de leur zone, quais.
    marge = 0.04 * max(W, D)
    sol = [Partie(dalle_plate(rect.buffer(marge, join_style=2).difference(rect.buffer(-0.5)), -0.02), "herbe", "abords"),
           Partie(dalle_plate(rect.difference(plan.eau) if plan.eau is not None else rect, -0.05), "terre", "fond")]
    par_sol: dict[str, list] = defaultdict(list)
    for i in plan.ilots:
        poly = i.polygone
        mat = GABARITS_ZONE[i.zone]["sol"]
        if i.zone == "parc" and plan.allees is not None:
            allee = plan.allees.intersection(poly)
            par_sol["gravier"].append(allee)
            poly = poly.difference(allee)
        par_sol[mat].append(poly)
    for mat, geoms in par_sol.items():
        sol.append(Partie(dalle(unary_union(geoms), HAUT_TROTTOIR, 0.4), mat, f"ilots_{mat}"))
    if plan.quais is not None and not plan.quais.is_empty:
        sol.append(Partie(dalle(plan.quais.difference(plan.emprise_rues), HAUT_TROTTOIR, 0.4), "paves", "quais"))
    # Délaissés (reliquats trop petits ou sans accès pour être des îlots) : pelouse au niveau des trottoirs.
    occupe = unary_union([plan.emprise_rues, *(i.polygone for i in plan.ilots),
                          *([plan.eau.buffer(0.6, join_style=2)] if plan.eau is not None else []),
                          *([plan.quais] if plan.quais is not None else [])])
    delaisses = [p for p in _polygones(rect.difference(occupe)) if p.area > 2.0]
    if delaisses:
        sol.append(Partie(dalle(unary_union(delaisses), HAUT_TROTTOIR, 0.4), "herbe", "delaisses"))
    enfants.append(Noeud("sol", parties=sol, fusion=True))
    # Voirie.
    voirie = [Partie(dalle_plate(plan.chaussee, 0.0), "asphalte", "chaussee"),
              Partie(dalle(plan.trottoirs, HAUT_TROTTOIR, 0.25), "trottoir", "trottoirs")]
    bordures = plan.trottoirs.intersection(plan.chaussee.buffer(0.25, join_style=2))
    voirie.append(Partie(dalle(bordures, HAUT_TROTTOIR + 0.012, 0.27), "pierre", "bordures"))
    if plan.marquages:
        voirie.append(Partie(dalle_plate(unary_union(plan.marquages).intersection(plan.chaussee), 0.012), "marquage", "lignes"))
    if plan.passages:
        voirie.append(Partie(dalle_plate(unary_union(plan.passages).intersection(plan.chaussee), 0.014), "marquage", "passages"))
    # Ponts : tablier en pierre sous la chaussée, garde-corps, piles.
    style_pierre = any(voc.materiau(f)["famille"] == "facade" and f.startswith("facade_pierre")
                       for f in voc.STYLES_ARCHI[plan.style]["facades"])
    garde_corps = "pierre" if style_pierre else "metal_noir"
    for p in plan.ponts:
        ligne, L = p["ligne"], p["largeur"]
        voirie.append(Partie(dalle(p["polygone"].intersection(rect), -0.03, 1.1), "pierre", "tablier"))   # sous la chaussée
        for cote in (-1.0, 1.0):
            bord = ligne.offset_curve(cote * (L / 2.0 - 0.15))
            if not bord.is_empty:
                voirie.append(Partie(dalle(bord.buffer(0.15, cap_style=2).intersection(rect), HAUT_TROTTOIR + 1.0, 1.0),
                                     garde_corps, "garde_corps"))
        if ligne.length > 18.0 and plan.eau is not None:
            n_piles = int(ligne.length // 16.0)
            for k in range(1, n_piles + 1):
                c, d = _point_cote(ligne, ligne.length * k / (n_piles + 1), 0.0)
                nrm = np.array([-d[1], d[0]])
                pile = Polygon([c - 1.0 * d - (L / 2.0) * nrm, c + 1.0 * d - (L / 2.0) * nrm,
                                c + 1.0 * d + (L / 2.0) * nrm, c - 1.0 * d + (L / 2.0) * nrm])
                voirie.append(Partie(dalle(pile, -1.1, -1.1 - FOND_RIVIERE), "pierre", "pile"))
    enfants.append(Noeud("voirie", parties=voirie, fusion=True))
    # Eau : surface, lit, murs de quai.
    if plan.eau is not None and not plan.eau.is_empty:
        eau = [Partie(dalle_plate(plan.eau, NIVEAU_RIVIERE), "eau", "riviere"),
               Partie(dalle_plate(plan.eau, FOND_RIVIERE), "terre", "lit")]
        murs = plan.eau.buffer(0.6, join_style=2).difference(plan.eau).intersection(rect).difference(plan.emprise_rues)
        eau.append(Partie(dalle(murs, HAUT_TROTTOIR + 0.02, HAUT_TROTTOIR + 0.02 - FOND_RIVIERE), "pierre", "murs_de_quai"))
        enfants.append(Noeud("eau", parties=eau, fusion=True))
    # Bâtiments, un nœud par zone (LOD adaptatif piloté par la charge architecturale vs budget_triangles).
    batiments_liste = plan.batiments()
    n_bati = len(batiments_liste)
    charge_bati = sum(
        max(1, b.etages) * sum(len(v.polygone.exterior.coords) for v in b.volumes)
        for _, _, b in batiments_liste
    )
    budget_bati = 0.45 * budget_triangles
    if n_bati <= 18 and charge_bati * 180 <= budget_bati:
        detail_bati = "riche"
    elif n_bati <= 45 and charge_bati * 90 <= budget_bati:
        detail_bati = "allege"
    else:
        detail_bati = "urbain"
    par_zone: dict[str, list[Partie]] = defaultdict(list)
    for k, (ilot, lot, b) in enumerate(batiments_liste):
        par_zone[ilot.zone].extend(maillage_batiment(b, graine=_graine(plan.graine, "toit", k), detail=detail_bati))
    for zone, parties in par_zone.items():
        enfants.append(Noeud(f"batiments_{zone}", parties=parties, fusion=True))
    tri_fixes = sum(len(p.maillage.faces) for n in enfants for p in n.parties)
    # Objets : variantes fabriquées une fois et réutilisées.
    cache: dict[tuple, Objet] = {}

    def objet(pl: Placement) -> Objet:
        opts = {k: v for k, v in pl.options.items() if k != "couleur"}
        cle = (pl.categorie, _cle_options(opts))
        if cle not in cache:
            cache[cle] = fabrique(pl.categorie, _graine(plan.graine, "objet", *cle), opts)
        return cache[cle]

    groupes = {"vegetation": [], "mobilier": [], "vehicules": []}
    for pl in plan.mobilier:
        groupe = voc.categorie(pl.categorie)["groupe"]
        nom = "vegetation" if groupe in ("vegetal", "mineral") else ("vehicules" if groupe == "vehicule" else "mobilier")
        groupes[nom].append(Instance(objet(pl), Pose(pl.x, pl.z, pl.lacet, pl.y), meta={"categorie": pl.categorie}))
    tri_objets = {k: sum(triangles_objet(i.objet) for i in v) for k, v in groupes.items()}
    eclaircissement = 1.0
    disponible = budget_triangles - tri_fixes - tri_objets["mobilier"] - tri_objets["vehicules"]
    if tri_objets["vegetation"] > max(0, disponible):
        # Éclaircissement uniforme EXACT : ordre aléatoire, on garde tant que le budget le permet.
        rng = np.random.default_rng(_graine(plan.graine, "eclaircir"))
        gardees, cumul = [], 0
        for k in rng.permutation(len(groupes["vegetation"])):
            inst = groupes["vegetation"][int(k)]
            t = triangles_objet(inst.objet)
            if cumul + t <= disponible:
                gardees.append(int(k))
                cumul += t
        groupes["vegetation"] = [groupes["vegetation"][k] for k in sorted(gardees)]
        eclaircissement = cumul / max(tri_objets["vegetation"], 1)
    for nom, instances in groupes.items():
        if instances:
            enfants.append(Noeud(nom, instances=instances, fusion=True))
    racine = Noeud("ville", enfants=enfants, extras={
        "taille": list(plan.taille), "trame": plan.trame, "style": plan.style, "graine": plan.graine,
        "parts_demandees": plan.parts_demandees, "parts_mesurees": plan.parts_mesurees,
        "batiments": len(plan.batiments()), "objets_fabriques": len(cache), "eclaircissement_vegetation":
            round(eclaircissement, 4), "triangles_fixes": int(tri_fixes)})
    return racine


# ── Démonstration et mire de façade ────────────────────────────────────────────────────────────────
SORTIE_DEMO = "/home/juan/AuroraIA/application/output/3d/essais/monde/ville_paysage"


class mire_facades:
    """Contrôle visuel des UV de façade : pendant le bloc, les matériaux de famille « facade » reçoivent une
    mire (une fenêtre sombre centrée par carreau = une travée × un étage). Outil de vérification seulement :
    les vraies textures viennent de `monde.materiaux`."""

    def __enter__(self):
        from PIL import Image, ImageDraw

        from monde import materiaux
        self._m = materiaux
        self._orig = materiaux.textures

        def textures(cle: str, resolution: int = 512):
            spec = voc.materiau(cle)
            if spec["famille"] != "facade":
                return self._orig(cle, resolution)
            r = 64
            fond = tuple(int(spec["couleur"][i:i + 2], 16) for i in (1, 3, 5))
            img = Image.new("RGB", (r, r), fond)
            d = ImageDraw.Draw(img)
            if spec["cle"] == "vitrine":
                d.rectangle([4, 10, r - 5, r - 6], fill=(40, 52, 60))
            elif spec["cle"] == "mur_rideau":
                d.rectangle([2, 4, r - 3, r - 3], fill=(60, 90, 115))
            else:
                d.rectangle([int(0.3 * r), int(0.2 * r), int(0.7 * r), int(0.72 * r)], fill=(38, 44, 52))
            return {"couleur": img}

        materiaux.textures = textures
        materiaux.materiau_trimesh.cache_clear()
        return self

    def __exit__(self, *exc):
        self._m.textures = self._orig
        self._m.materiau_trimesh.cache_clear()
        return False


def triangles_noeud(noeud: Noeud) -> int:
    total = 0
    for n in noeud.parcourir():
        total += sum(len(p.maillage.faces) for p in n.parties)
        total += sum(triangles_objet(i.objet) for i in n.instances)
    return total


def demo(nom: str, *, taille, trame, zones, style, riviere=False, graine=0, etages=None, mire=True, hdri="city",
         vues=("plan", "aerienne_sud_est", "aerienne_nord_ouest", "rasante")) -> dict[str, Any]:
    import time
    from pathlib import Path

    from monde import export_gltf, rendu
    from monde.ir import Scene

    t0 = time.monotonic()
    plan = concevoir_ville(taille=taille, trame=trame, zones=zones, style=style, riviere=riviere, graine=graine,
                           etages=etages)
    t1 = time.monotonic()
    racine = construire_ville(plan)
    t2 = time.monotonic()
    dossier = Path(SORTIE_DEMO) / nom
    glb = dossier / "ville.glb"
    if mire:
        with mire_facades():
            rapport = export_gltf.exporter(Scene(racine, extras={"programme": racine.extras}), glb)
    else:
        rapport = export_gltf.exporter(Scene(racine, extras={"programme": racine.extras}), glb)
    t3 = time.monotonic()
    rendus = rendu.rendre_vues(glb, dossier, vues=vues, resolution=(1100, 850), hdri=hdri)
    return {"conception_s": round(t1 - t0, 2), "construction_s": round(t2 - t1, 2), "export_s": round(t3 - t2, 2),
            "triangles": rapport["triangles"], "noeuds": rapport["noeuds"], "maillages": rapport["maillages"],
            "batiments": len(plan.batiments()), "parts_demandees": plan.parts_demandees,
            "parts_mesurees": plan.parts_mesurees, "planche": rendus.get("planche"),
            "blanc_pur_max": rendus.get("blanc_pur_max"), "extras": racine.extras, "ponts": len(plan.ponts)}


DEMOS = {
    "moderne_grille_400": dict(taille=(400.0, 400.0), trame="grille", style="moderne",
                               zones=[ZoneDemandee("centre", 0.25), ZoneDemandee("residentiel", 0.35),
                                      ZoneDemandee("parc", 0.15), ZoneDemandee("affaires", 0.25)]),
    "haussmannien_radiale_300": dict(taille=(300.0, 300.0), trame="radiale", style="haussmannien", riviere=True,
                                     zones=[ZoneDemandee("residentiel", 0.6), ZoneDemandee("centre", 0.3),
                                            ZoneDemandee("place", 0.1)]),
    "traditionnel_organique_300": dict(taille=(300.0, 300.0), trame="organique", style="traditionnel",
                                       zones=[ZoneDemandee("pavillonnaire", 0.88), ZoneDemandee("place", 0.12)]),
}


if __name__ == "__main__":
    import argparse
    import json

    p = argparse.ArgumentParser(description="Ville procédurale de contrôle (rendus f3d)")
    p.add_argument("demo", choices=sorted(DEMOS))
    p.add_argument("--graine", type=int, default=0)
    p.add_argument("--sans-mire", action="store_true")
    a = p.parse_args()
    res = demo(f"{a.demo}_{a.graine}", graine=a.graine, mire=not a.sans_mire, **DEMOS[a.demo])
    print(json.dumps(res, ensure_ascii=False, default=str, indent=1))
