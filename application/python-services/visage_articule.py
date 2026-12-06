"""Articuler le visage d'un GLB rigué : bouche qui s'ouvre sur une cavité fermée, yeux qui tournent et clignent,
expressions de base aux noms ARKit — sans rien savoir du sujet.

Le défaut corrigé (décision du 20/11/2026, exigence `rig_complet`) : le rig livré n'a pas de visage. Le juge mesuré
(`juge_3d.rig`, contrôle « visage articulé ») mesure 0 sur toutes les livraisons du banc. Le générateur rend UNE
surface : les lèvres sont soudées, les yeux sont peints sur la peau ; le rig du corps (Make-It-Animatable, UniRig,
Rigify, SkinTokens) n'a aucun os de visage. Ce module ajoute le visage APRÈS le rig du corps et le calcul des poids.

La loi, étape par étape, sans aucun nom de sujet ni d'os :

1. **Où est le visage.** Le modèle est rendu (rendu de mesure `juge_3d.rendu`, albédo de la texture éclairé par un
   phare placé sur la caméra, en pose de liaison) depuis un tour d'horizon ; un détecteur de visage libre et local
   (YuNet, OpenCV Zoo, licence MIT, 232 Ko, déjà présent pour `face_restore`) cherche un visage et ses cinq repères
   (yeux, nez, commissures). La vue est ensuite recadrée sur la tête et remise de face (la normale du visage est
   déduite des repères en 3D), puis les repères sont relus. Chaque pixel porte la face touchée et sa profondeur :
   un repère de l'image est un point de la surface. Le recoupement géométrique (symétrie miroir de la surface
   autour du plan sagittal des repères, nez sur ce plan, commissures en miroir, relief des orbites) est rapporté ;
   s'il ne tient pas, ou si aucun visage n'est détecté, l'étape le DIT et le fichier reste tel quel.
   L'articulation de la tête est celle qui porte le poids des sommets du visage : la hiérarchie et les poids, jamais
   un nom.
2. **Fente labiale.** Entre les commissures, le chemin le plus sombre et le plus creux (albédo et sillon de
   profondeur, programmation dynamique à pente bornée) : la ligne peinte et le sillon géométrique des lèvres.
3. **Coupe.** Les faces de la couche visible le long de la fente sont rangées au-dessus ou au-dessous ; les sommets
   que partagent les deux rangs sont dédoublés (la copie va aux faces du dessous), sauf aux commissures : la fente
   s'ouvre d'un coin à l'autre et reste fermée à ses bouts. Au repos les deux lèvres sont écartées de cent fois la
   tolérance de soudure du juge : ce sont deux bords distincts (le juge exige que des sommets CONFONDUS portent les
   mêmes poids, ce que deux lèvres ne font pas), et l'écart reste sous le pixel d'un gros plan.
4. **Cavité buccale fermée.** Une poche relie le bord de la lèvre supérieure à celui de la lèvre inférieure : section
   en goutte (elle quitte la fente vers l'intérieur, tangente au regard, puis s'arrondit ; toute la section reste
   derrière les lèvres, ce qu'une cardioïde ne fait pas : elle déborde d'un quart de rayon devant), qui s'amincit jusqu'aux
   commissures. Aussi profonde que la bouche est large, réduite tant qu'un de ses sommets sort de la tête (rayon
   lancé vers l'avant et vers l'arrière). Les bords de la poche ont exactement la position, les poids et les
   déplacements des lèvres : la surface reste close. Sa couleur est l'albédo mesuré des lèvres le long de la fente,
   multiplié par l'occultation ambiante de la cavité ouverte (rayons tirés de chaque point de la poche : part qui
   ressort par la bouche), cuite dans une petite texture.
5. **Mâchoire.** L'articulation temporo-mandibulaire est estimée par la géométrie : dans le plan sagittal, à la
   hauteur du nez, à mi-profondeur de la tête (canon de Loomis : l'oreille, devant laquelle est le condyle, est juste
   derrière le milieu du crâne de profil ; la profondeur est mesurée par un rayon tiré du nez vers l'arrière). L'os
   est un enfant de la tête, son repère aligné sur le visage (X latéral, Y haut, Z avant). Son poids est pris sur
   celui de la tête : w = s(D_F / (D_F + D_M)), D distances le long de la surface à la lèvre inférieure (mobile) et
   aux parties fixes (lèvre supérieure, peau au-dessus du plan condyle-fente, peau derrière le condyle, corps), s le
   raccord C¹ 3x² − 2x³.
6. **Yeux.** La zone peinte de chaque œil (couleurs qui s'écartent de la peau des joues, seuil d'Otsu) est
   détachée de la peau : elle devient la calotte d'un globe dont elle garde la texture d'origine, complétée par une
   sphère couleur du blanc de l'œil mesuré. Le globe (rayon : la moitié de l'ouverture, la plus petite sphère dont un
   hémisphère couvre l'ouverture) est logé derrière l'ouverture ; le bord de la peau est ramené sur la sphère et la
   peau voisine qui la percerait est repoussée au-dessus d'elle (l'orbite est creusée), le déplacement s'éteignant
   le long de la surface. Chaque globe est lié entièrement à un os d'œil placé en son centre : une rotation autour
   du centre laisse la sphère sur elle-même.
7. **Expressions.** Cibles de morphing aux noms du standard ARKit (ARFaceAnchor.BlendShapeLocation) : `jawOpen` (le
   déplacement exact que produit l'os de mâchoire à son angle maximal), `eyeBlinkLeft/Right` (paupière supérieure
   glissée le long du globe jusqu'au bord inférieur), `eyeLook{Up,Down,In,Out}{Left,Right}` (rotation du globe),
   `mouthSmileLeft/Right` (commissure tirée vers la pommette), `browInnerUp`. Accesseurs creux (glTF « sparse ») :
   seuls les sommets déplacés sont écrits.

Chaque étape qui ne peut pas conclure le dit (`motif`) et le fichier n'est pas écrit. Le tampon est recompacté :
seules les vues encore référencées sont recopiées.

Usage :
    python visage_articule.py SOURCE.glb SORTIE.glb [--preuves DOSSIER]
"""
from __future__ import annotations

import argparse
import copy
import json
import os
try:
    import resource
except ImportError:          # Windows : pas de module resource
    from ressource_portable import resource
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

SCHEMA = "aurora.visage-articule.v1"

# ------------------------------------------------------------------------------------------------ constantes

# Détecteur : YuNet (OpenCV Zoo, licence MIT), le fichier que `face_restore` utilise déjà ; aucun téléchargement ici.
MODELE_YUNET = Path(os.environ.get("AURORA_YUNET", str(Path.home() / ".cache/aurora/face_restore/"
                                                        "face_detection_yunet_2023mar.onnx")))
SCORE_VISAGE = 0.6            # seuil de confiance de `face_restore.detect_face_bbox` (mesuré le 21/11/2026 : 0,92 sur
#                               le rendu du personnage animé du banc, aucune détection sur une sphère unie)
RESOLUTION_RECHERCHE = 1024   # tête d'un plein-pied ≈ 120 px : au-dessus du plancher de YuNet (≈ 20 px de visage)
RESOLUTION_VISAGE = 768       # gros plan de la tête : ≈ 0,3 mm par pixel sur une tête de 25 cm
PAS_AZIMUT_DEG = 45.0         # un détecteur de face reconnaît un visage tourné jusqu'à ±30-45° : une vue tous les
#                               45° en garantit une à moins de 22,5° de la face
ELEVATIONS_DEG = (0.0, 30.0, -30.0)   # tour d'horizon, puis plongée et contre-plongée si rien n'est trouvé
YUNET_COTE_MAX = 2048         # au-delà, cv2.FaceDetectorYN déborde (garde mesurée dans `face_restore`)
ITERATIONS_FACE = 2           # remise de face : la deuxième lecture corrige la normale estimée à la première

# Recoupement géométrique (unités : distance inter-oculaire, IOD).
SYMETRIE_MAX_IOD = 0.12       # étalonnage du 21/11/2026 sur les deux personnages du banc et la tête construite du
#                               test : écart miroir médian 0,01 à 0,05 IOD ; la tête construite décentrée de 0,3 IOD
#                               rend 0,29
NEZ_HORS_PLAN_MAX_IOD = 0.15  # même étalonnage : nez à 0,00-0,04 IOD du plan sagittal des yeux

# Fente labiale.
DEMI_FENETRE_FENTE = 0.4      # recherche à ± 0,4 de la largeur de bouche autour du segment des commissures
PENTE_FENTE_MAX = 1.0         # la fente ne monte ni ne descend de plus d'un pixel par pixel (45°)
CONTRASTE_FENTE_MIN = 0.08    # étalonnage du 21/11/2026 : fente 0,16 à 0,55 plus sombre que les lèvres sur les deux
#                               personnages du banc et la tête construite, 0,01 sur une joue unie
SILLON_FENTE_MIN = 0.004      # ou sillon de profondeur d'au moins 0,4 % de la largeur de bouche (même étalonnage)

# Coupe et cavité.
SOUDURE_RELATIVE = 1e-6       # tolérance de soudure de `juge_3d.rig` (relative à la diagonale)
ECART_LEVRES_SOUDURES = 100.0 # écart de repos des lèvres, en tolérances de soudure : deux bords distincts pour le
#                               juge ; 0,2 mm sur un personnage de 2 m de diagonale, sous le pixel d'un gros plan
COUCHE_VISIBLE_PX = 3.0       # un sommet est sur la couche vue s'il est à moins de 3 pixels de la profondeur rendue
SECTIONS_POCHE = 24           # échantillons de la section de la poche (cardioïde)
PROFONDEUR_POCHE = 1.0        # profondeur de la poche en largeurs de bouche (cavité buccale : ≈ 5 cm des lèvres à
#                               l'oropharynx pour ≈ 5 cm de commissure à commissure)
APLATISSEMENT_POCHE = 0.6     # hauteur de la poche rapportée à sa profondeur (bouche fermée, langue au plancher)
REDUCTION_POCHE = 0.8         # facteur appliqué tant qu'un sommet de la poche sort de la tête
RAYONS_OCCULTATION = 64       # rayons par point pour l'occultation ambiante cuite (bruit ≈ 1/√64 = 12 %)
TEXTURE_POCHE = (128, 64)     # texture de la poche (stations × section)

# Mâchoire.
AXE_CRANE_MAX_DEG = 45.0     # l'axe cou → tête sert de verticale du crâne s'il est à moins de 45° du haut du visage
#                               (posture de tête en avant : angle cranio-vertébral de 45 à 55°, l'axe du cou
#                               s'écarte donc de 35 à 45° de la verticale) ; au-delà ce n'est plus l'axe du crâne
ANGLE_MACHOIRE_DEG = 20.0     # rotation condylienne pure (≈ 20-25°, Okeson, Management of Temporomandibular
#                               Disorders) : au-delà, le condyle glisse vers l'avant
EXPOSANT_RACCORD = None       # raccord C¹ 3x² − 2x³ (voir `_raccord`)

TETE_RAYON_IOD = 5.0          # la tête tient dans une boule de 5 IOD autour des yeux : longueur de tête ≈ 19,5 cm pour
#                               une IOD ≈ 6,3 cm (≈ 3,1 IOD, anthropométrie adulte) ; marge pour les têtes stylisées

# Yeux.
ANGLE_REGARD_DEG = 25.0       # amplitude d'un regard ARKit à 1 : les saccades courantes restent sous 25°
DEMI_FENETRE_OEIL_IOD = 0.42  # l'œil se cherche à moins de 0,42 IOD de son repère : la fenêtre ne franchit pas la
#                               ligne médiane (0,5 IOD)
OEIL_AIRE_MIN_IOD2 = 0.01     # une zone peinte de moins d'un centième d'IOD² n'est pas un œil (quelques pixels)
JEU_GLOBE = 2e-3              # jeu entre globe et paupière, en rayons du globe
ANNEAU_ORBITE = 1.0           # l'orbite est creusée sur un rayon de globe autour de l'ouverture
POINTS_SPHERE = (24, 48)      # sphère du globe : parallèles × méridiens

# Expressions.
SOURIRE_RELATIF = 0.2         # sourire ARKit à 1 : commissure déplacée d'un cinquième de la largeur de bouche (ordre
#                               de grandeur des sourires maximaux, ≈ 10 mm pour ≈ 50 mm de bouche)
RAYON_SOURIRE = 0.6           # zone entraînée par la commissure, en largeurs de bouche
SOURCIL_RELATIF = 0.08        # browInnerUp à 1 : 8 % de l'IOD (≈ 5 mm pour une IOD de 62 mm)
RAYON_SOURCIL = 0.3           # zone entraînée, en IOD
HAUTEUR_PAUPIERE = 1.0        # bande de paupière : une hauteur d'ouverture au-dessus de l'ouverture
DEPLACEMENT_NUL = 1e-7        # en dessous (en diagonales), un sommet n'est pas écrit dans une cible creuse

ARKIT_VISAGE = ("jawOpen", "eyeBlinkLeft", "eyeBlinkRight", "eyeLookUpLeft", "eyeLookUpRight", "eyeLookDownLeft",
                "eyeLookDownRight", "eyeLookInLeft", "eyeLookInRight", "eyeLookOutLeft", "eyeLookOutRight",
                "mouthSmileLeft", "mouthSmileRight", "browInnerUp")


class Refus(Exception):
    """Une étape ne peut pas conclure : le motif est rapporté, le fichier n'est pas écrit."""


def _r(x: float | None, k: int = 6) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), k)


def _raccord(x: np.ndarray) -> np.ndarray:
    """Raccord C¹ de 0 à 1 : s(x) = 3x² − 2x³ sur [0, 1]."""
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _wendland(r: np.ndarray) -> np.ndarray:
    """Noyau à support compact de Wendland C² : (1 − r)⁴ (4r + 1) pour r < 1, nul au-delà."""
    r = np.clip(r, 0.0, 1.0)
    return (1.0 - r) ** 4 * (4.0 * r + 1.0)


def _unitaire(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.maximum(n, 1e-300)


# ------------------------------------------------------------------------------------------------ lecture

@dataclass
class Primitive:
    maillage: int
    rang: int                 # indice de la primitive dans son maillage
    noeud: int
    brut: dict
    attributs: dict[str, np.ndarray]
    faces: np.ndarray
    decalage: int             # premier sommet dans la numérotation du rendu


@dataclass
class Modele:
    chemin: Path
    gltf: dict
    binaire: bytearray
    prims: list[Primitive]
    peau: int
    joints: list[int]                 # nœuds articulations de la peau
    ibm: np.ndarray                   # (J, 4, 4)
    parent: dict[int, int]            # nœud → parent
    diagonale: float
    limites: list[str] = field(default_factory=list)


def _parents(gltf: dict) -> dict[int, int]:
    parent = {}
    for i, n in enumerate(gltf.get("nodes", [])):
        for c in n.get("children", []):
            parent[int(c)] = i
    return parent


def lire(source: str | Path) -> Modele:
    """GLB skinné : primitives en triangles du maillage qui porte une peau, en pose de liaison (POSITION brute)."""
    from juge_3d.visage import lire_accesseur
    from monde import glb_lecture

    chemin = Path(source)
    gltf, binaire = glb_lecture.lire(chemin)
    if set(gltf.get("extensionsRequired", [])) & {"KHR_draco_mesh_compression", "EXT_meshopt_compression"}:
        raise Refus("géométrie compressée : non lue")
    if not gltf.get("skins"):
        raise Refus("aucune peau (skin) : le visage s'ajoute après le rig du corps")
    prims, decalage = [], 0
    peau = None
    for p in glb_lecture.primitives(gltf):
        brut = gltf["meshes"][p["maillage"]]["primitives"][p["primitive"]]
        if "POSITION" not in p["attributs"] or int(brut.get("mode", 4)) != 4:
            continue
        noeud = gltf["nodes"][p["noeud"]]
        attributs = {k: lire_accesseur(gltf, binaire, int(v)) for k, v in brut["attributes"].items()}
        n = len(attributs["POSITION"])
        if "indices" in brut:
            f = lire_accesseur(gltf, binaire, int(brut["indices"])).astype(np.int64).reshape(-1)
        else:
            f = np.arange(n, dtype=np.int64)
        f = f[: len(f) - len(f) % 3].reshape(-1, 3)
        prim = Primitive(p["maillage"], p["primitive"], p["noeud"], brut, attributs, f, decalage)
        decalage += n
        prims.append(prim)
        if noeud.get("skin") is not None and "JOINTS_0" in attributs:
            if peau is not None and peau != int(noeud["skin"]):
                pass                   # plusieurs peaux : le visage sera sur celle qui le porte (lue plus bas)
            peau = int(noeud["skin"]) if peau is None else peau
    if peau is None:
        raise Refus("aucune primitive skinnée en triangles")
    skin = gltf["skins"][peau]
    joints = [int(j) for j in skin["joints"]]
    if "inverseBindMatrices" in skin:
        ibm = lire_accesseur(gltf, binaire, int(skin["inverseBindMatrices"])).reshape(-1, 4, 4).transpose(0, 2, 1)
    else:
        ibm = np.tile(np.eye(4), (len(joints), 1, 1))
    tous = np.concatenate([p.attributs["POSITION"] for p in prims])
    diagonale = float(np.linalg.norm(np.ptp(tous, axis=0))) or 1.0
    return Modele(chemin, gltf, binaire, prims, peau, joints, ibm, _parents(gltf), diagonale)


def _skinnee(modele: Modele, prim: Primitive) -> bool:
    return modele.gltf["nodes"][prim.noeud].get("skin") == modele.peau and "JOINTS_0" in prim.attributs


# ------------------------------------------------------------------------------------------------ rendu et détection

def _modele_texture(modele: Modele):
    """Le modèle de `juge_3d.rendu` (textures, coordonnées), placé en pose de liaison (positions brutes)."""
    from juge_3d import rendu

    mt = rendu.charger(modele.chemin)
    brutes = np.concatenate([p.attributs["POSITION"] for p in modele.prims])
    if len(brutes) != len(mt.sommets):
        raise Refus("le rendu et la lecture ne voient pas les mêmes sommets (%d contre %d)"
                    % (len(mt.sommets), len(brutes)))
    mt.sommets = brutes
    for p in modele.prims:
        if not _skinnee(modele, p):
            # Primitive non skinnée : elle reste à sa place du monde (repère du nœud).
            from monde import glb_lecture
            m = glb_lecture.matrices_monde(modele.gltf)[p.noeud]
            sl = slice(p.decalage, p.decalage + len(p.attributs["POSITION"]))
            mt.sommets[sl] = p.attributs["POSITION"] @ m[:3, :3].T + m[:3, 3]
    mt._servis = mt._centre = mt._rayon = None
    return mt


def _sous_modele(mt, faces_globales: np.ndarray):
    """Le même modèle réduit à quelques faces (le cadre du rendu suit ces faces)."""
    import dataclasses

    return dataclasses.replace(mt, faces=mt.faces[faces_globales], piece=mt.piece[faces_globales], _servis=None,
                               _centre=None, _rayon=None, _pyramides=mt._pyramides)


@dataclass
class Vue:
    rendu: Any
    image: np.ndarray            # BGR uint8, éclairée par un phare
    faces: np.ndarray            # rang global de chaque face du sous-modèle rendu
    position: np.ndarray         # direction de la caméra (depuis le centre)


def _vue(mt, position: np.ndarray, resolution: int, faces: np.ndarray | None = None) -> Vue:
    from juge_3d import rendu

    sous = mt if faces is None else _sous_modele(mt, faces)
    r = rendu.rendre(sous, position, "Y", resolution)
    albedo = np.nan_to_num(r.albedo, nan=0.5)
    # Phare sur la caméra : le relief se lit même sur une texture unie (définition d'un éclairage frontal).
    eclairage = np.clip(-(np.nan_to_num(r.normale) @ r.camera["regard"]), 0.0, 1.0)
    rgb = rendu.lineaire_vers_srgb(np.clip(albedo * (0.35 + 0.65 * eclairage[..., None]), 0, 1))
    image = np.rint(rgb * 255).astype(np.uint8)
    image[~r.couverture] = 127
    return Vue(r, image[..., ::-1].copy(), np.arange(len(mt.faces)) if faces is None else faces,
               np.asarray(position, dtype=np.float64))


def _yunet(image: np.ndarray) -> list[tuple[float, np.ndarray, np.ndarray]]:
    """Détections (score, boîte x y w h, cinq repères (5, 2)) en pixels de l'image."""
    import cv2

    if not MODELE_YUNET.is_file():
        raise Refus("détecteur de visage absent (%s) : aucun téléchargement n'est fait ici" % MODELE_YUNET)
    h, w = image.shape[:2]
    sorties = []
    for echelle in (1.0, 2.0, 0.5):
        if max(h, w) * echelle > YUNET_COTE_MAX or min(h, w) * echelle < 64:
            continue
        travail = image if echelle == 1.0 else cv2.resize(
            image, None, fx=echelle, fy=echelle, interpolation=cv2.INTER_CUBIC if echelle > 1 else cv2.INTER_AREA)
        hh, ww = travail.shape[:2]
        det = cv2.FaceDetectorYN.create(str(MODELE_YUNET), "", (ww, hh), SCORE_VISAGE, 0.3, 5000)
        _, faces = det.detect(np.ascontiguousarray(travail))
        for f in (faces if faces is not None else []):
            sorties.append((float(f[14]), np.asarray(f[:4], float) / echelle,
                            np.asarray(f[4:14], float).reshape(5, 2) / echelle))
        if sorties and max(s[0] for s in sorties) >= 0.9:
            break
    return sorted(sorties, key=lambda s: -s[0])


def _point(vue: Vue, x: float, y: float, rayon_px: int = 6) -> np.ndarray | None:
    """Point de surface vu au pixel (x, y) (centre de pixel le plus proche couvert, à moins de `rayon_px`)."""
    r = vue.rendu
    h, w = r.couverture.shape
    c0, l0 = int(round(x)), int(round(y))
    meilleur = None
    for d in range(rayon_px + 1):
        ys, xs = np.mgrid[max(0, l0 - d):min(h, l0 + d + 1), max(0, c0 - d):min(w, c0 + d + 1)]
        ok = r.couverture[ys, xs]
        if ok.any():
            dist = (xs[ok] - x) ** 2 + (ys[ok] - y) ** 2
            k = int(np.argmin(dist))
            meilleur = (float(xs[ok][k]), float(ys[ok][k]))
            break
    if meilleur is None:
        return None
    return _pixel_vers_monde(r, np.array([meilleur[0]]), np.array([meilleur[1]]),
                             np.array([r.profondeur[int(meilleur[1]), int(meilleur[0])]]))[0]


def _pixel_vers_monde(r, x: np.ndarray, y: np.ndarray, profondeur: np.ndarray) -> np.ndarray:
    cam = r.camera
    c = 0.5 * (cam["resolution"] - 1)
    tp = cam["taille_pixel"]
    return (cam["centre_image"][None] + ((x - c) * tp)[:, None] * cam["droite"][None]
            - ((y - c) * tp)[:, None] * cam["haut"][None] + profondeur[:, None] * cam["regard"][None])


def _monde_vers_pixel(r, p: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    cam = r.camera
    c = 0.5 * (cam["resolution"] - 1)
    tp = cam["taille_pixel"]
    d = p - cam["centre_image"][None]
    return c + d @ cam["droite"] / tp, c - d @ cam["haut"] / tp, d @ cam["regard"]


@dataclass
class Visage:
    """Repères 3D et repère du visage : X vers la gauche du sujet, Y haut, Z avant (hors du visage)."""

    oeil_g: np.ndarray
    oeil_d: np.ndarray
    nez: np.ndarray
    bouche_g: np.ndarray
    bouche_d: np.ndarray
    gauche: np.ndarray
    haut: np.ndarray
    avant: np.ndarray
    iod: float
    score: float
    vue: Vue | None = None
    reperes_px: np.ndarray | None = None     # (5, 2) dans la vue de face : oeil_d, oeil_g, nez, bouche_d, bouche_g
    recoupement: dict[str, Any] = field(default_factory=dict)
    faces_tete: np.ndarray | None = None     # faces (numérotation du rendu) de la boule qui contient la tête

    @property
    def largeur_bouche(self) -> float:
        return float(np.linalg.norm(self.bouche_g - self.bouche_d))


def visage_depuis_reperes(points: dict[str, Any], avant_camera: np.ndarray | None = None, score: float = 1.0
                          ) -> Visage:
    """Repère du visage depuis cinq points 3D (oeil_g, oeil_d, nez, bouche_g, bouche_d) ; `avant_camera` lève
    l'ambiguïté gauche/droite (direction vers laquelle le visage regarde, vers la caméra)."""
    p = {k: np.asarray(points[k], dtype=np.float64) for k in ("oeil_g", "oeil_d", "nez", "bouche_g", "bouche_d")}
    yeux, bouche = 0.5 * (p["oeil_g"] + p["oeil_d"]), 0.5 * (p["bouche_g"] + p["bouche_d"])
    lateral = _unitaire(p["oeil_g"] - p["oeil_d"])
    haut = yeux - bouche
    haut = _unitaire(haut - (haut @ lateral) * lateral)
    avant = np.cross(lateral, haut)
    if avant_camera is not None and avant @ avant_camera < 0:
        # Les deux yeux étaient permutés : la gauche du sujet est l'autre côté.
        p["oeil_g"], p["oeil_d"], p["bouche_g"], p["bouche_d"] = p["oeil_d"], p["oeil_g"], p["bouche_d"], p["bouche_g"]
        lateral, avant = -lateral, -avant
    return Visage(p["oeil_g"], p["oeil_d"], p["nez"], p["bouche_g"], p["bouche_d"], lateral, haut, avant,
                  float(np.linalg.norm(p["oeil_g"] - p["oeil_d"])), score)


def _visage_de_la_vue(vue: Vue, det) -> Visage | None:
    score, _, rep = det
    pts = [_point(vue, x, y) for x, y in rep]
    if any(q is None for q in pts):
        return None
    oeil_d, oeil_g, nez, bouche_d, bouche_g = pts
    v = visage_depuis_reperes({"oeil_g": oeil_g, "oeil_d": oeil_d, "nez": nez, "bouche_g": bouche_g,
                               "bouche_d": bouche_d}, avant_camera=-vue.rendu.camera["regard"], score=score)
    rep = np.asarray(rep, dtype=np.float64)
    if not np.allclose(v.oeil_g, oeil_g):
        rep = rep[[1, 0, 2, 4, 3]]           # gauche et droite permutées : les repères de l'image suivent le sujet
    v.vue, v.reperes_px = vue, rep
    return v


def _avant_par_la_surface(mt, visage: Visage, faces: np.ndarray) -> None:
    """Remplace l'avant estimé par les repères (biaisé : la bouche avance plus que les yeux) par la normale moyenne
    de la surface du visage, pondérée par l'aire, rendue orthogonale à l'axe latéral."""
    t = mt.sommets[mt.faces[faces]]
    c = t.mean(axis=1)
    centre = 0.2 * (visage.oeil_g + visage.oeil_d + visage.nez + visage.bouche_g + visage.bouche_d)
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    proche = np.linalg.norm(c - centre, axis=1) < 0.6 * visage.iod
    if proche.sum() < 20:
        return
    n = n[proche]
    n = np.where((n @ visage.avant)[:, None] < 0, -n, n)       # enroulement incohérent : l'orientation ne compte pas
    moyenne = n.sum(axis=0)
    moyenne -= (moyenne @ visage.gauche) * visage.gauche
    if np.linalg.norm(moyenne) < 1e-12:
        return
    visage.avant = _unitaire(moyenne)
    visage.haut = np.cross(visage.avant, visage.gauche)


def _faces_de_la_tete(mt, centre: np.ndarray, rayon: float) -> np.ndarray:
    c = mt.sommets[mt.faces].mean(axis=1)
    return np.flatnonzero(np.linalg.norm(c - centre, axis=1) < rayon)


def localiser(modele: Modele, mt=None, journal: list[str] | None = None) -> Visage:
    """Cherche un visage sur le modèle rendu (tour d'horizon), puis le relit de face sur la tête seule."""
    journal = journal if journal is not None else []
    mt = mt if mt is not None else _modele_texture(modele)
    meilleure = None
    for elevation in ELEVATIONS_DEG:
        for azimut in np.arange(0.0, 360.0, PAS_AZIMUT_DEG):
            a, e = np.radians(azimut), np.radians(elevation)
            position = np.array([np.sin(a) * np.cos(e), np.sin(e), np.cos(a) * np.cos(e)])
            vue = _vue(mt, position, RESOLUTION_RECHERCHE)
            dets = _yunet(vue.image)
            if dets and (meilleure is None or dets[0][0] > meilleure[1][0]):
                meilleure = (vue, dets[0])
            if meilleure is not None and meilleure[1][0] >= 0.9:
                break                                   # détection franche : le gros plan la remettra de face
        if meilleure is not None:
            break
    if meilleure is None:
        raise Refus("aucun visage détecté sur le modèle (tour d'horizon à %s° d'élévation, score ≥ %.2f) : le "
                    "sujet n'a pas de visage lisible, aucun visage n'est inventé" % (list(ELEVATIONS_DEG), SCORE_VISAGE))
    vue, det = meilleure
    journal.append("visage détecté (score %.3f) depuis la direction %s" % (det[0], np.round(vue.position, 3).tolist()))
    x, y, w, h = det[1]
    centre = _point(vue, x + w / 2, y + h / 2, rayon_px=int(max(w, h)))
    if centre is None:
        raise Refus("la boîte du visage ne touche pas la surface")
    rayon = 1.3 * max(w, h) * vue.rendu.camera["taille_pixel"]
    faces = _faces_de_la_tete(mt, centre, rayon)
    visage = _visage_de_la_vue(vue, det)
    position = vue.position
    for _ in range(ITERATIONS_FACE):
        if visage is not None:
            position = visage.avant
        vue = _vue(mt, position, RESOLUTION_VISAGE, faces)
        dets = _yunet(vue.image)
        if not dets:
            break
        nouveau = _visage_de_la_vue(vue, dets[0])
        if nouveau is None:
            break
        _avant_par_la_surface(mt, nouveau, faces)
        visage = nouveau
    if visage is None or visage.vue is None or visage.vue.image.shape[0] != RESOLUTION_VISAGE:
        raise Refus("le visage n'est plus détecté sur le gros plan de la tête")
    # Dernière vue strictement de face, pour l'analyse de l'image (fente, yeux).
    vue = _vue(mt, visage.avant, RESOLUTION_VISAGE, faces)
    dets = _yunet(vue.image)
    if dets:
        refait = _visage_de_la_vue(vue, dets[0])
        if refait is not None:
            _avant_par_la_surface(mt, refait, faces)
            visage = refait
    visage.faces_tete = faces
    visage.recoupement = recouper(mt, visage, faces)
    journal.append("recoupement géométrique : %s" % json.dumps(visage.recoupement, ensure_ascii=False))
    return visage


def recouper(mt, visage: Visage, faces: np.ndarray) -> dict[str, Any]:
    """Symétrie miroir de la surface du visage, nez sur le plan sagittal, commissures en miroir, relief des orbites."""
    from scipy.spatial import cKDTree

    sommets = np.unique(mt.faces[faces].reshape(-1))
    p = mt.sommets[sommets]
    origine = 0.25 * (visage.oeil_g + visage.oeil_d + visage.bouche_g + visage.bouche_d)
    g, iod = visage.gauche, visage.iod
    rel = p - origine
    # Surface du visage : devant le centre de la tête, à moins d'une IOD et demie du centre des repères.
    face = (rel @ visage.avant > -0.5 * iod) & (np.linalg.norm(rel, axis=1) < 1.5 * iod)
    q = p[face]
    if len(q) < 50:
        return {"mesurable": False, "motif": "trop peu de sommets sur le visage"}
    miroir = q - 2.0 * ((q - origine) @ g)[:, None] * g[None]
    d, _ = cKDTree(q).query(miroir)
    nez_hors_plan = abs((visage.nez - origine) @ g) / iod
    m_bouche = visage.bouche_d - 2.0 * ((visage.bouche_d - origine) @ g) * g
    orbites = []
    for oeil in (visage.oeil_g, visage.oeil_d):
        r = np.linalg.norm(q - oeil, axis=1)
        anneau = (r > 0.2 * iod) & (r < 0.35 * iod)
        centre = r < 0.08 * iod
        if anneau.any() and centre.any():
            orbites.append(float(((q[anneau] - oeil) @ visage.avant).mean() - ((q[centre] - oeil) @ visage.avant).mean())
                           / iod)
    rapport = {"mesurable": True, "ecart_miroir_median_iod": _r(float(np.median(d)) / iod, 4),
               "nez_hors_plan_iod": _r(nez_hors_plan, 4),
               "commissures_hors_miroir_iod": _r(float(np.linalg.norm(m_bouche - visage.bouche_g)) / iod, 4),
               "creux_orbites_iod": [_r(o, 4) for o in orbites],
               "seuils": {"ecart_miroir_median_iod": SYMETRIE_MAX_IOD, "nez_hors_plan_iod": NEZ_HORS_PLAN_MAX_IOD}}
    rapport["tient"] = bool(rapport["ecart_miroir_median_iod"] <= SYMETRIE_MAX_IOD
                            and nez_hors_plan <= NEZ_HORS_PLAN_MAX_IOD)
    return rapport


# ------------------------------------------------------------------------------------------------ analyse de l'image

def _luminance(vue: Vue) -> np.ndarray:
    """Luminance de l'albédo linéaire (Rec. 709), NaN hors de l'objet."""
    a = vue.rendu.albedo
    lum = a[..., 0] * 0.2126 + a[..., 1] * 0.7152 + a[..., 2] * 0.0722
    return np.where(vue.rendu.couverture, lum, np.nan)


def _echantillon(champ: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Lecture bilinéaire d'un champ (H, W) aux positions (x, y), NaN propagés."""
    h, w = champ.shape
    x = np.clip(x, 0, w - 1.001)
    y = np.clip(y, 0, h - 1.001)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - x0, y - y0
    return ((1 - fx) * (1 - fy) * champ[y0, x0] + fx * (1 - fy) * champ[y0, x0 + 1]
            + (1 - fx) * fy * champ[y0 + 1, x0] + fx * fy * champ[y0 + 1, x0 + 1])


@dataclass
class Fente:
    px: np.ndarray            # (K, 2) chemin dans l'image de face, d'une commissure à l'autre (droite → gauche)
    points: np.ndarray        # (K, 3) points de surface
    contraste: float          # assombrissement relatif de la fente par rapport aux lèvres voisines
    sillon: float             # creux de profondeur moyen le long de la fente, en largeurs de bouche
    largeur: float            # longueur commissure-commissure (monde)


def fente_labiale(visage: Visage) -> Fente:
    """Chemin le plus sombre et le plus creux entre les commissures (programmation dynamique à pente bornée)."""
    vue = visage.vue
    r = vue.rendu
    rep = visage.reperes_px
    a, b = rep[3], rep[4]                                   # commissure droite du sujet, puis gauche
    longueur_px = float(np.linalg.norm(b - a))
    if longueur_px < 8:
        raise Refus("bouche trop petite dans le gros plan (%.1f px)" % longueur_px)
    k = max(16, int(round(longueur_px)))                    # une colonne par pixel
    t = np.linspace(0.0, 1.0, k)
    axe = (b - a) / longueur_px
    normale = np.array([-axe[1], axe[0]])
    if normale[1] < 0:
        normale = -normale                                  # vers le bas de l'image
    demi = DEMI_FENETRE_FENTE * longueur_px
    s = np.arange(-demi, demi + 0.5, 0.5)
    base = a[None] + t[:, None] * (b - a)[None]
    xs = base[:, None, 0] + s[None, :] * normale[0]
    ys = base[:, None, 1] + s[None, :] * normale[1]
    lum = _echantillon(_luminance(vue), xs, ys)
    prof = np.where(r.couverture, r.profondeur, np.nan)
    pas = max(1.0, 0.05 * longueur_px)
    p0 = _echantillon(prof, xs, ys)
    p_haut = _echantillon(prof, xs - pas * normale[0], ys - pas * normale[1])
    p_bas = _echantillon(prof, xs + pas * normale[0], ys + pas * normale[1])
    sillon = p0 - 0.5 * (p_haut + p_bas)                    # > 0 : plus loin que ses voisins, un creux
    if np.isnan(lum).mean() > 0.5:
        raise Refus("la bouche n'est pas couverte par le rendu de face")

    def reduit(c: np.ndarray) -> np.ndarray:
        med = np.nanmedian(c)
        mad = np.nanmedian(np.abs(c - med)) * 1.4826
        return np.nan_to_num((c - med) / max(mad, 1e-12), nan=0.0)

    cout = reduit(lum) - reduit(sillon)
    # Programmation dynamique : la fente monte ou descend d'au plus PENTE_FENTE_MAX pixel par colonne.
    saut = int(round(PENTE_FENTE_MAX / 0.5))
    n = len(s)
    total = cout[0].copy()
    retour = np.zeros((k, n), dtype=np.int64)
    for i in range(1, k):
        meilleur = np.full(n, np.inf)
        arg = np.zeros(n, dtype=np.int64)
        for d in range(-saut, saut + 1):
            precedent = np.full(n, np.inf)
            if d >= 0:
                precedent[d:] = total[:n - d] if d else total
            else:
                precedent[:d] = total[-d:]
            mieux = precedent < meilleur
            meilleur[mieux] = precedent[mieux]
            arg[mieux] = (np.arange(n) - d)[mieux]
        total = meilleur + cout[i]
        retour[i] = arg
    chemin = np.zeros(k, dtype=np.int64)
    chemin[-1] = int(np.argmin(total))
    for i in range(k - 1, 0, -1):
        chemin[i - 1] = retour[i, chemin[i]]
    px = base + s[chemin][:, None] * normale[None]
    sur = lum[np.arange(k), chemin]
    autour = np.abs(s[None, :] - s[chemin][:, None]) > max(2.0, 0.08 * longueur_px)
    voisin = np.nanmedian(np.where(autour, lum, np.nan), axis=1)
    contraste = float(np.nanmedian((voisin - sur) / np.maximum(voisin, 1e-6)))
    creux = float(np.nanmedian(sillon[np.arange(k), chemin])) / max(visage.largeur_bouche, 1e-12)
    if not (contraste >= CONTRASTE_FENTE_MIN or creux >= SILLON_FENTE_MIN):
        raise Refus("aucune fente labiale lisible entre les commissures (assombrissement %.3f < %.2f et sillon %.4f "
                    "< %.3f largeur de bouche)" % (contraste, CONTRASTE_FENTE_MIN, creux, SILLON_FENTE_MIN))
    profondeurs = _echantillon(prof, px[:, 0], px[:, 1])
    if np.isnan(profondeurs).any():
        bon = ~np.isnan(profondeurs)
        profondeurs = np.interp(np.arange(k), np.flatnonzero(bon), profondeurs[bon])
    points = _pixel_vers_monde(r, px[:, 0], px[:, 1], profondeurs)
    return Fente(px, points, contraste, creux, float(np.linalg.norm(points[-1] - points[0])))


def _lab(rgb_lineaire: np.ndarray) -> np.ndarray:
    """CIE L*a*b* (D65) d'un albédo linéaire."""
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = rgb_lineaire @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(np.maximum(xyz, 0)), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], axis=-1)


def _otsu(valeurs: np.ndarray) -> float:
    v = valeurs[np.isfinite(valeurs)]
    if len(v) < 8:
        return float("nan")
    hist, bords = np.histogram(v, bins=128)
    centres = 0.5 * (bords[1:] + bords[:-1])
    w0 = np.cumsum(hist)
    w1 = w0[-1] - w0
    m0 = np.cumsum(hist * centres) / np.maximum(w0, 1)
    m1 = (np.sum(hist * centres) - np.cumsum(hist * centres)) / np.maximum(w1, 1)
    inter = w0 * w1 * (m0 - m1) ** 2
    return float(centres[int(np.argmax(inter))])


def masque_oeil(visage: Visage, cote: str) -> tuple[np.ndarray, dict[str, Any]]:
    """Zone peinte d'un œil dans l'image de face : pixels qui s'écartent de la peau des joues (seuil d'Otsu),
    composante qui contient le repère, trous bouchés. Lève Refus si la zone n'est pas un œil délimité."""
    import cv2
    from scipy import ndimage

    vue = visage.vue
    r = vue.rendu
    rep = visage.reperes_px
    i_oeil, i_bouche = (1, 4) if cote == "gauche" else (0, 3)
    oeil, bouche = rep[i_oeil], rep[i_bouche]
    iod_px = float(np.linalg.norm(rep[0] - rep[1]))
    h, w = r.couverture.shape
    yy, xx = np.mgrid[0:h, 0:w]
    lab = _lab(np.nan_to_num(r.albedo, nan=0.0))
    joue = 0.5 * (oeil + bouche)
    zone_joue = ((xx - joue[0]) ** 2 + (yy - joue[1]) ** 2 < (0.12 * iod_px) ** 2) & r.albedo_connu
    if zone_joue.sum() < 10:
        raise Refus("peau de la joue %s non lisible" % cote)
    peau = np.median(lab[zone_joue], axis=0)
    ecart = np.linalg.norm(lab - peau, axis=-1)
    demi = DEMI_FENETRE_OEIL_IOD * iod_px
    fenetre = (np.abs(xx - oeil[0]) < demi) & (np.abs(yy - oeil[1]) < demi) & r.albedo_connu
    seuil = _otsu(ecart[fenetre])
    if not np.isfinite(seuil):
        raise Refus("œil %s : fenêtre vide" % cote)
    masque = fenetre & (ecart > seuil)
    masque = ndimage.binary_closing(masque, iterations=2)
    etiquettes, nombre = ndimage.label(masque)
    if nombre == 0:
        raise Refus("œil %s : aucune zone peinte distincte de la peau" % cote)
    proche = (xx - oeil[0]) ** 2 + (yy - oeil[1]) ** 2 < (0.1 * iod_px) ** 2
    comptes = np.bincount(etiquettes[proche & masque], minlength=nombre + 1)
    comptes[0] = 0
    if comptes.max() == 0:
        raise Refus("œil %s : le repère ne tombe sur aucune zone peinte" % cote)
    zone = ndimage.binary_fill_holes(etiquettes == int(np.argmax(comptes)))
    zone = ndimage.binary_opening(zone, iterations=1)
    aire = float(zone.sum()) / iod_px ** 2
    ys, xs = np.nonzero(zone)
    bord_fenetre = (np.abs(xs - oeil[0]) >= demi - 1.5).mean() + (np.abs(ys - oeil[1]) >= demi - 1.5).mean()
    info = {"aire_iod2": _r(aire, 4), "seuil_otsu_dE": _r(seuil, 2), "peau_lab": [_r(v, 2) for v in peau],
            "contact_fenetre": _r(bord_fenetre, 4)}
    if aire < OEIL_AIRE_MIN_IOD2:
        raise Refus("œil %s : zone peinte trop petite (%.4f IOD²)" % (cote, aire))
    if bord_fenetre > 0.05:
        raise Refus("œil %s : la zone peinte déborde de sa fenêtre (cheveux ou sourcil confondus avec l'œil)" % cote)
    info["boite_px"] = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]
    del cv2
    return zone, info


# ------------------------------------------------------------------------------------------------ surface

def _grappes(points: np.ndarray, tolerance: float) -> np.ndarray:
    """Identifiant de grappe de chaque point : points à moins de `tolerance` (distance réelle, en chaîne)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    paires = cKDTree(points).query_pairs(tolerance, output_type="ndarray")
    n = len(points)
    if len(paires) == 0:
        return np.arange(n)
    g = coo_matrix((np.ones(len(paires)), (paires[:, 0], paires[:, 1])), shape=(n, n))
    return connected_components(g, directed=False)[1]


class Surface:
    """Graphe des arêtes d'une primitive, sommets soudés (les coutures UV ne coupent pas les distances)."""

    def __init__(self, positions: np.ndarray, faces: np.ndarray, tolerance: float, zone: np.ndarray | None = None):
        from scipy.sparse import coo_matrix

        if zone is None:
            self.grappe = _grappes(positions, tolerance)
        else:
            # Hors de la zone, chaque sommet est sa propre grappe (il n'entre dans aucune face du graphe).
            self.grappe = np.arange(len(positions)) + len(positions)
            k = np.flatnonzero(zone)
            self.grappe[k] = k[_grappes(positions[k], tolerance)]
        _, self.soude = np.unique(self.grappe, return_inverse=True)
        self.n = int(self.soude.max()) + 1
        p = np.zeros((self.n, 3))
        p[self.soude] = positions
        self.positions = p
        f = self.soude[faces]
        if zone is not None:
            f = f[zone[faces].all(axis=1)]
        a = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
        a = a[a[:, 0] != a[:, 1]]
        a = np.unique(np.sort(a, axis=1), axis=0)
        longueur = np.linalg.norm(p[a[:, 0]] - p[a[:, 1]], axis=1)
        longueur = np.maximum(longueur, 1e-12)
        self.aretes = a
        self.graphe = coo_matrix((np.concatenate([longueur, longueur]), (np.concatenate([a[:, 0], a[:, 1]]),
                                                                         np.concatenate([a[:, 1], a[:, 0]]))),
                                 shape=(self.n, self.n)).tocsr()

    def distance(self, sources_brutes: np.ndarray, limite: float = np.inf) -> np.ndarray:
        """Distance le long de la surface depuis un ensemble de sommets (numérotation brute), par sommet brut."""
        from scipy.sparse.csgraph import dijkstra

        s = np.unique(self.soude[np.asarray(sources_brutes, dtype=np.int64)])
        if len(s) == 0:
            return np.full(len(self.soude), np.inf)
        d = dijkstra(self.graphe, directed=False, indices=s, min_only=True, limit=limite)
        return d[self.soude]


def _normales_sommets(p: np.ndarray, f: np.ndarray, soude: np.ndarray | None = None) -> np.ndarray:
    """Normales de sommets pondérées par l'aire (moyennées sur les sommets confondus si `soude`)."""
    n = np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]])
    cle = f if soude is None else soude[f]
    taille = len(p) if soude is None else int(soude.max()) + 1
    acc = np.zeros((taille, 3))
    for k in range(3):
        np.add.at(acc, cle[:, k], n)
    acc = _unitaire(acc)
    return acc if soude is None else acc[soude]


def _quatre(indices: np.ndarray, poids: np.ndarray, maximum: int = 4) -> tuple[np.ndarray, np.ndarray]:
    """Garde les `maximum` plus fortes influences de chaque sommet, diminuées de la suivante (la troncature ne crée
    aucune marche : une influence qui passe au rang suivant vaut zéro), puis renormalise. Fusionne les doublons."""
    n, k = indices.shape
    # Fusion des doublons d'articulation dans une même ligne.
    ordre = np.argsort(indices, axis=1, kind="stable")
    i_t = np.take_along_axis(indices, ordre, axis=1)
    w_t = np.take_along_axis(poids, ordre, axis=1)
    for c in range(1, k):
        meme = i_t[:, c] == i_t[:, c - 1]
        w_t[meme, c] += w_t[meme, c - 1]
        w_t[meme, c - 1] = 0.0
    ordre = np.argsort(-w_t, axis=1, kind="stable")
    i_t = np.take_along_axis(i_t, ordre, axis=1)
    w_t = np.take_along_axis(w_t, ordre, axis=1)
    if k > maximum:
        cinquieme = w_t[:, maximum:maximum + 1]
        w_t = np.maximum(w_t[:, :maximum] - cinquieme, 0.0)
        i_t = i_t[:, :maximum]
    s = w_t.sum(axis=1, keepdims=True)
    w_t = np.where(s > 0, w_t / np.where(s > 0, s, 1.0), 0.0)
    if w_t.shape[1] < maximum:
        w_t = np.pad(w_t, ((0, 0), (0, maximum - w_t.shape[1])))
        i_t = np.pad(i_t, ((0, 0), (0, maximum - i_t.shape[1])))
    i_t = np.where(w_t > 0, i_t, 0)
    return i_t.astype(np.int64), w_t


def _rotation(axe: np.ndarray, angle: float) -> np.ndarray:
    axe = _unitaire(np.asarray(axe, dtype=np.float64))
    x, y, z = axe
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
                     [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
                     [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)]])


def _rayons(faces_tri: np.ndarray, origines: np.ndarray, directions: np.ndarray) -> np.ndarray:
    """Distance au premier triangle touché par chaque rayon (inf sinon) : hiérarchie de boîtes et Möller-Trumbore
    (`lancer_rayons`), en mémoire O(triangles + rayons). `trimesh.ray` sans Embree testait d'un coup tous les
    couples rayon × triangle candidat et dépassait 10 Go pour l'occultation de la cavité buccale."""
    import lancer_rayons

    return lancer_rayons.premier_impact(faces_tri, origines, directions)


# ------------------------------------------------------------------------------------------------ chantier

@dataclass
class NouvellePrimitive:
    nom: str
    positions: np.ndarray
    faces: np.ndarray
    normales: np.ndarray
    joints: np.ndarray                 # (n, 4) indices dans la peau
    poids: np.ndarray                  # (n, 4)
    uv: np.ndarray | None = None
    materiau: int | dict | None = None # indice existant, ou matériau à ajouter {"materiau": dict, "image": png}
    tangentes: np.ndarray | None = None


@dataclass
class Chantier:
    modele: Modele
    i_fp: int
    positions: np.ndarray
    attributs: dict[str, np.ndarray]   # attributs bruts de la primitive du visage (hors POSITION, JOINTS, WEIGHTS)
    faces: np.ndarray
    joints: np.ndarray                 # (n, 4) indices dans la liste des articulations de la peau
    poids: np.ndarray                  # (n, 4)
    visage: Visage
    j_tete: int                        # indice dans la peau
    nouvelles: list[NouvellePrimitive] = field(default_factory=list)
    articulations: list[dict] = field(default_factory=list)   # {"nom", "monde": 4×4 de liaison}
    cibles: dict[str, dict[str, np.ndarray]] = field(default_factory=dict)  # nom → {primitive: déplacements}
    rapport: dict[str, Any] = field(default_factory=dict)

    @property
    def fp(self) -> Primitive:
        return self.modele.prims[self.i_fp]

    @property
    def tolerance(self) -> float:
        return SOUDURE_RELATIVE * self.modele.diagonale

    def dupliquer(self, sommets: np.ndarray) -> np.ndarray:
        """Ajoute une copie de chaque sommet (tous attributs) ; rend les nouveaux indices."""
        sommets = np.asarray(sommets, dtype=np.int64)
        debut = len(self.positions)
        self.positions = np.concatenate([self.positions, self.positions[sommets]])
        self.joints = np.concatenate([self.joints, self.joints[sommets]])
        self.poids = np.concatenate([self.poids, self.poids[sommets]])
        for k in list(self.attributs):
            self.attributs[k] = np.concatenate([self.attributs[k], self.attributs[k][sommets]])
        return np.arange(debut, debut + len(sommets))

    def poids_dans_la_peau(self, j: int) -> np.ndarray:
        return np.where(self.joints == j, self.poids, 0.0).sum(axis=1)


def _chantier(modele: Modele, visage: Visage, mt) -> Chantier:
    """La primitive qui porte le visage (celle des faces vues aux repères) et l'articulation de la tête."""
    vue = visage.vue
    r = vue.rendu
    rangs = []
    for x, y in visage.reperes_px:
        f = r.face[int(np.clip(round(y), 0, r.face.shape[0] - 1)), int(np.clip(round(x), 0, r.face.shape[1] - 1))]
        if f >= 0:
            rangs.append(int(mt.piece[vue.faces[f]]))
    if not rangs:
        raise Refus("les repères ne tombent sur aucune face")
    rang = int(np.bincount(rangs).argmax())
    # Le rang du rendu suit l'ordre des primitives lues (mêmes règles d'exclusion).
    i_fp = rang
    fp = modele.prims[i_fp]
    if not _skinnee(modele, fp):
        raise Refus("la primitive du visage n'est pas skinnée")
    a = fp.attributs
    joints = a["JOINTS_0"].astype(np.int64)
    poids = a["WEIGHTS_0"].astype(np.float64)
    k = 1
    while "JOINTS_%d" % k in a and "WEIGHTS_%d" % k in a:
        joints = np.concatenate([joints, a["JOINTS_%d" % k].astype(np.int64)], axis=1)
        poids = np.concatenate([poids, a["WEIGHTS_%d" % k]], axis=1)
        k += 1
    joints, poids = _quatre(joints, poids)
    attributs = {c: v.astype(np.float64) for c, v in a.items()
                 if c != "POSITION" and not c.startswith("JOINTS_") and not c.startswith("WEIGHTS_")}
    ch = Chantier(modele, i_fp, a["POSITION"].astype(np.float64).copy(), attributs, fp.faces.copy(), joints, poids,
                  visage, -1)
    # Tête : l'articulation qui porte le poids des sommets proches des repères (la hiérarchie et les poids).
    reperes = np.stack([visage.oeil_g, visage.oeil_d, visage.nez, visage.bouche_g, visage.bouche_d])
    from scipy.spatial import cKDTree
    proches = cKDTree(ch.positions).query_ball_point(reperes, 0.3 * visage.iod)
    sel = np.unique(np.concatenate([np.asarray(p, dtype=np.int64) for p in proches]))
    if len(sel) == 0:
        raise Refus("aucun sommet de la primitive près des repères")
    total = np.zeros(len(modele.joints))
    np.add.at(total, ch.joints[sel].reshape(-1), ch.poids[sel].reshape(-1))
    ch.j_tete = int(np.argmax(total))
    ch.rapport["tete"] = {"articulation": modele.gltf["nodes"][modele.joints[ch.j_tete]].get("name"),
                          "noeud": modele.joints[ch.j_tete],
                          "part_du_poids_du_visage": _r(total[ch.j_tete] / max(total.sum(), 1e-12), 4)}
    return ch


# ------------------------------------------------------------------------------------------------ bouche

BANDE_COUPE = 0.15            # la coupe ne range que les faces à moins de 15 % de la largeur de bouche de la fente
#                               (hauteur d'une lèvre ≈ 15-20 % de la largeur de bouche) et de la même profondeur


@dataclass
class Coupe:
    haut: list[np.ndarray]     # par station : sommets (numérotation de la primitive) du bord supérieur
    bas: list[np.ndarray]      # par station : sommets du bord inférieur
    t: np.ndarray              # position de chaque station entre les commissures (0 → 1)
    coin_d: np.ndarray         # sommets de la commissure droite (fermée)
    coin_g: np.ndarray
    sommets_haut: np.ndarray   # tous les sommets du côté supérieur de la coupe
    sommets_bas: np.ndarray
    largeur: float


def _coordonnees_fente(fente: Fente, visage: Visage, points: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(t, hauteur, avancée) de points par rapport à la fente : t ∈ [0, 1] d'une commissure à l'autre."""
    s = fente.points
    x = (s - s[0]) @ visage.gauche
    x = np.maximum.accumulate(x)
    longueur = max(float(x[-1]), 1e-12)
    t = ((points - s[0]) @ visage.gauche) / longueur
    hs = np.interp(t, x / longueur, s @ visage.haut)
    av = np.interp(t, x / longueur, s @ visage.avant)
    return t, points @ visage.haut - hs, points @ visage.avant - av


def couper(ch: Chantier, fente: Fente) -> Coupe:
    v = ch.visage
    largeur = fente.largeur
    centres = ch.positions[ch.faces].mean(axis=1)
    t, hauteur, avance = _coordonnees_fente(fente, v, centres)
    zone = (t > 0) & (t < 1) & (np.abs(hauteur) < BANDE_COUPE * largeur) & (np.abs(avance) < BANDE_COUPE * largeur)
    haut, bas = zone & (hauteur > 0), zone & (hauteur <= 0)
    n = len(ch.positions)

    def utilise(masque: np.ndarray) -> np.ndarray:
        u = np.zeros(n, dtype=bool)
        u[ch.faces[masque].reshape(-1)] = True
        return u

    u_haut, u_bas, u_dehors = utilise(haut), utilise(bas), utilise(~zone)
    ligne = u_haut & u_bas
    ouvrir = ligne & ~u_dehors
    if ouvrir.sum() < 3:
        raise Refus("la coupe le long de la fente est vide (%d sommets) : maillage trop grossier aux lèvres"
                    % int(ouvrir.sum()))
    originaux = np.flatnonzero(ouvrir)
    copies = ch.dupliquer(originaux)
    remplace = np.arange(len(ch.positions))
    remplace[originaux] = copies
    ch.faces[bas] = remplace[ch.faces[bas]]
    # Écart de repos : chaque côté s'écarte d'un demi-écart, sommets confondus (coutures UV) compris.
    ecart = ECART_LEVRES_SOUDURES * ch.tolerance
    grappe = _grappes(ch.positions, ch.tolerance)
    n2 = len(ch.positions)
    u_haut2 = np.zeros(n2, bool)
    u_haut2[ch.faces[haut].reshape(-1)] = True
    u_bas2 = np.zeros(n2, bool)
    u_bas2[ch.faces[bas].reshape(-1)] = True
    concernees = np.isin(grappe, grappe[np.concatenate([originaux, copies])])
    vers_bas = concernees & u_bas2 & ~u_haut2
    vers_haut = concernees & u_haut2 & ~u_bas2
    ch.positions[vers_bas] -= 0.5 * ecart * v.haut
    ch.positions[vers_haut] += 0.5 * ecart * v.haut
    # Stations : une par grappe ouverte, ordonnées d'une commissure à l'autre.
    grappe = _grappes(ch.positions, ch.tolerance)
    t_s, _, _ = _coordonnees_fente(fente, v, ch.positions)
    stations_haut: dict[int, list[int]] = {}
    stations_bas: dict[int, list[int]] = {}
    for o, c in zip(originaux, copies):
        stations_haut.setdefault(int(grappe[o]), [])
        stations_bas.setdefault(int(grappe[o]), [])
    cle_haut = {int(grappe[o]): int(grappe[o]) for o in originaux}
    # Une station = la grappe de l'original ; ses membres du haut et du bas sont rangés par côté.
    for i in np.flatnonzero(vers_haut | np.isin(np.arange(n2), originaux)):
        g = int(grappe[i])
        if g in cle_haut:
            stations_haut[g].append(int(i))
    copie_vers_original = dict(zip(copies.tolist(), originaux.tolist()))
    for i in np.flatnonzero(vers_bas):
        o = copie_vers_original.get(int(i))
        g = int(grappe[o]) if o is not None else None
        if g is None:
            # Membre « bas » d'une couture UV : sa station est celle de l'original le plus proche.
            d = np.linalg.norm(ch.positions[originaux] - ch.positions[i], axis=1)
            g = int(grappe[originaux[int(np.argmin(d))]])
        stations_bas.setdefault(g, []).append(int(i))
    ordre = sorted(stations_haut, key=lambda g: float(np.mean(t_s[stations_haut[g]])))
    coins = np.flatnonzero(ligne & u_dehors)
    if len(coins) == 0:
        raise Refus("la coupe n'a pas de commissure fermée")
    coin_d = coins[t_s[coins] <= np.median(t_s[originaux])]
    coin_g = coins[t_s[coins] > np.median(t_s[originaux])]
    if len(coin_d) == 0 or len(coin_g) == 0:
        raise Refus("la coupe ne se referme pas aux deux commissures")
    coin_d = coin_d[[int(np.argmin(t_s[coin_d]))]]
    coin_g = coin_g[[int(np.argmax(t_s[coin_g]))]]
    ch.rapport["coupe"] = {"sommets_ouverts": int(len(originaux)), "stations": len(ordre),
                           "faces_haut": int(haut.sum()), "faces_bas": int(bas.sum()),
                           "ecart_repos_m": _r(ecart, 9), "largeur_bouche_m": _r(largeur, 6)}
    return Coupe([np.array(stations_haut[g]) for g in ordre], [np.array(stations_bas[g]) for g in ordre],
                 np.array([float(np.mean(t_s[stations_haut[g]])) for g in ordre]), coin_d, coin_g,
                 np.flatnonzero(vers_haut), np.flatnonzero(vers_bas), largeur)


# ------------------------------------------------------------------------------------------------ yeux

@dataclass
class Oeil:
    cote: str                  # "gauche" / "droite" (du sujet)
    centre: np.ndarray
    rayon: float
    bord: np.ndarray           # sommets de la peau au bord de l'ouverture
    haut: np.ndarray           # bord supérieur (paupière)
    bas: np.ndarray            # bord inférieur
    hauteur: float             # hauteur de l'ouverture
    largeur: float
    i_calotte: int = -1        # rang de la primitive de calotte dans `ch.nouvelles`
    i_sphere: int = -1
    articulation: int = -1     # rang dans `ch.articulations`


def _couche_visible(ch: Chantier, vue: Vue) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(visible, colonne, ligne) de chaque sommet de la primitive dans la vue de face."""
    r = vue.rendu
    col, lig, prof = _monde_vers_pixel(r, ch.positions)
    h, w = r.couverture.shape
    ci, li = np.rint(col).astype(int), np.rint(lig).astype(int)
    dedans = (ci >= 0) & (ci < w) & (li >= 0) & (li < h)
    visible = np.zeros(len(ch.positions), dtype=bool)
    k = np.flatnonzero(dedans)
    ok = r.couverture[li[k], ci[k]]
    k = k[ok]
    visible[k] = np.abs(prof[k] - r.profondeur[li[k], ci[k]]) < COUCHE_VISIBLE_PX * r.camera["taille_pixel"]
    return visible, ci, li


def _sphere_uv(rayon: float, centre: np.ndarray, axes: np.ndarray, paralleles: int, meridiens: int
               ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Sphère en parallèles × méridiens (pôles sur l'axe haut du visage) : positions, faces, normales."""
    th = np.linspace(0, np.pi, paralleles + 1)[1:-1]
    ph = np.linspace(0, 2 * np.pi, meridiens, endpoint=False)
    T, P = np.meshgrid(th, ph, indexing="ij")
    locale = np.stack([np.sin(T) * np.cos(P), np.cos(T), np.sin(T) * np.sin(P)], axis=-1).reshape(-1, 3)
    locale = np.concatenate([[[0, 1, 0]], locale, [[0, -1, 0]]])
    normales = locale @ axes                                  # axes : lignes gauche, haut, avant
    positions = centre + rayon * normales
    faces = []
    m = meridiens
    for j in range(m):
        faces.append([0, 1 + (j + 1) % m, 1 + j])
    for i in range(paralleles - 2):
        for j in range(m):
            a, b = 1 + i * m + j, 1 + i * m + (j + 1) % m
            c, d = a + m, b + m
            faces += [[a, b, d], [a, d, c]]
    bas = len(positions) - 1
    base = 1 + (paralleles - 2) * m
    for j in range(m):
        faces.append([bas, base + j, base + (j + 1) % m])
    faces = np.array(faces, dtype=np.int64)
    # Orientation vers l'extérieur.
    t = positions[faces]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    retourne = (n * (t.mean(axis=1) - centre)).sum(axis=1) < 0
    faces[retourne] = faces[retourne][:, ::-1]
    return positions, faces, normales


def _materiau_uni(ch: Chantier, couleur_lineaire: np.ndarray, nom: str, rugosite: float, metal: float) -> dict:
    base = copy.deepcopy(ch.modele.gltf["materials"][ch.fp.brut["material"]]) if ch.fp.brut.get("material") is not None \
        else {}
    pbr = {"baseColorFactor": [float(c) for c in couleur_lineaire[:3]] + [1.0], "roughnessFactor": float(rugosite),
           "metallicFactor": float(metal)}
    return {"name": nom, "pbrMetallicRoughness": pbr, "doubleSided": False,
            **({"extensions": {k: v for k, v in base.get("extensions", {}).items() if k in ("KHR_materials_ior",
                                                                                              "KHR_materials_specular")}}
               if base.get("extensions") else {})}


def _rugosite_et_metal(ch: Chantier, sommets: np.ndarray) -> tuple[float, float]:
    """Rugosité et métal du matériau du visage lus à ces sommets (texture métal-rugosité × facteurs)."""
    from monde import glb_lecture

    gltf = ch.modele.gltf
    mat = gltf["materials"][ch.fp.brut["material"]] if ch.fp.brut.get("material") is not None else {}
    pbr = mat.get("pbrMetallicRoughness", {})
    rug, met = float(pbr.get("roughnessFactor", 1.0)), float(pbr.get("metallicFactor", 1.0))
    info = pbr.get("metallicRoughnessTexture")
    cle = "TEXCOORD_%d" % (info or {}).get("texCoord", 0)
    if info is None or cle not in ch.attributs or len(sommets) == 0:
        return rug, met
    image = np.asarray(glb_lecture.image(gltf, ch.modele.binaire, int(info["index"])))
    uv = ch.attributs[cle][sommets]
    h, w = image.shape[:2]
    x = np.clip((np.mod(uv[:, 0], 1) * w).astype(int), 0, w - 1)
    y = np.clip((np.mod(uv[:, 1], 1) * h).astype(int), 0, h - 1)
    return rug * float(np.median(image[y, x, 1])) / 255.0, met * float(np.median(image[y, x, 2])) / 255.0


def creuser_oeil(ch: Chantier, zone: np.ndarray, cote: str, visible: np.ndarray, col: np.ndarray, lig: np.ndarray
                 ) -> Oeil:
    """Détache la zone peinte de l'œil en calotte d'un globe, loge le globe et creuse l'orbite."""
    from scipy import ndimage
    from scipy.sparse.csgraph import dijkstra

    v = ch.visage
    r = v.vue.rendu
    h, w = zone.shape
    dedans = np.zeros(len(ch.positions), dtype=bool)
    ok = visible & (col >= 0) & (col < w) & (lig >= 0) & (lig < h)
    erode = ndimage.binary_erosion(zone, iterations=1)
    dedans[ok] = erode[lig[ok], col[ok]]
    calotte = dedans[ch.faces].all(axis=1)
    if calotte.sum() < 8:
        raise Refus("œil %s : moins de 8 faces dans la zone peinte" % cote)
    utilise_cal = np.zeros(len(ch.positions), bool)
    utilise_cal[ch.faces[calotte].reshape(-1)] = True
    utilise_peau = np.zeros(len(ch.positions), bool)
    utilise_peau[ch.faces[~calotte].reshape(-1)] = True
    bord = np.flatnonzero(utilise_cal & utilise_peau)
    if len(bord) < 6:
        raise Refus("œil %s : bord d'ouverture introuvable" % cote)
    g, haut, avant = v.gauche, v.haut, v.avant
    b = ch.positions[bord]
    m = b.mean(axis=0)
    q = (b - m) - ((b - m) @ avant)[:, None] * avant
    largeur = float(np.ptp(q @ g))
    hauteur_ouv = float(np.ptp(q @ haut))
    rayon = 0.5 * largeur
    rho2 = float(np.mean((q ** 2).sum(axis=1)))
    profond = np.sqrt(max(rayon ** 2 - rho2, 0.0))
    centre = m - profond * avant
    jeu = JEU_GLOBE * rayon
    # Bord de la peau ramené sur la sphère (plus un jeu), déplacement éteint le long de la surface.
    deplacement_bord = centre + (rayon + jeu) * _unitaire(b - centre) - b
    surface = Surface(ch.positions, ch.faces[~calotte], ch.tolerance,
                      zone=np.linalg.norm(ch.positions - m, axis=1) < (2.0 + ANNEAU_ORBITE) * rayon)
    sources = np.unique(surface.soude[bord])
    d, _, origine = dijkstra(surface.graphe, directed=False, indices=sources, min_only=True,
                             return_predecessors=True, limit=ANNEAU_ORBITE * rayon)
    d, origine = d[surface.soude], origine[surface.soude]
    anneau = np.isfinite(d) & utilise_peau
    index_bord = {int(surface.soude[i]): k for k, i in enumerate(bord)}
    k_origine = np.array([index_bord.get(int(o), -1) for o in origine[anneau]])
    sel = np.flatnonzero(anneau)[k_origine >= 0]
    k_origine = k_origine[k_origine >= 0]
    poids = _wendland(d[sel] / (ANNEAU_ORBITE * rayon))
    ch.positions[sel] += poids[:, None] * deplacement_bord[k_origine]
    # Peau qui percerait le globe : repoussée juste au-dessus de lui (l'orbite est creusée).
    peau_proche = utilise_peau & (np.linalg.norm(ch.positions - centre, axis=1) < rayon + jeu)
    peau_proche &= (ch.positions - centre) @ avant > -rayon        # pas l'arrière du crâne
    ch.positions[peau_proche] = centre + (rayon + jeu) * _unitaire(ch.positions[peau_proche] - centre)
    # Calotte : sommets copiés, posés sur la sphère ; les faces quittent la peau.
    faces_cal = ch.faces[calotte]
    sommets_cal, inverse = np.unique(faces_cal.reshape(-1), return_inverse=True)
    p_cal = centre + rayon * _unitaire(ch.positions[sommets_cal] - centre)
    axes = np.stack([g, haut, avant])
    uv_cle = "TEXCOORD_0" if "TEXCOORD_0" in ch.attributs else None
    calotte_prim = NouvellePrimitive("oeil_%s_calotte" % cote, p_cal, inverse.reshape(-1, 3),
                                     _unitaire(p_cal - centre), np.zeros((len(p_cal), 4), np.int64),
                                     np.tile([1.0, 0, 0, 0], (len(p_cal), 1)),
                                     ch.attributs[uv_cle][sommets_cal][:, :2] if uv_cle else None,
                                     ch.fp.brut.get("material"),
                                     ch.attributs["TANGENT"][sommets_cal] if "TANGENT" in ch.attributs else None)
    ch.faces = ch.faces[~calotte]
    # Sphère du globe : couleur du blanc de l'œil (quartile le plus clair de la zone peinte, mesuré dans la vue).
    lab = _lab(np.nan_to_num(r.albedo, nan=0.0))
    pixels = zone & r.albedo_connu
    clair = lab[pixels][:, 0] >= np.quantile(lab[pixels][:, 0], 0.75)
    blanc = np.median(r.albedo[pixels][clair], axis=0)
    rug, met = _rugosite_et_metal(ch, sommets_cal)
    p_s, f_s, n_s = _sphere_uv(rayon * (1 - JEU_GLOBE), centre, axes, *POINTS_SPHERE)
    sphere = NouvellePrimitive("oeil_%s_globe" % cote, p_s, f_s, n_s, np.zeros((len(p_s), 4), np.int64),
                               np.tile([1.0, 0, 0, 0], (len(p_s), 1)), None,
                               {"materiau": _materiau_uni(ch, blanc, "blanc_de_l_oeil_%s" % cote, rug, met)})
    ch.nouvelles += [calotte_prim, sphere]
    # Bords supérieur et inférieur : de part et d'autre de la ligne des coins.
    x = q @ g
    i_d, i_g = int(np.argmin(x)), int(np.argmax(x))
    coin_d, coin_g = b[i_d], b[i_g]
    tt = np.clip(((b - coin_d) @ g) / max(float((coin_g - coin_d) @ g), 1e-12), 0, 1)
    ligne_coins = coin_d + tt[:, None] * (coin_g - coin_d)
    dessus = (b - ligne_coins) @ haut > 0
    oeil = Oeil(cote, centre, rayon, bord, bord[dessus], bord[~dessus], hauteur_ouv, largeur,
                i_calotte=len(ch.nouvelles) - 2, i_sphere=len(ch.nouvelles) - 1)
    monde = np.eye(4)
    monde[:3, :3] = axes.T
    monde[:3, 3] = centre
    nom_droite = "RightEye" if cote == "droite" else "LeftEye"
    ch.articulations.append({"nom": nom_droite, "monde": monde, "role": "oeil_" + cote})
    oeil.articulation = len(ch.articulations) - 1
    j = len(ch.modele.joints) + oeil.articulation        # les articulations ajoutées suivent celles de la peau
    calotte_prim.joints[:, 0] = j
    sphere.joints[:, 0] = j
    ch.rapport.setdefault("yeux", {})[cote] = {
        "faces_detachees": int(calotte.sum()), "rayon_m": _r(rayon, 6), "largeur_ouverture_m": _r(largeur, 6),
        "hauteur_ouverture_m": _r(hauteur_ouv, 6), "sommets_d_orbite_deplaces": int(len(sel)),
        "peau_repoussee": int(peau_proche.sum()), "blanc_lineaire": [_r(c, 4) for c in blanc]}
    return oeil


# ------------------------------------------------------------------------------------------------ mâchoire

def _triangles_de_la_tete(ch: Chantier, centre: np.ndarray, rayon: float) -> np.ndarray:
    """Triangles (F, 3, 3) de toutes les primitives à moins de `rayon` de `centre` (pose de liaison)."""
    tri = [ch.positions[ch.faces]]
    for i, p in enumerate(ch.modele.prims):
        if i != ch.i_fp:
            tri.append(p.attributs["POSITION"][p.faces])
    tri = np.concatenate(tri)
    garde = np.linalg.norm(tri.mean(axis=1) - centre, axis=1) < rayon
    return tri[garde]


def pivot_machoire(ch: Chantier) -> tuple[np.ndarray, dict[str, Any]]:
    """Articulation temporo-mandibulaire : plan sagittal, hauteur du nez, mi-profondeur de la tête mesurée par un
    rayon tiré du nez vers l'arrière (canon de Loomis)."""
    v = ch.visage
    origine_yeux = 0.5 * (v.oeil_g + v.oeil_d)
    tri = _triangles_de_la_tete(ch, origine_yeux, TETE_RAYON_IOD * v.iod)
    # « À la hauteur du nez » se lit dans le repère du crâne : le rayon de profondeur est perpendiculaire à l'axe
    # cou → tête du squelette quand il existe. L'avant du visage (normale moyenne de la surface entre les repères)
    # penche avec la place des traits sur la tête : 8° sur la tête construite du test, soit 15 mm de hauteur de pivot.
    axe, source_axe = _axe_du_crane(ch), "visage"
    regard = v.avant
    if axe is not None:
        plat = v.avant - (v.avant @ axe) * axe
        plat -= (plat @ v.gauche) * v.gauche
        if np.linalg.norm(plat) > 1e-9:
            regard, source_axe = _unitaire(plat), "squelette"
    depart = v.nez - 0.02 * v.iod * regard
    d = _rayons(tri, depart[None], -regard[None])[0]
    if not np.isfinite(d):
        raise Refus("aucune paroi derrière le nez : la profondeur de la tête n'est pas mesurable (surface ouverte)")
    arriere = depart - d * regard
    pivot = 0.5 * (v.nez + arriere)
    pivot -= ((pivot - origine_yeux) @ v.gauche) * v.gauche
    return pivot, {"profondeur_tete_m": _r(float(np.linalg.norm(v.nez - arriere)), 6),
                   "pivot_m": [_r(c, 6) for c in pivot], "axe_vertical": source_axe}


def _axe_du_crane(ch: Chantier) -> np.ndarray | None:
    """Axe vertical du crâne en pose de liaison : de l'articulation parente à celle de la tête (la hiérarchie, jamais
    un nom). Rendu seulement s'il est à moins de `AXE_CRANE_MAX_DEG` du haut du visage ; au-delà (cou couché d'un
    quadrupède, tête sans parent articulé) l'axe du visage est gardé."""
    m = ch.modele
    noeud = m.joints[ch.j_tete]
    parent = m.parent.get(noeud)
    if parent is None or parent not in m.joints:
        return None
    tete = np.linalg.inv(m.ibm[ch.j_tete])[:3, 3]
    cou = np.linalg.inv(m.ibm[m.joints.index(parent)])[:3, 3]
    axe = tete - cou
    if np.linalg.norm(axe) < 1e-9 * m.diagonale:
        return None
    axe = _unitaire(axe)
    if axe @ ch.visage.haut < np.cos(np.radians(AXE_CRANE_MAX_DEG)):
        return None
    return axe


def poids_machoire(ch: Chantier, coupe: Coupe, fente: Fente, pivot: np.ndarray) -> np.ndarray:
    """Part du poids de la tête que prend la mâchoire, par sommet de la primitive du visage."""
    v = ch.visage
    centre = fente.points.mean(axis=0)
    zone = np.linalg.norm(ch.positions - centre, axis=1) < 3.5 * v.iod
    surface = Surface(ch.positions, ch.faces, ch.tolerance, zone=zone)
    w_tete = ch.poids_dans_la_peau(ch.j_tete)
    mobile = np.zeros(len(ch.positions), bool)
    mobile[coupe.sommets_bas] = True
    for s in coupe.bas:
        mobile[s] = True
    n = np.cross(v.gauche, centre - pivot)
    n = _unitaire(n if n @ v.haut > 0 else -n)
    rel = ch.positions - pivot
    fixe = np.zeros(len(ch.positions), bool)
    fixe[coupe.sommets_haut] = True
    for s in coupe.haut:
        fixe[s] = True
    fixe |= zone & ((rel @ n > 0) | (rel @ v.avant < 0) | (w_tete < 0.5))
    fixe &= ~mobile
    d_f = surface.distance(np.flatnonzero(fixe))
    d_m = surface.distance(np.flatnonzero(mobile))
    with np.errstate(invalid="ignore", divide="ignore"):
        x = np.where(np.isfinite(d_m), d_f / (d_f + d_m), 0.0)
    x = np.where(np.isfinite(d_f), x, np.where(np.isfinite(d_m), 1.0, 0.0))
    w = _raccord(np.nan_to_num(x)) * zone
    w[fixe], w[mobile] = 0.0, 1.0
    return w


def appliquer_machoire(ch: Chantier, w_machoire: np.ndarray, j_machoire: int) -> None:
    """La mâchoire prend sa part du poids de la tête ; quatre influences gardées sans marche."""
    w_tete = np.where(ch.joints == ch.j_tete, ch.poids, 0.0)
    prise = w_tete * w_machoire[:, None]
    poids = ch.poids - prise
    joints5 = np.concatenate([ch.joints, np.full((len(ch.joints), 1), j_machoire)], axis=1)
    poids5 = np.concatenate([poids, prise.sum(axis=1, keepdims=True)], axis=1)
    ch.joints, ch.poids = _quatre(joints5, poids5)


def deplacement_rotation(points: np.ndarray, poids: np.ndarray, pivot: np.ndarray, axe: np.ndarray, angle: float
                         ) -> np.ndarray:
    """Déplacement d'un mélange linéaire (skinning) quand une articulation de poids `poids` tourne autour de `axe`
    passant par `pivot` : exactement ce que fait un viewer glTF à la pose de liaison."""
    r = _rotation(axe, angle)
    return poids[:, None] * ((points - pivot) @ r.T + pivot - points)


def _poids_de(joints: np.ndarray, poids: np.ndarray, j: int) -> np.ndarray:
    return np.where(joints == j, poids, 0.0).sum(axis=1)


# ------------------------------------------------------------------------------------------------ poche buccale

@dataclass
class Poche:
    prim: int                  # rang dans ch.nouvelles
    rebord: np.ndarray         # (k,) sommet de la primitive du visage dont chaque sommet de rebord recopie tout
    i_rebord: np.ndarray       # (k,) rang du sommet de rebord dans la poche
    station: np.ndarray        # (n,) station de chaque sommet de la poche
    alpha: np.ndarray          # (n,) angle de section (0 : lèvre supérieure, 2π : lèvre inférieure)
    melange: np.ndarray        # (n,) part de la lèvre inférieure (0 → 1)
    haut_station: np.ndarray   # (S,) sommet de lèvre supérieure de chaque station
    bas_station: np.ndarray    # (S,) sommet de lèvre inférieure de chaque station
    profondeur: float


def construire_poche(ch: Chantier, coupe: Coupe, fente: Fente) -> Poche:
    """Poche en cardioïde qui relie les deux lèvres ; réduite tant qu'un de ses sommets sort de la tête."""
    v = ch.visage
    L = coupe.largeur
    m_sec = SECTIONS_POCHE
    haut = np.array([s[0] for s in coupe.haut])
    bas = np.array([s[0] for s in coupe.bas])
    S = len(haut)
    t_e = np.concatenate([[0.0], np.clip(coupe.t, 1e-3, 1 - 1e-3), [1.0]])
    effile = np.sqrt(np.maximum(0.0, 1.0 - (2.0 * t_e[1:-1] - 1.0) ** 2))
    c = 0.5 * (ch.positions[haut] + ch.positions[bas])
    alpha = 2.0 * np.pi * np.arange(1, m_sec) / m_sec
    tri = _triangles_de_la_tete(ch, fente.points.mean(axis=0), TETE_RAYON_IOD * v.iod)
    ecart = ECART_LEVRES_SOUDURES * ch.tolerance
    a = 0.5 * PROFONDEUR_POCHE * L
    for _ in range(12):
        # Goutte : profondeur a(1 − cos α), hauteur ∝ sin α (1 − cos α)/2 (maximum 3√3/8 en α = 2π/3) ; elle
        # quitte la fente tangente au regard (hauteur d'ordre α³ contre profondeur d'ordre α²) et reste derrière.
        profondeur = a * effile[:, None] * (1.0 - np.cos(alpha))[None]
        hauteur = (APLATISSEMENT_POCHE * a * effile[:, None]
                   * (np.sin(alpha) * (1.0 - np.cos(alpha)) / 2.0 / (3.0 * np.sqrt(3.0) / 8.0))[None])
        interieur = c[:, None, :] - profondeur[..., None] * v.avant + hauteur[..., None] * v.haut
        pts = interieur.reshape(-1, 3)
        haut_assez = np.abs((interieur - c[:, None, :]) @ v.haut).reshape(-1) > 4 * ecart
        arriere = _rayons(tri, pts, np.tile(-v.avant, (len(pts), 1)))
        avant = np.full(len(pts), 0.0)
        if haut_assez.any():
            avant[haut_assez] = _rayons(tri, pts[haut_assez], np.tile(v.avant, (int(haut_assez.sum()), 1)))
        dehors = ~np.isfinite(arriere) | ~np.isfinite(avant)
        if not dehors.any():
            break
        a *= REDUCTION_POCHE
    else:
        raise Refus("la poche buccale sort de la tête même réduite (%d sommets dehors)" % int(dehors.sum()))
    # Sommets : rebords (copies exactes des lèvres et des commissures), puis l'intérieur de chaque station.
    rebord = np.concatenate([haut, bas, coupe.coin_d, coupe.coin_g])
    positions = [ch.positions[rebord], pts]
    n_reb = len(rebord)
    i_haut, i_bas = np.arange(S), S + np.arange(S)
    i_cd, i_cg = 2 * S, 2 * S + 1
    i_int = n_reb + np.arange(S * (m_sec - 1)).reshape(S, m_sec - 1)
    anneau = np.concatenate([i_haut[:, None], i_int, i_bas[:, None]], axis=1)      # (S, m_sec + 1)
    faces = []
    for i in range(S - 1):
        for k in range(m_sec):
            a0, a1, b0, b1 = anneau[i, k], anneau[i, k + 1], anneau[i + 1, k], anneau[i + 1, k + 1]
            faces += [[a0, b0, b1], [a0, b1, a1]]
    for coin, ligne in ((i_cd, anneau[0]), (i_cg, anneau[-1])):
        for k in range(m_sec):
            faces.append([coin, ligne[k], ligne[k + 1]])
    faces = np.array(faces, dtype=np.int64)
    p = np.concatenate(positions)
    # Orientation : la normale regarde l'air de la cavité (vers l'axe de la poche).
    t = p[faces]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    station_face = np.clip(np.searchsorted(np.arange(S), np.arange(len(faces)) // (2 * m_sec)), 0, S - 1)
    station_face[len(faces) - 2 * m_sec:] = np.r_[np.zeros(m_sec, int), np.full(m_sec, S - 1)]
    axe = c[station_face] - a * effile[station_face, None] * v.avant
    retourne = (n * (axe - t.mean(axis=1))).sum(axis=1) < 0
    faces[retourne] = faces[retourne][:, ::-1]
    normales = _normales_sommets(p, faces)
    station = np.concatenate([np.arange(S), np.arange(S), [0, S - 1], np.repeat(np.arange(S), m_sec - 1)])
    alpha_s = np.concatenate([np.zeros(S), np.full(S, 2 * np.pi), [np.pi, np.pi], np.tile(alpha, S)])
    melange = _raccord((alpha_s - 0.5 * np.pi) / np.pi)
    joints = np.zeros((len(p), 4), np.int64)
    poids = np.zeros((len(p), 4))
    uv = np.stack([(station + 1.0) / (S + 1.0), alpha_s / (2 * np.pi)], axis=1)
    uv[i_cd] = [0.0, 0.5]
    uv[i_cg] = [1.0, 0.5]
    prim = NouvellePrimitive("cavite_buccale", p, faces, normales, joints, poids, uv, None)
    ch.nouvelles.append(prim)
    ch.rapport["cavite"] = {"stations": int(S), "sections": m_sec, "profondeur_m": _r(2 * a, 6),
                            "hauteur_m": _r(2 * a * APLATISSEMENT_POCHE, 6),
                            "reductions": int(round(np.log(a / (0.5 * PROFONDEUR_POCHE * L)) / np.log(REDUCTION_POCHE)))}
    return Poche(len(ch.nouvelles) - 1, rebord, np.arange(n_reb), station, alpha_s, melange, haut, bas, 2 * a)


def poids_de_la_poche(ch: Chantier, poche: Poche) -> None:
    """Rebords : les poids exacts des lèvres ; intérieur : mélange de la lèvre supérieure vers l'inférieure."""
    prim = ch.nouvelles[poche.prim]
    jh, wh = ch.joints[poche.haut_station[poche.station]], ch.poids[poche.haut_station[poche.station]]
    jb, wb = ch.joints[poche.bas_station[poche.station]], ch.poids[poche.bas_station[poche.station]]
    m = poche.melange[:, None]
    j, w = _quatre(np.concatenate([jh, jb], axis=1), np.concatenate([(1 - m) * wh, m * wb], axis=1))
    j[poche.i_rebord], w[poche.i_rebord] = ch.joints[poche.rebord], ch.poids[poche.rebord]
    prim.joints, prim.poids = j, w


def deplacement_poche(ch: Chantier, poche: Poche, d_visage: np.ndarray) -> np.ndarray:
    """Déplacement de la poche qui suit celui des lèvres (expressions qui ne sont pas des rotations d'os)."""
    m = poche.melange[:, None]
    d = (1 - m) * d_visage[poche.haut_station[poche.station]] + m * d_visage[poche.bas_station[poche.station]]
    d *= (0.5 * (1.0 + np.cos(poche.alpha)))[:, None]          # s'éteint au fond de la poche
    d[poche.i_rebord] = d_visage[poche.rebord]
    return d


def texture_de_la_poche(ch: Chantier, poche: Poche, fente: Fente, ouverte: np.ndarray, tri_ouverts: np.ndarray
                        ) -> tuple[bytes, dict[str, Any]]:
    """Albédo mesuré des lèvres × occultation ambiante de la cavité ouverte, cuite dans une petite texture."""
    import cv2
    from PIL import Image
    import io
    from juge_3d import rendu

    prim = ch.nouvelles[poche.prim]
    vue = ch.visage.vue
    r = vue.rendu
    # Albédo des lèvres : pixels à moins d'un dixième de largeur de bouche de la fente, la fente elle-même exclue.
    rep = ch.visage.reperes_px
    lp = float(np.linalg.norm(rep[4] - rep[3]))
    yy, xx = np.mgrid[0:r.couverture.shape[0], 0:r.couverture.shape[1]]
    from scipy.spatial import cKDTree
    d, _ = cKDTree(fente.px).query(np.stack([xx.reshape(-1), yy.reshape(-1)], axis=1))
    d = d.reshape(xx.shape)
    levres = (d > 2.0) & (d < 0.1 * lp) & r.albedo_connu
    albedo = np.median(r.albedo[levres], axis=0) if levres.sum() > 10 else np.nanmedian(r.albedo[r.albedo_connu], 0)
    # Occultation ambiante, bouche ouverte : rayons en cosinus autour de la normale (vers l'air de la cavité).
    n = _normales_sommets(ouverte, prim.faces)
    rng = np.random.default_rng(0)
    u1, u2 = rng.random(RAYONS_OCCULTATION), rng.random(RAYONS_OCCULTATION)
    locaux = np.stack([np.sqrt(u1) * np.cos(2 * np.pi * u2), np.sqrt(u1) * np.sin(2 * np.pi * u2), np.sqrt(1 - u1)],
                      axis=1)
    aux = np.where(np.abs(n[:, :1]) < 0.9, np.array([[1.0, 0, 0]]), np.array([[0, 1.0, 0]]))
    tx = _unitaire(np.cross(n, aux))
    ty = np.cross(n, tx)
    directions = (locaux[None, :, 0:1] * tx[:, None] + locaux[None, :, 1:2] * ty[:, None]
                  + locaux[None, :, 2:3] * n[:, None]).reshape(-1, 3)
    origines = np.repeat(ouverte + 1e-4 * poche.profondeur * n, RAYONS_OCCULTATION, axis=0)
    tri = np.concatenate([tri_ouverts, ouverte[prim.faces]])
    touche = np.isfinite(_rayons(tri, origines, directions)).reshape(-1, RAYONS_OCCULTATION)
    occultation = 1.0 - touche.mean(axis=1)
    S = len(poche.haut_station)
    grille = np.zeros((SECTIONS_POCHE + 1, S + 2))
    compte = np.zeros_like(grille)
    col = np.rint(prim.uv[:, 0] * (S + 1)).astype(int)
    lig = np.rint(prim.uv[:, 1] * SECTIONS_POCHE).astype(int)
    np.add.at(grille, (lig, col), occultation)
    np.add.at(compte, (lig, col), 1)
    vide = compte == 0
    grille = np.where(vide, np.nan, grille / np.maximum(compte, 1))
    for j in range(grille.shape[1]):                          # colonnes des commissures : interpolées
        colonne = grille[:, j]
        if np.isnan(colonne).all():
            continue
        bon = ~np.isnan(colonne)
        grille[:, j] = np.interp(np.arange(len(colonne)), np.flatnonzero(bon), colonne[bon])
    for i in range(grille.shape[0]):
        ligne = grille[i]
        bon = ~np.isnan(ligne)
        grille[i] = np.interp(np.arange(len(ligne)), np.flatnonzero(bon), ligne[bon]) if bon.any() else 0.0
    w, h = TEXTURE_POCHE
    carte = cv2.resize(grille.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
    couleur = rendu.lineaire_vers_srgb(np.clip(albedo[None, None, :] * carte[..., None], 0, 1))
    tampon = io.BytesIO()
    Image.fromarray(np.rint(couleur * 255).astype(np.uint8), "RGB").save(tampon, "PNG")
    prim.uv = np.stack([(col) / (S + 1.0), lig / float(SECTIONS_POCHE)], axis=1) * \
        np.array([(w - 1.0) / w, (h - 1.0) / h]) + np.array([0.5 / w, 0.5 / h])
    return tampon.getvalue(), {"albedo_levres_lineaire": [_r(x, 4) for x in albedo],
                               "occultation_mediane": _r(float(np.median(occultation)), 4),
                               "occultation_fond": _r(float(np.quantile(occultation, 0.1)), 4)}


# ------------------------------------------------------------------------------------------------ expressions

def _zone_geodesique(ch: Chantier, sources: np.ndarray, rayon: float, centre: np.ndarray) -> np.ndarray:
    zone = np.linalg.norm(ch.positions - centre, axis=1) < 2.0 * rayon + 1e-12
    surface = Surface(ch.positions, ch.faces, ch.tolerance, zone=zone)
    return surface.distance(sources, limite=rayon)


def _tangent(direction: np.ndarray, normale: np.ndarray) -> np.ndarray:
    return _unitaire(direction - (direction @ normale) * normale)


def cible_clignement(ch: Chantier, oeil: Oeil) -> np.ndarray:
    """Paupière supérieure glissée jusqu'au bord inférieur de l'ouverture, au-dessus du globe."""
    v = ch.visage
    d = np.zeros_like(ch.positions)
    if len(oeil.haut) == 0 or len(oeil.bas) < 2:
        return d
    x_bas = (ch.positions[oeil.bas] - oeil.centre) @ v.gauche
    ordre = np.argsort(x_bas)
    x_bas, bas = x_bas[ordre], ch.positions[oeil.bas][ordre]
    x_haut = (ch.positions[oeil.haut] - oeil.centre) @ v.gauche
    cible = np.stack([np.interp(x_haut, x_bas, bas[:, k]) for k in range(3)], axis=1)
    cible = oeil.centre + oeil.rayon * (1 + 2 * JEU_GLOBE) * _unitaire(cible - oeil.centre)
    d_bord = cible - ch.positions[oeil.haut]
    hauteur = max(HAUTEUR_PAUPIERE * oeil.hauteur, 1e-9)
    from scipy.sparse.csgraph import dijkstra
    zone = np.linalg.norm(ch.positions - oeil.centre, axis=1) < 3.0 * oeil.rayon + hauteur
    surface = Surface(ch.positions, ch.faces, ch.tolerance, zone=zone)
    sources = np.unique(surface.soude[oeil.haut])
    dist, _, origine = dijkstra(surface.graphe, directed=False, indices=sources, min_only=True,
                                return_predecessors=True, limit=hauteur)
    dist, origine = dist[surface.soude], origine[surface.soude]
    k_de = {int(surface.soude[i]): k for k, i in enumerate(oeil.haut)}
    # Seule la peau au-dessus de la ligne des coins forme la paupière.
    b = ch.positions[oeil.bord]
    x = (b - oeil.centre) @ v.gauche
    coin_d, coin_g = b[int(np.argmin(x))], b[int(np.argmax(x))]
    rel = ch.positions - coin_d
    tt = np.clip((rel @ v.gauche) / max(float((coin_g - coin_d) @ v.gauche), 1e-12), 0, 1)
    dessus = (ch.positions - (coin_d + tt[:, None] * (coin_g - coin_d))) @ v.haut >= 0
    sel = np.flatnonzero(np.isfinite(dist) & dessus)
    k = np.array([k_de.get(int(o), -1) for o in origine[sel]])
    sel, k = sel[k >= 0], k[k >= 0]
    d[sel] = _wendland(dist[sel] / hauteur)[:, None] * d_bord[k]
    # À la fermeture, rien de la paupière ne passe sous le globe.
    p = ch.positions[sel] + d[sel]
    dedans = np.linalg.norm(p - oeil.centre, axis=1) < oeil.rayon * (1 + JEU_GLOBE)
    p[dedans] = oeil.centre + oeil.rayon * (1 + 2 * JEU_GLOBE) * _unitaire(p[dedans] - oeil.centre)
    d[sel] = p - ch.positions[sel]
    return d


def cible_sourire(ch: Chantier, coupe: Coupe, cote: str) -> np.ndarray:
    v = ch.visage
    coin = coupe.coin_g[0] if cote == "gauche" else coupe.coin_d[0]
    oeil = v.oeil_g if cote == "gauche" else v.oeil_d
    rayon = RAYON_SOURIRE * coupe.largeur
    normales = _normales_sommets(ch.positions, ch.faces)
    direction = _tangent(oeil - ch.positions[coin], normales[coin])
    dist = _zone_geodesique(ch, np.array([coin]), rayon, ch.positions[coin])
    d = np.zeros_like(ch.positions)
    sel = np.isfinite(dist)
    d[sel] = (SOURIRE_RELATIF * coupe.largeur * _wendland(dist[sel] / rayon))[:, None] * direction[None]
    return d


def cible_sourcils(ch: Chantier, yeux: list[Oeil]) -> np.ndarray:
    """browInnerUp : la peau au-dessus du coin intérieur de chaque ouverture monte le long de la surface."""
    v = ch.visage
    d = np.zeros_like(ch.positions)
    normales = _normales_sommets(ch.positions, ch.faces)
    rayon = RAYON_SOURCIL * v.iod
    milieu = 0.5 * (v.oeil_g + v.oeil_d)
    for oeil in yeux:
        b = ch.positions[oeil.bord]
        interieur = b[int(np.argmin(np.abs((b - milieu) @ v.gauche)))]
        visee = interieur + oeil.hauteur * v.haut
        rel = ch.positions - visee
        plan = rel - (rel @ v.avant)[:, None] * v.avant
        devant = (ch.positions - oeil.centre) @ v.avant > 0
        candidats = np.flatnonzero(devant)
        if len(candidats) == 0:
            continue
        centre = candidats[int(np.argmin(np.linalg.norm(plan[candidats], axis=1)))]
        dist = _zone_geodesique(ch, np.array([centre]), rayon, ch.positions[centre])
        sel = np.isfinite(dist)
        direction = _tangent(v.haut, normales[centre])
        d[sel] += (SOURCIL_RELATIF * v.iod * _wendland(dist[sel] / rayon))[:, None] * direction[None]
    return d


ROTATIONS_REGARD = {   # (axe local du visage, signe) pour l'œil gauche ; l'œil droit inverse In/Out
    "eyeLookUp": ("gauche", -1.0), "eyeLookDown": ("gauche", 1.0),
    "eyeLookOut": ("haut", 1.0), "eyeLookIn": ("haut", -1.0),
}


def _rotation_regard(v: Visage, nom: str, cote: str) -> tuple[np.ndarray, float]:
    axe_nom, signe = ROTATIONS_REGARD[nom]
    if axe_nom == "haut" and cote == "droite":
        signe = -signe
    axe = v.gauche if axe_nom == "gauche" else v.haut
    return axe, signe * np.radians(ANGLE_REGARD_DEG)


# ------------------------------------------------------------------------------------------------ écriture

def _quaternion(r: np.ndarray) -> list[float]:
    """Quaternion (x, y, z, w) d'une matrice de rotation 3×3."""
    m = r
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = np.sqrt(tr + 1.0) * 2
        q = [(m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s, 0.25 * s]
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = np.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        q = [0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s, (m[2, 1] - m[1, 2]) / s]
    elif m[1, 1] > m[2, 2]:
        s = np.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        q = [(m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s, (m[0, 2] - m[2, 0]) / s]
    else:
        s = np.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        q = [(m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s, (m[1, 0] - m[0, 1]) / s]
    q = np.asarray(q, dtype=np.float64)
    return [float(x) for x in q / np.linalg.norm(q)]


def _trs(t: np.ndarray, q: list[float], s: np.ndarray) -> np.ndarray:
    from monde import glb_lecture
    return glb_lecture._trs({"translation": list(t), "rotation": q, "scale": list(s)})


class _Tampon:
    def __init__(self, gltf: dict, binaire: bytearray):
        self.gltf, self.binaire = gltf, binaire

    def vue(self, octets: bytes, cible: int | None = None) -> int:
        while len(self.binaire) % 4:
            self.binaire.append(0)
        debut = len(self.binaire)
        self.binaire += octets
        v = {"buffer": 0, "byteOffset": debut, "byteLength": len(octets)}
        if cible:
            v["target"] = cible
        self.gltf.setdefault("bufferViews", []).append(v)
        return len(self.gltf["bufferViews"]) - 1

    def accesseur(self, valeurs: np.ndarray, type_: str, code: int, cible: int | None = 34962,
                  bornes: bool = False) -> int:
        dtype = {5126: np.float32, 5125: np.uint32, 5123: np.uint16, 5121: np.uint8}[code]
        a = np.ascontiguousarray(valeurs, dtype=dtype)
        acc = {"bufferView": self.vue(a.tobytes(), cible), "componentType": code, "count": int(len(a)),
               "type": type_}
        if bornes:
            acc["min"] = [float(x) for x in np.atleast_1d(a.reshape(len(a), -1).min(axis=0))]
            acc["max"] = [float(x) for x in np.atleast_1d(a.reshape(len(a), -1).max(axis=0))]
        self.gltf.setdefault("accessors", []).append(acc)
        return len(self.gltf["accessors"]) - 1

    def cible(self, delta: np.ndarray, seuil: float) -> int:
        """Cible POSITION en accesseur creux : seuls les sommets déplacés sont écrits (bornes exigées)."""
        n = len(delta)
        d = np.asarray(delta, dtype=np.float32)
        lignes = np.flatnonzero(np.abs(d).max(axis=1) > seuil) if n else np.zeros(0, np.int64)
        acc = {"componentType": 5126, "count": int(n), "type": "VEC3"}
        if len(lignes):
            acc["sparse"] = {"count": int(len(lignes)),
                             "indices": {"bufferView": self.vue(lignes.astype(np.uint32).tobytes()),
                                         "componentType": 5125},
                             "values": {"bufferView": self.vue(np.ascontiguousarray(d[lignes]).tobytes())}}
            acc["min"] = [float(min(0.0, x)) for x in d[lignes].min(axis=0)]
            acc["max"] = [float(max(0.0, x)) for x in d[lignes].max(axis=0)]
        else:
            acc["min"], acc["max"] = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
        self.gltf["accessors"].append(acc)
        return len(self.gltf["accessors"]) - 1

    def image(self, png: bytes, nom: str) -> int:
        self.gltf.setdefault("images", []).append({"bufferView": self.vue(png), "mimeType": "image/png", "name": nom})
        self.gltf.setdefault("samplers", []).append({"magFilter": 9729, "minFilter": 9987, "wrapS": 33071,
                                                     "wrapT": 33071})
        self.gltf.setdefault("textures", []).append({"source": len(self.gltf["images"]) - 1,
                                                     "sampler": len(self.gltf["samplers"]) - 1})
        return len(self.gltf["textures"]) - 1


def _compacter(gltf: dict, binaire: bytearray) -> bytearray:
    """Recopie seulement les vues encore référencées (accesseurs, accesseurs creux, images)."""
    utilisees: set[int] = set()
    for a in gltf.get("accessors", []):
        if "bufferView" in a:
            utilisees.add(int(a["bufferView"]))
        sp = a.get("sparse")
        if sp:
            utilisees.add(int(sp["indices"]["bufferView"]))
            utilisees.add(int(sp["values"]["bufferView"]))
    for im in gltf.get("images", []):
        if "bufferView" in im:
            utilisees.add(int(im["bufferView"]))
    nouveau = bytearray()
    table: dict[int, int] = {}
    vues = []
    for i in sorted(utilisees):
        v = dict(gltf["bufferViews"][i])
        while len(nouveau) % 8:
            nouveau.append(0)
        debut = int(v.get("byteOffset", 0))
        nouveau_debut = len(nouveau)
        nouveau += binaire[debut:debut + int(v["byteLength"])]
        v["byteOffset"] = nouveau_debut
        table[i] = len(vues)
        vues.append(v)
    gltf["bufferViews"] = vues
    for a in gltf.get("accessors", []):
        if "bufferView" in a:
            a["bufferView"] = table[int(a["bufferView"])]
        sp = a.get("sparse")
        if sp:
            sp["indices"]["bufferView"] = table[int(sp["indices"]["bufferView"])]
            sp["values"]["bufferView"] = table[int(sp["values"]["bufferView"])]
    for im in gltf.get("images", []):
        if "bufferView" in im:
            im["bufferView"] = table[int(im["bufferView"])]
    return nouveau


def ecrire(ch: Chantier, sortie: str | Path) -> dict[str, Any]:
    from monde import animation_gltf

    modele = ch.modele
    gltf = copy.deepcopy(modele.gltf)
    tampon = _Tampon(gltf, bytearray(modele.binaire))
    fp = ch.fp
    noeuds = gltf["nodes"]
    for anim in gltf.get("animations", []):
        for canal in anim.get("channels", []):
            cible = canal.get("target", {})
            if cible.get("path") == "weights" and noeuds[int(cible.get("node", -1))].get("mesh") == fp.maillage:
                raise Refus("une animation pilote déjà les poids de morphing de ce maillage : non pris en charge")
    # Articulations ajoutées : enfants de la tête, repère de liaison exact.
    noeud_tete = modele.joints[ch.j_tete]
    b_tete = np.linalg.inv(modele.ibm[ch.j_tete])
    nom_tete = str(noeuds[noeud_tete].get("name") or "")
    prefixe = nom_tete.split(":")[0] + ":" if ":" in nom_tete else ""
    skin = gltf["skins"][modele.peau]
    ibm = list(modele.ibm)
    for art in ch.articulations:
        local = np.linalg.inv(b_tete) @ art["monde"]
        echelle = np.linalg.norm(local[:3, :3], axis=0)
        r = local[:3, :3] / echelle
        u, _, vt = np.linalg.svd(r)
        r = u @ vt
        q = _quaternion(r)
        noeud = {"name": prefixe + art["nom"], "translation": [float(x) for x in local[:3, 3]], "rotation": q,
                 "extras": {"aurora_visage": art.get("role")}}
        if np.abs(echelle - 1).max() > 1e-6:
            noeud["scale"] = [float(x) for x in echelle]
        monde_liaison = b_tete @ _trs(local[:3, 3], q, echelle)
        noeuds.append(noeud)
        noeuds[noeud_tete].setdefault("children", []).append(len(noeuds) - 1)
        skin["joints"].append(len(noeuds) - 1)
        ibm.append(np.linalg.inv(monde_liaison))
        art["noeud"] = len(noeuds) - 1
    skin["inverseBindMatrices"] = tampon.accesseur(np.stack(ibm).transpose(0, 2, 1).reshape(-1, 16), "MAT4", 5126,
                                                   cible=None)
    # Primitive du visage, sommets inutilisés retirés.
    utilises = np.unique(ch.faces.reshape(-1))
    renum = np.full(len(ch.positions), -1, dtype=np.int64)
    renum[utilises] = np.arange(len(utilises))
    brut = gltf["meshes"][fp.maillage]["primitives"][fp.rang]
    attributs = {"POSITION": tampon.accesseur(ch.positions[utilises], "VEC3", 5126, bornes=True)}
    normales = ch.attributs.get("NORMAL")
    if normales is not None:
        # Les normales des sommets déplacés (lèvres, orbites) sont recalculées sur la surface soudée.
        bouge = np.linalg.norm(ch.positions - np.concatenate(
            [fp.attributs["POSITION"], ch.positions[len(fp.attributs["POSITION"]):]]), axis=1) > ch.tolerance
        if bouge.any():
            soude = np.unique(_grappes(ch.positions, ch.tolerance), return_inverse=True)[1]
            recalc = _normales_sommets(ch.positions, ch.faces, soude)
            normales = normales.copy()
            normales[bouge] = recalc[bouge]
    for cle, valeurs in ch.attributs.items():
        if cle == "NORMAL":
            valeurs = normales
        k = valeurs.shape[1]
        attributs[cle] = tampon.accesseur(valeurs[utilises], {2: "VEC2", 3: "VEC3", 4: "VEC4"}[k], 5126)
    attributs["JOINTS_0"] = tampon.accesseur(ch.joints[utilises], "VEC4", 5123)
    attributs["WEIGHTS_0"] = tampon.accesseur(ch.poids[utilises], "VEC4", 5126)
    brut["attributes"] = attributs
    brut["indices"] = tampon.accesseur(renum[ch.faces].reshape(-1), "SCALAR", 5125, cible=34963)
    # Primitives ajoutées dans le même maillage (même nœud, même peau, mêmes cibles).
    maillage = gltf["meshes"][fp.maillage]
    rangs_nouveaux = {}
    for np_ in ch.nouvelles:
        mat = np_.materiau
        if isinstance(mat, dict):
            m = copy.deepcopy(mat["materiau"])
            if mat.get("image") is not None:
                m.setdefault("pbrMetallicRoughness", {})["baseColorTexture"] = {"index": tampon.image(mat["image"],
                                                                                                      np_.nom)}
            gltf.setdefault("materials", []).append(m)
            mat = len(gltf["materials"]) - 1
        a = {"POSITION": tampon.accesseur(np_.positions, "VEC3", 5126, bornes=True),
             "NORMAL": tampon.accesseur(_unitaire(np_.normales), "VEC3", 5126),
             "JOINTS_0": tampon.accesseur(np_.joints, "VEC4", 5123),
             "WEIGHTS_0": tampon.accesseur(np_.poids, "VEC4", 5126)}
        if np_.uv is not None:
            a["TEXCOORD_0"] = tampon.accesseur(np_.uv, "VEC2", 5126)
        if np_.tangentes is not None:
            a["TANGENT"] = tampon.accesseur(np_.tangentes, "VEC4", 5126)
        prim = {"attributes": a, "indices": tampon.accesseur(np_.faces.reshape(-1), "SCALAR", 5125, cible=34963),
                "mode": 4}
        if mat is not None:
            prim["material"] = int(mat)
        maillage["primitives"].append(prim)
        rangs_nouveaux[np_.nom] = len(maillage["primitives"]) - 1
    # Cibles de morphing : celles qui existaient d'abord (zéros pour les primitives ajoutées), puis les nôtres.
    noms = [n for n in ARKIT_VISAGE if n in ch.cibles] + [n for n in ch.cibles if n not in ARKIT_VISAGE]
    anciennes = len(fp.brut.get("targets", []))
    zeros: dict[int, int] = {}
    seuil = DEPLACEMENT_NUL * modele.diagonale

    def zero(n: int) -> int:
        if n not in zeros:
            gltf["accessors"].append({"componentType": 5126, "count": int(n), "type": "VEC3", "min": [0.0] * 3,
                                      "max": [0.0] * 3})
            zeros[n] = len(gltf["accessors"]) - 1
        return zeros[n]

    nom_de_rang = {v: k for k, v in rangs_nouveaux.items()}
    for rang, prim in enumerate(maillage["primitives"]):
        n = int(gltf["accessors"][prim["attributes"]["POSITION"]]["count"])
        cibles = list(prim.get("targets", []))
        if rang in nom_de_rang:
            cibles = [{"POSITION": zero(n)} for _ in range(anciennes)]
        for nom in noms:
            if rang == fp.rang and "visage" in ch.cibles[nom]:
                cibles.append({"POSITION": tampon.cible(ch.cibles[nom]["visage"][utilises], seuil)})
            elif rang in nom_de_rang and nom_de_rang[rang] in ch.cibles[nom]:
                cibles.append({"POSITION": tampon.cible(ch.cibles[nom][nom_de_rang[rang]], seuil)})
            else:
                cibles.append({"POSITION": zero(n)})
        prim["targets"] = cibles
    extras = maillage.setdefault("extras", {})
    anciens_noms = list(extras.get("targetNames", []))[:anciennes]
    anciens_noms += ["cible_%d" % i for i in range(len(anciens_noms), anciennes)]
    extras["targetNames"] = anciens_noms + noms
    maillage["weights"] = list(maillage.get("weights", [0.0] * anciennes))[:anciennes] + [0.0] * len(noms)
    for noeud in noeuds:
        if noeud.get("mesh") == fp.maillage and "weights" in noeud:
            noeud["weights"] = list(noeud["weights"])[:anciennes] + [0.0] * len(noms)
    tampon.binaire = _compacter(gltf, tampon.binaire)
    sortie = Path(sortie)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    octets = animation_gltf._ecrire(sortie, gltf, tampon.binaire)
    return {"octets": int(octets), "cibles": noms,
            "articulations": [{"nom": prefixe + a["nom"], "noeud": a["noeud"], "role": a.get("role")}
                              for a in ch.articulations]}


# ------------------------------------------------------------------------------------------------ orchestration

def visage_impose(modele: Modele, mt, points: dict[str, Any], journal: list[str] | None = None) -> Visage:
    """Visage depuis cinq repères 3D fournis (au lieu du détecteur) : la vue de face est rendue de la même façon et
    les repères y sont projetés. Sert aux têtes construites des tests et aux repères venus d'un autre instrument."""
    journal = journal if journal is not None else []
    v = visage_depuis_reperes(points, avant_camera=points.get("avant"))
    centre = 0.2 * (v.oeil_g + v.oeil_d + v.nez + v.bouche_g + v.bouche_d)
    faces = _faces_de_la_tete(mt, centre, 2.5 * v.iod)    # boîte YuNet ≈ 2 IOD, élargie de 1,3 comme `localiser`
    if len(faces) == 0:
        raise Refus("aucune face autour des repères fournis")
    _avant_par_la_surface(mt, v, faces)
    vue = _vue(mt, v.avant, RESOLUTION_VISAGE, faces)
    pts = np.stack([v.oeil_d, v.oeil_g, v.nez, v.bouche_d, v.bouche_g])
    x, y, _ = _monde_vers_pixel(vue.rendu, pts)
    v.vue, v.reperes_px, v.faces_tete = vue, np.stack([x, y], axis=1), faces
    v.recoupement = recouper(mt, v, faces)
    journal.append("repères imposés ; recoupement géométrique : %s" % json.dumps(v.recoupement, ensure_ascii=False))
    return v


def _axes(v: Visage) -> np.ndarray:
    return np.stack([v.gauche, v.haut, v.avant])


def _repere(v: Visage, origine: np.ndarray) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = _axes(v).T
    m[:3, 3] = origine
    return m


def _yeux(ch: Chantier, journal: list[str]) -> tuple[list[Oeil], str | None]:
    """Les deux yeux, ou aucun : un seul œil articulé romprait la symétrie du visage."""
    v = ch.visage
    zones = {}
    for cote in ("gauche", "droite"):
        try:
            zones[cote] = masque_oeil(v, cote)
        except Refus as motif:
            return [], str(motif)
    yeux = []
    for cote in ("gauche", "droite"):
        visible, col, lig = _couche_visible(ch, v.vue)
        zone, info = zones[cote]
        oeil = creuser_oeil(ch, zone, cote, visible, col, lig)
        ch.rapport["yeux"][cote]["masque"] = info
        yeux.append(oeil)
    journal.append("yeux : deux globes logés (rayons %s m)" % [_r(o.rayon, 5) for o in yeux])
    return yeux, None


def _cibles_du_regard(ch: Chantier, yeux: list[Oeil]) -> None:
    v = ch.visage
    for oeil in yeux:
        suffixe = "Left" if oeil.cote == "gauche" else "Right"
        for base in ROTATIONS_REGARD:
            axe, angle = _rotation_regard(v, base, oeil.cote)
            r = _rotation(axe, angle)
            cibles = {}
            for i in (oeil.i_calotte, oeil.i_sphere):
                p = ch.nouvelles[i].positions
                cibles[ch.nouvelles[i].nom] = (p - oeil.centre) @ r.T + oeil.centre - p
            ch.cibles[base + suffixe] = cibles


def articuler(source: str | Path, sortie: str | Path, points: dict[str, Any] | None = None) -> dict[str, Any]:
    """Toute la chaîne. Rend le rapport ; `ecrit` est faux et `motif` dit pourquoi quand une étape ne conclut pas
    (le fichier de sortie n'est alors pas écrit, la source n'est jamais touchée)."""
    t0 = time.time()
    journal: list[str] = []
    rapport: dict[str, Any] = {"schema": SCHEMA, "source": str(source), "sortie": str(sortie), "ecrit": False,
                               "journal": journal}
    try:
        modele = lire(source)
        mt = _modele_texture(modele)
        visage = localiser(modele, mt, journal) if points is None else visage_impose(modele, mt, points, journal)
        rapport["visage"] = {"score": _r(visage.score, 4), "iod_m": _r(visage.iod, 6),
                             "recoupement": visage.recoupement,
                             "axes": {"gauche": [_r(c, 5) for c in visage.gauche],
                                      "haut": [_r(c, 5) for c in visage.haut],
                                      "avant": [_r(c, 5) for c in visage.avant]}}
        if visage.recoupement.get("mesurable") and not visage.recoupement.get("tient"):
            raise Refus("la géométrie ne recoupe pas le visage détecté (symétrie ou nez hors du plan sagittal) : "
                        "aucun visage n'est inventé")
        ch = _chantier(modele, visage, mt)
        if ch.fp.brut.get("targets"):
            raise Refus("la primitive du visage porte déjà des cibles de morphing : non pris en charge (les "
                        "sommets dédoublés devraient les recopier)")
        fente = fente_labiale(visage)
        rapport["fente"] = {"contraste": _r(fente.contraste, 4), "sillon_largeurs": _r(fente.sillon, 5),
                            "largeur_m": _r(fente.largeur, 6), "points": int(len(fente.points))}
        coupe = couper(ch, fente)
        yeux, motif_yeux = _yeux(ch, journal)
        if motif_yeux:
            journal.append("yeux non articulés : %s" % motif_yeux)
            ch.rapport["yeux"] = {"motif": motif_yeux}
        pivot, info_pivot = pivot_machoire(ch)
        ch.articulations.append({"nom": "Jaw", "monde": _repere(visage, pivot), "role": "machoire"})
        j_m = len(modele.joints) + len(ch.articulations) - 1
        w_m = poids_machoire(ch, coupe, fente, pivot)
        appliquer_machoire(ch, w_m, j_m)
        ch.rapport["machoire"] = {**info_pivot, "sommets_entraines": int((w_m > 1e-3).sum()),
                                  "angle_jawOpen_deg": ANGLE_MACHOIRE_DEG}
        poche = construire_poche(ch, coupe, fente)
        poids_de_la_poche(ch, poche)
        # jawOpen : exactement le déplacement que produit l'os de mâchoire à son angle maximal.
        angle = np.radians(ANGLE_MACHOIRE_DEG)
        prim_poche = ch.nouvelles[poche.prim]
        d_visage = deplacement_rotation(ch.positions, _poids_de(ch.joints, ch.poids, j_m), pivot, visage.gauche, angle)
        d_poche = deplacement_rotation(prim_poche.positions, _poids_de(prim_poche.joints, prim_poche.poids, j_m),
                                       pivot, visage.gauche, angle)
        ch.cibles["jawOpen"] = {"visage": d_visage, prim_poche.nom: d_poche}
        centre_bouche = fente.points.mean(axis=0)
        ouvert = ch.positions + d_visage
        tri = ouvert[ch.faces]
        tri = tri[np.linalg.norm(tri.mean(axis=1) - centre_bouche, axis=1) < 2.0 * coupe.largeur]
        png, info_tex = texture_de_la_poche(ch, poche, fente, prim_poche.positions + d_poche, tri)
        levres = np.concatenate([s[:1] for s in coupe.haut] + [s[:1] for s in coupe.bas])
        rug, _ = _rugosite_et_metal(ch, levres)
        prim_poche.materiau = {"materiau": _materiau_uni(ch, np.ones(3), "cavite_buccale", rug, 0.0), "image": png}
        ch.rapport["cavite"].update(info_tex)
        for cote, nom in (("gauche", "mouthSmileLeft"), ("droite", "mouthSmileRight")):
            d = cible_sourire(ch, coupe, cote)
            ch.cibles[nom] = {"visage": d, prim_poche.nom: deplacement_poche(ch, poche, d)}
        if yeux:
            for oeil in yeux:
                ch.cibles["eyeBlink" + ("Left" if oeil.cote == "gauche" else "Right")] = {
                    "visage": cible_clignement(ch, oeil)}
            _cibles_du_regard(ch, yeux)
            ch.cibles["browInnerUp"] = {"visage": cible_sourcils(ch, yeux)}
        ecrit = ecrire(ch, sortie)
        rapport.update(ch.rapport)
        rapport.update({"ecrit": True, "fichier": ecrit})
    except Refus as motif:
        rapport["motif"] = str(motif)
        journal.append("refus : %s" % motif)
    rapport["duree_s"] = round(time.time() - t0, 2)
    rapport["memoire_max_mo"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
    return rapport


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("source")
    parser.add_argument("sortie")
    parser.add_argument("--preuves", help="dossier où écrire le rapport JSON")
    a = parser.parse_args(arguments)
    rapport = articuler(a.source, a.sortie)
    texte = json.dumps(rapport, ensure_ascii=False, indent=2, default=str)
    if a.preuves:
        dossier = Path(a.preuves)
        dossier.mkdir(parents=True, exist_ok=True)
        (dossier / (Path(a.sortie).stem + "_visage.json")).write_text(texte, encoding="utf-8")
    print(texte)
    return 0 if rapport["ecrit"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
