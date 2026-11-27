"""Construction de style d'un maillage : facettes planes, blocs sur une grille, couleur unie, matière.

Un style qui change la FORME (« low-poly », « en cubes ») se lit dans la géométrie, pas dans l'image : un
maillage lisse et dense peint de facettes n'a pas de facettes. Le module mesure ce que le fichier construit
réellement ; il ne connaît ni la demande ni le traitement qui l'a produit, et il ne juge pas. Un modèle lisse et
texturé se mesure aussi, avec des valeurs qui le disent.

Mesures, toutes sans dimension, pondérées par l'AIRE (jamais par le nombre de sommets ou d'arêtes), et
indépendantes du découpage en triangles, de l'indexation et de l'unité. Les longueurs sont rapportées à la
DIAGONALE de l'objet, prise comme la plus grande distance entre deux de ses points : c'est la diagonale de sa
boîte quand il a la forme d'une boîte alignée, et, contrairement à la diagonale de la boîte alignée sur les
axes, elle ne change pas quand on le tourne.

- **facettes** : la surface soudée est découpée en facettes, ensembles connexes de triangles dont la normale
  reste à moins de `TOLERANCE_ANGULAIRE_DEG` de celle du triangle qui a fondé la facette. Comparer au fondateur,
  et non au voisin, empêche une surface lisse de se chaîner en une seule facette : un pli minuscule répété fait
  tourner la normale sans limite, l'écart au fondateur non. Sur une surface courbe de rayon ρ, une facette est
  ainsi une calotte de taille √π·ρ·tolérance ; sur une facette réellement plane, c'est le polygone entier, quel
  que soit le nombre de triangles qui le découpent. Les fondateurs sont pris par aire décroissante puis par
  position : l'ordre ne dépend ni de l'indexation ni de l'ordre des faces.
  Taille d'une facette : √(aire) / diagonale ; médiane par facette et médiane pondérée par l'aire (la moitié de
  la surface est portée par des facettes au moins aussi grandes). Part de l'aire portée par des facettes plus
  grandes que `GRANDE_FACETTE` de la diagonale. Angles entre facettes voisines (angle entre les normales des
  deux triangles de part et d'autre de chaque arête de frontière), pondérés par la LONGUEUR d'arête : quantiles,
  histogramme, part des arêtes vives (au-delà de `ARETE_VIVE_DEG`) et longueur de frontière rapportée à √aire.
- **ombrage** : les normales du fichier sont-elles celles des faces, ou lissées ? En chaque coin de triangle, la
  normale du fichier est comparée à la normale de la face et à la normale moyenne des faces qui entourent le
  sommet. Là où ces deux références sont confondues (à la tolérance près : surface localement plane, ou maillage
  si fin que l'ombrage lissé et l'ombrage par face se voient pareils), le coin est « indiscernable ». Sans
  attribut NORMAL, glTF impose les normales de face : c'est un ombrage par face.
- **blocs** : part de l'aire dont la normale est alignée sur un axe du fichier ; régularité de la grille — les
  coordonnées des sommets tombent-elles sur un pas commun, lequel, avec quel résidu (en fraction du pas, pondéré
  par l'aire attachée à chaque sommet) ; nombre de cellules le long de la plus grande dimension. Un modèle
  tourné n'est plus aligné : l'alignement est une propriété du repère, et c'est voulu.
- **couleur** : albédo (couleur de base × texture sRGB ramenée en lumière linéaire × couleur de sommet), lu en
  des points répartis selon l'aire ; écart-type CIELAB à l'intérieur de chaque facette ; part de l'aire portée
  par des facettes unies (écart-type sous `UNIE_DELTA_E`), et par des facettes à la fois GRANDES et unies (une
  facette d'un ou deux triangles d'un maillage dense est presque toujours unie) ; nombre de couleurs distinctes (sRGB 8 bits), et
  nombre de couleurs qui suffisent à couvrir `PART_DES_COULEURS` de l'aire ; présence d'une texture de couleur
  ou de couleurs de sommets.
- **matière** : primitives, matériaux, cartes présentes, facteurs de rugosité et de métal, extensions ; une seule
  matière sans aucune texture se lit `uniforme`.

Une donnée absente ou illisible rend `mesurable: false` avec son motif ; chaque section qui peut manquer seule
porte son propre `mesurable`.

    python -m juge_3d.style FICHIER [FICHIER...]
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d import maillage as lecture

SCHEMA = "aurora.juge-3d.style.v1"

# Définitions géométriques (pas des seuils de qualité) : elles nomment une forme, elles ne la condamnent pas.
# Sous une lumière rasante, deux faces dont les normales font un angle θ s'éclairent de 2·sin(θ/2) d'écart : à
# 2°, 3,5 %, au seuil de contraste de l'œil — elles se lisent comme un seul plan. Les triangles d'un même
# polygone plan écrit en float32 diffèrent de moins de 0,01°. Le renard de référence (576 triangles, étalonnage
# du 21/11/2026) n'offre pas d'écart naturel : 126 arêtes y sont planes à 0,01° près, puis les plis se
# répartissent continûment de 0,1° à 180° ; d'où un seuil physique plutôt qu'étalonné.
TOLERANCE_ANGULAIRE_DEG = 2.0
# Une surface lisse de rayon de courbure ρ ≤ diagonale/2 (tout objet fermé, sauf ses parties planes) donne des
# calottes de taille √π·ρ·tolérance ≤ 0,031 de la diagonale à 2° : au-delà de 5 %, une facette est plane pour
# de vrai, et elle couvre une cinquantaine de pixels d'une vue d'ensemble de mille.
GRANDE_FACETTE = 0.05
# Sous une lumière rasante, deux facettes dont les normales font un angle θ s'éclairent de 2·sin(θ/2) d'écart :
# à 30°, la moitié de l'éclairement. C'est le pli que l'œil lit comme une arête sous tout éclairage.
ARETE_VIVE_DEG = 30.0
ANGLES_HISTOGRAMME_DEG = (0.0, 5.0, 10.0, 20.0, 30.0, 45.0, 60.0, 90.0, 180.0)
# Les coordonnées écrites en float32 puis transformées par un nœud gardent six chiffres : deux valeurs plus
# proches qu'un cent-millième de la diagonale sont la même ligne de grille.
CONFUSION_RELATIVE = 1e-5
RESIDU_SUR_GRILLE = 0.05            # un sommet à moins de 5 % du pas d'une ligne de grille est sur la grille
# ΔE*ab de 2,3 : le plus petit écart de couleur perceptible (Sharma 2003). Une facette dont l'albédo varie
# moins que cela est vue d'une seule couleur.
UNIE_DELTA_E = 2.3
PART_DES_COULEURS = 0.95
POINTS_DE_COULEUR = 400_000         # points répartis selon l'aire pour lire l'albédo
POINTS_PAR_FACETTE = 4              # une facette moins couverte est lue en plus au centre et près de ses coins
PART_QUI_NOMME = 0.95               # l'ombrage est « par face » (ou « lissé ») quand il l'est sur 95 % de l'aire

_NOMBRE_PLASTIQUE = 1.32471795724474602596


# --------------------------------------------------------------------------------------------- lecture


@dataclass
class Surface:
    """Triangles en repère monde et attributs par sommet tels que le fichier les donne (NaN là où ils manquent).

    `piece` : rang de la primitive de chaque face ; `materiau` : indice du matériau (-1 : matériau par défaut) ;
    `uv` : jeux de coordonnées de texture par numéro ; `couleurs` : COLOR_0 linéaire RGBA."""

    sommets: np.ndarray
    faces: np.ndarray
    piece: np.ndarray
    materiau: np.ndarray
    normales: np.ndarray
    couleurs: np.ndarray
    uv: dict[int, np.ndarray]
    gltf: dict | None = None
    binaire: bytes | None = None
    dossier: Path | None = None
    limites: list[str] = field(default_factory=list)

    @property
    def triangles(self) -> np.ndarray:
        return self.sommets[self.faces]


def _vide(limites: list[str]) -> Surface:
    return Surface(np.zeros((0, 3)), np.zeros((0, 3), np.int64), np.zeros(0, np.int64), np.zeros(0, np.int64),
                   np.zeros((0, 3)), np.zeros((0, 4)), {}, limites=limites)


def lire_surface(chemin: str | Path) -> Surface:
    """Lit un GLB en repère monde avec ses normales, couleurs de sommets, UV et matériaux par face.

    Une primitive dont un accesseur déborde, dont un indice désigne un sommet inexistant ou dont une position
    n'est pas finie est écartée et nommée dans `limites`. Un autre format passe par `juge_3d.maillage`, sans
    attributs. Peut lever une exception sur un fichier corrompu : `mesurer` la rattrape."""
    from juge_3d.texture import COMPRESSIONS, _motif_accesseur
    from monde import glb_lecture

    chemin = Path(chemin)
    if chemin.suffix.lower() != ".glb":
        m = lecture.lire(chemin)
        garde = np.isfinite(m.sommets[m.faces]).all(axis=(1, 2)) if len(m.faces) else np.zeros(0, bool)
        n = len(m.sommets)
        return Surface(m.sommets, m.faces[garde], m.piece[garde], np.full(int(garde.sum()), -1, np.int64),
                       np.full((n, 3), np.nan), np.full((n, 4), np.nan), {},
                       limites=list(m.limites) + ["format sans matériaux : seules la géométrie et l'ombrage par face "
                                                  "sont lus"])
    gltf, binaire = glb_lecture.lire(chemin)
    limites: list[str] = []
    for nom in COMPRESSIONS:
        if nom in gltf.get("extensionsUsed", []):
            limites.append("géométrie compressée (%s) : ses primitives ne sont pas lues" % nom)
    prims = glb_lecture.primitives(gltf)
    jeux = sorted({int(c.split("_")[1]) for p in prims for c in p["attributs"] if c.startswith("TEXCOORD_")})
    sommets, faces, pieces, materiaux, normales, couleurs, decalage = [], [], [], [], [], [], 0
    uv: dict[int, list[np.ndarray]] = {k: [] for k in jeux}
    for rang, prim in enumerate(prims):
        brut = gltf["meshes"][prim["maillage"]]["primitives"][prim["primitive"]]
        attributs = prim["attributs"]
        if "POSITION" not in attributs:
            continue
        if int(brut.get("mode", 4)) != 4:
            limites.append("primitive %d ignorée : mode de tracé %s (seuls les triangles sont lus)"
                           % (rang, brut.get("mode")))
            continue
        motif = _motif_accesseur(gltf, binaire, attributs["POSITION"])
        if motif is None and "indices" in brut:
            motif = _motif_accesseur(gltf, binaire, brut["indices"])
        if motif is not None:
            limites.append("primitive %d ignorée : %s" % (rang, motif))
            continue
        p = glb_lecture.positions_monde(gltf, binaire, prim)
        f = (glb_lecture.accesseur(gltf, binaire, brut["indices"]).astype(np.int64).reshape(-1)
             if "indices" in brut else np.arange(len(p), dtype=np.int64))
        f = f[: len(f) - len(f) % 3].reshape(-1, 3)
        if len(f) and (int(f.max()) >= len(p) or int(f.min()) < 0):
            limites.append("primitive %d ignorée : un indice désigne un sommet inexistant" % rang)
            continue
        if not np.isfinite(p[f]).all():
            limites.append("primitive %d ignorée : des positions de ses triangles ne sont pas finies" % rang)
            continue
        m3 = prim["matrice"][:3, :3]
        if np.linalg.det(m3) < 0:
            f = f[:, ::-1]

        def attribut(cle: str, largeur: int) -> np.ndarray:
            if cle in attributs:
                motif_attribut = _motif_accesseur(gltf, binaire, attributs[cle])
                if motif_attribut is None:
                    valeurs = glb_lecture.accesseur(gltf, binaire, attributs[cle])
                    if np.isfinite(valeurs).all():
                        return valeurs
                    motif_attribut = "valeurs non finies"
                limites.append("primitive %d : %s illisible (%s)" % (rang, cle, motif_attribut))
            return np.full((len(p), largeur), np.nan)

        n = attribut("NORMAL", 3)[:, :3]
        if np.isfinite(n).all():
            # Une normale se transforme par l'inverse transposée : une échelle non uniforme du nœud la redresse.
            n = n @ np.linalg.inv(m3) if abs(np.linalg.det(m3)) > 1e-300 else n
            n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
        c = attribut("COLOR_0", 4)
        if c.shape[1] == 3:
            c = np.concatenate([c, np.ones((len(c), 1))], axis=1)
        for k in jeux:
            uv[k].append(attribut("TEXCOORD_%d" % k, 2)[:, :2])
        sommets.append(p)
        faces.append(f + decalage)
        pieces.append(np.full(len(f), rang, np.int64))
        materiaux.append(np.full(len(f), -1 if prim["materiau"] is None else int(prim["materiau"]), np.int64))
        normales.append(n)
        couleurs.append(c[:, :4])
        decalage += len(p)
    if not sommets:
        return _vide(limites + ["aucun triangle lisible dans le fichier"])
    return Surface(np.concatenate(sommets), np.concatenate(faces), np.concatenate(pieces),
                   np.concatenate(materiaux), np.concatenate(normales), np.concatenate(couleurs),
                   {k: np.concatenate(v) for k, v in uv.items()}, gltf, binaire, chemin.parent, limites)


# --------------------------------------------------------------------------------------------- outils


def tirer(aire: np.ndarray, nombre: int) -> tuple[np.ndarray, np.ndarray]:
    """`nombre` points répartis sur les faces en proportion de leur aire. Rend (face, barycentriques (N, 3)).

    Les points sont posés à intervalles égaux le long de l'aire cumulée, puis placés dans leur face par une
    suite à faible discordance : déterministe, sans tirage, et indépendant du nombre de faces (une face deux fois
    plus grande reçoit deux fois plus de points, une face minuscule peut n'en recevoir aucun)."""
    cumul = np.cumsum(aire, dtype=np.float64)
    total = float(cumul[-1]) if len(cumul) else 0.0
    if total <= 0 or nombre <= 0:
        return np.zeros(0, np.int64), np.zeros((0, 3))
    face = np.minimum(np.searchsorted(cumul, (np.arange(nombre) + 0.5) / nombre * total, side="right"),
                      len(aire) - 1)
    premier = np.searchsorted(face, face, side="left")
    rang = np.arange(nombre) - premier
    r1 = (0.5 + (rang + 1) / _NOMBRE_PLASTIQUE) % 1.0
    r2 = (0.5 + (rang + 1) / _NOMBRE_PLASTIQUE ** 2) % 1.0
    racine = np.sqrt(r1)
    return face, np.column_stack([1.0 - racine, racine * (1.0 - r2), racine * r2])


def _srgb_vers_lineaire(c: np.ndarray) -> np.ndarray:
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def lineaire_vers_lab(rgb: np.ndarray) -> np.ndarray:
    """CIELAB (D65) d'une couleur en lumière linéaire."""
    from juge_3d.texture import _BLANC_D65, _SRGB_VERS_XYZ

    xyz = np.clip(rgb, 0.0, None) @ (_SRGB_VERS_XYZ / _BLANC_D65[:, None]).T
    f = np.where(xyz > (6 / 29) ** 3, np.cbrt(xyz), xyz / (3 * (6 / 29) ** 2) + 4 / 29)
    return np.column_stack([116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])])


def lineaire_vers_srgb8(rgb: np.ndarray) -> np.ndarray:
    c = np.clip(rgb, 0.0, 1.0)
    s = np.where(c <= 0.0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - 0.055)
    return np.rint(s * 255).astype(np.uint8)


class Lecteur:
    """Lit la couleur de base et la matière d'une surface en des points (face, barycentriques).

    Chaque image est décodée une seule fois (`juge_3d.texture._Images`), jamais recopiée par face."""

    def __init__(self, surface: Surface):
        from juge_3d.texture import _Images

        self.s = surface
        self.gltf = surface.gltf or {}
        self.images = _Images(self.gltf, surface.binaire or b"", surface.dossier) if surface.gltf else None
        self.limites: list[str] = []

    def _materiau(self, indice: int) -> dict:
        return _materiau_gltf(self.gltf, indice)

    def _texture(self, info: dict | None, face: np.ndarray, bary: np.ndarray) -> np.ndarray | None:
        """Texels RGBA (0..1, encodés comme dans l'image) lus aux points ; None si la carte est illisible."""
        from juge_3d.texture import _texel, _transformation

        if info is None or self.images is None:
            return None
        try:
            texture = int(info["index"])
            image = self.images.source(texture)
        except (KeyError, IndexError, TypeError, ValueError):
            image = None
        if image is None:
            self.limites.append("texture %s sans image lisible" % info.get("index"))
            return None
        texels, _, motif = self.images.rgba(image)
        if texels is None:
            self.limites.append(motif)
            return None
        jeu = self.s.uv.get(int(info.get("texCoord", 0)))
        if jeu is None:
            self.limites.append("TEXCOORD_%d absent : texture %d non lue" % (int(info.get("texCoord", 0)), texture))
            return None
        coins = jeu[self.s.faces[face]]                                     # (N, 3, 2)
        uv = np.einsum("nk,nkd->nd", bary, coins)
        t = _transformation(info)
        uv = uv @ t[:2, :2].T + t[:2, 2]
        sortie = np.full((len(face), 4), np.nan)
        lisible = np.isfinite(uv).all(axis=1)
        if not lisible.all():
            self.limites.append("%d points sans coordonnées de texture lisibles" % int((~lisible).sum()))
        h, w = texels.shape[:2]
        x, y = _texel(uv[lisible], w, h, np.asarray(self.images.enroulement(texture)))
        sortie[lisible] = texels[y, x].astype(np.float64) / 255.0
        return sortie

    def albedo(self, face: np.ndarray, bary: np.ndarray) -> np.ndarray:
        """Couleur de base linéaire RGBA aux points (facteur × texture × couleur de sommet ; NaN si illisible)."""
        sortie = np.ones((len(face), 4))
        materiaux = self.s.materiau[face]
        for m in np.unique(materiaux):
            ici = np.flatnonzero(materiaux == m)
            pbr = self._materiau(int(m)).get("pbrMetallicRoughness", {})
            sortie[ici] *= np.asarray(pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0]), dtype=np.float64)
            if pbr.get("baseColorTexture") is not None:
                t = self._texture(pbr["baseColorTexture"], face[ici], bary[ici])
                if t is None:
                    sortie[ici] = np.nan
                else:
                    t[:, :3] = _srgb_vers_lineaire(t[:, :3])
                    sortie[ici] *= t
        couleur = np.einsum("nk,nkd->nd", bary, self.s.couleurs[self.s.faces[face]])
        connue = np.isfinite(couleur).all(axis=1)
        sortie[connue] *= couleur[connue]
        return sortie

    def matiere(self, face: np.ndarray, bary: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(rugosité, métal) aux points : facteurs × carte métal-rugosité (canal vert, canal bleu)."""
        rugosite, metal = np.ones(len(face)), np.ones(len(face))
        materiaux = self.s.materiau[face]
        for m in np.unique(materiaux):
            ici = np.flatnonzero(materiaux == m)
            pbr = self._materiau(int(m)).get("pbrMetallicRoughness", {})
            rugosite[ici] = float(pbr.get("roughnessFactor", 1.0))
            metal[ici] = float(pbr.get("metallicFactor", 1.0))
            if pbr.get("metallicRoughnessTexture") is not None:
                t = self._texture(pbr["metallicRoughnessTexture"], face[ici], bary[ici])
                if t is not None:
                    rugosite[ici] *= t[:, 1]
                    metal[ici] *= t[:, 2]
        return rugosite, metal


DIAMETRE_SOMMETS_EXACTS = 20_000    # sommets de l'enveloppe convexe comparés deux à deux (au-delà : par itérations)


def diagonale_objet(sommets: np.ndarray) -> tuple[float, str | None]:
    """Plus grande distance entre deux points (diamètre), lue sur l'enveloppe convexe. Rend (valeur, limite)."""
    from scipy.spatial import ConvexHull

    p = np.unique(np.asarray(sommets, dtype=np.float64), axis=0)
    if len(p) < 2:
        return 0.0, None
    try:
        p = p[ConvexHull(p).vertices]
    except Exception:  # noqa: BLE001 - enveloppe plate ou dégénérée : les sommets eux-mêmes sont comparés
        try:
            p = p[ConvexHull(p, qhull_options="QJ").vertices]
        except Exception:  # noqa: BLE001
            pass
    if len(p) <= DIAMETRE_SOMMETS_EXACTS:
        meilleur = 0.0
        for debut in range(0, len(p), 2048):
            bloc = p[debut:debut + 2048]
            d2 = (bloc ** 2).sum(1)[:, None] + (p ** 2).sum(1)[None, :] - 2.0 * bloc @ p.T
            meilleur = max(meilleur, float(d2.max()))
        return float(np.sqrt(max(meilleur, 0.0))), None
    # Point le plus éloigné du point le plus éloigné, répété : la corde ne fait que s'allonger et s'arrête sur
    # une paire où chacun est le plus loin de l'autre (le diamètre dans tous les cas usuels).
    a = p[np.argmax(((p - p.mean(axis=0)) ** 2).sum(1))]
    longueur = 0.0
    for _ in range(16):
        d = ((p - a) ** 2).sum(1)
        b = p[np.argmax(d)]
        if float(d.max()) <= longueur:
            break
        longueur, a = float(d.max()), b
    return float(np.sqrt(longueur)), ("diagonale lue par itérations sur %d sommets d'enveloppe (borne inférieure)"
                                      % len(p))


def _materiau_gltf(gltf: dict | None, indice: int) -> dict:
    """Le matériau d'indice donné, ou le matériau par défaut de glTF (indice -1 ou absent du fichier)."""
    materiaux = (gltf or {}).get("materials", [])
    return materiaux[indice] if 0 <= indice < len(materiaux) else {}


def _quantiles(valeurs: np.ndarray, poids: np.ndarray, qs: tuple[float, ...]) -> list[float | None]:
    from juge_3d.texture import _quantiles as q

    return q(np.asarray(valeurs, dtype=np.float64), np.asarray(poids, dtype=np.float64), qs)


def _r(v: float | None, n: int = 6) -> float | None:
    return None if v is None or not np.isfinite(v) else round(float(v), n)


def _angle_deg(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.degrees(np.arccos(np.clip((a * b).sum(axis=-1), -1.0, 1.0)))


# --------------------------------------------------------------------------------------------- facettes


def voisinage(faces: np.ndarray, sommets: np.ndarray) -> dict[str, np.ndarray]:
    """Arêtes d'un maillage SOUDÉ : les paires de faces de chaque arête partagée par exactement deux faces."""
    demi = faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    demi = np.sort(demi, axis=1)
    cle = demi[:, 0] * (len(sommets) + 1) + demi[:, 1]
    ordre = np.argsort(cle, kind="stable")
    triee = cle[ordre]
    debut = np.ones(len(triee), dtype=bool)
    debut[1:] = triee[1:] != triee[:-1]
    groupe = np.cumsum(debut) - 1
    compte = np.bincount(groupe)
    i = np.flatnonzero(debut & (compte[groupe] == 2))
    h1, h2 = ordre[i], ordre[i + 1]
    voisins = np.full((len(faces), 3), -1, dtype=np.int64)
    voisins[h1 // 3, h1 % 3] = h2 // 3
    voisins[h2 // 3, h2 % 3] = h1 // 3
    extremites = demi[h1]
    return {"voisins": voisins, "f1": h1 // 3, "f2": h2 // 3,
            "longueur": np.linalg.norm(sommets[extremites[:, 0]] - sommets[extremites[:, 1]], axis=1),
            "bords": int((compte == 1).sum()), "multiples": int((compte > 2).sum())}


def segmenter(normale: np.ndarray, aire: np.ndarray, centre: np.ndarray, voisins: np.ndarray,
              tolerance_deg: float = TOLERANCE_ANGULAIRE_DEG) -> np.ndarray:
    """Étiquette de facette de chaque face (voir la docstring du module)."""
    n = len(normale)
    ordre = np.lexsort((centre[:, 2], centre[:, 1], centre[:, 0], -aire)).tolist()
    seuil = float(np.cos(np.radians(tolerance_deg)))
    nx, ny, nz = (normale[:, k].tolist() for k in range(3))
    vois = voisins.tolist()
    etiquette = [-1] * n
    k = 0
    for germe in ordre:
        if etiquette[germe] >= 0:
            continue
        gx, gy, gz = nx[germe], ny[germe], nz[germe]
        etiquette[germe] = k
        pile = [germe]
        while pile:
            f = pile.pop()
            for g in vois[f]:
                if g >= 0 and etiquette[g] < 0 and nx[g] * gx + ny[g] * gy + nz[g] * gz >= seuil:
                    etiquette[g] = k
                    pile.append(g)
        k += 1
    return np.asarray(etiquette, dtype=np.int64)


def _facettes(etiquette: np.ndarray, aire: np.ndarray, normale: np.ndarray, aretes: dict[str, np.ndarray],
              diagonale: float) -> dict[str, Any]:
    nombre = int(etiquette.max()) + 1
    aire_facette = np.bincount(etiquette, weights=aire, minlength=nombre)
    total = float(aire.sum())
    taille = np.sqrt(aire_facette) / diagonale
    frontiere = etiquette[aretes["f1"]] != etiquette[aretes["f2"]]
    angle = _angle_deg(normale[aretes["f1"][frontiere]], normale[aretes["f2"][frontiere]])
    longueur = aretes["longueur"][frontiere]
    rapport: dict[str, Any] = {
        "nombre": nombre,
        "taille_mediane": _r(float(np.median(taille))),
        "taille_mediane_ponderee_aire": _r(_quantiles(taille, aire_facette, (0.5,))[0]),
        "part_aire_grandes": _r(float(aire_facette[taille >= GRANDE_FACETTE].sum()) / total),
        "part_aire_plus_grande": _r(float(aire_facette.max()) / total),
    }
    if len(angle) == 0 or longueur.sum() <= 0:
        rapport["angles"] = {"mesurable": False, "motif": "aucune arête entre deux facettes voisines"}
        return rapport
    histogramme, _ = np.histogram(angle, bins=ANGLES_HISTOGRAMME_DEG, weights=longueur)
    q10, q50, q90 = _quantiles(angle, longueur, (0.1, 0.5, 0.9))
    rapport["angles"] = {
        "mesurable": True,
        "longueur_de_frontiere_sur_racine_aire": _r(float(longueur.sum()) / np.sqrt(total)),
        "angle_p10_deg": _r(q10, 3), "angle_median_deg": _r(q50, 3), "angle_p90_deg": _r(q90, 3),
        "part_aretes_vives": _r(float(longueur[angle >= ARETE_VIVE_DEG].sum()) / float(longueur.sum())),
        "histogramme_longueur": {"%g-%g" % (a, b): _r(float(h) / float(longueur.sum()))
                                 for a, b, h in zip(ANGLES_HISTOGRAMME_DEG[:-1], ANGLES_HISTOGRAMME_DEG[1:],
                                                    histogramme)}}
    return rapport


def _ombrage(surface: Surface, soude: lecture.Maillage, normale: np.ndarray, aire: np.ndarray,
             tolerance_deg: float) -> dict[str, Any]:
    origine = soude.origine if soude.origine is not None else np.arange(len(soude.faces))
    coins = surface.normales[surface.faces[origine]]                          # (F, 3, 3)
    avec = np.isfinite(coins).all(axis=(1, 2))
    total = float(aire.sum())
    rapport: dict[str, Any] = {"part_aire_sans_normales": _r(float(aire[~avec].sum()) / total)}
    if not avec.any():
        rapport.update({"mesurable": True, "normales": "absentes", "ombrage": "par face", "part_aire_de_face": 1.0,
                        "motif": "aucun attribut NORMAL : glTF impose alors les normales de face"})
        return rapport
    # Les coins sans normale sont ombrés par face (règle glTF) : ils comptent comme tels.
    coins = np.where(avec[:, None, None], coins, normale[:, None, :])
    moyenne = np.zeros((len(soude.sommets), 3))
    np.add.at(moyenne, soude.faces.reshape(-1), np.repeat(normale * aire[:, None], 3, axis=0))
    moyenne /= np.maximum(np.linalg.norm(moyenne, axis=1, keepdims=True), 1e-300)
    autour = moyenne[soude.faces]                                             # (F, 3, 3)
    d_face = _angle_deg(coins, normale[:, None, :])
    d_moyenne = _angle_deg(coins, autour)
    discernable = _angle_deg(normale[:, None, :], autour) >= tolerance_deg
    de_face = discernable & (d_face < d_moyenne)
    poids = np.repeat(aire[:, None] / 3.0, 3, axis=1)
    part_discernable = float(poids[discernable].sum()) / total
    part_de_face = float(poids[de_face].sum()) / total
    inversee = float(poids[(coins * normale[:, None, :]).sum(axis=-1) < 0].sum()) / total
    if part_discernable <= 0:
        ombrage = "indiscernable"
    elif part_de_face >= PART_QUI_NOMME * part_discernable:
        ombrage = "par face"
    elif part_de_face <= (1.0 - PART_QUI_NOMME) * part_discernable:
        ombrage = "lissé"
    else:
        ombrage = "mixte"
    rapport.update({
        "mesurable": True, "normales": "présentes" if avec.all() else "partielles", "ombrage": ombrage,
        "part_aire_discernable": _r(part_discernable),
        "part_aire_de_face": _r(part_de_face),
        "part_aire_lissee": _r(part_discernable - part_de_face),
        "part_aire_inversee": _r(inversee),
        "ecart_median_a_la_face_deg": _r(_quantiles(d_face.reshape(-1), poids.reshape(-1), (0.5,))[0], 3),
        "definition": ("coin « discernable » : la normale de face et la normale moyenne autour du sommet "
                       "s'écartent d'au moins %.1f° ; « par face » ou « lissé » sur %.0f %% de l'aire discernable"
                       % (tolerance_deg, 100 * PART_QUI_NOMME))})
    return rapport


# --------------------------------------------------------------------------------------------- blocs


def _pas(valeurs: np.ndarray, poids: np.ndarray, confusion: float) -> dict[str, Any] | None:
    """Pas commun des coordonnées d'un axe : le plus petit écart entre deux lignes, affiné par moindres carrés."""
    ordre = np.argsort(valeurs, kind="stable")
    v, w = valeurs[ordre], poids[ordre]
    nouvelle = np.ones(len(v), dtype=bool)
    nouvelle[1:] = np.diff(v) > confusion
    groupe = np.cumsum(nouvelle) - 1
    lignes = np.bincount(groupe, weights=v) / np.bincount(groupe)
    if len(lignes) < 2:
        return None
    h = float(np.diff(lignes).min())
    k = np.rint((v - lignes[0]) / h)
    # v = a + h·k au sens des moindres carrés pondérés (le pas et l'origine qui collent le mieux aux sommets).
    sw = float(w.sum())
    mk, mv = float((w * k).sum() / sw), float((w * v).sum() / sw)
    vk = float((w * (k - mk) ** 2).sum())
    if vk > 0:
        h = float((w * (k - mk) * (v - mv)).sum() / vk)
    a = mv - h * mk
    residu = np.abs(v - (a + h * k)) / h
    return {"pas": h, "origine": a, "residu": residu, "poids": w, "lignes": int(len(np.unique(k)))}


def _blocs(soude: lecture.Maillage, normale: np.ndarray, aire: np.ndarray, diagonale: float,
           tolerance_deg: float) -> dict[str, Any]:
    total = float(aire.sum())
    seuil = float(np.cos(np.radians(tolerance_deg)))
    aligne = np.abs(normale) >= seuil
    rapport: dict[str, Any] = {
        "mesurable": True,
        "part_aire_alignee_axes": _r(float(aire[aligne.any(axis=1)].sum()) / total),
        "part_aire_par_axe": {a: _r(float(aire[aligne[:, i]].sum()) / total) for i, a in enumerate("XYZ")}}
    poids = np.zeros(len(soude.sommets))
    np.add.at(poids, soude.faces.reshape(-1), np.repeat(aire / 3.0, 3))
    utiles = poids > 0
    sommets, poids = soude.sommets[utiles], poids[utiles]
    etendue = np.ptp(sommets, axis=0)
    axes = {}
    for i, nom in enumerate("XYZ"):
        p = _pas(sommets[:, i], poids, CONFUSION_RELATIVE * diagonale)
        if p is not None:
            axes[nom] = p
    if not axes:
        rapport["grille"] = {"mesurable": False, "motif": "toutes les coordonnées sont confondues"}
        return rapport
    # Un pas commun aux trois axes : le plus petit des pas, sur lequel les autres axes doivent aussi tomber.
    h = min(p["pas"] for p in axes.values())
    residus, poids_tous = [], []
    for nom, p in axes.items():
        i = "XYZ".index(nom)
        v = np.sort(sommets[:, i])
        k = np.rint((v - p["origine"]) / h)
        residus.append(np.abs(v - (p["origine"] + h * k)) / h)
        poids_tous.append(p["poids"])
    r, w = np.concatenate(residus), np.concatenate(poids_tous)
    sw = float(w.sum())
    rapport["grille"] = {
        "mesurable": True,
        "pas_commun": _r(h, 9), "pas_commun_sur_diagonale": _r(h / diagonale, 9),
        "residu_rms": _r(float(np.sqrt((w * r ** 2).sum() / sw))), "residu_max": _r(float(r.max())),
        "part_aire_sur_grille": _r(float(w[r <= RESIDU_SUR_GRILLE].sum()) / sw),
        "cellules_plus_grande_dimension": _r(float(etendue.max()) / h, 2),
        "par_axe": {nom: {"pas": _r(p["pas"], 9), "lignes": p["lignes"],
                          "residu_rms": _r(float(np.sqrt((p["poids"] * p["residu"] ** 2).sum() / p["poids"].sum())))}
                    for nom, p in axes.items()},
        "definition": ("résidu : distance d'un sommet à la ligne de grille la plus proche, en fraction du pas "
                       "(0 sur une grille exacte, 0,29 en moyenne quadratique pour des positions sans grille) ; "
                       "« sur la grille » à moins de %.0f %% du pas" % (100 * RESIDU_SUR_GRILLE))}
    return rapport


# --------------------------------------------------------------------------------------------- couleur, matière


def _couleur(surface: Surface, soude: lecture.Maillage, etiquette: np.ndarray, aire: np.ndarray,
             diagonale: float, points: int) -> tuple[dict[str, Any], list[str]]:
    origine = soude.origine if soude.origine is not None else np.arange(len(soude.faces))
    texturee = any(_materiau_gltf(surface.gltf, int(m)).get("pbrMetallicRoughness", {}).get("baseColorTexture")
                   is not None for m in np.unique(surface.materiau))
    sommets_colores = bool(np.isfinite(surface.couleurs).all(axis=1).any())
    rapport: dict[str, Any] = {"texture_de_couleur": texturee, "couleurs_de_sommets": sommets_colores}
    if surface.gltf is None:
        rapport.update({"mesurable": False, "motif": "le format lu ne porte pas de matériau"})
        return rapport, []
    face, bary = tirer(aire, points)
    poids = np.full(len(face), float(aire.sum()) / max(len(face), 1))
    # Une facette trop petite pour recevoir assez de points est lue en plus au centre et près de ses coins.
    par_facette = np.bincount(etiquette[face], minlength=int(etiquette.max()) + 1)
    peu = np.flatnonzero(par_facette[etiquette] < POINTS_PAR_FACETTE)
    if len(peu):
        bary_fixe = np.array([[1 / 3, 1 / 3, 1 / 3], [2 / 3, 1 / 6, 1 / 6], [1 / 6, 2 / 3, 1 / 6], [1 / 6, 1 / 6, 2 / 3]])
        face = np.concatenate([face, np.repeat(peu, 4)])
        bary = np.concatenate([bary, np.tile(bary_fixe, (len(peu), 1))])
        poids = np.concatenate([poids, np.repeat(aire[peu] / 4.0, 4)])
    lecteur = Lecteur(surface)
    albedo = lecteur.albedo(origine[face], bary)[:, :3]
    connu = np.isfinite(albedo).all(axis=1)
    if not connu.any():
        rapport.update({"mesurable": False, "motif": "aucune couleur lisible : " + "; ".join(lecteur.limites[:3])})
        return rapport, lecteur.limites
    face, albedo, poids = face[connu], albedo[connu], poids[connu]
    lab = lineaire_vers_lab(albedo)
    f = etiquette[face]
    n = int(etiquette.max()) + 1
    sw = np.bincount(f, weights=poids, minlength=n)
    moyenne = np.stack([np.bincount(f, weights=poids * lab[:, k], minlength=n) for k in range(3)], axis=1)
    moyenne /= np.maximum(sw, 1e-300)[:, None]
    ecart2 = np.bincount(f, weights=poids * ((lab - moyenne[f]) ** 2).sum(axis=1), minlength=n)
    ecart = np.sqrt(ecart2 / np.maximum(sw, 1e-300))
    aire_facette = np.bincount(etiquette, weights=aire, minlength=n)
    lue = sw > 0
    aire_lue = float(aire_facette[lue].sum())
    unie = lue & (ecart <= UNIE_DELTA_E)
    grande = np.sqrt(aire_facette) / diagonale >= GRANDE_FACETTE
    # Couleurs distinctes lues aux seuls points répartis selon l'aire (les points ajoutés pèsent autrement).
    srgb = lineaire_vers_srgb8(albedo)
    code = (srgb[:, 0].astype(np.int64) << 16) | (srgb[:, 1].astype(np.int64) << 8) | srgb[:, 2]
    _, inverse = np.unique(code, return_inverse=True)
    masse = np.sort(np.bincount(inverse.reshape(-1), weights=poids))[::-1]
    couvrant = int(np.searchsorted(np.cumsum(masse) / masse.sum(), PART_DES_COULEURS) + 1)
    rapport.update({
        "mesurable": True,
        "source": ("texture" if texturee else "couleurs de sommets" if sommets_colores else "facteur de matériau"),
        "points_lus": int(len(face)),
        "part_aire_unie_par_facette": _r(float(aire_facette[unie].sum()) / aire_lue),
        # Une facette minuscule (un ou deux triangles d'un maillage dense) est presque toujours unie : seule la
        # part portée par de GRANDES facettes unies dit qu'une couleur a été posée par facette.
        "part_aire_grandes_et_unies": _r(float(aire_facette[unie & grande].sum()) / aire_lue),
        "ecart_dans_la_facette_median_delta_e": _r(_quantiles(ecart[lue], aire_facette[lue], (0.5,))[0], 3),
        "couleurs_distinctes": int(len(masse)),
        "couleurs_pour_%d_pourcent_de_l_aire" % round(100 * PART_DES_COULEURS): couvrant,
        "definition": "facette unie : écart-type CIELAB de l'albédo sous %.1f ΔE" % UNIE_DELTA_E})
    return rapport, lecteur.limites


def _matiere(surface: Surface) -> dict[str, Any]:
    from juge_3d.texture import CARTES, _carte

    if surface.gltf is None:
        return {"mesurable": False, "motif": "le format lu ne porte pas de matériau"}
    utilises = sorted(int(m) for m in np.unique(surface.materiau))
    materiaux = []
    textures = 0
    for m in utilises:
        mat = _materiau_gltf(surface.gltf, m)
        pbr = mat.get("pbrMetallicRoughness", {})
        cartes = [nom for nom in CARTES if _carte(mat, nom) is not None]
        textures += len(cartes)
        materiaux.append({"indice": m, "nom": mat.get("name"), "cartes": cartes,
                          "rugosite": _r(float(pbr.get("roughnessFactor", 1.0)), 4),
                          "metal": _r(float(pbr.get("metallicFactor", 1.0)), 4),
                          "extensions": sorted(mat.get("extensions", {}))})
    return {"mesurable": True, "primitives": int(len(np.unique(surface.piece))), "materiaux": len(utilises),
            "texture_de_couleur": any("couleur_de_base" in m["cartes"] for m in materiaux),
            "cartes": sorted({c for m in materiaux for c in m["cartes"]}),
            "uniforme": len(utilises) == 1 and textures == 0, "detail": materiaux[:16]}


# --------------------------------------------------------------------------------------------- mesure


def mesurer(source: str | Path | Surface | lecture.Maillage, tolerance_deg: float = TOLERANCE_ANGULAIRE_DEG,
            points_de_couleur: int = POINTS_DE_COULEUR) -> dict[str, Any]:
    """Mesure la construction de style d'un fichier ou d'une surface déjà lue. Rend un dictionnaire sérialisable."""
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(source) if isinstance(source, (str, Path)) else None,
                               "limites": []}
    if isinstance(source, Surface):
        surface = source
    elif isinstance(source, lecture.Maillage):
        n = len(source.sommets)
        surface = Surface(source.sommets, source.faces, source.piece, np.full(len(source.faces), -1, np.int64),
                          np.full((n, 3), np.nan), np.full((n, 4), np.nan), {}, limites=list(source.limites))
    else:
        if not Path(source).is_file():
            rapport.update({"mesurable": False, "motif": "fichier absent"})
            return rapport
        try:
            surface = lire_surface(source)
        except Exception as erreur:  # noqa: BLE001 - un fichier illisible est un échec mesuré, pas un succès
            rapport.update({"mesurable": False,
                            "motif": "fichier illisible : %s: %s" % (type(erreur).__name__, str(erreur)[:200])})
            return rapport
    rapport["limites"].extend(surface.limites)
    if len(surface.faces):
        garde = np.isfinite(surface.triangles).all(axis=(1, 2))
        if not garde.all():
            rapport["limites"].append("%d faces aux positions non finies écartées" % int((~garde).sum()))
            surface = Surface(surface.sommets, surface.faces[garde], surface.piece[garde], surface.materiau[garde],
                              surface.normales, surface.couleurs, surface.uv, surface.gltf, surface.binaire,
                              surface.dossier, surface.limites)
    if len(surface.faces) == 0:
        rapport.update({"mesurable": False, "motif": "aucun triangle mesurable dans le fichier"})
        return rapport
    soude = lecture.souder(lecture.Maillage(surface.sommets, surface.faces, surface.piece))
    if len(soude.faces) == 0:
        rapport.update({"mesurable": False, "motif": "toutes les faces sont d'aire nulle"})
        return rapport
    aire = lecture.aires(soude)
    normale = lecture.normales(soude)
    diagonale, limite = diagonale_objet(soude.sommets)
    if limite:
        rapport["limites"].append(limite)
    if not np.isfinite(aire.sum()) or aire.sum() <= 0 or diagonale <= 0:
        rapport.update({"mesurable": False, "motif": "aire ou étendue nulle ou non finie"})
        return rapport
    aretes = voisinage(soude.faces, soude.sommets)
    etiquette = segmenter(normale, aire, soude.triangles.mean(axis=1), aretes["voisins"], tolerance_deg)
    rapport.update({"mesurable": True, "faces": int(len(soude.faces)), "sommets_soudes": int(len(soude.sommets)),
                    "aretes_libres": aretes["bords"], "aretes_multiples": aretes["multiples"],
                    "tolerance_angulaire_deg": tolerance_deg})
    rapport["facettes"] = _facettes(etiquette, aire, normale, aretes, diagonale)
    rapport["facettes"]["definition"] = (
        "facette : triangles connexes dont la normale reste à moins de %.1f° de celle de son fondateur ; "
        "« grande » au-delà de %.0f %% de la diagonale (√aire) ; arête vive au-delà de %.0f°"
        % (tolerance_deg, 100 * GRANDE_FACETTE, ARETE_VIVE_DEG))
    rapport["ombrage"] = _ombrage(surface, soude, normale, aire, tolerance_deg)
    rapport["blocs"] = _blocs(soude, normale, aire, diagonale, tolerance_deg)
    rapport["couleur"], limites = _couleur(surface, soude, etiquette, aire, diagonale, points_de_couleur)
    rapport["limites"].extend(dict.fromkeys(limites))
    rapport["matiere"] = _matiere(surface)
    return rapport


def main(arguments: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    if not arguments:
        print("usage: python -m juge_3d.style FICHIER [FICHIER...]", file=sys.stderr)
        return 2
    for chemin in arguments:
        print(json.dumps(mesurer(chemin), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
