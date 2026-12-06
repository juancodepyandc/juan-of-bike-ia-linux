"""Rendu de mesure : ce que voit une caméra posée sur un fichier 3D, pixel par pixel, sans éclairage.

Ce n'est pas une image flatteuse. Chaque pixel est un rayon lancé par le CENTRE du pixel — parallèle au regard
pour la caméra orthographique (par défaut), issu du centre optique pour la caméra en perspective ; il porte la
première surface rencontrée et ce qu'elle est :

- **couverture** : le rayon a-t-il touché l'objet ;
- **profondeur** : position de la surface touchée le long de l'axe du regard (repère de la vue), dans l'unité du
  fichier, mesurée depuis le plan perpendiculaire au regard qui passe par le centre de la boîte de l'objet (plus
  petit = plus près de la caméra), dans les deux projections ;
- **normale** : normale géométrique de la face touchée, en repère monde, orientée par l'enroulement de la face
  (rétabli pour un nœud en miroir). Une normale tournée vers l'arrière (`envers`) signale que la caméra voit
  l'intérieur d'une paroi : aucune face n'est éliminée, le rendu montre ce qui est physiquement devant ;
- **albédo** : couleur de base du glTF 2.0, en lumière LINÉAIRE — texture `baseColorTexture` décodée de sRGB,
  filtrée aux coordonnées de texture du point touché, multipliée par `baseColorFactor` et par la couleur de
  sommet `COLOR_0` quand elle existe (c'est le produit que fait tout viewer conforme ; sans texture il reste
  facteur × couleur de sommet, sans l'un ni l'autre le facteur seul). Aucun éclairage, aucune ombre : deux
  modèles de même albédo rendent le même tableau, quelle que soit leur forme ;
- **source de l'albédo** : d'où vient la couleur de chaque pixel — texture, couleurs de sommets, facteur seul du
  matériau, ou inconnue. Un facteur constant est une couleur déclarée, pas une texture : le distinguer permet de
  ne pas lire « texture absente » comme « texture fausse ». Une primitive sans matériau ni couleur de sommet n'a
  déclaré aucune couleur : son blanc par défaut n'est pas une mesure, elle est inconnue ;
- **face** et **primitive** : identifiant de la face touchée (dans l'ordre des primitives du fichier) et de sa
  primitive, -1 hors de l'objet.

Tramage. Toute face d'aire projetée non nulle est tramée exactement : le test barycentrique est fait sur chaque
centre de pixel de sa boîte, et le pixel prend la plus proche des faces qui contiennent son centre — c'est la
règle d'un processeur graphique. Une face plus petite qu'un pixel ne couvre que les centres qu'elle contient
(souvent aucun) : une surface finement découpée rend donc exactement la même image que la même surface en deux
triangles, et une face longue et mince couvre les centres qu'elle traverse. Une face vue exactement par la
tranche n'a aucune aire et ne couvre rien. En projection orthographique, les coordonnées barycentriques de
l'image sont celles de la face : l'interpolation des coordonnées de texture est exacte. En perspective, l'image
d'un triangle reste le triangle des sommets projetés (tous les sommets sont devant la caméra), mais les
barycentriques de l'écran ne sont plus celles de la face : l'inverse de la profondeur de vue, lui, varie
linéairement sur l'écran. Le pixel prend donc la face dont le point touché a la plus petite profondeur de vue
1 / Σ λᵢ/zᵢ, et ses barycentriques de face sont (λᵢ/zᵢ) / Σ λⱼ/zⱼ : coordonnées de texture, couleurs de sommets
et profondeur sont interpolées sur la face elle-même, exactement (interpolation « correcte en perspective »).

Filtrage de la texture. Sous la projection orthographique, la dérivée des coordonnées de texture par rapport au
pixel est constante sur une face (le jacobien UV de la face) ; en perspective, elle varie d'un pixel à l'autre et
se calcule exactement en chaque centre de pixel (dérivée du quotient (Σ λᵢ uvᵢ/zᵢ) / (Σ λᵢ/zᵢ)). Elle donne
l'empreinte exacte d'un pixel dans l'atlas, en texels. La texture est lue en bilinéaire au niveau de pyramide (moyenne de surface en lumière
linéaire, comme un mipmap sRGB) le plus fin dont le texel n'est pas plus petit que la moitié de l'empreinte :
l'empreinte couvre alors au plus deux texels, que le noyau bilinéaire intègre sans repliement. Un atlas 4096²
vu à quelques centaines de pixels n'est donc pas lu en points isolés qui replieraient son grain, et la mesure ne
dépend pas de la résolution à laquelle l'atlas a été écrit. En agrandissement, le niveau 0 est lu tel quel.

La caméra est celle de `juge_3d.pose_reference.camera` (droite = regard × verticale, haut de l'image en haut),
éventuellement tournée autour de son regard d'un angle de **roulis** : un roulis positif tourne la caméra dans le
sens trigonométrique vue de derrière elle, et le contenu de l'image tourne d'autant dans le sens horaire. La
**distance** (`distance_relative`) est celle du centre optique au centre de la boîte de l'objet, comptée en
rayons de l'objet (rayon de la plus petite sphère centrée sur la boîte qui contient tous les sommets servis) :
sans distance, la caméra est orthographique — c'est la valeur par défaut, et le cas limite d'une distance infinie.
Une distance finie doit dépasser un rayon : la caméra est alors hors de la sphère et tout sommet est devant elle.
Le plan image passe par le centre de l'objet : un point de ce plan a la même position en orthographique et en
perspective, et l'échelle d'un pixel (`taille_pixel`) est mesurée dans ce plan.
L'image est cadrée sur l'étendue projetée de l'objet, avec la même échelle sur les deux axes : la plus grande
étendue occupe exactement `resolution - 2` pixels, d'un BORD de pixel à l'autre, et laisse un pixel de marge.
Ainsi le contour de l'objet passe entre les centres de pixels, jamais dessus : la couverture ne dépend pas du
bruit d'arrondi des positions écrites en float32. Une texture n'est décodée qu'une fois, au chargement, et seuls
les points touchés y sont lus.

Lecture. Les maillages skinnés suivent glTF 2.0 : la transformation de leur nœud est ignorée, leurs sommets sont
placés par les articulations (matrice monde du joint × matrice inverse de liaison, pondérées par WEIGHTS_0). Un
accesseur qui déborde de son tampon, des indices hors des sommets ou des positions non finies sont refusés et
dits dans `limites`, jamais lus au hasard de la mémoire.

Usage :
    python -m juge_3d.rendu FICHIER SORTIE.png [--depuis X,Y,Z] [--verticale Y|Z] [--resolution N]
                            [--canal albedo|normale|profondeur|primitive] [--distance D] [--roulis DEG]
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np

from juge_3d import maillage as lecture
from juge_3d import pose_reference

SCHEMA = "aurora.juge-3d.rendu.v3"

# Définitions géométriques, pas des seuils de qualité.
AIRE_NULLE_PX2 = 1e-9             # en dessous, la face est vue par la tranche : elle ne couvre aucun pixel
CANDIDATS_PAR_LOT = 3_000_000     # pixels candidats testés d'un coup : borne la mémoire du tramage
MARGE_PX = 1                      # l'objet ne touche jamais le bord de l'image : son contour reste mesurable
TOLERANCE_BARYCENTRIQUE = 1e-9    # un centre posé sur l'arête commune de deux faces appartient aux deux

# Codes glTF des modes d'enveloppement de texture.
REPETER, BORNER, MIROIR = 10497, 33071, 33648

# Origine de la couleur de base d'un pixel.
SOURCE_HORS, SOURCE_INCONNUE, SOURCE_FACTEUR, SOURCE_SOMMETS, SOURCE_TEXTURE = -1, 0, 1, 2, 3
NOMS_SOURCES = {SOURCE_INCONNUE: "inconnue", SOURCE_FACTEUR: "facteur_seul",
                SOURCE_SOMMETS: "couleurs_sommets", SOURCE_TEXTURE: "texture"}

# Exceptions que lève la lecture d'un fichier absent, tronqué ou mal formé : elles deviennent un motif.
VERTICALE_GLTF = "Y"               # glTF 2.0 § 3.4 : +Y est le haut (définition du format)
ERREURS_DE_LECTURE = (OSError, ValueError, KeyError, IndexError, TypeError, struct.error)

# Décodage sRGB → lumière linéaire, une table par valeur d'octet : les filtres travaillent en lumière linéaire,
# comme le fait un processeur graphique sur une texture sRGB.
_OCTET = np.arange(256, dtype=np.float64) / 255.0
SRGB_VERS_LINEAIRE = np.where(_OCTET <= 0.04045, _OCTET / 12.92, ((_OCTET + 0.055) / 1.055) ** 2.4)
# Niveaux de pyramide en lumière linéaire sur 16 bits : le pas (1/65 535 ≈ 1,5·10⁻⁵) est vingt fois plus fin que le
# plus petit écart linéaire entre deux octets sRGB (1/255/12,92 ≈ 3·10⁻⁴), et la mémoire est moitié de celle du
# float32. Le 06/12/2026, un intérieur de 32 matériaux à 8192² (8 Gio d'octets) faisait monter le juge à plus de
# 12 Gio dès la première pyramide en float32, et le banc était tué à 30 Go.
ECHELLE_LINEAIRE_16 = 65535.0
SRGB_VERS_LINEAIRE_16 = np.rint(SRGB_VERS_LINEAIRE * ECHELLE_LINEAIRE_16).astype(np.uint16)

_TYPES = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
_COMPOSANTES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}


def srgb_vers_lineaire(valeurs: np.ndarray) -> np.ndarray:
    v = np.asarray(valeurs, dtype=np.float64)
    return np.where(v <= 0.04045, v / 12.92, ((np.clip(v, 0.0, None) + 0.055) / 1.055) ** 2.4)


def lineaire_vers_srgb(valeurs: np.ndarray) -> np.ndarray:
    v = np.clip(np.asarray(valeurs, dtype=np.float64), 0.0, 1.0)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * v ** (1.0 / 2.4) - 0.055)


@dataclass
class Materiau:
    """Ce qui fixe la couleur de base d'une primitive (glTF 2.0, `pbrMetallicRoughness`)."""

    facteur: np.ndarray                       # baseColorFactor, RGBA linéaire
    image: int | None = None                  # clé dans `ModeleTexture.images`, None sans texture
    enveloppement: tuple[int, int] = (REPETER, REPETER)
    transformation: np.ndarray | None = None  # KHR_texture_transform, matrice 3×3 sur (u, v, 1)
    mode_alpha: str = "OPAQUE"
    seuil_alpha: float = 0.5
    illisible: str | None = None              # motif quand une texture déclarée n'a pas pu être lue


@dataclass
class ModeleTexture:
    """Triangles en repère monde, avec de quoi retrouver la couleur de base de chaque point de surface."""

    sommets: np.ndarray                       # (N, 3)
    faces: np.ndarray                         # (F, 3)
    piece: np.ndarray                         # (F,) rang de la primitive d'origine
    uv: np.ndarray                            # (N, 2) coordonnées de la texture de base, NaN si absentes
    couleur: np.ndarray | None                # (N, 4) COLOR_0 linéaire (1 là où une primitive n'en a pas)
    materiau_piece: np.ndarray                # (P,) indice de matériau par primitive, -1 = aucun matériau
    materiaux: list[Materiau]
    images: dict[int, np.ndarray]             # textures décodées une seule fois, uint8 (H, W, 4)
    limites: list[str] = field(default_factory=list)
    couleur_piece: np.ndarray | None = None   # (P,) la primitive porte-t-elle COLOR_0
    verticale_du_format: str | None = None    # haut défini par le FORMAT du fichier (« Y » pour glTF), None si le
    #                                           format n'en définit aucun : ce n'est pas une lecture du sujet
    _servis: np.ndarray | None = field(default=None, repr=False)
    _centre: np.ndarray | None = field(default=None, repr=False)
    _rayon: float | None = field(default=None, repr=False)
    _pyramides: dict[int, list[np.ndarray]] = field(default_factory=dict, repr=False)

    def maillage(self) -> lecture.Maillage:
        return lecture.Maillage(self.sommets, self.faces, self.piece, list(self.limites))

    def servis(self) -> np.ndarray:
        """Masque des sommets qui servent à une face (calculé une fois : chaque rendu en a besoin)."""
        if self._servis is None:
            masque = np.zeros(len(self.sommets), dtype=bool)
            masque[self.faces.reshape(-1)] = True
            self._servis = masque
        return self._servis

    def centre(self) -> np.ndarray:
        """Centre de la boîte des sommets servis : l'origine des profondeurs, la même pour toute caméra."""
        if self._centre is None:
            servis = self.sommets[self.servis()]
            self._centre = 0.5 * (servis.max(axis=0) + servis.min(axis=0))
        return self._centre

    def rayon(self) -> float:
        """Rayon de la plus petite sphère centrée sur `centre()` qui contient les sommets servis : l'unité des
        distances de caméra, indépendante de l'unité du fichier et de la direction du regard."""
        if self._rayon is None:
            servis = self.sommets[self.servis()]
            self._rayon = float(np.linalg.norm(servis - self.centre(), axis=1).max()) if len(servis) else 0.0
        return self._rayon

    def niveau(self, cle: int, k: int) -> np.ndarray:
        """Niveau `k` de la pyramide de la texture `cle` : 0 = octets sRGB du fichier, au-delà RGBA linéaire.

        Chaque niveau est la moyenne de surface du précédent sur une demi-résolution, en lumière linéaire : c'est
        le mipmap d'une texture sRGB. Il n'est construit qu'à la première lecture qui en a besoin. Les niveaux 1 et
        au-delà sont en linéaire sur 16 bits (`ECHELLE_LINEAIRE_16`), alpha compris.
        """
        import cv2

        niveaux = self._pyramides.setdefault(cle, [self.images[cle]])
        while len(niveaux) <= k:
            precedent = niveaux[-1]
            h, w = precedent.shape[:2]
            if h == 1 and w == 1:
                break
            if precedent.dtype == np.uint8:
                lineaire = np.empty(precedent.shape, dtype=np.uint16)
                lineaire[..., :3] = SRGB_VERS_LINEAIRE_16[precedent[..., :3]]
                lineaire[..., 3] = precedent[..., 3].astype(np.uint16) * np.uint16(257)  # 255 × 257 = 65 535
                precedent = lineaire
            niveaux.append(cv2.resize(precedent, (max(1, w // 2), max(1, h // 2)), interpolation=cv2.INTER_AREA))
        return niveaux[min(k, len(niveaux) - 1)]


@dataclass
class Rendu:
    """Tableaux d'un rendu de mesure, lignes de l'image vers le bas. Hors de l'objet : NaN ou -1."""

    couverture: np.ndarray                    # (H, W) booléen
    profondeur: np.ndarray                    # (H, W) unité du fichier
    normale: np.ndarray                       # (H, W, 3)
    envers: np.ndarray                        # (H, W) booléen : la face touchée tourne le dos à la caméra
    albedo: np.ndarray                        # (H, W, 3) linéaire, NaN là où la couleur de base est inconnue
    alpha: np.ndarray                         # (H, W) alpha de la couleur de base
    albedo_connu: np.ndarray                  # (H, W) booléen
    source_albedo: np.ndarray                 # (H, W) entier, codes SOURCE_* (-1 hors de l'objet)
    face: np.ndarray                          # (H, W) entier
    primitive: np.ndarray                     # (H, W) entier
    camera: dict[str, Any]
    limites: list[str]

    @property
    def mesurable(self) -> bool:
        return bool(self.couverture.any())

    def parts_sources(self) -> dict[str, float] | None:
        """Part des pixels couverts dont la couleur vient de chaque source."""
        n = int(self.couverture.sum())
        if not n:
            return None
        return {nom: round(float((self.source_albedo == code).sum()) / n, 6) for code, nom in NOMS_SOURCES.items()}

    def metadonnees(self) -> dict[str, Any]:
        n = int(self.couverture.sum())
        return {"schema": SCHEMA, "mesurable": self.mesurable, "resolution": list(self.couverture.shape),
                "pixels_couverts": n,
                "part_albedo_connu": round(float(self.albedo_connu.sum()) / n, 6) if n else None,
                "source_albedo": self.parts_sources(),
                "part_envers": round(float(self.envers.sum()) / n, 6) if n else None,
                "camera": {k: (np.round(v, 6).tolist() if isinstance(v, np.ndarray) else v)
                           for k, v in self.camera.items()},
                "limites": list(self.limites)}


# ---------------------------------------------------------------------------------------------- lecture

def _accesseur_lisible(gltf: dict, binaire: bytes, index: int) -> str | None:
    """Motif pour lequel un accesseur ne peut pas être lu tel quel, None s'il l'est."""
    accesseurs = gltf.get("accessors", [])
    if not 0 <= int(index) < len(accesseurs):
        return "accesseur %d inexistant" % index
    acc = accesseurs[index]
    if "sparse" in acc:
        return "accesseur %d creux (sparse) non pris en charge" % index
    if "bufferView" not in acc:
        return "accesseur %d sans tampon (compression ou contenu implicite)" % index
    if acc.get("componentType") not in _TYPES or acc.get("type") not in _COMPOSANTES:
        return "accesseur %d de type inconnu" % index
    vue = gltf["bufferViews"][acc["bufferView"]]
    if int(vue.get("buffer", 0)) != 0:
        return "accesseur %d dans un tampon externe" % index
    n = int(acc["count"])
    taille = _COMPOSANTES[acc["type"]] * np.dtype(_TYPES[acc["componentType"]]).itemsize
    pas = int(vue.get("byteStride") or taille)
    debut = int(vue.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    fin = debut + (pas * (n - 1) + taille if n else 0)
    # Lire au-delà de la vue ou du tampon prendrait des octets d'autre chose (fichier tronqué) pour des données.
    if fin > int(vue.get("byteOffset", 0)) + int(vue["byteLength"]) or fin > len(binaire):
        return "accesseur %d déborde de son tampon (fichier tronqué ou mal formé)" % index
    return None


def _decoder_image(gltf: dict, binaire: bytes, source: int, dossier: Path | None) -> np.ndarray:
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    entree = gltf["images"][source]
    if "bufferView" in entree:
        vue = gltf["bufferViews"][entree["bufferView"]]
        debut = vue.get("byteOffset", 0)
        donnees = bytes(binaire[debut:debut + vue["byteLength"]])
    elif str(entree.get("uri", "")).startswith("data:"):
        donnees = base64.b64decode(entree["uri"].split(",", 1)[1])
    elif entree.get("uri") and dossier is not None:
        from urllib.parse import unquote

        donnees = (dossier / unquote(entree["uri"])).read_bytes()
    else:
        raise ValueError("image %d sans contenu lisible" % source)
    with Image.open(io.BytesIO(donnees)) as im:
        return np.asarray(im.convert("RGBA"), dtype=np.uint8)


def _transformation_texture(info: dict) -> tuple[np.ndarray | None, int]:
    """KHR_texture_transform : matrice translation × rotation × échelle, et jeu de coordonnées imposé."""
    ext = (info.get("extensions") or {}).get("KHR_texture_transform")
    if not ext:
        return None, int(info.get("texCoord", 0))
    ox, oy = ext.get("offset", [0.0, 0.0])
    r = float(ext.get("rotation", 0.0))
    sx, sy = ext.get("scale", [1.0, 1.0])
    t = np.array([[1, 0, ox], [0, 1, oy], [0, 0, 1]], dtype=np.float64)
    rot = np.array([[np.cos(r), np.sin(r), 0], [-np.sin(r), np.cos(r), 0], [0, 0, 1]], dtype=np.float64)
    s = np.diag([sx, sy, 1.0])
    return t @ rot @ s, int(ext.get("texCoord", info.get("texCoord", 0)))


def _matrice_inverse_liaison(gltf: dict, binaire: bytes, peau: dict, nombre: int) -> tuple[np.ndarray, str | None]:
    from monde import glb_lecture

    if "inverseBindMatrices" not in peau:
        return np.tile(np.eye(4), (nombre, 1, 1)), None
    motif = _accesseur_lisible(gltf, binaire, int(peau["inverseBindMatrices"]))
    if motif:
        return np.tile(np.eye(4), (nombre, 1, 1)), motif
    # MAT4 glTF : seize valeurs par colonne d'abord.
    brut = glb_lecture.accesseur(gltf, binaire, int(peau["inverseBindMatrices"]))
    return brut.reshape(-1, 4, 4).transpose(0, 2, 1)[:nombre], None


def _positions_skinnees(gltf: dict, binaire: bytes, prim: dict, i_peau: int, mondes: dict[int, np.ndarray],
                        rang: int, limites: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """Positions d'une primitive skinnée en pose de repos et déterminant de sa transformation par sommet.

    glTF 2.0 § 3.7.3.3 : la transformation du nœud qui porte un maillage skinné est ignorée ; chaque sommet
    est placé par Σ poids × (matrice monde du joint × matrice inverse de liaison).
    """
    from monde import glb_lecture

    brut = glb_lecture.accesseur(gltf, binaire, prim["attributs"]["POSITION"])
    peau = gltf["skins"][i_peau]
    joints = [int(j) for j in peau.get("joints", [])]
    attributs = prim["attributs"]
    motifs = [_accesseur_lisible(gltf, binaire, attributs[c]) if c in attributs else "%s absent" % c
              for c in ("JOINTS_0", "WEIGHTS_0")]
    if not joints or any(motifs):
        limites.append("primitive %d skinnée sans influences lisibles (%s) : positions de liaison brutes, "
                       "transformation du nœud ignorée" % (rang, "; ".join(m for m in motifs if m) or "aucun joint"))
        return brut, np.ones(len(brut))
    inverses, motif = _matrice_inverse_liaison(gltf, binaire, peau, len(joints))
    if motif:
        limites.append("primitive %d : matrices inverses de liaison illisibles (%s), prises pour l'identité"
                       % (rang, motif))
    absents = [j for j in joints if j not in mondes]
    if absents:
        limites.append("primitive %d : joints hors de la scène affichée (%s), pris à l'origine"
                       % (rang, ", ".join(map(str, absents[:8]))))
    articulations = np.stack([mondes.get(j, np.eye(4)) @ inverses[k] for k, j in enumerate(joints)])
    indices = glb_lecture.accesseur(gltf, binaire, attributs["JOINTS_0"]).astype(np.int64)
    poids = glb_lecture.accesseur(gltf, binaire, attributs["WEIGHTS_0"])
    if (indices < 0).any() or (indices >= len(joints)).any():
        limites.append("primitive %d : indices de joints hors de la peau, positions de liaison brutes" % rang)
        return brut, np.ones(len(brut))
    somme = poids.sum(axis=1, keepdims=True)
    poids = np.where(somme > 0, poids / np.where(somme > 0, somme, 1.0), 0.0)
    matrice = np.zeros((len(brut), 4, 4))
    for k in range(indices.shape[1]):
        matrice += poids[:, k, None, None] * articulations[indices[:, k]]
    p = np.einsum("nij,nj->ni", matrice[:, :3, :3], brut) + matrice[:, :3, 3]
    return p, np.linalg.det(matrice[:, :3, :3])


def _lire_glb(chemin: Path) -> ModeleTexture:
    from monde import glb_lecture

    gltf, binaire = glb_lecture.lire(chemin)
    if not isinstance(gltf, dict):
        raise ValueError("l'en-tête JSON du GLB n'est pas un objet")
    limites: list[str] = []
    requises = set(gltf.get("extensionsRequired", [])) - {"KHR_texture_transform", "KHR_materials_emissive_strength"}
    if requises:
        limites.append("extensions requises non interprétées : %s" % ", ".join(sorted(requises)))
    if any("KHR_materials_pbrSpecularGlossiness" in (m.get("extensions") or {}) for m in gltf.get("materials", [])):
        limites.append("matériau spéculaire-brillance : seule la couleur de base métal-rugosité est lue")

    materiaux: list[Materiau] = []
    texcoords: list[int] = []
    images: dict[int, np.ndarray] = {}
    for rang, m in enumerate(gltf.get("materials", [])):
        pbr = m.get("pbrMetallicRoughness", {})
        mat = Materiau(facteur=np.asarray(pbr.get("baseColorFactor", [1, 1, 1, 1]), dtype=np.float64),
                       mode_alpha=str(m.get("alphaMode", "OPAQUE")), seuil_alpha=float(m.get("alphaCutoff", 0.5)))
        if mat.mode_alpha == "BLEND":
            limites.append("matériau %d en transparence mélangée : rendu comme opaque" % rang)
        info = pbr.get("baseColorTexture")
        texcoord = 0
        if info is not None:
            mat.transformation, texcoord = _transformation_texture(info)
            texture = gltf.get("textures", [])[int(info["index"])]
            source = texture.get("source")
            if source is None:
                mat.illisible = "texture %d sans image de base lisible (extension d'image)" % int(info["index"])
            else:
                if texture.get("sampler") is not None:
                    s = gltf["samplers"][int(texture["sampler"])]
                    mat.enveloppement = (int(s.get("wrapS", REPETER)), int(s.get("wrapT", REPETER)))
                if int(source) not in images:
                    try:
                        images[int(source)] = _decoder_image(gltf, binaire, int(source), chemin.parent)
                    except (OSError, ValueError, KeyError) as erreur:
                        mat.illisible = "image %d illisible : %s: %s" % (int(source), type(erreur).__name__,
                                                                       str(erreur)[:160])
                if mat.illisible is None:
                    mat.image = int(source)
            if mat.illisible:
                limites.append("matériau %d : %s" % (rang, mat.illisible))
        materiaux.append(mat)
        texcoords.append(texcoord)

    mondes = glb_lecture.matrices_monde(gltf)
    sommets, faces, pieces, uvs, couleurs, materiau_piece, colorees = [], [], [], [], [], [], []
    decalage = 0
    a_des_couleurs = False
    for rang, prim in enumerate(glb_lecture.primitives(gltf)):
        brut = gltf["meshes"][prim["maillage"]]["primitives"][prim["primitive"]]
        attributs = prim["attributs"]
        if "POSITION" not in attributs:
            limites.append("primitive %d ignorée : sans positions" % rang)
            continue
        if int(brut.get("mode", 4)) != 4:
            limites.append("primitive %d ignorée : mode de tracé %s (seuls les triangles sont rendus)"
                           % (rang, brut.get("mode")))
            continue
        motif = _accesseur_lisible(gltf, binaire, attributs["POSITION"]) or (
            _accesseur_lisible(gltf, binaire, brut["indices"]) if "indices" in brut else None)
        if motif:
            limites.append("primitive %d ignorée : %s" % (rang, motif))
            continue
        noeud = gltf["nodes"][prim["noeud"]]
        if noeud.get("skin") is not None:
            p, determinant = _positions_skinnees(gltf, binaire, prim, int(noeud["skin"]), mondes, rang, limites)
        else:
            p = glb_lecture.positions_monde(gltf, binaire, prim)
            determinant = np.full(len(p), np.linalg.det(prim["matrice"][:3, :3]))
        if "indices" in brut:
            f = glb_lecture.accesseur(gltf, binaire, brut["indices"]).astype(np.int64).reshape(-1)
        else:
            f = np.arange(len(p), dtype=np.int64)
        f = f[: len(f) - len(f) % 3].reshape(-1, 3)
        if len(f) and (f.min() < 0 or f.max() >= len(p)):
            limites.append("primitive %d ignorée : indices hors des %d sommets" % (rang, len(p)))
            continue
        fini = np.isfinite(p).all(axis=1)
        if not fini.all():
            garde = fini[f].all(axis=1)
            limites.append("primitive %d : %d faces écartées, positions non finies" % (rang, int((~garde).sum())))
            f = f[garde]
            p = np.where(fini[:, None], p, 0.0)
        # Un miroir retourne l'enroulement : le rétablir garde les normales tournées vers l'extérieur.
        miroir = determinant[f[:, 0]] < 0 if len(f) else np.zeros(0, dtype=bool)
        f[miroir] = f[miroir][:, ::-1]
        i_mat = -1 if prim.get("materiau") is None else int(prim["materiau"])
        uv = np.full((len(p), 2), np.nan)
        if i_mat >= 0 and materiaux[i_mat].image is not None:
            cle = "TEXCOORD_%d" % texcoords[i_mat]
            motif = _accesseur_lisible(gltf, binaire, attributs[cle]) if cle in attributs else "%s absent" % cle
            if motif:
                limites.append("primitive %d : coordonnées de texture illisibles (%s), couleur inconnue"
                               % (rang, motif))
            else:
                uv = glb_lecture.accesseur(gltf, binaire, attributs[cle])[:, :2]
        c = np.ones((len(p), 4))
        coloree = False
        if "COLOR_0" in attributs:
            motif = _accesseur_lisible(gltf, binaire, attributs["COLOR_0"])
            if motif:
                limites.append("primitive %d : couleurs de sommets illisibles (%s), ignorées" % (rang, motif))
            else:
                lues = glb_lecture.accesseur(gltf, binaire, attributs["COLOR_0"])
                c[:, :lues.shape[1]] = lues
                a_des_couleurs = coloree = True
        if i_mat < 0 and not coloree:
            limites.append("primitive %d sans matériau ni couleur de sommet : couleur de base non déclarée, "
                           "inconnue" % rang)
        sommets.append(p)
        faces.append(f + decalage)
        pieces.append(np.full(len(f), rang, dtype=np.int64))
        uvs.append(uv)
        couleurs.append(c)
        decalage += len(p)
        materiau_piece.append((rang, i_mat))
        colorees.append((rang, coloree))
    if not sommets or not sum(len(f) for f in faces):
        return ModeleTexture(np.zeros((0, 3)), np.zeros((0, 3), np.int64), np.zeros(0, np.int64),
                             np.zeros((0, 2)), None, np.zeros(0, np.int64), materiaux, images,
                             limites + ["aucun triangle dans le fichier"])
    nombre_pieces = max(r for r, _ in materiau_piece) + 1
    table = np.full(nombre_pieces, -1, dtype=np.int64)
    for r, i in materiau_piece:
        table[r] = i
    colore = np.zeros(nombre_pieces, dtype=bool)
    for r, k in colorees:
        colore[r] = k
    # glTF 2.0, § 3.4 « Coordinate System and Units » : « glTF uses a right-handed coordinate system [...] +Y is
    # up ». C'est une définition du format, pas une lecture du sujet : un modèle dont le haut est ailleurs est
    # livré couché, et la mesure doit le voir au lieu de l'absorber en changeant de verticale.
    return ModeleTexture(np.concatenate(sommets), np.concatenate(faces), np.concatenate(pieces),
                         np.concatenate(uvs), np.concatenate(couleurs) if a_des_couleurs else None,
                         table, materiaux, images, limites, colore, verticale_du_format=VERTICALE_GLTF)


def charger(source: str | Path) -> ModeleTexture:
    """Lit un fichier 3D une fois pour toutes. Les formats autres que GLB n'ont pas de couleur de base lue.

    Un fichier absent, tronqué ou mal formé lève l'une des `ERREURS_DE_LECTURE`, avec son motif.
    """
    chemin = Path(source)
    if not chemin.is_file():
        raise FileNotFoundError("fichier absent : %s" % chemin)
    if chemin.suffix.lower() == ".glb":
        return _lire_glb(chemin)
    m = lecture.lire(chemin)
    # Sans matériau lu, la couleur est inconnue : la déclarer blanche ferait passer l'absence pour une mesure.
    sans = Materiau(facteur=np.ones(4), illisible="format %s : matériaux non lus" % chemin.suffix.lower())
    nombre = int(m.piece.max()) + 1 if len(m.piece) else 0
    return ModeleTexture(m.sommets, m.faces, m.piece, np.full((len(m.sommets), 2), np.nan), None,
                         np.zeros(nombre, dtype=np.int64), [sans], {},
                         list(m.limites) + [sans.illisible], np.zeros(nombre, dtype=bool))


# ---------------------------------------------------------------------------------------- couleur de base

def _envelopper(indice: np.ndarray, n: int, mode: int) -> np.ndarray:
    if mode == BORNER:
        return np.clip(indice, 0, n - 1)
    if mode == MIROIR:
        p = np.mod(indice, 2 * n)
        return np.where(p < n, p, 2 * n - 1 - p)
    return np.mod(indice, n)


def _bilineaire(image: np.ndarray, uv: np.ndarray, enveloppement: tuple[int, int]) -> np.ndarray:
    """RGBA linéaire de la texture aux coordonnées `uv` (convention glTF : v vers le bas, texel centré).

    `image` : octets sRGB (niveau 0 du fichier), RGBA linéaire sur 16 bits (niveaux de la pyramide) ou flottant.
    """
    h, w = image.shape[:2]
    x = uv[:, 0] * w - 0.5
    y = uv[:, 1] * h - 0.5
    x0, y0 = np.floor(x), np.floor(y)
    fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    xa = _envelopper(x0.astype(np.int64), w, enveloppement[0])
    xb = _envelopper(x0.astype(np.int64) + 1, w, enveloppement[0])
    ya = _envelopper(y0.astype(np.int64), h, enveloppement[1])
    yb = _envelopper(y0.astype(np.int64) + 1, h, enveloppement[1])
    octets = image.dtype == np.uint8

    def texel(yy: np.ndarray, xx: np.ndarray) -> np.ndarray:
        brut = image[yy, xx]
        if image.dtype == np.uint16:
            return brut.astype(np.float64) / ECHELLE_LINEAIRE_16
        if not octets:
            return brut.astype(np.float64)
        sortie = np.empty(brut.shape, dtype=np.float64)
        sortie[:, :3] = SRGB_VERS_LINEAIRE[brut[:, :3]]
        sortie[:, 3] = brut[:, 3] / 255.0
        return sortie

    haut = texel(ya, xa) * (1 - fx) + texel(ya, xb) * fx
    bas = texel(yb, xa) * (1 - fx) + texel(yb, xb) * fx
    return haut * (1 - fy) + bas * fy


def _niveau_de_detail(pied: np.ndarray, largeur: int, hauteur: int) -> np.ndarray:
    """Niveau de pyramide pour une empreinte `pied` (n, 2, 2) = d(u, v)/d(colonne, ligne).

    L'empreinte en texels est la plus longue des deux colonnes du jacobien mises à l'échelle de l'atlas (règle
    d'OpenGL) ; le niveau retenu est le plus fin dont le texel vaut au moins la moitié de cette empreinte.
    """
    echelle = np.array([largeur, hauteur], dtype=np.float64)[None, :, None]
    empreinte = np.sqrt(((pied * echelle) ** 2).sum(axis=1)).max(axis=1)
    niveau = np.floor(np.log2(np.where(np.isfinite(empreinte) & (empreinte > 0), empreinte, 1.0)))
    return np.maximum(niveau, 0).astype(np.int64)


def couleur_de_base(modele: ModeleTexture, face: np.ndarray, l0: np.ndarray, l1: np.ndarray,
                    pied: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """RGBA linéaire de la couleur de base aux points (face, barycentriques l0, l1).

    `pied` (n, 2, 2) : dérivées des coordonnées de texture par pixel du rendu, pour filtrer l'atlas à
    l'empreinte du pixel ; sans lui, la texture est lue au niveau 0. Rend (rgba, connue, source).
    """
    n = len(face)
    rgba = np.ones((n, 4))
    connue = np.ones(n, dtype=bool)
    source = np.full(n, SOURCE_FACTEUR, dtype=np.int8)
    if n == 0:
        return rgba, connue, source
    l2 = 1.0 - l0 - l1
    coins = modele.faces[face]
    piece = modele.piece[face]
    if modele.couleur is not None:
        c = modele.couleur
        rgba *= l0[:, None] * c[coins[:, 0]] + l1[:, None] * c[coins[:, 1]] + l2[:, None] * c[coins[:, 2]]
    if modele.couleur_piece is not None:
        source[modele.couleur_piece[piece]] = SOURCE_SOMMETS
    i_mat = modele.materiau_piece[piece]
    sans = (i_mat < 0) & (source != SOURCE_SOMMETS)
    connue[sans] = False
    source[sans] = SOURCE_INCONNUE
    for valeur in np.unique(i_mat):
        if valeur < 0:
            continue
        sel = np.flatnonzero(i_mat == valeur)
        mat = modele.materiaux[int(valeur)]
        rgba[sel] *= mat.facteur
        if mat.illisible:
            connue[sel] = False
            source[sel] = SOURCE_INCONNUE
            continue
        if mat.image is None:
            continue
        k = coins[sel]
        uv = l0[sel, None] * modele.uv[k[:, 0]] + l1[sel, None] * modele.uv[k[:, 1]] + l2[sel, None] * modele.uv[k[:, 2]]
        j = None if pied is None else pied[sel]
        if mat.transformation is not None:
            uv = uv @ mat.transformation[:2, :2].T + mat.transformation[:2, 2]
            if j is not None:
                j = np.einsum("ab,nbc->nac", mat.transformation[:2, :2], j)
        valide = np.isfinite(uv).all(axis=1)
        connue[sel[~valide]] = False
        source[sel[~valide]] = SOURCE_INCONNUE
        source[sel[valide]] = SOURCE_TEXTURE
        if not valide.any():
            continue
        h, w = modele.images[mat.image].shape[:2]
        niveaux = np.zeros(int(valide.sum()), dtype=np.int64) if j is None else _niveau_de_detail(j[valide], w, h)
        cibles = sel[valide]
        uv_valides = uv[valide]
        for k_niveau in np.unique(niveaux):
            dans = niveaux == k_niveau
            rgba[cibles[dans]] *= _bilineaire(modele.niveau(mat.image, int(k_niveau)), uv_valides[dans],
                                              mat.enveloppement)
    return rgba, connue, source


# ------------------------------------------------------------------------------------------------ tramage

def _premiere_surface(x: np.ndarray, y: np.ndarray, z: np.ndarray, resolution: int,
                      garder: Callable[[np.ndarray, np.ndarray, np.ndarray], np.ndarray] | None = None,
                      inverse_z: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Face la plus proche sous chaque centre de pixel. `x, y, z` : (F, 3) en pixels et en profondeur.

    Les centres de pixels sont aux coordonnées entières. `garder(face, l0, l1)` écarte des rencontres avant le
    test de profondeur (découpe alpha d'un matériau `MASK`, que le viewer ne trace pas). Rend (face, l0, l1)
    par pixel, face = -1 hors de l'objet ; (l0, l1) sont les barycentriques de la FACE.

    `inverse_z` (F, 3) : inverse de la distance de chaque sommet au centre optique le long du regard, pour une
    caméra en perspective. L'inverse de la profondeur de vue est alors affine sur l'écran : la profondeur du
    point touché est 1 / Σ λᵢ/zᵢ, et ses barycentriques de face (λᵢ/zᵢ) / Σ λⱼ/zⱼ. Sans lui (orthographique),
    les barycentriques de l'écran sont celles de la face et la profondeur est Σ λᵢ zᵢ.
    """
    n_pixels = resolution * resolution
    meilleure = np.full(n_pixels, np.inf)
    face_px = np.full(n_pixels, -1, dtype=np.int64)
    l0_px = np.zeros(n_pixels)
    l1_px = np.zeros(n_pixels)

    def fusionner(g: np.ndarray, pixel: np.ndarray, l0: np.ndarray, l1: np.ndarray, prof: np.ndarray) -> None:
        if garder is not None and len(g):
            k = garder(g, l0, l1)
            g, pixel, l0, l1, prof = g[k], pixel[k], l0[k], l1[k], prof[k]
        if not len(g):
            return
        # Plus proche rencontre de chaque pixel dans ce lot ; parmi des ex aequo exacts, la première dans l'ordre
        # des candidats (le choix d'un tri stable, six fois moins cher qu'un tri).
        proche = np.full(n_pixels, np.inf)
        np.minimum.at(proche, pixel, prof)
        gagnants = np.flatnonzero(prof == proche[pixel])
        _, premiers = np.unique(pixel[gagnants], return_index=True)
        choix = gagnants[premiers]
        p = pixel[choix]
        mieux = prof[choix] < meilleure[p]
        choix, p = choix[mieux], p[mieux]
        meilleure[p] = prof[choix]
        face_px[p], l0_px[p], l1_px[p] = g[choix], l0[choix], l1[choix]

    aire2 = (y[:, 1] - y[:, 2]) * (x[:, 0] - x[:, 2]) + (x[:, 2] - x[:, 1]) * (y[:, 0] - y[:, 2])
    f = np.flatnonzero(np.abs(aire2) * 0.5 > AIRE_NULLE_PX2)
    if not len(f):
        return face_px, l0_px, l1_px
    # Boîtes des faces gardées, colonne par colonne : une réduction sur un axe de longueur 3 coûte plus cher que
    # deux minimums élément par élément.
    xf, yf = x[f], y[f]
    x0 = np.clip(np.ceil(np.minimum(np.minimum(xf[:, 0], xf[:, 1]), xf[:, 2])), 0, resolution - 1).astype(np.int64)
    x1 = np.clip(np.floor(np.maximum(np.maximum(xf[:, 0], xf[:, 1]), xf[:, 2])), 0, resolution - 1).astype(np.int64)
    y0 = np.clip(np.ceil(np.minimum(np.minimum(yf[:, 0], yf[:, 1]), yf[:, 2])), 0, resolution - 1).astype(np.int64)
    y1 = np.clip(np.floor(np.maximum(np.maximum(yf[:, 0], yf[:, 1]), yf[:, 2])), 0, resolution - 1).astype(np.int64)
    largeur = np.maximum(x1 - x0 + 1, 0)
    candidats = largeur * np.maximum(y1 - y0 + 1, 0)
    # Une face plus petite qu'un pixel dont la boîte ne contient aucun centre ne couvre rien : c'est exact.
    utile = candidats > 0
    f, x0, y0, largeur, candidats = f[utile], x0[utile], y0[utile], largeur[utile], candidats[utile]
    if not len(f):
        return face_px, l0_px, l1_px
    bornes = np.searchsorted(np.cumsum(candidats), np.arange(0, candidats.sum() + CANDIDATS_PAR_LOT,
                                                             CANDIDATS_PAR_LOT))
    bornes = np.unique(np.concatenate([[0], bornes, [len(f)]]))
    for debut, fin in zip(bornes[:-1], bornes[1:]):
        if fin <= debut:
            continue
        n = candidats[debut:fin]
        local = np.repeat(np.arange(debut, fin), n)
        rang = np.arange(len(local)) - np.repeat(np.cumsum(n) - n, n)
        px = x0[local] + rang % largeur[local]
        py = y0[local] + rang // largeur[local]
        g = f[local]
        l0 = ((y[g, 1] - y[g, 2]) * (px - x[g, 2]) + (x[g, 2] - x[g, 1]) * (py - y[g, 2])) / aire2[g]
        l1 = ((y[g, 2] - y[g, 0]) * (px - x[g, 2]) + (x[g, 0] - x[g, 2]) * (py - y[g, 2])) / aire2[g]
        l2 = 1.0 - l0 - l1
        t = -TOLERANCE_BARYCENTRIQUE
        dedans = (l0 >= t) & (l1 >= t) & (l2 >= t)
        g, l0, l1, l2 = g[dedans], l0[dedans], l1[dedans], l2[dedans]
        pixel = (py * resolution + px)[dedans]
        if inverse_z is None:
            fusionner(g, pixel, l0, l1, l0 * z[g, 0] + l1 * z[g, 1] + l2 * z[g, 2])
        else:
            q0, q1, q2 = l0 * inverse_z[g, 0], l1 * inverse_z[g, 1], l2 * inverse_z[g, 2]
            somme = q0 + q1 + q2
            fusionner(g, pixel, q0 / somme, q1 / somme, 1.0 / somme)
    return face_px, l0_px, l1_px


def _pied(modele: ModeleTexture, face: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Jacobien d(u, v)/d(colonne, ligne) des faces `face`, constant sur chacune en projection orthographique."""
    coins = modele.faces[face]
    uv = modele.uv[coins]
    du = np.stack([uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]], axis=-1)            # (n, 2, 2) colonnes e1, e2
    ex1, ex2 = x[face, 1] - x[face, 0], x[face, 2] - x[face, 0]
    ey1, ey2 = y[face, 1] - y[face, 0], y[face, 2] - y[face, 0]
    det = ex1 * ey2 - ex2 * ey1
    det = np.where(np.abs(det) > 0, det, np.nan)
    inverse = np.stack([np.stack([ey2, -ex2], axis=-1), np.stack([-ey1, ex1], axis=-1)], axis=-2) / det[:, None, None]
    return du @ inverse


def _pied_perspective(modele: ModeleTexture, face: np.ndarray, l0: np.ndarray, l1: np.ndarray, x: np.ndarray,
                      y: np.ndarray, inverse_z: np.ndarray) -> np.ndarray:
    """Jacobien d(u, v)/d(colonne, ligne) au point (face, barycentriques de face l0, l1), caméra en perspective.

    Sur l'écran, uv = N / D avec N = Σ λᵢ wᵢ uvᵢ et D = Σ λᵢ wᵢ (λ : barycentriques de l'écran, affines ;
    w = 1/z). Sa dérivée exacte est (dN − uv dD) / D, avec dλᵢ constant sur la face.
    """
    coins = modele.faces[face]
    uv = modele.uv[coins]                                                         # (n, 3, 2)
    w = inverse_z[face]                                                           # (n, 3)
    b = np.stack([l0, l1, 1.0 - l0 - l1], axis=-1)                                # barycentriques de face
    lam = b / w
    lam /= lam.sum(axis=1, keepdims=True)                                         # barycentriques de l'écran
    xs, ys = x[face], y[face]
    aire2 = (ys[:, 1] - ys[:, 2]) * (xs[:, 0] - xs[:, 2]) + (xs[:, 2] - xs[:, 1]) * (ys[:, 0] - ys[:, 2])
    aire2 = np.where(np.abs(aire2) > 0, aire2, np.nan)
    dx = np.stack([ys[:, 1] - ys[:, 2], ys[:, 2] - ys[:, 0], ys[:, 0] - ys[:, 1]], axis=-1) / aire2[:, None]
    dy = np.stack([xs[:, 2] - xs[:, 1], xs[:, 0] - xs[:, 2], xs[:, 1] - xs[:, 0]], axis=-1) / aire2[:, None]
    d = (lam * w).sum(axis=1)
    point = (b[..., None] * uv).sum(axis=1)                                       # uv du point touché
    colonnes = []
    for dl in (dx, dy):
        dd = (dl * w).sum(axis=1)
        dn = ((dl * w)[..., None] * uv).sum(axis=1)
        colonnes.append((dn - point * dd[:, None]) / d[:, None])
    return np.stack(colonnes, axis=-1)                                            # (n, 2, 2)


def _verticale(verticale: str | np.ndarray) -> np.ndarray:
    if isinstance(verticale, str):
        return pose_reference.VERTICALES[verticale.upper()]
    return np.asarray(verticale, dtype=np.float64)


def axes_de_camera(position: np.ndarray | list[float], verticale: str | np.ndarray,
                   roulis_deg: float = 0.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(regard, droite, haut) de la caméra de `pose_reference.camera`, tournée de `roulis_deg` autour du regard.

    Roulis positif : la caméra tourne dans le sens trigonométrique vue de derrière elle, l'image dans le sens
    horaire.
    """
    regard, droite, haut = pose_reference.camera(np.asarray(position, dtype=np.float64), _verticale(verticale))
    if roulis_deg:
        c, s = np.cos(np.radians(roulis_deg)), np.sin(np.radians(roulis_deg))
        droite, haut = c * droite + s * haut, -s * droite + c * haut
    return regard, droite, haut


def _projection(modele: ModeleTexture, regard: np.ndarray, droite: np.ndarray, haut: np.ndarray,
                distance_relative: float | None) -> tuple[np.ndarray, np.ndarray, np.ndarray, float | None]:
    """(u, v) de chaque sommet sur le plan image qui passe par le centre de l'objet, profondeur le long du regard
    depuis ce plan, et distance du centre optique au centre (None en orthographique).

    En perspective, le centre optique est à `distance_relative` rayons du centre : un point du plan image ne bouge
    pas, un point à la profondeur p est ramené vers l'axe du facteur distance / (distance + p).
    """
    relatif = modele.sommets - modele.centre()
    u, v, profondeur = relatif @ droite, relatif @ haut, relatif @ regard
    if distance_relative is None:
        return u, v, profondeur, None
    distance = float(distance_relative) * modele.rayon()
    vers_camera = distance + profondeur                              # > 0 : tout sommet est devant la caméra
    return u * distance / vers_camera, v * distance / vers_camera, profondeur, distance


def etendue_projetee(source: str | Path | ModeleTexture, position: np.ndarray | list[float],
                     verticale: str | np.ndarray = "Y", distance_relative: float | None = None,
                     roulis_deg: float = 0.0) -> dict[str, float | None]:
    """Étendue de l'objet sur le plan image de cette caméra, sans rendu : largeur et hauteur de la boîte des
    sommets servis projetés (unité du fichier, dans le plan image qui passe par le centre), et distance du centre
    optique au centre de l'objet (None en orthographique). C'est ce qui relie la taille d'une silhouette en pixels
    à un angle de champ."""
    modele = source if isinstance(source, ModeleTexture) else charger(source)
    regard, droite, haut = axes_de_camera(position, verticale, roulis_deg)
    perspective = distance_relative is not None and np.isfinite(distance_relative)
    u, v, _, distance = _projection(modele, regard, droite, haut, distance_relative if perspective else None)
    servis = modele.servis()
    if not servis.any():
        return {"largeur": None, "hauteur": None, "distance": distance}
    return {"largeur": float(np.ptp(u[servis])), "hauteur": float(np.ptp(v[servis])), "distance": distance}


def rendre(source: str | Path | ModeleTexture, position: np.ndarray | list[float], verticale: str | np.ndarray,
           resolution: int = 512, distance_relative: float | None = None, roulis_deg: float = 0.0) -> Rendu:
    """Rendu de mesure de `source` vu depuis la direction `position` (caméra de `pose_reference.camera`).

    `distance_relative` : distance du centre optique au centre de l'objet, en rayons de l'objet (> 1) ; None =
    caméra orthographique. `roulis_deg` : rotation de la caméra autour de son regard.
    """
    modele = source if isinstance(source, ModeleTexture) else charger(source)
    regard, droite, haut = axes_de_camera(position, verticale, roulis_deg)
    h = w = int(resolution)
    perspective = distance_relative is not None and np.isfinite(distance_relative)
    vide = Rendu(np.zeros((h, w), bool), np.full((h, w), np.nan), np.full((h, w, 3), np.nan), np.zeros((h, w), bool),
                 np.full((h, w, 3), np.nan), np.full((h, w), np.nan), np.zeros((h, w), bool),
                 np.full((h, w), SOURCE_HORS, np.int8),
                 np.full((h, w), -1, np.int64), np.full((h, w), -1, np.int64),
                 {"regard": regard, "droite": droite, "haut": haut,
                  "projection": "perspective" if perspective else "orthographique",
                  "distance_relative": float(distance_relative) if perspective else None,
                  "roulis_deg": float(roulis_deg)}, list(modele.limites))
    if len(modele.faces) == 0:
        vide.limites.append("aucun triangle à rendre")
        return vide
    if not (np.isfinite(regard).all() and np.isfinite(droite).all()):
        vide.limites.append("caméra indéfinie : direction nulle ou parallèle à la verticale")
        return vide
    if perspective and not float(distance_relative) > 1.0:
        vide.limites.append("caméra en perspective à %.4g rayon de l'objet : elle doit être hors de la sphère qui "
                            "le contient (distance > 1)" % float(distance_relative))
        return vide

    servis = modele.servis()
    centre = modele.centre()
    u, v, profondeur_sommet, distance = _projection(modele, regard, droite, haut,
                                                    distance_relative if perspective else None)
    inverse_z = None
    if perspective:
        inverse_z = (1.0 / (distance + profondeur_sommet))[modele.faces]
        vide.camera["distance"] = distance
    # Le cadre suit les sommets qui servent à une face, pas un sommet isolé laissé dans le tampon.
    u_min, u_max, v_min, v_max = u[servis].min(), u[servis].max(), v[servis].min(), v[servis].max()
    etendue = max(u_max - u_min, v_max - v_min)
    if not etendue > 0:
        vide.limites.append("objet réduit à un point dans cette vue")
        return vide
    # La plus grande étendue va d'un bord de pixel à l'autre : le contour tombe entre deux centres.
    echelle = (resolution - 2 * MARGE_PX) / etendue
    milieu_u, milieu_v = 0.5 * (u_min + u_max), 0.5 * (v_min + v_max)
    colonne = (u - milieu_u) * echelle + 0.5 * (resolution - 1)
    ligne = -(v - milieu_v) * echelle + 0.5 * (resolution - 1)
    x, y, z = colonne[modele.faces], ligne[modele.faces], profondeur_sommet[modele.faces]
    textures = any(m.image is not None for m in modele.materiaux)

    def pied_de(g: np.ndarray, l0: np.ndarray, l1: np.ndarray) -> np.ndarray | None:
        if not textures:
            return None
        if inverse_z is None:
            return _pied(modele, g, x, y)
        return _pied_perspective(modele, g, l0, l1, x, y, inverse_z)

    garder = None
    masque = [i for i, m in enumerate(modele.materiaux) if m.mode_alpha == "MASK"]
    if masque:
        seuils = np.full(len(modele.materiaux), -np.inf)
        for i in masque:
            seuils[i] = modele.materiaux[i].seuil_alpha
        mat_face = modele.materiau_piece[modele.piece]

        def garder(g: np.ndarray, l0: np.ndarray, l1: np.ndarray) -> np.ndarray:
            m = mat_face[g]
            decoupe = np.flatnonzero((m >= 0) & np.isin(m, masque))
            garde = np.ones(len(g), dtype=bool)
            if len(decoupe):
                p = pied_de(g[decoupe], l0[decoupe], l1[decoupe])
                rgba, _, _ = couleur_de_base(modele, g[decoupe], l0[decoupe], l1[decoupe], p)
                garde[decoupe] = rgba[:, 3] >= seuils[m[decoupe]]
            return garde

    face_px, l0_px, l1_px = _premiere_surface(x, y, z, resolution, garder, inverse_z)
    touche = np.flatnonzero(face_px >= 0)
    f, l0, l1 = face_px[touche], l0_px[touche], l1_px[touche]
    l2 = 1.0 - l0 - l1
    t = modele.faces[f]
    triangles = modele.sommets[t]
    n = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
    rgba, connue, origine = couleur_de_base(modele, f, l0, l1, pied_de(f, l0, l1))

    rendu = vide
    plat = lambda tableau: tableau.reshape(h * w, *tableau.shape[2:])  # noqa: E731
    plat(rendu.couverture)[touche] = True
    plat(rendu.profondeur)[touche] = l0 * profondeur_sommet[t[:, 0]] + l1 * profondeur_sommet[t[:, 1]] + l2 * profondeur_sommet[t[:, 2]]
    plat(rendu.normale)[touche] = n
    if inverse_z is None:
        plat(rendu.envers)[touche] = n @ regard > 0
    else:
        # En perspective, le rayon va du centre optique au point touché : c'est lui que la face doit regarder.
        point = l0[:, None] * triangles[:, 0] + l1[:, None] * triangles[:, 1] + l2[:, None] * triangles[:, 2]
        plat(rendu.envers)[touche] = ((point - (centre - vide.camera["distance"] * regard)) * n).sum(axis=1) > 0
    plat(rendu.albedo)[touche[connue]] = rgba[connue, :3]
    plat(rendu.alpha)[touche[connue]] = rgba[connue, 3]
    plat(rendu.albedo_connu)[touche] = connue
    plat(rendu.source_albedo)[touche] = origine
    plat(rendu.face)[touche] = f
    plat(rendu.primitive)[touche] = modele.piece[f]
    # Point du monde au centre de l'image : avec `droite`, `haut` et la taille du pixel, il situe tout pixel (en
    # perspective, tout point du plan image qui passe par le centre de l'objet).
    # Étendue projetée exacte, en coordonnées de bord de pixel (le pixel i couvre [i, i + 1]) : la boîte de la
    # silhouette sans l'arrondi au pixel près de sa couverture.
    rendu.camera.update({"centre_image": centre + milieu_u * droite + milieu_v * haut,
                         "taille_pixel": float(1.0 / echelle), "resolution": resolution,
                         "cadre_px": [float(colonne[servis].min()) + 0.5, float(colonne[servis].max()) + 0.5,
                                      float(ligne[servis].min()) + 0.5, float(ligne[servis].max()) + 0.5]})
    if len(connue) and not connue.all():
        rendu.limites.append("couleur de base inconnue sur %.2f %% des pixels couverts"
                             % (100.0 * (1.0 - connue.mean())))
    return rendu


# ------------------------------------------------------------------------------------------- inspection

def enregistrer(rendu: Rendu, chemin: str | Path, canal: str = "albedo") -> Path:
    """Écrit un canal du rendu en PNG pour l'inspecter. Hors de l'objet (et albédo inconnu) : transparent."""
    from PIL import Image

    h, w = rendu.couverture.shape
    sortie = np.zeros((h, w, 4), dtype=np.uint8)
    if canal == "albedo":
        visible = rendu.albedo_connu
        sortie[visible, :3] = np.rint(lineaire_vers_srgb(rendu.albedo[visible]) * 255)
    elif canal == "normale":
        visible = rendu.couverture
        sortie[visible, :3] = np.rint((rendu.normale[visible] * 0.5 + 0.5) * 255)
    elif canal == "profondeur":
        visible = rendu.couverture
        p = rendu.profondeur[visible]
        if len(p):
            # Le plus proche en clair : l'image se lit comme un relief éclairé de face.
            proche = 1.0 - (p - p.min()) / max(float(np.ptp(p)), 1e-300)
            sortie[visible, :3] = np.rint(proche * 255)[:, None]
    elif canal == "primitive":
        visible = rendu.couverture
        k = rendu.primitive[visible].astype(np.uint64)
        teinte = (k * np.uint64(2654435761)) % np.uint64(1 << 24)
        sortie[visible, 0] = (teinte >> np.uint64(16)) & np.uint64(255)
        sortie[visible, 1] = (teinte >> np.uint64(8)) & np.uint64(255)
        sortie[visible, 2] = teinte & np.uint64(255)
    else:
        raise ValueError("canal inconnu : %s" % canal)
    sortie[visible, 3] = 255
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(sortie, "RGBA").save(chemin)
    return chemin


def main(arguments: list[str] | None = None) -> int:
    analyse = argparse.ArgumentParser(prog="python -m juge_3d.rendu", description="Rendu de mesure d'un GLB.")
    analyse.add_argument("fichier")
    analyse.add_argument("sortie")
    analyse.add_argument("--depuis", default="0,0,1", help="direction de la caméra depuis le centre, x,y,z")
    analyse.add_argument("--verticale", default="Y", choices=["Y", "Z", "y", "z"])
    analyse.add_argument("--resolution", type=int, default=512)
    analyse.add_argument("--canal", default="albedo", choices=["albedo", "normale", "profondeur", "primitive"])
    analyse.add_argument("--distance", type=float, default=None,
                         help="caméra en perspective à D rayons du centre de l'objet (D > 1) ; par défaut orthographique")
    analyse.add_argument("--roulis", type=float, default=0.0, help="roulis de la caméra, en degrés")
    a = analyse.parse_args(sys.argv[1:] if arguments is None else arguments)
    position = np.array([float(v) for v in a.depuis.split(",")], dtype=np.float64)
    try:
        modele = charger(a.fichier)
    except ERREURS_DE_LECTURE as erreur:
        print(json.dumps({"schema": SCHEMA, "mesurable": False, "motif": "fichier illisible : %s: %s"
                          % (type(erreur).__name__, erreur)}, ensure_ascii=False, indent=1))
        return 1
    rendu = rendre(modele, position, a.verticale, a.resolution, a.distance, a.roulis)
    enregistrer(rendu, a.sortie, a.canal)
    print(json.dumps(rendu.metadonnees(), ensure_ascii=False, indent=1))
    return 0 if rendu.mesurable else 1


if __name__ == "__main__":
    raise SystemExit(main())
