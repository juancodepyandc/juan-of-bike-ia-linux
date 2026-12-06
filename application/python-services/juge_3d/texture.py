"""Matière et texture d'un GLB : ce que la surface porte, et comment la texture y est posée.

Le module mesure ; il ne juge pas. Il ne connaît ni le sujet ni la demande, il décrit le fichier tel qu'un
viewer le lira. Toutes les grandeurs sont pondérées par l'AIRE de surface (jamais par le nombre de faces) : un
découpage plus fin, une soupe de triangles ou une autre indexation ne les changent pas. Les longueurs sont dans
l'unité du fichier (le mètre en glTF) ; les rapports, les anisotropies et les parts n'en dépendent pas.

Directions. Chaque face est rangée dans l'un des six demi-espaces des axes du modèle selon l'axe dominant de
sa normale géométrique (+X, -X, +Y, -Y, +Z, -Z). Dans la convention glTF du projet, +Z est la face (ce que la
référence montrait), -Z le dos, ±X les côtés, ±Y le dessus et le dessous. Un modèle mal orienté se recale par
`rotation` (par exemple celle que rend `juge_3d.pose_reference`).

Mesures :

- **matériaux** : primitives, matériaux, cartes présentes (couleur de base, normales, métal-rugosité,
  occlusion, émission), extensions de matière, taille de chaque texture.
- **densité de texels** : texels par mètre de surface, √(aire en texels / aire en m²) — la résolution à
  laquelle la surface est réellement peinte. Médiane, 5e et 95e centiles, par direction ; rapports dos/face et
  côtés/face des médianes. Une texture peinte depuis la seule vue de face donne au dos moins de texels.
- **étirement** : le jacobien de l'application surface → texels a deux valeurs singulières ; leur rapport
  (anisotropie) vaut 1 pour une texture posée sans déformation, 4 pour des UV écrasées quatre fois sur un axe.
  Une face dont l'image UV est un segment (anisotropie au-delà de mille) a des UV dégénérées. Les UV hors de
  [0, 1] et le recouvrement (texels de l'atlas couverts par plusieurs faces, tramage exact de l'espace UV) se
  lisent à côté.
- **peinture** : la couleur de remplissage de l'atlas est celle, exacte et la plus fréquente, des texels
  qu'AUCUNE face n'utilise. La part de surface dont le texel porte cette couleur n'a jamais été peinte. Cette
  couleur n'existe que si le fond en est réellement fait : elle doit couvrir la majorité absolue des texels
  libres, et la garder là où le texel d'îlot le plus proche porte une autre couleur. Un atlas dilaté jusqu'au
  bord (le fond recopie le bord des îlots) n'a pas de remplissage : sa couleur la plus fréquente est celle d'un
  bord peint, et la compter « non peinte » confondrait un aplat réel avec un oubli. La mesure est alors
  indéfinie, avec son motif, et non nulle. La part de surface sur un texel entièrement noir, ou entièrement
  transparent, est une grandeur distincte : un objet peut être noir.
- **netteté** : variation de l'albédo (CIELAB) exprimée en unités de surface, ΔE par mètre = ΔE par texel ×
  texels par mètre, par direction, et rapport dos/face. La variation par texel, sur chaque axe, est l'écart
  moyen aux deux voisins, ½(‖f(x+1) − f(x)‖ + ‖f(x) − f(x−1)‖) : c'est la variation totale locale, exacte sur
  une rampe et qui voit aussi la plus haute fréquence (période de deux texels), à laquelle une différence
  centrée est aveugle. Les voisins sont lus comme le viewer les lit, selon l'enroulement de l'échantillonneur
  (répétition, miroir ou bord). Un dos flou ou peint à basse densité varie moins par mètre que la face.
  **Résolution effective** : décomposition de Haar de l'albédo dans les îlots, part de la variance de couleur
  portée par chaque octave (longueur d'onde 2, 4, 8… texels). Une petite texture agrandie huit fois n'a plus
  rien dans ses trois octaves les plus fines.
- **coutures** : pour chaque arête dont les deux faces voisines ont des UV différentes (sommets confondus en
  position mais distincts en UV), écart de couleur ΔE (CIE76) lu de part et d'autre, à 1,5 texel du bord dans
  chaque îlot ; et écart angulaire de la PERTURBATION que la carte de normales apporte de part et d'autre. La
  normale perturbée de la seconde face est ramenée dans le plan de la première par la rotation autour de
  l'arête qui superpose leurs normales géométriques (on déplie la charnière) : une surface qui se plie n'est
  pas une discontinuité de la carte, une carte cuite discontinue en est une. L'angle géométrique de la
  charnière est rapporté à côté. Deux sommets sont confondus quand ils sont plus proches qu'un millionième de
  la diagonale (distance réelle, pas une grille d'arrondi), et la confusion est transitive. Le même relevé sur
  les arêtes ordinaires (sans couture) sert de témoin : c'est la variation naturelle de la texture à la même
  distance.
- **éclairage cuit** (indicatif) : corrélation entre la luminance de l'albédo et l'orientation des normales
  (vers le haut, vers la face). Un albédo pur n'a pas de raison de dépendre de l'orientation ; une ombre ou un
  éclairage peints dans la couleur de base, si. Un sujet réellement plus clair en haut donne aussi une
  corrélation : la mesure ne tranche pas.
- **variation de matière** : écart-type de la rugosité et de la métallicité sur la surface, part d'aire
  métallique. Un réglage unique pour tout l'objet donne un écart-type nul.

Une donnée absente ou illisible rend `mesurable: false` avec son motif, jamais une valeur par défaut. Un
fichier dont aucune grandeur de texture n'est mesurable (pas de texture, pas d'UV) est `mesurable: false` en
tête, même si son inventaire de matériaux et sa variation de matière restent rapportés. Une primitive dont un
accesseur déborde de son tampon, dont un indice désigne un sommet inexistant ou dont une position n'est pas
finie est écartée et nommée dans `limites` : la mémoire voisine ne se lit pas comme de la géométrie. Chaque
texture est décodée une fois ; aucune copie de l'atlas par composante.
"""
from __future__ import annotations

import base64
import io
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d.solidite import _points_sur_faces

SCHEMA = "aurora.juge-3d.texture.v1"

# Constantes géométriques et d'échantillonnage (pas des seuils de qualité).
POINTS_DE_SURFACE = 1_000_000       # points répartis selon l'aire (au moins un par face)
SOUDURE_RELATIVE = 1e-6             # deux sommets plus proches qu'un millionième de la diagonale sont confondus
UV_ANISOTROPIE_DEGENEREE = 1e3      # l'image UV de la face est un segment au millième près
UV_TOLERANCE = 1e-5                 # au-delà de la précision du float32 près de 1, deux UV diffèrent vraiment
DECALAGE_COUTURE_TEXELS = 1.5       # à 1,5 texel du bord, une lecture bilinéaire ne touche que son propre îlot
# Les centres de texels testés sont décalés d'une quantité irrationnelle : une arête partagée par deux faces ne
# passe jamais exactement par un centre, qui serait sinon compté deux fois (faux recouvrement).
DECALAGE_TRAMAGE = ((np.sqrt(2.0) - 1.0) * 1e-3, (np.sqrt(3.0) - 1.0) * 1e-3)
CANDIDATS_PAR_LOT = 4_000_000
CANDIDATS_MAX = 300_000_000         # au-delà, l'espace UV est tramé sur une grille réduite (UV très répétées)
OCTAVES = 5                         # longueurs d'onde de 2 à 32 texels
METAL = 0.5                         # la métallicité est physiquement binaire : 0,5 sépare métal et diélectrique
# Le fond d'un atlas est fait de sa couleur de remplissage s'il en est la majorité absolue : en deçà, une autre
# couleur (ou un ensemble d'autres) occupe autant de fond qu'elle, et elle n'est plus « le » fond.
MAJORITE = 0.5

# Enroulements de l'échantillonneur glTF (wrapS / wrapT) ; la répétition est la valeur par défaut.
REPETITION, BORD, MIROIR = 10497, 33071, 33648
NOMS_ENROULEMENT = {REPETITION: "REPEAT", BORD: "CLAMP_TO_EDGE", MIROIR: "MIRRORED_REPEAT"}

DIRECTIONS = ("+X", "-X", "+Y", "-Y", "+Z", "-Z")
FACE, DOS, COTES = ("+Z",), ("-Z",), ("+X", "-X")

CARTES = {"couleur_de_base": ("pbrMetallicRoughness", "baseColorTexture"),
          "metal_rugosite": ("pbrMetallicRoughness", "metallicRoughnessTexture"),
          "normales": (None, "normalTexture"),
          "occlusion": (None, "occlusionTexture"),
          "emission": (None, "emissiveTexture")}
EXTENSIONS_SUIVIES = {"transmission": "KHR_materials_transmission", "volume": "KHR_materials_volume",
                      "ior": "KHR_materials_ior", "clearcoat": "KHR_materials_clearcoat",
                      "sheen": "KHR_materials_sheen", "unlit": "KHR_materials_unlit"}
COMPRESSIONS = ("KHR_draco_mesh_compression", "EXT_meshopt_compression")

# sRGB (IEC 61966-2-1) vers XYZ, illuminant D65.
_SRGB_VERS_XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],
                           [0.2126729, 0.7151522, 0.0721750],
                           [0.0193339, 0.1191920, 0.9503041]])
_BLANC_D65 = np.array([0.95047, 1.0, 1.08883])


# --------------------------------------------------------------------------------------------- lecture


@dataclass
class _Scene:
    """Triangles en repère monde, matériau de chaque face, et chaque jeu d'UV par sommet (NaN s'il manque)."""

    sommets: np.ndarray
    faces: np.ndarray
    materiau: np.ndarray
    uv: dict[int, np.ndarray]
    primitives: int
    limites: list[str] = field(default_factory=list)


def _motif_accesseur(gltf: dict, binaire: bytes, index: int) -> str | None:
    """Pourquoi un accesseur ne peut pas être lu tel quel dans le tampon du GLB (None s'il le peut)."""
    from monde import glb_lecture

    try:
        acc = gltf["accessors"][index]
        if "sparse" in acc:
            return "accesseur %d creux (sparse), non lu" % index
        if "bufferView" not in acc:
            return "accesseur %d sans tampon" % index
        vue = gltf["bufferViews"][acc["bufferView"]]
        composantes = glb_lecture.COMPOSANTES[acc["type"]]
        octets = np.dtype(glb_lecture.TYPES[acc["componentType"]]).itemsize
        nombre = int(acc["count"])
        debut_vue, longueur = int(vue.get("byteOffset", 0)), int(vue["byteLength"])
        pas = int(vue.get("byteStride") or composantes * octets)
        debut = int(acc.get("byteOffset", 0))
    except (KeyError, IndexError, TypeError, ValueError) as erreur:
        return "accesseur %d mal formé : %s: %s" % (index, type(erreur).__name__, erreur)
    if int(vue.get("buffer", 0)) != 0:
        return "accesseur %d rangé dans un tampon externe, non lu" % index
    if debut_vue + longueur > len(binaire):
        return "accesseur %d : sa vue finit à l'octet %d, le tampon n'en a que %d" % (index, debut_vue + longueur,
                                                                                      len(binaire))
    fin = debut + (pas * (nombre - 1) + composantes * octets if nombre > 0 else 0)
    if nombre < 0 or fin > longueur:
        return ("accesseur %d : %d éléments déclarés demandent %d octets, sa vue n'en a que %d"
                % (index, nombre, fin, longueur))
    return None


def _lire_scene(gltf: dict, binaire: bytes, rotation: np.ndarray | None) -> _Scene:
    from monde import glb_lecture

    limites: list[str] = []
    for nom in COMPRESSIONS:
        if nom in gltf.get("extensionsUsed", []):
            limites.append("géométrie compressée (%s) : ses primitives ne sont pas lues" % nom)
    prims = glb_lecture.primitives(gltf)
    jeux = sorted({int(c.split("_")[1]) for p in prims for c in p["attributs"] if c.startswith("TEXCOORD_")})
    sommets, faces, materiaux, decalage = [], [], [], 0
    uv: dict[int, list[np.ndarray]] = {k: [] for k in jeux}

    for rang, prim in enumerate(prims):
        brut = gltf["meshes"][prim["maillage"]]["primitives"][prim["primitive"]]
        if "POSITION" not in prim["attributs"]:
            continue
        if int(brut.get("mode", 4)) != 4:
            limites.append("primitive %d ignorée : mode de tracé %s (seuls les triangles sont mesurés)"
                           % (rang, brut.get("mode")))
            continue
        # Un accesseur sans tampon (compression, accesseur creux) se lirait comme des zéros, un accesseur plus
        # long que son tampon comme la mémoire voisine : ce serait une géométrie inventée.
        motif = _motif_accesseur(gltf, binaire, prim["attributs"]["POSITION"])
        if motif is None and "indices" in brut:
            motif = _motif_accesseur(gltf, binaire, brut["indices"])
        if motif is not None:
            limites.append("primitive %d ignorée : %s" % (rang, motif))
            continue
        p = glb_lecture.positions_monde(gltf, binaire, prim)
        if "indices" in brut:
            f = glb_lecture.accesseur(gltf, binaire, brut["indices"]).astype(np.int64).reshape(-1)
        else:
            f = np.arange(len(p), dtype=np.int64)
        f = f[: len(f) - len(f) % 3].reshape(-1, 3)
        if len(f) and int(f.max()) >= len(p):
            limites.append("primitive %d ignorée : l'indice %d désigne un sommet inexistant (%d sommets)"
                           % (rang, int(f.max()), len(p)))
            continue
        if not np.isfinite(p[f]).all():
            limites.append("primitive %d ignorée : des positions de ses triangles ne sont pas finies" % rang)
            continue
        if np.linalg.det(prim["matrice"][:3, :3]) < 0:
            f = f[:, ::-1]
        for k in jeux:
            cle = "TEXCOORD_%d" % k
            motif_uv = _motif_accesseur(gltf, binaire, prim["attributs"][cle]) if cle in prim["attributs"] else None
            if cle in prim["attributs"] and motif_uv is None:
                uv[k].append(glb_lecture.accesseur(gltf, binaire, prim["attributs"][cle])[:, :2])
            else:
                if motif_uv is not None:
                    limites.append("primitive %d : %s illisible (%s)" % (rang, cle, motif_uv))
                uv[k].append(np.full((len(p), 2), np.nan))
        sommets.append(p)
        faces.append(f + decalage)
        materiaux.append(np.full(len(f), -1 if prim["materiau"] is None else int(prim["materiau"]), np.int64))
        decalage += len(p)
    if not sommets:
        return _Scene(np.zeros((0, 3)), np.zeros((0, 3), np.int64), np.zeros(0, np.int64), {}, 0,
                      limites + ["aucun triangle lisible dans le fichier"])
    s = np.concatenate(sommets)
    if rotation is not None:
        s = s @ np.asarray(rotation, dtype=np.float64).T
    return _Scene(s, np.concatenate(faces), np.concatenate(materiaux),
                  {k: np.concatenate(v) for k, v in uv.items()}, len(sommets), limites)


# Mémoire vive des images décodées et de leurs CIELAB gardées à la fois. Au-delà, les moins récemment lues sont
# rendues et décodées à nouveau si une mesure les redemande : le décodage est déterministe, seul le temps change.
# Le 06/12/2026, un intérieur de 32 matériaux × 3 cartes à 8192² (96 images, 24 Gio d'octets RGBA et 25 Gio de
# CIELAB en float32) faisait tuer le banc à 30 Go ; 3 Gio tiennent trois images 8192² avec leur CIELAB.
BUDGET_IMAGES_OCTETS = 3 << 30


class _Images:
    """Décode les images du fichier (RGBA uint8) et leur CIELAB à la demande, dans un cache borné en octets
    (`BUDGET_IMAGES_OCTETS`, la moins récemment lue sort d'abord). Formes et motifs d'échec restent connus."""

    def __init__(self, gltf: dict, binaire: bytes, dossier: Path | None, budget: int = BUDGET_IMAGES_OCTETS):
        from collections import OrderedDict

        self.gltf, self.binaire, self.dossier = gltf, binaire, dossier
        self.budget = int(budget)
        self._cache: "OrderedDict[tuple[str, int], Any]" = OrderedDict()
        self._octets = 0
        self._formes: dict[int, tuple[int, int] | None] = {}
        self.decodages = 0

    def _garder(self, cle: tuple[str, int], valeur: Any, octets: int) -> None:
        self._cache[cle] = (valeur, octets)
        self._octets += octets
        while self._octets > self.budget and len(self._cache) > 1:
            _, (_, o) = self._cache.popitem(last=False)
            self._octets -= o

    def _lu(self, cle: tuple[str, int]) -> Any:
        valeur = self._cache[cle][0]
        self._cache.move_to_end(cle)
        return valeur

    def forme(self, image: int) -> tuple[int, int] | None:
        """(hauteur, largeur) de l'image, None si illisible ; décodée au plus une fois pour la connaître."""
        if image not in self._formes:
            self.rgba(image)
        return self._formes[image]

    def source(self, texture: int) -> int | None:
        tex = self.gltf.get("textures", [])[texture]
        if "source" in tex:
            return int(tex["source"])
        for ext in tex.get("extensions", {}).values():
            if isinstance(ext, dict) and "source" in ext:
                return int(ext["source"])
        return None

    def enroulement(self, texture: int) -> tuple[int, int]:
        """(wrapS, wrapT) de l'échantillonneur de la texture ; la répétition quand il n'y en a pas."""
        tex = self.gltf.get("textures", [])[texture]
        if tex.get("sampler") is None:
            return REPETITION, REPETITION
        echantillonneur = self.gltf.get("samplers", [])[int(tex["sampler"])]
        return int(echantillonneur.get("wrapS", REPETITION)), int(echantillonneur.get("wrapT", REPETITION))

    def rgba(self, image: int) -> tuple[np.ndarray | None, bool, str | None]:
        """(texels H×W×4, canal alpha présent, motif d'échec)."""
        cle = ("rgba", image)
        if cle in self._cache:
            return self._lu(cle)
        r = self._decoder(image)
        self.decodages += 1
        self._formes[image] = None if r[0] is None else tuple(r[0].shape[:2])
        self._garder(cle, r, 0 if r[0] is None else int(r[0].nbytes))
        return r

    def _decoder(self, image: int) -> tuple[np.ndarray | None, bool, str | None]:
        from PIL import Image

        Image.MAX_IMAGE_PIXELS = None
        desc = self.gltf.get("images", [])[image]
        try:
            if "bufferView" in desc:
                vue = self.gltf["bufferViews"][desc["bufferView"]]
                debut = vue.get("byteOffset", 0)
                if debut + vue["byteLength"] > len(self.binaire):
                    return None, False, "image %d : sa vue déborde du tampon binaire" % image
                donnees = bytes(self.binaire[debut:debut + vue["byteLength"]])
            elif str(desc.get("uri", "")).startswith("data:"):
                donnees = base64.b64decode(desc["uri"].split(",", 1)[1])
            elif "uri" in desc and self.dossier is not None:
                donnees = (self.dossier / desc["uri"]).read_bytes()
            else:
                return None, False, "image %d sans données" % image
            im = Image.open(io.BytesIO(donnees))
            im.load()
        except Exception as erreur:  # noqa: BLE001 - une image illisible est rapportée, pas remplacée
            return None, False, "image %d illisible : %s: %s" % (image, type(erreur).__name__, str(erreur)[:160])
        alpha = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
        return np.asarray(im.convert("RGBA")), alpha, None

    def lab(self, image: int) -> np.ndarray:
        cle = ("lab", image)
        if cle in self._cache:
            return self._lu(cle)
        lab = _lab(self.rgba(image)[0][..., :3])
        self._garder(cle, lab, int(lab.nbytes))
        return lab


def _lab(rgb: np.ndarray) -> np.ndarray:
    """CIELAB (D65) de texels sRGB 8 bits, par bandes de lignes pour ne pas multiplier les tampons."""
    c = np.arange(256) / 255.0
    lineaire = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(np.float32)
    matrice = (_SRGB_VERS_XYZ / _BLANC_D65[:, None]).T.astype(np.float32)
    sortie = np.empty(rgb.shape[:-1] + (3,), dtype=np.float32)
    plat_in, plat_out = rgb.reshape(-1, 3), sortie.reshape(-1, 3)
    pas = 1 << 21
    for debut in range(0, len(plat_in), pas):
        xyz = lineaire[plat_in[debut:debut + pas]] @ matrice
        f = np.where(xyz > (6 / 29) ** 3, np.cbrt(xyz), xyz / (3 * (6 / 29) ** 2) + 4 / 29)
        plat_out[debut:debut + pas, 0] = 116 * f[:, 1] - 16
        plat_out[debut:debut + pas, 1] = 500 * (f[:, 0] - f[:, 1])
        plat_out[debut:debut + pas, 2] = 200 * (f[:, 1] - f[:, 2])
    return sortie


def _transformation(info: dict) -> np.ndarray:
    """Matrice 3×3 de KHR_texture_transform (décalage · rotation · échelle), identité sans l'extension."""
    t = info.get("extensions", {}).get("KHR_texture_transform")
    if not t:
        return np.eye(3)
    ox, oy = t.get("offset", [0.0, 0.0])
    r = float(t.get("rotation", 0.0))
    sx, sy = t.get("scale", [1.0, 1.0])
    decalage = np.array([[1, 0, ox], [0, 1, oy], [0, 0, 1]], dtype=np.float64)
    rot = np.array([[np.cos(r), np.sin(r), 0], [-np.sin(r), np.cos(r), 0], [0, 0, 1]])
    return decalage @ rot @ np.diag([sx, sy, 1.0])


def _carte(materiau: dict, carte: str) -> dict | None:
    parent, cle = CARTES[carte]
    bloc = materiau.get(parent, {}) if parent else materiau
    return bloc.get(cle)


# --------------------------------------------------------------------------------------------- outils


def _quantiles(valeurs: np.ndarray, poids: np.ndarray, qs: tuple[float, ...]) -> list[float | None]:
    """Quantiles pondérés (par l'aire) : la valeur sous laquelle tombe la part q de la surface."""
    garde = np.isfinite(valeurs) & (poids > 0)
    if not garde.any():
        return [None for _ in qs]
    v, w = valeurs[garde], poids[garde]
    ordre = np.argsort(v)
    v, w = v[ordre], w[ordre]
    cumul = np.cumsum(w) - 0.5 * w
    cumul /= w.sum()
    return [float(np.interp(q, cumul, v)) for q in qs]


def _arrondi(v: float | None, n: int = 6) -> float | None:
    return None if v is None or not np.isfinite(v) else round(float(v), n)


def _rapport(numerateur: float | None, denominateur: float | None) -> float | None:
    if numerateur is None or denominateur is None or denominateur <= 0:
        return None
    return round(float(numerateur) / float(denominateur), 6)


def _correlation(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> float | None:
    sw = w.sum()
    if sw <= 0:
        return None
    mx, my = (w * x).sum() / sw, (w * y).sum() / sw
    vx, vy = (w * (x - mx) ** 2).sum() / sw, (w * (y - my) ** 2).sum() / sw
    if vx <= 1e-18 or vy <= 1e-18:
        return None
    return float((w * (x - mx) * (y - my)).sum() / sw / np.sqrt(vx * vy))


def _replier(indice: np.ndarray, n: int, mode: np.ndarray | int) -> np.ndarray:
    """Texel réellement lu pour un indice de texel non replié, selon l'enroulement glTF de l'axe."""
    mode = np.broadcast_to(np.asarray(mode), np.shape(indice))
    sortie = np.mod(indice, n)
    borne = mode == BORD
    if borne.any():
        sortie = np.where(borne, np.clip(indice, 0, n - 1), sortie)
    miroir = mode == MIROIR
    if miroir.any():
        m = np.mod(indice, 2 * n)
        sortie = np.where(miroir, np.where(m < n, m, 2 * n - 1 - m), sortie)
    return sortie


def _entiers(uv: np.ndarray, largeur: int, hauteur: int) -> tuple[np.ndarray, np.ndarray]:
    """Indice de texel non replié (convention glTF : v vers le bas de l'image)."""
    return (np.floor(uv[:, 0] * largeur).astype(np.int64), np.floor(uv[:, 1] * hauteur).astype(np.int64))


def _texel(uv: np.ndarray, largeur: int, hauteur: int, modes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Texel le plus proche tel que l'échantillonneur le lit ; `modes` : (wrapS, wrapT), par point ou commun."""
    modes = np.asarray(modes)
    x, y = _entiers(uv, largeur, hauteur)
    return _replier(x, largeur, modes[..., 0]), _replier(y, hauteur, modes[..., 1])


def _couverture(tri: np.ndarray, largeur: int, hauteur: int, modes: np.ndarray) -> tuple[np.ndarray, int]:
    """Nombre de faces dont l'image UV contient le centre de chaque texel (tramage barycentrique exact).

    `tri` : (F, 3, 2) en texels ; `modes` : (F, 2) enroulements de l'échantillonneur. Un centre hors de
    l'atlas est replié comme le viewer le lit. Une face compte au plus une fois par texel : une face qui
    déborde de l'atlas (répétée, en miroir ou écrasée sur le bord) ne se recouvre pas elle-même.
    Rend (compte de hauteur×largeur, facteur de réduction de la grille).
    """
    reduction = 1
    while True:
        l, h = max(1, largeur // reduction), max(1, hauteur // reduction)
        x = tri[..., 0] * (l / largeur) - 0.5 - DECALAGE_TRAMAGE[0]
        y = tri[..., 1] * (h / hauteur) - 0.5 - DECALAGE_TRAMAGE[1]
        x0, x1 = np.ceil(x.min(axis=1)).astype(np.int64), np.floor(x.max(axis=1)).astype(np.int64)
        y0, y1 = np.ceil(y.min(axis=1)).astype(np.int64), np.floor(y.max(axis=1)).astype(np.int64)
        larg = np.maximum(x1 - x0 + 1, 0)
        candidats = larg * np.maximum(y1 - y0 + 1, 0)
        if candidats.sum() <= CANDIDATS_MAX or (l == 1 and h == 1):
            break
        reduction *= 2
    aire2 = (y[:, 1] - y[:, 2]) * (x[:, 0] - x[:, 2]) + (x[:, 2] - x[:, 1]) * (y[:, 0] - y[:, 2])
    f = np.flatnonzero((candidats > 0) & (np.abs(aire2) > 1e-12))
    compte = np.zeros(l * h, dtype=np.int32)
    if len(f) == 0:
        return compte, reduction
    n_f = candidats[f]
    deborde = (x0 < 0) | (x1 >= l) | (y0 < 0) | (y1 >= h)
    bornes = np.searchsorted(np.cumsum(n_f), np.arange(0, n_f.sum() + CANDIDATS_PAR_LOT, CANDIDATS_PAR_LOT))
    bornes = np.unique(np.concatenate([[0], bornes, [len(f)]]))
    for debut, fin in zip(bornes[:-1], bornes[1:]):
        if fin <= debut:
            continue
        n = n_f[debut:fin]
        local = np.repeat(np.arange(debut, fin), n)
        rang = np.arange(len(local)) - np.repeat(np.cumsum(n) - n, n)
        g = f[local]
        px = x0[g] + rang % larg[g]
        py = y0[g] + rang // larg[g]
        l0 = ((y[g, 1] - y[g, 2]) * (px - x[g, 2]) + (x[g, 2] - x[g, 1]) * (py - y[g, 2])) / aire2[g]
        l1 = ((y[g, 2] - y[g, 0]) * (px - x[g, 2]) + (x[g, 0] - x[g, 2]) * (py - y[g, 2])) / aire2[g]
        dedans = (l0 >= 0) & (l1 >= 0) & (1.0 - l0 - l1 >= 0)
        g, px, py = g[dedans], px[dedans], py[dedans]
        pixel = _replier(py, h, modes[g, 1]) * l + _replier(px, l, modes[g, 0])
        hors = deborde[g]
        if hors.any():
            cle = np.unique(g[hors].astype(np.int64) * (l * h) + pixel[hors])
            pixel = np.concatenate([pixel[~hors], cle % (l * h)])
        compte += np.bincount(pixel, minlength=l * h).astype(np.int32)
    return compte, reduction


def _octaves(lab: np.ndarray, utilise: np.ndarray, octaves: int = OCTAVES) -> dict[str, Any]:
    """Part de la variance de couleur portée par chaque octave (ondelette de Haar), dans les blocs d'îlot."""
    h, w = utilise.shape
    niveaux = int(min(octaves, np.floor(np.log2(max(min(h, w), 1)))))
    if niveaux < 1:
        return {"mesurable": False, "motif": "texture trop petite pour une octave"}
    cote = 1 << niveaux
    h, w = h - h % cote, w - w % cote
    a = lab[:h, :w].astype(np.float32)
    m = utilise[:h, :w]
    energies, blocs = [], []
    for _ in range(niveaux):
        hh, ww = a.shape[0] // 2, a.shape[1] // 2
        b = a.reshape(hh, 2, ww, 2, 3)
        parent = b.mean(axis=(1, 3))
        mb = m.reshape(hh, 2, ww, 2).all(axis=(1, 3))
        # Haar est orthogonale : la somme des énergies par texel de chaque octave reconstitue la variance.
        detail = ((b - parent[:, None, :, None, :]) ** 2).sum(axis=(1, 3, 4))
        n = int(mb.sum())
        energies.append(float(detail[mb].mean()) / 4.0 if n else np.nan)
        blocs.append(n)
        a, m = parent, mb
    e = np.asarray(energies)
    if not np.isfinite(e[0]) or blocs[0] == 0:
        return {"mesurable": False, "motif": "aucun bloc de 2×2 texels entièrement dans un îlot"}
    utiles = np.isfinite(e)
    total = float(e[utiles].sum())
    if total <= 0:
        return {"mesurable": False, "motif": "albédo uniforme dans les îlots : aucune variance à répartir"}
    parts = np.where(utiles, e / total, np.nan)
    cumul = np.cumsum(np.nan_to_num(parts))
    mediane = int(np.searchsorted(cumul, 0.5))
    return {"mesurable": True,
            "part_octave_la_plus_fine": _arrondi(parts[0]),
            "longueur_d_onde_mediane_texels": int(2 ** (mediane + 1)),
            "octaves": [{"longueur_d_onde_texels": int(2 ** (k + 1)), "part": _arrondi(parts[k]),
                         "blocs": blocs[k]} for k in range(niveaux)],
            "_energies": e, "_blocs": np.asarray(blocs)}


# --------------------------------------------------------------------------------------------- mesure


def mesurer(source: str | Path, rotation: np.ndarray | None = None,
            points_de_surface: int = POINTS_DE_SURFACE) -> dict[str, Any]:
    """Mesure la matière et la texture d'un GLB. Rend un dictionnaire sérialisable."""
    from monde import glb_lecture

    chemin = Path(source)
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(chemin), "limites": []}
    if chemin.suffix.lower() != ".glb":
        rapport.update({"mesurable": False, "motif": "seul un GLB porte ses matériaux et ses textures en un fichier"})
        return rapport
    try:
        gltf, binaire = glb_lecture.lire(chemin)
    except Exception as erreur:  # noqa: BLE001 - un fichier illisible est un échec mesuré, pas un succès
        rapport.update({"mesurable": False, "motif": "GLB illisible : %s: %s" % (type(erreur).__name__, erreur)})
        return rapport
    scene = _lire_scene(gltf, binaire, rotation)
    rapport["limites"].extend(scene.limites)
    images = _Images(gltf, binaire, chemin.parent)
    rapport["materiaux"] = _materiaux(gltf, images, scene)
    if len(scene.faces) == 0:
        rapport.update({"mesurable": False, "motif": "aucun triangle mesurable dans le fichier"})
        return rapport

    tri = scene.sommets[scene.faces]
    croix = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    aire = 0.5 * np.linalg.norm(croix, axis=1)
    normale = croix / np.maximum(2.0 * aire, 1e-300)[:, None]
    axe = np.argmax(np.abs(normale), axis=1)
    direction = 2 * axe + (normale[np.arange(len(axe)), axe] < 0)
    aire_totale = float(aire.sum())
    if not np.isfinite(aire_totale):
        rapport.update({"mesurable": False, "motif": "aire de surface non finie (coordonnées hors du flottant)"})
        return rapport
    if aire_totale <= 0:
        rapport.update({"mesurable": False, "motif": "toutes les faces sont d'aire nulle"})
        return rapport
    rapport.update({"faces": int(len(scene.faces)), "aire": _arrondi(aire_totale, 9),
                    "directions_part_aire": {d: _arrondi(float(aire[direction == i].sum()) / aire_totale)
                                             for i, d in enumerate(DIRECTIONS)}})

    # Chaque face lit chaque carte de son matériau avec son jeu d'UV et sa transformation.
    def carte_par_face(carte: str) -> dict[str, Any]:
        image = np.full(len(scene.faces), -1, np.int64)
        uv = np.full((len(scene.faces), 3, 2), np.nan)
        reglage = np.full(len(scene.faces), np.nan)
        modes = np.full((len(scene.faces), 2), REPETITION, np.int64)
        for m in np.unique(scene.materiau):
            if m < 0:
                continue
            info = _carte(gltf["materials"][m], carte)
            if not info:
                continue
            src = images.source(int(info["index"]))
            jeu = int(info.get("extensions", {}).get("KHR_texture_transform", {}).get("texCoord",
                                                                                      info.get("texCoord", 0)))
            sel = scene.materiau == m
            if src is None or images.rgba(src)[0] is None or jeu not in scene.uv:
                # Ses faces sont comptées sans cette carte, et le rapport le dit avec la part d'aire touchée.
                rapport["limites"].append("matériau %d : carte %s %s ; %.4f de l'aire mesurée sans elle"
                                          % (m, carte, "sans jeu TEXCOORD_%d" % jeu if src is not None
                                             and images.rgba(src)[0] is not None else "sans image lisible",
                                             float(aire[sel].sum()) / aire_totale))
                continue
            brut = scene.uv[jeu][scene.faces[sel]]
            t = _transformation(info)
            uv[sel] = brut @ t[:2, :2].T + t[:2, 2]
            image[sel] = src
            reglage[sel] = float(info.get("scale", info.get("strength", 1.0)))
            modes[sel] = images.enroulement(int(info["index"]))
        sans_uv = (image >= 0) & ~np.isfinite(uv).all(axis=(1, 2))
        if sans_uv.any():
            rapport["limites"].append("carte %s : %.4f de l'aire sur des primitives sans coordonnées de texture"
                                      % (carte, float(aire[sans_uv].sum()) / aire_totale))
        image[sans_uv] = -1
        return {"image": image, "uv": uv, "reglage": reglage, "modes": modes}

    base = carte_par_face("couleur_de_base")
    texturee = base["image"] >= 0
    taille = np.zeros((len(scene.faces), 2))
    for src in np.unique(base["image"][texturee]):
        h, w = images.forme(int(src))
        taille[base["image"] == src] = (w, h)

    # Points de surface : au moins un par face, poids = part de l'aire de sa face. Leurs coordonnées
    # barycentriques servent à lire chaque carte avec son propre jeu d'UV.
    nombre = np.maximum(1, np.ceil(aire / aire_totale * points_de_surface)).astype(np.int64)
    identite = np.broadcast_to(np.eye(3), (len(scene.faces), 3, 3))
    face_point, barycentre = _points_sur_faces(identite, nombre)
    poids = (aire / nombre)[face_point]

    def uv_points(carte: dict[str, Any]) -> np.ndarray:
        return np.einsum("pk,pkj->pj", barycentre, np.nan_to_num(carte["uv"][face_point]))

    uv_point = uv_points(base)
    jacobien = _jacobien(tri, base["uv"], taille, texturee)
    rapport["densite_texels"], rapport["etirement"] = _densite_et_etirement(
        jacobien, aire, direction, texturee, base, rapport["limites"])
    peinture, nettete, resolution, recouvrement = _peinture_nettete(
        images, base, texturee, face_point, uv_point, poids, jacobien["densite"], direction)
    rapport["peinture"], rapport["nettete"], rapport["resolution_effective"] = peinture, nettete, resolution
    if rapport["etirement"].get("mesurable"):
        rapport["etirement"]["recouvrement"] = recouvrement
    rapport["coutures"] = _coutures(scene, tri, normale, aire, base, carte_par_face("normales"), images)
    rapport["eclairage_cuit"] = _eclairage_cuit(images, base, face_point, uv_point, poids, normale)
    metal_rugosite = carte_par_face("metal_rugosite")
    rapport["variation_matiere"] = _variation_matiere(gltf, scene, images, metal_rugosite, face_point,
                                                      uv_points(metal_rugosite), poids)
    rapport["definitions"] = {
        "directions": "axe dominant de la normale géométrique ; +Z face, -Z dos, ±X côtés, ±Y dessus/dessous",
        "densite": "√(aire de la face en texels / aire de la face), texels par unité de longueur du fichier",
        "anisotropie": "σ1/σ2 du jacobien surface → texels ; dégénérée au-delà de %g" % UV_ANISOTROPIE_DEGENEREE,
        "rapport_des_axes": "médiane (par l'aire) de |∇v| / |∇u| en texels : 1 pour des texels carrés sur la "
                            "surface ; « hors axes » = l'anisotropie une fois ce rapport ramené à 1",
        "non_peint": "texel de la couleur exacte la plus fréquente parmi les texels qu'aucune face n'utilise, "
                     "définie seulement si elle couvre plus de %.0f %% des texels libres ET plus de %.0f %% de "
                     "ceux dont le texel d'îlot le plus proche porte une autre couleur (sinon : fond dilaté)"
                     % (100 * MAJORITE, 100 * MAJORITE),
        "nettete": "ΔE CIELAB par texel, ½(‖f(x+1)−f(x)‖ + ‖f(x)−f(x−1)‖) sur chaque axe, voisins lus selon "
                   "l'enroulement de l'échantillonneur et tous dans l'îlot, × densité",
        "resolution_effective": "part de la variance de couleur (Haar) par octave, blocs entièrement dans un îlot",
        "coutures": "ΔE CIE76 lu à %.1f texel de part et d'autre d'une arête dont les deux faces ont des UV "
                    "différentes (sommets à moins de %g de la diagonale confondus) ; angle entre les normales "
                    "perturbées par la carte, la seconde ramenée dans le plan de la première par rotation "
                    "autour de l'arête ; pondéré par la longueur" % (DECALAGE_COUTURE_TEXELS, SOUDURE_RELATIVE),
        "eclairage_cuit": "corrélation pondérée par l'aire entre L* de l'albédo et la normale (indicatif)",
        "metallique": "métallicité > %.1f (frontière métal / diélectrique)" % METAL}
    sections = ("densite_texels", "etirement", "peinture", "nettete", "coutures")
    if any(rapport[s].get("mesurable") for s in sections):
        rapport["mesurable"] = True
    else:
        # L'inventaire et la matière restent rapportés, mais le fichier n'a rien de mesurable en texture.
        rapport["mesurable"] = False
        rapport["motif"] = "aucune grandeur de texture n'est mesurable : %s" % rapport["densite_texels"].get(
            "motif", rapport["peinture"].get("motif"))
    return rapport


def _materiaux(gltf: dict, images: _Images, scene: _Scene) -> dict[str, Any]:
    textures = []
    for i in range(len(gltf.get("textures", []))):
        src = images.source(i)
        entree: dict[str, Any] = {"texture": i, "image": src,
                                  "enroulement": [NOMS_ENROULEMENT.get(m, str(m)) for m in images.enroulement(i)]}
        if src is None:
            entree.update({"lisible": False, "motif": "texture sans source d'image décodable"})
        else:
            rgba, alpha, motif = images.rgba(src)
            if rgba is None:
                entree.update({"lisible": False, "motif": motif})
            else:
                entree.update({"lisible": True, "largeur": int(rgba.shape[1]), "hauteur": int(rgba.shape[0]),
                               "alpha": bool(alpha),
                               "type": gltf["images"][src].get("mimeType")})
        textures.append(entree)
    utilises = sorted(int(m) for m in np.unique(scene.materiau) if m >= 0) if len(scene.materiau) else []
    # Part de la surface portée par chaque matériau : une propriété de matière (transmission, métal) n'existe
    # sur l'objet qu'à hauteur de l'aire qui la porte.
    tri = scene.sommets[scene.faces] if len(scene.faces) else np.zeros((0, 3, 3))
    aire_faces = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    aire_totale = float(aire_faces.sum())
    part = {m: (float(aire_faces[scene.materiau == m].sum()) / aire_totale if aire_totale > 0 else 0.0)
            for m in utilises}
    detail = []
    for m in utilises:
        mat = gltf["materials"][m]
        pbr = mat.get("pbrMetallicRoughness", {})
        cartes = {}
        for carte in CARTES:
            info = _carte(mat, carte)
            cartes[carte] = None if not info else {"texture": int(info["index"]),
                                                   "jeu_uv": int(info.get("texCoord", 0))}
        exts = sorted(mat.get("extensions", {}))
        detail.append({"materiau": m, "part_aire": round(part[m], 6), "cartes": cartes,
                       "extensions": exts,
                       **{nom: cle in exts for nom, cle in EXTENSIONS_SUIVIES.items()},
                       "facteur_couleur": [round(float(v), 4) for v in pbr.get("baseColorFactor", [1, 1, 1, 1])],
                       "facteur_rugosite": float(pbr.get("roughnessFactor", 1.0)),
                       "facteur_metal": float(pbr.get("metallicFactor", 1.0)),
                       "facteur_emission": [float(v) for v in mat.get("emissiveFactor", [0, 0, 0])],
                       "alpha": mat.get("alphaMode", "OPAQUE"), "double_face": bool(mat.get("doubleSided", False))})
    transmissive = sum(d["part_aire"] for d in detail if d["transmission"])
    return {"primitives": int(scene.primitives), "materiaux_declares": len(gltf.get("materials", [])),
            "materiaux_utilises": len(utilises),
            "part_aire_transmissive": round(transmissive, 6),
            "part_aire_transmissive_avec_volume": round(sum(d["part_aire"] for d in detail
                                                            if d["transmission"] and d["volume"]), 6),
            "part_aire_opaque": round(sum(d["part_aire"] for d in detail
                                          if not d["transmission"] and d["alpha"] != "BLEND"), 6),
            "faces_sans_materiau": int((scene.materiau < 0).sum()),
            "extensions_du_fichier": sorted(gltf.get("extensionsUsed", [])),
            "textures": textures, "detail": detail}


def _jacobien(tri: np.ndarray, uv: np.ndarray, taille: np.ndarray, texturee: np.ndarray) -> dict[str, np.ndarray]:
    """Valeurs singulières du jacobien surface → texels de chaque face (texels par unité de longueur)."""
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    l1 = np.linalg.norm(e1, axis=1)
    a = e1 / np.maximum(l1, 1e-300)[:, None]
    x2 = (e2 * a).sum(axis=1)
    y2 = np.linalg.norm(e2 - x2[:, None] * a, axis=1)
    t = np.where(texturee[:, None, None], np.nan_to_num(uv), 0.0) * taille[:, None, :]
    du1, dv1 = t[:, 1, 0] - t[:, 0, 0], t[:, 1, 1] - t[:, 0, 1]
    du2, dv2 = t[:, 2, 0] - t[:, 0, 0], t[:, 2, 1] - t[:, 0, 1]
    # J = [Δtexels] · [Δsurface locale]⁻¹, la base locale étant triangulaire supérieure (l1, x2 ; 0, y2).
    # Une face d'aire nulle donne ici des infinis : elle est écartée par `valide`, sans valeur inventée.
    with np.errstate(divide="ignore", invalid="ignore"):
        j00 = du1 / l1
        j10 = dv1 / l1
        j01 = (du2 - j00 * x2) / y2
        j11 = (dv2 - j10 * x2) / y2
        e, f = 0.5 * (j00 + j11), 0.5 * (j00 - j11)
        g, h = 0.5 * (j10 + j01), 0.5 * (j10 - j01)
        q, r = np.hypot(e, h), np.hypot(f, g)
        s1, s2 = q + r, np.abs(q - r)
        anisotropie = s1 / s2
        # Gradients de u et de v (en texels par unité de longueur) : |∇u|², |∇v|² et leur produit scalaire.
        gu, gv, guv = j00 * j00 + j01 * j01, j10 * j10 + j11 * j11, j00 * j10 + j01 * j11
    valide = texturee & (l1 > 0) & (y2 > 0) & np.isfinite(s1)
    degeneree = valide & ~(anisotropie < UV_ANISOTROPIE_DEGENEREE)
    mesurable = valide & ~degeneree
    return {"densite": np.where(valide, np.sqrt(s1 * s2), np.nan),
            "anisotropie": np.where(mesurable, anisotropie, np.nan),
            "degeneree": degeneree, "valide": valide,
            "gu": np.where(mesurable, gu, np.nan), "gv": np.where(mesurable, gv, np.nan),
            "guv": np.where(mesurable, guv, np.nan)}


def _axes(jac: dict[str, np.ndarray], aire: np.ndarray) -> dict[str, float | None]:
    """Rapport des axes de la texture, et l'étirement qui reste une fois ce rapport retiré.

    Sur un dépliage sans étirement dont l'atlas a été écrasé le long d'un axe (atlas non carré cuit dans une
    texture carrée), |∇v| / |∇u| vaut le même nombre sur chaque face : la médiane pondérée par l'aire le donne.
    L'étirement « hors axes » est celui qu'on mesurerait après avoir ramené ce rapport à 1 : il sépare un atlas
    écrasé d'un seul tenant (rapport loin de 1, hors axes proche de 1) d'un dépliage étiré localement.
    """
    gu, gv, guv = jac["gu"], jac["gv"], jac["guv"]
    with np.errstate(divide="ignore", invalid="ignore"):
        logs = 0.5 * np.log(gv / gu)
    mediane = _quantiles(logs, aire, (0.5,))[0]
    if mediane is None:
        return {"rapport_des_axes": None, "anisotropie_mediane_hors_axes": None, "anisotropie_p95_hors_axes": None}
    k = float(np.exp(mediane))
    with np.errstate(divide="ignore", invalid="ignore"):
        m, d = 0.5 * (gu + gv / (k * k)), 0.5 * (gu - gv / (k * k))
        ecart = np.sqrt(d * d + (guv / k) ** 2)
        hors = np.sqrt((m + ecart) / (m - ecart))
    hors = np.where(np.isfinite(hors) & (hors < UV_ANISOTROPIE_DEGENEREE), hors, np.nan)
    am, a95 = _quantiles(hors, aire, (0.5, 0.95))
    return {"rapport_des_axes": k, "anisotropie_mediane_hors_axes": am, "anisotropie_p95_hors_axes": a95}


def _stats_direction(valeurs: np.ndarray, poids: np.ndarray, direction: np.ndarray,
                     qs: tuple[float, ...], noms: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    sortie = {}
    for i, d in enumerate(DIRECTIONS):
        sel = direction == i
        q = _quantiles(valeurs[sel], poids[sel], qs)
        sortie[d] = {nom: _arrondi(v) for nom, v in zip(noms, q)}
        sortie[d]["part_aire_mesuree"] = _arrondi(float(poids[sel & np.isfinite(valeurs)].sum())
                                                  / max(float(poids[sel].sum()), 1e-300)) if sel.any() else None
    return sortie


def _groupe(valeurs: np.ndarray, poids: np.ndarray, direction: np.ndarray, noms: tuple[str, ...],
            q: float = 0.5) -> float | None:
    sel = np.isin(direction, [DIRECTIONS.index(n) for n in noms])
    return _quantiles(valeurs[sel], poids[sel], (q,))[0]


def _densite_et_etirement(jac: dict[str, np.ndarray], aire: np.ndarray, direction: np.ndarray,
                          texturee: np.ndarray, base: dict[str, Any],
                          limites: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    part_texturee = float(aire[texturee].sum() / aire.sum())
    if not texturee.any():
        motif = "aucune face ne porte de texture de couleur de base lisible avec ses UV"
        return ({"mesurable": False, "motif": motif, "part_aire_texturee": 0.0},
                {"mesurable": False, "motif": motif})
    d = jac["densite"]
    m, p5, p95 = _quantiles(d, aire, (0.5, 0.05, 0.95))
    face, dos, cotes = (_groupe(d, aire, direction, g) for g in (FACE, DOS, COTES))
    densite = {"mesurable": True, "part_aire_texturee": _arrondi(part_texturee),
               "mediane": _arrondi(m), "p5": _arrondi(p5), "p95": _arrondi(p95),
               "rapport_dos_sur_face": _rapport(dos, face), "rapport_cotes_sur_face": _rapport(cotes, face),
               "par_direction": _stats_direction(d, aire, direction, (0.5, 0.05, 0.95), ("mediane", "p5", "p95"))}
    if face is None:
        limites.append("aucune face texturée tournée vers +Z : les rapports à la face ne sont pas définis")

    a = jac["anisotropie"]
    am, a95 = _quantiles(a, aire, (0.5, 0.95))
    aire_t = float(aire[texturee].sum())
    uv = base["uv"]
    hors = texturee & ((uv < -UV_TOLERANCE) | (uv > 1 + UV_TOLERANCE)).any(axis=(1, 2))
    axes = _axes(jac, aire)
    etirement = {"mesurable": True, "anisotropie_mediane": _arrondi(am), "anisotropie_p95": _arrondi(a95),
                 # un atlas écrasé d'un seul tenant le long d'un axe se lit ici, pas dans l'étirement local
                 "rapport_des_axes": _arrondi(axes["rapport_des_axes"]),
                 "anisotropie_mediane_hors_axes": _arrondi(axes["anisotropie_mediane_hors_axes"]),
                 "anisotropie_p95_hors_axes": _arrondi(axes["anisotropie_p95_hors_axes"]),
                 "anisotropie_mediane_dos": _arrondi(_groupe(a, aire, direction, DOS)),
                 "anisotropie_mediane_face": _arrondi(_groupe(a, aire, direction, FACE)),
                 "part_aire_uv_degenerees": _arrondi(float(aire[jac["degeneree"]].sum()) / aire_t),
                 "part_aire_uv_hors_unite": _arrondi(float(aire[hors].sum()) / aire_t),
                 "par_direction": _stats_direction(a, aire, direction, (0.5, 0.95), ("mediane", "p95"))}
    return densite, etirement


def _remplissage(texels: np.ndarray, utilise: np.ndarray) -> tuple[np.uint32 | None, dict[str, Any] | None]:
    """Couleur de remplissage de l'atlas (RGBA en entier de 32 bits), ou None avec le motif de son absence.

    Le candidat est la couleur exacte la plus fréquente des texels libres. Il n'est le remplissage que si le fond
    en est fait : majorité absolue des texels libres, ET majorité absolue de ceux dont le texel d'îlot le plus
    proche porte une autre couleur. Un fond dilaté recopie le bord des îlots : là où ce bord a une autre couleur,
    le fond l'a aussi, et le candidat n'est qu'une couleur peinte du bord.
    """
    libres_masque = ~utilise
    libres = texels[libres_masque]
    if len(libres) == 0:
        return None, None
    valeurs, effectifs = np.unique(libres, return_counts=True)
    rang = int(np.argmax(effectifs))
    candidat = valeurs[rang]
    part_libres = float(effectifs[rang]) / len(libres)
    del valeurs, effectifs
    entree: dict[str, Any] = {"rgba": [int(v) for v in np.array([candidat], dtype=np.uint32).view(np.uint8)],
                              "part_des_texels_libres": _arrondi(part_libres), "texels_libres": int(len(libres))}
    if part_libres <= MAJORITE:
        entree["motif"] = ("la couleur la plus fréquente des texels libres n'en couvre que %.4f : le fond n'a pas "
                           "de couleur de remplissage (dilaté ou peint)" % part_libres)
        return None, entree
    from scipy import ndimage

    plus_proche = ndimage.distance_transform_edt(libres_masque, return_distances=False, return_indices=True)
    voisin = texels[plus_proche[0][libres_masque], plus_proche[1][libres_masque]]
    del plus_proche
    autre = voisin != candidat
    del voisin
    if not autre.any():
        entree["motif"] = ("le bord des îlots porte partout la couleur du fond : remplissage et dilatation des "
                           "îlots sont indiscernables")
        return None, entree
    independance = float((libres[autre] == candidat).mean())
    entree["part_du_fond_face_a_un_bord_d_autre_couleur"] = _arrondi(independance)
    entree["texels_libres_face_a_un_bord_d_autre_couleur"] = int(autre.sum())
    if independance <= MAJORITE:
        entree["motif"] = ("le fond recopie le bord des îlots (dilatation) : face à un bord d'une autre couleur, "
                           "seuls %.4f des texels libres portent le candidat" % independance)
        return None, entree
    return candidat, entree


def _peinture_nettete(images: _Images, base: dict[str, Any], texturee: np.ndarray, face_point: np.ndarray,
                      uv_point: np.ndarray, poids: np.ndarray, densite: np.ndarray,
                      direction: np.ndarray) -> tuple[dict, dict, dict, dict]:
    n = len(face_point)
    non_peint = np.full(n, np.nan)
    noir = np.full(n, np.nan)
    transparent = np.full(n, np.nan)
    gradient = np.full(n, np.nan)
    motifs: list[str] = []
    recouvrements, couleurs, octaves = [], [], []
    image_point = base["image"][face_point]
    for src in np.unique(base["image"][texturee]):
        src = int(src)
        rgba, alpha, _ = images.rgba(src)
        h, w = rgba.shape[:2]
        faces_img = np.flatnonzero(base["image"] == src)
        compte, reduction = _couverture(base["uv"][faces_img] * (w, h), w, h, base["modes"][faces_img])
        if reduction > 1:
            hr, wr = max(1, h // reduction), max(1, w // reduction)
            grille = compte.reshape(hr, wr)
            yi = np.minimum(np.arange(h) * hr // h, hr - 1)
            xi = np.minimum(np.arange(w) * wr // w, wr - 1)
            compte_plein = grille[np.ix_(yi, xi)]
        else:
            compte_plein = compte.reshape(h, w)
        couverts = int((compte > 0).sum())
        recouvrements.append({"image": src, "largeur": w, "hauteur": h, "reduction_de_grille": reduction,
                              "texels_couverts": couverts, "texels_multiples": int((compte > 1).sum()),
                              "texels": int(compte.size)})
        sel = np.flatnonzero(image_point == src)
        modes = base["modes"][face_point[sel]]
        xe, ye = _entiers(uv_point[sel], w, h)
        x, y = _replier(xe, w, modes[:, 0]), _replier(ye, h, modes[:, 1])
        # Une face trop petite pour contenir un centre de texel en utilise quand même un : celui de ses points.
        utilise = compte_plein > 0
        utilise[y, x] = True
        del compte_plein

        # Une couleur RGBA tient dans un entier de 32 bits : l'égalité exacte se compte sans copie de l'atlas.
        texels = np.ascontiguousarray(rgba).reshape(-1, 4).view(np.uint32).reshape(h, w)
        remplissage, entree = _remplissage(texels, utilise)
        if entree is not None:
            entree["image"] = src
            couleurs.append(entree)
        if remplissage is not None:
            non_peint[sel] = texels[y, x] == remplissage
        else:
            motifs.append("image %d : %s" % (src, entree["motif"] if entree is not None else
                                             "aucun texel inutilisé, la couleur de remplissage n'est pas définie"))
        del texels
        noir[sel] = (rgba[y, x, :3] == 0).all(axis=1)
        transparent[sel] = (rgba[y, x, 3] == 0) if alpha else 0.0

        lab = images.lab(src)
        # Variation totale locale sur chaque axe : écart moyen aux deux voisins, lus comme le viewer les lit.
        # Les quatre voisins doivent appartenir à l'îlot, sans quoi la mesure lirait le saut vers le fond de
        # l'atlas et non la texture.
        xg, xd = _replier(xe - 1, w, modes[:, 0]), _replier(xe + 1, w, modes[:, 0])
        yh, yb = _replier(ye - 1, h, modes[:, 1]), _replier(ye + 1, h, modes[:, 1])
        interieur = utilise[y, xg] & utilise[y, xd] & utilise[yh, x] & utilise[yb, x]
        centre = lab[y, x].astype(np.float64)

        def ecart(yy: np.ndarray, xx: np.ndarray) -> np.ndarray:
            return np.linalg.norm(lab[yy, xx].astype(np.float64) - centre, axis=1)

        gx = 0.5 * (ecart(y, xd) + ecart(y, xg))
        gy = 0.5 * (ecart(yb, x) + ecart(yh, x))
        del centre
        gradient[sel] = np.where(interieur, np.hypot(gx, gy) * densite[face_point[sel]], np.nan)
        o = _octaves(lab, utilise)
        o["image"] = src
        octaves.append(o)
        del utilise

    dir_point = direction[face_point]
    a_texture = image_point >= 0
    peinture: dict[str, Any]
    if not a_texture.any():
        motif = "aucune face ne porte de texture de couleur de base lisible"
        vide = {"mesurable": False, "motif": motif}
        return vide, dict(vide), dict(vide), dict(vide)

    def part(valeurs: np.ndarray, masque: np.ndarray) -> float | None:
        sel = masque & np.isfinite(valeurs)
        return _arrondi(float((poids[sel] * valeurs[sel]).sum() / poids[sel].sum())) if sel.any() else None

    if np.isfinite(non_peint[a_texture]).any():
        peinture = {"mesurable": True, "part_non_peinte": part(non_peint, a_texture),
                    "part_aire_mesuree": part(np.isfinite(non_peint).astype(np.float64), a_texture),
                    "par_direction": {d: part(non_peint, a_texture & (dir_point == i))
                                      for i, d in enumerate(DIRECTIONS)},
                    "couleur_de_remplissage": couleurs}
    else:
        peinture = {"mesurable": False,
                    "motif": "couleur de remplissage indéfinie : " + ("; ".join(motifs) or "aucun atlas lu"),
                    "candidats": couleurs}
    if motifs:
        peinture["motifs"] = motifs
    peinture["part_noire"] = part(noir, a_texture)
    peinture["part_transparente"] = part(transparent, a_texture)

    def rms(masque: np.ndarray) -> float | None:
        sel = masque & np.isfinite(gradient)
        return float(np.sqrt((poids[sel] * gradient[sel] ** 2).sum() / poids[sel].sum())) if sel.any() else None

    if np.isfinite(gradient).any():
        groupe = lambda noms: rms(a_texture & np.isin(dir_point, [DIRECTIONS.index(n) for n in noms]))  # noqa: E731
        face, dos, cotes = groupe(FACE), groupe(DOS), groupe(COTES)
        nettete = {"mesurable": True, "unite": "ΔE CIELAB par unité de longueur du fichier",
                   "rms": _arrondi(rms(a_texture), 4),
                   "mediane": _arrondi(_quantiles(gradient, poids, (0.5,))[0], 4),
                   "rapport_dos_sur_face": _rapport(dos, face), "rapport_cotes_sur_face": _rapport(cotes, face),
                   "part_aire_mesuree": part(np.isfinite(gradient).astype(np.float64), a_texture),
                   "par_direction": {d: {"rms": _arrondi(rms(a_texture & (dir_point == i)), 4),
                                         "mediane": _arrondi(_quantiles(gradient[dir_point == i],
                                                                        poids[dir_point == i], (0.5,))[0], 4)}
                                     for i, d in enumerate(DIRECTIONS)}}
    else:
        nettete = {"mesurable": False, "motif": "aucun point de surface sur un texel dont les voisins sont dans l'îlot"}

    lisibles = [o for o in octaves if o["mesurable"]]
    if lisibles:
        # Plusieurs atlas : l'énergie de chaque octave se cumule, pondérée par le nombre de blocs mesurés.
        k = min(len(o["_energies"]) for o in lisibles)
        somme = np.zeros(k)
        poids_o = np.zeros(k)
        for o in lisibles:
            e, b = o["_energies"][:k], o["_blocs"][:k]
            somme += np.where(b > 0, np.nan_to_num(e) * b, 0.0)
            poids_o += b
        e = np.where(poids_o > 0, somme / np.maximum(poids_o, 1), np.nan)
        parts = e / np.nansum(e)
        cumul = np.cumsum(np.nan_to_num(parts))
        resolution = {"mesurable": True, "part_octave_la_plus_fine": _arrondi(parts[0]),
                      "longueur_d_onde_mediane_texels": int(2 ** (int(np.searchsorted(cumul, 0.5)) + 1)),
                      "octaves": [{"longueur_d_onde_texels": int(2 ** (i + 1)), "part": _arrondi(parts[i]),
                                   "blocs": int(poids_o[i])} for i in range(k)]}
    else:
        resolution = {"mesurable": False, "motif": "; ".join(o.get("motif", "") for o in octaves)}

    couverts = sum(r["texels_couverts"] for r in recouvrements)
    recouvrement = {"mesurable": couverts > 0,
                    "part_de_l_espace_couvert": _arrondi(sum(r["texels_multiples"] for r in recouvrements)
                                                         / couverts) if couverts else None,
                    "couverture_de_l_atlas": _arrondi(couverts / max(sum(r["texels"] for r in recouvrements), 1)),
                    "atlas": recouvrements}
    if not couverts:
        recouvrement["motif"] = "aucune face ne contient de centre de texel"
    return peinture, nettete, resolution, recouvrement


def _repere_tangent(tri: np.ndarray, uv: np.ndarray, normale: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Tangente et bitangente monde de chaque face (convention glTF : +Y de la carte = v décroissant)."""
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    d1, d2 = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    with np.errstate(divide="ignore", invalid="ignore"):
        dpdu = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) / det[:, None]
        dpdv = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) / det[:, None]
        t = dpdu - (dpdu * normale).sum(axis=1, keepdims=True) * normale
        t /= np.linalg.norm(t, axis=1, keepdims=True)
        b = np.cross(normale, t)
        b *= np.sign((b * -dpdv).sum(axis=1))[:, None]
    # Une face aux UV dégénérées n'a pas de repère tangent : NaN, et l'angle de ses échantillons n'est pas compté.
    return t, b


def _souder(sommets: np.ndarray) -> np.ndarray:
    """Étiquette commune des sommets plus proches qu'un millionième de la diagonale (distance réelle).

    Une grille d'arrondi séparerait deux sommets distants d'un dixième de sa maille s'ils tombent de part et
    d'autre d'une frontière : les doublons d'une couture qui ont traversé une matrice ou une conversion
    d'unité ne sont plus identiques au bit près. La confusion est transitive (composantes connexes du graphe
    des paires proches).
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    uniques, inverse = np.unique(sommets, axis=0, return_inverse=True)
    inverse = inverse.reshape(-1)
    diagonale = float(np.linalg.norm(np.ptp(uniques, axis=0))) or 1.0
    paires = cKDTree(uniques).query_pairs(diagonale * SOUDURE_RELATIVE, output_type="ndarray")
    if len(paires) == 0:
        return inverse
    n = len(uniques)
    graphe = coo_matrix((np.ones(len(paires), np.int8), (paires[:, 0], paires[:, 1])), shape=(n, n))
    return connected_components(graphe, directed=False)[1][inverse]


def _deplier(vecteur: np.ndarray, arete: np.ndarray, de: np.ndarray, vers: np.ndarray) -> np.ndarray:
    """Rotation autour de l'arête (unitaire) qui amène la normale `de` sur `vers`, appliquée à `vecteur`.

    Les deux normales sont orthogonales à l'arête commune : c'est le dépliage de la charnière, qui met les deux
    faces dans un même plan sans rien changer à ce que la carte ajoute à chacune.
    """
    angle = np.arctan2((arete * np.cross(de, vers)).sum(axis=1), (de * vers).sum(axis=1))[:, None]
    c, s = np.cos(angle), np.sin(angle)
    return (vecteur * c + np.cross(arete, vecteur) * s
            + arete * (arete * vecteur).sum(axis=1, keepdims=True) * (1.0 - c))


def _coutures(scene: _Scene, tri: np.ndarray, normale: np.ndarray, aire: np.ndarray, base: dict[str, Any],
              carte_normales: dict[str, Any], images: _Images) -> dict[str, Any]:
    if not (base["image"] >= 0).any():
        return {"mesurable": False, "motif": "aucune face ne porte de texture de couleur de base lisible"}
    soude = _souder(scene.sommets)
    fw = soude[scene.faces]
    nf = len(scene.faces)
    debut, fin = np.array([0, 1, 2]), np.array([1, 2, 0])
    wa, wb = fw[:, debut].T.reshape(-1), fw[:, fin].T.reshape(-1)
    occurrence = np.arange(3 * nf)
    cles = np.minimum(wa, wb) * (int(soude.max()) + 1) + np.maximum(wa, wb)
    ordre = np.argsort(cles, kind="stable")
    cs = cles[ordre]
    _, premier, compte = np.unique(cs, return_index=True, return_counts=True)
    # Seules les arêtes partagées par exactement deux faces ont un « de part et d'autre ».
    deux = premier[compte == 2]
    o1, o2 = occurrence[ordre[deux]], occurrence[ordre[deux + 1]]
    f1, k1, f2, k2 = o1 % nf, o1 // nf, o2 % nf, o2 // nf
    garde = (base["image"][f1] >= 0) & (base["image"][f2] >= 0)
    f1, k1, f2, k2 = f1[garde], k1[garde], f2[garde], k2[garde]
    if len(f1) == 0:
        return {"mesurable": False, "motif": "aucune arête partagée entre deux faces texturées"}
    a1, b1, c1 = debut[k1], fin[k1], 3 - debut[k1] - fin[k1]
    # Dans la seconde face, l'arête est en général parcourue à l'envers : on apparie par sommet soudé.
    meme = fw[f2, debut[k2]] == fw[f1, a1]
    a2 = np.where(meme, debut[k2], fin[k2])
    b2 = np.where(meme, fin[k2], debut[k2])
    c2 = 3 - debut[k2] - fin[k2]
    uv = base["uv"]
    ecart = np.maximum(np.abs(uv[f1, a1] - uv[f2, a2]).max(axis=1), np.abs(uv[f1, b1] - uv[f2, b2]).max(axis=1))
    couture = ecart > UV_TOLERANCE
    longueur = np.linalg.norm(tri[f1, a1] - tri[f1, b1], axis=1)

    def lire(face: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray, ts: tuple[float, ...],
             carte: dict[str, Any], decoder) -> np.ndarray:
        """Valeur de la carte à DECALAGE texels à l'intérieur de la face, depuis chaque point t de l'arête :
        (len(ts), faces, 3). Chaque image n'est lue qu'une fois pour tous les t (cache d'images borné)."""
        sortie = np.full((len(ts), len(face), 3), np.nan)
        img = carte["image"][face]
        for src in np.unique(img[img >= 0]):
            sel = np.flatnonzero(img == src)
            h, w = images.forme(int(src))
            uvf = carte["uv"][face[sel]] * (w, h)
            rang = np.arange(len(sel))
            for k, t in enumerate(ts):
                bord = (1 - t) * uvf[rang, a[sel]] + t * uvf[rang, b[sel]]
                vers = uvf[rang, c[sel]] - bord
                dist = np.linalg.norm(vers, axis=1)
                pas = np.minimum(DECALAGE_COUTURE_TEXELS, 0.5 * dist) / np.maximum(dist, 1e-300)
                p = (bord + pas[:, None] * vers) / (w, h)
                x, y = _texel(p, w, h, carte["modes"][face[sel]])
                sortie[k, sel] = decoder(int(src), x, y, face[sel])
        return sortie

    # CIELAB des seuls texels lus (le même calcul que `_lab` sur l'image entière, sans la garder en float32).
    lab = lambda src, x, y, f: _lab(images.rgba(src)[0][y, x, :3])  # noqa: E731
    a_normales = (carte_normales["image"] >= 0).any()
    if a_normales:
        tan, bit = _repere_tangent(tri, carte_normales["uv"], normale)

        def monde(src: int, x: np.ndarray, y: np.ndarray, f: np.ndarray) -> np.ndarray:
            v = images.rgba(src)[0][y, x, :3].astype(np.float64) / 255.0 * 2.0 - 1.0
            v[:, :2] *= carte_normales["reglage"][f][:, None]
            n = v[:, 0:1] * tan[f] + v[:, 1:2] * bit[f] + v[:, 2:3] * normale[f]
            return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)

    arete = (tri[f1, b1] - tri[f1, a1]) / np.maximum(longueur, 1e-300)[:, None]
    charniere = np.degrees(np.arccos(np.clip((normale[f1] * normale[f2]).sum(axis=1), -1.0, 1.0)))
    de, angles, poids = [], [], []
    ts = (0.25, 0.5, 0.75)
    c1_, c2_ = lire(f1, a1, b1, c1, ts, base, lab), lire(f2, a2, b2, c2, ts, base, lab)
    if a_normales:
        n1_, n2_ = lire(f1, a1, b1, c1, ts, carte_normales, monde), lire(f2, a2, b2, c2, ts, carte_normales, monde)
    for k in range(len(ts)):
        de.append(np.linalg.norm(c1_[k] - c2_[k], axis=1))
        if a_normales:
            n2 = _deplier(n2_[k], arete, normale[f2], normale[f1])
            angles.append(np.degrees(np.arccos(np.clip((n1_[k] * n2).sum(axis=1), -1.0, 1.0))))
        poids.append(longueur / 3.0)
    de, w = np.concatenate(de), np.concatenate(poids)
    sur_couture = np.tile(couture, 3)

    def releve(valeurs: np.ndarray, masque: np.ndarray) -> dict[str, Any]:
        m, p95 = _quantiles(valeurs[masque], w[masque], (0.5, 0.95))
        return {"mediane": _arrondi(m, 4), "p95": _arrondi(p95, 4)}

    sortie: dict[str, Any] = {
        "mesurable": True,
        "aretes_de_couture": int(couture.sum()),
        "longueur_relative": _arrondi(float(longueur[couture].sum()) / np.sqrt(float(aire.sum()))),
        "couleur_delta_e": releve(de, sur_couture) if couture.any() else None,
        "couleur_delta_e_temoin": releve(de, ~sur_couture) if (~couture).any() else None}
    if not couture.any():
        sortie["motif_couleur"] = "aucune arête de couture : aucun sommet confondu n'a deux UV"
    ch = np.tile(charniere, 3)
    sortie["angle_geometrique_deg"] = releve(ch, sur_couture & np.isfinite(ch)) if couture.any() else None
    sortie["angle_geometrique_deg_temoin"] = releve(ch, ~sur_couture & np.isfinite(ch)) if (~couture).any() else None
    if a_normales:
        an = np.concatenate(angles)
        sortie["normales_angle_deg"] = releve(an, sur_couture & np.isfinite(an)) if couture.any() else None
        sortie["normales_angle_deg_temoin"] = releve(an, ~sur_couture & np.isfinite(an))
    else:
        sortie["normales_angle_deg"] = {"mesurable": False, "motif": "aucune carte de normales lisible"}
    return sortie


def _eclairage_cuit(images: _Images, base: dict[str, Any], face_point: np.ndarray,
                    uv_point: np.ndarray, poids: np.ndarray, normale: np.ndarray) -> dict[str, Any]:
    image_point = base["image"][face_point]
    luminance = np.full(len(face_point), np.nan)
    for src in np.unique(image_point[image_point >= 0]):
        sel = np.flatnonzero(image_point == src)
        h, w = images.forme(int(src))
        x, y = _texel(uv_point[sel], w, h, base["modes"][face_point[sel]])
        luminance[sel] = _lab(images.rgba(int(src))[0][y, x, :3])[:, 0]
    sel = np.isfinite(luminance)
    if not sel.any():
        return {"mesurable": False, "motif": "aucune face ne porte de texture de couleur de base lisible"}
    n = normale[face_point[sel]]
    haut, face = _correlation(luminance[sel], n[:, 1], poids[sel]), _correlation(luminance[sel], n[:, 2], poids[sel])
    sortie = {"mesurable": True, "indicatif": True,
              "correlation_luminance_haut": _arrondi(haut, 4), "correlation_luminance_face": _arrondi(face, 4)}
    if haut is None or face is None:
        sortie["motif"] = "luminance ou orientation sans variance : corrélation non définie"
    return sortie


def _variation_matiere(gltf: dict, scene: _Scene, images: _Images, carte: dict[str, Any],
                       face_point: np.ndarray, uv_point: np.ndarray, poids: np.ndarray) -> dict[str, Any]:
    # Sans matériau, glTF impose rugosité 1 et métallicité 1 : c'est ce que le viewer affichera.
    facteurs = np.ones((len(scene.faces), 2))
    for m in np.unique(scene.materiau):
        if m >= 0:
            pbr = gltf["materials"][m].get("pbrMetallicRoughness", {})
            facteurs[scene.materiau == m] = (float(pbr.get("roughnessFactor", 1.0)),
                                             float(pbr.get("metallicFactor", 1.0)))
    valeurs = facteurs[face_point]
    image_point = carte["image"][face_point]
    for src in np.unique(image_point[image_point >= 0]):
        sel = np.flatnonzero(image_point == src)
        rgba = images.rgba(int(src))[0]
        h, w = rgba.shape[:2]
        x, y = _texel(uv_point[sel], w, h, carte["modes"][face_point[sel]])
        valeurs[sel, 0] *= rgba[y, x, 1] / 255.0
        valeurs[sel, 1] *= rgba[y, x, 2] / 255.0
    sw = poids.sum()
    moyenne = (poids[:, None] * valeurs).sum(axis=0) / sw
    ecart = np.sqrt((poids[:, None] * (valeurs - moyenne) ** 2).sum(axis=0) / sw)
    return {"mesurable": True,
            "carte_metal_rugosite": bool((image_point >= 0).any()),
            "part_aire_avec_carte": _arrondi(float(poids[image_point >= 0].sum() / sw)),
            "rugosite_moyenne": _arrondi(moyenne[0], 4), "rugosite_ecart_type": _arrondi(ecart[0], 4),
            "metal_moyen": _arrondi(moyenne[1], 4), "metal_ecart_type": _arrondi(ecart[1], 4),
            "part_aire_metallique": _arrondi(float(poids[valeurs[:, 1] > METAL].sum() / sw))}


def main(arguments: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    if not arguments:
        print("usage: python -m juge_3d.texture FICHIER [FICHIER...]", file=sys.stderr)
        return 2
    for chemin in arguments:
        print(json.dumps(mesurer(chemin), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
