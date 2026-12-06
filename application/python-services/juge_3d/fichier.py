"""Le fichier livré lui-même : sa validité, son poids et ce qu'il contient.

Un livrable déclaré « prêt pour Blender, Unity, Unreal » n'est prêt que si le fichier se lit. Ce module le lit
octet par octet, sans moteur ni viewer, et rapporte des faits ; c'est le verdict qui les confronte aux budgets
des quatre usages de livraison (affichage web, moteur de jeu, impression, rendu de film).

Sections du rapport :

- **conteneur** : format (GLB, glTF en texte, STL binaire ou texte), taille, découpage (JSON, binaire, fichiers
  externes, octets en base64), version glTF, générateur déclaré, extensions utilisées et requises. Chaque
  extension est décrite, avec ce qu'il faut pour lire le fichier : un décodeur de GÉOMÉTRIE (maillage
  compressé : les sommets ne sont pas dans les accesseurs) ou un décodeur de TEXTURE (format d'image que les
  moteurs ne décodent pas tous). Décrire n'est pas juger : une compression est un choix légitime pour le web.
  Le décodeur n'est EXIGÉ que par une extension requise ; une extension seulement utilisée a un repli. Une
  primitive compressée n'est pas décodée ici : ses comptes déclarés sont rendus à part, jamais des valeurs.
- **validité** : les exigences de la spécification glTF 2.0, contrôlées ici une à une. Chaque manquement porte
  sa famille, son emplacement dans le JSON (pointeur JSON, RFC 6901) et un message ; le nombre d'erreurs est
  rendu pour chaque famille contrôlée, zéro compris, pour qu'une absence d'erreur se lise comme un contrôle
  passé et non comme un contrôle oublié. Une valeur fautive n'est comptée que dans sa famille : un accesseur
  qui déborde n'est pas lu, ses valeurs ne produisent donc pas d'autres erreurs.
- **contenu** : scènes, nœuds, maillages, primitives, appels de dessin et instances (un maillage rangé sous trois
  nœuds est dessiné trois fois), matériaux, textures, images et leurs dimensions ; sommets et triangles
  réellement dessinés ; attributs présents, en part de l'AIRE dessinée qui les porte (une part qui ne change
  pas quand on raffine le maillage) ; peaux, articulations, influences par sommet ; cibles de morphing ;
  animations (durée, canaux, clés) ; caméras et lumières.
- **mémoire** : octets de géométrie, d'animation, de peaux, d'images compressées ; mémoire graphique des
  textures décodées en RGBA 8 bits avec leur chaîne de mipmaps complète (Σ des niveaux, chaque dimension
  divisée par deux jusqu'à 1 ; ≈ largeur × hauteur × 4 × 4/3) ; textures dont un côté n'est pas une puissance
  de deux (certains moteurs les agrandissent ou refusent leurs mipmaps).
- **poids mort** : sommets qu'une soudure rendrait inutiles — identiques sur TOUS leurs attributs (inutiles
  sans aucune perte) et, à part, confondus par la seule position (la soudure de juge_3d.maillage, qui supprime
  aussi les coutures de texture légitimes) ; sommets jamais indexés ; accesseurs, vues, maillages, matériaux,
  textures, images, échantillonneurs jamais utilisés, en octets ; octets du tampon qu'aucune vue utilisée ne
  couvre ; images en double (mêmes octets) ; triangles dégénérés.
- **repère** : étendue de la scène affichée (le mètre en glTF, l'unité n'est pas déclarée en STL), point le plus
  bas et son écart à y = 0 rapporté à la hauteur, décalage horizontal de l'origine par rapport au centre de
  l'emprise rapporté à la diagonale de l'emprise. La géométrie est celle qu'un viewer affiche : repère monde de
  chaque nœud, instances, poids de morphing par défaut, peau posée par mélange linéaire des matrices. Si une
  primitive dessinée n'est pas lue, l'étendue ne serait que partielle : la section n'est pas mesurable.
- **niveaux de détail** : extension présente ou non, liste des maillages avec leur nombre de triangles et leur
  étendue propre, et groupes de maillages de même étendue à des densités différentes.
- **noms** : part des nœuds, maillages, matériaux et animations nommés ; noms en double.

Une donnée absente ou illisible rend `"mesurable": false` avec son motif, section par section ; un fichier
absent, vide, tronqué ou au JSON illisible rend `"mesurable": false` pour le tout. Le module mesure ; il ne
juge pas.

Usage :
    python -m juge_3d.fichier FICHIER [FICHIER...]
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import re
import struct
import sys
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import numpy as np

SCHEMA = "aurora.juge-3d.fichier.v1"

# --------------------------------------------------------------------------- constantes de la spécification

MAGIE_GLB = b"glTF"
BLOC_JSON = 0x4E4F534A
BLOC_BIN = 0x004E4942
TYPES_COMPOSANTE = {5120: "<i1", 5121: "<u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
NOMS_COMPOSANTE = {5120: "BYTE", 5121: "UNSIGNED_BYTE", 5122: "SHORT", 5123: "UNSIGNED_SHORT",
                   5125: "UNSIGNED_INT", 5126: "FLOAT"}
COMPOSANTES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
COLONNES_MATRICE = {"MAT2": 2, "MAT3": 3, "MAT4": 4}
FLOTTANT, OCTET, OCTET_NS, COURT, COURT_NS, ENTIER_NS = 5126, 5120, 5121, 5122, 5123, 5125
PAS_MIN, PAS_MAX = 4, 252             # bornes de bufferView.byteStride (spécification glTF 2.0, § 5.11)
MODES = {0: "points", 1: "lignes", 2: "boucle de lignes", 3: "bande de lignes", 4: "triangles",
         5: "bande de triangles", 6: "éventail de triangles"}
CHEMINS_ANIMATION = {"translation": 3, "rotation": 4, "scale": 3, "weights": 1}
INTERPOLATIONS = ("LINEAR", "STEP", "CUBICSPLINE")
TYPES_IMAGE = {"image/png": "png", "image/jpeg": "jpeg"}
TYPES_IMAGE_PAR_EXTENSION = {"EXT_texture_webp": ("image/webp", "webp"), "KHR_texture_basisu": ("image/ktx2", "ktx2"),
                             "EXT_texture_avif": ("image/avif", "avif"), "MSFT_texture_dds": ("image/vnd-ms.dds", "dds")}

# Types admis par sémantique d'attribut : (types, composante, normalisation exigée pour un entier).
# KHR_mesh_quantization élargit les positions, normales, tangentes et coordonnées de texture aux entiers.
_ENTIERS_NORMALISES = ((OCTET_NS, True), (COURT_NS, True))
ATTRIBUTS_ADMIS = {
    "POSITION": (("VEC3",), ((FLOTTANT, False),)),
    "NORMAL": (("VEC3",), ((FLOTTANT, False),)),
    "TANGENT": (("VEC4",), ((FLOTTANT, False),)),
    "TEXCOORD": (("VEC2",), ((FLOTTANT, False),) + _ENTIERS_NORMALISES),
    "COLOR": (("VEC3", "VEC4"), ((FLOTTANT, False),) + _ENTIERS_NORMALISES),
    "JOINTS": (("VEC4",), ((OCTET_NS, False), (COURT_NS, False))),
    "WEIGHTS": (("VEC4",), ((FLOTTANT, False),) + _ENTIERS_NORMALISES),
}
QUANTIFIES = {
    "POSITION": ((OCTET, None), (OCTET_NS, None), (COURT, None), (COURT_NS, None)),
    "NORMAL": ((OCTET, True), (COURT, True)),
    "TANGENT": ((OCTET, True), (COURT, True)),
    "TEXCOORD": ((OCTET, None), (OCTET_NS, None), (COURT, None), (COURT_NS, None)),
}

EXTENSIONS = {
    # nom : (décodeur exigé — "geometrie", "texture" ou None —, description)
    "KHR_draco_mesh_compression": ("geometrie", "maillage compressé Draco : sommets et indices ne se lisent qu'à "
                                                "travers un décodeur Draco"),
    "EXT_meshopt_compression": ("geometrie", "vues de tampon compressées meshoptimizer : géométrie et animations "
                                             "ne se lisent qu'à travers un décodeur meshopt"),
    "KHR_meshopt_compression": ("geometrie", "vues de tampon compressées meshoptimizer (version Khronos)"),
    "KHR_mesh_quantization": (None, "attributs rangés en entiers (positions, normales, coordonnées de texture), "
                                    "lisibles sans décodeur"),
    "KHR_texture_basisu": ("texture", "textures KTX2 / Basis Universal : transcodeur nécessaire"),
    "EXT_texture_webp": ("texture", "textures WebP : décodeur WebP nécessaire"),
    "EXT_texture_avif": ("texture", "textures AVIF : décodeur AVIF nécessaire"),
    "MSFT_texture_dds": ("texture", "textures DDS : décodeur DDS nécessaire"),
    "KHR_texture_transform": (None, "décalage, rotation et échelle des coordonnées de texture"),
    "KHR_materials_emissive_strength": (None, "intensité d'émission au-delà de 1"),
    "KHR_materials_ior": (None, "indice de réfraction"),
    "KHR_materials_specular": (None, "intensité et couleur spéculaires"),
    "KHR_materials_transmission": (None, "transmission de la lumière à travers la surface"),
    "KHR_materials_volume": (None, "épaisseur et atténuation d'un volume transmissif"),
    "KHR_materials_clearcoat": (None, "couche de vernis"),
    "KHR_materials_sheen": (None, "lustre des fibres (tissu)"),
    "KHR_materials_iridescence": (None, "irisation en couche mince"),
    "KHR_materials_anisotropy": (None, "reflet anisotrope"),
    "KHR_materials_dispersion": (None, "dispersion chromatique"),
    "KHR_materials_diffuse_transmission": (None, "transmission diffuse (matière fine translucide)"),
    "KHR_materials_unlit": (None, "matériau non éclairé"),
    "KHR_materials_variants": (None, "variantes de matériaux par primitive"),
    "KHR_materials_pbrSpecularGlossiness": (None, "modèle spéculaire-brillance (ancien, retiré de la norme)"),
    "KHR_lights_punctual": (None, "lumières ponctuelles, spots et directionnelles"),
    "EXT_lights_image_based": (None, "éclairage par image d'environnement"),
    "EXT_mesh_gpu_instancing": (None, "instances d'un même maillage dessinées en un appel"),
    "MSFT_lod": (None, "niveaux de détail d'un nœud ou d'un matériau"),
    "KHR_animation_pointer": (None, "animation de propriétés quelconques par pointeur JSON"),
    "KHR_xmp_json_ld": (None, "métadonnées XMP"),
    "KHR_node_visibility": (None, "visibilité des nœuds"),
}

FAMILLES = {
    "conteneur": "en-tête GLB, longueur déclarée, blocs JSON et binaire, alignement des blocs",
    "json": "propriétés obligatoires, valeurs hors de leur énumération, extensions requises non déclarées",
    "reference_inexistante": "indice qui désigne un objet absent (tampon, vue, accesseur, maillage, matériau, "
                             "texture, image, échantillonneur, nœud, peau, caméra, scène) ou fichier externe absent",
    "debordement": "accesseur qui dépasse sa vue, vue qui dépasse son tampon, tampon plus long que ses données",
    "alignement": "décalage d'accesseur non multiple de la taille de sa composante ; attribut de sommet dont le "
                  "décalage ou le pas effectif (élément serré sans pas de vue) n'est pas multiple de 4 ; pas de "
                  "vue hors de [4, 252] ou non multiple de 4",
    "type_composante": "type ou composante interdits pour l'usage (indices signés, positions entières, etc.)",
    "min_max": "min et max absents là où ils sont exigés (POSITION, temps d'animation) ou non conformes aux données",
    "accesseur_creux": "indices d'un accesseur clairsemé non strictement croissants ou hors de l'accesseur",
    "indices_hors_sommets": "indice de sommet au-delà du nombre de sommets, ou valeur de redémarrage interdite",
    "longueurs_attributs": "attributs (et cibles de morphing) de longueurs différentes dans une primitive",
    "mode_de_trace": "nombre de sommets incompatible avec le mode de tracé",
    "noeud_matrice_et_trs": "nœud qui porte à la fois une matrice et une translation, rotation ou échelle",
    "cycle_noeuds": "nœud qui est son propre ancêtre",
    "hierarchie": "nœud rangé sous deux parents, racine de scène qui a un parent, nœud skinné sans maillage",
    "scene_absente": "des nœuds ou maillages mais aucune scène à afficher",
    "type_image": "type d'image absent, interdit ou contredit par les octets, image illisible",
    "peau_matrices_liaison": "nombre de matrices de liaison différent du nombre d'articulations, type autre que MAT4",
    "peau_attributs": "nœud skinné dont une primitive n'a pas JOINTS_0 et WEIGHTS_0, ou jeux dépareillés",
    "peau_articulation_hors": "indice d'articulation au-delà des articulations de la peau",
    "peau_poids_somme": "poids négatifs ou dont la somme s'écarte de 1 plus que leur arrondi ne l'explique",
    "animation_temps": "temps d'animation négatifs ou non strictement croissants",
    "animation_longueurs": "nombre de valeurs incompatible avec le nombre de temps et l'interpolation",
    "animation_cible": "canal qui vise un nœud porteur d'une matrice, ou deux canaux sur la même propriété",
    "quaternion_non_unitaire": "rotation (nœud ou animation) dont la norme s'écarte de 1",
    "vecteur_non_unitaire": "normale non unitaire, tangente non unitaire ou de signe w autre que ±1",
    "non_fini": "valeur NaN ou infinie dans un accesseur ou dans le JSON",
}

# Tolérances : chacune dit ce que l'arrondi explique, aucune n'est un seuil de qualité.
TOLERANCE_UNITAIRE = 5e-5        # norme d'un vecteur unitaire en virgule flottante : tolérance du validateur Khronos
CHIFFRES_MIN_MAX = 7             # un min/max écrit en décimal avec 7 chiffres significatifs (≈ simple précision)
EPSILON_SIMPLE = 2.0 ** -23      # écart entre 1 et le flottant simple suivant
SOUDURE_RELATIVE = 1e-6          # même tolérance que juge_3d.maillage.souder (relative à la diagonale)
MEME_ETENDUE_RELATIVE = 0.01     # deux maillages ont la même étendue à 1 % de leur diagonale près
LISTE_MAX = 200                  # éléments détaillés par liste ; les comptes restent exacts au-delà
OCTETS_RGBA8 = 4
ALIGNEMENT_SOMMET = 4            # chaque élément d'un attribut de sommet commence sur 4 octets (glTF 2.0, § 3.6.2.4)
# Chaque accesseur est converti en double précision, avec une ou deux copies de travail : au-delà de 1 Gio pour
# un seul accesseur, la mesure sortirait des 4 Go alloués à l'instrument. C'est une borne de l'instrument, pas un
# jugement du fichier : l'accesseur est déclaré non lu, avec son motif.
BUDGET_ACCESSEUR_OCTETS = 2 ** 30
EXTENSIONS_MESHOPT = ("EXT_meshopt_compression", "KHR_meshopt_compression")


class _Illisible(Exception):
    """Le fichier ne se lit pas du tout : le motif est rendu, aucune mesure n'est tentée."""


def _r(valeur: float | None, chiffres: int = 6) -> float | None:
    if valeur is None or not np.isfinite(valeur):
        return None
    return round(float(valeur), chiffres) + 0.0


def _entier(valeur: Any) -> bool:
    return isinstance(valeur, int) and not isinstance(valeur, bool)


def _nombre(valeur: Any) -> bool:
    return isinstance(valeur, (int, float)) and not isinstance(valeur, bool)


def _parmi(valeur: Any, valeurs: dict | tuple) -> bool:
    """Appartenance d'une valeur lue dans le JSON, qui peut être un tableau ou un objet (non hachables)."""
    return isinstance(valeur, (str, int, float)) and not isinstance(valeur, bool) and valeur in valeurs


def _nom_composante(ct: Any) -> str:
    return NOMS_COMPOSANTE[ct] if _parmi(ct, NOMS_COMPOSANTE) else repr(ct)


def _mipmaps(largeur: int, hauteur: int) -> int:
    """Texels de la chaîne complète : chaque niveau divise chaque côté par deux (arrondi bas), jusqu'à 1 × 1."""
    total, l, h = 0, int(largeur), int(hauteur)
    while True:
        total += l * h
        if l == 1 and h == 1:
            return total
        l, h = max(1, l // 2), max(1, h // 2)


def _puissance_de_deux(n: int) -> bool:
    return n > 0 and (n & (n - 1)) == 0


def _type_par_octets(donnees: bytes) -> str | None:
    if donnees[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if donnees[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if donnees[:4] == b"RIFF" and donnees[8:12] == b"WEBP":
        return "webp"
    if donnees[:12] == b"\xabKTX 20\xbb\r\n\x1a\n":
        return "ktx2"
    if donnees[:4] == b"DDS ":
        return "dds"
    if donnees[4:8] == b"ftyp" and donnees[8:12] in (b"avif", b"avis"):
        return "avif"
    return None


# --------------------------------------------------------------------------- lecture du conteneur

def _lire_glb(donnees: bytes, conteneur: dict[str, Any], erreurs: "_Erreurs") -> tuple[Any, memoryview | None]:
    if len(donnees) < 20:
        raise _Illisible("GLB tronqué : %d octets, l'en-tête et le premier bloc en demandent 20" % len(donnees))
    _, version, longueur = struct.unpack_from("<4sII", donnees, 0)
    conteneur["version_conteneur"] = int(version)
    if version != 2:
        erreurs.ajouter("conteneur", "", "version du conteneur GLB %d (2 attendu)" % version)
    if longueur > len(donnees):
        raise _Illisible("GLB tronqué : l'en-tête annonce %d octets, le fichier en a %d" % (longueur, len(donnees)))
    if longueur < len(donnees):
        erreurs.ajouter("conteneur", "", "%d octets après la fin annoncée par l'en-tête" % (len(donnees) - longueur))
    vue = memoryview(donnees)[:longueur]
    position, blocs, texte, binaire = 12, [], None, None
    while position + 8 <= longueur:
        taille, genre = struct.unpack_from("<II", donnees, position)
        if position + 8 + taille > longueur:
            raise _Illisible("GLB tronqué : le bloc %d annonce %d octets au-delà de la fin du fichier"
                             % (len(blocs), position + 8 + taille - longueur))
        if taille % 4:
            erreurs.ajouter("conteneur", "", "bloc %d de %d octets : la longueur d'un bloc est un multiple de 4"
                            % (len(blocs), taille))
        contenu = vue[position + 8:position + 8 + taille]
        if not blocs and genre != BLOC_JSON:
            raise _Illisible("GLB sans bloc JSON en tête")
        if genre == BLOC_JSON and texte is None:
            texte = bytes(contenu)
        elif genre == BLOC_BIN and binaire is None and len(blocs) == 1:
            binaire = contenu
        elif genre in (BLOC_JSON, BLOC_BIN):
            erreurs.ajouter("conteneur", "", "bloc %d : second bloc %s ou bloc binaire hors de la deuxième place"
                            % (len(blocs), "JSON" if genre == BLOC_JSON else "BIN"))
        blocs.append({"type": {BLOC_JSON: "JSON", BLOC_BIN: "BIN"}.get(genre, "inconnu 0x%08X" % genre),
                      "octets": int(taille)})
        position += 8 + taille
    if position != longueur:
        raise _Illisible("GLB tronqué : %d octets en fin de fichier ne forment pas un bloc" % (longueur - position))
    if texte is None:
        raise _Illisible("GLB sans bloc JSON")
    conteneur["decoupage"] = {"en_tete": 12, "blocs": blocs,
                              "json": len(texte), "binaire": 0 if binaire is None else len(binaire)}
    return _lire_json(texte, "utf-8"), binaire


def _lire_json(octets: bytes, encodage: str) -> Any:
    try:
        return json.loads(octets.decode(encodage))
    except (UnicodeDecodeError, ValueError) as erreur:
        raise _Illisible("JSON illisible : %s" % erreur) from erreur
    except RecursionError as erreur:
        # Le lecteur JSON descend d'un appel par niveau : une imbrication sans fin épuise la pile, pas la mémoire.
        raise _Illisible("JSON illisible : imbrication plus profonde que la pile du lecteur") from erreur


def _donnees_uri(uri: str, dossier: Path, emplacement: str, erreurs: "_Erreurs",
                 externes: list[dict[str, Any]], decoupage: dict[str, int]) -> bytes | None:
    """Octets désignés par une URI : donnée embarquée en base64, ou fichier voisin (jamais le réseau)."""
    if uri.startswith("data:"):
        entete, _, charge = uri.partition(",")
        if ";base64" not in entete:
            erreurs.ajouter("json", emplacement, "URI de données sans encodage base64")
            return None
        try:
            octets = base64.b64decode(charge, validate=True)
        except ValueError as erreur:
            erreurs.ajouter("json", emplacement, "base64 illisible : %s" % erreur)
            return None
        decoupage["base64"] = decoupage.get("base64", 0) + len(charge)
        return octets
    # « C:\\… » ou « C:/… » : un chemin absolu Windows (lettre de lecteur), pas un schéma d'URI ; il est traité
    # comme un chemin, donc refusé plus bas parce qu'hors du dossier de livraison.
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", uri) and not re.match(r"^[a-zA-Z]:[\\/]", uri):
        erreurs.ajouter("reference_inexistante", emplacement, "URI distante non lue (%s) : aucun accès réseau"
                        % uri.split(":", 1)[0])
        return None
    entree: dict[str, Any] = {"uri": uri}
    externes.append(entree)
    try:
        racine = dossier.resolve()
        cible = (dossier / unquote(uri)).resolve()
    except (OSError, ValueError, RuntimeError) as erreur:
        erreurs.ajouter("json", emplacement, "URI qui ne désigne aucun chemin lisible : %s" % erreur)
        entree.update({"lu": False, "motif": "chemin illisible"})
        return None
    if not cible.is_relative_to(racine):
        # Le fichier mesuré peut venir d'un tiers : il ne doit pas faire lire, ni sonder, un fichier hors de son
        # dossier de livraison. Ni l'existence ni la taille de la cible ne sont donc rapportées.
        entree.update({"lu": False, "motif": "hors du dossier de livraison, non lu"})
        erreurs.avertir(emplacement, "URI hors du dossier de livraison (%s) : non lue" % uri)
        return None
    entree["present"] = cible.is_file()
    if not entree["present"]:
        erreurs.ajouter("reference_inexistante", emplacement, "fichier externe absent : %s" % uri)
        return None
    try:
        octets = cible.read_bytes()
    except OSError as erreur:
        entree.update({"lu": False, "motif": "lecture impossible : %s" % erreur.strerror})
        erreurs.avertir(emplacement, "fichier externe présent mais illisible (%s)" % erreur.strerror)
        return None
    entree["octets"] = len(octets)
    return octets


class _Erreurs:
    def __init__(self) -> None:
        self.liste: list[dict[str, str]] = []
        self.compte = {famille: 0 for famille in FAMILLES}
        self.avertissements: list[dict[str, str]] = []

    def ajouter(self, famille: str, emplacement: str, message: str) -> None:
        self.compte[famille] += 1
        if len(self.liste) < LISTE_MAX * 5:
            self.liste.append({"famille": famille, "emplacement": emplacement, "message": message})

    def avertir(self, emplacement: str, message: str) -> None:
        if len(self.avertissements) < LISTE_MAX:
            self.avertissements.append({"emplacement": emplacement, "message": message})


# --------------------------------------------------------------------------- document glTF

class _Document:
    """JSON et tampons d'un glTF, lus défensivement : un indice ou un type fautif est une erreur, pas un plantage."""

    def __init__(self, gltf: Any, tampons: list[Any], erreurs: _Erreurs, limites: list[str]) -> None:
        self.gltf = gltf
        self.tampons = tampons
        self.erreurs = erreurs
        self.limites = limites
        self.utilisees = set(self.liste_texte("extensionsUsed"))
        self.cache: dict[int, np.ndarray] = {}
        self.lisible: list[bool] = []
        self.taille_element: list[int] = []
        # Accesseurs valides dont les données ne sont pas lues ici (compressées, ou hors du budget mémoire) :
        # indice → motif. Ils ne sont ni des erreurs du fichier ni des tableaux de zéros.
        self.non_lus: dict[int, str] = {}
        self.desalignes: set[int] = set()
        self.alignement_vu: set[int] = set()
        self.draco: set[int] = set()

    def reperer_draco(self) -> None:
        """Accesseurs d'une primitive KHR_draco_mesh_compression : sans vue, leurs valeurs sont dans le flux Draco.

        La spécification glTF remplit de zéros un accesseur sans vue ; l'extension Draco, elle, en fait la place
        d'un attribut décodé. Le lire comme des zéros fabriquerait une géométrie plate qui n'est pas dans le fichier.
        """
        for maillage in self.liste("meshes"):
            prims = maillage.get("primitives") if isinstance(maillage, dict) else None
            for prim in prims if isinstance(prims, list) else []:
                if not isinstance(prim, dict):
                    continue
                if not isinstance((prim.get("extensions") or {}).get("KHR_draco_mesh_compression"), dict):
                    continue
                attributs = prim.get("attributes") if isinstance(prim.get("attributes"), dict) else {}
                self.draco.update(i for i in list(attributs.values()) + [prim.get("indices")] if _entier(i))

    def liste(self, cle: str) -> list:
        valeur = self.gltf.get(cle, [])
        if not isinstance(valeur, list):
            self.erreurs.ajouter("json", "/" + cle, "« %s » n'est pas un tableau" % cle)
            self.gltf[cle] = []
            return []
        return valeur

    def liste_texte(self, cle: str) -> list[str]:
        valeur = self.gltf.get(cle, [])
        return [v for v in valeur if isinstance(v, str)] if isinstance(valeur, list) else []

    def objet(self, espace: str, i: int) -> dict:
        o = self.liste(espace)[i]
        return o if isinstance(o, dict) else {}

    def ref(self, valeur: Any, espace: str, emplacement: str, obligatoire: bool = False) -> int | None:
        if valeur is None:
            if obligatoire:
                self.erreurs.ajouter("json", emplacement, "indice obligatoire absent (%s)" % espace)
            return None
        n = len(self.liste(espace))
        if not _entier(valeur) or not 0 <= valeur < n:
            self.erreurs.ajouter("reference_inexistante", emplacement,
                                 "%s[%r] n'existe pas (%d présents)" % (espace, valeur, n))
            return None
        return int(valeur)

    # ------------------------------------------------------------------ accesseurs

    def _element(self, acc: dict) -> int | None:
        cs = np.dtype(TYPES_COMPOSANTE[acc["componentType"]]).itemsize
        genre = acc["type"]
        if genre in COLONNES_MATRICE and cs < 4:
            # Chaque colonne d'une matrice commence sur 4 octets (spécification glTF 2.0, § 3.6.2.4).
            lignes = COLONNES_MATRICE[genre]
            colonne = -(-lignes * cs // 4) * 4
            return lignes * colonne
        return COMPOSANTES[genre] * cs

    def verifier_vues(self) -> None:
        for i, vue in enumerate(self.liste("bufferViews")):
            ou = "/bufferViews/%d" % i
            if not isinstance(vue, dict):
                self.erreurs.ajouter("json", ou, "vue qui n'est pas un objet")
                continue
            b = self.ref(vue.get("buffer"), "buffers", ou + "/buffer", obligatoire=True)
            debut, longueur = vue.get("byteOffset", 0), vue.get("byteLength")
            if not _entier(debut) or debut < 0 or not _entier(longueur) or longueur < 1:
                self.erreurs.ajouter("json", ou, "byteOffset ou byteLength absent ou invalide")
                vue["_valide"] = False
                continue
            pas = vue.get("byteStride")
            if pas is not None and (not _entier(pas) or not PAS_MIN <= pas <= PAS_MAX or pas % 4):
                self.erreurs.ajouter("alignement", ou + "/byteStride", "pas de %r octets (multiple de 4 entre %d "
                                     "et %d)" % (pas, PAS_MIN, PAS_MAX))
            vue["_valide"] = b is not None
            extensions = vue.get("extensions") if isinstance(vue.get("extensions"), dict) else {}
            for nom in EXTENSIONS_MESHOPT:
                if isinstance(extensions.get(nom), dict):
                    vue["_meshopt"] = nom
                    self.ref(extensions[nom].get("buffer"), "buffers", ou + "/extensions/%s/buffer" % nom, True)
            if b is None:
                continue
            tampon = self.objet("buffers", b)
            declare = tampon.get("byteLength")
            if _entier(declare) and debut + longueur > declare:
                self.erreurs.ajouter("debordement", ou, "la vue finit à l'octet %d, le tampon %d en déclare %d"
                                     % (debut + longueur, b, declare))
                vue["_valide"] = False
            elif self.tampons[b] is None or debut + longueur > len(self.tampons[b]):
                # Le tampon est absent ou plus court que déclaré : cette erreur est déjà portée par le tampon.
                # Une vue meshopt sur un tampon de repli vide n'a ses octets que dans le flux compressé.
                vue["_valide"] = False
                if vue.get("_meshopt") and tampon.get("_repli"):
                    vue["_compressee"] = True

    def verifier_accesseurs(self) -> None:
        vues = self.liste("bufferViews")
        for i, acc in enumerate(self.liste("accessors")):
            ou = "/accessors/%d" % i
            self.lisible.append(False)
            self.taille_element.append(0)
            if not isinstance(acc, dict):
                self.erreurs.ajouter("json", ou, "accesseur qui n'est pas un objet")
                continue
            ct, genre, n = acc.get("componentType"), acc.get("type"), acc.get("count")
            bon = True
            if not _parmi(ct, TYPES_COMPOSANTE):
                self.erreurs.ajouter("type_composante", ou + "/componentType", "type de composante %r inconnu" % ct)
                bon = False
            if not _parmi(genre, COMPOSANTES):
                self.erreurs.ajouter("type_composante", ou + "/type", "type %r inconnu" % genre)
                bon = False
            if not _entier(n) or n < 1:
                self.erreurs.ajouter("json", ou + "/count", "nombre d'éléments %r (au moins 1)" % n)
                bon = False
            if acc.get("normalized") and ct in (FLOTTANT, ENTIER_NS):
                self.erreurs.ajouter("type_composante", ou + "/normalized", "normalisation interdite pour %s"
                                     % NOMS_COMPOSANTE[ct])
            if not bon:
                continue
            element = self._element(acc)
            self.taille_element[i] = element
            cs = np.dtype(TYPES_COMPOSANTE[ct]).itemsize
            lisible = True
            if "bufferView" not in acc and i in self.draco and "sparse" not in acc:
                self.non_lus[i] = "compressé (KHR_draco_mesh_compression), sans décodeur ici"
                continue
            if "bufferView" in acc:
                v = self.ref(acc["bufferView"], "bufferViews", ou + "/bufferView")
                if v is None:
                    continue
                vue = vues[v] if isinstance(vues[v], dict) else {}
                decalage = acc.get("byteOffset", 0)
                if not _entier(decalage) or decalage < 0:
                    self.erreurs.ajouter("json", ou + "/byteOffset", "décalage %r invalide" % decalage)
                    continue
                debut_vue = vue.get("byteOffset", 0) if _entier(vue.get("byteOffset", 0)) else 0
                if decalage % cs or (debut_vue + decalage) % cs:
                    self.erreurs.ajouter("alignement", ou + "/byteOffset",
                                         "décalage %d (et %d dans le tampon) non multiple de %d"
                                         % (decalage, debut_vue + decalage, cs))
                    self.desalignes.add(i)
                pas = vue.get("byteStride") if _entier(vue.get("byteStride")) else element
                if pas < element:
                    self.erreurs.ajouter("debordement", ou, "pas de vue %d plus court que l'élément (%d)"
                                         % (pas, element))
                    continue
                fin = decalage + pas * (n - 1) + element
                longueur = vue.get("byteLength", 0) if _entier(vue.get("byteLength", 0)) else 0
                if fin > longueur:
                    self.erreurs.ajouter("debordement", ou, "l'accesseur finit à l'octet %d de sa vue, qui en a %d"
                                         % (fin, longueur))
                    continue
                lisible = bool(vue.get("_valide"))
                if vue.get("_compressee"):
                    self.non_lus[i] = "vue compressée (%s), sans décodeur ici" % vue["_meshopt"]
                    continue
                if not lisible:
                    self.limites.append("accesseur %d non lu : sa vue n'est pas lisible" % i)
            if n * COMPOSANTES[genre] * 8 > BUDGET_ACCESSEUR_OCTETS:
                self.non_lus[i] = ("%d éléments : %.1f Gio en double précision, au-delà du budget de %.0f Gio par "
                                   "accesseur" % (n, n * COMPOSANTES[genre] * 8 / 2 ** 30,
                                                  BUDGET_ACCESSEUR_OCTETS / 2 ** 30))
                self.limites.append("accesseur %d non lu : %s" % (i, self.non_lus[i]))
                continue
            creux = acc.get("sparse")
            if creux is not None:
                lisible = self._verifier_creux(i, acc, creux, ou + "/sparse") and lisible
            self.lisible[i] = lisible

    def _verifier_creux(self, i: int, acc: dict, creux: Any, ou: str) -> bool:
        if not isinstance(creux, dict) or not _entier(creux.get("count")) or creux["count"] < 1:
            self.erreurs.ajouter("json", ou, "accesseur clairsemé sans nombre de valeurs")
            return False
        k = creux["count"]
        for partie, element in (("indices", None), ("values", self._element(acc))):
            spec = creux.get(partie)
            if not isinstance(spec, dict):
                self.erreurs.ajouter("json", ou + "/" + partie, "partie absente")
                return False
            if partie == "indices":
                ct = spec.get("componentType")
                if ct not in (OCTET_NS, COURT_NS, ENTIER_NS):
                    self.erreurs.ajouter("type_composante", ou + "/indices/componentType",
                                         "indices clairsemés de type %r (entier non signé exigé)" % ct)
                    return False
                element = np.dtype(TYPES_COMPOSANTE[ct]).itemsize
            v = self.ref(spec.get("bufferView"), "bufferViews", ou + "/" + partie + "/bufferView", True)
            if v is None:
                return False
            vue = self.objet("bufferViews", v)
            fin = spec.get("byteOffset", 0) + element * k
            if fin > vue.get("byteLength", 0):
                self.erreurs.ajouter("debordement", ou + "/" + partie, "la partie finit à l'octet %d de sa vue, "
                                     "qui en a %d" % (fin, vue.get("byteLength", 0)))
                return False
            if not vue.get("_valide"):
                return False
        indices = self._tranche(creux["indices"], creux["indices"]["componentType"], 1, k).reshape(-1)
        if len(indices) > 1 and not (np.diff(indices.astype(np.int64)) > 0).all():
            self.erreurs.ajouter("accesseur_creux", ou + "/indices", "indices non strictement croissants")
            return False
        if indices.size and int(indices.max()) >= acc["count"]:
            self.erreurs.ajouter("accesseur_creux", ou + "/indices", "indice %d au-delà des %d éléments"
                                 % (int(indices.max()), acc["count"]))
            return False
        return True

    def _tranche(self, spec: dict, ct: int, k: int, n: int) -> np.ndarray:
        vue = self.objet("bufferViews", spec["bufferView"])
        debut = vue.get("byteOffset", 0) + spec.get("byteOffset", 0)
        dt = np.dtype(TYPES_COMPOSANTE[ct])
        return np.frombuffer(self.tampons[vue["buffer"]], dtype=dt, count=n * k, offset=debut).reshape(n, k)

    def brut(self, i: int | None) -> np.ndarray | None:
        """Valeurs d'un accesseur dans leur type natif, forme (n, composantes) ; None s'il n'est pas lisible."""
        if i is None or i >= len(self.lisible) or not self.lisible[i]:
            return None
        if i in self.cache:
            return self.cache[i]
        acc = self.gltf["accessors"][i]
        dt = np.dtype(TYPES_COMPOSANTE[acc["componentType"]])
        n, k, element = acc["count"], COMPOSANTES[acc["type"]], self.taille_element[i]
        if "bufferView" in acc:
            vue = self.gltf["bufferViews"][acc["bufferView"]]
            debut = vue.get("byteOffset", 0) + acc.get("byteOffset", 0)
            pas = vue.get("byteStride") or element
            octets = np.frombuffer(self.tampons[vue["buffer"]], dtype=np.uint8, count=pas * (n - 1) + element,
                                   offset=debut)
            lignes = np.lib.stride_tricks.as_strided(octets, shape=(n, element), strides=(pas, 1))
            if element != k * dt.itemsize:
                colonnes = COLONNES_MATRICE[acc["type"]]
                pas_colonne = element // colonnes
                garde = np.concatenate([np.arange(c * pas_colonne, c * pas_colonne + colonnes * dt.itemsize)
                                        for c in range(colonnes)])
                lignes = lignes[:, garde]
            valeurs = np.ascontiguousarray(lignes).view(dt).reshape(n, k)
        else:
            valeurs = np.zeros((n, k), dt)
        creux = acc.get("sparse")
        if creux:
            m = creux["count"]
            indices = self._tranche(creux["indices"], creux["indices"]["componentType"], 1, m).reshape(-1)
            valeurs = valeurs.copy()
            valeurs[indices.astype(np.int64)] = self._tranche(creux["values"], acc["componentType"], k, m)
        self.cache[i] = valeurs
        return valeurs

    def flottant(self, i: int | None) -> np.ndarray | None:
        """Valeurs en double précision, normalisation des entiers appliquée (spécification glTF 2.0, § 3.11)."""
        valeurs = self.brut(i)
        if valeurs is None:
            return None
        acc = self.gltf["accessors"][i]
        sortie = valeurs.astype(np.float64)
        if acc.get("normalized") and valeurs.dtype.kind in "iu":
            maximum = float(np.iinfo(valeurs.dtype).max)
            sortie /= maximum
            if valeurs.dtype.kind == "i":
                np.maximum(sortie, -1.0, out=sortie)
        return sortie

    def octets_accesseur(self, i: int) -> int:
        acc = self.objet("accessors", i)
        if i >= len(self.taille_element) or not _entier(acc.get("count")):
            return 0
        return acc["count"] * self.taille_element[i]


# --------------------------------------------------------------------------- contrôles de validité

def _attendu_type(doc: _Document, i: int | None, ou: str, genres: tuple[str, ...],
                  admis: tuple[tuple[int, bool | None], ...], quoi: str) -> bool:
    if i is None or i >= len(doc.lisible):
        return False
    acc = doc.objet("accessors", i)
    if acc.get("type") not in genres:
        doc.erreurs.ajouter("type_composante", ou, "%s de type %r (%s attendu)" % (quoi, acc.get("type"),
                                                                                   " ou ".join(genres)))
        return False
    ct, norme = acc.get("componentType"), bool(acc.get("normalized"))
    for type_admis, normalise in admis:
        if ct == type_admis and (normalise is None or type_admis == FLOTTANT or normalise == norme):
            return True
    doc.erreurs.ajouter("type_composante", ou, "%s en %s%s : type de composante interdit"
                        % (quoi, _nom_composante(ct), " normalisé" if norme else ""))
    return False


def _verifier_min_max(doc: _Document, exiges: set[int]) -> None:
    """Min et max déclarés : exigés pour POSITION et les temps d'animation, conformes aux données partout."""
    for i, acc in enumerate(doc.liste("accessors")):
        if not isinstance(acc, dict) or i >= len(doc.lisible):
            continue
        ou = "/accessors/%d" % i
        declares = {cle: acc.get(cle) for cle in ("min", "max") if cle in acc}
        if i in exiges and len(declares) < 2:
            doc.erreurs.ajouter("min_max", ou, "min et max exigés et absents")
        valeurs = doc.brut(i)
        if valeurs is None or not declares:
            continue
        k = valeurs.shape[1]
        finies = valeurs if valeurs.dtype.kind in "iu" else valeurs[np.isfinite(valeurs).all(axis=1)]
        for cle, declare in declares.items():
            if not isinstance(declare, list) or len(declare) != k or not all(_nombre(v) for v in declare):
                doc.erreurs.ajouter("min_max", ou + "/" + cle, "%s n'a pas %d nombres" % (cle, k))
                continue
            if not len(finies):
                continue
            reel = (finies.min(axis=0) if cle == "min" else finies.max(axis=0)).astype(np.float64)
            d = np.asarray(declare, dtype=np.float64)
            if not np.isfinite(d).all():
                doc.erreurs.ajouter("non_fini", ou + "/" + cle, "%s non fini" % cle)
                continue
            if valeurs.dtype.kind in "iu":
                faux = d != reel
            else:
                tolerance = 0.5 * 10.0 ** (1 - CHIFFRES_MIN_MAX) * np.abs(reel) + np.spacing(
                    np.abs(reel).astype(np.float32)).astype(np.float64)
                faux = np.abs(d.astype(np.float32).astype(np.float64) - reel) > tolerance
            if faux.any():
                doc.erreurs.ajouter("min_max", ou + "/" + cle, "%s déclaré %s, données %s" % (
                    cle, [float(v) for v in d], [float(v) for v in reel]))


def _verifier_finis(doc: _Document) -> None:
    for i, acc in enumerate(doc.liste("accessors")):
        if isinstance(acc, dict) and acc.get("componentType") == FLOTTANT:
            valeurs = doc.brut(i)
            if valeurs is not None:
                mauvais = int((~np.isfinite(valeurs)).any(axis=1).sum())
                if mauvais:
                    doc.erreurs.ajouter("non_fini", "/accessors/%d" % i, "%d éléments non finis sur %d"
                                        % (mauvais, len(valeurs)))


def _unitaires(doc: _Document, i: int, ou: str, quoi: str, composantes: int, tangente: bool = False) -> None:
    valeurs = doc.flottant(i)
    if valeurs is None:
        return
    valeurs = valeurs[np.isfinite(valeurs).all(axis=1)]
    if not len(valeurs):
        return
    brut = doc.brut(i)
    pas = 0.0 if brut.dtype.kind == "f" else 0.5 / float(np.iinfo(brut.dtype).max)
    # L'arrondi de chaque composante d'un entier normalisé écarte la norme d'au plus √n demi-pas.
    tolerance = TOLERANCE_UNITAIRE + math.sqrt(composantes) * pas
    norme = np.linalg.norm(valeurs[:, :composantes], axis=1)
    mauvais = np.abs(norme - 1.0) > tolerance
    if tangente:
        mauvais |= np.abs(np.abs(valeurs[:, 3]) - 1.0) > tolerance
    if mauvais.any():
        famille = "quaternion_non_unitaire" if composantes == 4 else "vecteur_non_unitaire"
        doc.erreurs.ajouter(famille, ou, "%d %s sur %d de norme hors de 1 ± %.1e (écart maximal %.3g)"
                            % (int(mauvais.sum()), quoi, len(valeurs), tolerance,
                               float(np.abs(norme - 1.0).max())))


def _verifier_noeuds(doc: _Document) -> dict[int, int]:
    """Références, matrice et TRS, hiérarchie. Rend le parent de chaque nœud (premier parent, cycles retirés)."""
    noeuds = doc.liste("nodes")
    parent: dict[int, int] = {}
    for i, noeud in enumerate(noeuds):
        ou = "/nodes/%d" % i
        if not isinstance(noeud, dict):
            doc.erreurs.ajouter("json", ou, "nœud qui n'est pas un objet")
            continue
        doc.ref(noeud.get("mesh"), "meshes", ou + "/mesh")
        doc.ref(noeud.get("camera"), "cameras", ou + "/camera")
        if doc.ref(noeud.get("skin"), "skins", ou + "/skin") is not None and "mesh" not in noeud:
            doc.erreurs.ajouter("hierarchie", ou + "/skin", "peau sur un nœud sans maillage")
        trs = [cle for cle in ("translation", "rotation", "scale") if cle in noeud]
        if "matrix" in noeud and trs:
            doc.erreurs.ajouter("noeud_matrice_et_trs", ou, "matrice et %s à la fois" % ", ".join(trs))
        for cle, longueur in (("matrix", 16), ("translation", 3), ("rotation", 4), ("scale", 3)):
            if cle not in noeud:
                continue
            v = noeud[cle]
            if not isinstance(v, list) or len(v) != longueur or not all(_nombre(x) for x in v):
                doc.erreurs.ajouter("json", ou + "/" + cle, "%s n'a pas %d nombres" % (cle, longueur))
                noeud.pop(cle)
                continue
            if not np.isfinite(np.asarray(v, dtype=np.float64)).all():
                doc.erreurs.ajouter("non_fini", ou + "/" + cle, "%s non fini" % cle)
                noeud.pop(cle)
                continue
            if cle == "rotation" and abs(float(np.linalg.norm(v)) - 1.0) > TOLERANCE_UNITAIRE:
                doc.erreurs.ajouter("quaternion_non_unitaire", ou + "/rotation", "rotation de norme %.6g"
                                    % float(np.linalg.norm(v)))
        enfants = noeud.get("children", [])
        if not isinstance(enfants, list):
            doc.erreurs.ajouter("json", ou + "/children", "enfants qui ne sont pas un tableau")
            noeud["children"] = []
            continue
        gardes = []
        for k, c in enumerate(enfants):
            c = doc.ref(c, "nodes", ou + "/children/%d" % k)
            if c is None:
                continue
            if c in parent:
                doc.erreurs.ajouter("hierarchie", ou + "/children/%d" % k, "le nœud %d a déjà le parent %d"
                                    % (c, parent[c]))
                continue
            parent[c] = i
            gardes.append(c)
        noeud["_enfants"] = gardes
    # Le parent de chaque nœud est unique : un cycle est une boucle de la chaîne des parents.
    etat = [0] * len(noeuds)             # 0 inconnu, 1 en cours, 2 réglé
    for i in range(len(noeuds)):
        chemin, a = [], i
        while a is not None and etat[a] == 0:
            etat[a] = 1
            chemin.append(a)
            a = parent.get(a)
        if a is not None and etat[a] == 1:
            cycle = chemin[chemin.index(a):]
            plus_petit = min(cycle)
            p = parent[plus_petit]
            doc.erreurs.ajouter("cycle_noeuds", "/nodes/%d/children" % p, "cycle de %d nœuds : %s" % (
                len(cycle), " → ".join(str(x) for x in sorted(cycle))))
            for x in cycle:
                if isinstance(noeuds[x], dict):
                    noeuds[x]["_dans_un_cycle"] = True
            # La boucle est rompue au parent du plus petit nœud : les parcours qui suivent restent finis.
            del parent[plus_petit]
            if isinstance(noeuds[p], dict):
                noeuds[p]["_enfants"] = [c for c in noeuds[p].get("_enfants", []) if c != plus_petit]
        for x in chemin:
            etat[x] = 2
    return parent


def _verifier_scenes(doc: _Document, parent: dict[int, int]) -> int | None:
    scenes = doc.liste("scenes")
    if not scenes:
        if doc.liste("nodes") or doc.liste("meshes"):
            doc.erreurs.ajouter("scene_absente", "/scenes", "%d nœuds et %d maillages, aucune scène"
                                % (len(doc.liste("nodes")), len(doc.liste("meshes"))))
        if "scene" in doc.gltf:
            doc.ref(doc.gltf["scene"], "scenes", "/scene")
        return None
    for s, scene in enumerate(scenes):
        racines = scene.get("nodes", []) if isinstance(scene, dict) else []
        gardees = []
        for k, r in enumerate(racines if isinstance(racines, list) else []):
            r = doc.ref(r, "nodes", "/scenes/%d/nodes/%d" % (s, k))
            if r is None:
                continue
            noeud = doc.objet("nodes", r)
            if r in parent and not noeud.get("_dans_un_cycle"):
                doc.erreurs.ajouter("hierarchie", "/scenes/%d/nodes/%d" % (s, k), "racine %d rangée sous le nœud %d"
                                    % (r, parent[r]))
            gardees.append(r)
        if isinstance(scene, dict):
            scene["_racines"] = gardees
    if "scene" in doc.gltf:
        return doc.ref(doc.gltf["scene"], "scenes", "/scene")
    doc.erreurs.avertir("/scene", "aucune scène par défaut désignée : la première est celle qu'on mesure")
    return 0


def _aligner_sommet(doc: _Document, i: int) -> None:
    """Un attribut de sommet : chaque élément commence sur 4 octets de sa vue (glTF 2.0, § 3.6.2.4).

    Le décalage de l'accesseur, son décalage dans le tampon et le pas effectif (celui de la vue, ou la taille d'un
    élément quand la vue n'en déclare pas) doivent être multiples de 4. Un élément serré de 3 octets (couleur
    VEC3 en octets) viole donc la règle dès le deuxième sommet. Un accesseur déjà en faute sur la taille de sa
    composante n'est pas compté deux fois ; un pas de vue fautif est déjà porté par la vue.
    """
    if i in doc.desalignes or i in doc.alignement_vu or i >= len(doc.taille_element) or not doc.taille_element[i]:
        return
    doc.alignement_vu.add(i)
    acc = doc.objet("accessors", i)
    if not _entier(acc.get("bufferView")) or not 0 <= acc["bufferView"] < len(doc.liste("bufferViews")):
        return
    vue = doc.objet("bufferViews", acc["bufferView"])
    decalage = acc.get("byteOffset", 0)
    debut_vue = vue.get("byteOffset", 0)
    if not _entier(decalage) or not _entier(debut_vue):
        return
    if decalage % ALIGNEMENT_SOMMET or (debut_vue + decalage) % ALIGNEMENT_SOMMET:
        doc.erreurs.ajouter("alignement", "/accessors/%d/byteOffset" % i, "attribut de sommet au décalage %d (%d "
                            "dans le tampon) : multiple de %d exigé" % (decalage, debut_vue + decalage,
                                                                       ALIGNEMENT_SOMMET))
    elif vue.get("byteStride") is None and doc.taille_element[i] % ALIGNEMENT_SOMMET:
        doc.erreurs.ajouter("alignement", "/accessors/%d" % i, "attribut de sommet serré de %d octets par élément "
                            "sans pas de vue : les éléments suivants ne commencent pas sur %d octets"
                            % (doc.taille_element[i], ALIGNEMENT_SOMMET))


def _verifier_maillages(doc: _Document, quantification: bool) -> set[int]:
    """Primitives : types, longueurs, indices, matériaux. Rend les accesseurs dont min et max sont exigés."""
    exiges: set[int] = set()
    for m, maillage in enumerate(doc.liste("meshes")):
        prims = maillage.get("primitives") if isinstance(maillage, dict) else None
        if not isinstance(prims, list) or not prims:
            doc.erreurs.ajouter("json", "/meshes/%d/primitives" % m, "maillage sans primitive")
            continue
        for p, prim in enumerate(prims):
            ou = "/meshes/%d/primitives/%d" % (m, p)
            if not isinstance(prim, dict) or not isinstance(prim.get("attributes"), dict):
                doc.erreurs.ajouter("json", ou + "/attributes", "primitive sans attributs")
                continue
            prim["_attributs"] = {}
            longueurs: dict[str, int] = {}
            for nom, i in prim["attributes"].items():
                emplacement = ou + "/attributes/" + nom
                i = doc.ref(i, "accessors", emplacement)
                if i is None:
                    continue
                prim["_attributs"][nom] = i
                semantique = nom.split("_")[0] if nom.split("_")[-1].isdigit() else nom
                if semantique in ATTRIBUTS_ADMIS:
                    genres, admis = ATTRIBUTS_ADMIS[semantique]
                    if quantification and semantique in QUANTIFIES:
                        admis = admis + QUANTIFIES[semantique]
                    if not _attendu_type(doc, i, emplacement, genres, admis, nom):
                        prim["_attributs"][nom] = None
                if nom == "POSITION":
                    exiges.add(i)
                _aligner_sommet(doc, i)
                compte = doc.objet("accessors", i).get("count")
                if _entier(compte):
                    longueurs[emplacement] = compte
            for t, cible in enumerate(prim.get("targets", []) if isinstance(prim.get("targets"), list) else []):
                for nom, i in (cible.items() if isinstance(cible, dict) else []):
                    emplacement = ou + "/targets/%d/%s" % (t, nom)
                    i = doc.ref(i, "accessors", emplacement)
                    if i is not None:
                        _aligner_sommet(doc, i)
                    if i is not None and _entier(doc.objet("accessors", i).get("count")):
                        longueurs[emplacement] = doc.objet("accessors", i)["count"]
            reference = longueurs.get(ou + "/attributes/POSITION", next(iter(longueurs.values()), None))
            for emplacement, compte in longueurs.items():
                if compte != reference:
                    doc.erreurs.ajouter("longueurs_attributs", emplacement, "%d éléments, %d pour la position"
                                        % (compte, reference))
            prim["_sommets"] = reference
            mode = prim.get("mode", 4)
            if not _parmi(mode, MODES):
                doc.erreurs.ajouter("json", ou + "/mode", "mode de tracé %r inconnu" % mode)
                prim["mode"] = mode = None
            doc.ref(prim.get("material"), "materials", ou + "/material")
            _verifier_indices(doc, prim, ou, reference, mode)
            for nom, i in prim["_attributs"].items():
                if i is None:
                    continue
                if nom == "NORMAL":
                    _unitaires(doc, i, ou + "/attributes/NORMAL", "normales", 3)
                elif nom == "TANGENT":
                    _unitaires(doc, i, ou + "/attributes/TANGENT", "tangentes", 3, tangente=True)
    return exiges


def _verifier_indices(doc: _Document, prim: dict, ou: str, sommets: int | None, mode: int | None) -> None:
    prim["_indices"] = None
    nombre = sommets
    if "indices" in prim:
        i = doc.ref(prim["indices"], "accessors", ou + "/indices")
        if i is None:
            return
        acc = doc.objet("accessors", i)
        if acc.get("type") != "SCALAR" or acc.get("componentType") not in (OCTET_NS, COURT_NS, ENTIER_NS):
            doc.erreurs.ajouter("type_composante", ou + "/indices", "indices en %s %s (entier non signé "
                                "SCALAR exigé)" % (acc.get("type"), _nom_composante(acc.get("componentType"))))
            return
        if acc.get("normalized"):
            doc.erreurs.ajouter("type_composante", ou + "/indices", "indices normalisés")
        prim["_indices"] = i
        valeurs = doc.brut(i)
        nombre = acc.get("count") if _entier(acc.get("count")) else None
        if valeurs is not None and sommets is not None:
            valeurs = valeurs.reshape(-1)
            redemarrage = np.iinfo(valeurs.dtype).max
            hors = int((valeurs.astype(np.int64) >= sommets).sum())
            if hors:
                doc.erreurs.ajouter("indices_hors_sommets", ou + "/indices", "%d indices ≥ %d sommets (maximum %d)"
                                    % (hors, sommets, int(valeurs.max())))
            elif (valeurs == redemarrage).any():
                doc.erreurs.ajouter("indices_hors_sommets", ou + "/indices", "valeur de redémarrage %d interdite"
                                    % redemarrage)
    if nombre is None or mode is None:
        return
    minimum, multiple = {0: (1, 1), 1: (2, 2), 2: (2, 1), 3: (2, 1), 4: (3, 3), 5: (3, 1), 6: (3, 1)}[mode]
    if nombre < minimum or nombre % multiple:
        doc.erreurs.ajouter("mode_de_trace", ou, "%d sommets tracés en %s" % (nombre, MODES[mode]))


def _verifier_materiaux_textures_images(doc: _Document, dossier: Path, externes: list, decoupage: dict) -> None:
    for t, texture in enumerate(doc.liste("textures")):
        ou = "/textures/%d" % t
        if not isinstance(texture, dict):
            continue
        doc.ref(texture.get("source"), "images", ou + "/source")
        doc.ref(texture.get("sampler"), "samplers", ou + "/sampler")
        for nom, extension in (texture.get("extensions") or {}).items():
            if isinstance(extension, dict) and "source" in extension:
                doc.ref(extension["source"], "images", ou + "/extensions/%s/source" % nom)

    def parcourir(objet: Any, ou: str) -> None:
        if isinstance(objet, dict):
            for cle, valeur in objet.items():
                # Les « extras » sont libres : leurs clés ne sont pas des références glTF.
                if cle.startswith("_") or cle == "extras":
                    continue
                if cle.endswith("Texture") and isinstance(valeur, dict):
                    doc.ref(valeur.get("index"), "textures", ou + "/" + cle + "/index", obligatoire=True)
                if _nombre(valeur) and not math.isfinite(float(valeur)):
                    doc.erreurs.ajouter("non_fini", ou + "/" + cle, "valeur non finie")
                elif isinstance(valeur, list) and any(_nombre(x) and not math.isfinite(float(x)) for x in valeur):
                    doc.erreurs.ajouter("non_fini", ou + "/" + cle, "valeur non finie")
                parcourir(valeur, ou + "/" + cle)

    for m, materiau in enumerate(doc.liste("materials")):
        parcourir(materiau, "/materials/%d" % m)

    admis = dict(TYPES_IMAGE)
    for extension, (mime, genre) in TYPES_IMAGE_PAR_EXTENSION.items():
        if extension in doc.utilisees:
            admis[mime] = genre
    for i, image in enumerate(doc.liste("images")):
        ou = "/images/%d" % i
        if not isinstance(image, dict):
            continue
        image["_octets"] = None
        mime = image.get("mimeType")
        if "bufferView" in image:
            v = doc.ref(image["bufferView"], "bufferViews", ou + "/bufferView")
            if mime is None:
                doc.erreurs.ajouter("type_image", ou + "/mimeType", "image rangée dans une vue sans type déclaré")
            if v is not None and doc.objet("bufferViews", v).get("_valide"):
                vue = doc.objet("bufferViews", v)
                debut = vue.get("byteOffset", 0)
                image["_octets"] = bytes(doc.tampons[vue["buffer"]][debut:debut + vue["byteLength"]])
        elif isinstance(image.get("uri"), str):
            image["_octets"] = _donnees_uri(image["uri"], dossier, ou + "/uri", doc.erreurs, externes, decoupage)
            if image["uri"].startswith("data:") and mime is None:
                mime = image["uri"][5:].split(";")[0].split(",")[0] or None
        else:
            doc.erreurs.ajouter("json", ou, "image sans vue ni URI")
        if mime is not None and not _parmi(mime, admis):
            doc.erreurs.ajouter("type_image", ou + "/mimeType", "type %r non admis (%s)" % (mime, ", ".join(admis)))
        octets = image["_octets"]
        if octets is None:
            continue
        genre = _type_par_octets(octets)
        image["_genre"] = genre
        if genre is None:
            doc.erreurs.ajouter("type_image", ou, "octets d'un format d'image non reconnu")
            continue
        if _parmi(mime, admis) and admis[mime] != genre:
            doc.erreurs.ajouter("type_image", ou + "/mimeType", "déclarée %s, les octets sont du %s" % (mime, genre))
        _dimensions_image(doc, image, octets, genre, ou)


def _dimensions_image(doc: _Document, image: dict, octets: bytes, genre: str, ou: str) -> None:
    if genre == "ktx2":
        if len(octets) >= 28:
            image["_dimensions"] = struct.unpack_from("<II", octets, 20)
        return
    if genre == "dds":
        if len(octets) >= 20:
            hauteur, largeur = struct.unpack_from("<II", octets, 12)
            image["_dimensions"] = (largeur, hauteur)
        return
    # La garde de PIL contre les bombes de décompression est un réglage du processus entier : on ne la lève pas.
    # Une texture de film dépasse cette garde sans être une bombe ; ses dimensions sont alors lues dans l'en-tête.
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(octets)) as im:
            image["_dimensions"] = im.size
            # Contrôle des blocs (sommes de contrôle PNG) sans décoder les pixels : une image tronquée est vue ici.
            im.verify()
    except Image.DecompressionBombError:
        dimensions = _dimensions_entete(octets, genre)
        if dimensions is None:
            doc.erreurs.ajouter("type_image", ou, "image au-delà de la garde de PIL, en-tête illisible")
            image.pop("_dimensions", None)
            return
        image["_dimensions"] = dimensions
        doc.limites.append("image %s de %d × %d : au-delà de la garde de décompression de PIL, dimensions lues "
                           "dans l'en-tête, intégrité des blocs non vérifiée" % (ou, dimensions[0], dimensions[1]))
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, struct.error) as erreur:
        doc.erreurs.ajouter("type_image", ou, "image illisible : %s" % erreur)
        image.pop("_dimensions", None)


def _dimensions_entete(octets: bytes, genre: str) -> tuple[int, int] | None:
    """Largeur et hauteur lues dans l'en-tête, sans décodeur : PNG (IHDR), JPEG (marqueur SOF), WebP."""
    try:
        if genre == "png" and octets[12:16] == b"IHDR":
            return struct.unpack(">II", octets[16:24])
        if genre == "jpeg":
            position = 2
            while position + 9 <= len(octets):
                if octets[position] != 0xFF:
                    return None
                marqueur = octets[position + 1]
                if marqueur in (0xD8, 0x01) or 0xD0 <= marqueur <= 0xD7:
                    position += 2
                    continue
                longueur = struct.unpack(">H", octets[position + 2:position + 4])[0]
                # SOF0 à SOF15, hors DHT (C4), JPG (C8) et DAC (CC) qui partagent la plage.
                if 0xC0 <= marqueur <= 0xCF and marqueur not in (0xC4, 0xC8, 0xCC):
                    hauteur, largeur = struct.unpack(">HH", octets[position + 5:position + 9])
                    return largeur, hauteur
                position += 2 + longueur
            return None
        if genre == "webp":
            bloc = octets[12:16]
            if bloc == b"VP8X":
                largeur = 1 + int.from_bytes(octets[24:27], "little")
                hauteur = 1 + int.from_bytes(octets[27:30], "little")
                return largeur, hauteur
            if bloc == b"VP8L":
                b = int.from_bytes(octets[21:25], "little")
                return 1 + (b & 0x3FFF), 1 + ((b >> 14) & 0x3FFF)
            if bloc == b"VP8 ":
                largeur, hauteur = struct.unpack("<HH", octets[26:30])
                return largeur & 0x3FFF, hauteur & 0x3FFF
    except struct.error:
        return None
    return None


def _verifier_peaux(doc: _Document) -> None:
    for s, peau in enumerate(doc.liste("skins")):
        ou = "/skins/%d" % s
        if not isinstance(peau, dict):
            continue
        articulations = peau.get("joints")
        if not isinstance(articulations, list) or not articulations:
            doc.erreurs.ajouter("json", ou + "/joints", "peau sans articulation")
            peau["_articulations"] = []
            continue
        peau["_articulations"] = [doc.ref(j, "nodes", ou + "/joints/%d" % k) for k, j in enumerate(articulations)]
        doc.ref(peau.get("skeleton"), "nodes", ou + "/skeleton")
        i = doc.ref(peau.get("inverseBindMatrices"), "accessors", ou + "/inverseBindMatrices")
        peau["_ibm"] = None
        if i is None:
            continue
        acc = doc.objet("accessors", i)
        if acc.get("type") != "MAT4" or acc.get("componentType") != FLOTTANT:
            doc.erreurs.ajouter("peau_matrices_liaison", ou + "/inverseBindMatrices", "matrices de liaison en %s %s "
                                "(MAT4 FLOAT exigé)" % (acc.get("type"), _nom_composante(acc.get("componentType"))))
        elif acc.get("count") != len(articulations):
            doc.erreurs.ajouter("peau_matrices_liaison", ou + "/inverseBindMatrices", "%s matrices pour %d "
                                "articulations" % (acc.get("count"), len(articulations)))
        else:
            peau["_ibm"] = i


def _jeux(prim: dict, prefixe: str) -> list[tuple[int, str, int | None]]:
    jeux = []
    for nom, i in prim.get("_attributs", {}).items():
        if nom.startswith(prefixe + "_") and nom[len(prefixe) + 1:].isdigit():
            jeux.append((int(nom[len(prefixe) + 1:]), nom, i))
    return sorted(jeux)


def _verifier_influences(doc: _Document) -> None:
    """Pour chaque primitive dessinée par un nœud skinné : jeux complets, articulations dans la peau, poids à 1."""
    vus: set[tuple[int, int, int]] = set()
    for n, noeud in enumerate(doc.liste("nodes")):
        if not isinstance(noeud, dict) or not _entier(noeud.get("skin")) or not _entier(noeud.get("mesh")):
            continue
        s, m = noeud["skin"], noeud["mesh"]
        if not 0 <= s < len(doc.liste("skins")) or not 0 <= m < len(doc.liste("meshes")):
            continue
        nombre = len(doc.objet("skins", s).get("_articulations", []))
        for p, prim in enumerate(doc.objet("meshes", m).get("primitives", [])):
            if not isinstance(prim, dict) or (s, m, p) in vus or "_attributs" not in prim:
                continue
            vus.add((s, m, p))
            ou = "/meshes/%d/primitives/%d" % (m, p)
            joints, poids = _jeux(prim, "JOINTS"), _jeux(prim, "WEIGHTS")
            if not joints or joints[0][0] != 0 or not poids or poids[0][0] != 0:
                doc.erreurs.ajouter("peau_attributs", ou + "/attributes", "nœud %d skinné, JOINTS_0 ou WEIGHTS_0 "
                                    "absent" % n)
                continue
            if [j[0] for j in joints] != [w[0] for w in poids]:
                doc.erreurs.ajouter("peau_attributs", ou + "/attributes", "jeux JOINTS et WEIGHTS dépareillés")
                continue
            for _, nom, i in joints:
                valeurs = doc.brut(i)
                if valeurs is not None and nombre and int(valeurs.max()) >= nombre:
                    doc.erreurs.ajouter("peau_articulation_hors", ou + "/attributes/" + nom, "%d indices ≥ %d "
                                        "articulations de la peau %d (maximum %d)" % (
                                            int((valeurs >= nombre).sum()), nombre, s, int(valeurs.max())))
            tableaux = [doc.flottant(i) for _, _, i in poids]
            if any(t is None for t in tableaux):
                continue
            w = np.concatenate(tableaux, axis=1)
            somme = w.sum(axis=1)
            pas = []
            for _, _, i in poids:
                brut = doc.brut(i)
                pas.append(EPSILON_SIMPLE if brut.dtype.kind == "f" else 0.5 / float(np.iinfo(brut.dtype).max))
            # Chaque poids arrondi à son demi-pas (ou à un epsilon flottant) : la somme s'en écarte d'autant au plus.
            tolerance = 4 * float(sum(pas)) + 1e-12
            finis = np.isfinite(somme)
            mauvais = finis & ((np.abs(somme - 1.0) > tolerance) | (w < 0).any(axis=1))
            if mauvais.any():
                doc.erreurs.ajouter("peau_poids_somme", ou + "/attributes/" + poids[0][1],
                                    "%d sommets sur %d : somme des poids hors de 1 ± %.2g ou poids négatif "
                                    "(somme de %.6g à %.6g)" % (int(mauvais.sum()), len(somme), tolerance,
                                                                float(somme[finis].min()), float(somme[finis].max())))


def _verifier_animations(doc: _Document, exiges: set[int]) -> None:
    for a, animation in enumerate(doc.liste("animations")):
        ou = "/animations/%d" % a
        if not isinstance(animation, dict):
            continue
        echantillons = animation.get("samplers") if isinstance(animation.get("samplers"), list) else []
        canaux = animation.get("channels") if isinstance(animation.get("channels"), list) else []
        chemins_vus: set[tuple[int, str]] = set()
        chemin_echantillon: dict[int, tuple[str, int | None]] = {}
        for c, canal in enumerate(canaux):
            oc = ou + "/channels/%d" % c
            if not isinstance(canal, dict):
                continue
            e = canal.get("sampler")
            if not _entier(e) or not 0 <= e < len(echantillons):
                doc.erreurs.ajouter("reference_inexistante", oc + "/sampler", "échantillonneur %r absent" % e)
                e = None
            cible = canal.get("target") if isinstance(canal.get("target"), dict) else {}
            chemin = cible.get("path")
            n = doc.ref(cible.get("node"), "nodes", oc + "/target/node")
            if not _parmi(chemin, CHEMINS_ANIMATION) and chemin != "pointer":
                doc.erreurs.ajouter("json", oc + "/target/path", "chemin %r inconnu" % chemin)
                continue
            if n is not None:
                if "matrix" in doc.objet("nodes", n) and chemin != "weights":
                    doc.erreurs.ajouter("animation_cible", oc + "/target/node", "nœud %d porteur d'une matrice" % n)
                if (n, chemin) in chemins_vus:
                    doc.erreurs.ajouter("animation_cible", oc + "/target", "seconde animation de %s du nœud %d"
                                        % (chemin, n))
                chemins_vus.add((n, chemin))
            if e is not None:
                cibles = None
                if n is not None and chemin == "weights":
                    m = doc.objet("nodes", n).get("mesh")
                    if _entier(m) and 0 <= m < len(doc.liste("meshes")):
                        prims = doc.objet("meshes", m).get("primitives") or [{}]
                        cibles = len(prims[0].get("targets", [])) if isinstance(prims[0], dict) else None
                chemin_echantillon[e] = (chemin, cibles)
        for e, echantillon in enumerate(echantillons):
            oe = ou + "/samplers/%d" % e
            if not isinstance(echantillon, dict):
                continue
            entree = doc.ref(echantillon.get("input"), "accessors", oe + "/input", obligatoire=True)
            sortie = doc.ref(echantillon.get("output"), "accessors", oe + "/output", obligatoire=True)
            interpolation = echantillon.get("interpolation", "LINEAR")
            if interpolation not in INTERPOLATIONS:
                doc.erreurs.ajouter("json", oe + "/interpolation", "interpolation %r inconnue" % interpolation)
                continue
            temps = None
            if entree is not None and _attendu_type(doc, entree, oe + "/input", ("SCALAR",), ((FLOTTANT, False),),
                                                    "temps"):
                exiges.add(entree)
                temps = doc.flottant(entree)
                if temps is not None:
                    t = temps.reshape(-1)
                    t = t[np.isfinite(t)]
                    if len(t) and t[0] < 0:
                        doc.erreurs.ajouter("animation_temps", oe + "/input", "premier temps %.6g : les temps "
                                            "d'animation commencent à 0 ou après" % t[0])
                    if len(t) > 1 and not (np.diff(t) > 0).all():
                        rang = int(np.flatnonzero(np.diff(t) <= 0)[0])
                        doc.erreurs.ajouter("animation_temps", oe + "/input", "temps non strictement croissants "
                                            "(clé %d : %.6g puis %.6g)" % (rang, t[rang], t[rang + 1]))
            if sortie is None or e not in chemin_echantillon:
                continue
            chemin, cibles = chemin_echantillon[e]
            if chemin == "pointer":
                continue
            acc = doc.objet("accessors", sortie)
            genre = {1: "SCALAR", 3: "VEC3", 4: "VEC4"}[CHEMINS_ANIMATION[chemin]]
            admis = ((FLOTTANT, False),) if chemin in ("translation", "scale") else (
                (FLOTTANT, False), (OCTET, True), (OCTET_NS, True), (COURT, True), (COURT_NS, True))
            if not _attendu_type(doc, sortie, oe + "/output", (genre,), admis, "valeurs de %s" % chemin):
                continue
            if temps is not None and not (chemin == "weights" and cibles is None):
                facteur = (3 if interpolation == "CUBICSPLINE" else 1) * (cibles or 1 if chemin == "weights" else 1)
                if acc.get("count") != len(temps) * facteur:
                    doc.erreurs.ajouter("animation_longueurs", oe + "/output", "%s valeurs pour %d temps (%d "
                                        "attendues)" % (acc.get("count"), len(temps), len(temps) * facteur))
                    continue
            if chemin == "rotation":
                valeurs = doc.flottant(sortie)
                if valeurs is None:
                    continue
                if interpolation == "CUBICSPLINE":
                    # Chaque clé range tangente d'entrée, valeur, tangente de sortie : seule la valeur est unitaire.
                    valeurs = valeurs[1::3]
                valeurs = valeurs[np.isfinite(valeurs).all(axis=1)]
                brut = doc.brut(sortie)
                pas = 0.0 if brut.dtype.kind == "f" else 0.5 / float(np.iinfo(brut.dtype).max)
                tolerance = TOLERANCE_UNITAIRE + 2.0 * pas
                norme = np.linalg.norm(valeurs, axis=1)
                mauvais = np.abs(norme - 1.0) > tolerance
                if mauvais.any():
                    doc.erreurs.ajouter("quaternion_non_unitaire", oe + "/output", "%d quaternions sur %d de norme "
                                        "hors de 1 ± %.1e (de %.6g à %.6g)" % (int(mauvais.sum()), len(valeurs),
                                                                               tolerance, norme.min(), norme.max()))


def _verifier_tampons(doc: _Document, binaire: memoryview | None, dossier: Path, externes: list,
                      decoupage: dict) -> None:
    tampons = doc.liste("buffers")
    doc.tampons = [None] * len(tampons)
    for b, tampon in enumerate(tampons):
        ou = "/buffers/%d" % b
        if not isinstance(tampon, dict):
            doc.erreurs.ajouter("json", ou, "tampon qui n'est pas un objet")
            continue
        declare = tampon.get("byteLength")
        if not _entier(declare) or declare < 1:
            doc.erreurs.ajouter("json", ou + "/byteLength", "longueur %r invalide" % declare)
            continue
        extensions = tampon.get("extensions") if isinstance(tampon.get("extensions"), dict) else {}
        repli = any(isinstance(extensions.get(nom), dict) and extensions[nom].get("fallback") is True
                    for nom in EXTENSIONS_MESHOPT)
        if repli:
            tampon["_repli"] = True
        if "uri" in tampon and isinstance(tampon["uri"], str):
            donnees = _donnees_uri(tampon["uri"], dossier, ou + "/uri", doc.erreurs, externes, decoupage)
        elif b == 0 and binaire is not None:
            donnees = binaire
        elif repli:
            # Tampon de repli de meshopt : il réserve la place des données décodées et n'en porte aucune.
            continue
        else:
            doc.erreurs.ajouter("reference_inexistante", ou, "tampon sans URI ni bloc binaire GLB")
            continue
        if donnees is None:
            continue
        if declare > len(donnees):
            doc.erreurs.ajouter("debordement", ou + "/byteLength", "%d octets déclarés, %d présents"
                                % (declare, len(donnees)))
            continue
        if b == 0 and binaire is not None and "uri" not in tampon and len(donnees) - declare > 3:
            doc.erreurs.ajouter("conteneur", ou + "/byteLength", "bloc binaire de %d octets pour %d déclarés "
                                "(au plus 3 de bourrage)" % (len(donnees), declare))
        doc.tampons[b] = donnees


# --------------------------------------------------------------------------- scène affichée

def _trs(noeud: dict) -> np.ndarray:
    if "matrix" in noeud:
        return np.asarray(noeud["matrix"], dtype=np.float64).reshape(4, 4).T
    m = np.eye(4)
    x, y, z, w = noeud.get("rotation", [0, 0, 0, 1])
    norme = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / norme, y / norme, z / norme, w / norme
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    m[:3, :3] = r * np.asarray(noeud.get("scale", [1, 1, 1]), dtype=np.float64)
    m[:3, 3] = noeud.get("translation", [0, 0, 0])
    return m


def _matrices_monde(doc: _Document, parent: dict[int, int]) -> list[np.ndarray]:
    noeuds = doc.liste("nodes")
    sortie: list[np.ndarray | None] = [None] * len(noeuds)
    for i in range(len(noeuds)):
        chaine, a = [], i
        while a is not None and sortie[a] is None:
            chaine.append(a)
            a = parent.get(a)
        m = sortie[a] if a is not None else np.eye(4)
        for b in reversed(chaine):
            noeud = noeuds[b] if isinstance(noeuds[b], dict) else {}
            m = m @ _trs(noeud)
            sortie[b] = m
    return sortie


def _dessines(doc: _Document, scene: int | None) -> list[int]:
    """Nœuds de la scène affichée, chacun une fois (la hiérarchie a été rendue acyclique)."""
    if scene is None:
        return []
    racines = doc.objet("scenes", scene).get("_racines", [])
    vus, pile, ordre = set(), list(racines), []
    while pile:
        i = pile.pop()
        if i in vus:
            continue
        vus.add(i)
        ordre.append(i)
        pile.extend(doc.objet("nodes", i).get("_enfants", []))
    return sorted(ordre)


def _instances(doc: _Document, noeud: dict) -> list[np.ndarray] | None:
    """Repères locaux des instances EXT_mesh_gpu_instancing, ou None pour un nœud dessiné une fois."""
    extension = (noeud.get("extensions") or {}).get("EXT_mesh_gpu_instancing")
    if not isinstance(extension, dict):
        return None
    attributs = extension.get("attributes") or {}
    valeurs = {nom: doc.flottant(i) if _entier(i) and i < len(doc.lisible) else None for nom, i in attributs.items()}
    nombre = max((len(v) for v in valeurs.values() if v is not None), default=0)
    sortie = []
    for k in range(nombre):
        trs = {}
        for nom, cle in (("TRANSLATION", "translation"), ("ROTATION", "rotation"), ("SCALE", "scale")):
            if valeurs.get(nom) is not None and k < len(valeurs[nom]):
                trs[cle] = [float(x) for x in valeurs[nom][k]]
        sortie.append(_trs(trs))
    return sortie


def _triangles(prim: dict, indices: np.ndarray, mode: int) -> np.ndarray:
    if mode == 4:
        return indices[: len(indices) - len(indices) % 3].reshape(-1, 3)
    if mode in (5, 6) and len(indices) >= 3:
        k = np.arange(len(indices) - 2)
        if mode == 5:
            # Une bande alterne l'enroulement : un triangle sur deux échange ses deux premiers sommets.
            pair = k % 2 == 0
            a = np.where(pair, indices[k], indices[k + 1])
            b = np.where(pair, indices[k + 1], indices[k])
            return np.column_stack([a, b, indices[k + 2]])
        return np.column_stack([np.full(len(k), indices[0]), indices[k + 1], indices[k + 2]])
    return np.zeros((0, 3), np.int64)


def _cofacteurs(m: np.ndarray) -> np.ndarray:
    """Matrice qui transforme un produit vectoriel d'arêtes : (M a) × (M b) = cof(M) (a × b)."""
    return np.stack([np.cross(m[:, 1], m[:, 2]), np.cross(m[:, 2], m[:, 0]), np.cross(m[:, 0], m[:, 1])], axis=1)


def _poser_peau(doc: _Document, prim: dict, peau: dict, monde: list[np.ndarray], positions: np.ndarray,
                limites: list[str]) -> np.ndarray | None:
    """Positions affichées par un viewer : Σ wᵢ · Gᵢ · IBMᵢ · v (la transformation du nœud porteur est ignorée)."""
    articulations = peau.get("_articulations", [])
    if not articulations or any(j is None for j in articulations):
        return None
    ibm = doc.flottant(peau.get("_ibm")) if peau.get("_ibm") is not None else None
    liaison = ibm.reshape(-1, 4, 4).transpose(0, 2, 1) if ibm is not None else np.tile(np.eye(4), (len(articulations), 1, 1))
    matrices = np.stack([monde[j] for j in articulations]) @ liaison
    sortie = np.zeros_like(positions)
    homogene = np.column_stack([positions, np.ones(len(positions))])
    for (_, _, ij), (_, _, iw) in zip(_jeux(prim, "JOINTS"), _jeux(prim, "WEIGHTS")):
        j, w = doc.brut(ij), doc.flottant(iw)
        if j is None or w is None or len(j) != len(positions) or len(w) != len(positions):
            return None
        j = np.clip(j.astype(np.int64), 0, len(articulations) - 1)
        for c in range(4):
            utiles = w[:, c] != 0
            if not utiles.any():
                continue
            m = matrices[j[utiles, c]]
            sortie[utiles] += w[utiles, c, None] * np.einsum("nij,nj->ni", m[:, :3, :], homogene[utiles])
    return sortie


def _geometrie(doc: _Document, scene: int | None, parent: dict[int, int], limites: list[str]) -> dict[str, Any]:
    """Primitives dessinées : comptes par instance, aire monde, étendue, attributs, influences."""
    monde = _matrices_monde(doc, parent)
    noeuds = doc.liste("nodes")
    attributs_aire: dict[str, float] = {}
    aire_totale = 0.0
    bas, haut = np.full(3, np.inf), np.full(3, -np.inf)
    comptes = {"appels_de_dessin": 0, "instances_de_maillage": 0, "sommets_dessines": 0, "triangles_dessines": 0,
               "points_dessines": 0, "segments_dessines": 0, "primitives_illisibles": 0}
    influences = {"masse": np.zeros(0), "nombre": np.zeros(0, np.int64), "maximum": 0, "jeux": 0}
    par_maillage: dict[int, int] = {}
    enveloppes: dict[tuple[int, int], np.ndarray] = {}
    non_lues = {"appels": 0, "sommets_declares": 0, "triangles_declares": 0, "motifs": {}}
    for n in _dessines(doc, scene):
        noeud = noeuds[n] if isinstance(noeuds[n], dict) else {}
        m = noeud.get("mesh")
        if not _entier(m) or not 0 <= m < len(doc.liste("meshes")):
            continue
        instances = _instances(doc, noeud)
        reperes = [monde[n]] if instances is None else [monde[n] @ t for t in instances]
        par_maillage[m] = par_maillage.get(m, 0) + len(reperes)
        comptes["instances_de_maillage"] += len(reperes)
        peau = doc.objet("skins", noeud["skin"]) if _entier(noeud.get("skin")) and noeud["skin"] < len(
            doc.liste("skins")) else None
        poids_morph = noeud.get("weights", doc.objet("meshes", m).get("weights"))
        for p, prim in enumerate(doc.objet("meshes", m).get("primitives", [])):
            if not isinstance(prim, dict) or "_attributs" not in prim:
                continue
            comptes["appels_de_dessin"] += len(reperes)
            mode = prim.get("mode", 4)
            ip = prim["_attributs"].get("POSITION")
            positions = doc.flottant(ip)
            motif = doc.non_lus.get(ip) or doc.non_lus.get(prim.get("_indices"))
            if motif is not None:
                _compter_non_lue(doc, prim, ip, mode, len(reperes), motif, non_lues)
                continue
            if positions is None or mode is None:
                comptes["primitives_illisibles"] += 1
                continue
            if prim.get("_indices") is not None:
                indices = doc.brut(prim["_indices"])
                if indices is None:
                    comptes["primitives_illisibles"] += 1
                    continue
                indices = indices.reshape(-1).astype(np.int64)
            elif "indices" in prim:
                comptes["primitives_illisibles"] += 1
                continue
            else:
                indices = np.arange(len(positions), dtype=np.int64)
            indices = indices[indices < len(positions)]
            faces = _triangles(prim, indices, mode)
            # Un sommet n'est dessiné que s'il est atteint par un triangle (ou un point, un segment) tracé.
            utiles = np.unique(faces) if mode in (4, 5, 6) else np.unique(indices)
            comptes["sommets_dessines"] += len(utiles) * len(reperes)
            comptes["triangles_dessines"] += len(faces) * len(reperes)
            if mode == 0:
                comptes["points_dessines"] += len(indices) * len(reperes)
            elif mode in (1, 2, 3):
                comptes["segments_dessines"] += (len(indices) // 2 if mode == 1 else len(indices) - (mode == 3)) \
                    * len(reperes)
            positions = _morphing(doc, prim, positions, poids_morph)
            skinnee = peau is not None and _jeux(prim, "JOINTS")
            if skinnee:
                posees = _poser_peau(doc, prim, peau, monde, positions, limites)
                if posees is None:
                    limites.append("primitive %d du maillage %d : peau non posée, transformation du nœud appliquée"
                                   % (p, m))
                    skinnee = False
                else:
                    positions = posees
            finis = np.isfinite(positions).all(axis=1)
            if not finis.all():
                limites.append("primitive %d du maillage %d : %d sommets non finis écartés de l'étendue et de l'aire"
                               % (p, m, int((~finis).sum())))
            faces = faces[finis[faces].all(axis=1)] if len(faces) else faces
            utiles = utiles[finis[utiles]]
            if len(faces):
                t = positions[faces]
                croix = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
            else:
                croix = np.zeros((0, 3))
            aire_prim = 0.0
            for repere in ([np.eye(4)] if skinnee else reperes):
                aire_prim += 0.5 * float(np.linalg.norm(croix @ _cofacteurs(repere[:3, :3]).T, axis=1).sum())
            if len(utiles):
                # Les poids de morphing propres au nœud changent les positions : l'enveloppe en dépend.
                cle = (ip, prim.get("_indices"), mode, n if prim.get("targets") else -1)
                if skinnee:
                    choisis = positions[utiles]
                    bas, haut = np.minimum(bas, choisis.min(0)), np.maximum(haut, choisis.max(0))
                else:
                    if cle not in enveloppes:
                        enveloppes[cle] = _enveloppe(positions[utiles])
                    coins = enveloppes[cle]
                    for repere in reperes:
                        monde_coins = coins @ repere[:3, :3].T + repere[:3, 3]
                        bas, haut = np.minimum(bas, monde_coins.min(0)), np.maximum(haut, monde_coins.max(0))
            aire_totale += aire_prim
            for nom in prim["_attributs"]:
                attributs_aire[nom] = attributs_aire.get(nom, 0.0) + aire_prim
            if skinnee:
                _influences(doc, prim, faces, croix, len(positions), influences)
    return {"comptes": comptes, "aire": aire_totale, "attributs_aire": attributs_aire, "bas": bas, "haut": haut,
            "influences": influences, "par_maillage": par_maillage, "non_lues": non_lues,
            "complete": not non_lues["appels"] and not comptes["primitives_illisibles"]}


def _compter_non_lue(doc: _Document, prim: dict, ip: int | None, mode: Any, reperes: int, motif: str,
                     non_lues: dict[str, Any]) -> None:
    """Primitive valide dont les données ne sont pas lues : ses comptes DÉCLARÉS dans le JSON, rien de mesuré.

    Les accesseurs d'une primitive compressée déclarent leur nombre d'éléments (le décodeur doit le restituer) ;
    ces nombres sont des faits du JSON, rangés à part pour ne pas se mêler aux sommets et triangles lus.
    """
    non_lues["appels"] += reperes
    non_lues["motifs"][motif] = non_lues["motifs"].get(motif, 0) + reperes
    sommets = doc.objet("accessors", ip).get("count") if ip is not None else None
    nombre = doc.objet("accessors", prim["_indices"]).get("count") if prim.get("_indices") is not None else sommets
    if _entier(sommets):
        non_lues["sommets_declares"] += sommets * reperes
    if _entier(nombre) and mode in (4, 5, 6):
        non_lues["triangles_declares"] += (nombre // 3 if mode == 4 else max(nombre - 2, 0)) * reperes


def _enveloppe(points: np.ndarray) -> np.ndarray:
    """Sommets de l'enveloppe convexe : l'étendue d'une image affine d'un nuage est celle de son enveloppe."""
    if len(points) <= 64:
        return points
    from scipy.spatial import ConvexHull, QhullError
    try:
        return points[ConvexHull(points).vertices]
    except (QhullError, ValueError):
        # Nuage plat ou dégénéré : l'enveloppe en 3D n'existe pas, tous les points sont gardés (étendue exacte).
        return points


def _morphing(doc: _Document, prim: dict, positions: np.ndarray, poids: Any) -> np.ndarray:
    cibles = prim.get("targets") if isinstance(prim.get("targets"), list) else []
    if not cibles or not isinstance(poids, list):
        return positions
    sortie = positions
    for cible, w in zip(cibles, poids):
        if not _nombre(w) or w == 0 or not isinstance(cible, dict) or not _entier(cible.get("POSITION")):
            continue
        delta = doc.flottant(cible["POSITION"]) if cible["POSITION"] < len(doc.lisible) else None
        if delta is not None and delta.shape == positions.shape:
            sortie = sortie + float(w) * delta
    return sortie


def _influences(doc: _Document, prim: dict, faces: np.ndarray, croix: np.ndarray, n: int,
                influences: dict[str, Any]) -> None:
    """Influences non nulles par sommet, pondérées par l'aire de surface que porte chaque sommet (⅓ des faces)."""
    poids = [doc.flottant(i) for _, _, i in _jeux(prim, "WEIGHTS")]
    if not poids or any(w is None or len(w) != n for w in poids):
        return
    nombre = (np.concatenate(poids, axis=1) > 0).sum(axis=1)
    masse = np.zeros(n)
    if len(faces):
        aire = 0.5 * np.linalg.norm(croix, axis=1) / 3.0
        for c in range(3):
            masse += np.bincount(faces[:, c], weights=aire, minlength=n)
    influences["masse"] = np.concatenate([influences["masse"], masse])
    influences["nombre"] = np.concatenate([influences["nombre"], nombre])
    influences["maximum"] = max(influences["maximum"], int(nombre.max()) if n else 0)
    influences["jeux"] = max(influences["jeux"], len(poids))


# --------------------------------------------------------------------------- usage et poids mort

def _usages(doc: _Document) -> dict[str, set[int]]:
    """Objets atteints depuis les scènes, les animations et les extensions qui les désignent."""
    u = {cle: set() for cle in ("nodes", "meshes", "skins", "cameras", "accessors", "bufferViews", "materials",
                                "textures", "images", "samplers", "buffers")}
    pile = []
    for scene in doc.liste("scenes"):
        if isinstance(scene, dict):
            pile.extend(scene.get("_racines", []))
    while pile:
        i = pile.pop()
        if i in u["nodes"]:
            continue
        u["nodes"].add(i)
        noeud = doc.objet("nodes", i)
        pile.extend(noeud.get("_enfants", []))
        lod = (noeud.get("extensions") or {}).get("MSFT_lod")
        if isinstance(lod, dict):
            pile.extend(x for x in lod.get("ids", []) if _entier(x) and 0 <= x < len(doc.liste("nodes")))
        for cle, espace in (("mesh", "meshes"), ("skin", "skins"), ("camera", "cameras")):
            if _entier(noeud.get(cle)) and 0 <= noeud[cle] < len(doc.liste(espace)):
                u[espace].add(noeud[cle])
        instancage = (noeud.get("extensions") or {}).get("EXT_mesh_gpu_instancing")
        if isinstance(instancage, dict):
            u["accessors"].update(x for x in (instancage.get("attributes") or {}).values() if _entier(x))
    for s in list(u["skins"]):
        peau = doc.objet("skins", s)
        if _entier(peau.get("inverseBindMatrices")):
            u["accessors"].add(peau["inverseBindMatrices"])
        u["nodes"].update(j for j in peau.get("_articulations", []) if j is not None)

    def references(objet: Any, espace_cle: dict[str, str]) -> None:
        if isinstance(objet, dict):
            for cle, valeur in objet.items():
                if cle in espace_cle and _entier(valeur):
                    u[espace_cle[cle]].add(valeur)
                elif cle.endswith("Texture") and isinstance(valeur, dict) and _entier(valeur.get("index")):
                    u["textures"].add(valeur["index"])
                references(valeur, espace_cle)
        elif isinstance(objet, list):
            for valeur in objet:
                references(valeur, espace_cle)

    for m in u["meshes"]:
        for prim in doc.objet("meshes", m).get("primitives", []):
            if not isinstance(prim, dict):
                continue
            u["accessors"].update(x for x in (prim.get("attributes") or {}).values() if _entier(x))
            if _entier(prim.get("indices")):
                u["accessors"].add(prim["indices"])
            for cible in prim.get("targets", []) if isinstance(prim.get("targets"), list) else []:
                if isinstance(cible, dict):
                    u["accessors"].update(x for x in cible.values() if _entier(x))
            if _entier(prim.get("material")):
                u["materials"].add(prim["material"])
            references(prim.get("extensions"), {"material": "materials", "bufferView": "bufferViews"})
    for animation in doc.liste("animations"):
        for e in (animation.get("samplers") or []) if isinstance(animation, dict) else []:
            if isinstance(e, dict):
                u["accessors"].update(x for x in (e.get("input"), e.get("output")) if _entier(x))
    for m in list(u["materials"]):
        if m < len(doc.liste("materials")):
            references(doc.liste("materials")[m], {})
    for t in list(u["textures"]):
        if t < len(doc.liste("textures")):
            texture = doc.objet("textures", t)
            if _entier(texture.get("source")):
                u["images"].add(texture["source"])
            if _entier(texture.get("sampler")):
                u["samplers"].add(texture["sampler"])
            references(texture.get("extensions"), {"source": "images"})
    nombre = {cle: len(doc.liste(cle)) for cle in u}
    for cle in u:
        u[cle] = {i for i in u[cle] if 0 <= i < nombre[cle]}
    for a in u["accessors"]:
        acc = doc.objet("accessors", a)
        if _entier(acc.get("bufferView")):
            u["bufferViews"].add(acc["bufferView"])
        creux = acc.get("sparse") if isinstance(acc.get("sparse"), dict) else {}
        for partie in ("indices", "values"):
            if isinstance(creux.get(partie), dict) and _entier(creux[partie].get("bufferView")):
                u["bufferViews"].add(creux[partie]["bufferView"])
    for i in u["images"]:
        if _entier(doc.objet("images", i).get("bufferView")):
            u["bufferViews"].add(doc.objet("images", i)["bufferView"])
    u["bufferViews"] = {v for v in u["bufferViews"] if 0 <= v < len(doc.liste("bufferViews"))}
    for v in u["bufferViews"]:
        vue = doc.objet("bufferViews", v)
        if _entier(vue.get("buffer")):
            u["buffers"].add(vue["buffer"])
        if vue.get("_meshopt"):
            compresse = (vue.get("extensions") or {}).get(vue["_meshopt"]) or {}
            if _entier(compresse.get("buffer")):
                u["buffers"].add(compresse["buffer"])
    u["buffers"] = {b for b in u["buffers"] if 0 <= b < len(doc.liste("buffers"))}
    return u


def _sommets_inutiles(doc: _Document, usages: dict[str, set[int]]) -> dict[str, Any]:
    """Par jeu d'accesseurs (une primitive) : sommets identiques, sommets de même position, sommets non indexés."""
    total = identiques = meme_position = non_indexes = 0
    vus: set[tuple] = set()
    illisibles = 0
    for m in sorted(usages["meshes"]):
        for prim in doc.objet("meshes", m).get("primitives", []):
            if not isinstance(prim, dict) or "_attributs" not in prim:
                continue
            attributs = dict(prim["_attributs"])
            cibles = prim.get("targets") if isinstance(prim.get("targets"), list) else []
            for t, cible in enumerate(cibles):
                for nom, i in (cible.items() if isinstance(cible, dict) else []):
                    attributs["cible_%d_%s" % (t, nom)] = i if _entier(i) and i < len(doc.lisible) else None
            cle = (tuple(sorted(attributs.items(), key=lambda x: x[0])), prim.get("_indices"))
            if cle in vus:
                continue
            vus.add(cle)
            colonnes = [doc.brut(i) for i in attributs.values()]
            if not colonnes or any(c is None for c in colonnes) or len({len(c) for c in colonnes}) != 1:
                illisibles += 1
                continue
            n = len(colonnes[0])
            if prim.get("_indices") is not None:
                indices = doc.brut(prim["_indices"])
                if indices is None:
                    illisibles += 1
                    continue
                indices = indices.reshape(-1).astype(np.int64)
                references_ = np.unique(indices[indices < n])
            else:
                references_ = np.arange(n)
            total += n
            non_indexes += n - len(references_)
            octets = np.concatenate([np.ascontiguousarray(c[references_]).view(np.uint8).reshape(len(references_), -1)
                                     for c in colonnes], axis=1)
            lignes = np.ascontiguousarray(octets).view(np.dtype((np.void, octets.shape[1]))).reshape(-1)
            identiques += n - len(np.unique(lignes))
            positions = doc.flottant(prim["_attributs"].get("POSITION"))
            if positions is not None and len(references_):
                p = positions[references_]
                p = p[np.isfinite(p).all(axis=1)]
                if len(p):
                    diagonale = float(np.linalg.norm(np.ptp(p, axis=0))) or 1.0
                    cles = np.round((p - p.min(axis=0)) / (diagonale * SOUDURE_RELATIVE)).astype(np.int64)
                    meme_position += n - len(np.unique(cles, axis=0))
    rapport = {"sommets_comptes": total,
               "sommets_identiques_inutiles": identiques,
               "part_sommets_identiques_inutiles": _r(identiques / total) if total else None,
               "sommets_meme_position_inutiles": meme_position,
               "part_sommets_meme_position_inutiles": _r(meme_position / total) if total else None,
               "sommets_non_indexes": non_indexes,
               "part_sommets_non_indexes": _r(non_indexes / total) if total else None}
    return _section_partielle(rapport, total, illisibles, "sommets")


def _section_partielle(rapport: dict[str, Any], comptes: int, non_lues: int, quoi: str) -> dict[str, Any]:
    """Une mesure sur les seules primitives lues : mesurable si au moins une l'est, la part non lue nommée.

    Sans primitive lue, les comptes restent (zéro élément compté, c'est un fait) mais les parts sont nulles
    d'objet (None) et la section se déclare non mesurable.
    """
    rapport["primitives_non_lues"] = non_lues
    rapport["mesurable"] = bool(comptes) or not non_lues
    if not rapport["mesurable"]:
        rapport["motif"] = ("aucune primitive lue (%d non lues : compressées, hors budget ou illisibles) : %s non "
                            "mesurés" % (non_lues, quoi))
    return rapport


def _degeneres(doc: _Document, usages: dict[str, set[int]]) -> dict[str, Any]:
    """Triangles d'aire nulle (indice répété, ou aire sous celle d'un carré de côté la tolérance de soudure)."""
    total = degeneres = repetes = non_finis = illisibles = 0
    vus: set[tuple] = set()
    for m in sorted(usages["meshes"]):
        for prim in doc.objet("meshes", m).get("primitives", []):
            if not isinstance(prim, dict) or "_attributs" not in prim or prim.get("mode", 4) not in (4, 5, 6):
                continue
            cle = (prim["_attributs"].get("POSITION"), prim.get("_indices"), prim.get("mode", 4))
            if cle in vus:
                continue
            vus.add(cle)
            positions = doc.flottant(cle[0])
            if positions is None or ("indices" in prim and prim.get("_indices") is None):
                illisibles += 1
                continue
            if prim.get("_indices") is not None:
                indices = doc.brut(prim["_indices"])
                if indices is None:
                    illisibles += 1
                    continue
                indices = indices.reshape(-1).astype(np.int64)
            else:
                indices = np.arange(len(positions))
            indices = indices[indices < len(positions)]
            faces = _triangles(prim, indices, prim.get("mode", 4))
            if not len(faces):
                continue
            total += len(faces)
            # Un triangle qui touche un sommet non fini n'a pas d'aire : il est compté à part, jamais comme dégénéré.
            sommet_fini = np.isfinite(positions).all(axis=1)
            fini = sommet_fini[faces].all(axis=1)
            non_finis += int((~fini).sum())
            faces = faces[fini]
            if not len(faces):
                continue
            repete = (faces[:, 0] == faces[:, 1]) | (faces[:, 1] == faces[:, 2]) | (faces[:, 0] == faces[:, 2])
            t = positions[faces]
            diagonale = float(np.linalg.norm(np.ptp(positions[sommet_fini], axis=0)))
            aire = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
            nulle = aire <= 0.5 * (diagonale * SOUDURE_RELATIVE) ** 2
            repetes += int(repete.sum())
            degeneres += int((repete | nulle).sum())
    return _section_partielle({"triangles_comptes": total, "triangles_degeneres": degeneres,
                               "dont_indice_repete": repetes, "triangles_non_finis": non_finis,
                               "part_triangles_degeneres": _r(degeneres / total) if total else None},
                              total, illisibles, "triangles")


def _octets_hors_vues(doc: _Document, usages: dict[str, set[int]]) -> int:
    """Octets des tampons qu'aucune vue utilisée ne couvre : le vrai poids mort du binaire, sans double compte."""
    mort = 0
    for b, tampon in enumerate(doc.liste("buffers")):
        if not isinstance(tampon, dict) or not _entier(tampon.get("byteLength")) or tampon.get("_repli"):
            # Un tampon de repli meshopt ne porte aucun octet dans le fichier : rien n'y est mort.
            continue
        taille = int(tampon["byteLength"])
        intervalles = []
        for v in usages["bufferViews"]:
            vue = doc.objet("bufferViews", v)
            # Une vue meshopt lit ses octets compressés dans le tampon que désigne son extension.
            plages = [vue]
            if vue.get("_meshopt"):
                plages.append((vue.get("extensions") or {}).get(vue["_meshopt"]) or {})
            for plage in plages:
                if (not isinstance(plage, dict) or plage.get("buffer") != b or not _entier(plage.get("byteLength"))
                        or not _entier(plage.get("byteOffset", 0))):
                    continue
                debut = min(int(plage.get("byteOffset", 0)), taille)
                intervalles.append((debut, min(debut + int(plage["byteLength"]), taille)))
        # Union des intervalles par balayage : jamais un tableau d'un élément par octet (un tampon fait 200 Mo).
        curseur = 0
        for debut, fin in sorted(intervalles) + [(taille, taille)]:
            if debut > curseur:
                # Le bourrage qui ramène le curseur sur 4 octets est exigé par la spécification : il n'est pas mort.
                mort += max(debut - curseur - (-curseur) % 4, 0)
            curseur = max(curseur, fin)
    return mort


# --------------------------------------------------------------------------- sections du rapport

def _conteneur_gltf(doc: _Document, rapport: dict[str, Any]) -> None:
    asset = doc.gltf.get("asset")
    if not isinstance(asset, dict):
        doc.erreurs.ajouter("json", "/asset", "propriété asset absente")
        asset = {}
    version = asset.get("version")
    if not isinstance(version, str) or not re.match(r"^2\.[0-9]+$", version):
        doc.erreurs.ajouter("json", "/asset/version", "version %r (2.x attendue)" % version)
    utilisees = sorted(doc.utilisees)
    requises = sorted(doc.liste_texte("extensionsRequired"))
    for e in requises:
        if e not in doc.utilisees:
            doc.erreurs.ajouter("json", "/extensionsRequired", "%s requise sans être déclarée utilisée" % e)
    rapport.update({
        "version_gltf": version, "version_minimale": asset.get("minVersion"),
        "generateur": asset.get("generator"), "droits": asset.get("copyright"),
        "extensions_utilisees": utilisees, "extensions_requises": requises,
        "extensions": [{"nom": e, "requise": e in requises,
                        "decodeur_geometrie": EXTENSIONS[e][0] == "geometrie" if e in EXTENSIONS else None,
                        "decodeur_texture": EXTENSIONS[e][0] == "texture" if e in EXTENSIONS else None,
                        "description": EXTENSIONS[e][1] if e in EXTENSIONS else "extension non décrite ici"}
                       for e in utilisees],
        # Une extension utilisée mais non requise a un repli (géométrie non compressée, image PNG ou JPEG) : un
        # lecteur sans décodeur lit le fichier. Le décodeur n'est exigé que par une extension requise.
        "decodeur_geometrie_exige": any(EXTENSIONS.get(e, (None,))[0] == "geometrie" for e in requises),
        "decodeur_texture_exige": any(EXTENSIONS.get(e, (None,))[0] == "texture" for e in requises),
        "decodeur_geometrie_facultatif": any(EXTENSIONS.get(e, (None,))[0] == "geometrie"
                                             for e in utilisees if e not in requises),
        "decodeur_texture_facultatif": any(EXTENSIONS.get(e, (None,))[0] == "texture"
                                           for e in utilisees if e not in requises),
    })


def _contenu(doc: _Document, geo: dict[str, Any], scene: int | None, usages: dict[str, set[int]]) -> dict[str, Any]:
    prims = [p for m in doc.liste("meshes") if isinstance(m, dict) for p in (m.get("primitives") or [])
             if isinstance(p, dict)]
    images = []
    for i, image in enumerate(doc.liste("images")):
        if not isinstance(image, dict):
            continue
        dim = image.get("_dimensions")
        images.append({"indice": i, "nom": image.get("name"), "format": image.get("_genre"),
                       "largeur": int(dim[0]) if dim else None, "hauteur": int(dim[1]) if dim else None,
                       "octets": len(image["_octets"]) if image.get("_octets") is not None else None,
                       "utilisee": i in usages["images"]})
    aire = geo["aire"]
    complete = geo["complete"]
    attributs = {}
    for nom, a in sorted(geo["attributs_aire"].items()):
        attributs[nom] = {"primitives": sum(1 for p in prims if nom in (p.get("attributes") or {})),
                          "part_aire_dessinee": _r(a / aire) if aire > 0 and complete else None}
    resume = {cle: max((int(n.split("_")[1]) + 1 for p in prims for n in (p.get("attributes") or {})
                        if n.startswith(cle + "_") and n.split("_")[1].isdigit()), default=0)
              for cle in ("TEXCOORD", "COLOR", "JOINTS")}
    contenu = {
        "scenes": len(doc.liste("scenes")), "scene_affichee": scene, "noeuds": len(doc.liste("nodes")),
        "noeuds_affiches": len(_dessines(doc, scene)), "maillages": len(doc.liste("meshes")),
        "primitives": len(prims), "materiaux": len(doc.liste("materials")), "textures": len(doc.liste("textures")),
        "echantillonneurs": len(doc.liste("samplers")), "images": len(doc.liste("images")),
        **geo["comptes"],
        # Sommets, triangles et aire ne portent que les primitives lues ; l'aire d'un tout dont une part manque
        # n'est pas rendue (elle ressemblerait à une mesure du tout).
        "comptes_complets": complete,
        "primitives_non_lues": {"appels_de_dessin": geo["non_lues"]["appels"],
                                "sommets_declares": geo["non_lues"]["sommets_declares"],
                                "triangles_declares": geo["non_lues"]["triangles_declares"],
                                "motifs": geo["non_lues"]["motifs"]},
        "aire_dessinee": _r(aire, 9) if complete else None,
        "instances_par_maillage": {str(m): k for m, k in sorted(geo["par_maillage"].items())},
        "attributs": {"normales": "NORMAL" in geo["attributs_aire"], "tangentes": "TANGENT" in geo["attributs_aire"],
                      "jeux_coordonnees_texture": resume["TEXCOORD"], "jeux_couleurs_sommets": resume["COLOR"],
                      "jeux_influences": resume["JOINTS"], "detail": attributs},
        "liste_images": images[:LISTE_MAX],
    }
    contenu["peaux"] = _peaux(doc, geo)
    contenu["cibles_de_morphing"] = _cibles(doc)
    contenu["animations"] = _animations(doc)
    cameras = [c for c in doc.liste("cameras") if isinstance(c, dict)]
    lumieres = ((doc.gltf.get("extensions") or {}).get("KHR_lights_punctual") or {}).get("lights", [])
    lumieres = [l for l in lumieres if isinstance(l, dict)] if isinstance(lumieres, list) else []
    contenu["cameras"] = {"nombre": len(cameras), "types": _compter(c.get("type") for c in cameras)}
    contenu["lumieres"] = {"nombre": len(lumieres), "types": _compter(l.get("type") for l in lumieres),
                           "noeuds_porteurs": sum(1 for n in doc.liste("nodes") if isinstance(n, dict) and
                                                  "KHR_lights_punctual" in (n.get("extensions") or {}))}
    return contenu


def _compter(valeurs) -> dict[str, int]:
    sortie: dict[str, int] = {}
    for v in valeurs:
        sortie[str(v)] = sortie.get(str(v), 0) + 1
    return sortie


def _peaux(doc: _Document, geo: dict[str, Any]) -> dict[str, Any]:
    peaux = [p for p in doc.liste("skins") if isinstance(p, dict)]
    inf = geo["influences"]
    rapport: dict[str, Any] = {"nombre": len(peaux),
                               "articulations_par_peau": [len(p["joints"]) if isinstance(p.get("joints"), list) else 0 for p in peaux][:LISTE_MAX]}
    if not len(inf["nombre"]):
        rapport["influences"] = {"mesurable": False, "motif": "aucune primitive skinnée dessinée"}
        return rapport
    masse = inf["masse"]
    total = float(masse.sum())
    if total <= 0:
        rapport["influences"] = {"mesurable": False, "motif": "primitives skinnées sans aire"}
        return rapport
    nombre = inf["nombre"]
    rapport["influences"] = {
        "mesurable": True, "jeux": inf["jeux"], "capacite_par_sommet": 4 * inf["jeux"], "maximum": inf["maximum"],
        "moyenne_ponderee_aire": _r(float((nombre * masse).sum() / total)),
        "part_aire_par_nombre": {str(k): _r(float(masse[nombre == k].sum() / total))
                                 for k in range(0, min(inf["maximum"], 4) + 1)},
        "part_aire_plus_de_4": _r(float(masse[nombre > 4].sum() / total)),
    }
    return rapport


def _cibles(doc: _Document) -> dict[str, Any]:
    par_maillage = []
    for m, maillage in enumerate(doc.liste("meshes")):
        if not isinstance(maillage, dict):
            continue
        nombre = max((len(p.get("targets") or []) for p in (maillage.get("primitives") or []) if isinstance(p, dict)),
                     default=0)
        if nombre:
            noms = (maillage.get("extras") or {}).get("targetNames") if isinstance(maillage.get("extras"), dict) else None
            attributs = sorted({nom for p in maillage["primitives"] if isinstance(p, dict)
                                for c in (p.get("targets") or []) if isinstance(c, dict) for nom in c})
            par_maillage.append({"maillage": m, "cibles": nombre, "nommees": len(noms) if isinstance(noms, list) else 0,
                                 "attributs": attributs})
    return {"maillages_avec_cibles": len(par_maillage), "cibles_maximum": max((x["cibles"] for x in par_maillage),
                                                                             default=0),
            "detail": par_maillage[:LISTE_MAX]}


def _animations(doc: _Document) -> dict[str, Any]:
    liste = []
    for a, animation in enumerate(doc.liste("animations")):
        if not isinstance(animation, dict):
            continue
        echantillons = animation.get("samplers") if isinstance(animation.get("samplers"), list) else []
        canaux = animation.get("channels") if isinstance(animation.get("channels"), list) else []
        debut, fin, cles = math.inf, -math.inf, 0
        for canal in canaux:
            e = canal.get("sampler") if isinstance(canal, dict) else None
            if not _entier(e) or not 0 <= e < len(echantillons) or not isinstance(echantillons[e], dict):
                continue
            i = echantillons[e].get("input")
            temps = doc.flottant(i) if _entier(i) and i < len(doc.lisible) else None
            if temps is None:
                continue
            t = temps[np.isfinite(temps)]
            cles += len(temps)
            if len(t):
                debut, fin = min(debut, float(t.min())), max(fin, float(t.max()))
        chemins = _compter(((c.get("target") or {}).get("path") for c in canaux if isinstance(c, dict)))
        liste.append({"indice": a, "nom": animation.get("name"), "canaux": len(canaux), "cles": cles,
                      "debut_s": _r(debut) if math.isfinite(debut) else None,
                      "duree_s": _r(fin - debut) if math.isfinite(debut) else None, "chemins": chemins})
    return {"nombre": len(liste), "duree_maximale_s": max((x["duree_s"] or 0.0 for x in liste), default=None),
            "detail": liste[:LISTE_MAX]}


def _memoire(doc: _Document, usages: dict[str, set[int]], limites: list[str]) -> dict[str, Any]:
    geometrie, animation, peaux = set(), set(), set()
    for m in usages["meshes"]:
        for prim in doc.objet("meshes", m).get("primitives", []):
            if isinstance(prim, dict):
                geometrie.update(x for x in (prim.get("attributes") or {}).values() if _entier(x))
                if _entier(prim.get("indices")):
                    geometrie.add(prim["indices"])
                for c in prim.get("targets", []) if isinstance(prim.get("targets"), list) else []:
                    geometrie.update(x for x in (c.values() if isinstance(c, dict) else []) if _entier(x))
    for a in doc.liste("animations"):
        for e in (a.get("samplers") or []) if isinstance(a, dict) else []:
            if isinstance(e, dict):
                animation.update(x for x in (e.get("input"), e.get("output")) if _entier(x))
    for s in usages["skins"]:
        if _entier(doc.objet("skins", s).get("inverseBindMatrices")):
            peaux.add(doc.objet("skins", s)["inverseBindMatrices"])
    n = len(doc.taille_element)

    def octets(ensemble: set[int]) -> int:
        return sum(doc.octets_accesseur(i) for i in ensemble if 0 <= i < n)

    textures, non_p2, sans_dim = 0, [], []
    sans_mip = 0
    for i in sorted(usages["images"]):
        image = doc.objet("images", i)
        dim = image.get("_dimensions")
        if not dim:
            sans_dim.append(i)
            continue
        l, h = int(dim[0]), int(dim[1])
        textures += _mipmaps(l, h) * OCTETS_RGBA8
        sans_mip += l * h * OCTETS_RGBA8
        if not (_puissance_de_deux(l) and _puissance_de_deux(h)):
            non_p2.append({"image": i, "largeur": l, "hauteur": h})
    if sans_dim:
        limites.append("images %s : dimensions illisibles, absentes de la mémoire graphique" % sans_dim[:20])
    if any(doc.objet("images", i).get("_genre") in ("ktx2", "dds") for i in usages["images"]):
        limites.append("textures à compression graphique (KTX2/DDS) : comptées en RGBA 8 bits décodé, leur "
                       "occupation réelle en mémoire graphique est plus faible")
    compressees = sum(len(doc.objet("images", i)["_octets"]) for i in range(len(doc.liste("images")))
                      if doc.objet("images", i).get("_octets") is not None)
    utilisees = sum(len(doc.objet("images", i)["_octets"]) for i in usages["images"]
                    if doc.objet("images", i).get("_octets") is not None)
    return {"octets_geometrie": octets(geometrie), "octets_animation": octets(animation),
            "octets_peaux": octets(peaux), "octets_images_compressees": compressees,
            "octets_images_compressees_utilisees": utilisees,
            "memoire_graphique_textures": textures, "memoire_graphique_textures_sans_mipmaps": sans_mip,
            "textures_non_puissance_de_deux": non_p2[:LISTE_MAX],
            "nombre_textures_non_puissance_de_deux": len(non_p2)}


def _poids_mort(doc: _Document, usages: dict[str, set[int]]) -> dict[str, Any]:
    def inutilises(espace: str) -> list[int]:
        return [i for i in range(len(doc.liste(espace))) if i not in usages[espace]]

    acc = inutilises("accessors")
    vues = inutilises("bufferViews")
    images = inutilises("images")
    rapport: dict[str, Any] = {
        "sommets": _sommets_inutiles(doc, usages),
        "triangles": _degeneres(doc, usages),
        "inutilises": {
            "noeuds": len(inutilises("nodes")), "maillages": len(inutilises("meshes")),
            "materiaux": len(inutilises("materials")), "textures": len(inutilises("textures")),
            "echantillonneurs": len(inutilises("samplers")), "peaux": len(inutilises("skins")),
            "accesseurs": len(acc), "octets_accesseurs": sum(doc.octets_accesseur(i) for i in acc
                                                             if i < len(doc.taille_element)),
            "vues": len(vues), "octets_vues": sum(int(doc.objet("bufferViews", v).get("byteLength", 0))
                                                  for v in vues if _entier(doc.objet("bufferViews", v).get("byteLength"))),
            "images": len(images), "octets_images": sum(len(doc.objet("images", i)["_octets"]) for i in images
                                                        if doc.objet("images", i).get("_octets") is not None),
        },
        "octets_de_tampon_morts": _octets_hors_vues(doc, usages),
    }
    groupes: dict[str, list[int]] = {}
    for i, image in enumerate(doc.liste("images")):
        if isinstance(image, dict) and image.get("_octets") is not None:
            groupes.setdefault(hashlib.blake2b(image["_octets"], digest_size=20).hexdigest(), []).append(i)
    doubles = [g for g in groupes.values() if len(g) > 1]
    rapport["images_en_double"] = {
        "groupes": [g for g in doubles][:LISTE_MAX], "copies_en_trop": sum(len(g) - 1 for g in doubles),
        "octets_en_trop": sum((len(g) - 1) * len(doc.objet("images", g[0])["_octets"]) for g in doubles)}
    return rapport


def _repere(geo: dict[str, Any], unite: str) -> dict[str, Any]:
    bas, haut = geo["bas"], geo["haut"]
    if not np.isfinite(bas).all() or not np.isfinite(haut).all():
        return {"mesurable": False, "motif": "aucun sommet affiché de position finie"}
    etendue = haut - bas
    diagonale = float(np.linalg.norm(etendue))
    hauteur = float(etendue[1])
    centre = 0.5 * (bas + haut)
    emprise = float(np.hypot(etendue[0], etendue[2]))
    decalage = float(np.hypot(centre[0], centre[2]))
    return {"mesurable": True, "unite": unite, "minimum": [_r(v, 9) for v in bas], "maximum": [_r(v, 9) for v in haut],
            "etendue": [_r(v, 9) for v in etendue], "diagonale": _r(diagonale, 9),
            "plus_bas": _r(float(bas[1]), 9),
            "ecart_au_sol_sur_hauteur": _r(float(bas[1]) / hauteur) if hauteur > 0 else None,
            "centre_emprise": [_r(float(centre[0]), 9), _r(float(centre[2]), 9)],
            "decalage_origine_sur_emprise": _r(decalage / emprise) if emprise > 0 else None}


def _niveaux_de_detail(doc: _Document) -> dict[str, Any]:
    maillages = []
    for m, maillage in enumerate(doc.liste("meshes")):
        if not isinstance(maillage, dict):
            continue
        triangles, illisibles, bas, haut = 0, 0, np.full(3, np.inf), np.full(3, -np.inf)
        for prim in maillage.get("primitives") or []:
            if not isinstance(prim, dict) or "_attributs" not in prim:
                continue
            positions = doc.flottant(prim["_attributs"].get("POSITION"))
            indices = doc.brut(prim.get("_indices")) if "indices" in prim else None
            if positions is None or ("indices" in prim and indices is None):
                illisibles += 1
                continue
            finies = positions[np.isfinite(positions).all(axis=1)]
            if len(finies):
                bas, haut = np.minimum(bas, finies.min(0)), np.maximum(haut, finies.max(0))
            mode = prim.get("mode", 4)
            nombre = indices.size if indices is not None else len(positions)
            triangles += nombre // 3 if mode == 4 else max(nombre - 2, 0) if mode in (5, 6) else 0
        etendue = (haut - bas) if np.isfinite(bas).all() else None
        maillages.append({"maillage": m, "nom": maillage.get("name"), "triangles": int(triangles),
                          "primitives_illisibles": illisibles,
                          "etendue": [_r(float(v), 9) for v in etendue] if etendue is not None else None})
    groupes = _grouper_par_etendue([(x["maillage"], x["etendue"]) for x in maillages
                                    if x["etendue"] is not None and None not in x["etendue"]])
    triangles_par = {x["maillage"]: x["triangles"] for x in maillages}
    densites = [g for g in groupes if len(g) > 1 and len({triangles_par[m] for m in g}) > 1]
    noeuds_lod = sum(1 for n in doc.liste("nodes") if isinstance(n, dict) and "MSFT_lod" in (n.get("extensions") or {}))
    return {"extension_presente": "MSFT_lod" in doc.utilisees, "noeuds_avec_niveaux": noeuds_lod,
            "maillages": sorted(maillages, key=lambda x: -x["triangles"])[:LISTE_MAX],
            "meme_etendue_densites_differentes": densites[:LISTE_MAX]}


def _grouper_par_etendue(liste: list[tuple[int, list[float]]]) -> list[list[int]]:
    """Range chaque maillage dans le premier groupe dont le représentant a la même étendue que lui.

    Même étendue : max |eₐ − e_b| ≤ t · max(dₐ, d_b), d la diagonale, t = MEME_ETENDUE_RELATIVE. Comparer
    chaque maillage à chaque groupe coûte n² ; une grille le ramène à un nombre borné de voisins.

    Deux étendues voisines ont des diagonales voisines : |dₐ − d_b| ≤ ‖eₐ − e_b‖ ≤ √3 · t · max(dₐ, d_b), donc
    d_b ∈ [dₐ (1 − √3 t), dₐ / (1 − √3 t)]. Les représentants sont rangés par octave de diagonale L
    (2^L ≤ d < 2^(L+1)) et, dans chaque octave, sur une grille de pas t · 2^(L+1) / (1 − √3 t), qui dépasse
    l'écart admis pour toute paire dont l'un est dans l'octave : deux étendues voisines sont dans des cellules
    contiguës. Le premier groupe (par ordre de création) parmi les candidats qui satisfont le critère exact est
    celui que donnerait la comparaison exhaustive.
    """
    t = MEME_ETENDUE_RELATIVE
    retrait = 1.0 - math.sqrt(3.0) * t
    # Marge relative qui absorbe l'arrondi des bornes ; elle ne fait qu'ajouter des candidats, jamais en retirer.
    marge = 1.0 + 1e-9
    groupes: list[list[int]] = []
    representants: list[tuple[float, ...]] = []
    diagonales: list[float] = []
    grille: dict[tuple, list[int]] = {}
    nuls: list[int] = []

    def octave(d: float) -> int:
        return math.frexp(d)[1] - 1

    def pas(niveau: int) -> float:
        return t * math.ldexp(1.0, niveau + 1) / retrait * marge

    for m, etendue in liste:
        e = tuple(float(v) for v in etendue)
        d = math.sqrt(sum(v * v for v in e))
        choisi = None
        if d == 0.0:
            # Une étendue nulle n'a la même étendue qu'une autre étendue nulle (max |e_b| ≥ d_b / √3 > t · d_b).
            choisi = nuls[0] if nuls else None
        else:
            candidats: list[int] = []
            for niveau in range(octave(d * retrait / marge), octave(d / retrait * marge) + 1):
                h = pas(niveau)
                centre = [math.floor(v / h) for v in e]
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        for dz in (-1, 0, 1):
                            candidats.extend(grille.get((niveau, centre[0] + dx, centre[1] + dy, centre[2] + dz), ()))
            for g in sorted(candidats):
                r, dr = representants[g], diagonales[g]
                if max(abs(a - b) for a, b in zip(e, r)) <= t * max(d, dr):
                    choisi = g
                    break
        if choisi is not None:
            groupes[choisi].append(m)
            continue
        groupes.append([m])
        representants.append(e)
        diagonales.append(d)
        if d == 0.0:
            nuls.append(len(groupes) - 1)
        else:
            niveau = octave(d)
            h = pas(niveau)
            grille.setdefault((niveau,) + tuple(math.floor(v / h) for v in e), []).append(len(groupes) - 1)
    return groupes


def _noms(doc: _Document) -> dict[str, Any]:
    sortie = {}
    for espace in ("nodes", "meshes", "materials", "animations"):
        objets = [o for o in doc.liste(espace) if isinstance(o, dict)]
        noms = [o.get("name") for o in objets if isinstance(o.get("name"), str) and o.get("name").strip()]
        compte = _compter(noms)
        doubles = {nom: k for nom, k in compte.items() if k > 1}
        sortie[espace] = {"nombre": len(objets), "part_nommes": _r(len(noms) / len(objets)) if objets else None,
                          "noms_en_double": len(doubles), "objets_en_double": sum(doubles.values()),
                          "exemples_en_double": sorted(doubles)[:20]}
    return sortie


# --------------------------------------------------------------------------- STL

def _lire_stl(donnees: bytes, rapport: dict[str, Any]) -> None:
    conteneur = rapport["conteneur"]
    annonce = struct.unpack_from("<I", donnees, 80)[0] if len(donnees) >= 84 else None
    exact = annonce is not None and 84 + 50 * annonce == len(donnees)
    # Un STL texte est de l'ASCII : un octet nul n'y figure jamais, alors qu'un STL binaire en porte presque
    # toujours (en-tête complété de zéros, attribut de facette nul). Beaucoup d'en-têtes binaires commencent par
    # « solid » : ce mot seul ne fait pas un texte.
    texte = donnees.lstrip()[:5].lower() == b"solid" and b"\0" not in donnees
    erreurs = []
    if exact or (not texte and annonce is not None and 84 + 50 * annonce < len(donnees)):
        n = annonce
        enregistrement = np.dtype([("normale", "<f4", 3), ("sommets", "<f4", (3, 3)), ("attribut", "<u2")])
        table = np.frombuffer(donnees, dtype=enregistrement, count=n, offset=84)
        triangles = table["sommets"].astype(np.float64)
        conteneur.update({"format": "stl_binaire", "decoupage": {"en_tete": 84, "triangles": 50 * n}})
        if not exact:
            conteneur["decoupage"]["octets_en_trop"] = len(donnees) - 84 - 50 * n
            erreurs.append({"famille": "conteneur", "emplacement": "",
                            "message": "%d octets après les %d triangles annoncés par l'en-tête"
                                       % (len(donnees) - 84 - 50 * n, n)})
    elif texte:
        texte = donnees.decode("ascii", errors="replace")
        nombres = re.findall(r"^\s*vertex\s+(\S+)\s+(\S+)\s+(\S+)", texte, flags=re.MULTILINE | re.IGNORECASE)
        facettes = len(re.findall(r"^\s*facet\b", texte, flags=re.MULTILINE | re.IGNORECASE))
        fins = len(re.findall(r"^\s*endfacet\b", texte, flags=re.MULTILINE | re.IGNORECASE))
        if not re.search(r"^\s*endsolid\b", texte, flags=re.MULTILINE | re.IGNORECASE):
            raise _Illisible("STL texte tronqué : « endsolid » absent")
        try:
            sommets = np.asarray(nombres, dtype=np.float64)
        except ValueError as erreur:
            raise _Illisible("STL texte : coordonnée illisible (%s)" % erreur) from erreur
        if len(sommets) % 3 or len(sommets) != 3 * facettes or facettes != fins:
            erreurs.append({"famille": "conteneur", "emplacement": "",
                            "message": "%d facettes, %d fins de facette, %d sommets" % (facettes, fins, len(sommets))})
        sommets = sommets[: len(sommets) - len(sommets) % 3]
        triangles = sommets.reshape(-1, 3, 3)
        conteneur.update({"format": "stl_texte", "decoupage": {"texte": len(donnees)}})
    else:
        if len(donnees) >= 84:
            n = struct.unpack_from("<I", donnees, 80)[0]
            raise _Illisible("STL binaire tronqué ou incohérent : %d triangles annoncés (%d octets), %d présents"
                             % (n, 84 + 50 * n, len(donnees)))
        raise _Illisible("ni STL binaire (en-tête de 84 octets) ni STL texte (« solid »)")
    if not len(triangles):
        # Un STL n'a pas d'autre contenu que ses triangles : sans triangle, il n'y a rien à mesurer.
        raise _Illisible("%s sans aucun triangle" % ("STL binaire" if conteneur["format"] == "stl_binaire"
                                                      else "STL texte"))
    binaire = conteneur["format"] == "stl_binaire"
    finis = np.isfinite(triangles).all(axis=(1, 2))
    if not finis.all():
        erreurs.append({"famille": "non_fini", "emplacement": "",
                        "message": "%d triangles portent une coordonnée non finie" % int((~finis).sum())})
    rapport["validite"] = {"mesurable": True, "norme": "STL (aucune spécification glTF applicable)",
                           "nombre_erreurs": len(erreurs), "erreurs_par_famille": _compter(e["famille"] for e in erreurs),
                           "erreurs": erreurs, "avertissements": []}
    t = triangles[finis]
    sommets = t.reshape(-1, 3)
    croix = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    aire = 0.5 * np.linalg.norm(croix, axis=1)
    rapport["contenu"] = {"triangles_dessines": int(len(triangles)), "sommets_dessines": int(3 * len(triangles)),
                          "appels_de_dessin": 1 if len(triangles) else 0, "aire_dessinee": _r(float(aire.sum()), 9),
                          "attributs": {"normales": "par facette", "tangentes": False, "jeux_coordonnees_texture": 0,
                                        "jeux_couleurs_sommets": 0, "jeux_influences": 0},
                          "materiaux": 0, "textures": 0, "images": 0, "animations": {"nombre": 0}}
    rapport["memoire"] = {"octets_geometrie": len(donnees) - 84 if binaire else len(donnees),
                          "octets_images_compressees": 0, "memoire_graphique_textures": 0}
    if len(sommets):
        diagonale = float(np.linalg.norm(np.ptp(sommets, axis=0))) or 1.0
        cles = np.round((sommets - sommets.min(axis=0)) / (diagonale * SOUDURE_RELATIVE)).astype(np.int64)
        uniques = len(np.unique(cles, axis=0))
        nulle = aire <= 0.5 * (diagonale * SOUDURE_RELATIVE) ** 2
    else:
        uniques, nulle = 0, np.zeros(0, bool)
    total = len(sommets)
    rapport["poids_mort"] = {
        "sommets": {"sommets_comptes": total, "sommets_meme_position_inutiles": total - uniques,
                    "part_sommets_meme_position_inutiles": _r((total - uniques) / total) if total else None,
                    "note": "le STL répète chaque sommet dans chaque facette : c'est le format, pas le fichier"},
        "triangles": {"triangles_comptes": int(len(t)), "triangles_degeneres": int(nulle.sum()),
                      "part_triangles_degeneres": _r(float(nulle.mean())) if len(t) else None}}
    geo = {"bas": sommets.min(axis=0) if total else np.full(3, np.inf),
           "haut": sommets.max(axis=0) if total else np.full(3, -np.inf)}
    rapport["repere"] = _repere(geo, "non déclarée (le STL ne porte pas d'unité)")
    for section in ("niveaux_de_detail", "noms"):
        rapport[section] = {"mesurable": False, "motif": "le format STL ne porte ni maillages nommés ni niveaux"}
    rapport["limites"].append("STL : un seul maillage sans matériau, sans texture, sans hiérarchie ni animation")


# --------------------------------------------------------------------------- point d'entrée

def mesurer(source: str | Path) -> dict[str, Any]:
    """Mesure le fichier livré. Rend un dictionnaire sérialisable."""
    chemin = Path(source)
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(chemin), "limites": []}
    if not chemin.is_file():
        rapport.update({"mesurable": False, "motif": "fichier introuvable"})
        return rapport
    try:
        donnees = chemin.read_bytes()
    except OSError as erreur:
        rapport.update({"mesurable": False, "motif": "lecture impossible : %s" % erreur})
        return rapport
    rapport["conteneur"] = {"taille_octets": len(donnees)}
    if not donnees:
        rapport.update({"mesurable": False, "motif": "fichier vide"})
        return rapport
    suffixe = chemin.suffix.lower()
    try:
        if donnees[:4] == MAGIE_GLB or suffixe == ".glb":
            if donnees[:4] != MAGIE_GLB:
                raise _Illisible("extension .glb sans la signature « glTF »")
            rapport["conteneur"]["format"] = "glb"
            _mesurer_gltf(rapport, donnees, chemin, glb=True)
        elif suffixe == ".gltf":
            rapport["conteneur"]["format"] = "gltf"
            _mesurer_gltf(rapport, donnees, chemin, glb=False)
        elif suffixe == ".stl":
            _lire_stl(donnees, rapport)
        else:
            raise _Illisible("format non lu : %s (GLB, glTF et STL sont lus)" % (suffixe or "sans extension"))
    except _Illisible as erreur:
        rapport.update({"mesurable": False, "motif": str(erreur)})
        return rapport
    except (TypeError, ValueError, KeyError, IndexError, AttributeError, struct.error, OverflowError,
            RecursionError, MemoryError) as erreur:
        # RecursionError : une structure JSON assez profonde pour épuiser la pile d'un parcours ; MemoryError : une
        # allocation que les budgets n'ont pas prévue. Toutes deux sont rapportées, jamais avalées.
        # Une structure que les contrôles n'ont pas prévue : le motif est rendu, aucune mesure partielle n'est donnée.
        return {"schema": SCHEMA, "fichier": str(chemin), "limites": rapport["limites"], "mesurable": False,
                "motif": "lecture interrompue (%s: %s)" % (type(erreur).__name__, erreur)}
    rapport["mesurable"] = True
    rapport["definitions"] = {
        "familles_d_erreurs": FAMILLES,
        "memoire_graphique_textures": "Σ des niveaux de mipmaps (chaque côté divisé par deux jusqu'à 1) × 4 octets "
                                      "(RGBA 8 bits), pour chaque image utilisée par une texture, comptée une fois",
        "sommets_identiques_inutiles": "sommets dont TOUS les attributs (cibles de morphing comprises) répètent un "
                                       "autre sommet indexé de la même primitive, plus les sommets jamais indexés",
        "sommets_meme_position_inutiles": "sommets réunis par la seule position à %.0e de la diagonale près, plus "
                                          "les non indexés (les coutures de texture légitimes y sont comptées)"
                                          % SOUDURE_RELATIVE,
        "triangle_degenere": "indice répété, ou aire ≤ ½ (%.0e × diagonale)²" % SOUDURE_RELATIVE,
        "part_aire_dessinee": "aire en repère monde des instances dessinées qui portent l'attribut, sur l'aire totale",
        "ecart_au_sol_sur_hauteur": "y du point le plus bas affiché divisé par la hauteur de l'étendue",
        "decalage_origine_sur_emprise": "distance horizontale (x, z) de l'origine au centre de l'emprise, divisée par "
                                        "la diagonale horizontale de l'emprise",
        "octets_de_tampon_morts": "octets des tampons couverts par aucune vue utilisée, hors bourrage qui réaligne "
                                  "la vue suivante sur 4 octets",
        "sommets_dessines": "sommets atteints par un triangle, un point ou un segment tracé, par instance",
        "comptes_complets": "faux dès qu'une primitive dessinée n'est pas lue (compressée, hors budget, illisible) : "
                            "sommets et triangles ne portent alors que les primitives lues, l'aire et l'étendue ne "
                            "sont pas rendues, et primitives_non_lues donne les comptes déclarés dans le JSON",
        "decodeur_exige": "une extension REQUISE demande un décodeur ; utilisée sans être requise, elle a un repli "
                          "lisible sans décodeur (décodeur facultatif)",
    }
    return rapport


def _mesurer_gltf(rapport: dict[str, Any], donnees: bytes, chemin: Path, glb: bool) -> None:
    erreurs = _Erreurs()
    limites = rapport["limites"]
    conteneur = rapport["conteneur"]
    if glb:
        gltf, binaire = _lire_glb(donnees, conteneur, erreurs)
    else:
        gltf = _lire_json(donnees, "utf-8-sig")
        binaire = None
        conteneur["decoupage"] = {"json": len(donnees)}
    if not isinstance(gltf, dict):
        raise _Illisible("le JSON n'est pas un objet glTF")
    externes: list[dict[str, Any]] = []
    decoupage = conteneur["decoupage"]
    doc = _Document(gltf, [], erreurs, limites)
    dossier = chemin.parent
    _conteneur_gltf(doc, conteneur)
    _verifier_tampons(doc, binaire, dossier, externes, decoupage)
    doc.reperer_draco()
    doc.verifier_vues()
    doc.verifier_accesseurs()
    _verifier_finis(doc)
    exiges = _verifier_maillages(doc, "KHR_mesh_quantization" in doc.utilisees)
    parent = _verifier_noeuds(doc)
    scene = _verifier_scenes(doc, parent)
    _verifier_materiaux_textures_images(doc, dossier, externes, decoupage)
    _verifier_peaux(doc)
    _verifier_influences(doc)
    _verifier_animations(doc, exiges)
    _verifier_min_max(doc, exiges)
    conteneur["fichiers_externes"] = externes
    conteneur["taille_totale_octets"] = len(donnees) + sum(e.get("octets", 0) for e in externes)
    non_lus = [e["uri"] for e in externes if e.get("lu") is False]
    if non_lus:
        limites.append("fichiers externes non lus (%s) : leurs données manquent aux mesures, la taille totale ne les "
                       "compte pas" % ", ".join(non_lus[:20]))
    compression = [e for e in doc.utilisees if EXTENSIONS.get(e, (None,))[0] == "geometrie"]
    if compression:
        limites.append("géométrie compressée (%s) : sans décodeur ici, les primitives compressées ne sont pas lues"
                       % ", ".join(sorted(compression)))
    compresses = sorted(i for i, m in doc.non_lus.items() if m.startswith(("compressé", "vue compressée")))
    if compresses:
        limites.append("%d accesseurs compressés non lus (%s%s) : ni leurs valeurs ni leurs bornes ne sont "
                       "contrôlées" % (len(compresses), ", ".join(map(str, compresses[:10])),
                                       ", …" if len(compresses) > 10 else ""))
    rapport["validite"] = {"mesurable": True, "norme": "glTF 2.0", "nombre_erreurs": int(sum(erreurs.compte.values())),
                           "erreurs_par_famille": erreurs.compte, "erreurs": erreurs.liste,
                           "avertissements": erreurs.avertissements}
    if len(erreurs.liste) < sum(erreurs.compte.values()):
        limites.append("%d erreurs détaillées sur %d (les comptes par famille sont exacts)"
                       % (len(erreurs.liste), sum(erreurs.compte.values())))
    usages = _usages(doc)
    geo = _geometrie(doc, scene, parent, limites)
    rapport["contenu"] = _contenu(doc, geo, scene, usages)
    rapport["memoire"] = _memoire(doc, usages, limites)
    rapport["poids_mort"] = _poids_mort(doc, usages)
    if scene is None:
        rapport["repere"] = {"mesurable": False, "motif": "aucune scène affichée"}
    elif not geo["complete"]:
        # L'étendue des seules primitives lues n'est pas celle de la scène : la rendre serait une mesure fausse.
        manque = ["%d appels de dessin non lus (%s)" % (k, m) for m, k in sorted(geo["non_lues"]["motifs"].items())]
        if geo["comptes"]["primitives_illisibles"]:
            manque.append("%d primitives illisibles" % geo["comptes"]["primitives_illisibles"])
        rapport["repere"] = {"mesurable": False, "motif": "géométrie affichée incomplète : " + " ; ".join(manque)}
    else:
        rapport["repere"] = _repere(geo, "mètre")
    rapport["niveaux_de_detail"] = _niveaux_de_detail(doc)
    rapport["noms"] = _noms(doc)


def main(arguments: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    if not arguments:
        print("usage: python -m juge_3d.fichier FICHIER [FICHIER...]", file=sys.stderr)
        return 2
    for chemin in arguments:
        print(json.dumps(mesurer(chemin), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
