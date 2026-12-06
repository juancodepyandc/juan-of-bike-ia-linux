"""Aptitude d'un maillage à être imprimé en 3D, mesurée par la géométrie seule.

Une imprimante ne lit ni les couleurs ni les noms : elle découpe un SOLIDE en couches et dépose chaque couche
sur la précédente. Ce module mesure ce que cette découpe rencontrera. Il ne juge pas : il ne connaît ni le
sujet, ni le procédé (dépôt de fil, résine, poudre), ni la machine. Le verdict, qui connaît la demande, dit si
une paroi de 0,6 mm ou un porte-à-faux de 12 % de l'aire convient à l'usage attendu.

Toutes les longueurs sont rapportées à la TAILLE de l'objet : la plus grande de ses trois dimensions, posé
selon la verticale donnée (hauteur, et longueur et largeur du plus petit rectangle qui contient son emprise au
sol). Cette taille ne change pas quand on tourne l'objet autour de la verticale. Quand la demande donne la plus
grande dimension réelle, les mêmes longueurs sont aussi rendues en millimètres ; sinon les grandeurs absolues
sont déclarées non mesurables, jamais devinées.

Mesures :

- **étanchéité** : arêtes libres (portées par une seule face : la surface est ouverte, la découpe ne sait pas
  où est l'intérieur) et leur longueur rapportée à la taille ; arêtes portées par plus de deux faces ; sommets
  non variétés (les faces autour du sommet forment plusieurs éventails qui ne se touchent que par lui : le
  « nœud papillon ») ; cohérence de l'orientation : deux faces voisines doivent parcourir leur arête commune en
  sens contraires, sinon l'une des deux est retournée. La part de l'aire à retourner pour rendre chaque nappe
  cohérente est rendue (la plus petite des deux classes d'orientation d'une nappe), ainsi que les nappes non
  orientables (ruban de Möbius). Volume signé (théorème de flux, exact), dans l'orientation du fichier.
- **auto-intersections** : paires de triangles qui ne partagent aucun sommet et qui se coupent ; recherche par
  boîtes sur une grille uniforme, puis test exact (intervalles des deux triangles sur la droite d'intersection
  de leurs plans ; superposition dans le plan pour deux triangles coplanaires). La grandeur rendue est la
  LONGUEUR de la courbe de coupe rapportée à la taille : elle ne dépend pas de la finesse du maillage, alors que
  l'aire des triangles touchés diminue à chaque raffinement. L'aire concernée est mesurée autrement, comme la
  part de la surface ENFOUIE : un point de surface dont l'extérieur immédiat est encore dans la matière (le
  rayon sortant ressort d'une paroi par son envers) n'est pas une surface de l'objet imprimé. Au-delà d'un
  plafond de calcul, une cellule sur k est examinée : une coupe se concentre sur peu de cellules, son total ne
  s'extrapole pas, et la section se déclare alors non mesurable en rendant ce qu'elle a trouvé comme un minimum.
- **coques** : composantes connexes par les arêtes. Une coque fermée est emboîtée dans une autre quand un de
  ses points est enfermé par l'autre (nombre d'enroulement non nul, lu sur trois rayons de directions
  génériques, majorité) sans que les deux se coupent. Le nombre d'enroulement de l'intérieur de chaque coque
  classe l'emboîtement : coque d'orientation inverse dans la matière = cavité ; coque directe dans la matière =
  matière redondante (comptée deux fois) ; coque directe dans une cavité = pièce enfermée. Deux coques qui se
  coupent se chevauchent : leur volume commun est calculé exactement (intersection booléenne, manifold3d).
- **cavités piégées** : vides fermés à l'intérieur de la matière, d'où la résine ou la poudre ne peut pas
  sortir ; nombre, volume et part du volume enveloppe (matière + cavités).
- **épaisseur de paroi** : en chaque point d'un tirage déterministe de la surface (uniforme en aire), distance
  jusqu'à la paroi opposée le long de la normale rentrante ; la paroi opposée est celle que le rayon quitte par
  son envers. Distribution (1er et 5e centiles, médiane) rapportée à la taille, part de l'aire sous une série
  1-2-5 de fractions de la taille, et les mêmes en millimètres. De même la **largeur des vides** : distance,
  le long de la normale sortante, jusqu'à la paroi suivante qui présente son endroit — deux parois plus proches
  que la résolution du procédé fusionnent.
- **porte-à-faux** : pour la verticale donnée, part de l'aire dont la normale pointe vers le bas à plus de 30°,
  45° et 60° de l'horizontale sans reposer sur le plateau ; îlots suspendus : minimums de la hauteur sur la
  surface, normale vers le bas, au-dessus du plateau, qui persistent (il faut monter d'au moins la tolérance
  d'appui avant de rejoindre une région plus basse — persistance des minimums de la fonction hauteur, union
  par ensembles disjoints) : chacun commence sa propre couche dans le vide. La même mesure est rendue pour les
  six orientations axiales du repère du fichier, avec celle qui minimise l'aire au-delà de 45°.
- **équilibre** : centre de masse (densité uniforme, volume fermé, exact par tétraèdres) projeté sur le plateau
  et comparé à l'enveloppe convexe des points d'appui (la surface découpée à la tolérance d'appui au-dessus du
  point le plus bas) : dedans ou dehors, marge rapportée au diamètre de l'appui et à la taille, et angle de
  basculement atan(marge / hauteur du centre de masse) — l'inclinaison qui le fait tomber, négative s'il tombe
  déjà. Aire de contact (projetée) rapportée à l'emprise au sol (enveloppe convexe de la projection).
- **matière** : volume (règle de l'enroulement non nul : une région comptée deux fois ne l'est qu'une ; des
  triangles confondus, mêmes trois sommets, se somment comme une chaîne — une copie redondante ne compte
  qu'une fois, deux copies d'enroulement contraire, paroi commune de deux solides accolés, s'annulent), aire,
  taux de remplissage de la boîte d'emprise (rectangle d'emprise minimal × hauteur), en cm³ quand l'échelle est
  connue. Le volume est aussi intégré le long de rayons verticaux (tramage exact de solidite) : cette mesure,
  approchée au pixel près, reste juste quand une coque se traverse elle-même, et sa part comptée plusieurs fois
  est rendue.
- **finesse** : longueur des arêtes (médiane et 95e centile, pondérés par l'aire que chaque arête porte) : des
  facettes visibles sur la pièce imprimée se lisent ici.

Une surface ouverte rend les grandeurs de solide (volume, centre de masse, cavités, emboîtement) non
mesurables avec leur motif ; les autres restent mesurées. Une surface qui n'enferme aucun volume et n'a
d'épaisseur nulle part (triangle isolé, feuille) rend le rapport entier non mesurable : elle ne décrit rien à
imprimer. Le fichier est un solide fermé orienté quand il est une variété close, cohérente, sans face en double,
et qu'aucune coque n'enferme un intérieur d'enroulement négatif (une cavité inversée dans la matière l'est). Un
angle ou une longueur posé pile sur un calibre n'est pas compté au-delà (tolérances d'arrondi nommées). Les
statistiques de surface suivent l'aire, jamais le nombre de sommets : raffiner le maillage ne les change pas.

Un GLB est contrôlé avant lecture : longueurs des blocs, des tampons, des vues et des accesseurs bornées par ce
que le fichier contient, scène parcourue comme un arbre (un cycle ou un double parent est refusé). Sans verticale
donnée, l'axe haut est +y (glTF) ; pour un STL, un OBJ ou un PLY, qui n'en portent aucun, ce choix est déclaré.

Usage : python -m juge_3d.impression FICHIER [--mm 120] [--vertical 0 0 1]
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d import maillage as lecture
from juge_3d import solidite

SCHEMA = "aurora.juge-3d.impression.v1"

FORMATS = (".glb", ".stl", ".obj", ".ply")
COMPRESSIONS = ("KHR_draco_mesh_compression", "EXT_meshopt_compression")

# Définitions géométriques et réglages de calcul. Aucun n'est un seuil de qualité : ils disent ce que l'on
# compte, jamais si c'est assez.
TOLERANCE_APPUI = 0.002               # fraction de la taille : ce qui est à moins de cette hauteur du point le plus bas
                                      # touche le plateau (0,2 mm pour un objet de 10 cm : une couche)
ANGLES_DE_PORTE_A_FAUX = (30.0, 45.0, 60.0)   # degrés sous l'horizontale
ANGLE_DE_CLASSEMENT = 45.0            # angle qui classe les six orientations (l'angle d'auto-support usuel)
FRACTIONS_DE_TAILLE = (0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1)   # série 1-2-5, calibres d'un instrument
LONGUEURS_MM = (0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0)
CENTILES = (1.0, 5.0, 50.0)
POINTS_DE_PAROI = 32_768              # points tirés sur la surface pour l'épaisseur et les vides
RESOLUTION_TRAME = 512                # rayons verticaux par côté pour le volume intégré
ECART = 1e-9                          # précision des tests géométriques exacts, en fraction de la taille
DEPART_RAYON = 1e-6                   # un rayon ignore ce qu'il rencontre à moins de cette fraction de la taille
TOLERANCE_BARYCENTRIQUE = 1e-9        # un rayon qui passe sur une arête touche au moins un des deux triangles
# Une grandeur posée pile sur un calibre (face à 45°, paroi d'exactement 1 mm) n'est pas « au-delà » : l'arrondi
# du produit normale·verticale ou d'une distance le long d'un rayon est de l'ordre de 1e-15, et ferait basculer
# la face entière d'un côté ou de l'autre selon l'unité ou la rotation. Ces marges sont six ordres au-dessus de
# ce bruit et six au-dessous de toute différence qu'une imprimante distingue.
TOLERANCE_ANGULAIRE = 1e-9            # en cosinus : une face plus raide que le calibre de moins de 1e-9 n'est pas comptée
TOLERANCE_DE_CALIBRE = 1e-9           # relative : une longueur qui n'est sous un calibre que de 1e-9 ne l'est pas
VERTICALE_GLTF = (0.0, 1.0, 0.0)      # axe haut imposé par la norme glTF 2.0 ; un STL, un OBJ ou un PLY n'en ont pas
CELLULES_PAR_FACE = 1.0               # grille d'accélération : autant de cellules que de faces
DIMENSION_DE_GRILLE_MAX = 256
ENTREES_DE_GRILLE_MAX = 16_000_000    # au-delà, la grille est rendue plus grossière (mémoire bornée)
PAIRES_PAR_LOT = 1_000_000
PAIRES_EXAMINEES_MAX = 160_000_000    # au-delà, une cellule sur k est examinée (pas fixe, déterministe, déclaré)
COQUES_EXAMINEES_MAX = 2_000          # coques fermées examinées pour l'emboîtement (les plus grandes en aire)
CHEVAUCHEMENTS_MESURES_MAX = 64       # paires de coques dont le volume commun est calculé (les plus longues coupes)
DETAIL_MAX = 20
_RACINES = np.sqrt([2.0, 3.0, 5.0, 7.0, 11.0])
# Trois directions génériques (composantes irrationnelles) : un rayon qui passerait exactement par une arête ou
# un sommet le long d'un axe ne peut pas tomber sur l'une d'elles par construction de l'objet.
DIRECTIONS_D_ENROULEMENT = np.array([[1.0, _RACINES[0], _RACINES[1]],
                                     [-_RACINES[1], _RACINES[2], -1.0],
                                     [_RACINES[3], -_RACINES[0], -_RACINES[4]]])
DIRECTIONS_D_ENROULEMENT /= np.linalg.norm(DIRECTIONS_D_ENROULEMENT, axis=1, keepdims=True)


# --------------------------------------------------------------------------- outils

def _r(valeur: Any, chiffres: int = 7) -> float | None:
    """Arrondi à des chiffres significatifs : une grandeur relative de 1e-7 arrondie à six décimales se lirait 0."""
    if valeur is None:
        return None
    valeur = float(valeur)
    if not np.isfinite(valeur):
        return None
    return float("%.*g" % (chiffres, valeur))


def _quantiles(valeurs: np.ndarray, poids: np.ndarray, qs: tuple[float, ...]) -> list[float]:
    ordre = np.argsort(valeurs, kind="stable")
    cumul = np.cumsum(poids[ordre])
    total = float(cumul[-1])
    return [float(valeurs[ordre][min(int(np.searchsorted(cumul, q / 100.0 * total)), len(valeurs) - 1)])
            for q in qs]


def _cle_fraction(f: float) -> str:
    return ("%g" % f)


def _non_mesurable(motif: str) -> dict[str, Any]:
    return {"mesurable": False, "motif": motif}


def _base_du_plateau(haut: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    aide = np.array([1.0, 0.0, 0.0]) if abs(haut[0]) < 0.9 else np.array([0.0, 0.0, 1.0])
    e1 = np.cross(haut, aide)
    e1 /= np.linalg.norm(e1)
    return e1, np.cross(haut, e1)


def _enveloppe_2d(points: np.ndarray) -> np.ndarray:
    """Sommets de l'enveloppe convexe dans le sens trigonométrique ; un segment ou un point si elle est plate."""
    from scipy.spatial import ConvexHull, QhullError

    if len(points) >= 3:
        try:
            return points[ConvexHull(points).vertices]
        except QhullError:
            pass
    # Enveloppe aplatie : points alignés, ou un seul point. Ses extrémités le long de l'axe principal.
    centre = points.mean(axis=0)
    if len(points) == 1 or float(np.abs(points - centre).max()) == 0.0:
        return points[:1]
    axe = np.linalg.svd(points - centre, full_matrices=False)[2][0]
    t = (points - centre) @ axe
    return points[[int(np.argmin(t)), int(np.argmax(t))]]


def _aire_polygone(p: np.ndarray) -> float:
    if len(p) < 3:
        return 0.0
    x, y = p[:, 0], p[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def _rectangle_minimal(enveloppe: np.ndarray) -> tuple[float, float]:
    """Côtés du plus petit rectangle qui contient l'enveloppe (calibres tournants : un côté porte une arête)."""
    if len(enveloppe) < 3:
        return (float(np.linalg.norm(enveloppe[1] - enveloppe[0])) if len(enveloppe) == 2 else 0.0), 0.0
    arete = np.roll(enveloppe, -1, axis=0) - enveloppe
    angle = np.arctan2(arete[:, 1], arete[:, 0])
    c, s = np.cos(angle), np.sin(angle)
    u = enveloppe[:, 0][None, :] * c[:, None] + enveloppe[:, 1][None, :] * s[:, None]
    v = -enveloppe[:, 0][None, :] * s[:, None] + enveloppe[:, 1][None, :] * c[:, None]
    du, dv = np.ptp(u, axis=1), np.ptp(v, axis=1)
    k = int(np.argmin(du * dv))
    return float(max(du[k], dv[k])), float(min(du[k], dv[k]))


def _distance_signee_au_polygone(point: np.ndarray, polygone: np.ndarray) -> float:
    """Positive à l'intérieur (distance au bord le plus proche), négative dehors."""
    if len(polygone) == 1:
        return -float(np.linalg.norm(point - polygone[0]))
    a = polygone
    b = np.roll(polygone, -1, axis=0) if len(polygone) >= 3 else polygone[::-1]
    ab = b - a
    longueur2 = np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-300)
    t = np.clip(np.einsum("ij,ij->i", point - a, ab) / longueur2, 0.0, 1.0)
    distance = float(np.linalg.norm(a + t[:, None] * ab - point, axis=1).min())
    if len(polygone) < 3:
        return -distance
    cote = ab[:, 0] * (point[1] - a[:, 1]) - ab[:, 1] * (point[0] - a[:, 0])
    return distance if bool((cote >= 0).all()) else -distance


# --------------------------------------------------------------------------- lecture

def _entier(valeur: Any, borne: int | None = None) -> bool:
    """Un indice glTF : entier positif ou nul, sous la borne. Un booléen n'en est pas un, et un indice négatif
    serait lu par Python comme un rang compté depuis la fin : un autre objet, en silence."""
    return (isinstance(valeur, int) and not isinstance(valeur, bool) and valeur >= 0
            and (borne is None or valeur < borne))


def _controler_glb(octets: bytes) -> str | None:
    """Conteneur et structure d'un GLB, contrôlés avant toute lecture des valeurs.

    Le lecteur commun découpe le tampon sans en vérifier la longueur, puis le parcourt par pas : un bloc tronqué
    ou une vue qui déclare plus d'octets qu'il n'en existe se lit hors du tampon (des valeurs prises dans la
    mémoire du processus), et un nœud qui est son propre descendant fait boucler le parcours de la scène sans
    fin. Ce contrôle borne chaque lecture par ce que le fichier contient réellement, et le parcours des nœuds
    par leur nombre.
    """
    if len(octets) < 20:
        return "GLB trop court pour un en-tête (%d octets)" % len(octets)
    signature, version, longueur = struct.unpack_from("<4sII", octets, 0)
    if signature != b"glTF":
        return "pas un GLB : signature absente"
    if version != 2:
        return "version de GLB non lue : %d (2 attendue)" % version
    if longueur > len(octets):
        return "GLB tronqué : l'en-tête annonce %d octets, le fichier en a %d" % (longueur, len(octets))
    blocs: list[tuple[bytes, bytes]] = []
    position = 12
    while position + 8 <= longueur:
        taille_bloc, genre = struct.unpack_from("<I4s", octets, position)
        if position + 8 + taille_bloc > longueur:
            return ("GLB tronqué : le bloc %r annonce %d octets, il en reste %d"
                    % (genre, taille_bloc, longueur - position - 8))
        blocs.append((genre, octets[position + 8:position + 8 + taille_bloc]))
        position += 8 + taille_bloc
    if not blocs or blocs[0][0] != b"JSON":
        return "GLB sans bloc JSON en tête"
    try:
        gltf = json.loads(blocs[0][1].decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as erreur:
        return "JSON du GLB illisible (%s)" % erreur
    if not isinstance(gltf, dict):
        return "JSON du GLB illisible : un objet est attendu"
    binaire = next((contenu for genre, contenu in blocs[1:] if genre == b"BIN\0"), b"")
    listes = {}
    for cle in ("nodes", "meshes", "accessors", "bufferViews", "buffers", "scenes"):
        valeur = gltf.get(cle, [])
        if not isinstance(valeur, list) or not all(isinstance(x, dict) for x in valeur):
            return "GLB incohérent : « %s » n'est pas une liste d'objets" % cle
        listes[cle] = valeur
    tampons = listes["buffers"]
    for rang, tampon in enumerate(tampons):
        longueur_tampon = tampon.get("byteLength")
        if not _entier(longueur_tampon):
            return "GLB incohérent : longueur du tampon %d invalide" % rang
        if rang == 0 and "uri" not in tampon and longueur_tampon > len(binaire):
            return ("GLB incohérent : le tampon déclare %d octets, le bloc binaire en a %d"
                    % (longueur_tampon, len(binaire)))
    vues = listes["bufferViews"]
    for rang, vue in enumerate(vues):
        tampon, debut, taille_vue = vue.get("buffer"), vue.get("byteOffset", 0), vue.get("byteLength")
        if not (_entier(tampon, len(tampons)) and _entier(debut) and _entier(taille_vue)):
            return "GLB incohérent : vue de tampon %d mal décrite" % rang
        if tampon != 0 or "uri" in tampons[0]:
            return "géométrie dans un tampon externe, non lue ici (vue %d)" % rang
        if debut + taille_vue > tampons[0]["byteLength"]:
            return ("GLB incohérent : la vue %d déborde du tampon (%d octets demandés, %d présents)"
                    % (rang, debut + taille_vue, tampons[0]["byteLength"]))
    from monde import glb_lecture

    accesseurs = listes["accessors"]
    for rang, acc in enumerate(accesseurs):
        nombre, genre = acc.get("count"), acc.get("type")
        if not _entier(nombre) or genre not in glb_lecture.COMPOSANTES \
                or acc.get("componentType") not in glb_lecture.TYPES:
            return "GLB incohérent : accesseur %d mal décrit" % rang
        if "bufferView" not in acc or nombre == 0:
            continue
        if not (_entier(acc["bufferView"], len(vues)) and _entier(acc.get("byteOffset", 0))):
            return "GLB incohérent : accesseur %d hors des vues" % rang
        vue = vues[acc["bufferView"]]
        element = glb_lecture.COMPOSANTES[genre] * np.dtype(glb_lecture.TYPES[acc["componentType"]]).itemsize
        pas = vue.get("byteStride") or element
        if not _entier(pas) or pas == 0:
            return "GLB incohérent : pas de la vue de l'accesseur %d invalide" % rang
        fin = acc.get("byteOffset", 0) + pas * (nombre - 1) + element
        if fin > vue["byteLength"]:
            return ("GLB incohérent : l'accesseur %d lit %d octets dans une vue qui en a %d"
                    % (rang, fin, vue["byteLength"]))
    scenes, noeuds, maillages = listes["scenes"], listes["nodes"], listes["meshes"]
    if not scenes:
        return None
    if not _entier(gltf.get("scene", 0), len(scenes)):
        return "GLB incohérent : scène affichée inexistante"
    racines = scenes[gltf.get("scene", 0)].get("nodes", [])
    vus = set()
    pile = list(racines) if isinstance(racines, list) else [None]
    while pile:
        i = pile.pop()
        if not _entier(i, len(noeuds)):
            return "GLB incohérent : référence à un nœud inexistant (%r)" % (i,)
        if i in vus:
            return ("GLB incohérent : le nœud %d est atteint deux fois (cycle ou double parent) : la scène n'est "
                    "pas un arbre" % i)
        vus.add(i)
        enfants = noeuds[i].get("children", [])
        if not isinstance(enfants, list):
            return "GLB incohérent : enfants du nœud %d mal décrits" % i
        pile.extend(enfants)
        if "mesh" not in noeuds[i]:
            continue
        if not _entier(noeuds[i]["mesh"], len(maillages)):
            return "GLB incohérent : le nœud %d désigne un maillage inexistant" % i
        primitives = maillages[noeuds[i]["mesh"]].get("primitives", [])
        if not isinstance(primitives, list) or not all(isinstance(p, dict) for p in primitives):
            return "GLB incohérent : primitives du maillage %d mal décrites" % noeuds[i]["mesh"]
        for prim in primitives:
            attributs = prim.get("attributes", {})
            if not isinstance(attributs, dict):
                return "GLB incohérent : attributs de primitive mal décrits"
            for cle, index in (("POSITION", attributs.get("POSITION")), ("indices", prim.get("indices"))):
                if index is None:
                    continue
                if not _entier(index, len(accesseurs)):
                    return "GLB incohérent : %s désigne un accesseur inexistant" % cle
                if "sparse" in accesseurs[index]:
                    # Le lecteur commun ne lit que la base d'un accesseur épars : la géométrie serait fausse.
                    return "accesseur épars (%s) non lu ici" % cle
    return None


def _controler_stl(octets: bytes) -> str | None:
    """Un STL binaire est exactement 84 + 50 × n octets, n étant écrit dans l'en-tête. Le texte commence par
    « solid » et décrit ses facettes en clair. Tout autre contenu est nommé pour ce qu'il est : un binaire
    tronqué ne doit pas se lire « aucun triangle dans le fichier »."""
    if len(octets) >= 84:
        annonces = struct.unpack_from("<I", octets, 80)[0]
        if 84 + 50 * annonces == len(octets):
            return None
    texte = octets[:4096].lstrip()
    if texte[:5].lower() == b"solid" and b"\0" not in texte and b"facet" in octets[:1 << 20].lower():
        return None
    if len(octets) < 84:
        return "STL illisible : ni texte « solid … facet », ni binaire (84 octets d'en-tête au moins)"
    return ("STL binaire incohérent : l'en-tête annonce %d triangles (%d octets), le fichier en a %d (%s)"
            % (annonces, 84 + 50 * annonces, len(octets),
               "tronqué" if 84 + 50 * annonces > len(octets) else "octets en trop"))


def _lire(source: str | Path | lecture.Maillage) -> tuple[lecture.Maillage | None, str | None]:
    if isinstance(source, lecture.Maillage):
        return source, None
    chemin = Path(source)
    if not chemin.is_file():
        return None, "fichier introuvable"
    if chemin.stat().st_size == 0:
        return None, "fichier vide"
    suffixe = chemin.suffix.lower()
    if suffixe not in FORMATS:
        return None, "format non lu ici (%s) : GLB, STL, OBJ ou PLY" % (suffixe or "sans extension")
    try:
        if suffixe in (".glb", ".stl"):
            octets = chemin.read_bytes()
            motif = _controler_glb(octets) if suffixe == ".glb" else _controler_stl(octets)
            if motif is not None:
                return None, motif
        if suffixe == ".glb":
            from monde import glb_lecture

            gltf, _ = glb_lecture.lire(chemin)
            compression = sorted(set(gltf.get("extensionsRequired", [])) & set(COMPRESSIONS))
            if compression:
                return None, "géométrie compressée non lue : %s" % ", ".join(compression)
        brut = lecture.lire(chemin)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, struct.error, OSError) as erreur:
        return None, "fichier illisible (%s: %s)" % (type(erreur).__name__, erreur)
    return brut, None


def _verifier(brut: lecture.Maillage) -> str | None:
    if len(brut.faces) == 0:
        return "aucun triangle dans le fichier"
    if brut.faces.min() < 0 or brut.faces.max() >= len(brut.sommets):
        return "des faces désignent des sommets inexistants"
    if not np.isfinite(brut.sommets[np.unique(brut.faces)]).all():
        return "positions de sommets non finies (NaN ou infini)"
    return None


# --------------------------------------------------------------------------- topologie

def _topologie(faces: np.ndarray, n: int, aire_faces: np.ndarray) -> dict[str, Any]:
    """Arêtes, coques, orientation cohérente et éventails, sur le maillage soudé.

    La demi-arête i appartient à la face i // 3 et va du sommet local i % 3 au suivant.
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    nf = len(faces)
    a = faces.reshape(-1)
    b = faces[:, [1, 2, 0]].reshape(-1)
    bas, haut = np.minimum(a, b), np.maximum(a, b)
    cle = bas * np.int64(n) + haut
    ordre = np.argsort(cle, kind="stable")
    cle_triee = cle[ordre]
    nouvelle = np.ones(len(cle), dtype=bool)
    nouvelle[1:] = cle_triee[1:] != cle_triee[:-1]
    debut = np.flatnonzero(nouvelle)
    compte = np.diff(np.append(debut, len(cle)))
    arete_triee = np.cumsum(nouvelle) - 1
    arete = np.empty(len(cle), dtype=np.int64)
    arete[ordre] = arete_triee
    extremites = np.column_stack([bas[ordre][debut], haut[ordre][debut]])

    # Faces voisines : demi-arêtes consécutives d'une même arête (en chaîne quand plus de deux faces la portent).
    suite = np.flatnonzero(~nouvelle)
    he1, he2 = ordre[suite - 1], ordre[suite]
    f1, f2 = he1 // 3, he2 // 3
    variete = compte[arete_triee[suite]] == 2
    meme_sens = (a[he1] < b[he1]) == (a[he2] < b[he2])

    un = np.ones(len(f1), dtype=np.int8)
    nombre_coques, coque = connected_components(coo_matrix((un, (f1, f2)), shape=(nf, nf)), directed=False)

    # Revêtement double : (f, 0) et (f, 1) sont les deux orientations de la face f. Deux voisines cohérentes
    # relient les mêmes orientations, deux voisines de même sens les orientations contraires. Une nappe dont
    # les deux orientations d'une face se rejoignent n'est pas orientable.
    u, v, inv = f1[variete], f2[variete], meme_sens[variete]
    lignes = np.concatenate([u, u + nf])
    colonnes = np.concatenate([np.where(inv, v + nf, v), np.where(inv, v, v + nf)])
    _, etiquette = connected_components(coo_matrix((np.ones(len(lignes), np.int8), (lignes, colonnes)),
                                                   shape=(2 * nf, 2 * nf)), directed=False)
    e0, e1 = etiquette[:nf], etiquette[nf:]
    non_orientable = e0 == e1
    nappe = np.minimum(e0, e1)
    parite = (e0 > e1).astype(np.int64)
    aire_classe = np.bincount(nappe * 2 + parite, weights=aire_faces, minlength=4 * nf).reshape(-1, 2)
    minoritaire = (aire_classe[:, 1] <= aire_classe[:, 0]).astype(np.int64)
    retourne = (parite == minoritaire[nappe]) & ~non_orientable
    nappes_presentes = np.unique(nappe[~non_orientable])
    aire_a_retourner = float(np.minimum(aire_classe[nappes_presentes, 0], aire_classe[nappes_presentes, 1]).sum())

    # Éventails : les coins (f, sommet) reliés à travers chaque arête partagée ; un sommet dont les coins
    # forment plusieurs groupes a plusieurs éventails.
    local = np.arange(3 * nf) % 3
    face_he = np.arange(3 * nf) // 3
    coin_a = 3 * face_he + local
    coin_b = 3 * face_he + (local + 1) % 3
    coin_bas = np.where(a < b, coin_a, coin_b)
    coin_haut = np.where(a < b, coin_b, coin_a)
    lignes = np.concatenate([coin_bas[he1], coin_haut[he1]])
    colonnes = np.concatenate([coin_bas[he2], coin_haut[he2]])
    _, eventail = connected_components(coo_matrix((np.ones(len(lignes), np.int8), (lignes, colonnes)),
                                                  shape=(3 * nf, 3 * nf)), directed=False)
    sommet_coin = faces.reshape(-1)
    couples = np.unique(sommet_coin * np.int64(3 * nf + 1) + eventail)
    eventails = np.bincount(couples // np.int64(3 * nf + 1), minlength=n)

    libre_he = np.flatnonzero(compte[arete] == 1)
    triplets = np.sort(faces, axis=1)
    doublons = nf - len(np.unique(triplets, axis=0))
    return {"extremites": extremites, "compte": compte, "arete_he": arete, "coque": coque,
            "nombre_coques": int(nombre_coques), "retourne": retourne,
            "aire_a_retourner": aire_a_retourner, "non_orientable": non_orientable,
            "paires_incoherentes": int((variete & meme_sens).sum()), "eventails": eventails,
            "libre_par_coque": np.bincount(coque[libre_he // 3], minlength=nombre_coques),
            "faces_en_double": int(doublons)}


def _faces_confondues(faces: np.ndarray) -> tuple[np.ndarray, int, int]:
    """Réduit les triangles confondus (mêmes trois sommets soudés) à ce qu'ils décrivent ensemble.

    Le flux, le centre de masse et l'aire de contact somment chaque face : une copie y compte deux fois, alors
    que la matière, elle, n'est pas doublée. Les copies d'un même triangle se lisent comme une chaîne : chacune
    vaut +1 ou -1 selon son enroulement. Une somme non nulle laisse UN triangle, orienté par son signe (copie
    redondante) ; une somme nulle n'en laisse aucun — c'est la paroi commune de deux solides accolés, que
    chacun parcourt dans son sens et qui n'est pas une surface de l'objet. Rend les faces gardées (dans l'ordre
    de leur première occurrence), le nombre de faces retirées et le nombre de triangles annulés.
    """
    triees = np.sort(faces, axis=1)
    _, premiere, groupe = np.unique(triees, axis=0, return_index=True, return_inverse=True)
    groupe = groupe.reshape(-1)
    if len(premiere) == len(faces):
        return faces, 0, 0
    a, b, c = faces[:, 0], faces[:, 1], faces[:, 2]
    # Signe de la permutation qui range les trois sommets : +1 pour une rotation de l'ordre croissant.
    sens = (np.sign(b - a) * np.sign(c - b) * np.sign(c - a)).astype(np.int64)
    net = np.bincount(groupe, weights=sens, minlength=len(premiere)).round().astype(np.int64)
    garde = np.flatnonzero(net != 0)
    garde = garde[np.argsort(premiere[garde], kind="stable")]
    representant = faces[premiere[garde]].copy()
    contraire = sens[premiere[garde]] != np.sign(net[garde])
    representant[contraire] = representant[contraire][:, ::-1]
    return representant, int(len(faces) - len(garde)), int((net == 0).sum())


# --------------------------------------------------------------------------- grille d'accélération

class _Grille:
    """Grille uniforme des triangles : rayons (traversée de cellules) et paires de triangles proches."""

    def __init__(self, triangles: np.ndarray, cellules_visees: float):
        self.v0 = triangles[:, 0]
        self.e1 = triangles[:, 1] - triangles[:, 0]
        self.e2 = triangles[:, 2] - triangles[:, 0]
        self.tmin = triangles.min(axis=1)
        self.tmax = triangles.max(axis=1)
        bas, haut = self.tmin.min(axis=0), self.tmax.max(axis=0)
        diagonale = float(np.linalg.norm(haut - bas)) or 1.0
        marge = 1e-6 * diagonale
        self.bas, self.haut = bas - marge, haut + marge
        etendue = self.haut - self.bas
        cibles = max(float(cellules_visees), 1.0)
        self.limites: list[str] = []
        while True:
            pas = (float(np.prod(etendue)) / cibles) ** (1.0 / 3.0)
            dims = np.clip(np.ceil(etendue / pas), 1, DIMENSION_DE_GRILLE_MAX).astype(np.int64)
            cellule = etendue / dims
            i0 = np.clip(np.floor((self.tmin - self.bas) / cellule), 0, dims - 1).astype(np.int64)
            i1 = np.clip(np.floor((self.tmax - self.bas) / cellule), 0, dims - 1).astype(np.int64)
            largeur = i1 - i0 + 1
            nombre = np.prod(largeur, axis=1)
            if int(nombre.sum()) <= ENTREES_DE_GRILLE_MAX or cibles <= 8:
                break
            # De grands triangles couvrent trop de cellules : une grille plus grossière borne la mémoire.
            cibles /= 8.0
        self.dims, self.cellule = dims, cellule
        tri = np.repeat(np.arange(len(triangles), dtype=np.int64), nombre)
        rang = np.arange(len(tri)) - np.repeat(np.cumsum(nombre) - nombre, nombre)
        lx, ly = largeur[tri, 0], largeur[tri, 1]
        ix = i0[tri, 0] + rang % lx
        iy = i0[tri, 1] + (rang // lx) % ly
        iz = i0[tri, 2] + rang // (lx * ly)
        cellules = (ix * dims[1] + iy) * dims[2] + iz
        del ix, iy, iz, rang, lx, ly
        ordre = np.argsort(cellules, kind="stable")
        self.tri = tri[ordre].astype(np.int32)
        self.cellule_entree = cellules[ordre]
        self.debut = np.searchsorted(self.cellule_entree, np.arange(int(np.prod(dims)) + 1))
        normale = np.cross(self.e1, self.e2)
        self.det_min = 1e-12 * np.linalg.norm(self.e1, axis=1) * np.linalg.norm(self.e2, axis=1)
        self.normale = normale / np.maximum(np.linalg.norm(normale, axis=1, keepdims=True), 1e-300)

    def indice(self, points: np.ndarray) -> np.ndarray:
        i = np.clip(np.floor((points - self.bas) / self.cellule), 0, self.dims - 1).astype(np.int64)
        return (i[:, 0] * self.dims[1] + i[:, 1]) * self.dims[2] + i[:, 2]

    def _rencontre(self, o: np.ndarray, d: np.ndarray, f: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Möller–Trumbore : distance le long du rayon et validité."""
        e1, e2 = self.e1[f], self.e2[f]
        p = np.cross(d, e2)
        det = np.einsum("ij,ij->i", e1, p)
        ok = np.abs(det) > self.det_min[f]
        inv = 1.0 / np.where(ok, det, 1.0)
        s = o - self.v0[f]
        u = np.einsum("ij,ij->i", s, p) * inv
        q = np.cross(s, e1)
        w = np.einsum("ij,ij->i", d, q) * inv
        t = np.einsum("ij,ij->i", e2, q) * inv
        ok &= (u >= -TOLERANCE_BARYCENTRIQUE) & (w >= -TOLERANCE_BARYCENTRIQUE) \
            & (u + w <= 1.0 + TOLERANCE_BARYCENTRIQUE)
        return t, ok

    def lancer(self, origine: np.ndarray, direction: np.ndarray, t_min: float, exclue: np.ndarray | None = None,
               toutes: bool = False):
        """Premier triangle rencontré par chaque rayon (face, distance ; -1 et inf sinon), ou toutes les rencontres.

        Traversée de cellules (Amanatides et Woo) menée pour tous les rayons à la fois. En mode « premier », une
        rencontre n'est retenue que dans la cellule qui la contient : un triangle plus proche ne peut se trouver
        que dans une cellule déjà traversée.
        """
        n = len(origine)
        avec = direction != 0
        inv = np.divide(1.0, direction, out=np.zeros_like(direction), where=avec)
        dans = (origine >= self.bas) & (origine <= self.haut)
        ta = np.where(avec, (self.bas - origine) * inv, np.where(dans, -np.inf, np.inf))
        tb = np.where(avec, (self.haut - origine) * inv, np.where(dans, np.inf, -np.inf))
        entree = np.maximum(np.minimum(ta, tb).max(axis=1), 0.0)
        sortie = np.maximum(ta, tb).min(axis=1)
        point = origine + direction * entree[:, None]
        idx = np.clip(np.floor((point - self.bas) / self.cellule), 0, self.dims - 1).astype(np.int64)
        pas = np.sign(direction).astype(np.int64)
        bord = self.bas + (idx + (pas > 0)) * self.cellule
        prochain = np.where(avec, (bord - origine) * inv, np.inf)
        delta = np.where(avec, self.cellule * np.abs(inv), np.inf)
        meilleur_t = np.full(n, np.inf)
        meilleure_face = np.full(n, -1, dtype=np.int64)
        rayons_t, faces_t, distances_t = [], [], []
        vivants = np.flatnonzero(entree <= sortie)
        while len(vivants):
            c = (idx[vivants, 0] * self.dims[1] + idx[vivants, 1]) * self.dims[2] + idx[vivants, 2]
            premier = self.debut[c]
            nombre = self.debut[c + 1] - premier
            sortie_cellule = prochain[vivants].min(axis=1)
            if nombre.sum():
                cumul = np.cumsum(nombre)
                bornes = np.searchsorted(cumul, np.arange(0, cumul[-1], PAIRES_PAR_LOT), side="right")
                bornes = np.unique(np.concatenate([bornes, [len(vivants)]]))
                depart = 0
                for fin in bornes:
                    if fin <= depart:
                        continue
                    sel = slice(depart, fin)
                    k = nombre[sel]
                    r = np.repeat(vivants[sel], k)
                    rang = np.arange(len(r)) - np.repeat(np.cumsum(k) - k, k)
                    f = self.tri[np.repeat(premier[sel], k) + rang].astype(np.int64)
                    t, ok = self._rencontre(origine[r], direction[r], f)
                    ok &= t > t_min
                    if exclue is not None:
                        ok &= f != exclue[r]
                    if toutes:
                        rayons_t.append(r[ok])
                        faces_t.append(f[ok])
                        distances_t.append(t[ok])
                    else:
                        limite = np.repeat(sortie_cellule[sel], k)
                        ok &= t <= limite
                        if ok.any():
                            rr, ff, tt = r[ok], f[ok], t[ok]
                            o = np.lexsort((tt, rr))
                            rr, ff, tt = rr[o], ff[o], tt[o]
                            tete = np.ones(len(rr), dtype=bool)
                            tete[1:] = rr[1:] != rr[:-1]
                            rr, ff, tt = rr[tete], ff[tete], tt[tete]
                            mieux = tt < meilleur_t[rr]
                            meilleur_t[rr[mieux]] = tt[mieux]
                            meilleure_face[rr[mieux]] = ff[mieux]
                    depart = fin
            fini = meilleur_t[vivants] <= sortie_cellule if not toutes else np.zeros(len(vivants), dtype=bool)
            axe = np.argmin(prochain[vivants], axis=1)
            t_sortie = prochain[vivants, axe]
            idx[vivants, axe] += pas[vivants, axe]
            prochain[vivants, axe] += delta[vivants, axe]
            nouvel = idx[vivants, axe]
            hors = (nouvel < 0) | (nouvel >= self.dims[axe]) | (t_sortie > sortie[vivants])
            vivants = vivants[~(fini | hors)]
        if not toutes:
            return meilleure_face, meilleur_t
        if not rayons_t:
            vide = np.zeros(0, dtype=np.int64)
            return vide, vide, np.zeros(0)
        r, f, t = np.concatenate(rayons_t), np.concatenate(faces_t), np.concatenate(distances_t)
        # Un triangle rangé dans plusieurs cellules est rencontré une fois par cellule : une seule est gardée.
        _, garde = np.unique(r * np.int64(len(self.v0)) + f, return_index=True)
        return r[garde], f[garde], t[garde]


# --------------------------------------------------------------------------- auto-intersections

def _coupes(A: np.ndarray, B: np.ndarray, eps: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Test exact triangle contre triangle (Möller). Rend (se coupent, longueur du segment commun, coplanaires)."""
    nA = np.cross(A[:, 1] - A[:, 0], A[:, 2] - A[:, 0])
    nB = np.cross(B[:, 1] - B[:, 0], B[:, 2] - B[:, 0])
    nA /= np.maximum(np.linalg.norm(nA, axis=1, keepdims=True), 1e-300)
    nB /= np.maximum(np.linalg.norm(nB, axis=1, keepdims=True), 1e-300)
    dA = np.einsum("pk,pik->pi", nB, A - B[:, :1])
    dB = np.einsum("pk,pik->pi", nA, B - A[:, :1])
    sA = np.where(np.abs(dA) <= eps, 0, np.sign(dA))
    sB = np.where(np.abs(dB) <= eps, 0, np.sign(dB))
    separe = (sA > 0).all(1) | (sA < 0).all(1) | (sB > 0).all(1) | (sB < 0).all(1)
    coplan = (sA == 0).all(1)
    D = np.cross(nA, nB)
    nD = np.linalg.norm(D, axis=1)
    general = ~separe & ~coplan & (nD > 1e-12)
    coupe = np.zeros(len(A), dtype=bool)
    longueur = np.zeros(len(A))
    if general.any():
        g = np.flatnonzero(general)
        Du = D[g] / nD[g, None]

        def intervalle(T: np.ndarray, d: np.ndarray, s: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            p = np.einsum("pk,pik->pi", Du, T)
            bas = np.full(len(T), np.inf)
            haut = np.full(len(T), -np.inf)
            for i in range(3):
                j = (i + 1) % 3
                sur = s[:, i] == 0
                bas = np.where(sur, np.minimum(bas, p[:, i]), bas)
                haut = np.where(sur, np.maximum(haut, p[:, i]), haut)
                croise = s[:, i] * s[:, j] < 0
                x = p[:, i] + (p[:, j] - p[:, i]) * d[:, i] / np.where(croise, d[:, i] - d[:, j], 1.0)
                bas = np.where(croise, np.minimum(bas, x), bas)
                haut = np.where(croise, np.maximum(haut, x), haut)
            return bas, haut

        b1, h1 = intervalle(A[g], dA[g], sA[g])
        b2, h2 = intervalle(B[g], dB[g], sB[g])
        commun = np.minimum(h1, h2) - np.maximum(b1, b2)
        coupe[g] = commun > eps
        longueur[g] = np.where(commun > eps, commun, 0.0)
    plan = np.flatnonzero(coplan & ~separe)
    superpose = np.zeros(len(A), dtype=bool)
    if len(plan):
        axe = np.argmax(np.abs(nA[plan]), axis=1)
        garde = np.array([[1, 2], [0, 2], [0, 1]])[axe]
        a2 = np.take_along_axis(A[plan], garde[:, None, :], axis=2)
        b2 = np.take_along_axis(B[plan], garde[:, None, :], axis=2)
        tol = eps * eps

        def orient(p, q, r):
            return (q[:, 0] - p[:, 0]) * (r[:, 1] - p[:, 1]) - (q[:, 1] - p[:, 1]) * (r[:, 0] - p[:, 0])

        touche = np.zeros(len(plan), dtype=bool)
        for i in range(3):
            p1, p2 = a2[:, i], a2[:, (i + 1) % 3]
            for j in range(3):
                q1, q2 = b2[:, j], b2[:, (j + 1) % 3]
                touche |= ((orient(q1, q2, p1) * orient(q1, q2, p2) < -tol)
                           & (orient(p1, p2, q1) * orient(p1, p2, q2) < -tol))
        for T, U in ((a2, b2), (b2, a2)):
            sens = np.sign(orient(U[:, 0], U[:, 1], U[:, 2]))
            for i in range(3):
                c = [sens * orient(U[:, k], U[:, (k + 1) % 3], T[:, i]) for k in range(3)]
                touche |= (c[0] > eps) & (c[1] > eps) & (c[2] > eps)
        superpose[plan] = touche
    return coupe | superpose, longueur, superpose


def _auto_intersections(grille: _Grille, triangles: np.ndarray, faces: np.ndarray, coque: np.ndarray,
                        taille: float) -> dict[str, Any]:
    eps = ECART * taille
    position = np.arange(len(grille.tri))
    reste = grille.debut[grille.cellule_entree + 1] - position - 1
    total = int(reste.sum())
    pas = 1 if total <= PAIRES_EXAMINEES_MAX else int(np.ceil(total / PAIRES_EXAMINEES_MAX))
    if pas > 1:
        reste = np.where(grille.cellule_entree % pas == 0, reste, 0)
    examinees_brutes = int(reste.sum())
    cumul = np.cumsum(reste)
    bornes = np.unique(np.concatenate([np.searchsorted(cumul, np.arange(0, max(examinees_brutes, 1),
                                                                         PAIRES_PAR_LOT), side="right"),
                                       [len(reste)]]))
    paires_a, paires_b, longueurs, coplanaires = [], [], [], []
    testees = 0
    depart = 0
    for fin in bornes:
        if fin <= depart:
            continue
        k = reste[depart:fin]
        if k.sum() == 0:
            depart = fin
            continue
        p1 = np.repeat(position[depart:fin], k)
        rang = np.arange(len(p1)) - np.repeat(np.cumsum(k) - k, k)
        p2 = p1 + 1 + rang
        a = grille.tri[p1].astype(np.int64)
        b = grille.tri[p2].astype(np.int64)
        c = grille.cellule_entree[p1]
        depart = fin
        bas = np.maximum(grille.tmin[a], grille.tmin[b])
        haut = np.minimum(grille.tmax[a], grille.tmax[b])
        # Une paire qui partage plusieurs cellules n'est examinée que dans celle qui contient le coin bas de
        # l'intersection de leurs boîtes.
        ok = (bas <= haut + eps).all(axis=1)
        ok &= grille.indice(bas) == c
        a, b = a[ok], b[ok]
        voisins = (faces[a][:, :, None] == faces[b][:, None, :]).any(axis=(1, 2))
        a, b = a[~voisins], b[~voisins]
        testees += len(a)
        if not len(a):
            continue
        coupe, longueur, coplan = _coupes(triangles[a], triangles[b], eps)
        paires_a.append(a[coupe])
        paires_b.append(b[coupe])
        longueurs.append(longueur[coupe])
        coplanaires.append(coplan[coupe])
    a = np.concatenate(paires_a) if paires_a else np.zeros(0, np.int64)
    b = np.concatenate(paires_b) if paires_b else np.zeros(0, np.int64)
    longueur = np.concatenate(longueurs) if longueurs else np.zeros(0)
    coplan = np.concatenate(coplanaires) if coplanaires else np.zeros(0, bool)
    part_examinee = examinees_brutes / total if total else 1.0
    return {"a": a, "b": b, "longueur": longueur, "coplanaire": coplan, "pas": pas,
            "part_examinee": part_examinee, "testees": testees,
            "meme_coque": coque[a] == coque[b]}


def _confirmer_exactement(inter: dict[str, Any], triangles: np.ndarray) -> dict[str, Any]:
    """Ne garde que les paires dont la coupe est confirmée en arithmétique exacte (`coupe_exacte`, origine et règle
    dans son en-tête) : le test flottant propose, l'arithmétique exacte décide. Le seuil ne change pas."""
    from juge_3d.coupe_exacte import coupe_exacte

    garde = np.array([coupe_exacte(triangles[a], triangles[b]) for a, b in zip(inter["a"].tolist(),
                                                                                  inter["b"].tolist())], dtype=bool)
    if not len(garde):
        return {**inter, "ecartees_par_le_test_exact": 0}
    return {**inter, "a": inter["a"][garde], "b": inter["b"][garde], "longueur": inter["longueur"][garde],
            "coplanaire": inter["coplanaire"][garde], "meme_coque": inter["meme_coque"][garde],
            "ecartees_par_le_test_exact": int((~garde).sum())}


# --------------------------------------------------------------------------- coques et volumes

def _volumes(triangles_coherents: np.ndarray, origine: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Volume signé du tétraèdre (origine, face) et son centre de gravité, pour chaque face."""
    t = triangles_coherents - origine
    v = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])) / 6.0
    return v, t.sum(axis=1) / 4.0 + origine


def _emboitement(grille: _Grille, topo: dict[str, Any], triangles: np.ndarray, aire_faces: np.ndarray,
                 volume_coque: np.ndarray, aire_coque: np.ndarray, fermee: np.ndarray, croisees: set,
                 taille: float, limites: list[str]) -> dict[str, Any]:
    """Nombre d'enroulement de l'intérieur de chaque coque fermée et coque qui la contient directement."""
    coque = topo["coque"]
    nc = len(volume_coque)
    parent = np.full(nc, -1, dtype=np.int64)
    autour = np.zeros(nc, dtype=np.int64)
    candidates = np.flatnonzero(fermee & (aire_coque > 0))
    if len(candidates) > COQUES_EXAMINEES_MAX:
        candidates = candidates[np.argsort(-aire_coque[candidates], kind="stable")[:COQUES_EXAMINEES_MAX]]
        limites.append("emboîtement examiné pour les %d plus grandes coques fermées sur %d"
                       % (COQUES_EXAMINEES_MAX, int(fermee.sum())))
    if len(candidates) < 2:
        return {"parent": parent, "autour": autour, "examinees": candidates}
    examinee = np.zeros(nc, dtype=bool)
    examinee[candidates] = True
    bmin = np.full((nc, 3), np.inf)
    bmax = np.full((nc, 3), -np.inf)
    np.minimum.at(bmin, coque, triangles.min(axis=1))
    np.maximum.at(bmax, coque, triangles.max(axis=1))
    eps = ECART * taille
    # Une coque ne peut être enfermée que par une coque dont la boîte contient la sienne.
    interieures = []
    for debut in range(0, len(candidates), 256):
        c = candidates[debut:debut + 256]
        dedans = ((bmin[c][:, None] >= bmin[candidates][None] - eps)
                  & (bmax[c][:, None] <= bmax[candidates][None] + eps)).all(axis=2)
        dedans &= c[:, None] != candidates[None]
        interieures.append(c[dedans.any(axis=1)])
    interieures = np.concatenate(interieures)
    if not len(interieures):
        return {"parent": parent, "autour": autour, "examinees": candidates}
    # Point de départ : centre de la plus grande face de la coque (déterministe, loin de ses arêtes).
    ordre = np.lexsort((-aire_faces, coque))
    premiere = np.ones(len(ordre), dtype=bool)
    premiere[1:] = coque[ordre][1:] != coque[ordre][:-1]
    plus_grande = np.full(nc, -1, dtype=np.int64)
    plus_grande[coque[ordre][premiere]] = ordre[premiere]
    depart = triangles[plus_grande[interieures]].mean(axis=1)
    nd = len(DIRECTIONS_D_ENROULEMENT)
    origine = np.repeat(depart, nd, axis=0)
    direction = np.tile(DIRECTIONS_D_ENROULEMENT, (len(interieures), 1))
    r, f, t = grille.lancer(origine, direction, DEPART_RAYON * taille, toutes=True)
    A = interieures[r // nd]
    B = coque[f]
    garde = (B != A) & examinee[B]
    r, f, t, A, B = r[garde], f[garde], t[garde], A[garde], B[garde]
    signe = np.sign(np.einsum("ij,ij->i", grille.normale[f], direction[r])).astype(np.int64)
    # Deux triangles touchés au même point (rayon sur une arête) ne comptent qu'une traversée.
    o = np.lexsort((t, r))
    r, t, signe, A, B = r[o], t[o], signe[o], A[o], B[o]
    double = np.zeros(len(r), dtype=bool)
    double[1:] = (r[1:] == r[:-1]) & (np.abs(t[1:] - t[:-1]) <= eps) & (signe[1:] == signe[:-1])
    r, signe, A, B = r[~double], signe[~double], A[~double], B[~double]
    cle = (A * np.int64(nc) + B) * nd + (r % nd)
    cles, inverse = np.unique(cle, return_inverse=True)
    enroulement = np.bincount(inverse, weights=signe).astype(np.int64)
    couple = cles // nd
    couples, inv_c = np.unique(couple, return_inverse=True)
    trois = np.zeros((len(couples), nd), dtype=np.int64)
    trois[inv_c, cles % nd] = enroulement
    w = np.median(trois, axis=1).round().astype(np.int64)
    A_c, B_c = couples // nc, couples % nc
    pris = (w != 0) & np.array([(int(x), int(y)) not in croisees and (int(y), int(x)) not in croisees
                                for x, y in zip(A_c, B_c)], dtype=bool)
    A_c, B_c, w = A_c[pris], B_c[pris], w[pris]
    np.add.at(autour, A_c, w)
    # La coque qui contient directement est la plus petite de celles qui l'enferment.
    o = np.lexsort((np.abs(volume_coque[B_c]), A_c))
    A_c, B_c = A_c[o], B_c[o]
    tete = np.ones(len(A_c), dtype=bool)
    tete[1:] = A_c[1:] != A_c[:-1]
    parent[A_c[tete]] = B_c[tete]
    return {"parent": parent, "autour": autour, "examinees": candidates}


def _chevauchements(sommets: np.ndarray, faces_coherentes: np.ndarray, coque: np.ndarray,
                    volume_coque: np.ndarray, paires: list[tuple[int, int, float]],
                    limites: list[str]) -> list[dict[str, Any]]:
    import manifold3d

    cache: dict[int, Any] = {}

    def solide(c: int):
        if c not in cache:
            f = faces_coherentes[coque == c]
            if volume_coque[c] < 0:
                f = f[:, ::-1]
            utiles, local = np.unique(f, return_inverse=True)
            maillage = manifold3d.Mesh64(vert_properties=np.ascontiguousarray(sommets[utiles], np.float64),
                                         tri_verts=np.ascontiguousarray(local.reshape(-1, 3), np.uint64))
            m = manifold3d.Manifold(maillage)
            cache[c] = m if m.status() == manifold3d.Error.NoError else str(m.status())
        return cache[c]

    resultats = []
    for x, y, longueur in paires:
        mx, my = solide(x), solide(y)
        if isinstance(mx, str) or isinstance(my, str):
            resultats.append({"coques": (x, y), "volume_commun": None,
                              "motif": "coque refusée par le calcul booléen (%s)"
                                       % (mx if isinstance(mx, str) else my)})
            continue
        resultats.append({"coques": (x, y), "volume_commun": float((mx ^ my).volume())})
    if len(cache) > 0 and any(isinstance(v, str) for v in cache.values()):
        limites.append("volume commun non calculé pour des coques que le calcul booléen refuse (non variétés)")
    return resultats


def _trame_verticale(triangles: np.ndarray, normale_coherente: np.ndarray, haut: np.ndarray) -> dict[str, Any]:
    """Volume intégré le long de rayons verticaux : longueur où l'enroulement est non nul, et où il dépasse 1."""
    centre = 0.5 * (triangles.reshape(-1, 3).max(axis=0) + triangles.reshape(-1, 3).min(axis=0))
    rayon = float(np.linalg.norm(triangles.reshape(-1, 3) - centre, axis=1).max()) or 1.0
    face, pixel, profondeur = solidite._tramer(triangles, haut, centre, rayon, RESOLUTION_TRAME)
    if not len(face):
        return {"matiere": 0.0, "multiple": 0.0, "pixels_incoherents": 0.0}
    signe = np.sign(normale_coherente[face] @ haut)
    o = np.lexsort((profondeur, pixel))
    px, z, s = pixel[o], profondeur[o], signe[o]
    # Le rayon entre dans la matière par une face qui lui fait face (signe < 0) : l'enroulement monte d'un.
    pas = -s
    cumul = np.cumsum(pas)
    debut = np.ones(len(px), dtype=bool)
    debut[1:] = px[1:] != px[:-1]
    base = np.repeat(cumul[debut] - pas[debut], np.diff(np.append(np.flatnonzero(debut), len(px))))
    w = cumul - base
    meme = np.zeros(len(px), dtype=bool)
    meme[:-1] = px[1:] == px[:-1]
    fin_px = np.ones(len(px), dtype=bool)
    fin_px[:-1] = ~meme[:-1]
    # Un pixel dont l'enroulement ne revient pas à zéro a perdu une traversée (face posée par son centre,
    # rayon sur une arête) : il est écarté et compté.
    incoherent = np.zeros(int(px.max()) + 1, dtype=bool)
    incoherent[px[fin_px & (w != 0)]] = True
    longueur = np.where(meme, np.diff(np.append(z, z[-1])), 0.0)
    valide = meme & ~incoherent[px]
    aire_pixel = (2.0 * rayon / (RESOLUTION_TRAME - 1)) ** 2
    couverts = np.unique(px)
    return {"matiere": float(longueur[valide & (w != 0)].sum() * aire_pixel),
            "multiple": float(longueur[valide & (np.abs(w) >= 2)].sum() * aire_pixel),
            "pixels_incoherents": float(incoherent[couverts].mean())}


# --------------------------------------------------------------------------- parois et vides

def _parois(grille: _Grille, triangles: np.ndarray, aire_faces: np.ndarray, normale: np.ndarray,
            taille: float) -> dict[str, Any]:
    cumul = np.cumsum(aire_faces)
    k = np.arange(POINTS_DE_PAROI)
    face_tiree = np.minimum(np.searchsorted(cumul, (k + 0.5) / POINTS_DE_PAROI * cumul[-1], side="right"),
                            len(aire_faces) - 1)
    nombre = np.bincount(face_tiree, minlength=len(aire_faces))
    face, point = solidite._points_sur_faces(triangles, nombre)
    n = normale[face]
    t_min = DEPART_RAYON * taille
    f_in, t_in = grille.lancer(point, -n, t_min, exclue=face)
    f_out, t_out = grille.lancer(point, n, t_min, exclue=face)
    # Le côté par lequel le rayon rencontre la paroi suivante dit ce qu'il a traversé : il quitte la matière
    # par l'envers d'une face (produit scalaire positif), il y entre par son endroit.
    cote_in = np.where(f_in >= 0, np.einsum("ij,ij->i", grille.normale[np.maximum(f_in, 0)], -n), 0.0)
    cote_out = np.where(f_out >= 0, np.einsum("ij,ij->i", grille.normale[np.maximum(f_out, 0)], n), 0.0)
    enfoui = (f_out >= 0) & (cote_out > 0)
    return {"nombre": len(face), "epaisseur": np.where((f_in >= 0) & (cote_in > 0), t_in, np.nan),
            "sans_paroi": f_in < 0, "paroi_inversee": (f_in >= 0) & (cote_in <= 0),
            "vide": np.where((f_out >= 0) & (cote_out <= 0), t_out, np.inf), "enfoui": enfoui}


def _part_sous(valeurs: np.ndarray, calibre: float) -> float | None:
    """Part des valeurs strictement sous le calibre, une valeur au calibre près de l'arrondi n'y étant pas."""
    return _r(float((valeurs < calibre * (1.0 - TOLERANCE_DE_CALIBRE)).mean()))


def _distribution(valeurs: np.ndarray, taille: float, echelle: float | None, motif_mm: str) -> dict[str, Any]:
    relatif = valeurs / taille
    poids = np.ones(len(valeurs))
    q = _quantiles(relatif, poids, CENTILES)
    sortie = {"centile_1": _r(q[0]), "centile_5": _r(q[1]), "mediane": _r(q[2]),
              "part_sous_fraction_de_taille": {_cle_fraction(f): _part_sous(relatif, f) for f in FRACTIONS_DE_TAILLE}}
    if echelle is None:
        sortie["millimetres"] = _non_mesurable(motif_mm)
    else:
        mm = valeurs * echelle
        qm = _quantiles(mm, poids, CENTILES)
        sortie["millimetres"] = {"mesurable": True, "centile_1": _r(qm[0]), "centile_5": _r(qm[1]),
                                 "mediane": _r(qm[2]),
                                 "part_sous": {_cle_fraction(l): _part_sous(mm, l) for l in LONGUEURS_MM}}
    return sortie


# --------------------------------------------------------------------------- porte-à-faux et îlots

def _persistance(h: np.ndarray, aretes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Minimums de la hauteur sur le graphe des arêtes et leur persistance (inf pour qui ne rejoint jamais rien).

    Balayage par hauteur croissante avec union d'ensembles disjoints : quand un sommet relie deux régions déjà
    nées, la plus jeune (le minimum le plus haut) meurt ; sa persistance est la hauteur montée depuis son
    minimum. La racine d'une région est toujours son minimum.
    """
    n = len(h)
    ordre = np.argsort(h, kind="stable")
    rang = np.empty(n, dtype=np.int64)
    rang[ordre] = np.arange(n)
    a, b = aretes[:, 0], aretes[:, 1]
    plus_haut = np.where(rang[a] > rang[b], a, b)
    plus_bas = np.where(rang[a] > rang[b], b, a)
    tri = np.argsort(plus_haut, kind="stable")
    indptr = np.searchsorted(plus_haut[tri], np.arange(n + 1)).tolist()
    voisins = plus_bas[tri].tolist()
    parent = list(range(n))
    rl = rang.tolist()
    hl = h.tolist()
    naissances = []
    morts: dict[int, float] = {}
    for v in ordre.tolist():
        d, f = indptr[v], indptr[v + 1]
        if d == f:
            naissances.append(v)
            continue
        racine = -1
        autres = None
        for w in voisins[d:f]:
            while parent[w] != w:
                parent[w] = parent[parent[w]]
                w = parent[w]
            if racine < 0:
                racine = w
            elif w != racine:
                if autres is None:
                    autres = {racine, w}
                else:
                    autres.add(w)
        if autres is None:
            parent[v] = racine
            continue
        survivant = min(autres, key=rl.__getitem__)
        for x in autres:
            if x != survivant:
                parent[x] = survivant
                morts[x] = hl[v] - hl[x]
        parent[v] = survivant
    minimums = np.array(naissances, dtype=np.int64)
    persistance = np.array([morts.get(m, np.inf) for m in naissances], dtype=np.float64)
    return minimums, persistance


def _porte_a_faux(sommets: np.ndarray, faces: np.ndarray, aire_faces: np.ndarray, normale: np.ndarray,
                  normale_sommet: np.ndarray, aretes: np.ndarray, haut: np.ndarray, taille: float,
                  exclus: np.ndarray, detail: bool) -> dict[str, Any]:
    h = sommets @ haut
    h0 = float(h.min())
    tol = TOLERANCE_APPUI * taille
    pose = (h[faces] <= h0 + tol).all(axis=1)
    cos = normale @ haut
    total = float(aire_faces.sum())
    parts = {"%g" % angle: _r(float(aire_faces[(cos < -np.sin(np.radians(angle)) - TOLERANCE_ANGULAIRE)
                                               & ~pose].sum()) / total)
             for angle in ANGLES_DE_PORTE_A_FAUX}
    minimums, persistance = _persistance(h, aretes)
    ilot = ((persistance >= tol) & (h[minimums] > h0 + tol) & (normale_sommet[minimums] @ haut < 0)
            & ~exclus[minimums])
    sortie: dict[str, Any] = {"vertical": [_r(v, 4) for v in haut], "part_aire": parts,
                              "ilots_suspendus": int(ilot.sum())}
    if detail:
        m, p = minimums[ilot], persistance[ilot]
        o = np.lexsort((h[m], -np.where(np.isfinite(p), p, np.inf)))[:DETAIL_MAX]
        sortie["ilots_detail"] = [{"hauteur_relative": _r((h[m[i]] - h0) / taille),
                                   "persistance_relative": _r(p[i] / taille) if np.isfinite(p[i]) else None,
                                   "jamais_rattache": bool(not np.isfinite(p[i]))} for i in o]
    return sortie


# --------------------------------------------------------------------------- équilibre

def _contact(sommets: np.ndarray, faces: np.ndarray, aire_faces: np.ndarray, normale: np.ndarray,
             extremites: np.ndarray, haut: np.ndarray, e1: np.ndarray, e2: np.ndarray,
             taille: float) -> dict[str, Any]:
    """Région de la surface sous le plan de tolérance : points d'appui et aire de contact projetée."""
    h = sommets @ haut
    plan = float(h.min()) + TOLERANCE_APPUI * taille
    s = plan - h                                            # positif sous le plan
    dedans = s >= 0
    a, b = extremites[:, 0], extremites[:, 1]
    coupe = dedans[a] != dedans[b]
    t = s[a[coupe]] / (s[a[coupe]] - s[b[coupe]])
    croisement = sommets[a[coupe]] + t[:, None] * (sommets[b[coupe]] - sommets[a[coupe]])
    appui = np.concatenate([sommets[dedans], croisement])
    appui_2d = np.column_stack([appui @ e1, appui @ e2])
    # Aire projetée de la partie des faces tournées vers le bas qui se trouve sous le plan (découpe exacte).
    bas = normale @ haut < 0
    sf = s[faces]
    nombre_dedans = (sf >= 0).sum(axis=1)
    fraction = np.zeros(len(faces))
    fraction[nombre_dedans == 3] = 1.0
    for nb in (1, 2):
        sel = np.flatnonzero(nombre_dedans == nb)
        if not len(sel):
            continue
        x = sf[sel]
        seul = np.argmax(x >= 0, axis=1) if nb == 1 else np.argmax(x < 0, axis=1)
        i = seul
        j, k = (i + 1) % 3, (i + 2) % 3
        si = x[np.arange(len(sel)), i]
        sj, sk = x[np.arange(len(sel)), j], x[np.arange(len(sel)), k]
        tj, tk = si / (si - sj), si / (si - sk)
        # Un seul sommet dedans : petit triangle semblable ; deux dedans : le triangle moins ce petit triangle.
        fraction[sel] = tj * tk if nb == 1 else 1.0 - tj * tk
    contact = float((aire_faces * fraction * np.abs(normale @ haut))[bas].sum())
    return {"points": appui_2d, "aire_contact": contact}


# --------------------------------------------------------------------------- mesure

def mesurer(source: str | Path | lecture.Maillage, plus_grande_dimension_mm: float | None = None,
            vertical: Any = VERTICALE_GLTF) -> dict[str, Any]:
    """Mesure l'aptitude d'un fichier (ou d'un maillage déjà lu) à être imprimé. Rend un dictionnaire sérialisable.

    Sans verticale donnée, l'axe haut est celui de la norme glTF (+y). Seul le GLB en porte une ; pour un STL, un
    OBJ ou un PLY ce choix est déclaré dans « limites », car un fichier de tranchage est le plus souvent posé Z
    haut.
    """
    rapport: dict[str, Any] = {"schema": SCHEMA,
                               "fichier": None if isinstance(source, lecture.Maillage) else str(source),
                               "limites": []}
    brut, motif = _lire(source)
    if motif is None:
        rapport["limites"] += list(brut.limites)
        motif = _verifier(brut)
    if motif is not None:
        rapport.update(_non_mesurable(motif))
        return rapport
    verticale_par_defaut = vertical is VERTICALE_GLTF
    try:
        haut = np.asarray(vertical, dtype=np.float64).reshape(3)
    except (TypeError, ValueError):
        haut = np.full(3, np.nan)
    if not np.isfinite(haut).all() or np.linalg.norm(haut) == 0:
        rapport.update(_non_mesurable("direction verticale invalide : %r" % (vertical,)))
        return rapport
    haut = haut / np.linalg.norm(haut)
    if verticale_par_defaut and not isinstance(source, lecture.Maillage) and Path(source).suffix.lower() != ".glb":
        rapport["limites"].append("verticale par défaut +y (convention glTF) : un %s ne porte aucun axe haut normalisé "
                                  "et les trancheuses le lisent le plus souvent Z haut ; porte-à-faux, îlots et "
                                  "équilibre suivent cet axe-ci" % Path(source).suffix.lower().lstrip(".").upper())
    # Un sommet qu'aucune face n'emploie ne s'imprime pas : il ne doit ni abaisser le plateau, ni agrandir l'objet,
    # ni élargir la tolérance de soudure, qui suit la diagonale des sommets.
    utiles, local = np.unique(brut.faces, return_inverse=True)
    employe = lecture.Maillage(brut.sommets[utiles], local.reshape(-1, 3).astype(np.int64), brut.piece,
                               list(brut.limites))
    soude = lecture.souder(employe)
    utiles, local = np.unique(soude.faces, return_inverse=True)
    faces_fichier = local.reshape(-1, 3).astype(np.int64)
    sommets = soude.sommets[utiles]
    faces, faces_retirees, triangles_annules = _faces_confondues(faces_fichier)
    soude = lecture.Maillage(sommets, faces, np.zeros(len(faces), np.int64), soude.limites)
    aire_faces = lecture.aires(soude)
    aire = float(aire_faces.sum())
    if len(soude.faces) == 0 or aire <= 0:
        rapport.update(_non_mesurable(
            "aucun triangle d'aire non nulle après soudure des sommets confondus"
            + (" (%d triangles confondus d'enroulements contraires s'annulent)" % triangles_annules
               if triangles_annules else "")))
        return rapport

    utiles = np.arange(len(sommets))
    e1, e2 = _base_du_plateau(haut)
    h = sommets @ haut
    hauteur = float(h[utiles].max() - h[utiles].min())
    emprise_pts = _enveloppe_2d(np.column_stack([sommets[utiles] @ e1, sommets[utiles] @ e2]))
    longueur, largeur = _rectangle_minimal(emprise_pts)
    taille = max(hauteur, longueur, largeur)
    if taille <= 0:
        rapport.update(_non_mesurable("objet réduit à un point"))
        return rapport
    echelle = None
    motif_mm = "aucune dimension réelle donnée par la demande : les longueurs restent relatives à la taille"
    if plus_grande_dimension_mm is not None:
        try:
            mm = float(plus_grande_dimension_mm)
        except (TypeError, ValueError):
            mm = float("nan")
        if np.isfinite(mm) and mm > 0:
            echelle = mm / taille
        else:
            motif_mm = "dimension réelle invalide : %r" % (plus_grande_dimension_mm,)
    limites = rapport["limites"]

    rapport.update({
        "mesurable": True,
        "lecture": {"sommets_fichier": int(len(brut.sommets)), "sommets_soudes": int(len(utiles)),
                    "faces": int(len(faces)), "faces_degenerees_retirees": int(len(brut.faces) - len(faces_fichier)),
                    "faces_confondues_retirees": faces_retirees},
        "dimensions": {"vertical": [_r(v, 4) for v in haut],
                       "origine_de_la_verticale": ("par défaut : +y, convention glTF 2.0" if verticale_par_defaut
                                                   else "donnée par l'appelant"),
                       "taille_fichier": _r(taille),
                       "hauteur_relative": _r(hauteur / taille), "longueur_relative": _r(longueur / taille),
                       "largeur_relative": _r(largeur / taille),
                       "millimetres": (_non_mesurable(motif_mm) if echelle is None else
                                       {"mesurable": True, "hauteur": _r(hauteur * echelle),
                                        "longueur": _r(longueur * echelle), "largeur": _r(largeur * echelle),
                                        "millimetres_par_unite": _r(echelle)})},
    })

    # ---- étanchéité
    # Les grandeurs de solide se calculent sur la surface où chaque triangle confondu ne compte qu'une fois ;
    # l'étanchéité, elle, décrit le fichier tel qu'il est écrit, copies comprises.
    topo = _topologie(faces, len(sommets), aire_faces)
    if faces_retirees:
        aires_fichier = lecture.aires(lecture.Maillage(sommets, faces_fichier, np.zeros(len(faces_fichier))))
        topo_fichier = _topologie(faces_fichier, len(sommets), aires_fichier)
        limites.append("%d faces confondues avec une autre (mêmes trois sommets) : les grandeurs de solide n'en "
                       "comptent qu'une, et %d triangles présents dans les deux enroulements s'annulent (paroi "
                       "commune de deux solides accolés)" % (faces_retirees, triangles_annules))
    else:
        aires_fichier, topo_fichier = aire_faces, topo
    compte = topo["compte"]
    ext = topo["extremites"]
    longueur_arete = np.linalg.norm(sommets[ext[:, 0]] - sommets[ext[:, 1]], axis=1)
    libres = compte == 1
    ext_f = topo_fichier["extremites"]
    libres_f = topo_fichier["compte"] == 1
    multiples_f = topo_fichier["compte"] > 2
    noeuds_f = topo_fichier["eventails"] > 1
    retourne = topo["retourne"]
    faces_coh = faces.copy()
    faces_coh[retourne] = faces_coh[retourne][:, ::-1]
    triangles = sommets[faces]
    triangles_coh = sommets[faces_coh]
    normale = lecture.normales(soude)
    normale_coh = np.where(retourne[:, None], -normale, normale)
    origine = 0.5 * (sommets[utiles].max(axis=0) + sommets[utiles].min(axis=0))
    volume_fichier = float(_volumes(sommets[faces_fichier], origine)[0].sum())
    v_face, g_face = _volumes(triangles_coh, origine)
    coque = topo["coque"]
    nc = topo["nombre_coques"]
    volume_coque = np.bincount(coque, weights=v_face, minlength=nc)
    aire_coque = np.bincount(coque, weights=aire_faces, minlength=nc)
    fermee = topo["libre_par_coque"] == 0
    non_orientable = topo["non_orientable"]
    ferme = not libres.any()
    # Ce que le fichier écrit est une variété close et cohérente ; l'orientation de chaque coque, qui dépend de
    # son emboîtement, est vérifiée plus bas.
    etanche_fichier = bool(not libres_f.any() and not multiples_f.any() and not noeuds_f.any()
                           and topo_fichier["aire_a_retourner"] == 0 and not topo_fichier["non_orientable"].any()
                           and topo_fichier["faces_en_double"] == 0 and volume_fichier > 0)
    etancheite = {
        "aretes_libres": int(libres_f.sum()),
        "longueur_libre_relative": _r(float(np.linalg.norm(sommets[ext_f[libres_f, 0]] - sommets[ext_f[libres_f, 1]],
                                                           axis=1).sum()) / taille),
        "aretes_multiples": int(multiples_f.sum()),
        "sommets_non_varietes": int(noeuds_f.sum()),
        "faces_en_double": topo_fichier["faces_en_double"],
        "paires_voisines_incoherentes": topo_fichier["paires_incoherentes"],
        "part_aire_a_retourner": _r(topo_fichier["aire_a_retourner"] / float(aires_fichier.sum())),
        "part_aire_non_orientable": _r(float(aires_fichier[topo_fichier["non_orientable"]].sum())
                                       / float(aires_fichier.sum())),
        "volume_signe_relatif": _r(volume_fichier / taille ** 3),
        "ferme": bool(not libres_f.any()),
        "solide_ferme_oriente": None,
    }
    rapport["etancheite"] = etancheite
    if topo["aire_a_retourner"] > 0:
        limites.append("orientation incohérente : les grandeurs de solide emploient l'orientation majoritaire "
                       "de chaque nappe")
    if (compte > 2).any() or (topo["eventails"] > 1).any():
        limites.append("arêtes ou sommets non variétés : l'intérieur reste défini par l'enroulement, une "
                       "trancheuse peut en juger autrement")

    # ---- grille, auto-intersections
    grille = _Grille(triangles_coh, CELLULES_PAR_FACE * len(faces))
    inter = _confirmer_exactement(_auto_intersections(grille, triangles, faces, coque, taille), triangles)
    complet = inter["pas"] == 1
    parois = _parois(grille, triangles_coh, aire_faces, normale_coh, taille)
    enfoui = parois["enfoui"]
    longueur_coupe = float(inter["longueur"].sum())
    croisees: set = set()
    entre = ~inter["meme_coque"]
    longueur_par_couple: dict[tuple[int, int], float] = {}
    for x, y, l_ in zip(coque[inter["a"][entre]].tolist(), coque[inter["b"][entre]].tolist(),
                        inter["longueur"][entre].tolist()):
        cle = (min(x, y), max(x, y))
        croisees.add(cle)
        longueur_par_couple[cle] = longueur_par_couple.get(cle, 0.0) + l_
    trouve = {
        "paires_examinees": int(inter["testees"]),
        "paires_qui_se_coupent": int(len(inter["a"])),
        "paires_ecartees_par_le_test_exact": inter["ecartees_par_le_test_exact"],
        "dont_coplanaires_superposees": int(inter["coplanaire"].sum()),
        "dans_une_meme_coque": int(inter["meme_coque"].sum()),
        "entre_coques": int(entre.sum()),
        "longueur_de_coupe_relative": _r(longueur_coupe / taille),
        "longueur_de_coupe_mm": (_non_mesurable(motif_mm) if echelle is None else
                                 {"mesurable": True, "valeur": _r(longueur_coupe * echelle)}),
        "part_des_paires_examinees": _r(inter["part_examinee"]),
    }
    if complet:
        rapport["auto_intersections"] = {"mesurable": True, **trouve, "part_aire_enfouie": _r(float(enfoui.mean()))}
    else:
        # Une coupe se concentre sur quelques cellules : une cellule sur k n'en voit qu'une part qui dépend de la
        # forme, et l'extrapoler rendrait un chiffre faux de moitié. Ce qui a été trouvé est rendu pour ce qu'il
        # est, un minimum ; le total n'est pas mesuré.
        rapport["auto_intersections"] = {
            **_non_mesurable("auto-intersections examinées dans une cellule sur %d seulement (%.3g des paires "
                             "candidates, plafond de calcul) : le total n'est pas mesuré"
                             % (inter["pas"], inter["part_examinee"])),
            "examen_partiel": {**trouve, "nature": "minimum : ce que l'examen partiel a trouvé"},
            "part_aire_enfouie": _r(float(enfoui.mean())),
        }
        limites.append("auto-intersections examinées en partie seulement : coques croisées, volumes communs et "
                       "choix de la méthode de volume ne voient que les coupes trouvées ; le volume est intégré")

    # ---- coques, emboîtement, cavités
    motif_ouvert = ("surface ouverte : %d arêtes libres, aucun volume n'est enfermé (longueur libre %.4g × la "
                    "taille)" % (int(libres.sum()), float(longueur_arete[libres].sum()) / taille))
    emb = _emboitement(grille, topo, triangles_coh, aire_faces, volume_coque, aire_coque, fermee, croisees,
                       taille, limites) if ferme else None
    coques: dict[str, Any] = {"nombre": nc, "fermees": int(fermee.sum()), "ouvertes": int((~fermee).sum()),
                              "part_aire_des_coques_fermees": _r(float(aire_coque[fermee].sum()) / aire)}
    detail_ordre = np.argsort(-aire_coque, kind="stable")[:DETAIL_MAX]
    if emb is None:
        coques["emboitement"] = _non_mesurable(motif_ouvert)
        rapport["cavites"] = _non_mesurable(motif_ouvert)
        # Les coques fermées d'un fichier ouvert enferment chacune un volume, que le flux donne exactement ;
        # leur somme n'est pas celle de l'objet, qui n'a pas d'intérieur défini.
        coques["volume_signe_des_coques_fermees_relatif"] = _r(float(volume_coque[fermee].sum()) / taille ** 3)
        coques["detail"] = [{"part_aire": _r(aire_coque[c] / aire), "fermee": bool(fermee[c]),
                             "volume_relatif": _r(volume_coque[c] / taille ** 3) if fermee[c] else None}
                            for c in detail_ordre]
        volume_arbre = None
        enroulement = np.zeros(nc, dtype=np.int64)
        parent = np.full(nc, -1, dtype=np.int64)
    else:
        parent, autour = emb["parent"], emb["autour"]
        signe = np.sign(volume_coque).astype(np.int64)
        enroulement = autour + signe
        enfants = np.bincount(parent[parent >= 0], weights=np.abs(volume_coque[parent >= 0]), minlength=nc)
        region = np.abs(volume_coque) - enfants
        emboitee = parent >= 0
        cavite = emboitee & (enroulement == 0)
        redondante = emboitee & (signe > 0) & (np.abs(enroulement) >= 2)
        enfermee = emboitee & (signe > 0) & (enroulement == 1) & (enroulement[np.maximum(parent, 0)] == 0)
        retournee = ~emboitee & (signe < 0)
        volume_arbre = float(region[enroulement != 0].sum())
        coques["emboitement"] = {"mesurable": True, "coques_examinees": int(len(emb["examinees"])),
                                 "emboitees": int(emboitee.sum()), "cavites": int(cavite.sum()),
                                 "matiere_redondante": int(redondante.sum()),
                                 "volume_redondant_relatif": _r(float(region[redondante].sum()) / taille ** 3),
                                 "pieces_enfermees_dans_une_cavite": int(enfermee.sum()),
                                 "retournees_isolees": int(retournee.sum())}
        coques["detail"] = [{"part_aire": _r(aire_coque[c] / aire), "fermee": bool(fermee[c]),
                             "volume_relatif": _r(volume_coque[c] / taille ** 3),
                             "enroulement_interieur": int(enroulement[c]),
                             "contenue_par": int(np.flatnonzero(detail_ordre == parent[c])[0])
                             if parent[c] in detail_ordre else (None if parent[c] < 0 else "hors du détail")}
                            for c in detail_ordre]
        volume_cavites = float(region[cavite].sum())
        enveloppe = volume_arbre + volume_cavites
        rapport["cavites"] = {"mesurable": True, "nombre": int(cavite.sum()),
                              "volume_relatif": _r(volume_cavites / taille ** 3),
                              "part_du_volume_enveloppe": _r(volume_cavites / enveloppe) if enveloppe > 0 else None,
                              "cm3": (_non_mesurable(motif_mm) if echelle is None else
                                      {"mesurable": True, "valeur": _r(volume_cavites * echelle ** 3 / 1000.0)})}

    # Chevauchement de coques fermées qui se coupent : volume commun exact.
    couples = sorted(((x, y, l_) for (x, y), l_ in longueur_par_couple.items() if fermee[x] and fermee[y]),
                     key=lambda c: -c[2])
    if len(couples) > CHEVAUCHEMENTS_MESURES_MAX:
        limites.append("volume commun calculé pour les %d paires de coques aux plus longues coupes sur %d"
                       % (CHEVAUCHEMENTS_MESURES_MAX, len(couples)))
    mesures = _chevauchements(sommets, faces_coh, coque, volume_coque, couples[:CHEVAUCHEMENTS_MESURES_MAX],
                              limites) if couples else []
    commun = sum(m["volume_commun"] for m in mesures if m["volume_commun"] is not None)
    coques["chevauchements"] = {"paires_de_coques_qui_se_coupent": len(longueur_par_couple),
                                "paires_fermees_mesurees": sum(m["volume_commun"] is not None for m in mesures),
                                "volume_commun_relatif": _r(commun / taille ** 3)}
    rapport["coques"] = coques

    # Orientation de chaque coque fermée selon son emboîtement : l'intérieur d'une coque n'est jamais à un
    # enroulement négatif. Une cavité (coque inversée dans la matière) y est à 0, une coque extérieure à 1 ; une
    # coque inversée isolée, à -1, est un objet retourné. Les coques non examinées gardent l'enroulement de leur
    # seule orientation : une cavité parmi elles n'est pas reconnue, et le drapeau reste faux, jamais faussement vrai.
    solide = bool(etanche_fichier and emb is not None and (enroulement[fermee] >= 0).all())
    etancheite["solide_ferme_oriente"] = solide

    # ---- matière
    trame = _trame_verticale(triangles, normale_coh, haut) if ferme else None
    boite = hauteur * longueur * largeur
    matiere: dict[str, Any] = {"aire_relative": _r(aire / taille ** 2)}
    if not ferme:
        matiere["volume"] = _non_mesurable(motif_ouvert)
        coques["chevauchements"]["part_du_volume_commun"] = None
    else:
        une_coque_se_traverse = bool(inter["meme_coque"].any())
        exact = volume_arbre - commun
        # Un examen partiel des auto-intersections ne prouve pas qu'aucune coque ne se traverse : seul le volume
        # intégré, juste dans ce cas, est alors retenu.
        integre = une_coque_se_traverse or not complet
        volume = trame["matiere"] if integre else exact
        coques["chevauchements"]["part_du_volume_commun"] = _r(commun / volume) if volume > 0 else None
        matiere["volume"] = {
            "mesurable": True,
            "methode": ("intégré le long de rayons verticaux (une coque se traverse elle-même)"
                        if une_coque_se_traverse else
                        "intégré le long de rayons verticaux (auto-intersections examinées en partie)"
                        if integre else "exact : flux par coque, emboîtement et volumes communs"),
            "volume_relatif": _r(volume / taille ** 3),
            "volume_exact_par_coques_relatif": _r(exact / taille ** 3),
            "volume_integre_relatif": _r(trame["matiere"] / taille ** 3),
            "part_comptee_plusieurs_fois_integree": _r(trame["multiple"] / trame["matiere"])
            if trame["matiere"] > 0 else None,
            "part_des_rayons_incoherents": _r(trame["pixels_incoherents"]),
            "remplissage_de_la_boite": _r(volume / boite) if boite > 0 else None,
            "cm3": (_non_mesurable(motif_mm) if echelle is None else
                    {"mesurable": True, "valeur": _r(volume * echelle ** 3 / 1000.0)}),
        }
        if len(couples) and any(fermee[x] and fermee[y] for x, y, _ in couples):
            limites.append("volume commun compté par paires de coques : une région prise dans trois coques à la "
                           "fois serait retirée deux fois du volume exact")
    if echelle is not None:
        matiere["aire_cm2"] = _r(aire * echelle ** 2 / 100.0)
    rapport["matiere"] = matiere

    # ---- épaisseur de paroi et largeur des vides
    expose = ~enfoui
    epaisseur = parois["epaisseur"][expose]
    mesuree = np.isfinite(epaisseur)
    section: dict[str, Any] = {"echantillons": parois["nombre"],
                               "part_aire_mesuree": _r(float((expose & np.isfinite(parois["epaisseur"])).mean())),
                               "part_aire_sans_paroi_opposee": _r(float((expose & parois["sans_paroi"]).mean())),
                               "part_aire_paroi_inversee": _r(float((expose & parois["paroi_inversee"]).mean())),
                               "part_aire_enfouie": _r(float(enfoui.mean()))}
    if mesuree.sum() == 0:
        section.update(_non_mesurable("aucun rayon rentrant ne rencontre de paroi opposée (surface sans "
                                      "épaisseur)"))
    else:
        section["mesurable"] = True
        section.update(_distribution(epaisseur[mesuree], taille, echelle, motif_mm))
    rapport["epaisseur_de_paroi"] = section
    vide = parois["vide"][expose]
    fini = np.isfinite(vide)
    if len(vide) == 0:
        section = _non_mesurable("toute la surface échantillonnée est enfouie dans la matière")
    elif fini.sum() == 0:
        # Mesuré, et nul : aucune paroi n'a de paroi en face. Seule la distribution des largeurs n'existe pas.
        section = {"mesurable": True, "part_aire_face_a_une_paroi": 0.0,
                   "centile_1": None, "centile_5": None, "mediane": None,
                   "distribution": _non_mesurable("aucun rayon sortant ne rencontre d'autre paroi"),
                   "part_sous_fraction_de_taille": {_cle_fraction(f): 0.0 for f in FRACTIONS_DE_TAILLE},
                   "millimetres": (_non_mesurable(motif_mm) if echelle is None else
                                   {"mesurable": True, "part_sous": {_cle_fraction(l): 0.0 for l in LONGUEURS_MM}})}
    else:
        section = {"mesurable": True, "part_aire_face_a_une_paroi": _r(float(fini.mean()))}
        section.update(_distribution(vide[fini], taille, echelle, motif_mm))
        # La part de l'aire sous une largeur est rapportée à TOUTE la surface exposée : un rayon qui s'échappe
        # n'a pas de paroi en face, il ne rend aucun vide étroit.
        section["part_sous_fraction_de_taille"] = {_cle_fraction(f): _part_sous(vide / taille, f)
                                                   for f in FRACTIONS_DE_TAILLE}
        if echelle is not None:
            section["millimetres"]["part_sous"] = {_cle_fraction(l): _part_sous(vide * echelle, l)
                                                   for l in LONGUEURS_MM}
    rapport["largeur_des_vides"] = section

    # ---- porte-à-faux
    normale_sommet = np.zeros_like(sommets)
    for i in range(3):
        np.add.at(normale_sommet, faces[:, i], normale_coh * aire_faces[:, None])
    exclus = np.zeros(len(sommets), dtype=bool)
    if emb is not None:
        # Un minimum sur une coque enfermée dans la matière ne s'imprime pas dans le vide.
        dans_matiere = (parent >= 0) & (enroulement[np.maximum(parent, 0)] != 0)
        exclus[faces[dans_matiere[coque]].reshape(-1)] = True
    principale = _porte_a_faux(sommets, faces, aire_faces, normale_coh, normale_sommet, ext, haut, taille,
                               exclus, detail=True)
    axiales = []
    for axe in range(3):
        for signe_axe in (1.0, -1.0):
            u = np.zeros(3)
            u[axe] = signe_axe
            if np.allclose(u, haut):
                m = {k: v for k, v in principale.items() if k != "ilots_detail"}
            else:
                m = _porte_a_faux(sommets, faces, aire_faces, normale_coh, normale_sommet, ext, u, taille,
                                  exclus, detail=False)
            axiales.append(m)
    cle = "%g" % ANGLE_DE_CLASSEMENT
    meilleure = min(axiales, key=lambda m: (m["part_aire"][cle], m["ilots_suspendus"]))
    principale["orientations_axiales"] = axiales
    principale["orientation_la_moins_en_porte_a_faux"] = {"vertical": meilleure["vertical"],
                                                         "part_aire": meilleure["part_aire"],
                                                         "ilots_suspendus": meilleure["ilots_suspendus"]}
    principale["mesurable"] = True
    if not solide:
        limites.append("porte-à-faux lu avec l'orientation cohérente majoritaire des normales : sur une surface "
                       "ouverte ou incohérente, « vers le bas » suit cette orientation")
    rapport["porte_a_faux"] = principale

    # ---- équilibre
    appui = _contact(sommets, faces, aire_faces, normale_coh, ext, haut, e1, e2, taille)
    enveloppe_appui = _enveloppe_2d(appui["points"])
    diametre = float(np.max(np.linalg.norm(enveloppe_appui[:, None] - enveloppe_appui[None], axis=2)))
    emprise = _aire_polygone(emprise_pts)
    equilibre: dict[str, Any] = {
        "aire_contact_sur_emprise": _r(appui["aire_contact"] / emprise) if emprise > 0 else None,
        "enveloppe_appui_sur_emprise": _r(_aire_polygone(enveloppe_appui) / emprise) if emprise > 0 else None,
        "diametre_appui_relatif": _r(diametre / taille),
    }
    volume_total = float(v_face.sum())
    if not ferme:
        equilibre["centre_de_masse"] = _non_mesurable(motif_ouvert)
    elif abs(volume_total) <= ECART * taille ** 3:
        equilibre["centre_de_masse"] = _non_mesurable("volume enfermé nul : aucune masse à placer")
    else:
        centre = (v_face[:, None] * g_face).sum(axis=0) / volume_total
        projete = np.array([centre @ e1, centre @ e2])
        marge = _distance_signee_au_polygone(projete, enveloppe_appui)
        altitude = float(centre @ haut - h[utiles].min())
        equilibre["centre_de_masse"] = {
            "mesurable": True,
            "hauteur_relative": _r(altitude / taille),
            "dans_l_appui": bool(marge > 0),
            "marge_relative": _r(marge / taille),
            "marge_sur_diametre_appui": _r(marge / diametre) if diametre > 0 else None,
            "angle_de_basculement_deg": _r(np.degrees(np.arctan2(marge, max(altitude, 1e-300)))),
        }
        if couples or inter["meme_coque"].any():
            limites.append("centre de masse par flux : une région comptée deux fois (coques qui se chevauchent) "
                           "y pèse double")
    if emprise > 0 or equilibre["centre_de_masse"]["mesurable"]:
        equilibre["mesurable"] = True
    else:
        equilibre.update(_non_mesurable("emprise au sol d'aire nulle et aucune masse enfermée : rien ne repose "
                                        "sur le plateau"))
    rapport["equilibre"] = equilibre

    # ---- finesse
    poids = np.bincount(topo["arete_he"], weights=np.repeat(aire_faces / 3.0, 3), minlength=len(ext))
    q = _quantiles(longueur_arete, poids, (50.0, 95.0))
    rapport["finesse"] = {"arete_mediane_relative": _r(q[0] / taille), "arete_95_relative": _r(q[1] / taille),
                          "millimetres": (_non_mesurable(motif_mm) if echelle is None else
                                          {"mesurable": True, "arete_mediane": _r(q[0] * echelle),
                                           "arete_95": _r(q[1] * echelle)})}

    rapport["definitions"] = {
        "taille": "plus grande des trois dimensions de l'objet posé : hauteur selon la verticale, longueur et "
                  "largeur du plus petit rectangle qui contient l'emprise au sol",
        "tolerance_appui": "%g × la taille au-dessus du point le plus bas : ce qui s'y trouve touche le plateau"
                           % TOLERANCE_APPUI,
        "porte_a_faux": "face dont la normale descend à plus de l'angle donné sous l'horizontale, hors faces "
                        "posées (trois sommets dans la tolérance d'appui)",
        "ilot_suspendu": "minimum de hauteur sur la surface, normale vers le bas, au-dessus du plateau, de "
                         "persistance au moins égale à la tolérance d'appui",
        "epaisseur": "distance le long de la normale rentrante jusqu'à la paroi que le rayon quitte par son envers",
        "vide": "distance le long de la normale sortante jusqu'à la paroi suivante, rencontrée par son endroit",
        "enfoui": "point dont le rayon sortant ressort d'une paroi par son envers : sa surface est dans la matière",
        "cavite": "région fermée d'enroulement nul enfermée dans la matière",
        "volume": "règle de l'enroulement non nul",
        "fractions_de_taille": list(FRACTIONS_DE_TAILLE), "longueurs_mm": list(LONGUEURS_MM),
        "echantillons_de_surface": "%d points tirés uniformément en aire (strates d'aire cumulée, suite de "
                                   "Roberts dans chaque face)" % POINTS_DE_PAROI,
    }
    limites.append("épaisseur et vides mesurés sur %d points de surface : la part d'une aire plus petite que "
                   "1/%d de la surface n'est pas résolue" % (POINTS_DE_PAROI, POINTS_DE_PAROI))
    # Une imprimante dépose de la matière : une surface qui n'enferme aucun volume et n'a d'épaisseur nulle part
    # (un triangle isolé, une feuille) ne décrit aucun objet à imprimer. Les sections restent, pour dire ce
    # qu'est cette surface ; l'aptitude, elle, n'est pas mesurable.
    enferme = ferme and matiere["volume"]["volume_relatif"] is not None and matiere["volume"]["volume_relatif"] > 0
    if not enferme and not mesuree.any():
        rapport.update(_non_mesurable("aucun solide : la surface n'enferme aucun volume et n'a d'épaisseur nulle "
                                      "part (triangle isolé ou feuille) ; les sections décrivent la surface"))
    return rapport


def main(arguments: list[str] | None = None) -> int:
    lecteur = argparse.ArgumentParser(prog="python -m juge_3d.impression",
                                      description="Mesure l'aptitude d'un maillage à être imprimé en 3D.")
    lecteur.add_argument("fichiers", nargs="+")
    lecteur.add_argument("--mm", type=float, default=None, help="plus grande dimension réelle, en millimètres")
    lecteur.add_argument("--vertical", type=float, nargs=3, default=None,
                         help="axe haut du plateau ; par défaut +y (glTF), déclaré dans les limites pour un STL")
    args = lecteur.parse_args(sys.argv[1:] if arguments is None else arguments)
    vertical = VERTICALE_GLTF if args.vertical is None else args.vertical
    for chemin in args.fichiers:
        print(json.dumps(mesurer(chemin, args.mm, vertical), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
