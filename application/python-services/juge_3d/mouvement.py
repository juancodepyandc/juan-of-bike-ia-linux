"""Mouvement d'un GLB : mesuré en JOUANT ses animations, instant par instant, comme un viewer glTF 2.0.

Un fichier peut déclarer des animations qui ne bougent rien : pistes dont toutes les clés sont égales, os
animés qui ne portent aucun poids, maillage qui n'est relié à aucune des articulations animées. Seul le jeu du
clip le dit. Ce module échantillonne donc chaque animation dans le temps selon la spécification glTF 2.0
(interpolations LINEAR, STEP et CUBICSPLINE ; rotations par interpolation sphérique des quaternions, par le plus
court chemin ; canaux translation, rotation, scale et weights ; valeurs maintenues avant la première clé et
après la dernière), recalcule les repères monde à chaque instant et pose la surface : peau par mélange linéaire
des matrices (x = Σ w_i · G_i · IBM_i · v, la transformation du nœud qui porte le maillage étant ignorée, comme
l'exige la spécification), nœuds rigides animés, cibles de morphing (appliquées avant la peau).

Toutes les longueurs sont rapportées à la taille de la surface au repos (la pose rangée dans les nœuds, celle
qu'un viewer affiche sans animation). La taille est son diamètre, la plus grande distance entre deux de ses
points d'aire non nulle : c'est la diagonale d'un pavé, et contrairement à la diagonale d'une boîte alignée sur
les axes, elle ne change pas quand on tourne l'objet. Les temps sont rapportés à la durée du clip.

Soudure : deux sommets confondus ne sont fusionnés que s'ils bougent forcément ensemble, c'est-à-dire s'ils
appartiennent à la même primitive (une couture de texture : l'écart que la pose y ouvre est la fissure), ou s'ils
sont pilotés par les mêmes pilotes avec les mêmes poids (deux primitives d'un même nœud, deux morceaux d'une même
peau). Elle se fait dans l'espace du fichier (positions des accesseurs), où une pièce mise à l'échelle zéro au
repos garde sa forme. Deux pièces distinctes qui se touchent au repos restent deux surfaces : chacune garde son
mouvement, et l'écart qui s'ouvre entre leurs sommets confondus est la séparation entre primitives. Les statistiques sur la surface sont
pondérées par l'aire au repos (chaque point matériel garde sa masse pendant le mouvement), celles sur le temps
par la durée. Les maxima de l'amplitude, du pas entre deux instants, de la vitesse, de l'accélération, de
l'à-coup, de la pénétration et de la fissure sont lus sur tous les sommets soudés : le déplacement d'un point
d'un triangle est une combinaison affine de ceux de ses sommets, sa norme est convexe, son maximum est donc
atteint en un sommet. Les centiles et les moyennes sont lus sur des points tirés sur la surface en proportion de
l'aire (suite à faible discordance, déterministe), comme le glissement, qui dépend du contact de chaque point. Le vertical est +Y (convention glTF).

Mesures, par animation :

- **description** : durée, canaux, clés, interpolations ; part des nœuds et des articulations réellement
  animés (une piste dont toutes les clés sont égales n'anime rien) ; pilotage : les nœuds animés atteignent-ils
  une surface affichée (directement, par une articulation de sa peau, ou par ses poids de morphing).
- **amplitude** : pour chaque point, plus grand écart à sa position au premier instant du clip. Médiane, 95e
  centile, maximum ; part de la surface qui bouge. Un clip dont aucun point ne s'écarte de plus que le quantum
  d'une coordonnée en simple précision est déclaré « fige » : c'est une grandeur exacte (amplitude nulle), pas
  un jugement.
- **trajectoire** : centre de la surface (barycentre pondéré par l'aire au repos) ; déplacement net entre le
  début et la fin, chemin parcouru ; mouvement sur place quand le centre revient à la tolérance de contact près.
- **fermeture de boucle** : écart entre la dernière et la première pose, le déplacement d'ensemble (translation
  du centre) retiré ; et le même écart rapporté au déplacement moyen d'un point pendant un pas de mesure
  (1/cadence) : 1 signifie que la boucle se referme comme n'importe quel pas de temps.
- **continuité** : vitesse, accélération et à-coup de chaque point par différences finies, sans dimension
  (× durée^k / taille) ; saut d'une image à l'autre = plus grand déplacement d'un point entre deux instants
  voisins, rapporté au déplacement médian d'un intervalle ; instant du pire saut (une téléportation s'y lit).
- **déformation** : à chaque instant, étirement de chaque triangle depuis le repos : plus grand allongement ou
  raccourcissement relatif |σ − 1| d'une direction du triangle, σ valeur singulière de son gradient de
  déformation (celui de chacune de ses arêtes en est borné). Contrairement à l'étirement des seules arêtes, il
  ne dépend pas de l'orientation des arêtes que le découpage a choisie, et converge quand on raffine le
  maillage. Centile pondéré par l'aire au repos. Part de l'aire en triangles retournés (normale opposée à celle
  que la transformation locale emporte : un corps qui se retourne d'un demi-tour ne retourne aucun triangle) ou
  effondrés, fissure aux coutures (sommets confondus au repos dans une même primitive qui se séparent),
  séparation entre primitives confondues au repos, variation du volume enclos par les composantes fermées.
- **sol** : plan horizontal passant par le point le plus bas de la pose de repos. Pénétration et vol ; part du
  temps sous le sol, sans contact ; glissement des points d'appui (au contact à la tolérance près) : distance
  horizontale parcourue pendant la part de chaque intervalle passée au contact (hauteur interpolée entre ses
  deux bouts, pour que l'arrivée et le départ d'un appui comptent quelle que soit la cadence), dans le repère
  du monde et dans le repère qui suit le déplacement d'ensemble (le déplacement net du centre réparti
  uniformément sur la durée : c'est le tapis roulant d'un cycle de marche ; les oscillations du corps n'y sont
  pas retirées, elles ne déplacent pas un pied planté) ; régularité de la vitesse des appuis (écart-type sur
  moyenne). Le clip est pris pour un cycle : « par cycle » veut dire « par clip ».
- **pièces rigides** (nœuds sans peau) : dans le repère de son support (le plus proche ancêtre qui porte une
  surface, à défaut le monde). Vis instantanée entre deux instants voisins : axe moyen, stabilité de l'axe,
  amplitude angulaire. Centre de rotation : le point de la pièce dont l'accélération est la plus petite sur le
  clip (moindres carrés), c'est-à-dire le point qui se meut d'un mouvement uniforme — le point fixe d'une
  charnière, le moyeu d'une roue qui roule. Excentricité : distance de ce centre au centre de la pièce,
  rapportée à sa taille (une roue tourne autour de son moyeu : nulle, qu'elle roule ou tourne sur place).
  Interpénétration : part des points d'une pièce dans le volume fermé d'une autre, sur des instants
  échantillonnés, comparée à la pose de repos ; un point à moins de la tolérance de contact d'une face du
  conteneur est au contact, il n'y entre pas.
- **repos et liaison** : une peau a deux poses de référence, la liaison (le maillage tel que livré, que les
  matrices de liaison inverses ramènent aux articulations) et le repos (ce que les nœuds rangent). Toute la
  déformation ci-dessus part du repos ; l'écart du repos à la liaison (une fois retirée la similitude la plus
  proche) et son étirement sont rapportés à part, pour qu'un défaut présent dès le repos se lise.
- **morphing** : amplitude des poids animés et déplacement qu'ils produisent.

Le module mesure ; il ne juge pas. Un clip figé peut être voulu (une pose), un glissement aussi (un patineur) :
c'est le verdict, qui connaît la demande, qui le dit.

Usage :
    python -m juge_3d.mouvement FICHIER [FICHIER...] [--cadence 30]
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d import rig as outils_rig
from juge_3d import solidite
from juge_3d.solidite import CONTACT_RELATIF

SCHEMA = "aurora.juge-3d.mouvement.v1"

# Définitions (pas des seuils de qualité) : elles fixent la finesse de la mesure et nomment des grandeurs.
CADENCE = 30.0                     # instants par seconde : la cadence d'un export d'animation courant
INSTANTS_MAX = 721                 # au-delà, la cadence est abaissée (24 s à 30 images/s)
POINTS_CINEMATIQUES = 16384        # points tirés sur la surface pour les centiles du mouvement
BUDGET_DEFORMATION = 120e6         # faces × instants posés pour la déformation ; au-delà, un instant sur k
MEMOIRE_POSE = 1.5e9               # octets des repères posés (pilotes et pièces × instants) ; au-delà, moins d'instants
BLOC_INSTANTS = 32                 # instants traités d'un coup dans la hiérarchie : la mémoire ne croît pas avec les
#                                    nœuds qui ne portent ni surface ni articulation
IMMOBILE_RELATIF = 2.0 ** -23      # quantum d'une coordonnée en simple précision rapporté à la taille : un
#                                    déplacement plus petit n'est pas représentable dans le fichier, il est nul
PRECISION_CLE = 1e-6               # deux clés plus proches (relativement à leur grandeur) sont égales : arrondi en
#                                    simple précision (8 quanta de 2⁻²³)
PRECISION_POIDS = outils_rig.PRECISION_POIDS   # deux poids plus proches sont égaux (arrondi d'une somme en simple précision)
ANGLE_NUL = 1e-9                   # radians : une rotation plus petite n'a pas d'axe défini
TRIANGLE_PLAT = 1e-12              # sin² de l'angle au-dessous duquel un triangle au repos n'a pas de plan défini
RANG_RELATIF = 1e-6                # valeur singulière relative sous laquelle une direction du centre de rotation est
#                                    indéterminée (axe fixe : tout point de l'axe convient, le plus proche est pris)
EFFONDRE = outils_rig.EFFONDRE     # un triangle réduit à moins d'un dixième de son aire n'a plus de normale fiable
SOUDURE_RELATIVE = outils_rig.SOUDURE_RELATIVE
INSTANTS_INTERPENETRATION = 24     # instants examinés pour l'interpénétration des pièces
POINTS_PAR_PIECE = 1024            # points tirés sur chaque pièce pour l'interpénétration
PIECES_MAX = 48                    # pièces rigides examinées (les plus grandes par l'aire)
CANDIDATS_PAR_LOT = 4_000_000      # paires (point, triangle) traitées d'un coup par le test de parité
DIAMETRE_EXACT = 4096              # sommets d'enveloppe convexe au-delà desquels le diamètre est cherché parmi les
#                                    points extrêmes de 2048 directions (écart relatif borné par 1 − cos(δ/2), δ ≈ 0,08)
# Directions des rayons du test de parité : obliques et sans rapport simple entre elles, pour qu'aucune face d'un
# modèle aligné sur ses axes ne soit vue par la tranche ; trois votes, la majorité l'emporte.
DIRECTIONS_PARITE = np.array([[0.4472135955, 0.7745966692, 0.4472135955],
                              [-0.6236095645, 0.3015113446, 0.7212101077],
                              [0.2672612419, -0.5345224838, 0.8017837257]])

INTERPOLATIONS = ("LINEAR", "STEP", "CUBICSPLINE")
CHEMINS = ("translation", "rotation", "scale", "weights")
COMPRESSIONS = outils_rig.COMPRESSIONS
# Un document JSON mal formé peut porter un nombre où l'on attend un objet (AttributeError) ou un indice hors de
# ses tableaux : ce sont des erreurs de lecture du fichier, rapportées avec leur motif.
ERREURS_DE_LECTURE = (ValueError, KeyError, IndexError, TypeError, AttributeError, ArithmeticError, struct.error,
                      OSError, np.linalg.LinAlgError)


class GeometrieNonLue(ValueError):
    """Géométrie dans un codage que ce module ne lit pas (compression) : elle n'est pas fausse, elle est illisible ici."""

_r = outils_rig._r
_r_sig = outils_rig._r_sig


def _deg(valeur: float | None) -> float | None:
    return None if valeur is None else _r(np.degrees(valeur), 4)


# --------------------------------------------------------------------------- quaternions et repères

def _matrices_rotation(q: np.ndarray) -> np.ndarray:
    """Matrices 3×3 de quaternions (x, y, z, w) normés, (N, 4) → (N, 3, 3)."""
    x, y, z, w = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    r = np.empty((len(q), 3, 3))
    r[:, 0, 0] = 1 - 2 * (y * y + z * z)
    r[:, 0, 1] = 2 * (x * y - z * w)
    r[:, 0, 2] = 2 * (x * z + y * w)
    r[:, 1, 0] = 2 * (x * y + z * w)
    r[:, 1, 1] = 1 - 2 * (x * x + z * z)
    r[:, 1, 2] = 2 * (y * z - x * w)
    r[:, 2, 0] = 2 * (x * z - y * w)
    r[:, 2, 1] = 2 * (y * z + x * w)
    r[:, 2, 2] = 1 - 2 * (x * x + y * y)
    return r


def _matrices_trs(t: np.ndarray, q: np.ndarray, s: np.ndarray) -> np.ndarray:
    """Repères locaux T·R·S (N, 4, 4), dans la convention de glb_lecture._trs."""
    m = np.zeros((len(t), 4, 4))
    m[:, :3, :3] = _matrices_rotation(q) * s[:, None, :]
    m[:, :3, 3] = t
    m[:, 3, 3] = 1.0
    return m


def _normer(q: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(q, axis=-1, keepdims=True)
    return np.where(n > 0, q / np.where(n > 0, n, 1.0), np.array([0.0, 0.0, 0.0, 1.0]))


def _slerp(q0: np.ndarray, q1: np.ndarray, s: np.ndarray) -> np.ndarray:
    """Interpolation sphérique par le plus court chemin (q et −q sont la même rotation)."""
    d = np.einsum("ij,ij->i", q0, q1)
    q1 = np.where(d[:, None] < 0, -q1, q1)
    d = np.abs(d)
    # Deux quaternions presque égaux : l'arc est droit, l'interpolation linéaire normée est exacte à l'arrondi
    # près et évite la division par un sinus nul.
    proche = d > 1.0 - 1e-12
    theta = np.arccos(np.clip(d, -1.0, 1.0))
    sinus = np.where(proche, 1.0, np.sin(theta))
    w0 = np.where(proche, 1.0 - s, np.sin((1.0 - s) * theta) / sinus)
    w1 = np.where(proche, s, np.sin(s * theta) / sinus)
    return _normer(w0[:, None] * q0 + w1[:, None] * q1)


def _decomposer(m: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Translation, quaternion et échelle d'une matrice de nœud (une piste ne peut animer qu'un TRS)."""
    from scipy.spatial.transform import Rotation

    t = m[:3, 3].copy()
    a = m[:3, :3]
    s = np.linalg.norm(a, axis=0)
    if np.any(s <= 0):
        raise ValueError("matrice de nœud singulière : pas de rotation définie")
    r = a / s
    if np.linalg.det(r) < 0:
        s[0], r[:, 0] = -s[0], -r[:, 0]
    return t, Rotation.from_matrix(outils_rig._orthonorme(r)).as_quat(), s


# --------------------------------------------------------------------------- échantillonnage des pistes

def echantillonner(entree: np.ndarray, valeurs: np.ndarray, interpolation: str, instants: np.ndarray,
                   rotation: bool = False) -> np.ndarray:
    """Valeur d'une piste aux instants donnés, selon glTF 2.0.

    `valeurs` : (k, largeur), ou en CUBICSPLINE (k, 3, largeur) — tangente entrante, valeur, tangente sortante.
    Avant la première clé et après la dernière, la valeur extrême est maintenue.
    """
    k = len(entree)
    instants = np.asarray(instants, dtype=np.float64)
    if interpolation == "CUBICSPLINE":
        entrante, v, sortante = valeurs[:, 0], valeurs[:, 1], valeurs[:, 2]
    else:
        v = valeurs
    if rotation:
        v = _normer(v)
    if k == 1:
        sortie = np.repeat(v[:1], len(instants), axis=0)
    elif interpolation == "STEP":
        j = np.clip(np.searchsorted(entree, instants, side="right") - 1, 0, k - 1)
        sortie = v[j]
    else:
        i = np.clip(np.searchsorted(entree, instants, side="right") - 1, 0, k - 2)
        t0, t1 = entree[i], entree[i + 1]
        # Deux clés au même instant (une discontinuité voulue) : l'intervalle est nul, la seconde clé l'emporte.
        td = t1 - t0
        s = np.where(td > 0, np.clip((instants - t0) / np.where(td > 0, td, 1.0), 0.0, 1.0),
                     (instants >= t1).astype(np.float64))
        if interpolation == "LINEAR":
            if rotation:
                sortie = _slerp(v[i], v[i + 1], s)
            else:
                sortie = v[i] + s[:, None] * (v[i + 1] - v[i])
        else:
            s2, s3 = s * s, s * s * s
            sortie = ((2 * s3 - 3 * s2 + 1)[:, None] * v[i] + (td * (s3 - 2 * s2 + s))[:, None] * sortante[i]
                      + (-2 * s3 + 3 * s2)[:, None] * v[i + 1] + (td * (s3 - s2))[:, None] * entrante[i + 1])
    return _normer(sortie) if rotation else sortie


def _grandeur(v: np.ndarray, rotation: bool) -> float:
    """Échelle à laquelle deux clés se comparent. Une composante de quaternion est sans unité (bornée par 1) ;
    une translation, une échelle ou un poids se comparent à leur propre grandeur, et non à 1, sans quoi un modèle
    dont l'unité est le dixième de micromètre aurait toutes ses pistes « constantes »."""
    grandeur = float(np.abs(v).max(initial=0.0))
    return max(1.0, grandeur) if rotation else grandeur


def _constante(entree: np.ndarray, valeurs: np.ndarray, interpolation: str, rotation: bool) -> bool:
    """Une piste dont toutes les clés sont égales (et les tangentes nulles en CUBICSPLINE) n'anime rien."""
    if interpolation == "CUBICSPLINE":
        v = valeurs[:, 1]
        tangentes = np.concatenate([valeurs[:, 0], valeurs[:, 2]])
        # Une tangente se lit en unités de valeur par seconde : multipliée par la durée de la piste, elle se
        # compare aux valeurs elles-mêmes.
        duree = float(entree[-1] - entree[0]) if len(entree) > 1 else 0.0
        if float(np.abs(tangentes).max(initial=0.0)) * duree > PRECISION_CLE * _grandeur(v, rotation):
            return False
    else:
        v = valeurs
    if rotation:
        v = _normer(v)
        v = v * np.where(v @ v[0] < 0, -1.0, 1.0)[:, None]
    return float(np.ptp(v, axis=0).max(initial=0.0)) <= PRECISION_CLE * _grandeur(v, rotation)


def _nombre_de_cibles(gltf: dict, noeud: int) -> int:
    i_m = gltf["nodes"][noeud].get("mesh")
    if i_m is None:
        return 0
    return max((len(p.get("targets", [])) for p in gltf["meshes"][i_m]["primitives"]), default=0)


def _pistes(gltf: dict, binaire: bytes, animation: dict, limites: list[str]) -> list[dict[str, Any]]:
    """Pistes lisibles d'une animation. Lève ValueError sur une piste malformée ou non finie."""
    noeuds = gltf.get("nodes", [])
    if not isinstance(animation, dict):
        raise ValueError("l'animation n'est pas un objet JSON (%s)" % type(animation).__name__)
    echantillonneurs = animation.get("samplers", [])
    canaux = animation.get("channels", [])
    if not isinstance(echantillonneurs, list) or not isinstance(canaux, list):
        raise ValueError("canaux ou échantillonneurs qui ne sont pas des listes")
    pistes: dict[tuple[int, str], dict[str, Any]] = {}
    for rang, canal in enumerate(canaux):
        if not isinstance(canal, dict) or not isinstance(canal.get("target", {}), dict):
            raise ValueError("canal %d : pas un objet JSON" % rang)
        i_e = canal.get("sampler")
        if isinstance(i_e, bool) or not isinstance(i_e, int) or not 0 <= i_e < len(echantillonneurs) \
                or not isinstance(echantillonneurs[i_e], dict):
            raise ValueError("canal %d : échantillonneur %r inexistant" % (rang, i_e))
        cible = canal.get("target", {})
        noeud, chemin = cible.get("node"), cible.get("path")
        if noeud is None:
            limites.append("canal %d sans nœud cible (extension d'animation) : non joué" % rang)
            continue
        if chemin not in CHEMINS:
            limites.append("canal %d : chemin %r non joué (seuls %s le sont)" % (rang, chemin, ", ".join(CHEMINS)))
            continue
        noeud = int(noeud)
        if not 0 <= noeud < len(noeuds):
            raise ValueError("canal %d : nœud %d inexistant" % (rang, noeud))
        echantillonneur = echantillonneurs[i_e]
        interpolation = echantillonneur.get("interpolation", "LINEAR")
        if interpolation not in INTERPOLATIONS:
            raise ValueError("canal %d : interpolation %r inconnue" % (rang, interpolation))
        entree = outils_rig._accesseur(gltf, binaire, int(echantillonneur["input"])).reshape(-1)
        sortie = outils_rig._accesseur(gltf, binaire, int(echantillonneur["output"]))
        if not (np.isfinite(entree).all() and np.isfinite(sortie).all()):
            raise ValueError("canal %d : clés non finies (NaN ou infini)" % rang)
        if len(entree) == 0:
            raise ValueError("canal %d : aucune clé" % rang)
        if np.any(np.diff(entree) < 0):
            raise ValueError("canal %d : instants des clés non croissants" % rang)
        if chemin == "weights":
            largeur = _nombre_de_cibles(gltf, noeud)
            if largeur == 0:
                limites.append("canal %d : poids de morphing sur un nœud sans cible : non joué" % rang)
                continue
        else:
            largeur = 4 if chemin == "rotation" else 3
        par_cle = largeur * (3 if interpolation == "CUBICSPLINE" else 1)
        if sortie.size != len(entree) * par_cle:
            raise ValueError("canal %d : %d valeurs pour %d clés de largeur %d" % (rang, sortie.size, len(entree),
                                                                                  par_cle))
        valeurs = sortie.reshape(len(entree), 3, largeur) if interpolation == "CUBICSPLINE" else \
            sortie.reshape(len(entree), largeur)
        # Un canal plus loin dans la liste remplace un canal antérieur sur la même cible, comme dans un viewer.
        pistes[(noeud, chemin)] = {"noeud": noeud, "chemin": chemin, "entree": entree, "valeurs": valeurs,
                                   "interpolation": interpolation, "canal": rang,
                                   "constante": _constante(entree, valeurs, interpolation, chemin == "rotation")}
    return list(pistes.values())


# --------------------------------------------------------------------------- scène

class _Scene:
    """Hiérarchie des nœuds, TRS de repos et matrices monde à n'importe quels instants."""

    def __init__(self, gltf: dict, limites: list[str]) -> None:
        from monde import glb_lecture

        self.gltf = gltf
        self.noeuds = gltf.get("nodes", [])
        self.parent = outils_rig._parents_des_noeuds(gltf)
        enfants: dict[int, list[int]] = {}
        for c, p in self.parent.items():
            enfants.setdefault(p, []).append(c)
        self.ordre: list[int] = []
        pile = [i for i in range(len(self.noeuds)) if i not in self.parent][::-1]
        while pile:
            i = pile.pop()
            self.ordre.append(i)
            pile.extend(sorted(enfants.get(i, []), reverse=True))
        self.locales = []
        self.trs = []
        for i, noeud in enumerate(self.noeuds):
            m = glb_lecture._trs(noeud)
            if not np.isfinite(m).all():
                raise ValueError("nœud %d : transformation non finie" % i)
            self.locales.append(m)
            if "matrix" in noeud:
                self.trs.append(None)
            else:
                self.trs.append((np.asarray(noeud.get("translation", [0, 0, 0]), dtype=np.float64),
                                 _normer(np.asarray(noeud.get("rotation", [0, 0, 0, 1]), dtype=np.float64)),
                                 np.asarray(noeud.get("scale", [1, 1, 1]), dtype=np.float64)))
        self.limites = limites

    def monde(self, pistes: list[dict[str, Any]], instants: np.ndarray,
              garder: set[int] | None = None) -> list[np.ndarray | None]:
        """Repère monde de chaque nœud : (N, 4, 4) s'il bouge pendant le clip, (4, 4) sinon.

        Avec `garder`, seuls ces nœuds sont rendus (les autres valent None) : la hiérarchie animée est parcourue
        par blocs d'instants, si bien que la mémoire ne dépend que des nœuds gardés, et non des milliers de nœuds
        vides qu'une scène peut ranger sous une racine animée.
        """
        par_noeud: dict[int, dict[str, dict[str, Any]]] = {}
        for p in pistes:
            if p["chemin"] != "weights":
                par_noeud.setdefault(p["noeud"], {})[p["chemin"]] = p
        n = len(instants)
        bases: dict[int, tuple] = {}
        for i in par_noeud:
            base = self.trs[i]
            if base is None:
                # glTF interdit d'animer un nœud décrit par une matrice ; un viewer la décompose pour la jouer.
                base = _decomposer(self.locales[i])
                self.limites.append("nœud %d décrit par une matrice et animé : matrice décomposée en TRS" % i)
            bases[i] = base
        anime = np.zeros(len(self.noeuds), dtype=bool)
        statique: list[np.ndarray | None] = [None] * len(self.noeuds)
        for i in self.ordre:
            p = self.parent.get(i)
            anime[i] = i in par_noeud or (p is not None and bool(anime[p]))
            if not anime[i]:
                statique[i] = self.locales[i] if p is None else statique[p] @ self.locales[i]
        sortie: list[np.ndarray | None] = [None] * len(self.noeuds)
        for i in range(len(self.noeuds)):
            if garder is None or i in garder:
                sortie[i] = statique[i] if not anime[i] else np.empty((n, 4, 4))
        animes_ordonnes = [i for i in self.ordre if anime[i]]
        if not animes_ordonnes:
            return sortie
        for debut in range(0, n, BLOC_INSTANTS):
            t = instants[debut:debut + BLOC_INSTANTS]
            bloc: dict[int, np.ndarray] = {}
            for i in animes_ordonnes:
                if i in par_noeud:
                    valeurs = []
                    for rang, chemin in enumerate(("translation", "rotation", "scale")):
                        if chemin in par_noeud[i]:
                            p = par_noeud[i][chemin]
                            valeurs.append(echantillonner(p["entree"], p["valeurs"], p["interpolation"], t,
                                                          rotation=chemin == "rotation"))
                        else:
                            valeurs.append(np.repeat(np.asarray(bases[i][rang], dtype=np.float64)[None], len(t),
                                                     axis=0))
                    locale = _matrices_trs(*valeurs)
                else:
                    locale = self.locales[i]
                p = self.parent.get(i)
                if p is None:
                    m = np.broadcast_to(locale, (len(t), 4, 4))
                else:
                    m = (bloc[p] if anime[p] else statique[p]) @ locale
                bloc[i] = m
                if sortie[i] is not None:
                    sortie[i][debut:debut + len(t)] = m
        return sortie

    def poids_morphing(self, noeud: int, nombre: int) -> np.ndarray:
        """Poids de morphing de repos d'une instance : ceux du nœud, sinon ceux du maillage, sinon zéro."""
        brut = self.noeuds[noeud].get("weights")
        if brut is None:
            brut = self.gltf["meshes"][self.noeuds[noeud]["mesh"]].get("weights")
        w = np.zeros(nombre)
        if brut is not None:
            brut = np.asarray(brut, dtype=np.float64)[:nombre]
            if not np.isfinite(brut).all():
                raise ValueError("nœud %d : poids de morphing non finis" % noeud)
            w[:len(brut)] = brut
        return w


# --------------------------------------------------------------------------- surface posable

def _directions_fibonacci(n: int) -> np.ndarray:
    k = np.arange(n) + 0.5
    z = 1.0 - 2.0 * k / n
    phi = np.pi * (1.0 + 5.0 ** 0.5) * k
    r = np.sqrt(1.0 - z * z)
    return np.column_stack([r * np.cos(phi), r * np.sin(phi), z])


def diametre(points: np.ndarray) -> float:
    """Plus grande distance entre deux points : cherchée parmi les sommets de l'enveloppe convexe."""
    from scipy.spatial import ConvexHull, QhullError

    points = np.asarray(points, dtype=np.float64)
    if len(points) < 2:
        return 0.0
    try:
        candidats = points[ConvexHull(points).vertices]
    except (QhullError, ValueError):
        # Surface plane ou réduite à une ligne : pas d'enveloppe en volume, tous les points sont candidats.
        candidats = np.unique(points, axis=0)
    if len(candidats) > DIAMETRE_EXACT:
        # Les deux bouts d'un diamètre sont extrêmes dans la direction qui les joint : les points extrêmes d'un
        # jeu dense de directions contiennent ce couple, ou un couple qui en diffère d'un infime.
        directions = _directions_fibonacci(2048)
        choisis = []
        for debut in range(0, len(directions), 256):
            projection = candidats @ directions[debut:debut + 256].T
            choisis += [np.argmax(projection, axis=0), np.argmin(projection, axis=0)]
        candidats = candidats[np.unique(np.concatenate(choisis))]
    plus_grand = 0.0
    for debut in range(0, len(candidats), 1024):
        bloc = candidats[debut:debut + 1024]
        d2 = (np.einsum("ij,ij->i", bloc, bloc)[:, None] + np.einsum("ij,ij->i", candidats, candidats)[None, :]
              - 2.0 * bloc @ candidats.T)
        plus_grand = max(plus_grand, float(d2.max()))
    return float(np.sqrt(max(plus_grand, 0.0)))

def _repartir(aires: np.ndarray, total: int) -> np.ndarray:
    """Nombre de points par face, proportionnel à l'aire (arrondi du cumul) : déterministe, somme exacte."""
    somme = float(aires.sum())
    if somme <= 0:
        return np.zeros(len(aires), dtype=np.int64)
    bornes = np.rint(np.cumsum(aires) / somme * total).astype(np.int64)
    return np.diff(np.concatenate([[0], bornes]))


def _barycentres_sur_faces(nombre: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(face, coordonnées barycentriques) des points de solidite._points_sur_faces, sur la même suite."""
    if nombre.sum() == 0:
        return np.zeros(0, dtype=np.int64), np.zeros((0, 3))
    base = np.broadcast_to(np.eye(3), (len(nombre), 3, 3))
    return solidite._points_sur_faces(base, nombre)


def _grappes(points: np.ndarray, groupes: np.ndarray, tolerances: np.ndarray) -> np.ndarray:
    """Étiquette de grappe de chaque point : points d'un même groupe distants de moins de la plus petite de leurs
    deux tolérances (fermeture transitive). Deux groupes différents ne se mélangent jamais.

    Les groupes sont séparés par une quatrième coordonnée, l'indice du groupe multiplié par un écart plus grand
    que toute l'étendue des points : la recherche des paires proches ne rapproche alors que des points du même
    groupe, en une seule passe, quel que soit le nombre de groupes (des milliers de copies d'une même pièce
    posées sur des nœuds différents ne produisent aucune paire entre elles).
    """
    from scipy.spatial import cKDTree

    n = len(points)
    if n == 0:
        return np.zeros(0, dtype=np.int64)
    rayon = float(tolerances.max())
    ecart = 4.0 * (float(np.abs(points).max()) + rayon + 1.0)
    espace = np.column_stack([points, groupes.astype(np.float64) * ecart])
    paires = cKDTree(espace).query_pairs(rayon, output_type="ndarray")
    if len(paires):
        distance = np.linalg.norm(points[paires[:, 0]] - points[paires[:, 1]], axis=1)
        garde = (groupes[paires[:, 0]] == groupes[paires[:, 1]]) & \
            (distance <= np.minimum(tolerances[paires[:, 0]], tolerances[paires[:, 1]]))
        paires = paires[garde]
    return outils_rig._composantes(n, paires) if len(paires) else np.arange(n)


def _paires_confondues(points: np.ndarray, groupes: np.ndarray, tolerance: float) -> np.ndarray:
    """Paires (i, j) de points de groupes différents distants de moins de `tolerance`.

    Les points sont rangés dans des cellules cubiques de deux tolérances de côté, sur huit grilles décalées d'une
    demi-cellule selon chaque axe : deux points plus proches que la tolérance sur chaque axe partagent une cellule
    d'au moins l'une d'elles. Chaque point est apparié au premier point de sa cellule qui appartient à un autre
    groupe que lui ; le coût reste linéaire même quand des milliers de points sont confondus au même endroit (une
    pièce à l'échelle zéro), là où l'énumération de toutes les paires proches serait quadratique.
    """
    import itertools

    n = len(points)
    if n < 2 or tolerance <= 0 or len(np.unique(groupes)) < 2:
        return np.zeros((0, 2), dtype=np.int64)
    rang = np.arange(n)
    trouvees = []
    for decalage in itertools.product((0.0, 0.5), repeat=3):
        cles = np.floor(points / (2.0 * tolerance) + np.asarray(decalage)).astype(np.int64)
        cellule = np.unique(cles, axis=0, return_inverse=True)[1].reshape(-1)
        nombre = int(cellule.max()) + 1
        premier = np.full(nombre, n, dtype=np.int64)
        np.minimum.at(premier, cellule, rang)
        autre = groupes != groupes[premier[cellule]]
        second = np.full(nombre, n, dtype=np.int64)
        np.minimum.at(second, cellule[autre], rang[autre])
        partenaire = np.where(autre, premier[cellule], second[cellule])
        ok = partenaire < n
        a, b = rang[ok], partenaire[ok]
        trouvees.append(np.column_stack([np.minimum(a, b), np.maximum(a, b)]))
    paires = np.unique(np.concatenate(trouvees), axis=0)
    if not len(paires):
        return paires
    distance = np.linalg.norm(points[paires[:, 0]] - points[paires[:, 1]], axis=1)
    return paires[(distance <= tolerance) & (groupes[paires[:, 0]] != groupes[paires[:, 1]])]


class _Gram:
    """Forme fondamentale de référence des triangles : l'étirement d'une pose s'en déduit sans inverser de matrice.

    Pour deux arêtes e₁, e₂ d'un triangle de référence et leurs images f₁, f₂, les carrés des valeurs singulières
    du gradient de déformation sont les valeurs propres de G₀⁻¹·G₁ (G = matrice de Gram des deux arêtes). Une
    matrice 2 × 2 : trace et déterminant suffisent.
    """

    def __init__(self, sommets: np.ndarray, faces: np.ndarray) -> None:
        e1 = sommets[faces[:, 1]] - sommets[faces[:, 0]]
        e2 = sommets[faces[:, 2]] - sommets[faces[:, 0]]
        g11, g12, g22 = (np.einsum("ij,ij->i", e1, e1), np.einsum("ij,ij->i", e1, e2),
                         np.einsum("ij,ij->i", e2, e2))
        self.det0 = g11 * g22 - g12 * g12
        self.valide = self.det0 > TRIANGLE_PLAT * (g11 + g22) ** 2
        d = np.where(self.valide, self.det0, 1.0)
        self.inv11, self.inv12, self.inv22 = g22 / d, -g12 / d, g11 / d
        self.faces = faces

    def etirement(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """|σ − 1| maximal de chaque triangle posé en `x`, et sa normale non normée."""
        f = self.faces
        e1 = x[f[:, 1]] - x[f[:, 0]]
        e2 = x[f[:, 2]] - x[f[:, 0]]
        h11, h12, h22 = (np.einsum("ij,ij->i", e1, e1), np.einsum("ij,ij->i", e1, e2),
                         np.einsum("ij,ij->i", e2, e2))
        trace = self.inv11 * h11 + 2.0 * self.inv12 * h12 + self.inv22 * h22
        det = (h11 * h22 - h12 * h12) / np.where(self.valide, self.det0, 1.0)
        racine = np.sqrt(np.maximum(trace * trace - 4.0 * det, 0.0))
        s1 = np.sqrt(np.maximum(0.5 * (trace + racine), 0.0))
        s2 = np.sqrt(np.maximum(0.5 * (trace - racine), 0.0))
        return np.where(self.valide, np.maximum(np.abs(s1 - 1.0), np.abs(s2 - 1.0)), 0.0), _vectoriel(e1, e2)


class _Surface:
    """Surface affichée, soudée, posable à chaque instant par un produit creux unique.

    Chaque sommet est une combinaison de « pilotes » (une articulation et sa matrice de liaison inverse, ou le
    nœud d'une primitive rigide avec l'identité) : x = Σ_k w_k · D_k · [v, 1], où D_k = G(nœud_k) · IBM_k. La
    pose entière est donc Φ · D, Φ creuse et fixe, D les matrices des pilotes à l'instant voulu. Une cible de
    morphing animée ajoute un bloc de colonnes, multiplié à chaque instant par l'écart de son poids au repos.
    """

    def __init__(self, scene: _Scene, binaire: bytes, limites: list[str], pistes_poids: set[int]) -> None:
        from scipy.sparse import coo_matrix, csr_matrix

        from monde import glb_lecture

        gltf = scene.gltf
        noeuds = scene.noeuds
        self.limites = limites
        pilotes: dict[tuple[int, bytes], int] = {}
        self.pilotes: list[tuple[int, np.ndarray]] = []

        def pilote(noeud: int, ibm: np.ndarray) -> int:
            cle = (noeud, np.asarray(ibm, dtype=np.float64).tobytes())
            if cle not in pilotes:
                pilotes[cle] = len(self.pilotes)
                self.pilotes.append((noeud, np.asarray(ibm, dtype=np.float64)))
            return pilotes[cle]

        lignes, colonnes, poids_l = [], [], []          # Φ base : (sommet, pilote, poids)
        sommets_fichier, faces, instance_sommet, instance_faces = [], [], [], []
        signatures: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
        exclus_sans_poids = 0
        self.instances: list[dict[str, Any]] = []
        self.cibles: list[dict[str, Any]] = []          # blocs de morphing : instance, indice de cible
        cibles_lignes: list[np.ndarray] = []
        cibles_pilotes: list[np.ndarray] = []
        cibles_poids: list[np.ndarray] = []
        cibles_delta: list[np.ndarray] = []
        decalage = 0
        for prim in glb_lecture.primitives(gltf):
            brut = gltf["meshes"][prim["maillage"]]["primitives"][prim["primitive"]]
            if "POSITION" not in prim["attributs"]:
                continue
            compression = sorted(set((brut.get("extensions") or {})) & set(COMPRESSIONS))
            if compression:
                raise GeometrieNonLue("géométrie compressée non lue : %s" % ", ".join(compression))
            mode = int(brut.get("mode", 4))
            noeud = prim["noeud"]
            if mode != 4:
                limites.append("primitive %d du maillage %d (nœud %d) ignorée : mode de tracé %d, seuls les "
                               "triangles sont posés" % (prim["primitive"], prim["maillage"], noeud, mode))
                continue
            v = outils_rig._accesseur(gltf, binaire, prim["attributs"]["POSITION"])
            if not np.isfinite(v).all():
                raise ValueError("positions non finies (nœud %d)" % noeud)
            n = len(v)
            cibles_prim = [t for t in brut.get("targets", [])]
            mu0 = scene.poids_morphing(noeud, len(cibles_prim)) if cibles_prim else np.zeros(0)
            deltas = []
            for m, t in enumerate(cibles_prim):
                d = outils_rig._accesseur(gltf, binaire, t["POSITION"]) if "POSITION" in t else np.zeros((n, 3))
                if not np.isfinite(d).all():
                    raise ValueError("cible de morphing %d non finie (nœud %d)" % (m, noeud))
                if d.shape != v.shape:
                    raise ValueError("cible de morphing %d : %d déplacements pour %d sommets (nœud %d)"
                                     % (m, len(d), n, noeud))
                deltas.append(d)
                v = v + mu0[m] * d
            if "indices" in brut:
                f = outils_rig._accesseur(gltf, binaire, brut["indices"]).astype(np.int64).reshape(-1)
            else:
                f = np.arange(n, dtype=np.int64)
            f = f[: len(f) - len(f) % 3].reshape(-1, 3)
            if len(f) and (f.max() >= n or f.min() < 0):
                raise ValueError("indices de faces hors des sommets (nœud %d)" % noeud)
            i_peau = noeuds[noeud].get("skin")
            skinnee = i_peau is not None and "JOINTS_0" in prim["attributs"] and "WEIGHTS_0" in prim["attributs"]
            if i_peau is not None and not skinnee:
                limites.append("primitive du nœud %d liée à une peau sans JOINTS_0/WEIGHTS_0 : posée rigidement"
                               % noeud)
            if skinnee:
                peau = gltf["skins"][int(i_peau)]
                joints = [int(j) for j in peau.get("joints", [])]
                if any(not 0 <= j < len(noeuds) for j in joints):
                    raise ValueError("peau %d : articulation hors des nœuds" % int(i_peau))
                if "inverseBindMatrices" in peau:
                    ibm = outils_rig._accesseur(gltf, binaire, peau["inverseBindMatrices"]).reshape(-1, 4, 4)
                    ibm = ibm.transpose(0, 2, 1)
                    if len(ibm) < len(joints) or not np.isfinite(ibm).all():
                        raise ValueError("peau %d : matrices de liaison inverses manquantes ou non finies"
                                         % int(i_peau))
                else:
                    ibm = np.tile(np.eye(4), (len(joints), 1, 1))
                globaux = np.array([pilote(j, ibm[l]) for l, j in enumerate(joints)], dtype=np.int64)
                jeux_j, jeux_w, k = [], [], 0
                while "JOINTS_%d" % k in prim["attributs"] and "WEIGHTS_%d" % k in prim["attributs"]:
                    jeux_j.append(outils_rig._accesseur(gltf, binaire, prim["attributs"]["JOINTS_%d" % k])
                                  .astype(np.int64))
                    jeux_w.append(outils_rig._accesseur(gltf, binaire, prim["attributs"]["WEIGHTS_%d" % k]))
                    k += 1
                j_local, w = np.concatenate(jeux_j, axis=1), np.concatenate(jeux_w, axis=1)
                if not np.isfinite(w).all():
                    raise ValueError("poids non finis (nœud %d)" % noeud)
                if len(j_local) != n or len(w) != n:
                    raise ValueError("articulations ou poids en nombre différent des sommets (nœud %d)" % noeud)
                hors = (j_local < 0) | (j_local >= len(joints))
                if (hors & (w != 0)).any():
                    raise ValueError("peau %d : un sommet pondéré désigne une articulation inexistante" % int(i_peau))
                w = np.where(hors, 0.0, w)
                j_global = globaux[np.where(hors, 0, j_local)] if len(globaux) else np.zeros_like(j_local)
                # Un sommet sans aucun poids est placé par un viewer à l'origine : ses triangles ne disent rien
                # du mouvement du sujet et sont retirés, ce que les limites déclarent.
                sans_poids = w.sum(axis=1) <= 0
                if sans_poids.any():
                    garde = ~sans_poids[f].any(axis=1)
                    exclus_sans_poids += int((~garde).sum())
                    f = f[garde]
            else:
                j_global = np.full((n, 1), pilote(noeud, np.eye(4)), dtype=np.int64)
                w = np.ones((n, 1))
                if np.linalg.det(prim["matrice"][:3, :3]) < 0:
                    f = f[:, ::-1]
            actif = w != 0
            rangs = np.repeat(np.arange(n), w.shape[1])[actif.reshape(-1)]
            lignes.append(rangs + decalage)
            colonnes.append(j_global.reshape(-1)[actif.reshape(-1)])
            poids_l.append(w.reshape(-1)[actif.reshape(-1)])
            morph_anime = np.zeros(n, dtype=bool)
            for m, d in enumerate(deltas):
                bouge = np.abs(d).max(axis=1) > 0
                if noeud not in pistes_poids or not bouge.any():
                    continue
                morph_anime |= bouge
                self.cibles.append({"instance": len(self.instances), "noeud": noeud, "cible": m,
                                    "repos": float(mu0[m])})
                choisis = actif & bouge[:, None]
                r = np.repeat(np.arange(n), w.shape[1])[choisis.reshape(-1)]
                cibles_lignes.append(r + decalage)
                cibles_pilotes.append(j_global.reshape(-1)[choisis.reshape(-1)])
                cibles_poids.append(w.reshape(-1)[choisis.reshape(-1)])
                cibles_delta.append(d[r])
            # Signature de pose : pilotes actifs (rangés, les inactifs à la fin) et poids arrondis au quantum de
            # la simple précision. Deux sommets de même signature et de même position dans le fichier sont
            # posés à l'identique à tout instant ; un sommet déplacé par une cible animée est propre à sa
            # primitive.
            pil = np.where(actif, j_global, -1)
            ordre = np.argsort(np.where(pil >= 0, pil, np.iinfo(np.int64).max), axis=1, kind="stable")
            pil = np.take_along_axis(pil, ordre, axis=1)
            wq = np.where(pil >= 0, np.rint(np.take_along_axis(w, ordre, axis=1) / PRECISION_POIDS), 0)
            signatures.append((pil, wq.astype(np.int64), np.where(morph_anime, len(self.instances), -1)))
            sommets_fichier.append(v)
            faces.append(f + decalage)
            instance_sommet.append(np.full(n, len(self.instances), dtype=np.int64))
            instance_faces.append(np.full(len(f), len(self.instances), dtype=np.int64))
            self.instances.append({"noeud": noeud, "skinnee": skinnee, "maillage": prim["maillage"],
                                   "cibles": len(cibles_prim), "debut": decalage, "fin": decalage + n,
                                   "faces": len(f)})
            decalage += n
        if exclus_sans_poids:
            limites.append("%d triangle(s) touchant un sommet skinné sans aucun poids exclus (un viewer place ce "
                           "sommet à l'origine)" % exclus_sans_poids)
        self.nombre_pilotes = len(self.pilotes)
        if not faces or sum(len(f) for f in faces) == 0:
            raise ValueError("aucun triangle posable dans la scène affichée")
        k = self.nombre_pilotes
        v_tous = np.concatenate(sommets_fichier)
        l_tous, c_tous, w_tous = np.concatenate(lignes), np.concatenate(colonnes), np.concatenate(poids_l)
        homogene = np.column_stack([v_tous, np.ones(len(v_tous))])
        self.instance_sommet = np.concatenate(instance_sommet)
        faces_fichier = np.concatenate(faces)
        instance_face = np.concatenate(instance_faces)

        def construire(l: np.ndarray, c: np.ndarray, w: np.ndarray, x: np.ndarray, composantes: int, largeur: int):
            rang = np.repeat(l, composantes)
            col = (np.repeat(c, composantes) * 4 + np.tile(np.arange(composantes), len(c)))
            val = (w[:, None] * x[:, :composantes]).reshape(-1)
            return coo_matrix((val, (rang, col)), shape=(len(v_tous), largeur)).tocsr()

        phi = construire(l_tous, c_tous, w_tous, homogene[l_tous], 4, 4 * k)
        psi = coo_matrix((w_tous, (l_tous, c_tous)), shape=(len(v_tous), k)).tocsr()
        if self.cibles:
            blocs = [construire(l, c + s * k, w, d, 3, 4 * k * len(self.cibles))
                     for s, (l, c, w, d) in enumerate(zip(cibles_lignes, cibles_pilotes, cibles_poids, cibles_delta))]
            phi_cibles = blocs[0]
            for b in blocs[1:]:
                phi_cibles = phi_cibles + b
        else:
            phi_cibles = None

        # Pose de repos.
        self.repos_monde = scene.monde([], np.zeros(1))
        d_repos = self._matrices_pilotes(self.repos_monde, None)[0]
        x_repos = phi @ self._second_membre(d_repos)
        if not np.isfinite(x_repos).all():
            raise ValueError("pose de repos non finie")

        # Soudure, dans l'espace du fichier : d'abord à l'intérieur de chaque primitive (tolérance relative à son
        # étendue), puis entre grappes de primitives différentes qui portent la même signature de pose.
        largeur = max(s[0].shape[1] for s in signatures)
        signature = np.zeros((len(v_tous), 2 * largeur + 1), dtype=np.int64)
        signature[:, :largeur] = -1
        debut_s = 0
        for pil, wq, morph in signatures:
            c = pil.shape[1]
            signature[debut_s:debut_s + len(pil), :c] = pil
            signature[debut_s:debut_s + len(pil), largeur:largeur + c] = wq
            signature[debut_s:debut_s + len(pil), -1] = morph
            debut_s += len(pil)
        utilises = np.unique(faces_fichier)
        inst_u = self.instance_sommet[utilises]
        p_u = v_tous[utilises]
        tolerance_instance = np.zeros(len(self.instances))
        bornes = np.searchsorted(inst_u, np.arange(len(self.instances) + 1))
        for i in range(len(self.instances)):
            if bornes[i + 1] > bornes[i]:
                bloc = p_u[bornes[i]:bornes[i + 1]]
                tolerance_instance[i] = SOUDURE_RELATIVE * float(np.linalg.norm(np.ptp(bloc, axis=0)))
        tol_u = tolerance_instance[inst_u]
        grappe1 = _grappes(p_u, inst_u, tol_u)
        rep1 = np.full(int(grappe1.max()) + 1, len(p_u), dtype=np.int64)
        np.minimum.at(rep1, grappe1, np.arange(len(p_u)))
        sig_id = np.unique(signature[utilises[rep1]], axis=0, return_inverse=True)[1].reshape(-1)
        grappe = _grappes(p_u[rep1], sig_id, tol_u[rep1])[grappe1]
        nombre = int(grappe.max()) + 1
        rep = np.full(nombre, len(p_u), dtype=np.int64)
        np.minimum.at(rep, grappe, np.arange(len(p_u)))
        # Grappes rangées par la position au repos de leur représentant, et non par l'ordre du fichier : une soupe
        # de triangles et le même maillage indexé donnent le même maillage soudé, dans le même ordre.
        pr = x_repos[utilises[rep]]
        ordre = np.lexsort((pr[:, 2], pr[:, 1], pr[:, 0]))
        rang = np.empty(nombre, dtype=np.int64)
        rang[ordre] = np.arange(nombre)
        premier = utilises[rep[ordre]]
        inverse_fichier = np.full(len(v_tous), -1, dtype=np.int64)
        inverse_fichier[utilises] = rang[grappe]
        f_w = inverse_fichier[faces_fichier]
        garde = (f_w[:, 0] != f_w[:, 1]) & (f_w[:, 1] != f_w[:, 2]) & (f_w[:, 0] != f_w[:, 2])
        f_w, instance_face = f_w[garde], instance_face[garde]
        if len(f_w) == 0:
            raise ValueError("toutes les faces sont dégénérées après soudure")
        restants = np.unique(f_w)
        compact = np.full(len(premier), -1, dtype=np.int64)
        compact[restants] = np.arange(len(restants))
        self.faces = compact[f_w]
        self.instance_face = instance_face
        self.premier = premier[restants]
        inverse_fichier = np.where(inverse_fichier >= 0, compact[np.maximum(inverse_fichier, 0)], -1)
        representant = np.where(inverse_fichier >= 0, self.premier[np.maximum(inverse_fichier, 0)], -1)
        doublons = np.flatnonzero((inverse_fichier >= 0) & (representant != np.arange(len(v_tous))))
        self.doublons = doublons
        self.rep_doublons = inverse_fichier[doublons]
        self.couture = self.instance_sommet[doublons] == self.instance_sommet[self.premier[self.rep_doublons]]
        self.instance_soudee = self.instance_sommet[self.premier]

        self.phi = phi[self.premier]
        self.phi_d = phi[doublons]
        self.psi = psi[self.premier]
        self.phi_cibles = phi_cibles[self.premier] if phi_cibles is not None else None
        self.phi_cibles_d = phi_cibles[doublons] if phi_cibles is not None else None
        self.repos = x_repos[self.premier]
        self.repos_d = x_repos[doublons]
        self.fichier = v_tous[self.premier]
        self.sommets_fichier = int(len(v_tous))
        nw = len(self.premier)

        t = self.repos[self.faces]
        n0 = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        self.n0 = n0
        self.aire_face = 0.5 * np.linalg.norm(n0, axis=1)
        self.aire = float(self.aire_face.sum())
        if self.aire <= 0:
            raise ValueError("la surface au repos est d'aire nulle (toutes ses pièces à l'échelle zéro ?)")
        self.aire_sommet = np.bincount(self.faces.reshape(-1), weights=np.repeat(self.aire_face / 3.0, 3),
                                       minlength=nw)
        # Un sommet qui ne borde que des faces d'aire nulle au repos (une pièce à l'échelle zéro, que le clip fait
        # apparaître) n'est pas visible au repos : il ne fixe ni la taille ni le sol, mais il est posé et compte
        # dans les maxima du mouvement.
        self.visible = np.zeros(nw, dtype=bool)
        self.visible[np.unique(self.faces[self.aire_face > 0])] = True
        faces_nulles = int((self.aire_face <= 0).sum())
        if faces_nulles:
            limites.append("%d face(s) d'aire nulle au repos (pièce à l'échelle zéro, sommets confondus par la "
                           "pose) : sans masse dans les statistiques pondérées par l'aire, leurs sommets comptent "
                           "dans les maxima" % faces_nulles)
        self.taille = diametre(self.repos[self.visible])
        if self.taille <= 0:
            raise ValueError("la surface au repos est réduite à un point")
        self.sol = float(self.repos[self.visible, 1].min())
        aretes, compte, _ = outils_rig._aretes_et_incidence(self.faces, nw)
        self.aretes, self.compte_aretes = aretes, compte
        self.gram = _Gram(self.repos, self.faces)

        # Sommets d'instances différentes confondus au repos sans être soudés (pièces distinctes qui se touchent,
        # primitives aux poids différents le long d'une couture) : l'écart que la pose y ouvre est la séparation.
        self.paires = _paires_confondues(self.repos, self.instance_soudee,
                                         SOUDURE_RELATIVE * float(np.linalg.norm(np.ptp(self.repos[self.visible],
                                                                                       axis=0))))
        self.ecart_paires_repos = self.repos[self.paires[:, 0]] - self.repos[self.paires[:, 1]]

        # Points tirés sur la surface en proportion de l'aire : chaque point porte l'aire qu'il représente.
        nombre_p = _repartir(self.aire_face, POINTS_CINEMATIQUES)
        face_p, bary = _barycentres_sur_faces(nombre_p)
        self.poids_points = (self.aire_face[face_p] / nombre_p[face_p]) if len(face_p) else np.zeros(0)
        self.points = csr_matrix((bary.reshape(-1), (np.repeat(np.arange(len(face_p)), 3),
                                                     self.faces[face_p].reshape(-1))), shape=(len(face_p), nw))

        # Volume des composantes fermées (toute arête bordée par exactement deux faces).
        composante = outils_rig._composantes(nw, aretes)
        ouverte = np.zeros(int(composante.max()) + 1, dtype=bool)
        ouverte[composante[aretes[compte != 2, 0]]] = True
        self.faces_fermees = ~ouverte[composante[self.faces[:, 0]]]
        self.part_fermee = float(self.aire_face[self.faces_fermees].sum()) / self.aire

        # Partie linéaire de la transformation de chaque face (mélange de ses trois sommets, Ψ moyennée) : la
        # normale qu'une face devrait avoir à un instant est celle que cette transformation emporte. Les deux
        # arêtes de chaque face sont ramenées une fois pour toutes dans l'espace de liaison ; à chaque instant,
        # elles sont transportées par la transformation du moment et leur produit vectoriel donne cette normale
        # (A·e₁ × A·e₂ = cof(A)·(e₁ × e₂)), sans inverser une matrice par face et par instant.
        f_lignes = np.repeat(np.arange(len(self.faces)), 3)
        self.psi_faces = (coo_matrix((np.full(len(f_lignes), 1.0 / 3.0), (f_lignes, self.faces.reshape(-1))),
                                     shape=(len(self.faces), nw)).tocsr() @ self.psi).tocsr()
        moyenne = (self.psi_faces @ d_repos[:, :3, :3].reshape(k, 9)).reshape(-1, 3, 3)
        determinant = np.linalg.det(moyenne)
        echelle = np.abs(moyenne).max(axis=(1, 2)) ** 3
        self.evaluable = np.abs(determinant) > 1e-12 * np.maximum(echelle, 1e-300)
        inverse = np.zeros_like(moyenne)
        if self.evaluable.any():
            inverse[self.evaluable] = np.linalg.inv(moyenne[self.evaluable])
        self.arete1_liaison = np.einsum("fij,fj->fi", inverse, t[:, 1] - t[:, 0]).astype(np.float32)
        self.arete2_liaison = np.einsum("fij,fj->fi", inverse, t[:, 2] - t[:, 0]).astype(np.float32)
        self.ecart_doublons_repos = self.repos_d - self.repos[self.rep_doublons]
        self.skinnee_face = np.array([inst["skinnee"] for inst in self.instances], dtype=bool)[self.instance_face]

    # -- pose

    def _matrices_pilotes(self, monde: list[np.ndarray], n: int | None) -> np.ndarray:
        """D_k = G(nœud_k) · IBM_k pour chaque pilote : (N, K, 4, 4)."""
        n = n if n is not None else max([m.shape[0] for m in monde if m is not None and m.ndim == 3], default=1)
        d = np.empty((n, self.nombre_pilotes, 4, 4))
        for k, (noeud, ibm) in enumerate(self.pilotes):
            d[:, k] = np.broadcast_to(monde[noeud] @ ibm, (n, 4, 4))
        return d

    @staticmethod
    def _second_membre(d: np.ndarray) -> np.ndarray:
        """Matrices des pilotes (K, 4, 4) rangées pour Φ : ligne 4k + c, colonne d → D_k[d, c]."""
        return d[:, :3, :].transpose(0, 2, 1).reshape(-1, 3)

    def poser(self, d: np.ndarray, delta_poids: np.ndarray | None) -> tuple[np.ndarray, np.ndarray,
                                                                            np.ndarray | None]:
        """Sommets soudés, doublons, et part due au morphing, à un instant (matrices des pilotes `d`)."""
        second = self._second_membre(d)
        x = self.phi @ second
        xd = self.phi_d @ second
        morph = None
        if self.phi_cibles is not None and delta_poids is not None and np.any(delta_poids != 0):
            lineaire = second.copy()
            lineaire[3::4] = 0.0           # une cible déplace un vecteur : la translation du pilote ne s'applique pas
            bloc = np.concatenate([dp * lineaire for dp in delta_poids])
            morph = self.phi_cibles @ bloc
            x = x + morph
            xd = xd + self.phi_cibles_d @ bloc
        return x, xd, morph

    def lineaire_des_faces(self, d: np.ndarray) -> np.ndarray:
        k = self.nombre_pilotes
        return (self.psi_faces @ d[:, :3, :3].reshape(k, 9)).astype(np.float32).reshape(-1, 3, 3)

    # -- repos et liaison

    def repos_et_liaison(self) -> dict[str, Any]:
        """Écart entre la pose de repos et la pose de liaison des surfaces skinnées.

        La liaison est la géométrie du fichier (POSITION, poids de morphing de repos compris) : c'est le maillage
        tel que livré, celui que les matrices de liaison inverses ramènent aux articulations. Une similitude est
        d'abord retirée : le nœud qui porte une peau est ignoré par glTF et l'unité de l'espace de liaison peut
        différer de celle de la scène, ce qui n'est pas une déformation. Son échelle est la médiane de celle des
        triangles, sa rotation et sa translation les plus proches (Kabsch, pondéré par l'aire de liaison).
        """
        faces = self.faces[self.skinnee_face]
        if not len(faces):
            return {"mesurable": False, "motif": "aucune surface skinnée : le repos est la géométrie du fichier"}
        b, r = self.fichier, self.repos
        tb = b[faces]
        aire_b = 0.5 * np.linalg.norm(np.cross(tb[:, 1] - tb[:, 0], tb[:, 2] - tb[:, 0]), axis=1)
        total = float(aire_b.sum())
        if total <= 0:
            return {"mesurable": False, "motif": "surface skinnée d'aire nulle dans la pose de liaison"}
        # Facteur d'échelle : médiane, pondérée par l'aire, de l'échelle linéaire de chaque triangle. Une échelle
        # ajustée aux moindres carrés sur les positions absorberait une partie d'un pli (un bras plié est « plus
        # petit » qu'un bras droit) et ferait paraître étirées les parties restées rigides ; la médiane ne retient
        # que le changement d'unité que la plupart de la surface partage.
        tr_ = r[faces]
        aire_r = 0.5 * np.linalg.norm(np.cross(tr_[:, 1] - tr_[:, 0], tr_[:, 2] - tr_[:, 0]), axis=1)
        porte = aire_b > 0
        facteur = float(_centiles(np.sqrt(aire_r[porte] / aire_b[porte]), aire_b[porte], (50.0,))[0] or 0.0)
        if facteur <= 0:
            return {"mesurable": False, "motif": "surface skinnée d'aire nulle dans la pose de repos"}
        masse = np.bincount(faces.reshape(-1), weights=np.repeat(aire_b / 3.0, 3), minlength=len(b))
        s = np.flatnonzero(masse > 0)
        w = masse[s] / masse[s].sum()
        cb, cr = w @ b[s], w @ r[s]
        bb, rr = b[s] - cb, r[s] - cr
        u, _, vt = np.linalg.svd((w[:, None] * rr).T @ bb)
        signe = np.diag([1.0, 1.0, float(np.sign(np.linalg.det(u @ vt)) or 1.0)])
        rotation = u @ signe @ vt
        aligne = facteur * bb @ rotation.T + cr
        ecart = np.linalg.norm(aligne - r[s], axis=1) / self.taille
        p50, p95 = _centiles(ecart, w, (50.0, 95.0))
        gram = _Gram(facteur * b, faces)
        etirement, normale = gram.etirement(r)
        valide = gram.valide
        attendue = facteur * np.cross(tb[:, 1] - tb[:, 0], tb[:, 2] - tb[:, 0]) @ rotation.T
        a_repos = 0.5 * np.linalg.norm(normale, axis=1)
        effondre = a_repos < EFFONDRE * facteur ** 2 * aire_b
        retourne = (np.einsum("ij,ij->i", normale, attendue) < 0) & ~effondre
        angle = float(np.degrees(np.arccos(np.clip((np.trace(rotation) - 1.0) / 2.0, -1.0, 1.0))))
        return {"mesurable": True, "facteur_d_echelle": _r_sig(facteur), "rotation_retiree_deg": _r(angle, 4),
                "ecart_p50": _r(p50), "ecart_p95": _r(p95), "ecart_max": _r_sig(float(ecart.max())),
                "etirement_p99": _r(outils_rig._queue_ponderee(etirement[valide], aire_b[valide], 0.01))
                if valide.any() else None,
                "etirement_max": _r(float(etirement[valide].max())) if valide.any() else None,
                "part_aire_retournee": _r(float(aire_b[retourne].sum()) / total),
                "part_aire_effondree": _r(float(aire_b[effondre].sum()) / total)}


def _vectoriel(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Produit vectoriel ligne à ligne de deux tableaux (N, 3), sans les réarrangements de np.cross."""
    c = np.empty_like(a)
    c[:, 0] = a[:, 1] * b[:, 2] - a[:, 2] * b[:, 1]
    c[:, 1] = a[:, 2] * b[:, 0] - a[:, 0] * b[:, 2]
    c[:, 2] = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
    return c


# --------------------------------------------------------------------------- test de parité (dedans / dehors)

def _preparer_conteneur(sommets: np.ndarray, faces: np.ndarray) -> list[dict[str, Any]]:
    """Grille de triangles projetés, une par direction de rayon : un point est dedans si le rayon qui en part
    traverse la surface un nombre impair de fois. Le test de chaque triangle est exact (barycentrique)."""
    tri = sommets[faces]
    sortie = []
    for direction in DIRECTIONS_PARITE:
        droite, haut = solidite._repere(direction)
        x, y, z = tri @ droite, tri @ haut, tri @ direction
        x0, y0 = float(x.min()), float(y.min())
        cote = max(float(x.max()) - x0, float(y.max()) - y0) or 1.0
        g = int(np.clip(np.sqrt(len(faces)), 4, 512))
        pas = cote / g * (1 + 1e-9)
        ix0 = np.clip(((x.min(axis=1) - x0) / pas).astype(np.int64), 0, g - 1)
        ix1 = np.clip(((x.max(axis=1) - x0) / pas).astype(np.int64), 0, g - 1)
        iy0 = np.clip(((y.min(axis=1) - y0) / pas).astype(np.int64), 0, g - 1)
        iy1 = np.clip(((y.max(axis=1) - y0) / pas).astype(np.int64), 0, g - 1)
        largeur = ix1 - ix0 + 1
        nombre = largeur * (iy1 - iy0 + 1)
        t = np.repeat(np.arange(len(faces)), nombre)
        rang = np.arange(len(t)) - np.repeat(np.cumsum(nombre) - nombre, nombre)
        cellule = (iy0[t] + rang // largeur[t]) * g + ix0[t] + rang % largeur[t]
        ordre = np.argsort(cellule, kind="stable")
        debut = np.searchsorted(cellule[ordre], np.arange(g * g + 1))
        aire2 = (y[:, 1] - y[:, 2]) * (x[:, 0] - x[:, 2]) + (x[:, 2] - x[:, 1]) * (y[:, 0] - y[:, 2])
        sortie.append({"direction": direction, "droite": droite, "haut": haut, "x": x, "y": y, "z": z,
                       "x0": x0, "y0": y0, "pas": pas, "g": g, "triangles": t[ordre], "debut": debut,
                       "aire2": aire2})
    return sortie


def _dedans(conteneur: list[dict[str, Any]], points: np.ndarray, tolerance: float = 0.0) -> np.ndarray:
    """Points strictement dans le volume : traversées impaires, à la majorité des directions.

    Un point posé sur une face du conteneur (deux pièces en contact, faces coplanaires) est dedans ou dehors au
    gré de l'arrondi. Pour chaque direction, un point dont la droite traverse la surface à moins de `tolerance`
    de lui (en avant ou en arrière) est donc au contact, et vote dehors : la distance le long de la droite majore
    la distance à la surface, si bien qu'un tel point est à moins de la tolérance de la paroi.
    """
    votes = np.zeros(len(points), dtype=np.int64)
    for c in conteneur:
        au_contact = np.zeros(len(points), dtype=bool)
        px, py, pz = points @ c["droite"], points @ c["haut"], points @ c["direction"]
        ix = np.floor((px - c["x0"]) / c["pas"]).astype(np.int64)
        iy = np.floor((py - c["y0"]) / c["pas"]).astype(np.int64)
        dans_grille = (ix >= 0) & (ix < c["g"]) & (iy >= 0) & (iy < c["g"])
        idx = np.flatnonzero(dans_grille)
        cellule = iy[idx] * c["g"] + ix[idx]
        a, b = c["debut"][cellule], c["debut"][cellule + 1]
        nombre = b - a
        traversees = np.zeros(len(points), dtype=np.int64)
        bornes = np.searchsorted(np.cumsum(nombre), np.arange(0, nombre.sum() + CANDIDATS_PAR_LOT, CANDIDATS_PAR_LOT))
        bornes = np.unique(np.concatenate([[0], bornes, [len(idx)]]))
        for u, v in zip(bornes[:-1], bornes[1:]):
            if v <= u:
                continue
            n = nombre[u:v]
            local = np.repeat(np.arange(u, v), n)
            rang = np.arange(len(local)) - np.repeat(np.cumsum(n) - n, n)
            tr = c["triangles"][a[local] + rang]
            p = idx[local]
            x, y, z, aire2 = c["x"][tr], c["y"][tr], c["z"][tr], c["aire2"][tr]
            valide = aire2 != 0
            l0 = ((y[:, 1] - y[:, 2]) * (px[p] - x[:, 2]) + (x[:, 2] - x[:, 1]) * (py[p] - y[:, 2])) / np.where(
                valide, aire2, 1.0)
            l1 = ((y[:, 2] - y[:, 0]) * (px[p] - x[:, 2]) + (x[:, 0] - x[:, 2]) * (py[p] - y[:, 2])) / np.where(
                valide, aire2, 1.0)
            l2 = 1.0 - l0 - l1
            touche = valide & (l0 > 0) & (l1 > 0) & (l2 > 0)
            profondeur = l0 * z[:, 0] + l1 * z[:, 1] + l2 * z[:, 2]
            devant = touche & (profondeur > pz[p])
            np.add.at(traversees, p[devant], 1)
            proches = touche & (np.abs(profondeur - pz[p]) <= tolerance)
            au_contact[p[proches]] = True
        votes += (traversees % 2) * ~au_contact
    return votes * 2 > len(conteneur)


# --------------------------------------------------------------------------- statistiques

def _centiles(valeurs: np.ndarray, masses: np.ndarray, qs: tuple[float, ...]) -> list[float | None]:
    if len(valeurs) == 0 or float(masses.sum()) <= 0:
        return [None for _ in qs]
    return outils_rig._centiles(valeurs, masses, qs)


def _moyenne(valeurs: np.ndarray, masses: np.ndarray) -> float | None:
    total = float(masses.sum())
    return float((valeurs * masses).sum() / total) if total > 0 and len(valeurs) else None


def _resume(valeurs: np.ndarray, masses: np.ndarray, maximum: float | None = None) -> dict[str, Any]:
    p50, p95 = _centiles(valeurs, masses, (50.0, 95.0))
    return {"moyenne": _r(_moyenne(valeurs, masses)), "p50": _r(p50), "p95": _r(p95),
            "max": _r(maximum if maximum is not None else (float(valeurs.max()) if len(valeurs) else None))}


def _poids_temporels(n: int, h: float) -> np.ndarray:
    """Poids des trapèzes : une moyenne dans le temps ne dépend pas de la cadence."""
    if n == 1:
        return np.ones(1)
    w = np.full(n, h)
    w[0] = w[-1] = 0.5 * h
    return w


# --------------------------------------------------------------------------- mesure d'une animation

def _description(scene: _Scene, animation: dict, pistes: list[dict[str, Any]], rang: int,
                 primitives_affichees: list[dict[str, Any]]) -> dict:
    gltf = scene.gltf
    noeuds = scene.noeuds
    cles = [len(p["entree"]) for p in pistes]
    debut = min((float(p["entree"][0]) for p in pistes), default=0.0)
    fin = max((float(p["entree"][-1]) for p in pistes), default=0.0)
    intervalles = np.concatenate([np.diff(p["entree"]) for p in pistes if len(p["entree"]) > 1] or [np.zeros(0)])
    intervalles = intervalles[intervalles > 0]
    animes = {p["noeud"] for p in pistes if not p["constante"]}
    cibles = {p["noeud"] for p in pistes}
    articulations = sorted({int(j) for s in gltf.get("skins", []) for j in s.get("joints", [])})

    def hors_repos(p: dict[str, Any]) -> bool:
        if not p["constante"] or p["chemin"] == "weights":
            return False
        base = scene.trs[p["noeud"]]
        if base is None:
            return True
        rang_chemin = ("translation", "rotation", "scale").index(p["chemin"])
        v = echantillonner(p["entree"], p["valeurs"], p["interpolation"], np.zeros(1),
                           rotation=p["chemin"] == "rotation")[0]
        ref = base[rang_chemin]
        if p["chemin"] == "rotation":
            return abs(abs(float(v @ ref)) - 1.0) > PRECISION_CLE
        return float(np.abs(v - ref).max()) > PRECISION_CLE * _grandeur(np.concatenate([v, ref]), False)

    interpolations: dict[str, int] = {}
    chemins: dict[str, int] = {}
    for p in pistes:
        interpolations[p["interpolation"]] = interpolations.get(p["interpolation"], 0) + 1
        chemins[p["chemin"]] = chemins.get(p["chemin"], 0) + 1

    # Pilotage : un nœud bouge si lui ou un ancêtre porte une piste de repère non constante.
    animes_repere = {p["noeud"] for p in pistes if p["chemin"] != "weights" and not p["constante"]}
    bouge = np.zeros(len(noeuds), dtype=bool)
    for i in scene.ordre:
        p = scene.parent.get(i)
        bouge[i] = i in animes_repere or (p is not None and bool(bouge[p]))
    poids_animes = {p["noeud"] for p in pistes if p["chemin"] == "weights" and not p["constante"]}
    pilotees = 0
    for prim in primitives_affichees:
        noeud = prim["noeud"]
        i_peau = noeuds[noeud].get("skin")
        if i_peau is not None and "JOINTS_0" in prim["attributs"]:
            joints = gltf["skins"][int(i_peau)].get("joints", [])
            pilotee = any(bouge[int(j)] for j in joints if 0 <= int(j) < len(noeuds))
        else:
            pilotee = bool(bouge[noeud])
        pilotee = pilotee or (noeud in poids_animes and len(gltf["meshes"][prim["maillage"]]["primitives"]
                                                            [prim["primitive"]].get("targets", [])) > 0)
        pilotees += int(pilotee)
    pilotage: dict[str, Any] = {"primitives_affichees": len(primitives_affichees), "primitives_pilotees": pilotees,
                                "pilote_une_surface": pilotees > 0}
    if pilotees == 0:
        pilotage["motif"] = ("aucune piste non constante n'atteint une surface affichée (ni son nœud, ni une "
                             "articulation de sa peau, ni ses poids de morphing)") if animes else \
            "toutes les pistes sont constantes"
    return {
        "nom": animation.get("name"), "indice": rang,
        "debut_s": _r(debut), "fin_s": _r(fin), "duree_s": _r(fin - debut),
        "canaux": len(animation.get("channels", [])), "canaux_joues": len(pistes),
        "canaux_constants": int(sum(p["constante"] for p in pistes)),
        "canaux_constants_hors_repos": int(sum(hors_repos(p) for p in pistes)),
        "cles": int(sum(cles)), "cles_max_par_canal": int(max(cles, default=0)),
        "intervalle_median_des_cles_s": _r(float(np.median(intervalles))) if len(intervalles) else None,
        "interpolations": interpolations, "chemins": chemins,
        "noeuds": len(noeuds), "noeuds_cibles": len(cibles), "noeuds_animes": len(animes),
        "part_des_noeuds_animes": _r(len(animes) / len(noeuds)) if noeuds else None,
        "articulations": len(articulations),
        "articulations_animees": int(sum(1 for j in articulations if j in animes)),
        "part_des_articulations_animees": _r(sum(1 for j in articulations if j in animes) / len(articulations))
        if articulations else None,
        "pilotage": pilotage,
    }


def _instants(duree: float, cadence: float, limites: list[str], plafond: int = INSTANTS_MAX) -> np.ndarray:
    if duree <= 0:
        return np.zeros(1)
    intervalles = max(1, int(round(duree * cadence)))
    plafond = max(2, min(plafond, INSTANTS_MAX))
    if intervalles + 1 > plafond:
        motif = "%d instants au plus" % INSTANTS_MAX if plafond == INSTANTS_MAX else \
            "%d instants au plus pour tenir %.3g Go de repères posés" % (plafond, MEMOIRE_POSE / 1e9)
        limites.append("clip de %.3g s : %s, cadence ramenée de %g à %.4g par seconde"
                       % (duree, motif, cadence, (plafond - 1) / duree))
        intervalles = plafond - 1
    return np.linspace(0.0, 1.0, intervalles + 1)


def _bornes(pistes: list[dict[str, Any]]) -> tuple[float, float]:
    """Première et dernière clé, en pleine précision : la durée arrondie pour le rapport ne sert jamais au calcul,
    sans quoi le dernier instant tomberait avant la dernière clé et une boucle exacte ne se refermerait pas."""
    return (min((float(p["entree"][0]) for p in pistes), default=0.0),
            max((float(p["entree"][-1]) for p in pistes), default=0.0))


def _mesurer_animation(scene: _Scene, surface: _Surface, pistes: list[dict[str, Any]], description: dict,
                       cadence: float, limites: list[str]) -> dict[str, Any]:
    debut, fin = _bornes(pistes)
    duree = fin - debut
    garder = {noeud for noeud, _ in surface.pilotes} | {i for i, nd in enumerate(scene.noeuds)
                                                         if nd.get("mesh") is not None}
    plafond = int(MEMOIRE_POSE // (128 * max(1, surface.nombre_pilotes + len(garder))))
    fractions = _instants(duree, cadence, limites, plafond)
    instants = debut + duree * fractions
    instants[-1] = fin
    n = len(instants)
    h = duree / (n - 1) if n > 1 else 0.0
    monde = scene.monde(pistes, instants, garder)
    d = surface._matrices_pilotes(monde, n)
    diag = surface.taille
    immobile = IMMOBILE_RELATIF * diag
    tolerance = CONTACT_RELATIF * diag

    # Poids de morphing animés, écart au repos par cible.
    delta = None
    if surface.cibles:
        delta = np.zeros((n, len(surface.cibles)))
        par_noeud = {p["noeud"]: p for p in pistes if p["chemin"] == "weights"}
        for s, c in enumerate(surface.cibles):
            p = par_noeud.get(c["noeud"])
            if p is not None:
                valeurs = echantillonner(p["entree"], p["valeurs"], p["interpolation"], instants)
                delta[:, s] = valeurs[:, c["cible"]] - c["repos"]

    nw = len(surface.premier)
    faces = surface.faces
    nf = len(faces)
    pas_def = int(np.ceil(nf * n / BUDGET_DEFORMATION))
    instants_def = set(range(0, n, max(1, pas_def))) | {n - 1}
    if pas_def > 1:
        limites.append("déformation lue un instant sur %d (%d faces × %d instants au-delà du budget de %.0f)"
                       % (pas_def, nf, n, BUDGET_DEFORMATION))
    valide_e = surface.gram.valide
    aire_e = surface.aire_face[valide_e]
    paire_a, paire_b = surface.paires[:, 0], surface.paires[:, 1]
    v0_ferme = None
    if surface.faces_fermees.any():
        f_fermees = faces[surface.faces_fermees]
        c_repos = surface.repos.mean(axis=0)
        v0_ferme = float(outils_rig._volumes(surface.repos, f_fermees, c_repos).sum())

    pts = np.empty((n, surface.points.shape[0], 3))
    centre = np.empty((n, 3))
    plus_bas = np.empty(n)
    amplitude2 = np.zeros(nw)
    pas_max = np.zeros(max(n - 1, 0))
    acc_max = jerk_max = 0.0
    fenetre: list[np.ndarray] = []
    morph_max2 = np.zeros(nw) if surface.cibles else None
    morph_instant = np.zeros(n)
    deformation = {"instant": [], "etirement_p99": [], "etirement_max": [], "retournes": [], "effondres": [],
                   "fissure": [], "separation": [], "volume": []}
    premier_x = None
    for i in range(n):
        x, xd, morph = surface.poser(d[i], None if delta is None else delta[i])
        if not np.isfinite(x).all():
            raise ValueError("pose non finie à t = %.4g s" % instants[i])
        pts[i] = surface.points @ x
        centre[i] = surface.aire_sommet @ x / surface.aire
        plus_bas[i] = float(x[:, 1].min())
        if premier_x is None:
            premier_x = x
        else:
            np.maximum(amplitude2, np.einsum("ij,ij->i", x - premier_x, x - premier_x), out=amplitude2)
            ecart = x - fenetre[-1]
            pas_max[i - 1] = float(np.sqrt(np.einsum("ij,ij->i", ecart, ecart).max()))
        fenetre.append(x)
        if len(fenetre) >= 3:
            a = fenetre[-1] - 2 * fenetre[-2] + fenetre[-3]
            acc_max = max(acc_max, float(np.sqrt(np.einsum("ij,ij->i", a, a).max())))
        if len(fenetre) >= 4:
            j = fenetre[-1] - 3 * fenetre[-2] + 3 * fenetre[-3] - fenetre[-4]
            jerk_max = max(jerk_max, float(np.sqrt(np.einsum("ij,ij->i", j, j).max())))
            fenetre.pop(0)
        if morph is not None and morph_max2 is not None:
            m2 = np.einsum("ij,ij->i", morph, morph)
            np.maximum(morph_max2, m2, out=morph_max2)
            morph_instant[i] = float(np.sqrt(m2.max()))
        if i not in instants_def:
            continue
        # Déformation à cet instant, relative au repos, en double précision : les arêtes se calculent comme des
        # différences de coordonnées absolues, qu'un modèle posé loin de l'origine rendrait illisibles en simple
        # précision (l'arrondi y est relatif à la coordonnée, pas à l'arête).
        etirement, n1 = surface.gram.etirement(x)
        a1 = 0.5 * np.sqrt(np.einsum("ij,ij->i", n1, n1))
        etirement = etirement[valide_e]
        e99 = outils_rig._queue_ponderee(etirement, aire_e, 0.01) if len(etirement) else None
        lin = surface.lineaire_des_faces(d[i])
        attendue = _vectoriel(np.einsum("fij,fj->fi", lin, surface.arete1_liaison),
                              np.einsum("fij,fj->fi", lin, surface.arete2_liaison))
        retourne = surface.evaluable & (np.einsum("ij,ij->i", n1, attendue, dtype=np.float64) < 0)
        effondre = a1 < EFFONDRE * surface.aire_face
        deformation["instant"].append(i)
        deformation["etirement_p99"].append(e99)
        deformation["etirement_max"].append(float(etirement.max()) if len(etirement) else None)
        deformation["retournes"].append(float(surface.aire_face[retourne & ~effondre].sum()) / surface.aire)
        deformation["effondres"].append(float(surface.aire_face[effondre].sum()) / surface.aire)
        separation = []
        if len(surface.doublons):
            ecart = xd - x[surface.rep_doublons] - surface.ecart_doublons_repos
            ouverture = np.sqrt(np.einsum("ij,ij->i", ecart, ecart)) / diag
            deformation["fissure"].append(float(ouverture[surface.couture].max()) if surface.couture.any() else None)
            if (~surface.couture).any():
                separation.append(float(ouverture[~surface.couture].max()))
        if len(paire_a):
            ecart = x[paire_a] - x[paire_b] - surface.ecart_paires_repos
            separation.append(float(np.sqrt(np.einsum("ij,ij->i", ecart, ecart).max())) / diag)
        deformation["separation"].append(max(separation) if separation else None)
        if v0_ferme is not None:
            v1 = float(outils_rig._volumes(x, faces[surface.faces_fermees], centre[i]).sum())
            deformation["volume"].append((v1 - v0_ferme) / abs(v0_ferme) if v0_ferme != 0 else None)
    dernier_x = fenetre[-1]

    w_t = _poids_temporels(n, h)
    w_p = surface.poids_points
    rapport: dict[str, Any] = {}

    # Amplitude.
    amp_points = np.linalg.norm(pts - pts[0], axis=2).max(axis=0) / diag
    amp_max = float(np.sqrt(amplitude2.max())) / diag
    fige = amp_max <= IMMOBILE_RELATIF
    rapport["amplitude"] = {
        "mesurable": True, "fige": bool(fige),
        "mediane": _r(_centiles(amp_points, w_p, (50.0,))[0]), "p95": _r(_centiles(amp_points, w_p, (95.0,))[0]),
        "max": _r_sig(amp_max),
        "part_de_la_surface_qui_bouge": _r(float((surface.aire_sommet * (np.sqrt(amplitude2) > immobile)).sum())
                                           / surface.aire)}

    # Trajectoire d'ensemble.
    net = centre[-1] - centre[0]
    chemin = float(np.linalg.norm(np.diff(centre, axis=0), axis=1).sum()) if n > 1 else 0.0
    rapport["trajectoire"] = {
        "mesurable": True,
        "deplacement_net": _r(float(np.linalg.norm(net)) / diag),
        "deplacement_net_horizontal": _r(float(np.linalg.norm(net[[0, 2]])) / diag),
        "deplacement_net_vertical": _r(float(net[1]) / diag),
        "chemin_parcouru": _r(chemin / diag),
        "rectitude": _r(float(np.linalg.norm(net)) / chemin) if chemin > immobile else None,
        "sur_place": bool(float(np.linalg.norm(net)) <= tolerance)}

    # Fermeture de boucle et continuité.
    if n < 2:
        rapport["fermeture_de_boucle"] = {"mesurable": False, "motif": "clip de durée nulle : une seule pose"}
        rapport["continuite"] = {"mesurable": False, "motif": "clip de durée nulle : une seule pose"}
    else:
        relatif = (pts[-1] - centre[-1]) - (pts[0] - centre[0])
        ecart_p = np.linalg.norm(relatif, axis=1) / diag
        ecart_sommets = np.linalg.norm((dernier_x - centre[-1]) - (premier_x - centre[0]), axis=1) / diag
        pas_relatif = np.linalg.norm(np.diff(pts, axis=0) - np.diff(centre, axis=0)[:, None, :], axis=2) / diag
        pas_moyen = _moyenne(pas_relatif.mean(axis=0), w_p)
        p50, p95 = _centiles(ecart_p, w_p, (50.0, 95.0))
        rapport["fermeture_de_boucle"] = {
            "mesurable": True, "ecart_p50": _r(p50), "ecart_p95": _r(p95), "ecart_max": _r_sig(float(ecart_sommets.max())),
            "ecart_moyen": _r(_moyenne(ecart_p, w_p)),
            "ecart_moyen_sur_pas_moyen": _r(_moyenne(ecart_p, w_p) / pas_moyen, 4) if pas_moyen and pas_moyen > 0
            else None,
            "pas_de_mesure_s": _r(h)}
        vitesse = np.linalg.norm(np.diff(pts, axis=0), axis=2) / h * duree / diag
        masses_v = np.outer(np.full(n - 1, h), w_p)
        continuite: dict[str, Any] = {
            "mesurable": True, "pas_de_mesure_s": _r(h),
            "vitesse": _resume(vitesse.reshape(-1), masses_v.reshape(-1), float(pas_max.max()) / h * duree / diag)}
        if n >= 3:
            acc = np.linalg.norm(pts[2:] - 2 * pts[1:-1] + pts[:-2], axis=2) / h ** 2 * duree ** 2 / diag
            continuite["acceleration"] = _resume(acc.reshape(-1), np.outer(w_t[1:-1], w_p).reshape(-1),
                                                 acc_max / h ** 2 * duree ** 2 / diag)
        if n >= 4:
            jerk = np.linalg.norm(pts[3:] - 3 * pts[2:-1] + 3 * pts[1:-2] - pts[:-3], axis=2) / h ** 3 * duree ** 3 / diag
            continuite["a_coup"] = _resume(jerk.reshape(-1), np.outer(np.full(n - 3, h), w_p).reshape(-1),
                                           jerk_max / h ** 3 * duree ** 3 / diag)
        pire = int(np.argmax(pas_max))
        mediane = float(np.median(pas_max))
        moyen = float(pas_max.mean())
        continuite["saut"] = {
            "pas_max": _r_sig(float(pas_max[pire]) / diag), "pas_median": _r_sig(mediane / diag),
            "saut_sur_median": _r(float(pas_max[pire]) / mediane, 4) if mediane > immobile else None,
            "saut_sur_moyen": _r(float(pas_max[pire]) / moyen, 4) if moyen > immobile else None,
            "intervalle_du_pire_saut_s": [_r(float(instants[pire])), _r(float(instants[pire + 1]))],
            "instant_du_pire_saut_s": _r(float(instants[pire + 1]))}
        if mediane <= immobile:
            continuite["saut"]["motif"] = "déplacement médian nul : la moitié des intervalles au moins sont immobiles"
        rapport["continuite"] = continuite

    # Déformation au cours du temps.
    rapport["deformation"] = _resumer_deformation(deformation, instants, surface, v0_ferme)

    # Sol.
    rapport["sol"] = _sol(pts, centre, plus_bas, surface, instants, h, w_t, tolerance)

    # Morphing.
    if morph_max2 is not None and delta is not None and np.any(delta != 0):
        pire_m = int(np.argmax(morph_instant))
        par_cible = []
        for s, c in enumerate(surface.cibles):
            ecart = delta[:, s] + c["repos"]
            par_cible.append({"noeud": scene.noeuds[c["noeud"]].get("name") or "noeud_%d" % c["noeud"],
                              "cible": c["cible"], "poids_min": _r(float(ecart.min())),
                              "poids_max": _r(float(ecart.max())), "amplitude_des_poids": _r(float(np.ptp(ecart)))})
        par_morph = np.sqrt(morph_max2) / diag
        rapport["morphing"] = {
            "mesurable": True, "cibles_jouees": len(surface.cibles),
            "cibles_animees": int(sum(1 for x in par_cible if x["amplitude_des_poids"] and x["amplitude_des_poids"] > 0)),
            "amplitude_des_poids_max": _r(max(float(np.ptp(delta[:, s])) for s in range(len(surface.cibles)))),
            "deplacement_max": _r_sig(float(par_morph.max())),
            "deplacement_moyen": _r(float((surface.aire_sommet * par_morph).sum()) / surface.aire),
            "instant_du_deplacement_max_s": _r(float(instants[pire_m])), "par_cible": par_cible[:32]}
    else:
        rapport["morphing"] = {"mesurable": False, "motif": "aucune cible de morphing animée sur une surface affichée"}

    rapport["pieces_rigides"] = _pieces_rigides(scene, surface, monde, instants)
    rapport["instants"] = {"nombre": n, "pas_s": _r(h), "cadence_effective": _r((n - 1) / duree) if duree > 0 else None}
    return rapport


def _pire(valeurs: list, instants: np.ndarray, indices: list[int], minimum: bool = False) -> dict[str, Any]:
    paires = [(v, i) for v, i in zip(valeurs, indices) if v is not None]
    if not paires:
        return {"valeur": None, "instant_s": None}
    v, i = (min if minimum else max)(paires, key=lambda x: x[0])
    return {"valeur": _r_sig(v), "instant_s": _r(float(instants[i]))}


def _resumer_deformation(deformation: dict[str, list], instants: np.ndarray, surface: _Surface,
                         v0: float | None) -> dict[str, Any]:
    idx = deformation["instant"]

    def moyenne(valeurs: list) -> float | None:
        connues = [v for v in valeurs if v is not None]
        return _r(float(np.mean(connues))) if connues else None

    sortie: dict[str, Any] = {
        "mesurable": True, "instants_mesures": len(idx),
        "etirement_p99": {**_pire(deformation["etirement_p99"], instants, idx),
                          "moyenne_dans_le_temps": moyenne(deformation["etirement_p99"])},
        "etirement_max": _pire(deformation["etirement_max"], instants, idx),
        "part_triangles_retournes": {**_pire(deformation["retournes"], instants, idx),
                                     "moyenne_dans_le_temps": _r(float(np.mean(deformation["retournes"])))},
        "part_triangles_effondres": {**_pire(deformation["effondres"], instants, idx),
                                     "moyenne_dans_le_temps": _r(float(np.mean(deformation["effondres"])))},
        "part_aire_sans_normale_attendue": _r(float(surface.aire_face[~surface.evaluable].sum()) / surface.aire),
    }
    couture = int(surface.couture.sum())
    if couture:
        sortie["fissure_coutures"] = {"mesurable": True, "sommets_confondus": couture,
                                      **_pire(deformation["fissure"], instants, idx)}
    else:
        sortie["fissure_coutures"] = {"mesurable": False,
                                      "motif": "aucun sommet confondu au repos dans une même primitive"}
    autres = int((~surface.couture).sum()) + len(surface.paires)
    if autres:
        sortie["separation_entre_primitives"] = {"mesurable": True, "sommets_confondus": autres,
                                                 **_pire(deformation["separation"], instants, idx)}
    else:
        sortie["separation_entre_primitives"] = {"mesurable": False,
                                                 "motif": "aucun sommet de deux primitives confondu au repos"}
    if v0 is None or v0 == 0:
        sortie["volume"] = {"mesurable": False, "motif": "aucune composante fermée : pas de volume enclos"
                            if v0 is None else "volume enclos nul au repos"}
    else:
        sortie["volume"] = {"mesurable": True, "part_aire_fermee": _r_sig(surface.part_fermee),
                            "variation_min": _pire(deformation["volume"], instants, idx, minimum=True),
                            "variation_max": _pire(deformation["volume"], instants, idx)}
    return sortie


def _sol(pts: np.ndarray, centre: np.ndarray, plus_bas: np.ndarray, surface: _Surface, instants: np.ndarray,
         h: float, w_t: np.ndarray, tolerance: float) -> dict[str, Any]:
    diag = surface.taille
    duree = float(instants[-1] - instants[0])
    sol = surface.sol
    penetration = np.maximum(0.0, sol - plus_bas)
    vol = np.maximum(0.0, plus_bas - sol)
    total_t = float(w_t.sum())
    sortie: dict[str, Any] = {
        "mesurable": True, "tolerance_de_contact": _r(CONTACT_RELATIF),
        "penetration": {"max": _r_sig(float(penetration.max()) / diag),
                        "moyenne_dans_le_temps": _r(float((penetration * w_t).sum()) / total_t / diag),
                        "instant_max_s": _r(float(instants[int(np.argmax(penetration))])),
                        "part_du_temps_sous_le_sol": _r(float(w_t[plus_bas < sol - tolerance].sum()) / total_t)},
        "vol": {"max": _r_sig(float(vol.max()) / diag),
                "moyenne_dans_le_temps": _r(float((vol * w_t).sum()) / total_t / diag),
                "part_du_temps_sans_contact": _r(float(w_t[plus_bas > sol + tolerance].sum()) / total_t)}}
    w_p = surface.poids_points
    if len(pts) < 2:
        sortie["glissement"] = {"mesurable": False, "motif": "clip de durée nulle : aucun intervalle"}
        return sortie
    contact = pts[:, :, 1] <= sol + tolerance
    # Part de chaque intervalle passée au contact, la hauteur étant interpolée linéairement entre ses deux
    # bouts : un point qui touche ou quitte le sol entre deux instants glisse pendant cette part seulement. Ne
    # compter que les intervalles au contact aux deux bouts perdrait l'arrivée et le départ de chaque appui,
    # d'autant plus que la cadence est basse.
    plan = sol + tolerance
    y0, y1 = pts[:-1, :, 1], pts[1:, :, 1]
    bas, haut = np.minimum(y0, y1), np.maximum(y0, y1)
    ecart = haut - bas
    appui = np.where(haut <= plan, 1.0, np.where(bas > plan, 0.0,
                                                 (plan - bas) / np.where(ecart > 0, ecart, 1.0)))
    jamais = ~contact.any(axis=0)
    if not (appui > 0).any():
        sortie["glissement"] = {"mesurable": False, "motif": "aucun point au contact du sol pendant deux instants "
                                                             "voisins"}
        sortie["glissement"]["part_aire_au_contact_au_moins_une_fois"] = _r(float(w_p[~jamais].sum()) / float(w_p.sum()))
        return sortie
    pas_xz = np.diff(pts[:, :, [0, 2]], axis=0)
    # Le déplacement d'ensemble est le déplacement net du centre réparti uniformément sur le clip (le tapis
    # roulant d'un cycle) : retirer le pas instantané du centre ferait glisser un pied planté chaque fois que le
    # corps oscille au-dessus de lui.
    pas_centre = np.broadcast_to((centre[-1, [0, 2]] - centre[0, [0, 2]]) / (len(pts) - 1), (len(pts) - 1, 1, 2))
    resultat: dict[str, Any] = {"mesurable": True,
                                "part_aire_au_contact_au_moins_une_fois": _r(float(w_p[~jamais].sum())
                                                                              / float(w_p.sum()))}
    touche = ~jamais
    for nom, pas in (("monde", pas_xz), ("sans_deplacement_d_ensemble", pas_xz - pas_centre)):
        longueur = np.linalg.norm(pas, axis=2)
        glisse = (longueur * appui).sum(axis=0) / diag
        p50, p95 = _centiles(glisse[touche], w_p[touche], (50.0, 95.0))
        en_appui = appui > 0
        vitesse = longueur[en_appui] / h * duree / diag
        masse = (np.broadcast_to(w_p, appui.shape) * appui)[en_appui] * h
        moyenne_v = _moyenne(vitesse, masse)
        ecart_type = float(np.sqrt(_moyenne((vitesse - moyenne_v) ** 2, masse))) if moyenne_v is not None else None
        resultat[nom] = {
            "glissement_moyen": _r(_moyenne(glisse[touche], w_p[touche])), "glissement_p50": _r(p50),
            "glissement_p95": _r(p95), "glissement_max": _r_sig(float(glisse.max())),
            "vitesse_des_appuis_moyenne": _r(moyenne_v),
            "vitesse_des_appuis_ecart_type_sur_moyenne": _r(ecart_type / moyenne_v, 4)
            if moyenne_v and moyenne_v > IMMOBILE_RELATIF else None}
    sortie["glissement"] = resultat
    return sortie


# --------------------------------------------------------------------------- pièces rigides

def _pieces(scene: _Scene, surface: _Surface) -> list[dict[str, Any]]:
    """Pièces rigides : surface de chaque nœud non skinné, dans le repère local de ce nœud.

    Les coordonnées locales sont celles du fichier (les sommets soudés d'une pièce sont pilotés par son seul nœud) :
    elles existent même quand le nœud est à l'échelle zéro au repos, où l'inverse de son repère n'existe pas.
    """
    par_noeud: dict[int, list[int]] = {}
    for k, inst in enumerate(surface.instances):
        if not inst["skinnee"]:
            par_noeud.setdefault(inst["noeud"], []).append(k)
    sortie = []
    for noeud, instances in par_noeud.items():
        masque = np.isin(surface.instance_face, instances)
        faces = surface.faces[masque]
        if len(faces) == 0:
            continue
        utilises, local_faces = np.unique(faces, return_inverse=True)
        local_faces = local_faces.reshape(-1, 3)
        local = surface.fichier[utilises]
        t = local[local_faces]
        aire_f = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
        if float(aire_f.sum()) <= 0:
            continue
        _, compte, _ = outils_rig._aretes_et_incidence(local_faces, len(utilises))
        nombre = _repartir(aire_f, POINTS_PAR_PIECE)
        face_p, bary = _barycentres_sur_faces(nombre)
        points = np.einsum("pk,pkd->pd", bary, t[face_p])
        g = surface.repos_monde[noeud]
        sortie.append({"noeud": noeud, "nom": scene.noeuds[noeud].get("name") or "noeud_%d" % noeud,
                       "repos_monde": g[0] if g.ndim == 3 else g, "local": local, "faces": local_faces,
                       "ferme": bool(len(compte) and (compte == 2).all()),
                       "points": points, "poids_points": aire_f[face_p] / nombre[face_p],
                       "centre": (aire_f[:, None] * t.mean(axis=1)).sum(axis=0) / aire_f.sum(),
                       "taille_locale": diametre(local),
                       "aire": float(surface.aire_face[masque].sum())})
    return sortie


def _support(scene: _Scene, noeud: int) -> int | None:
    """Plus proche ancêtre qui porte une surface : c'est par rapport à lui qu'une roue tourne sur son moyeu."""
    p = scene.parent.get(noeud)
    while p is not None and scene.noeuds[p].get("mesh") is None:
        p = scene.parent.get(p)
    return p


def _rotvec(r: np.ndarray) -> np.ndarray:
    from scipy.spatial.transform import Rotation

    return Rotation.from_matrix(np.stack([outils_rig._orthonorme(m) for m in r])).as_rotvec()


def _inversible(m: np.ndarray) -> bool:
    """Toutes les parties linéaires d'une pile de repères sont-elles inversibles (aucune échelle nulle) ?"""
    lineaire = m[..., :3, :3]
    echelle = np.abs(lineaire).max(axis=(-2, -1)) ** 3
    return bool((np.abs(np.linalg.det(lineaire)) > 1e-12 * np.maximum(echelle, 1e-300)).all()
                and (echelle > 0).all())


def _centre_inertiel(l: np.ndarray, centre: np.ndarray) -> np.ndarray | None:
    """Écart, dans le repère de la pièce, du centre de la pièce au point dont l'accélération est la plus petite.

    Un point b de la pièce est en L_i · b à l'instant i ; son accélération par différences secondes est
    A_i · b + c_i, affine en b. Le point qui la minimise au sens des moindres carrés sur tout le clip est celui qui
    se meut uniformément : le point fixe d'une charnière, le moyeu d'une roue qui roule sans glisser. Le long d'un
    axe fixe, tous les points conviennent : la solution de plus petite norme prend le plus proche du centre.
    """
    if len(l) < 3:
        return None
    a = l[2:, :3, :3] - 2.0 * l[1:-1, :3, :3] + l[:-2, :3, :3]
    c = l[2:, :3, 3] - 2.0 * l[1:-1, :3, 3] + l[:-2, :3, 3]
    second = -(a @ centre + c)
    systeme = a.reshape(-1, 3)
    if not np.abs(systeme).max(initial=0.0) > 0:
        return None
    return np.linalg.lstsq(systeme, second.reshape(-1), rcond=RANG_RELATIF)[0]


def _pieces_rigides(scene: _Scene, surface: _Surface, monde: list[np.ndarray], instants: np.ndarray) -> dict[str, Any]:
    pieces = _pieces(scene, surface)
    if not pieces:
        return {"mesurable": False, "motif": "aucune pièce rigide : toute la surface est skinnée"}
    n = len(instants)

    def repere(noeud: int) -> np.ndarray:
        g = monde[noeud]
        return np.broadcast_to(g, (n, 4, 4)) if g.ndim == 2 else g

    animees = []
    for p in pieces:
        g = repere(p["noeud"])
        # Une pièce est animée si l'un de ses points s'écarte de sa position initiale de plus que le quantum de
        # la taille du modèle (le même critère que « fige ») ; les coins de sa boîte englobante majorent ce
        # déplacement, qui est affine dans la pièce.
        coins = np.array(np.meshgrid(*zip(p["local"].min(axis=0), p["local"].max(axis=0)))).reshape(3, -1).T
        position = np.einsum("nij,kj->nki", g[:, :3, :3], coins) + g[:, None, :3, 3]
        p["anime"] = bool(np.abs(position - position[:1]).max() > IMMOBILE_RELATIF * surface.taille)
        if p["anime"]:
            animees.append(p)
    if not animees:
        return {"mesurable": False, "motif": "aucune pièce rigide animée (%d pièce(s) immobile(s))" % len(pieces)}
    animees.sort(key=lambda p: -p["aire"])
    limites = []
    if len(animees) > PIECES_MAX:
        limites.append("%d pièces animées : les %d plus grandes par l'aire sont décrites" % (len(animees), PIECES_MAX))
    rapports = []
    for p in animees[:PIECES_MAX]:
        g = repere(p["noeud"])
        s = _support(scene, p["noeud"])
        nom_support = None if s is None else (scene.noeuds[s].get("name") or "noeud_%d" % s)
        if s is not None and not _inversible(repere(s)):
            limites.append("pièce %s : son support %s passe par une échelle nulle, la pièce est décrite dans le "
                           "repère du monde" % (p["nom"], nom_support))
            s = None
        l = np.linalg.inv(repere(s)) @ g if s is not None else np.array(g)
        rapport: dict[str, Any] = {"noeud": p["nom"], "part_aire": _r(p["aire"] / surface.aire),
                                   "repere": "support : %s" % nom_support if s is not None else "monde"}
        if not _inversible(l):
            rapport["rotation"] = {"mesurable": False, "motif": "la pièce passe par une échelle nulle pendant le "
                                                                "clip : sa rotation n'est pas définie"}
            rapports.append(rapport)
            continue
        taille = diametre(p["local"] @ l[0, :3, :3].T)
        centre = (l[:, :3, :3] @ p["centre"]) + l[:, :3, 3]
        rapport["chemin_du_centre"] = _r(float(np.linalg.norm(np.diff(centre, axis=0), axis=1).sum()) / taille) \
            if taille > 0 and n > 1 else None
        if n < 2 or taille <= 0:
            rapport["rotation"] = {"mesurable": False, "motif": "clip de durée nulle" if n < 2 else "pièce sans taille"}
            rapports.append(rapport)
            continue
        relatif = l[1:] @ np.linalg.inv(l[:-1])
        vecteur = _rotvec(relatif[:, :3, :3])
        theta = np.linalg.norm(vecteur, axis=1)
        depuis_debut = np.linalg.norm(_rotvec((l @ np.linalg.inv(l[0]))[:, :3, :3]), axis=1)
        tourne = theta > ANGLE_NUL
        if not tourne.any():
            rapport["rotation"] = {"mesurable": False, "motif": "la pièce se déplace sans tourner dans son repère"}
            rapports.append(rapport)
            continue
        axe = np.zeros_like(vecteur)
        axe[tourne] = vecteur[tourne] / theta[tourne, None]
        dispersion = (theta[tourne, None, None] * axe[tourne, :, None] * axe[tourne, None, :]).sum(axis=0)
        moyen = np.linalg.eigh(dispersion)[1][:, -1]
        if float((theta[tourne] * (axe[tourne] @ moyen)).sum()) < 0:
            moyen = -moyen
        ecart_axe = np.arccos(np.clip(np.abs(axe[tourne] @ moyen), 0.0, 1.0))
        distances, pieds = [], []
        for i in np.flatnonzero(tourne):
            r_i, d_i, a_i = relatif[i, :3, :3], relatif[i, :3, 3], axe[i]
            perpendiculaire = d_i - (d_i @ a_i) * a_i
            point = np.linalg.lstsq(np.eye(3) - r_i, perpendiculaire, rcond=None)[0]
            c = centre[i]
            distances.append(float(np.linalg.norm(np.cross(c - point, a_i))))
            pieds.append(point + ((c - point) @ a_i) * a_i)
        w = theta[tourne]
        pieds = np.asarray(pieds)
        pied_moyen = (w[:, None] * pieds).sum(axis=0) / w.sum()
        hors_axe = pieds - pied_moyen
        hors_axe = hors_axe - (hors_axe @ moyen)[:, None] * moyen
        ecart_centre = _centre_inertiel(l, p["centre"])
        rapport["rotation"] = {
            "mesurable": True,
            "amplitude_angulaire_totale_deg": _deg(float(theta.sum())),
            "angle_max_depuis_le_debut_deg": _deg(float(depuis_debut.max())),
            "axe_moyen": [_r(float(v), 4) for v in moyen],
            "stabilite_de_l_axe_deg": _deg(float((w * ecart_axe).sum() / w.sum())),
            "excentricite": _r(float(np.linalg.norm(l[0, :3, :3] @ ecart_centre)) / taille)
            if ecart_centre is not None else None,
            "excentricite_de_l_axe_instantane": _r(float((w * np.asarray(distances)).sum() / w.sum()) / taille),
            "dispersion_de_l_axe_instantane": _r(float((w * np.linalg.norm(hors_axe, axis=1)).sum() / w.sum())
                                                 / taille)}
        if ecart_centre is None:
            rapport["rotation"]["motif_excentricite"] = "moins de trois instants : pas d'accélération mesurable"
        rapports.append(rapport)
    return {"mesurable": True, "pieces": len(pieces), "pieces_animees": len(animees), "par_piece": rapports,
            "interpenetration": _interpenetration(pieces, monde, instants), "limites": limites}


def _echelle(m: np.ndarray) -> float:
    """Facteur d'échelle moyen d'un repère (racine cubique du déterminant de sa partie linéaire)."""
    return float(abs(np.linalg.det(m[:3, :3])) ** (1.0 / 3.0))


def _interpenetration(pieces: list[dict[str, Any]], monde: list[np.ndarray], instants: np.ndarray) -> dict[str, Any]:
    n = len(instants)
    conteneurs = [p for p in pieces if p["ferme"]]
    if not conteneurs:
        return {"mesurable": False, "motif": "aucune pièce rigide fermée : pas de volume où entrer"}
    if len(pieces) < 2:
        return {"mesurable": False, "motif": "une seule pièce rigide"}
    pieces = sorted(pieces, key=lambda p: -p["aire"])[:PIECES_MAX]
    indices = np.unique(np.rint(np.linspace(0, n - 1, min(n, INSTANTS_INTERPENETRATION))).astype(np.int64))

    def repere(p: dict[str, Any], i: int | None) -> np.ndarray:
        if i is None:
            return p["repos_monde"]
        g = monde[p["noeud"]]
        return g if g.ndim == 2 else g[i]

    for p in pieces:
        p["_rayon"] = float(np.linalg.norm(p["local"] - p["centre"], axis=1).max())
    paires = []
    for b in pieces:
        if not b["ferme"]:
            continue
        b_cont = None
        for a in pieces:
            if a is b or not (a["anime"] or b["anime"]):
                continue
            parts = []
            for i in [None, *indices.tolist()]:
                rb = repere(b, i)
                # Un conteneur à l'échelle zéro n'enclôt aucun volume : aucun point n'y entre.
                if not _inversible(rb):
                    parts.append(0.0)
                    continue
                passage = np.linalg.inv(rb) @ repere(a, i)
                points = a["points"] @ passage[:3, :3].T + passage[:3, 3]
                # Sphères englobantes disjointes : aucun point de A ne peut être dans B.
                ecart = float(np.linalg.norm(points.mean(axis=0) - b["centre"]))
                if ecart > b["_rayon"] + float(np.linalg.norm(points - points.mean(axis=0), axis=1).max()):
                    parts.append(0.0)
                    continue
                if b_cont is None:
                    b_cont = _preparer_conteneur(b["local"], b["faces"])
                # Deux pièces se touchent à la tolérance de contact près, rapportée à la plus petite des deux
                # (dans le repère local du conteneur, où les points sont comparés à ses faces).
                tolerance = CONTACT_RELATIF * min(a["taille_locale"] * _echelle(passage), b["taille_locale"])
                dedans = _dedans(b_cont, points, tolerance)
                parts.append(float(a["poids_points"][dedans].sum() / a["poids_points"].sum()))
            repos, mouvement = parts[0], parts[1:]
            pire = int(np.argmax(mouvement))
            paires.append({"piece": a["nom"], "dans": b["nom"], "part_au_repos": _r(repos),
                           "part_max": _r(mouvement[pire]), "instant_s": _r(float(instants[indices[pire]])),
                           "accroissement": _r(mouvement[pire] - repos)})
    if not paires:
        return {"mesurable": False, "motif": "aucune paire de pièces dont l'une est animée et l'autre fermée"}
    paires.sort(key=lambda x: -(x["accroissement"] or 0.0))
    return {"mesurable": True, "paires_examinees": len(paires), "instants_examines": int(len(indices)),
            "tolerance_de_contact": _r(CONTACT_RELATIF),
            "accroissement_max": paires[0]["accroissement"],
            "paires_en_interpenetration": int(sum(1 for x in paires if (x["part_max"] or 0) > 0)),
            "par_paire": paires[:24]}


# --------------------------------------------------------------------------- entrée

def _cadence_valide(cadence: Any) -> bool:
    if isinstance(cadence, bool) or not isinstance(cadence, (int, float, np.integer, np.floating)):
        return False
    return bool(np.isfinite(cadence) and cadence > 0)


def _nom(animation: Any) -> Any:
    return animation.get("name") if isinstance(animation, dict) else None


def _verifier_structure(gltf: dict) -> None:
    """Vérifie que le document glTF a la forme que la lecture suppose. Lève ValueError avec un motif lisible.

    Un JSON valide peut porter un nombre là où un objet est attendu, ou un indice hors de ses tableaux ; sans
    cette vérification, l'appelant recevrait une exception au lieu d'un rapport.
    """
    def objets(cle: str) -> list:
        valeur = gltf.get(cle, [])
        if not isinstance(valeur, list):
            raise ValueError("« %s » n'est pas une liste" % cle)
        for i, x in enumerate(valeur):
            if not isinstance(x, dict) and cle != "animations":
                raise ValueError("%s[%d] n'est pas un objet JSON" % (cle, i))
        return valeur

    def indice(valeur: Any, borne: int, quoi: str) -> None:
        if isinstance(valeur, bool) or not isinstance(valeur, int) or not 0 <= valeur < borne:
            raise ValueError("%s : indice %r inexistant (%d disponible(s))" % (quoi, valeur, borne))

    def nombres(valeur: Any, taille: int | None, quoi: str) -> None:
        if not isinstance(valeur, list) or (taille is not None and len(valeur) != taille) or \
                any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in valeur):
            raise ValueError("%s : %d nombre(s) attendu(s)" % (quoi, taille or 0))

    noeuds, maillages, peaux = objets("nodes"), objets("meshes"), objets("skins")
    scenes, accesseurs = objets("scenes"), objets("accessors")
    objets("bufferViews")
    objets("animations")
    for i, nd in enumerate(noeuds):
        if "mesh" in nd:
            indice(nd["mesh"], len(maillages), "nœud %d, maillage" % i)
        if "skin" in nd:
            indice(nd["skin"], len(peaux), "nœud %d, peau" % i)
        if not isinstance(nd.get("children", []), list):
            raise ValueError("nœud %d : « children » n'est pas une liste" % i)
        for c in nd.get("children", []):
            indice(c, len(noeuds), "nœud %d, enfant" % i)
        for cle, taille in (("translation", 3), ("rotation", 4), ("scale", 3), ("matrix", 16), ("weights", None)):
            if cle in nd:
                nombres(nd[cle], taille, "nœud %d, %s" % (i, cle))
    for i, m in enumerate(maillages):
        prims = m.get("primitives")
        if not isinstance(prims, list) or not prims:
            raise ValueError("maillage %d sans primitives" % i)
        if "weights" in m:
            nombres(m["weights"], None, "maillage %d, weights" % i)
        for k, prim in enumerate(prims):
            if not isinstance(prim, dict) or not isinstance(prim.get("attributes", {}), dict):
                raise ValueError("maillage %d, primitive %d : pas un objet JSON" % (i, k))
            for nom, acc in prim.get("attributes", {}).items():
                indice(acc, len(accesseurs), "maillage %d, primitive %d, %s" % (i, k, nom))
            if "indices" in prim:
                indice(prim["indices"], len(accesseurs), "maillage %d, primitive %d, indices" % (i, k))
            cibles = prim.get("targets", [])
            if not isinstance(cibles, list) or any(not isinstance(t, dict) for t in cibles):
                raise ValueError("maillage %d, primitive %d : cibles de morphing mal formées" % (i, k))
            for t in cibles:
                for nom, acc in t.items():
                    indice(acc, len(accesseurs), "maillage %d, primitive %d, cible %s" % (i, k, nom))
    for i, peau in enumerate(peaux):
        if not isinstance(peau.get("joints", []), list):
            raise ValueError("peau %d : « joints » n'est pas une liste" % i)
        for j in peau.get("joints", []):
            indice(j, len(noeuds), "peau %d, articulation" % i)
        if "inverseBindMatrices" in peau:
            indice(peau["inverseBindMatrices"], len(accesseurs), "peau %d, matrices de liaison" % i)
    if "scene" in gltf:
        indice(gltf["scene"], len(scenes), "scène par défaut")
    for i, s in enumerate(scenes):
        if not isinstance(s.get("nodes", []), list):
            raise ValueError("scène %d : « nodes » n'est pas une liste" % i)
        for r in s.get("nodes", []):
            indice(r, len(noeuds), "scène %d, nœud" % i)


def mesurer(source: str | Path, cadence: float = CADENCE) -> dict[str, Any]:
    """Mesure le mouvement contenu dans un GLB en jouant ses animations. Rend un dictionnaire sérialisable."""
    from monde import glb_lecture

    chemin = Path(source)
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(chemin), "limites": []}
    limites: list[str] = rapport["limites"]
    if not _cadence_valide(cadence):
        rapport.update({"mesurable": False, "motif": "cadence d'échantillonnage invalide (%r) : un nombre fini et "
                                                     "positif d'instants par seconde est attendu" % (cadence,)})
        return rapport
    cadence = float(cadence)
    if not chemin.is_file():
        rapport.update({"mesurable": False, "motif": "fichier introuvable"})
        return rapport
    if chemin.suffix.lower() != ".glb":
        rapport.update({"mesurable": False, "motif": "seul le GLB porte des animations lisibles ici (%s)"
                                                     % chemin.suffix})
        return rapport
    try:
        gltf, binaire = glb_lecture.lire(chemin)
        if not isinstance(gltf, dict):
            raise ValueError("en-tête JSON du GLB illisible")
        _verifier_structure(gltf)
        if set(gltf.get("extensionsRequired", [])) & {"EXT_meshopt_compression"}:
            raise ValueError("tampons compressés (EXT_meshopt_compression) non lus")
        scene = _Scene(gltf, limites)
        primitives_affichees = [p for p in glb_lecture.primitives(gltf) if "POSITION" in p["attributs"]]
    except ERREURS_DE_LECTURE as erreur:
        rapport.update({"mesurable": False, "motif": "%s: %s" % (type(erreur).__name__, erreur)})
        return rapport
    animations = gltf.get("animations", [])
    if not animations:
        rapport.update({"mesurable": False, "motif": "aucune animation dans le fichier"})
        return rapport

    lues = []
    for rang, animation in enumerate(animations):
        local: list[str] = []
        try:
            pistes = _pistes(gltf, binaire, animation, local)
        except ERREURS_DE_LECTURE as erreur:
            lues.append({"indice": rang, "nom": _nom(animation), "mesurable": False,
                         "motif": "%s: %s" % (type(erreur).__name__, erreur), "limites": local})
            continue
        lues.append({"indice": rang, "nom": _nom(animation), "pistes": pistes, "limites": local})

    pistes_poids = {p["noeud"] for a in lues for p in a.get("pistes", []) if p["chemin"] == "weights"}
    surface = None
    motif_geometrie = None
    # Une géométrie dans un codage non lu (compression) n'est pas fausse : un clip qui, par sa structure, n'atteint
    # aucune surface reste figé quelle qu'elle soit. Une géométrie fausse (valeurs non finies, indices hors des
    # sommets) ne permet, elle, aucune conclusion.
    geometrie_fausse = False
    try:
        surface = _Surface(scene, binaire, limites, pistes_poids)
    except GeometrieNonLue as erreur:
        motif_geometrie = str(erreur)
    except ERREURS_DE_LECTURE as erreur:
        motif_geometrie = "%s: %s" % (type(erreur).__name__, erreur)
        geometrie_fausse = True
    if surface is not None:
        rapport["geometrie"] = {"mesurable": True, "sommets_fichier": surface.sommets_fichier,
                                "sommets_soudes": int(len(surface.premier)), "faces": int(len(surface.faces)),
                                "pilotes": surface.nombre_pilotes,
                                "taille_au_repos": _r_sig(surface.taille),
                                "points_cinematiques": int(surface.points.shape[0]),
                                "part_aire_fermee": _r_sig(surface.part_fermee)}
        try:
            rapport["geometrie"]["repos_et_liaison"] = surface.repos_et_liaison()
        except ERREURS_DE_LECTURE as erreur:
            rapport["geometrie"]["repos_et_liaison"] = {"mesurable": False,
                                                        "motif": "%s: %s" % (type(erreur).__name__, erreur)}
        if rapport["geometrie"]["repos_et_liaison"].get("mesurable"):
            limites.append("déformation des clips mesurée depuis la pose de repos, et non depuis la liaison : un "
                           "défaut déjà présent au repos se lit dans geometrie.repos_et_liaison")
    else:
        rapport["geometrie"] = {"mesurable": False, "motif": motif_geometrie}

    sorties = []
    for a in lues:
        if "pistes" not in a:
            sorties.append(a)
            continue
        local = a["limites"]
        sortie: dict[str, Any] = {"indice": a["indice"], "nom": a["nom"]}
        try:
            description = _description(scene, animations[a["indice"]], a["pistes"], a["indice"],
                                       primitives_affichees)
        except ERREURS_DE_LECTURE as erreur:
            sortie.update({"mesurable": False, "motif": "%s: %s" % (type(erreur).__name__, erreur), "limites": local})
            sorties.append(sortie)
            continue
        sortie["description"] = description
        if not a["pistes"]:
            sortie.update({"mesurable": False, "motif": "aucun canal jouable", "fige": None})
        elif not description["pilotage"]["pilote_une_surface"] and geometrie_fausse:
            sortie.update({"mesurable": False, "fige": None, "fige_par_structure": True,
                           "motif": "géométrie illisible (%s) ; par sa structure, le clip n'atteint aucune surface"
                                    % motif_geometrie})
        elif not description["pilotage"]["pilote_une_surface"]:
            # Par structure, aucune surface n'est atteinte : l'amplitude est nulle quelle que soit la géométrie.
            sortie.update({"mesurable": True, "fige": True, "fige_par_structure": True,
                           "motif": description["pilotage"]["motif"]})
        elif surface is None:
            sortie.update({"mesurable": False, "fige": None, "motif": "géométrie non lue : %s" % motif_geometrie})
        else:
            try:
                mesures = _mesurer_animation(scene, surface, a["pistes"], description, cadence, local)
                sortie.update({"mesurable": True, "fige": mesures["amplitude"]["fige"], "fige_par_structure": False})
                sortie.update(mesures)
            except ERREURS_DE_LECTURE as erreur:
                sortie.update({"mesurable": False, "fige": None, "motif": "%s: %s" % (type(erreur).__name__, erreur)})
        sortie["limites"] = local
        sorties.append(sortie)
    rapport["animations"] = sorties
    rapport["synthese"] = [{"indice": s["indice"], "nom": s.get("nom"), "mesurable": s.get("mesurable"),
                            "fige": s.get("fige"),
                            "pilote_une_surface": (s.get("description") or {}).get("pilotage", {})
                            .get("pilote_une_surface"),
                            "amplitude_max": (s.get("amplitude") or {}).get("max")} for s in sorties]
    mesurees = [s for s in sorties if s.get("mesurable")]
    rapport["mesurable"] = bool(mesurees)
    if not mesurees:
        motifs = sorted({str(s.get("motif")) for s in sorties})
        rapport["motif"] = "aucune animation mesurable : " + " ; ".join(motifs)
    limites.append("pose en mélange linéaire des matrices (comme un viewer glTF) ; extensions d'animation "
                   "(KHR_animation_pointer) non jouées")
    limites.append("centiles lus sur %d points tirés sur la surface en proportion de l'aire (suite déterministe) ; "
                   "maxima lus sur tous les sommets soudés" % POINTS_CINEMATIQUES)
    limites.append("interpénétration des pièces rigides : %d instants au plus, %d points par pièce, poids de "
                   "morphing de repos" % (INSTANTS_INTERPENETRATION, POINTS_PAR_PIECE))
    limites.append("interpolation linéaire des clés : l'accélération et l'à-coup se concentrent aux clés, leurs "
                   "centiles et maxima dépendent de la cadence ; leur moyenne dans le temps n'en dépend pas tant que "
                   "la cadence de mesure résout l'intervalle des clés (intervalle_median_des_cles_s)")
    rapport["definitions"] = _definitions()
    return rapport


def _definitions() -> dict[str, str]:
    return {
        "repos": "pose rangée dans les nœuds du fichier, sans animation ; toute la déformation est mesurée depuis "
                 "elle",
        "liaison": "pose d'une peau dans laquelle le maillage est livré (POSITION) ; repos_et_liaison : écart du "
                   "repos à la liaison une fois retirée une similitude (échelle : médiane pondérée par l'aire de "
                   "l'échelle linéaire des triangles ; rotation et translation : Kabsch pondéré par l'aire de "
                   "liaison), rapporté à la taille, et étirement du repos depuis la liaison mise à cette échelle",
        "taille": "diamètre de la surface au repos : plus grande distance entre deux de ses points d'aire non nulle "
                  "(la diagonale d'un pavé), invariant par rotation ; toutes les longueurs lui sont rapportées",
        "soudure": "sommets confondus dans l'espace du fichier (à %g × l'étendue de leur primitive près) fusionnés "
                   "s'ils sont de la même primitive ou pilotés par les mêmes pilotes avec les mêmes poids ; deux "
                   "pièces distinctes qui se touchent restent séparées" % SOUDURE_RELATIVE,
        "temps": "clip échantillonné de la première à la dernière clé de ses canaux, à la cadence demandée",
        "amplitude": "plus grand écart d'un point à sa position au premier instant, rapporté à la taille ; « fige » "
                     "si aucun sommet ne s'écarte de plus de 2⁻²³ × taille",
        "trajectoire": "barycentre de la surface pondéré par l'aire au repos ; « sur place » si le déplacement net du "
                       "centre est inférieur à la tolérance de contact (%g × taille)" % CONTACT_RELATIF,
        "fermeture_de_boucle": "écart entre la dernière et la première pose une fois la translation du centre "
                               "retirée ; rapporté au déplacement moyen d'un point pendant un pas de mesure",
        "continuite": "différences finies à pas constant ; vitesse × durée / taille, accélération × durée² / taille, "
                      "à-coup × durée³ / taille ; saut = plus grand déplacement d'un sommet sur un intervalle, "
                      "rapporté au médian des intervalles",
        "deformation": "étirement d'un triangle : max |σ − 1| sur ses deux valeurs singulières σ du gradient de "
                       "déformation depuis le repos (borne celui de chacune de ses arêtes, indépendant de leur "
                       "orientation), centile pondéré par l'aire au repos ; triangle retourné si sa normale s'oppose "
                       "à celle que la transformation locale moyenne de ses sommets emporte depuis le repos "
                       "(cofacteur) ; effondré sous %g × son aire au repos ; fissure : ouverture, causée par la "
                       "pose, entre sommets confondus au repos d'une même primitive ; séparation : la même entre "
                       "primitives ou pièces distinctes" % EFFONDRE,
        "volume": "volume signé des composantes fermées (chaque arête bordée par deux faces), variation relative "
                  "au repos",
        "sol": "plan horizontal (+Y vertical) passant par le point le plus bas de la pose de repos ; contact à %g × "
               "taille près ; glissement : distance horizontale parcourue par un point pendant la part de chaque "
               "intervalle où il est au contact (hauteur interpolée linéairement), cumulée sur le clip (un cycle), "
               "dans le repère du monde et dans celui qui avance du déplacement net du centre réparti uniformément "
               "sur la durée (sans_deplacement_d_ensemble : le tapis roulant) ; un point plus proche d'un pivot "
               "que la tolérance reste au contact en roulant et peut parcourir jusqu'à cette tolérance : c'est la "
               "résolution de la mesure" % CONTACT_RELATIF,
        "pieces_rigides": "nœuds sans peau, dans le repère du support (plus proche ancêtre qui porte une surface, à "
                          "défaut le monde) ; vis instantanée entre instants voisins (axe, stabilité, "
                          "excentricite_de_l_axe_instantane, dispersion_de_l_axe_instantane), moyennes pondérées par "
                          "l'angle ; excentricite : distance du centre de la pièce au point de la pièce dont "
                          "l'accélération est la plus petite sur le clip (moindres carrés), rapportée à la taille de "
                          "la pièce — le moyeu d'une roue qui roule, l'axe d'une charnière",
        "interpenetration": "part (aire) des points d'une pièce dans le volume fermé d'une autre, test de parité "
                            "exact selon trois rayons obliques (majorité) ; un point dont la droite traverse une "
                            "face du conteneur à moins de %g × la taille de la plus petite des deux pièces est au "
                            "contact et n'est pas compté" % CONTACT_RELATIF,
        "morphing": "déplacement produit par l'écart des poids à leurs valeurs de repos, posé avec le squelette du "
                    "même instant",
    }


def main(arguments: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if arguments is None else arguments)
    cadence = CADENCE
    if "--cadence" in arguments:
        i = arguments.index("--cadence")
        try:
            cadence = float(arguments[i + 1])
        except (IndexError, ValueError):
            print("--cadence attend un nombre d'instants par seconde", file=sys.stderr)
            return 2
        del arguments[i:i + 2]
    if not arguments:
        print("usage: python -m juge_3d.mouvement FICHIER [FICHIER...] [--cadence 30]", file=sys.stderr)
        return 2
    for chemin in arguments:
        print(json.dumps(mesurer(chemin, cadence), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
