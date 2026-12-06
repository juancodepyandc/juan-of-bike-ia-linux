"""Fidélité mesurée d'un modèle texturé à son image de référence détourée.

Le modèle est rendu (`juge_3d.rendu`, albédo sans éclairage) depuis la caméra de la référence. Rendu et référence
sont ramenés sur une même grille de mesure : chaque silhouette est cadrée sur sa boîte, sa plus grande dimension
mise à la même taille, proportions conservées. Les couleurs sont rééchantillonnées en moyenne de surface,
prémultipliées par la couverture, pour que le fond ne déborde pas sur le bord du sujet. Le rendu est tramé à trois
échantillons par pixel de grille puis réduit de la même façon que la référence : les deux images subissent le
même filtre. La grille n'est jamais plus fine que la silhouette de la référence (agrandir une image n'y ajoute
aucun détail).

Caméra de la référence. Une photo ne dit pas d'où elle a été prise ; trois étapes la retrouvent :

1. **silhouettes** : la silhouette de la référence est comparée à celle du maillage vue depuis les caméras de
   `pose_reference` (tour complet tous les 15°, hauteurs de -80° à 80° tous les 20°, `HAUTEURS_BALAYAGE_DEG`),
   sur la verticale que le FORMAT définit (glTF 2.0 § 3.4 : +Y en haut ; toutes si le format n'en définit
   pas). Chercher aussi l'autre verticale laissait la recherche coucher un modèle à la forme fausse pour le
   faire recouvrir sa référence ; elle n'est plus qu'un diagnostic (`pose.verticales` : sa meilleure lecture,
   cherchée comme un départ, est comparée à la caméra retenue ; si elle est préférée, le modèle est livré couché
   ou sa forme est fausse, et une limite le dit). C'est le recouvrement de
   `pose_reference.retrouver`, rapporté tel quel (`silhouette_seule`, `marge`). Une silhouette ne distingue pas
   les vues qu'une symétrie confond (face et dos d'un objet plat, les quatre quarts d'un objet rond) : elle ne
   sert qu'à délimiter les lectures plausibles, celles dont le recouvrement est à moins de `BANDE_SILHOUETTE` du
   meilleur ;
2. **contenu** : parmi ces lectures, la caméra retenue est celle qui superpose le mieux les contours INTERNES du
   modèle à ceux de la référence (corrélation des gradients de luminance aux échelles grossières, sur une grille
   de `TAILLE_RECHERCHE`). Ce sont les traits peints ou sculptés qui disent de quel côté on regarde ; si le
   modèle n'en a aucun (couleur uniforme), la silhouette décide ;
3. **affinage** : la caméra est ensuite déplacée continûment (recherche par motifs, pas de 7,5° à 0,9°) dans le
   demi-pas de la grille autour de la lecture retenue : la grille de 15° laisse jusqu'à 7,5° d'erreur, assez
   pour décaler tout l'intérieur d'un objet rond et faire passer un modèle parfait pour faux.

Ces trois étapes sont celles de la caméra orthographique droite (`camera_libre=False`). Une référence de
générateur d'image est pourtant en perspective, souvent vue d'un peu au-dessus, parfois penchée : mesurée
sous une caméra orthographique droite, sa silhouette ne recouvre pas celle d'une reproduction juste (mesuré le
21/11/2026 : recouvrement 0,81 à 0,88 sur des reproductions bonnes à l'œil). Par défaut, la caméra est donc
LIBRE : la grille de silhouettes essaie aussi le roulis (silhouette de la référence tournée, ±15° par pas de
2,5°) et une perspective marquée (nuage projeté à 3,3 rayons), retenus seulement s'ils gagnent plus que ce qui
sépare deux lectures ; puis l'étape 3 devient une recherche continue de l'azimut, de la hauteur, du roulis et
de la force de perspective (rayon de l'objet / distance du centre optique, de 0 = orthographique à 0,6) :
silhouettes d'abord pour le roulis et la distance, contours internes d'abord pour l'azimut et la hauteur, comme
l'affinage orthographique (`_camera_libre`). Sous une référence en perspective, les contours ne se superposent
à aucune vue droite de la grille : la lecture classée par les contours, celle que retiendrait la caméra
orthographique droite (la caméra libre la contient comme cas particulier), la meilleure en silhouette et sa
rivale éloignée sont donc toutes cherchées (`pose.departs_evalues`), et le choix se fait APRÈS cette recherche :
la silhouette départage deux caméras dont les recouvrements diffèrent d'au moins `MARGE_POSE_FAIBLE`, les
contours internes départagent celles qu'elle confond (`_preferee`). Deux départs sont le même quand leurs
orientations de caméra, roulis compris, sont à moins d'un demi-pas (`_angle_entre_cameras` : près du pôle, deux
cellules voisines ont presque la même direction mais pas le même haut d'image). La recherche essaie chaque
paramètre seul puis chaque paire (hauteur et distance, azimut et roulis près du pôle sont couplés). La
caméra retrouvée (`pose.roulis_deg`, `pose.distance_relative`, `pose.projection`) et la silhouette sous
l'orthographique droite AFFINÉE, celle de `camera_libre=False` (`pose.orthographique`, `pose.gain_recouvrement`),
sont rapportées. Le résumé `camera` donne l'élévation, le roulis, le champ et la focale, l'intervalle des
distances que la silhouette ne distingue pas (`incertitude_distance`, `distance_determinee` : une focale non
déterminée ne mesure rien, une limite le dit) et les paramètres restés sur une borne de leur recherche
(`en_butee` : ce n'est pas un optimum, une limite le dit).

Fond resté dans la silhouette. Un détourage automatique laisse souvent l'ombre portée au sol, ou le fond vu
par un trou (entre deux jambes, dans une anse), dans l'alpha de la référence ; l'ombre élargit en outre sa boîte,
donc décale tout son cadrage. Quand la référence garde son fond d'origine sous l'alpha nul (image de
générateur), `couleur_de_fond` repère les pixels de la silhouette dont la lumière est celle du fond atténuée
d'un même facteur sur les trois canaux (loi d'une ombre portée) ou non atténuée (fond vu par un trou), à la
précision mesurée sur le fond lui-même. Ceux que le modèle ne couvre pas sous la caméra retrouvée, en régions
d'au moins un pixel de grille de large, sont retirés de la silhouette de référence, la caméra est reprise
sur cette silhouette, et la mesure se fait sans eux. La silhouette brute reste rapportée
(`fond_dans_la_silhouette`). Un fond noir ou effacé (photo détourée) n'est pas lisible : rien n'est retiré.

Une pose imposée (`pose`) est prise comme point de départ de l'affinage — c'est ce que rend `retrouver`, une
caméra de la grille — sauf si elle porte `"affiner": false`. Si la marge de silhouette entre la meilleure lecture
et la meilleure lecture éloignée (plus de 45°) est faible, le rapport le dit et donne aussi la fidélité sous la
pose rivale, affinée de même ; le verdict choisira.

Mesures, toutes sans dimension ou en unités perceptuelles :

- **silhouette** : recouvrement (intersection sur union) ; écart de contour moyen — distance moyenne de chaque
  pixel de contour au contour de l'autre, dans les deux sens — rapporté à la taille (plus grande dimension de la
  silhouette sur la grille) ; part de la silhouette de référence que le modèle ne couvre pas, part du modèle
  qui sort de la référence.
- **source de l'albédo** : part des pixels du modèle dont la couleur vient d'une texture, de couleurs de
  sommets, d'un facteur constant de matériau, ou est inconnue. Un modèle sans texture ni couleur de sommet a une
  couleur DÉCLARÉE (un aplat par matériau) : son écart de couleur est mesuré, mais il compare un aplat à une
  photo, et le rapport le dit.
- **couleur** : écart CIEDE2000 entre les deux images en CIE Lab (illuminant D65), médiane et 90e centile, sur
  l'intérieur commun des deux silhouettes. À l'échelle fine (le pixel de la grille) et à l'échelle grossière
  (couleurs moyennées sur une gaussienne d'écart type 1/32 de la taille : les aplats sont-ils au bon endroit).
  Un ΔE00 d'environ 1 est le plus petit écart qu'un œil distingue ; 2 à 10 se voit d'un coup d'œil.
- **décalage global** : différence moyenne en Lab (modèle − référence), et le changement de lumière qui
  l'explique le mieux. Un changement d'exposition ou de balance multiplie chaque canal de la lumière linéaire
  par une constante : le gain par canal est le rapport des sommes sur l'intérieur commun. L'exposition est le
  logarithme en base 2 du rapport des luminances (en IL : +1 = le modèle est deux fois plus clair). Les écarts
  de couleur sont recalculés une fois ce gain appliqué au modèle : une différence d'éclairage n'y passe pas pour
  une erreur de texture. Un canal noir des deux côtés n'a rien à corriger (son gain est rapporté `None`) ; un
  canal noir d'un seul côté rend le gain indéfini : la correction n'est alors pas mesurée, l'écart brut l'est.
- **structure** : accord des contours internes. Corrélation des gradients de luminance L* (cosinus moyen pondéré
  des deux champs de gradient : 1 = mêmes contours aux mêmes endroits, 0 = sans rapport, négatif = inversés) à
  plusieurs échelles, après un lissage gaussien normalisé par la silhouette, sur l'intérieur commun éloigné des
  bords : le contour de la silhouette elle-même n'en fait pas partie.
- **recalage du contenu** : la même structure une fois les contours internes du modèle superposés à ceux de la
  référence par la meilleure translation (au plus 15 % de la taille), et cette translation rapportée à la
  taille. Elle sépare « les traits sont faux » de « les traits sont justes mais la silhouette les place
  ailleurs » (une chevelure plus large décale tout l'intérieur sans qu'aucun trait ne soit faux).
- **détail** : rapport de l'énergie haute fréquence de la luminance du modèle à celle de la référence (énergie
  de L* moins son lissage gaussien d'un pixel de grille). 1 = même netteté ; moins de 1 = plus mou ; plus de 1 =
  plus de détail fin, ou du bruit.

Échelle de mesure. Toutes les mesures d'image sont faites sur la grille où la silhouette mesure
`grille.taille_silhouette_px` pixels (`TAILLE_GRILLE`, ou moins si la référence est plus petite). Le détail
compare une bande de fréquences (un pixel de grille) et les centiles de ΔE comptent les pixels de bord des
aplats : tous deux dépendent de cette échelle — de l'ordre de 10 % entre des grilles de 128 et de 256 sur des
modèles réels. Seuls des rapports de même grille se comparent.

Étalonnage (`--etalonner`, 27/11/2026, remesuré le 28/11/2026 après la contre-preuve, onze livraisons des
bancs du 21/11/2026, tableau sous `output/3d/juge/fidelite/20261121_perspective/`) : sous la caméra libre, les
formes bonnes à l'œil recouvrent leur référence de 0,82 à 0,96 et les formes fausses de 0,63 à 0,76 ; sous la
caméra orthographique droite, les mêmes livraisons se chevauchaient (une bonne à 0,74, une fausse à 0,77). Un
pavé sans rapport recouvre ces onze références de 0,49 à 0,76. Les deux parts (référence non couverte, modèle
hors référence) ne séparent pas : l'ombre au sol restée dans l'alpha d'une référence pèse plus qu'un écart de
forme. Une mesure occupe au plus 0,94 Go de mémoire résidente (caméra libre) ; elle a duré de 72 à 505 s
(médiane 177 s) sur un poste partagé avec un serveur de langage occupant une douzaine de cœurs, de 34 à 89 s
sur le poste libre avec l'instrument d'avant la contre-preuve (hauteurs de -20° à 40°, verticale Z cherchée).

Le module mesure ; il ne juge pas. Limites physiques : une photo porte l'éclairage de sa prise de vue (ombres,
reflets) que l'albédo n'a pas ; seul son effet global est retiré par le gain, le reste compte dans l'écart de
couleur et dans la structure. Le détail compare la netteté de deux images, bruit de capteur et compression de
la référence compris. La caméra libre regarde le centre de la boîte de l'objet (pas de décentrement ni de
bascule de l'axe optique) et sa focale n'est retrouvée qu'à travers la distance ; l'azimut et la hauteur ne
s'écartent de la lecture de la grille que d'un pas de grille (deux fois au plus recentré). La loi du fond ne
distingue pas une matière neutre de la couleur exacte du fond assombri : seuls les pixels que le modèle ne
couvre pas sont retirés, si bien qu'une pièce manquante exactement de la couleur du fond assombri serait
retirée avec l'ombre. Le recalage interne ne corrige qu'une translation, ni une échelle ni une rotation.
Une silhouette unique ne sépare pas la pose de la forme : sur un pavé 1,25 fois trop large, une caméra à 5° de
la vraie recouvre déjà 0,863 contre 0,837 (mesuré le 27/11/2026), et la caméra retrouvée en absorbe 0,07 ; le
recouvrement sous la caméra libre est donc une borne haute de la fidélité de forme, pas une mesure de proportion.

Usage :
    python -m juge_3d.fidelite MAILLAGE REFERENCE_AVEC_ALPHA [--planche SORTIE.png]
    python -m juge_3d.fidelite --etalonner DOSSIER_DU_BANC [...] --sortie DOSSIER [--orthographique]
                               [--retirer-fond] [--reprendre]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d import pose_reference
from juge_3d import rendu as rendu_3d

SCHEMA = "aurora.juge-3d.fidelite.v3"

# Définitions de la mesure, pas des seuils de qualité.
TAILLE_GRILLE = 256               # plus grande dimension de la silhouette sur la grille de mesure (pixels)
TAILLE_GRILLE_MINIMALE = 32       # en dessous, une silhouette n'a plus de contours internes mesurables
MARGE_GRILLE = 8                  # pixels vides autour de la silhouette : place des lissages et des contours
SURECHANTILLONNAGE = 3            # rendu tramé à 3 échantillons par pixel de grille puis réduit en moyenne :
#                                   impair, un échantillon tombe au centre ; à 4 la mesure ne bouge plus
ECHELLE_GROSSIERE = 1.0 / 32.0    # écart type du lissage des aplats, rapporté à la taille
ECHELLES_STRUCTURE = (1.0, 2.0, 4.0)   # écarts types du lissage avant gradients, en pixels de grille à 256
ECHELLE_DETAIL = 1.0              # la haute fréquence est ce qu'un lissage d'un pixel de grille retire
# Relief non attesté (05/12/2026) : un pixel de la référence est « plat » quand son détail fin de luminance reste
# sous 1 L*. Origine : définition — un écart de 1 en L* est l'écart de clarté juste perceptible (CIELAB) ; en deçà,
# la référence ne montre aucun relief à cet endroit, et un relief du modèle n'y est attesté par rien.
PLAT_REFERENCE_L = 1.0
ECHELLE_RECALAGE = 4.0            # écart type (px de grille à 256) des contours qui servent au recalage interne
DEPLACEMENT_MAXIMAL = 0.15        # translation interne cherchée, rapportée à la taille : au-delà, ce n'est
#                                   plus un trait déplacé mais un autre contenu
INTERIEUR = 0.999                 # couverture à partir de laquelle un pixel de grille est entièrement intérieur
PIXELS_MINIMAUX = 16              # en deçà, une statistique sur l'intérieur commun n'a plus de sens
MARGE_POSE_FAIBLE = 0.05          # écart de recouvrement sous lequel deux lectures de pose sont confondues :
#                                   un pixel de contour sur les 128 px de la recherche de pose vaut ~2-3 %

# Recherche de la caméra.
TAILLE_RECHERCHE = 128            # grille des lectures de pose : les contours grossiers y sont lisibles, et un
#                                   rendu de 600 000 faces y coûte un dixième de seconde
ECHELLES_RECHERCHE = (2.0, 4.0)   # contours qui guident la pose (px de grille à 256) : les plus grossiers de la
#                                   structure, qui varient continûment quand la caméra tourne de quelques degrés
BANDE_SILHOUETTE = 0.10           # lectures plausibles : recouvrement à moins de 0,1 du meilleur. La silhouette
#                                   par nuage de points sur 128 px ne départage pas des vues plus proches (formes
#                                   rondes, symétries) ; au-delà, elle désigne bien une autre vue
PAS_AFFINAGE_DEG = (7.5, 3.75, 1.875, 0.9375)   # pas successifs de la recherche par motifs : du demi-pas de la
#                                   grille de 15° jusqu'à moins d'un degré
DEMI_PAS_AZIMUT = 0.5 * 360.0 / pose_reference.TOUR
DEMI_PAS_HAUTEUR = 0.5 * float(np.min(np.diff(sorted(pose_reference.HAUTEURS_DEG))))
HAUTEURS_BALAYAGE_DEG = tuple(float(h) for h in np.arange(-80.0, 80.0 + 1e-9, 2.0 * DEMI_PAS_HAUTEUR))
#                                   définition : toutes les hauteurs de vue, au pas de la grille de `pose_reference`
#                                   (20°), pôles exclus (la verticale n'y fixe plus le haut de l'image). La grille
#                                   de -20° à 40° bornait l'élévation cherchée à [-40°, 60°] : une référence vue à 70°
#                                   se lisait à -20° (contre-preuve du 21/11/2026, `elevation_70.json`)
AMELIORATION_MINIMALE = 1e-4      # un pas n'est accepté que s'il améliore l'accord au-delà du bruit d'arrondi

# Caméra libre : roulis et distance, cherchés après la lecture orthographique droite.
FORCE_PERSPECTIVE_MAXIMALE = 0.6  # force = rayon de l'objet / distance du centre optique ; 0 = orthographique
#                                   (distance infinie). Définition : à 0,6, la sphère de l'objet est vue sous
#                                   2 asin 0,6 = 73,7°, la diagonale entière d'un 28 mm (2 atan(21,6/28) = 75,4°) :
#                                   l'objet déborderait le champ d'un grand-angle courant. Mesuré le 27/11/2026 sur
#                                   les onze livraisons du banc : forces retrouvées de 0,05 à 0,25 sur les formes
#                                   bonnes à l'œil, la borne en laisse plus du double
FORCE_NULLE = 1e-9
PAS_FORCE = 0.1                   # premier pas de force, divisé par deux à chaque niveau comme les pas d'angle
#                                   (pas fin 0,0125). Mesuré le 27/11/2026 (contre-preuves et tests à réponse
#                                   connue) : distances de 2,5, 3, 6 et 8 rayons retrouvées à moins de 20 %
ECHELLE_FOND = 0.03               # écart type du prolongement du fond d'origine dans la silhouette, rapporté à
#                                   la taille de l'image : l'éclairage d'un fond de studio varie à grande échelle
COTE_FOND = 1024                  # le fond se lit sur une image réduite à au plus 1024 px de côté
FORCES_BALAYAGE = (0.0, 0.3)      # forces de perspective essayées sur la grille de silhouettes : orthographique
#                                   et une perspective marquée (3,3 rayons) ; la recherche continue part de la
#                                   plus proche. Définition : 0,3 est le milieu de [0, FORCE_PERSPECTIVE_MAXIMALE],
#                                   à au plus 0,3 de toute force cherchée, soit trois premiers pas de PAS_FORCE.
#                                   Chaque force ajoute une silhouette de nuage par cellule (~20 ms sur 600 000 faces)
PAS_ROULIS_BALAYAGE_DEG = 2.5   # roulis essayés sur la grille de silhouettes : l'erreur laissée (au plus
#                                   1,25°) déplace le bord d'une silhouette de 128 px d'au plus 1,4 px, assez peu
#                                   pour garder la bonne lecture parmi les plausibles ; l'affinage continu la reprend
ETENDUE_LIBRE = 2.0               # bornes d'azimut et de hauteur de la caméra libre, en demi-pas de la grille
#                                   (un pas entier, en arc pour l'azimut). Mesuré le 21/11/2026 : à un demi-pas, un
#                                   pavé vu à −20°, 30° et 3 rayons, parti de la cellule voisine de 330°, n'atteignait
#                                   pas sa caméra ; sans borne, un quadrilatère 1,6 fois trop large faisait tourner la
#                                   caméra de 21° et passer le recouvrement de 0,62 à 0,66 (absorbé)
NIVEAU_FIN = 2                    # niveaux de pas 0-1 : recherche grossière de chaque départ ; 2-3 : affinage
NIVEAU_REPRISE = 2                # la reprise sans fond part déjà près de la caméra : pas de 1,875° et 0,025
PAS_PRIS_MAXIMAL = 200            # pas acceptés au plus par recherche continue (garde contre un cycle)
ROULIS_MAXIMAL_DEG = 15.0         # une image penchée de plus de 15° n'est plus une vue de référence mais une
#                                   composition : au-delà, le roulis cherché absorberait une vraie inclinaison.
#                                   Mesuré le 27/11/2026 sur les onze livraisons du banc : roulis retrouvés de 0 à
#                                   3,75° sur les formes bonnes à l'œil (0 à 0,6° remesurés le 28/11/2026) ; la borne
#                                   en laisse quatre fois plus. Un
#                                   roulis resté sur la borne est rapporté (`camera.en_butee`), jamais pris pour juste

# CIE XYZ des primaires sRGB et blanc D65.
_RGB_VERS_XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],
                          [0.2126729, 0.7151522, 0.0721750],
                          [0.0193339, 0.1191920, 0.9503041]])
_BLANC_D65 = np.array([0.95047, 1.0, 1.08883])
_CANAUX = ("R", "V", "B")


def lineaire_vers_lab(rgb: np.ndarray) -> np.ndarray:
    """Lumière linéaire sRGB (… , 3) → CIE Lab D65."""
    xyz = np.asarray(rgb, dtype=np.float64) @ _RGB_VERS_XYZ.T / _BLANC_D65
    d = 6.0 / 29.0
    f = np.where(xyz > d ** 3, np.cbrt(np.maximum(xyz, 0.0)), xyz / (3 * d * d) + 4.0 / 29.0)
    return np.stack([116.0 * f[..., 1] - 16.0, 500.0 * (f[..., 0] - f[..., 1]), 200.0 * (f[..., 1] - f[..., 2])],
                    axis=-1)


def _luminance(rgb: np.ndarray) -> np.ndarray:
    return rgb @ _RGB_VERS_XYZ[1]


# ------------------------------------------------------------------------------------------ référence

def lire_reference(source: str | Path | np.ndarray) -> tuple[np.ndarray | None, np.ndarray | None, str | None]:
    """Référence détourée → (couleur linéaire (H, W, 3), couverture alpha (H, W) dans [0, 1], motif d'échec).

    Un tableau entier non signé est rapporté à son maximum (octets, 16 bits) ; un tableau réel doit être dans
    [0, 1]. Tout autre codage n'a pas d'échelle connue : il est refusé plutôt que deviné.
    """
    if isinstance(source, (str, Path)):
        from PIL import Image

        Image.MAX_IMAGE_PIXELS = None
        try:
            with Image.open(source) as im:
                if "A" not in im.getbands() and "transparency" not in im.info:
                    return None, None, "la référence n'a pas de canal alpha : aucune silhouette à comparer"
                tableau = np.asarray(im.convert("RGBA"))
        except (OSError, ValueError) as erreur:
            return None, None, "référence illisible : %s: %s" % (type(erreur).__name__, str(erreur)[:200])
    else:
        tableau = np.asarray(source)
    if tableau.ndim != 3 or tableau.shape[2] != 4:
        return None, None, "la référence doit être une image RGBA (H, W, 4), reçu %s" % (tableau.shape,)
    genre = tableau.dtype.kind
    if tableau.dtype == np.uint8:
        couleur = rendu_3d.SRGB_VERS_LINEAIRE[tableau[..., :3]]
        alpha = tableau[..., 3] / 255.0
    elif genre == "u":
        valeurs = tableau.astype(np.float64) / float(np.iinfo(tableau.dtype).max)
        couleur, alpha = rendu_3d.srgb_vers_lineaire(valeurs[..., :3]), valeurs[..., 3]
    elif genre == "f":
        valeurs = tableau.astype(np.float64)
        if not np.isfinite(valeurs).all():
            return None, None, "la référence contient des valeurs non finies"
        if valeurs.min() < 0.0 or valeurs.max() > 1.0:
            return None, None, ("référence en réels hors de [0, 1] (de %.4g à %.4g) : échelle inconnue, attendu "
                                "des entiers non signés ou des réels dans [0, 1]" % (valeurs.min(), valeurs.max()))
        couleur, alpha = rendu_3d.srgb_vers_lineaire(valeurs[..., :3]), valeurs[..., 3]
    else:
        return None, None, "référence de type %s : échelle inconnue" % tableau.dtype
    if not (alpha > 0.5).any():
        return None, None, "silhouette de référence vide (alpha nul partout)"
    return couleur, alpha, None


def couleur_de_fond(couleur_ref: np.ndarray, alpha_ref: np.ndarray) -> tuple[np.ndarray | None, dict[str, Any]]:
    """Pixels de la silhouette de référence dont la couleur est celle du fond d'origine, atténuée ou non.

    Un détourage automatique laisse souvent dans la silhouette ce qui n'est pas le sujet : l'ombre portée sur le
    sol du studio, le fond vu entre deux jambes ou dans l'anse d'une poignée. Une image de générateur détourée
    garde, sous son alpha nul, le fond d'origine : ce fond se prolonge dans la silhouette par une moyenne
    gaussienne normalisée de ses pixels (l'éclairage d'un fond de studio varie à grande échelle, `ECHELLE_FOND`
    de la taille de l'image). Une ombre portée sur ce fond en multiplie la lumière par un même facteur sur les
    trois canaux (elle retire de l'éclairement, elle ne teinte pas) ; le fond vu à travers un trou, lui, est le
    fond tel quel. D'où la loi : un pixel est « couleur de fond » si sa lumière linéaire vaut k × fond, avec
    0 < k ≤ 1, à la précision avec laquelle le fond lui-même suit ce prolongement. Cette précision est mesurée
    sur le fond, dans un anneau autour de la silhouette (99e centile de l'écart relatif hors de la droite du fond,
    et de |k − 1|) : aucun seuil de couleur n'est réglé à la main.

    La loi ne sait pas distinguer une matière neutre de la couleur du fond (un objet gris sur fond blanc qui
    serait exactement un fond assombri) : elle ne décide donc rien seule. `mesurer` ne retire de la silhouette de
    référence que ceux de ces pixels que le modèle ne couvre pas, en régions d'au moins un pixel de grille de
    large ; un pixel que le modèle couvre reste à comparer.

    Rend (masque à la résolution de la référence, ou None, et un rapport). Un fond noir ou effacé (alpha nul sur
    du noir, cas des photos détourées) ne porte aucune ombre lisible : None, avec le motif.
    """
    from scipy import ndimage

    silhouette = alpha_ref > 0.5
    rapport: dict[str, Any] = {}
    # Le travail se fait sur une image réduite (au plus `COTE_FOND` px), le masque est rendu à pleine résolution.
    h, w = alpha_ref.shape
    reduction = max(1, int(np.ceil(max(h, w) / COTE_FOND)))
    hr, wr = h // reduction, w // reduction
    if min(hr, wr) < 8:
        return None, {"mesurable": False, "motif": "référence trop petite pour lire son fond"}

    def reduire(t: np.ndarray) -> np.ndarray:
        t = t[:hr * reduction, :wr * reduction]
        return t.reshape(hr, reduction, wr, reduction, *t.shape[2:]).mean(axis=(1, 3))

    lin = reduire(couleur_ref)
    alpha = reduire(alpha_ref)
    sil = alpha > 0.5
    fond = ndimage.binary_erosion(alpha <= 0.0, iterations=2, border_value=1)
    if fond.sum() < PIXELS_MINIMAUX:
        return None, {"mesurable": False, "motif": "aucun pixel de fond autour du sujet"}
    luminance_fond = float(np.median(_luminance(lin[fond])))
    if luminance_fond <= rendu_3d.SRGB_VERS_LINEAIRE[1]:
        return None, {"mesurable": False, "motif": "fond d'origine noir ou effacé sous l'alpha : une ombre n'y est pas "
                                                   "lisible, la silhouette de référence est prise telle quelle"}
    sigma = ECHELLE_FOND * max(hr, wr)
    poids = ndimage.gaussian_filter(fond.astype(np.float64), sigma)
    prolonge = np.stack([ndimage.gaussian_filter(lin[..., k] * fond, sigma) for k in range(3)], axis=-1) \
        / np.maximum(poids, 1e-12)[..., None]
    norme2 = np.maximum((prolonge ** 2).sum(axis=-1), 1e-12)
    k = (lin * prolonge).sum(axis=-1) / norme2
    ecart = np.linalg.norm(lin - k[..., None] * prolonge, axis=-1) / np.sqrt(norme2)
    distance = ndimage.distance_transform_edt(~sil)
    anneau = fond & (distance <= ECHELLE_FOND * max(hr, wr))
    if anneau.sum() < PIXELS_MINIMAUX:
        anneau = fond
    tol_ecart = float(np.percentile(ecart[anneau], 99))
    tol_k = float(np.percentile(np.abs(k[anneau] - 1.0), 99))
    candidat = sil & (ecart <= tol_ecart) & (k > 0) & (k <= 1.0 + tol_k)
    # Retour à pleine résolution : chaque pixel prend la décision du bloc qui le contient.
    plein = np.zeros((h, w), dtype=bool)
    plein[:hr * reduction, :wr * reduction] = np.repeat(np.repeat(candidat, reduction, axis=0), reduction, axis=1)
    plein &= silhouette
    rapport.update({"mesurable": True, "luminance_fond": round(luminance_fond, 5),
                    "tolerance_ecart_relatif": round(tol_ecart, 5), "tolerance_attenuation": round(tol_k, 5),
                    "part_silhouette_couleur_de_fond": round(float(plein.sum()) / max(int(silhouette.sum()), 1), 6)})
    return plein, rapport


def _sans_fond_exterieur(alpha_ref: np.ndarray, fond: np.ndarray) -> np.ndarray:
    """Alpha de la référence pour la RECHERCHE de caméra : sans les régions couleur de fond reliées au bord
    extérieur de la silhouette.

    La caméra se cherche sur la silhouette, avant que le modèle ne puisse dire ce qu'il couvre : une ombre au sol
    restée dans l'alpha (un cinquième de la silhouette sur un pavé vu de 20°) y mène à une vue fausse, sous
    laquelle le modèle couvre l'ombre et rien n'est retiré. Une ombre portée ou le fond vu entre deux jambes
    touchent le bord extérieur de la silhouette ; le verre d'une lanterne ou une matière neutre au milieu du
    sujet, non. Les régions sont lues après une ouverture d'un pixel de grille (les pixels isolés d'une matière
    neutre disparaissent). La mesure finale, elle, ne retire que ce que le modèle ne couvre pas sous la caméra
    trouvée (`_retirer_le_fond`).
    """
    from scipy import ndimage

    silhouette = alpha_ref > 0.5
    lignes, colonnes = np.nonzero(silhouette)
    rayon = max(1, int(round(max(np.ptp(lignes), np.ptp(colonnes)) / TAILLE_GRILLE)))
    regions = ndimage.binary_opening(fond, structure=np.ones((3, 3), dtype=bool), iterations=rayon)
    bord = silhouette & ~ndimage.binary_erosion(silhouette, border_value=0)
    etiquettes, nombre = ndimage.label(regions)
    if not nombre:
        return alpha_ref
    touchent = np.unique(etiquettes[bord & regions])
    exterieur = np.isin(etiquettes, touchent[touchent > 0])
    # Les régions retenues reprennent tous leurs pixels couleur de fond (l'ouverture en a rogné les bords et les
    # abords des pixels bruités) : sinon les restes, épars au bord de l'ombre, élargiraient la boîte de la
    # silhouette, donc tout son cadrage.
    pleines, _ = ndimage.label(fond)
    exterieur = np.isin(pleines, np.unique(pleines[exterieur]))
    net = silhouette & ~exterieur
    # Restes isolés plus petits qu'un pixel de grille : sans mesure possible, ils ne feraient que déplacer la boîte.
    morceaux, n = ndimage.label(net)
    if n > 1:
        aires = ndimage.sum(net, morceaux, np.arange(1, n + 1))
        net &= np.isin(morceaux, 1 + np.flatnonzero(aires >= rayon * rayon))
    return np.where(net, alpha_ref, 0.0)


def _grille_vers_source(masque: np.ndarray, forme: tuple[int, int], cadre: tuple[float, float, float, float],
                        cote: int) -> np.ndarray:
    """Masque de la grille de mesure ramené aux pixels de l'image source (inverse du cadrage de `_ramener`)."""
    x0, x1, y0, y1 = cadre
    pas = max(x1 - x0, y1 - y0) / cote
    taille = masque.shape[0]
    debut_x = 0.5 * (x0 + x1) - 0.5 * taille * pas
    debut_y = 0.5 * (y0 + y1) - 0.5 * taille * pas
    colonnes = np.floor((np.arange(forme[1]) + 0.5 - debut_x) / pas).astype(np.int64)
    lignes = np.floor((np.arange(forme[0]) + 0.5 - debut_y) / pas).astype(np.int64)
    dans_c = (colonnes >= 0) & (colonnes < masque.shape[1])
    dans_l = (lignes >= 0) & (lignes < masque.shape[0])
    sortie = np.zeros(forme, dtype=bool)
    sortie[np.ix_(dans_l, dans_c)] = masque[np.ix_(lignes[dans_l], colonnes[dans_c])]
    return sortie


def _retirer_le_fond(modele: rendu_3d.ModeleTexture, alpha_ref: np.ndarray, alpha_cadre: np.ndarray,
                     fond: np.ndarray, position: np.ndarray, verticale: str, distance: float | None,
                     roulis: float) -> tuple[np.ndarray, float]:
    """Alpha de référence sans les pixels couleur de fond que le modèle ne couvre pas sous cette caméra.

    Le modèle est cadré sur la silhouette `alpha_cadre`, celle sur laquelle la caméra a été cherchée (sans le
    fond relié au bord) : c'est elle qu'il reproduit. Le cadrer sur la silhouette brute l'étirerait jusqu'au
    bout de l'ombre, et il couvrirait l'ombre qu'il doit révéler (mesuré le 21/11/2026 : une ombre de 21 % de la
    silhouette n'était retirée qu'à 9 %, et le pavé juste ne recouvrait plus que 0,72). La couverture du modèle
    est ramenée aux pixels de la référence ; hors de la grille, il ne couvre rien. Seules les régions d'au moins
    un pixel de grille de large comptent (ouverture morphologique d'un demi-pixel de grille de rayon) : un
    liseré le long d'un contour mal superposé n'est pas une ombre, il reste à comparer. Rend (alpha, part
    retirée de la silhouette de référence).
    """
    from scipy import ndimage

    cadre = _cadre(alpha_cadre)
    if cadre is None:
        return alpha_ref, 0.0
    x0, x1, y0, y1 = cadre
    cote = min(TAILLE_GRILLE, int(np.ceil(max(x1 - x0, y1 - y0))))
    _, sur_grille = _vue_sur_grille(modele, position, verticale, cote, SURECHANTILLONNAGE, distance, roulis)
    if sur_grille is None:
        return alpha_ref, 0.0
    silhouette = alpha_ref > 0.5
    couvert = _grille_vers_source(sur_grille[1] > 0.5, alpha_ref.shape, cadre, cote)
    candidat = silhouette & fond & ~couvert
    pas = max(x1 - x0, y1 - y0) / cote
    rayon = max(1, int(round(0.5 * pas)))
    noyau = ndimage.binary_opening(candidat, structure=np.ones((3, 3), dtype=bool), iterations=rayon)
    if not noyau.any():
        return alpha_ref, 0.0
    # Les régions retenues reprennent tous leurs pixels (l'ouverture en a rogné les bords), comme dans
    # `_sans_fond_exterieur`.
    regions, _ = ndimage.label(candidat, structure=np.ones((3, 3), dtype=bool))
    retire = np.isin(regions, np.unique(regions[noyau]))
    net = silhouette & ~retire
    # Restes que le modèle ne couvre pas, détachés du reste et plus petits qu'un pixel de grille (grain d'une
    # ombre bruitée au bord de la région retirée) : sans mesure possible, ils ne feraient que déplacer la boîte
    # de la silhouette, donc tout son cadrage (mesuré : des points épars au bout de l'ombre réduisaient la
    # référence de 15 % sur la grille et le pavé juste ne recouvrait plus que 0,65).
    morceaux, n = ndimage.label(net, structure=np.ones((3, 3), dtype=bool))
    if n > 1:
        aires = ndimage.sum(net, morceaux, np.arange(1, n + 1))
        touches = ndimage.maximum(couvert, morceaux, np.arange(1, n + 1)) > 0
        restes = np.isin(morceaux, 1 + np.flatnonzero((aires < pas * pas) & ~touches))
        retire |= restes
    retire &= silhouette
    return np.where(retire, 0.0, alpha_ref), float(retire.sum()) / max(int(silhouette.sum()), 1)


# ----------------------------------------------------------------------------------- grille commune

def _cadre(couverture: np.ndarray) -> tuple[float, float, float, float] | None:
    """Boîte de la silhouette (x0, x1, y0, y1) en coordonnées de BORD de pixel, à la fraction de pixel près.

    Le bord est là où le profil de couverture (son maximum par colonne, ou par ligne) franchit la moitié : la
    couverture cumulée des deux pixels qui encadrent ce franchissement dit où passe le bord entre eux. Une
    silhouette binaire rend sa boîte de pixels entière ; un alpha adouci la place au dixième de pixel.
    """
    bornes = []
    for axe in (0, 1):
        profil = couverture.max(axis=axe)
        dedans = np.flatnonzero(profil > 0.5)
        if not len(dedans):
            return None
        premier, dernier = int(dedans[0]), int(dedans[-1])
        avant = float(profil[premier - 1]) if premier > 0 else 0.0
        apres = float(profil[dernier + 1]) if dernier + 1 < len(profil) else 0.0
        bornes += [premier + 1.0 - min(1.0, avant + float(profil[premier])),
                   dernier + min(1.0, float(profil[dernier]) + apres)]
    return bornes[0], bornes[1], bornes[2], bornes[3]


def _matrice_de_surface(sortie: int, source: int, debut: float, pas: float) -> tuple[np.ndarray, int, int]:
    """Moyenne de surface 1-D : le pixel i de la grille couvre [debut + i·pas, debut + (i+1)·pas] de la source.

    Rend la matrice (sortie × colonnes utiles) et la plage [c0, c1) des colonnes source qu'elle lit. Une source
    lue hors de ses bords compte pour vide : le fond n'est jamais inventé.
    """
    a = debut + pas * np.arange(sortie, dtype=np.float64)[:, None]
    c0 = int(np.clip(np.floor(debut), 0, source))
    c1 = int(np.clip(np.ceil(debut + pas * sortie), c0, source))
    x = np.arange(c0, c1, dtype=np.float64)[None, :]
    recouvre = np.clip(np.minimum(x + 1.0, a + pas) - np.maximum(x, a), 0.0, None)
    return recouvre / pas, c0, c1


def _ramener(couleur: np.ndarray, couverture: np.ndarray, poids: np.ndarray, cote: int,
             cadre: tuple[float, float, float, float] | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Silhouette cadrée sur sa boîte, plus grande dimension = `cote`, centrée sur une grille avec marge.

    `couverture` dit où est l'objet, `poids` où sa couleur est connue (≤ couverture). Rend (couleur, couverture,
    poids) sur la grille ; la couleur est la moyenne pondérée des pixels source, jamais mêlée au fond.
    `cadre` : boîte exacte quand on la connaît (un rendu connaît l'étendue projetée de ses sommets), sinon
    estimée sur la couverture. Le rééchantillonnage est une moyenne de surface exacte, à échelle et décalage
    quelconques : le centre de la boîte tombe au centre de la grille à la fraction de pixel près, au lieu du
    demi-pixel dont un cadrage entier déplacerait tout l'intérieur quand la boîte gagne ou perd un pixel.
    """
    x0, x1, y0, y1 = cadre if cadre is not None else _cadre(couverture)
    pas = max(x1 - x0, y1 - y0) / cote
    taille = cote + 2 * MARGE_GRILLE
    ax, c0, c1 = _matrice_de_surface(taille, couverture.shape[1], 0.5 * (x0 + x1) - 0.5 * taille * pas, pas)
    ay, r0, r1 = _matrice_de_surface(taille, couverture.shape[0], 0.5 * (y0 + y1) - 0.5 * taille * pas, pas)

    def reduire(tableau: np.ndarray) -> np.ndarray:
        return ay @ np.asarray(tableau[r0:r1, c0:c1], dtype=np.float64) @ ax.T

    p = reduire(poids)
    pre = np.stack([reduire(couleur[..., k] * poids) for k in range(3)], axis=-1)
    return (pre / np.maximum(p, 1e-12)[..., None], np.clip(reduire(couverture), 0.0, 1.0), np.clip(p, 0.0, 1.0))


def _lisser(valeurs: np.ndarray, poids: np.ndarray, sigma: float) -> np.ndarray:
    """Lissage gaussien normalisé : seuls les pixels de poids non nul y contribuent (le fond n'y entre pas)."""
    from scipy import ndimage

    w = ndimage.gaussian_filter(poids, sigma, mode="constant")
    if valeurs.ndim == 3:
        v = np.stack([ndimage.gaussian_filter(valeurs[..., k] * poids, sigma, mode="constant")
                      for k in range(valeurs.shape[2])], axis=-1)
        return v / np.maximum(w, 1e-12)[..., None]
    return ndimage.gaussian_filter(valeurs * poids, sigma, mode="constant") / np.maximum(w, 1e-12)


def _contour(masque: np.ndarray) -> np.ndarray:
    from scipy import ndimage

    return masque & ~ndimage.binary_erosion(masque, border_value=0)


def _statistiques_de(ecarts: np.ndarray) -> dict[str, float]:
    return {"mediane": round(float(np.median(ecarts)), 4), "centile_90": round(float(np.percentile(ecarts, 90)), 4)}


def _vue_sur_grille(modele: rendu_3d.ModeleTexture, position: np.ndarray, verticale: str, cote: int,
                    surechantillonnage: int, distance: float | None = None, roulis: float = 0.0
                    ) -> tuple[rendu_3d.Rendu, tuple[np.ndarray, np.ndarray, np.ndarray] | None]:
    """Rendu dont la plus grande étendue occupe exactement `surechantillonnage × cote` pixels, ramené à `cote`."""
    vue = rendu_3d.rendre(modele, position, verticale, surechantillonnage * cote + 2 * rendu_3d.MARGE_PX,
                          distance, roulis)
    if not vue.mesurable:
        return vue, None
    connu = vue.albedo_connu.astype(np.float64)
    albedo = np.where(vue.albedo_connu[..., None], vue.albedo, 0.0)
    return vue, _ramener(albedo, vue.couverture.astype(np.float64), connu, cote, vue.camera["cadre_px"])


# ------------------------------------------------------------------------------------------- mesures

def _silhouettes(m: np.ndarray, r: np.ndarray, cote: int) -> dict[str, Any]:
    from scipy import ndimage

    inter, union = int((m & r).sum()), int((m | r).sum())
    cm, cr = _contour(m), _contour(r)
    vers_r = ndimage.distance_transform_edt(~cr)[cm]
    vers_m = ndimage.distance_transform_edt(~cm)[cr]
    ecarts = np.concatenate([vers_r, vers_m])
    return {"recouvrement": round(inter / union, 6) if union else 0.0,
            "ecart_contour_moyen": round(float(ecarts.mean()) / cote, 6),
            "ecart_contour_centile_95": round(float(np.percentile(ecarts, 95)) / cote, 6),
            "part_reference_non_couverte": round(float((r & ~m).sum()) / max(int(r.sum()), 1), 6),
            "part_modele_hors_reference": round(float((m & ~r).sum()) / max(int(m.sum()), 1), 6)}


def _ecarts_couleur(lab_m: np.ndarray, lab_r: np.ndarray) -> dict[str, float]:
    from skimage.color import deltaE_ciede2000

    return _statistiques_de(deltaE_ciede2000(lab_m, lab_r))


def _correlation_gradients(lm: np.ndarray, lr: np.ndarray, region: np.ndarray) -> float | None:
    gy_m, gx_m = np.gradient(lm)
    gy_r, gx_r = np.gradient(lr)
    produit = (gx_m * gx_r + gy_m * gy_r)[region].sum()
    norme = np.sqrt((gx_m ** 2 + gy_m ** 2)[region].sum() * (gx_r ** 2 + gy_r ** 2)[region].sum())
    return float(produit / norme) if norme > 0 else None


def _decaler(tableau: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """Translation entière, vide (zéro) là où rien n'entre : jamais d'enroulement d'un bord sur l'autre."""
    sortie = np.zeros_like(tableau)
    h, w = tableau.shape[:2]
    sortie[max(dy, 0):h + min(dy, 0), max(dx, 0):w + min(dx, 0)] = \
        tableau[max(-dy, 0):h + min(-dy, 0), max(-dx, 0):w + min(-dx, 0)]
    return sortie


def _structure(l_m: np.ndarray, poids_m: np.ndarray, l_r: np.ndarray, poids_r: np.ndarray,
               interieur: np.ndarray, facteur: float,
               echelles: tuple[float, ...] = ECHELLES_STRUCTURE) -> dict[str, float]:
    from scipy import ndimage

    par_echelle = {}
    for s in echelles:
        sigma = s * facteur
        # Le gradient lit un pixel de part et d'autre, le lissage normalisé s'étend sur deux écarts types :
        # en deçà, un pixel voit encore le bord de l'une des silhouettes.
        region = ndimage.binary_erosion(interieur, iterations=int(np.ceil(2 * sigma)) + 1)
        if region.sum() < PIXELS_MINIMAUX:
            continue
        c = _correlation_gradients(_lisser(l_m, poids_m, sigma), _lisser(l_r, poids_r, sigma), region)
        if c is not None:
            par_echelle["%.3g" % s] = round(c, 4)
    return par_echelle


def _relief(vue: rendu_3d.Rendu, cote: int, region: np.ndarray, l_r: np.ndarray, poids_r: np.ndarray,
            sigma_d: float) -> dict[str, Any]:
    """Relief du modèle que la référence n'atteste pas.

    Le relief fin d'une surface se lit dans ses normales géométriques, sans éclairage ni texture : à chaque pixel du
    rendu sur-échantillonné, l'angle entre la normale de la face vue et la normale moyenne de son voisinage (même
    échelle que le détail, un pixel de grille). Une surface lisse ou à grandes facettes rend un angle faible, une
    surface granuleuse un angle fort, quelle que soit la couleur peinte dessus. L'angle est ramené sur la grille de
    mesure, puis lu seulement là où la référence est plate (moyenne quadratique locale du détail de luminance sous
    `PLAT_REFERENCE_L`) : un relief
    que la photo montre (rides, plis, sculpture éclairée) y crée du détail de luminance et n'est pas compté.
    Rend la moyenne quadratique de l'angle en degrés sur cette zone (`angle_rms_deg`), et pour information le même
    angle là où la référence montre du détail.
    """
    couverture = vue.couverture.astype(np.float64)
    n = np.where(vue.couverture[..., None], np.nan_to_num(vue.normale), 0.0)
    lisse = _lisser(n, couverture, sigma_d * SURECHANTILLONNAGE)
    norme = np.linalg.norm(lisse, axis=-1)
    cos = np.clip((n * lisse).sum(axis=-1) / np.maximum(norme, 1e-12), -1.0, 1.0)
    angle = np.where(vue.couverture & (norme > 1e-6), np.degrees(np.arccos(cos)), 0.0)
    carre, _, poids = _ramener(np.repeat((angle ** 2)[..., None], 3, axis=-1), couverture, couverture, cote,
                              vue.camera["cadre_px"])
    if carre.shape[:2] != region.shape:
        return {"mesurable": False, "motif": "grille du relief différente de celle de la référence"}
    # Le détail se lit en moyenne quadratique sur le voisinage que le lissage couvre (deux écarts types) : un grain de
    # photo passe par zéro d'un pixel à l'autre, et un pixel isolé sous le seuil n'est pas une zone plate.
    detail_r = l_r - _lisser(l_r, poids_r, sigma_d)
    local_r = np.sqrt(np.maximum(_lisser(detail_r ** 2, poids_r, 2.0 * sigma_d), 0.0))
    plat = region & (local_r < PLAT_REFERENCE_L)
    montre = region & ~plat
    rapport: dict[str, Any] = {"part_reference_plate": round(float(plat.sum()) / max(int(region.sum()), 1), 4),
                               "seuil_plat_l": PLAT_REFERENCE_L}
    if plat.sum() < PIXELS_MINIMAUX:
        rapport.update({"mesurable": False, "motif": "la référence ne montre presque aucune zone plate"})
        return rapport
    rapport.update({"mesurable": True,
                    "angle_rms_deg": round(float(np.sqrt(np.mean(carre[..., 0][plat]))), 4),
                    "angle_rms_deg_sur_detail_montre": (round(float(np.sqrt(np.mean(carre[..., 0][montre]))), 4)
                                                       if montre.sum() >= PIXELS_MINIMAUX else None)})
    return rapport


def _recalage_contenu(l_m: np.ndarray, poids_m: np.ndarray, l_r: np.ndarray, poids_r: np.ndarray,
                      cote: int) -> tuple[int, int] | None:
    """Translation du modèle qui superpose le mieux ses contours internes à ceux de la référence.

    La silhouette place les traits là où sa boîte les met ; une chevelure plus large ou un bras écarté déplace
    tout l'intérieur sans qu'aucun trait ne soit faux. Les champs de gradient lissés à l'échelle grossière sont
    corrélés pour toutes les translations à la fois (transformée de Fourier), dans la limite d'un déplacement
    de `DEPLACEMENT_MAXIMAL` × taille.
    """
    from scipy import ndimage, signal

    sigma = ECHELLE_RECALAGE * cote / 256.0
    champs = []
    for l, poids in ((l_m, poids_m), (l_r, poids_r)):
        region = ndimage.binary_erosion(poids >= INTERIEUR, iterations=int(np.ceil(2 * sigma)) + 1)
        gy, gx = np.gradient(_lisser(l, poids, sigma))
        champs.append((gx * region, gy * region))
    (mx, my), (rx, ry) = champs
    energie = np.sqrt(float((mx ** 2 + my ** 2).sum()) * float((rx ** 2 + ry ** 2).sum()))
    if energie <= 0:
        return None
    # c[k + (h-1, w-1)] = Σ_p ref(p + k) · modèle(p) : le modèle décalé de k s'aligne sur la référence.
    c = signal.fftconvolve(rx, mx[::-1, ::-1], mode="full") + signal.fftconvolve(ry, my[::-1, ::-1], mode="full")
    h, w = l_m.shape
    rayon = int(np.ceil(DEPLACEMENT_MAXIMAL * cote))
    fenetre = c[h - 1 - rayon:h + rayon, w - 1 - rayon:w + rayon]
    iy, ix = np.unravel_index(int(np.argmax(fenetre)), fenetre.shape)
    return int(iy - rayon), int(ix - rayon)


def _gain_de_lumiere(m_px: np.ndarray, r_px: np.ndarray) -> dict[str, Any]:
    """Gain par canal (référence / modèle) en lumière linéaire sur l'intérieur commun, et ce qui en est défini."""
    somme_m, somme_r = m_px.sum(axis=0), r_px.sum(axis=0)
    defini = (somme_m > 0) & (somme_r > 0)
    noir_des_deux_cotes = (somme_m <= 0) & (somme_r <= 0)
    lum_m, lum_r = float(_luminance(m_px).sum()), float(_luminance(r_px).sum())
    sortie: dict[str, Any] = {
        # Un canal noir des deux côtés n'a rien à corriger : il garde sa valeur (gain 1), rapporté None.
        "gain": np.where(defini, somme_r / np.where(defini, somme_m, 1.0), 1.0),
        "defini": defini, "noirs": [c for c, k in zip(_CANAUX, noir_des_deux_cotes) if k],
        "exposition": lum_r / lum_m if lum_m > 0 and lum_r > 0 else None, "motif": None}
    seul = ~defini & ~noir_des_deux_cotes
    if seul.any():
        sortie["motif"] = ("canal %s noir d'un seul côté : aucun gain de lumière ne le rend, correction indéfinie"
                           % ", ".join(c for c, k in zip(_CANAUX, seul) if k))
    elif sortie["exposition"] is None:
        sortie["motif"] = "luminance nulle d'un côté : exposition indéfinie"
    return sortie


def _non_mesurable(rapport: dict[str, Any], motif: str) -> tuple[dict[str, Any], dict[str, np.ndarray]]:
    rapport.update({"mesurable": False, "motif": motif})
    return rapport, {}


def _mesures(modele: rendu_3d.ModeleTexture, couleur_ref: np.ndarray, alpha_ref: np.ndarray,
             position: np.ndarray, verticale: str, distance: float | None = None, roulis: float = 0.0
             ) -> tuple[dict[str, Any], dict[str, np.ndarray]]:
    from scipy import ndimage

    lignes, colonnes = np.nonzero(alpha_ref > 0.5)
    taille_ref = int(max(np.ptp(lignes), np.ptp(colonnes)) + 1)
    # La grille ne dépasse jamais la référence : l'agrandir inventerait un détail qu'elle n'a pas.
    cote = min(TAILLE_GRILLE, taille_ref)
    rapport: dict[str, Any] = {"grille": {"taille_silhouette_px": cote, "taille_reference_px": taille_ref,
                                          "surechantillonnage": SURECHANTILLONNAGE}}
    if cote < TAILLE_GRILLE_MINIMALE:
        return _non_mesurable(rapport, "silhouette de référence trop petite (%d px de plus grande dimension)"
                              % taille_ref)
    vue, sur_grille = _vue_sur_grille(modele, position, verticale, cote, SURECHANTILLONNAGE, distance, roulis)
    rapport["limites"] = list(vue.limites)
    if sur_grille is None:
        return _non_mesurable(rapport, "le modèle ne couvre aucun pixel depuis cette caméra")
    cm_lin, couv_m, poids_m = sur_grille
    cr_lin, couv_r, poids_r = _ramener(couleur_ref, alpha_ref, alpha_ref, cote)
    sil_m, sil_r = couv_m > 0.5, couv_r > 0.5
    rapport["silhouette"] = _silhouettes(sil_m, sil_r, cote)
    meta = vue.metadonnees()
    rapport["part_albedo_connu"] = meta["part_albedo_connu"]
    rapport["source_albedo"] = meta["source_albedo"]
    aplat = meta["source_albedo"]["facteur_seul"]
    if aplat > 0:
        rapport["limites"].append("couleur de base d'un facteur constant de matériau (sans texture ni couleur de "
                                  "sommet) sur %.2f %% des pixels : un aplat déclaré, pas une texture"
                                  % (100.0 * aplat))
    images = {"modele": cm_lin, "reference": cr_lin, "masque_modele": sil_m, "masque_reference": sil_r}

    # L'intérieur commun : pixels de grille entièrement couverts dans les deux images, couleur connue.
    interieur = (poids_m >= INTERIEUR) & (poids_r >= INTERIEUR)
    if interieur.sum() < PIXELS_MINIMAUX:
        if not meta["part_albedo_connu"]:
            motif = "couleur de base inconnue sur tout le modèle vu (%s)" % (
                "; ".join(vue.limites) or "aucune couleur déclarée")
        elif (poids_m >= INTERIEUR).sum() < PIXELS_MINIMAUX:
            motif = "couleur de base connue sur trop peu de pixels du modèle"
        else:
            motif = "intérieur commun des silhouettes vide"
        rapport["couleur"] = {"mesurable": False, "motif": motif}
        rapport.update({"mesurable": False, "motif": motif})
        return rapport, images

    m_px, r_px = cm_lin[interieur], cr_lin[interieur]
    lumiere = _gain_de_lumiere(m_px, r_px)
    corrigeable = lumiere["motif"] is None
    lab_m, lab_r = lineaire_vers_lab(cm_lin), lineaire_vers_lab(cr_lin)
    sigma_g = ECHELLE_GROSSIERE * cote
    gros_m = lineaire_vers_lab(_lisser(cm_lin, poids_m, sigma_g))
    gros_r = lineaire_vers_lab(_lisser(cr_lin, poids_r, sigma_g))
    decalage = (lab_m - lab_r)[interieur].mean(axis=0)
    rapport["couleur"] = {
        "mesurable": True,
        "pixels_compares": int(interieur.sum()),
        "fine": _ecarts_couleur(lab_m[interieur], lab_r[interieur]),
        "grossiere": _ecarts_couleur(gros_m[interieur], gros_r[interieur])}
    global_: dict[str, Any] = {
        "moyenne_lab": {"L": round(float(decalage[0]), 4), "a": round(float(decalage[1]), 4),
                        "b": round(float(decalage[2]), 4)},
        "exposition_ev": None if lumiere["exposition"] is None else round(float(-np.log2(lumiere["exposition"])), 4),
        "gain_lineaire_rvb": [round(float(g), 5) if d else None for g, d in zip(lumiere["gain"], lumiere["defini"])],
        "balance_rvb": [round(float(g / lumiere["exposition"]), 5) if d and lumiere["exposition"] else None
                        for g, d in zip(lumiere["gain"], lumiere["defini"])]}
    if lumiere["noirs"]:
        global_["canaux_noirs_des_deux_cotes"] = lumiere["noirs"]
    if corrigeable:
        cm_corrige = cm_lin * lumiere["gain"]
        lab_mc = lineaire_vers_lab(cm_corrige)
        gros_mc = lineaire_vers_lab(_lisser(cm_corrige, poids_m, sigma_g))
        residu = (lab_mc - lab_r)[interieur].mean(axis=0)
        rapport["couleur"]["fine_apres_correction"] = _ecarts_couleur(lab_mc[interieur], lab_r[interieur])
        rapport["couleur"]["grossiere_apres_correction"] = _ecarts_couleur(gros_mc[interieur], gros_r[interieur])
        global_["correction"] = {"mesurable": True}
        global_["moyenne_lab_apres_correction"] = {"L": round(float(residu[0]), 4), "a": round(float(residu[1]), 4),
                                                   "b": round(float(residu[2]), 4)}
    else:
        lab_mc = lab_m
        global_["correction"] = {"mesurable": False, "motif": lumiere["motif"]}
        rapport["couleur"]["apres_correction"] = {"mesurable": False, "motif": lumiere["motif"]}
    rapport["decalage_global"] = global_

    # Structure et détail : luminance perceptuelle du modèle corrigé de l'exposition, loin des bords.
    l_m, l_r = lab_mc[..., 0], lab_r[..., 0]
    facteur = cote / 256.0
    structure = _structure(l_m, poids_m, l_r, poids_r, interieur, facteur)
    if structure:
        rapport["structure"] = {"mesurable": True,
                                "correlation_gradients": round(float(np.mean(list(structure.values()))), 4),
                                "par_echelle": structure}
        if not corrigeable:
            rapport["structure"]["luminance"] = "non corrigée (gain de lumière indéfini)"
    else:
        rapport["structure"] = {"mesurable": False, "motif": "intérieur commun trop étroit ou sans contraste"}

    # Même mesure une fois les contours internes superposés par translation : elle sépare « les traits sont
    # faux » de « les traits sont justes mais la silhouette les place ailleurs ».
    k = _recalage_contenu(l_m, poids_m, l_r, poids_r, cote)
    if k is None:
        rapport["recalage_contenu"] = {"mesurable": False, "motif": "aucun contour interne à superposer"}
    else:
        dy, dx = k
        poids_k = _decaler(poids_m, dy, dx)
        lab_k = _decaler(lab_mc, dy, dx)
        interieur_k = (poids_k >= INTERIEUR) & (poids_r >= INTERIEUR)
        structure_k = _structure(lab_k[..., 0], poids_k, l_r, poids_r, interieur_k, facteur)
        recale: dict[str, Any] = {"mesurable": bool(structure_k),
                                  "deplacement_relatif": [round(dx / cote, 5), round(dy / cote, 5)]}
        if structure_k:
            recale["correlation_gradients"] = round(float(np.mean(list(structure_k.values()))), 4)
            recale["par_echelle"] = structure_k
            cle = "couleur_fine_apres_correction" if corrigeable else "couleur_fine"
            recale[cle] = _ecarts_couleur(lab_k[interieur_k], lab_r[interieur_k])
        else:
            recale["motif"] = "intérieur commun trop étroit après translation"
        rapport["recalage_contenu"] = recale

    sigma_d = ECHELLE_DETAIL * facteur
    region = ndimage.binary_erosion(interieur, iterations=int(np.ceil(2 * sigma_d)) + 1)
    hf_m = (l_m - _lisser(l_m, poids_m, sigma_d))[region]
    hf_r = (l_r - _lisser(l_r, poids_r, sigma_d))[region]
    energie_r = float(np.mean(hf_r ** 2)) if len(hf_r) else 0.0
    # Une référence sans aucun détail fin (aplat parfait) n'a pas de netteté à laquelle se comparer.
    if len(hf_r) < PIXELS_MINIMAUX or energie_r < 1e-8:
        rapport["detail"] = {"mesurable": False, "motif": "la référence n'a pas d'énergie haute fréquence"}
    else:
        energie_m = float(np.mean(hf_m ** 2))
        rapport["detail"] = {"mesurable": True, "rapport_energie_haute_frequence": round(energie_m / energie_r, 4),
                             "energie_modele": round(energie_m, 5), "energie_reference": round(energie_r, 5)}
    rapport["relief"] = _relief(vue, cote, region, l_r, poids_r, sigma_d)
    rapport["mesurable"] = True
    return rapport, images


# --------------------------------------------------------------------------------- caméra de la référence

_REPERES: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}


def _repere(verticale: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(avant, côté, verticale) des azimuts de `pose_reference`, lus sur ses propres candidats (0° et 90°)."""
    if verticale not in _REPERES:
        lus = {c["azimut_deg"]: c["position"] for c in pose_reference.positions_candidates((0.0,))
               if c["verticale"] == verticale}
        _REPERES[verticale] = (lus[0.0], lus[90.0], pose_reference.VERTICALES[verticale])
    return _REPERES[verticale]


def _position(verticale: str, azimut: float, hauteur: float) -> np.ndarray:
    avant, cote, haut = _repere(verticale)
    a, e = np.radians(azimut), np.radians(hauteur)
    return np.cos(e) * (np.cos(a) * avant + np.sin(a) * cote) + np.sin(e) * haut


def _distance(force: float) -> float | None:
    """Distance relative (en rayons de l'objet) d'une force de perspective ; None = orthographique. Une force
    sous 1e-9 est le zéro d'une somme de pas flottants, pas une perspective."""
    return None if not force > FORCE_NULLE else 1.0 / float(force)


def _angles(verticale: str, position: np.ndarray) -> tuple[float, float]:
    avant, cote, haut = _repere(verticale)
    p = position / np.linalg.norm(position)
    return (float(np.degrees(np.arctan2(p @ cote, p @ avant))),
            float(np.degrees(np.arcsin(np.clip(p @ haut, -1.0, 1.0)))))


class _Lectures:
    """Lectures rapides de pose : rendu sur la grille de recherche, accord des contours et des silhouettes."""

    def __init__(self, modele: rendu_3d.ModeleTexture, couleur_ref: np.ndarray, alpha_ref: np.ndarray,
                 taille_ref: int) -> None:
        self.modele = modele
        self.cote = min(TAILLE_RECHERCHE, taille_ref)
        cr, couv, poids = _ramener(couleur_ref, alpha_ref, alpha_ref, self.cote)
        self.l_r, self.poids_r, self.couv_r = lineaire_vers_lab(cr)[..., 0], poids, couv
        self.couleur_r = cr
        self.vues: dict[tuple[str, float, float, float, float], dict[str, Any] | None] = {}

    def __call__(self, verticale: str, azimut: float, hauteur: float, roulis: float = 0.0,
                 force: float = 0.0) -> dict[str, Any] | None:
        cle = (verticale, round(azimut, 6), round(hauteur, 6), round(roulis, 6), round(force, 6))
        if cle not in self.vues:
            self.vues[cle] = self._lire(verticale, azimut, hauteur, roulis, force)
        return self.vues[cle]

    def _lire(self, verticale: str, azimut: float, hauteur: float, roulis: float = 0.0,
              force: float = 0.0) -> dict[str, Any] | None:
        # Même filtrage que la mesure finale : un rendu à un échantillon par pixel, comparé à une référence
        # moyennée en surface, déplace le maximum de l'accord d'un degré environ.
        _, sur_grille = _vue_sur_grille(self.modele, _position(verticale, azimut, hauteur), verticale, self.cote,
                                        SURECHANTILLONNAGE, _distance(force), roulis)
        if sur_grille is None:
            return None
        cm, couv_m, poids_m = sur_grille
        # Recouvrement sur les couvertures fractionnaires : il varie continûment avec la caméra, au lieu de sauter
        # d'un pixel entier, et départage des poses distantes d'une fraction de degré.
        union = float(np.maximum(couv_m, self.couv_r).sum())
        lecture: dict[str, Any] = {"recouvrement": float(np.minimum(couv_m, self.couv_r).sum()) / union
                                   if union else 0.0, "accord": None}
        interieur = (poids_m >= INTERIEUR) & (self.poids_r >= INTERIEUR)
        if interieur.sum() >= PIXELS_MINIMAUX:
            lum_m = float(_luminance(cm[interieur]).sum())
            lum_r = float(_luminance(self.couleur_r[interieur]).sum())
            gain = lum_r / lum_m if lum_m > 0 and lum_r > 0 else 1.0
            l_m = lineaire_vers_lab(cm * gain)[..., 0]
            accords = _structure(l_m, poids_m, self.l_r, self.poids_r, interieur, self.cote / 256.0,
                                 ECHELLES_RECHERCHE)
            if accords:
                lecture["accord"] = float(np.mean(list(accords.values())))
        return lecture

    def valeur(self, critere: str, verticale: str, azimut: float, hauteur: float, roulis: float = 0.0,
               force: float = 0.0) -> float:
        lecture = self(verticale, azimut, hauteur, roulis, force)
        v = None if lecture is None else lecture[critere]
        return -np.inf if v is None else float(v)


def _affiner(lectures: _Lectures, critere: str, verticale: str, azimut: float, hauteur: float,
             roulis: float = 0.0) -> tuple[float, float, float]:
    """Recherche par motifs autour de (azimut, hauteur), dans le demi-pas de la grille de `pose_reference`.

    Un pas n'est accepté que s'il améliore le critère SANS dégrader le recouvrement des silhouettes : la caméra
    ne bouge que si les deux preuves s'accordent ou que l'une est indifférente. Sur un modèle juste, les
    contours internes et la silhouette culminent ensemble à la vraie caméra ; sur un modèle faux (contenu
    décalé, en miroir), les contours gagneraient en tordant la vue au prix de la silhouette — jusqu'à profiter
    du demi-pixel dont se déplace le cadrage quand la boîte de la silhouette perd un pixel —, et ce gain ne
    prouve rien. « Sans dégrader » se lit à la précision du recouvrement : une rangée de sous-échantillons le
    long d'un côté de la silhouette, 1 / (suréchantillonnage × taille), en deçà de quoi deux couvertures
    tramées ne se distinguent plus.
    """
    a0, e0 = azimut, hauteur
    tolerance = 1.0 / (SURECHANTILLONNAGE * lectures.cote)
    meilleure = lectures.valeur(critere, verticale, azimut, hauteur, roulis)
    silhouette = lectures.valeur("recouvrement", verticale, azimut, hauteur, roulis)
    for pas in PAS_AFFINAGE_DEG:
        progres = True
        while progres:
            progres = False
            for da, de in ((pas, 0.0), (-pas, 0.0), (0.0, pas), (0.0, -pas)):
                a, e = azimut + da, hauteur + de
                if abs(a - a0) > DEMI_PAS_AZIMUT + 1e-9 or abs(e - e0) > DEMI_PAS_HAUTEUR + 1e-9 or abs(e) >= 89.0:
                    continue
                v = lectures.valeur(critere, verticale, a, e, roulis)
                s = lectures.valeur("recouvrement", verticale, a, e, roulis)
                if v > meilleure + AMELIORATION_MINIMALE and s >= silhouette - tolerance:
                    azimut, hauteur, meilleure, silhouette, progres = a, e, v, s, True
                    break
    return azimut, hauteur, meilleure


def _explorer(lectures: _Lectures, verticale: str, depart: np.ndarray, bornes: np.ndarray, pas: np.ndarray,
              accepter, niveau_depart: int = 0, niveau_fin: int | None = None) -> np.ndarray:
    """Recherche par motifs sur (azimut, hauteur, roulis, force), une coordonnée à la fois, pas divisés par deux
    à chaque niveau (autant de niveaux que `PAS_AFFINAGE_DEG`), dans `bornes`. Un pas est pris dès qu'il est
    accepté (`accepter(nouvelle lecture, lecture actuelle, coordonnée k)`)."""
    x = np.asarray(depart, dtype=np.float64).copy()
    actuelle = lectures(verticale, *x)
    if actuelle is None:
        return x
    pris = 0
    actifs = [k for k in range(len(x)) if pas[k] > 0]
    # Directions essayées : chaque coordonnée seule, puis, quand aucune ne progresse, chaque paire de coordonnées
    # ensemble. Des paramètres couplés (hauteur et distance : monter la caméra et l'éloigner changent tous deux la
    # face supérieure apparente ; près du pôle, azimut et roulis tournent tous deux l'image) forment une crête
    # qu'une recherche coordonnée par coordonnée ne remonte pas (contre-preuve du 21/11/2026 : pavé vu à 50°, 10°
    # et 6 rayons, recherche arrêtée à 3,75° et 3,5 rayons, recouvrement 0,976 ; `pose_retenue_cas_connus.json`).
    simples = [((k,), (s,)) for k in actifs for s in (1.0, -1.0)]
    doubles = [((i, j), (si, sj)) for n, i in enumerate(actifs) for j in actifs[n + 1:]
               for si in (1.0, -1.0) for sj in (1.0, -1.0)]
    for niveau in range(niveau_depart, len(PAS_AFFINAGE_DEG) if niveau_fin is None else niveau_fin):
        progres = True
        # Garde : un ordre à deux critères peut, en théorie, tourner en rond ; les bornes et les pas en limitent
        # le nombre de positions distinctes à quelques centaines.
        while progres and pris < PAS_PRIS_MAXIMAL:
            progres = False
            for directions in (simples, doubles):
                for coordonnees, signes in directions:
                    y = x.copy()
                    for k, signe in zip(coordonnees, signes):
                        y[k] += signe * pas[k] * 0.5 ** niveau
                    if any(not bornes[k, 0] - 1e-9 <= y[k] <= bornes[k, 1] + 1e-9 for k in coordonnees) \
                            or abs(y[1]) >= 89.0:
                        continue
                    nouvelle = lectures(verticale, *y)
                    if nouvelle is not None and accepter(nouvelle, actuelle,
                                                         coordonnees[0] if len(coordonnees) == 1 else coordonnees):
                        x, actuelle, progres = y, nouvelle, True
                        pris += 1
                        break
                if progres:
                    break
    return x


def _camera_libre(lectures: _Lectures, verticale: str, azimut: float, hauteur: float, depart_grille: tuple[float, float],
                  roulis: float = 0.0, force: float = 0.0, niveau_depart: int = 0,
                  niveau_fin: int | None = None) -> tuple[float, float, float, float]:
    """Caméra complète (azimut, hauteur, roulis, force de perspective) autour d'une lecture de la grille.

    Une image de générateur est en perspective, souvent vue d'un peu au-dessus, parfois légèrement penchée ; la
    caméra orthographique droite n'en reproduit pas la silhouette, et l'écart passe pour un défaut de forme. La
    recherche par motifs parcourt les quatre paramètres ensemble (roulis de ±`ROULIS_MAXIMAL_DEG`, force de 0 à
    `FORCE_PERSPECTIVE_MAXIMALE`, azimut et hauteur à un pas de grille — `ETENDUE_LIBRE` demi-pas, en arc sur la
    sphère pour l'azimut (`_bornes_libres`) — de la lecture de départ), une coordonnée à la fois puis par paires
    quand aucune ne progresse (`_explorer`), avec une règle par nature de paramètre :

    - **roulis et distance : silhouettes d'abord**. Un pas qui améliore le recouvrement au-delà de sa précision
      (une rangée de sous-échantillons le long d'un côté, 1 / (suréchantillonnage × taille)) est pris ; sinon,
      un pas qui améliore l'accord des contours internes sans dégrader le recouvrement au-delà de cette
      précision. Ni le roulis ni la distance ne changent les proportions d'une silhouette vue de face : ils
      peuvent suivre la silhouette sans absorber un vrai écart de forme ;
    - **azimut et hauteur : contours d'abord**, exactement comme l'affinage orthographique. Tourner autour de
      l'objet change ses proportions apparentes (un objet 1,6 fois trop large le paraît moins vu de biais) :
      suivre la silhouette ferait passer une forme fausse pour une caméra mal placée. Un pas n'est pris que s'il
      améliore l'accord des contours internes sans dégrader le recouvrement (s'il n'y a aucun contour, que s'il
      améliore le recouvrement) ;
    - **deux paramètres ensemble** : la règle de chacun, donc gagner sur la silhouette sans rien perdre sur les
      contours.

    La caméra orthographique droite est un point de l'espace cherché (force 0, roulis 0) et le point de départ :
    une perspective ou un roulis ne sont retenus que s'ils reproduisent mieux la référence. Les bornes valent un
    pas de grille, et non un demi-pas comme l'affinage orthographique : sous une forte perspective, la lecture
    de la grille la mieux classée peut être la cellule voisine de la vraie (mesuré : pavé vu à −20° d'azimut,
    30° de hauteur et 3 rayons, retrouvé depuis la lecture de 330°). Elles ne sont jamais recentrées : sur un
    quadrilatère 1,6 fois trop large, une recherche qui suit ses contours sans borne tourne de 21° et fait
    passer le recouvrement de 0,62 à 0,66 — elle absorbe l'écart de forme ; à un pas, elle s'arrête à 15° et
    0,63.
    """
    bornes = _bornes_libres(depart_grille)
    pas = np.array([PAS_AFFINAGE_DEG[0], PAS_AFFINAGE_DEG[0], PAS_AFFINAGE_DEG[0], PAS_FORCE])
    tolerance = 1.0 / (SURECHANTILLONNAGE * lectures.cote)

    x = np.array([azimut, hauteur, float(np.clip(roulis, *bornes[2])), float(np.clip(force, *bornes[3]))])
    def accepter(nouvelle: dict[str, Any], actuelle: dict[str, Any], k: int | tuple[int, ...]) -> bool:
        gagne = nouvelle["recouvrement"] > actuelle["recouvrement"] + tolerance
        if isinstance(k, tuple):
            # Deux paramètres ensemble : le pas doit satisfaire la règle de CHACUN, donc gagner sur la silhouette
            # ET ne rien perdre sur les contours internes (ou n'en avoir aucun). Plus strict que chaque règle seule,
            # il remonte une crête sans pouvoir tordre la vue pour absorber un écart de forme ou de contenu.
            return gagne and (nouvelle["accord"] is None or actuelle["accord"] is None
                              or nouvelle["accord"] >= actuelle["accord"] - AMELIORATION_MINIMALE)
        if k >= 2 and gagne:
            pris = True                                     # roulis, distance : la silhouette d'abord
        elif nouvelle["accord"] is None or actuelle["accord"] is None:
            pris = k < 2 and gagne                          # sans contours, la silhouette décide
        else:
            # Azimut et hauteur comme roulis et distance : un pas qui gagne sur les contours n'est pris que s'il
            # ne dégrade pas le recouvrement au-delà de sa précision. Essayé et écarté le 21/11/2026 : laisser
            # les contours décider parmi les vues à moins de `MARGE_POSE_FAIBLE` du meilleur recouvrement
            # retrouvait la vraie caméra d'un pavé 10 % trop large (0,924 contre 0,928 à la vraie, au lieu de
            # 0,953), mais tournait la caméra pour superposer un contenu décalé de 12 texels sur un plan vu de
            # face (déplacement mesuré par le recalage : 0,004 au lieu de 0,012) — il absorbait l'erreur de
            # contenu au lieu de l'erreur de forme.
            pris = (nouvelle["accord"] > actuelle["accord"] + AMELIORATION_MINIMALE
                    and nouvelle["recouvrement"] >= actuelle["recouvrement"] - tolerance)
        return pris

    x = _explorer(lectures, verticale, x, bornes, pas, accepter, niveau_depart, niveau_fin)
    # Les pas se somment en flottants : 0,1 − 0,05 − 0,05 ne fait pas exactement 0.
    x = np.where(np.abs(x) < FORCE_NULLE, 0.0, x)
    return float(x[0]), float(x[1]), float(x[2]), float(x[3])


def _critere(lectures: _Lectures, verticale: str, azimut: float, hauteur: float, roulis: float = 0.0) -> str:
    lecture = lectures(verticale, azimut, hauteur, roulis)
    return "accord" if lecture is not None and lecture["accord"] is not None else "recouvrement"


def _balayage_silhouette(modele: rendu_3d.ModeleTexture, masque: np.ndarray, roulis_deg: tuple[float, ...] = (0.0,),
                         forces: tuple[float, ...] = (0.0,),
                         hauteurs_deg: tuple[float, ...] = pose_reference.HAUTEURS_DEG) -> list[dict[str, Any]]:
    """Recouvrement de silhouette de chaque caméra de la grille, exactement comme `pose_reference.retrouver`
    (`recouvrement`), et, pour une caméra libre, le meilleur recouvrement sur les roulis `roulis_deg` et les
    forces de perspective `forces` (`recouvrement_libre`, `roulis_deg`, `force`).

    Le roulis est une rotation de l'image autour de l'axe optique : plutôt que de reprojeter le nuage de points
    pour chaque roulis, la silhouette de la RÉFÉRENCE est tournée en sens inverse (une fois par roulis), puis
    recadrée comme les autres. Une référence penchée de 10° ne recouvre plus aucune vue droite de la grille assez
    bien pour que la bonne lecture reste dans la bande des lectures plausibles : sans ce balayage, la recherche
    partirait d'une vue fausse. De même, une forte perspective déforme assez la silhouette pour qu'aucune vue
    orthographique de la grille ne la reproduise, et ses contours ne se superposent à aucune : le nuage est aussi
    projeté en perspective (`pose_reference.silhouette_en_perspective`).
    """
    from scipy import ndimage

    from juge_3d import maillage as lecture
    from juge_3d.solidite import _points_sur_faces

    m = modele.maillage()
    aire = lecture.aires(m)
    nombre = np.maximum(1, np.ceil(aire / max(float(aire.sum()), 1e-300) * pose_reference.POINTS)).astype(np.int64)
    _, points = _points_sur_faces(m.triangles, nombre)
    masque = np.asarray(masque, dtype=bool)
    reference = pose_reference._cadrer(masque)
    tournees = {}
    if any(r != 0.0 for r in roulis_deg):
        # Silhouette ramenée à deux fois la grille, avec la place de tourner sans rogner ses coins.
        large = np.pad(pose_reference._cadrer(masque, 2 * pose_reference.RESOLUTION), pose_reference.RESOLUTION)
        for r in roulis_deg:
            # Une image prise avec un roulis r a tourné de r dans le sens horaire : la tourner de r dans le sens
            # trigonométrique (angle positif de `ndimage.rotate`, lignes vers le bas) la redresse.
            tournees[r] = reference if r == 0.0 else pose_reference._cadrer(
                ndimage.rotate(large.astype(np.float32), r, reshape=False, order=1) > 0.5)
    candidats = pose_reference.positions_candidates(tuple(hauteurs_deg))
    for c in candidats:
        vue = pose_reference._cadrer(pose_reference.silhouette(points, c["position"],
                                                               pose_reference.VERTICALES[c["verticale"]]))
        union = int((vue | reference).sum())
        c["recouvrement"] = float((vue & reference).sum() / union) if union else 0.0
        c["recouvrement_libre"], c["roulis_deg"], c["force"] = c["recouvrement"], 0.0, 0.0
        for force in forces:
            if force > 0:
                vue = pose_reference._cadrer(pose_reference.silhouette_en_perspective(
                    points, c["position"], pose_reference.VERTICALES[c["verticale"]], force))
            for r, ref_r in (tournees.items() if tournees else ((0.0, reference),)):
                union = int((vue | ref_r).sum())
                v = float((vue & ref_r).sum() / union) if union else 0.0
                if v > c["recouvrement_libre"]:
                    c["recouvrement_libre"], c["roulis_deg"], c["force"] = v, float(r), float(force)
        # Un roulis ou une perspective ne sont retenus sur la grille que s'ils gagnent plus que ce qui sépare deux
        # lectures (`MARGE_POSE_FAIBLE`, quelques pixels de contour sur 128) : en deçà, c'est le bruit du nuage
        # de points, et les contours de la lecture seraient lus sous une caméra tordue pour rien (mesuré : un
        # ellipsoïde vu à 7,5° partait de 30°, ses contours classés sous 2,5° de roulis et une force de 0,4).
        if c["recouvrement_libre"] - c["recouvrement"] < MARGE_POSE_FAIBLE:
            c["recouvrement_libre"], c["roulis_deg"], c["force"] = c["recouvrement"], 0.0, 0.0
    return candidats


def _angle_entre_cameras(a: dict[str, Any], b: dict[str, Any]) -> float:
    """Angle (degrés) de la rotation qui amène l'orientation de la caméra `a` (direction et roulis) sur celle de
    `b` : la distance naturelle entre deux orientations, qui ne dégénère pas au pôle comme l'azimut."""
    def orientation(c: dict[str, Any]) -> np.ndarray:
        return np.stack(rendu_3d.axes_de_camera(c["position"], c["verticale"], float(c.get("roulis_deg") or 0.0)))
    trace = float(np.trace(orientation(a) @ orientation(b).T))
    return float(np.degrees(np.arccos(np.clip(0.5 * (trace - 1.0), -1.0, 1.0))))


def _resume(c: dict[str, Any], cle: str = "recouvrement") -> dict[str, Any]:
    resume = {"verticale": c["verticale"], "azimut_deg": c["azimut_deg"], "hauteur_deg": c["hauteur_deg"],
              "recouvrement": round(c[cle], 4)}
    if cle == "recouvrement_libre":
        resume["roulis_deg"], resume["force_perspective"] = c["roulis_deg"], c["force"]
    return resume


def _arrondi(v: float | None, n: int = 4) -> float | None:
    return None if v is None else round(float(v), n)


def _lecture_affinee(lectures: _Lectures, verticale: str, azimut: float, hauteur: float, libre: bool = True,
                     roulis: float = 0.0, force: float = 0.0, niveaux: tuple[int, int | None] = (0, None),
                     depart_grille: tuple[float, float] | None = None) -> dict[str, Any]:
    """Sans `libre` : lecture orthographique affinée, comme avant. Avec : caméra complète cherchée depuis la lecture
    de la grille `depart_grille` (par défaut le point de départ), sur les niveaux de pas `niveaux` ; la lecture
    orthographique droite de la grille est rapportée pour mesurer le gain."""
    if libre:
        critere = "libre"
        a_o, e_o = depart_grille if depart_grille is not None else (azimut, hauteur)
        ortho = lectures(verticale, a_o, e_o) or {}
        a, e, r, f = _camera_libre(lectures, verticale, azimut, hauteur, (a_o, e_o), roulis, force, *niveaux)
        azimut, hauteur = a_o, e_o
    else:
        critere = _critere(lectures, verticale, azimut, hauteur, roulis)
        a, e, _ = _affiner(lectures, critere, verticale, azimut, hauteur, roulis)
        r, f = roulis, force
    lecture = lectures(verticale, a, e, r, f) or {}
    sortie = {"verticale": verticale, "azimut_deg": round(a, 4), "hauteur_deg": round(e, 4),
              "roulis_deg": round(r, 4), "force_perspective": round(f, 4),
              "distance_relative": _arrondi(_distance(f)),
              "projection": "perspective" if f > FORCE_NULLE else "orthographique",
              "camera_depuis": [round(float(x), 6) for x in _position(verticale, a, e)],
              "critere": {"accord": "contours internes", "recouvrement": "silhouette",
                          "libre": "silhouettes puis contours internes"}[critere],
              "accord_contours": _arrondi(lecture.get("accord")),
              "recouvrement_recherche": None if not lecture else round(lecture["recouvrement"], 4),
              "depart": {"azimut_deg": round(azimut, 4), "hauteur_deg": round(hauteur, 4)}}
    if libre:
        # La lecture orthographique droite de la grille dont la caméra libre est partie : le gain se lit contre
        # elle (le rapport sans caméra libre, `camera_libre=False`, donne l'affinage orthographique d'avant).
        sortie["orthographique"] = {
            "azimut_deg": round(a_o, 4), "hauteur_deg": round(e_o, 4),
            "camera_depuis": [round(float(x), 6) for x in _position(verticale, a_o, e_o)],
            "accord_contours": _arrondi(ortho.get("accord")),
            "recouvrement_recherche": None if not ortho else round(ortho["recouvrement"], 4)}
        if ortho and lecture:
            sortie["gain_recouvrement_recherche"] = round(lecture["recouvrement"] - ortho["recouvrement"], 4)
    return sortie


def _retrouver(modele: rendu_3d.ModeleTexture, alpha_ref: np.ndarray, lectures: _Lectures, libre: bool = True
               ) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Caméra retenue (silhouettes → contours internes → affinage) et, si la silhouette hésite, la rivale."""
    roulis = tuple(float(r) for r in np.arange(-ROULIS_MAXIMAL_DEG, ROULIS_MAXIMAL_DEG + 1e-9, PAS_ROULIS_BALAYAGE_DEG)) \
        if libre else (0.0,)
    tous = _balayage_silhouette(modele, alpha_ref > 0.5, roulis, FORCES_BALAYAGE if libre else (0.0,),
                                HAUTEURS_BALAYAGE_DEG)
    # Caméra libre : les lectures se comparent à leur meilleur roulis ; sinon, droites comme `pose_reference`.
    cle = "recouvrement_libre" if libre else "recouvrement"
    # La verticale est celle que le FORMAT définit (glTF : +Y) ; un format qui n'en définit aucune les laisse toutes.
    # Chercher librement parmi Y et Z laissait la recherche coucher le modèle : un pavé 1,35 fois trop large, lu
    # avec son haut sur Z, recouvrait sa référence à 0,913 contre 0,786 sous la vraie caméra (contre-preuve du
    # 21/11/2026, `fidelite_contre/20261121/forme_trop_large_1_35.json`). Les autres verticales restent balayées en
    # silhouette : si l'une reproduit nettement mieux la référence, le modèle est couché ou sa forme est fausse,
    # et le rapport le dit (`verticales`).
    cherchees = (modele.verticale_du_format,) if modele.verticale_du_format in pose_reference.VERTICALES \
        else tuple(pose_reference.VERTICALES)
    candidats = [c for c in tous if c["verticale"] in cherchees]
    autres = [c for c in tous if c["verticale"] not in cherchees]
    meilleur = max(candidats, key=lambda c: c[cle])
    cosinus_eloigne = np.cos(np.radians(pose_reference.ELOIGNE_DEG))
    eloignes = [c for c in candidats if float(c["position"] @ meilleur["position"]) < cosinus_eloigne]
    rival_silhouette = max(eloignes, key=lambda c: c[cle]) if eloignes else None
    marge = None if rival_silhouette is None else meilleur[cle] - rival_silhouette[cle]
    plausibles = [c for c in candidats if c[cle] >= meilleur[cle] - BANDE_SILHOUETTE]
    meilleur_droit = max(candidats, key=lambda c: c["recouvrement"])
    departs_evalues = None

    def rang(c: dict[str, Any], sous_balayage: bool = libre) -> tuple[bool, float, float]:
        """Classement d'une lecture de la grille par ses contours, sous le roulis et la perspective de son balayage
        (`sous_balayage`) ou sous la caméra droite."""
        lecture = lectures(c["verticale"], c["azimut_deg"], c["hauteur_deg"], c["roulis_deg"] if sous_balayage
                           else 0.0, c["force"] if sous_balayage else 0.0)
        accord = None if lecture is None else lecture["accord"]
        return accord is not None, -np.inf if accord is None else accord, c[cle if sous_balayage else "recouvrement"]

    depart = max(plausibles, key=rang)

    def grossiere(c: dict[str, Any]) -> dict[str, Any]:
        return _lecture_affinee(lectures, c["verticale"], c["azimut_deg"], c["hauteur_deg"], True, c["roulis_deg"],
                                c["force"], (0, NIVEAU_FIN))

    def fine(l: dict[str, Any]) -> dict[str, Any]:
        sortie = _lecture_affinee(lectures, l["verticale"], l["azimut_deg"], l["hauteur_deg"], True, l["roulis_deg"],
                                  l["force_perspective"], (NIVEAU_FIN, None),
                                  (l["depart"]["azimut_deg"], l["depart"]["hauteur_deg"]))
        if "depart_par" in l:
            sortie["depart_par"] = l["depart_par"]
        return sortie

    if libre:
        # Sous une caméra encore fausse de 10° et sans la bonne perspective, les contours d'une référence en
        # perspective ne se superposent nulle part : leur classement des lectures de la grille n'est que du bruit
        # (mesuré : accords de -0,2 à 0,13 sur un pavé vu de 30° à 3 rayons). La meilleure lecture en silhouette
        # (roulis et perspective compris) est donc cherchée elle aussi, et les contours départagent les lectures
        # APRÈS la recherche de la caméra complète, pas fins compris. Une silhouette symétrique (face et dos d'un
        # pavé) a plusieurs maxima égaux : la meilleure lecture en silhouette loin de la première est cherchée
        # aussi. Départager après les seuls pas grossiers ne suffit pas (mesuré le 21/11/2026 : pavé vu à 30°,
        # 10° et 3 rayons ; la lecture classée par les contours, partie de 0° avec 5° de roulis, l'emportait aux
        # pas grossiers — accord 0,44 contre 0,26 — puis finissait à 0,9° de hauteur, accord 0,28 et
        # recouvrement 0,946, quand la lecture partie de la silhouette, affinée, atteignait la vraie caméra).
        #
        # La lecture que retient la caméra orthographique droite (`camera_libre=False` : bande de silhouette de la
        # grille droite, classée par les contours sous une caméra droite) est un départ elle aussi : la caméra
        # libre contient l'orthographique comme cas particulier, elle doit en explorer le voisinage. Sans elle
        # (mesuré sur le banc du 21/11/2026), `recipient_liquide` partait de 30° et de 120° — lectures classées
        # sous le roulis et la perspective du balayage — et n'explorait jamais 60°, où l'orthographique trouvait
        # un meilleur recouvrement (0,83 contre 0,81) et la rondelle de citron du bon côté.
        bande_droite = [c for c in candidats if c["recouvrement"] >= meilleur_droit["recouvrement"] - BANDE_SILHOUETTE]
        droit = max(bande_droite, key=lambda c: rang(c, False))
        # Le gain de la caméra libre se lit contre l'orthographique AFFINÉE, celle que rend `camera_libre=False`
        # (la lecture brute de la grille laisse jusqu'à 7,5° d'erreur : le gain aurait compté l'affinage).
        ortho_affinee = _lecture_affinee(lectures, droit["verticale"], droit["azimut_deg"], droit["hauteur_deg"], False)
        ortho_affinee = {"azimut_deg": ortho_affinee["azimut_deg"], "hauteur_deg": ortho_affinee["hauteur_deg"],
                         "camera_depuis": ortho_affinee["camera_depuis"], "affinee": True,
                         "depart": ortho_affinee["depart"], "accord_contours": ortho_affinee["accord_contours"],
                         "recouvrement_recherche": ortho_affinee["recouvrement_recherche"]}
        departs = [(depart, "contours")]
        droit = dict(droit, roulis_deg=0.0, force=0.0)          # l'orthographique part droite, sans perspective
        for c, par in [(droit, "orthographique"), (meilleur, "silhouette")] + (
                [(rival_silhouette, "silhouette_eloignee")] if rival_silhouette is not None else []):
            # Deux départs sont le même s'ils ont la même orientation de caméra à un demi-pas près, roulis compris :
            # près du pôle, deux cellules de 15° d'azimut ne sont qu'à 2,6° de direction l'une de l'autre, mais l'image
            # y tourne de 15° ; la direction seule fusionnait le départ droit d'une vue à 70° avec une cellule voisine
            # partie en butée de roulis (mesuré le 27/11/2026).
            if all(_angle_entre_cameras(c, d) >= DEMI_PAS_AZIMUT or c["verticale"] != d["verticale"]
                   for d, _ in departs):
                departs.append((c, par))
        lues = []
        for c, par in departs:
            lue = fine(grossiere(c))
            lue["depart_par"] = par
            lues.append(lue)
        choix = _preferee(lues)
        retenue, depart = lues[choix], departs[choix][0]
        # Chaque départ et la caméra où sa recherche a fini : ce qui permet de relire le choix.
        departs_evalues = [{"depart_par": l["depart_par"], "verticale": l["verticale"],
                            "depart": l["depart"], "azimut_deg": l["azimut_deg"], "hauteur_deg": l["hauteur_deg"],
                            "roulis_deg": l["roulis_deg"], "distance_relative": l["distance_relative"],
                            "recouvrement_recherche": l["recouvrement_recherche"],
                            "accord_contours": l["accord_contours"], "retenue": i == choix}
                           for i, l in enumerate(lues)]
    else:
        retenue = _lecture_affinee(lectures, depart["verticale"], depart["azimut_deg"], depart["hauteur_deg"], False)
    # La lecture que la silhouette seule aurait retenue (grille droite de `pose_reference`), avec l'accord de ses
    # contours : quand elle diffère de la caméra retenue, le rapport montre ce que la silhouette ne voyait pas.
    seule = _resume(meilleur_droit)
    lecture_seule = lectures(meilleur_droit["verticale"], meilleur_droit["azimut_deg"], meilleur_droit["hauteur_deg"])
    seule["accord_contours"] = None if lecture_seule is None or lecture_seule["accord"] is None \
        else round(lecture_seule["accord"], 4)
    verticales: dict[str, Any] = {
        "cherchees": list(cherchees),
        "origine": "définie par le format du fichier (glTF 2.0 § 3.4 : +Y en haut)"
        if len(cherchees) == 1 else "le format ne définit pas de haut : toutes les verticales sont cherchées"}
    if autres:
        autre = max(autres, key=lambda c: c[cle])
        verticales["meilleure_autre_verticale"] = _resume(autre, cle)
        verticales["meilleure_verticale_cherchee"] = round(meilleur[cle], 4)
        verticales["autre_verticale_nettement_meilleure"] = bool(autre[cle] > meilleur[cle] + MARGE_POSE_FAIBLE)
        if libre:
            # La grille de silhouettes ne suffit pas : un pavé couché reste un pavé, à 0,05 près de recouvrement
            # (mesuré le 27/11/2026 : 0,935 sous Z contre 0,888 sous Y sur la grille, quand la vraie caméra sous Z
            # donne 0,99 et des contours superposés). La meilleure lecture de l'autre verticale est donc cherchée
            # comme un départ, puis comparée à la caméra retenue par la règle de choix (`_preferee`) : silhouette
            # si elles se distinguent, contours internes sinon. Elle n'est jamais retenue.
            lue_autre = fine(grossiere(autre))
            verticales["lecture_autre_verticale"] = {
                k: lue_autre.get(k) for k in ("verticale", "azimut_deg", "hauteur_deg", "roulis_deg",
                                              "distance_relative", "recouvrement_recherche", "accord_contours")}
            verticales["autre_verticale_nettement_meilleure"] = _preferee([retenue, lue_autre]) == 1 and (
                (lue_autre.get("recouvrement_recherche") or 0.0) >= (retenue.get("recouvrement_recherche") or 0.0)
                - MARGE_POSE_FAIBLE)
            verticales["regle"] = "lecture de l'autre verticale préférée à la caméra retenue par `_preferee`"
    pose = {"methode": "retrouvee", **retenue, "verticales": verticales,
            "silhouette_seule": seule, "recouvrement": round(meilleur_droit["recouvrement"], 4),
            "lectures_plausibles": len(plausibles),
            "rival_eloigne": None if rival_silhouette is None else _resume(rival_silhouette, cle),
            "marge": None if marge is None else round(marge, 4),
            "marge_faible": marge is not None and marge < MARGE_POSE_FAIBLE}
    if libre:
        pose["silhouette_camera_libre"] = _resume(meilleur, cle)
        pose["departs_evalues"] = departs_evalues
    def contre_ortho(p: dict[str, Any]) -> dict[str, Any]:
        if libre:
            p["orthographique"] = dict(ortho_affinee)
            if p.get("recouvrement_recherche") is not None and ortho_affinee["recouvrement_recherche"] is not None:
                p["gain_recouvrement_recherche"] = round(p["recouvrement_recherche"]
                                                         - ortho_affinee["recouvrement_recherche"], 4)
        return p

    if not pose["marge_faible"]:
        return contre_ortho(pose), None
    # La silhouette hésite entre deux vues éloignées : la rivale est la meilleure lecture plausible loin de la
    # caméra retenue (à défaut, la rivale de silhouette), cherchée de même.
    position = np.asarray(retenue["camera_depuis"])
    loin = [c for c in plausibles if float(c["position"] @ position) < cosinus_eloigne]
    rivale = max(loin, key=rang) if loin else rival_silhouette
    if not libre:
        return pose, _lecture_affinee(lectures, rivale["verticale"], rivale["azimut_deg"], rivale["hauteur_deg"], False)
    lecture_rivale = fine(grossiere(rivale))
    if _meilleure_lecture(lecture_rivale, retenue):
        # Les contours se lisent mal sous une caméra droite quand la référence est en perspective ou penchée :
        # entre deux lectures plausibles, c'est APRÈS la recherche de la caméra complète qu'ils départagent.
        retenue, lecture_rivale = lecture_rivale, retenue
        pose.pop("depart_par", None)
        pose.update(retenue)
        pose["permutee_apres_camera_libre"] = True
    return contre_ortho(pose), lecture_rivale


def _meilleure_lecture(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """`a` est-elle une meilleure caméra que `b` ? Deux lectures dont les silhouettes ne sont pas confondues (écart
    de recouvrement d'au moins `MARGE_POSE_FAIBLE`) sont départagées par la silhouette : ce sont deux vues
    différentes, et la meilleure est celle qui reproduit la forme. Entre deux lectures confondues par la silhouette
    (symétries : face et dos, quarts d'un objet rond), les contours internes départagent ; à défaut de contours,
    la silhouette.

    Les contours ne départagent plus seuls (avant le 21/11/2026, ils décidaient toujours) : chaque lecture
    comparée sort d'une recherche continue qui MAXIMISE l'accord des contours sur quatre paramètres, et sur un
    modèle dont la texture n'a pas de rapport avec la référence, ce maximum est celui d'un bruit. Mesuré sur le banc
    du 21/11/2026 (`recipient_liquide`) : accord 0,14 contre 0,01, la caméra des contours cachait la rondelle de
    citron derrière le verre et perdait 0,02 de recouvrement contre la caméra orthographique d'avant."""
    return _preferee([b, a]) == 1


def _preferee(lues: list[dict[str, Any]]) -> int:
    """Indice de la caméra retenue parmi des lectures finales, selon la règle de `_meilleure_lecture` appliquée à
    l'ensemble (une comparaison deux à deux ne serait pas transitive) : les lectures dont le recouvrement est à
    moins de `MARGE_POSE_FAIBLE` du meilleur sont confondues par la silhouette ; parmi elles, la meilleure en
    contours internes (à `AMELIORATION_MINIMALE` près, la première l'emporte), à défaut de contours la meilleure
    en silhouette."""
    recouvrements = [l.get("recouvrement_recherche") for l in lues]
    connus = [r for r in recouvrements if r is not None]
    haut = max(connus) if connus else None
    bande = [i for i, r in enumerate(recouvrements)
             if haut is None or (r is not None and r > haut - MARGE_POSE_FAIBLE)]
    avec_contours = [i for i in bande if lues[i].get("accord_contours") is not None]
    if avec_contours:
        choix = avec_contours[0]
        for i in avec_contours[1:]:
            if lues[i]["accord_contours"] > lues[choix]["accord_contours"] + AMELIORATION_MINIMALE:
                choix = i
        return choix
    return max(bande, key=lambda i: recouvrements[i] or 0.0)


def _bornes_libres(depart_grille: tuple[float, float]) -> np.ndarray:
    """Bornes (azimut, hauteur, roulis, force) de la caméra libre partie de la cellule `depart_grille`.

    Un pas de grille en ARC sur la sphère des directions : à la hauteur e, un degré d'azimut ne déplace la caméra
    que de cos(e) degré. À 80°, ±15° d'azimut ne valaient que ±2,6° d'arc, moins que l'écart de deux cellules de la
    grille (mesuré le 27/11/2026 sur le pavé de la contre-preuve vu à 70°)."""
    a0, e0 = depart_grille
    etendue_azimut = min(180.0, ETENDUE_LIBRE * DEMI_PAS_AZIMUT / max(np.cos(np.radians(e0)), 1e-6))
    return np.array([[a0 - etendue_azimut, a0 + etendue_azimut],
                     [e0 - ETENDUE_LIBRE * DEMI_PAS_HAUTEUR, e0 + ETENDUE_LIBRE * DEMI_PAS_HAUTEUR],
                     [-ROULIS_MAXIMAL_DEG, ROULIS_MAXIMAL_DEG],
                     [0.0, FORCE_PERSPECTIVE_MAXIMALE]])


def _butees(pose: dict[str, Any]) -> dict[str, Any]:
    """Paramètres de la caméra libre restés sur une borne de leur recherche : la recherche y a été arrêtée par la
    borne, pas par la référence. L'orthographique (force 0) est le cas particulier cherché, pas une butée."""
    if pose.get("critere") != "silhouettes puis contours internes" or not pose.get("depart"):
        return {"en_butee": []}
    bornes = _bornes_libres((pose["depart"]["azimut_deg"], pose["depart"]["hauteur_deg"]))
    valeurs = (pose["azimut_deg"], pose["hauteur_deg"], pose.get("roulis_deg") or 0.0,
               pose.get("force_perspective") or 0.0)
    noms = ("azimut", "elevation", "roulis", "force de perspective")
    en_butee = []
    for k, (nom, v) in enumerate(zip(noms, valeurs)):
        bas, haut = bornes[k]
        sur_borne = abs(v - haut) < 1e-6 or (k != 3 and abs(v - bas) < 1e-6)
        if k == 1 and abs(v) > 89.0 - PAS_AFFINAGE_DEG[-1]:
            sur_borne, bas, haut = True, -89.0, 89.0              # garde du pôle de `_explorer`
        if sur_borne:
            en_butee.append("%s %.4g, borne [%.4g, %.4g]" % (nom, v, bas, haut))
    return {"en_butee": en_butee}


def _profil_de_distance(lectures: _Lectures, pose: dict[str, Any]) -> dict[str, Any] | None:
    """Forces de perspective que la silhouette ne distingue pas de la force retrouvée, angles de la pose fixés.

    Depuis la force retenue, la force est déplacée au pas le plus fin de la recherche (`PAS_FORCE` / 8), de part et
    d'autre, tant que le recouvrement reste à moins de sa précision (1 / (suréchantillonnage × taille), comme la
    recherche) du recouvrement retenu ; deux pas de plus sont lus au-delà d'une sortie, pour qu'un creux d'arrondi
    n'arrête pas le profil. Les angles restant fixés, l'intervalle est une borne INFÉRIEURE de l'incertitude : une
    caméra qui bougerait aussi en hauteur l'élargirait. Une distance dont l'intervalle touche l'orthographique (force
    0) ou la borne de la recherche n'est pas déterminée par la référence."""
    if pose.get("force_perspective") is None or pose.get("verticale") is None:
        return None
    verticale = pose["verticale"]
    a, e, r = float(pose["azimut_deg"]), float(pose["hauteur_deg"]), float(pose.get("roulis_deg") or 0.0)
    f0 = float(pose["force_perspective"])
    lecture = lectures(verticale, a, e, r, f0)
    if lecture is None:
        return None
    pas = PAS_FORCE * 0.5 ** (len(PAS_AFFINAGE_DEG) - 1)
    tolerance = 1.0 / (SURECHANTILLONNAGE * lectures.cote)
    seuil = lecture["recouvrement"] - tolerance
    bornes = []
    for signe in (-1.0, 1.0):
        bout, sorties, k = f0, 0, 1
        while sorties <= 2:
            f = f0 + signe * k * pas
            if not -1e-9 <= f <= FORCE_PERSPECTIVE_MAXIMALE + 1e-9:
                break
            f = float(np.clip(f, 0.0, FORCE_PERSPECTIVE_MAXIMALE))
            lue = lectures(verticale, a, e, r, f)
            if lue is not None and lue["recouvrement"] >= seuil:
                bout, sorties = f, 0
            else:
                sorties += 1
            k += 1
        bornes.append(bout)
    f_min, f_max = bornes
    touche_ortho = f_min <= FORCE_NULLE
    touche_borne = f_max >= FORCE_PERSPECTIVE_MAXIMALE - 1e-9
    return {"force_min": round(f_min, 4), "force_max": round(f_max, 4),
            "distance_relative_min": _arrondi(_distance(f_max)),
            "distance_relative_max": _arrondi(_distance(f_min)),
            "pas_force": pas, "tolerance_recouvrement": round(tolerance, 6),
            "distance_determinee": not touche_ortho and not touche_borne,
            "motif": None if not (touche_ortho or touche_borne) else
            "la silhouette ne distingue pas la distance retrouvée %s" % (
                "d'une caméra orthographique (distance infinie)" if touche_ortho
                else "de la borne de perspective cherchée (%.3g)" % FORCE_PERSPECTIVE_MAXIMALE),
            "nature": "borne inférieure de l'incertitude : angles de la pose fixés"}


def _pose_donnee(pose: dict[str, Any]) -> tuple[np.ndarray | None, str | None, str | None]:
    """Caméra imposée → (position, verticale, motif d'échec)."""
    position = pose.get("position", pose.get("camera_depuis"))
    verticale = str(pose.get("verticale", "")).upper()
    if position is None or verticale not in pose_reference.VERTICALES:
        return None, None, "une pose donne `position` (ou `camera_depuis`) et `verticale` (Y ou Z)"
    p = np.asarray(position, dtype=np.float64).reshape(-1)
    if p.shape != (3,) or not np.isfinite(p).all() or not np.linalg.norm(p) > 0:
        return None, None, "position de caméra imposée nulle ou non finie : %s" % (list(map(float, p)),)
    p = p / np.linalg.norm(p)
    if abs(float(p @ pose_reference.VERTICALES[verticale])) > 1.0 - 1e-9:
        return None, None, "caméra imposée parallèle à la verticale : son haut d'image est indéfini"
    return p, verticale, None


DIAGONALE_24X36_MM = float(np.hypot(24.0, 36.0))   # définition de la focale « équivalente 24 × 36 » : même
#                                                   champ diagonal qu'un capteur de 24 × 36 mm


def _focale(modele: rendu_3d.ModeleTexture, pose: dict[str, Any], distance_relative: float, taille_ref: int,
            forme_reference: tuple[int, int]) -> tuple[float, float, dict[str, float]] | None:
    """(champ objet, focale équivalente, champ image) sous la pose `pose` placée à `distance_relative` rayons."""
    etendue = rendu_3d.etendue_projetee(modele, pose["camera_depuis"], pose["verticale"], float(distance_relative),
                                        float(pose.get("roulis_deg") or 0.0))
    if not taille_ref or not etendue["largeur"] or etendue["distance"] is None:
        return None
    plus_grande, distance = max(etendue["largeur"], etendue["hauteur"]), etendue["distance"]
    pixel = plus_grande / float(taille_ref)                         # taille d'un pixel de la référence, plan image
    hauteur_px, largeur_px = forme_reference
    champ_objet = round(float(np.degrees(2.0 * np.arctan(0.5 * plus_grande / distance))), 3)
    champ_image = {"horizontal": round(float(np.degrees(2.0 * np.arctan(0.5 * largeur_px * pixel / distance))), 3),
                   "vertical": round(float(np.degrees(2.0 * np.arctan(0.5 * hauteur_px * pixel / distance))), 3)}
    focale = round(DIAGONALE_24X36_MM * distance / (float(np.hypot(largeur_px, hauteur_px)) * pixel), 2)
    return champ_objet, focale, champ_image


def _camera_retrouvee(modele: rendu_3d.ModeleTexture, pose: dict[str, Any], mesures: dict[str, Any],
                      forme_reference: tuple[int, int], profil: dict[str, Any] | None = None) -> dict[str, Any]:
    """Résumé de la caméra sous laquelle la fidélité est mesurée : azimut, élévation, roulis, champ, écart résiduel.

    L'élévation est la hauteur de la caméra au-dessus du plan horizontal du MODÈLE (sa verticale, `verticale`) :
    une référence vue de face à hauteur d'œil et un modèle livré penché de t degrés vers l'avant ou l'arrière
    se lisent comme une élévation décalée de t. Le champ se déduit de la distance retrouvée : la silhouette du
    modèle, ramenée à la plus grande dimension de celle de la référence, donne la taille d'un pixel de la
    référence dans le plan image ; `champ_objet_deg` est l'angle sous lequel le centre optique voit la plus grande
    dimension de l'objet, `champ_image_deg` celui de l'image de référence entière en supposant l'axe optique en
    son centre (la caméra libre n'a pas de décentrement), et `focale_equivalente_mm` la focale d'un 24 × 36 de
    même champ diagonal. En orthographique, les rayons sont parallèles : champ nul, focale infinie (None).
    """
    distance_relative = pose.get("distance_relative")
    camera: dict[str, Any] = {
        "projection": "perspective" if distance_relative is not None else "orthographique",
        "verticale": pose.get("verticale"), "azimut_deg": pose.get("azimut_deg"),
        "elevation_deg": pose.get("hauteur_deg"), "roulis_deg": pose.get("roulis_deg", 0.0),
        "distance_relative": distance_relative}
    silhouette = mesures.get("silhouette") or {}
    structure = mesures.get("structure") or {}
    camera["ecart_residuel"] = {
        "un_moins_recouvrement": None if "recouvrement" not in silhouette else round(1.0 - silhouette["recouvrement"], 6),
        "ecart_contour_moyen": silhouette.get("ecart_contour_moyen"),
        "un_moins_accord_contours": None if structure.get("correlation_gradients") is None
        else round(1.0 - structure["correlation_gradients"], 6)}
    taille_ref = (mesures.get("grille") or {}).get("taille_reference_px")
    if profil is not None:
        # Ce que la silhouette ne distingue pas : la distance et la focale sont rapportées avec leur intervalle,
        # et une focale non déterminée ne doit servir à aucun contrôle.
        incertitude = dict(profil)
        for cle, d in (("focale_equivalente_mm_min", profil["distance_relative_min"]),
                       ("focale_equivalente_mm_max", profil["distance_relative_max"])):
            lue = None if d is None or not d > 1.0 else _focale(modele, pose, d, taille_ref, forme_reference)
            incertitude[cle] = None if lue is None else lue[1]
        camera["incertitude_distance"] = incertitude
        camera["distance_determinee"] = profil["distance_determinee"]
    if distance_relative is None:
        camera.update({"champ_objet_deg": 0.0, "champ_image_deg": None, "focale_equivalente_mm": None,
                       "champ_motif": "caméra orthographique : rayons parallèles, champ nul et focale infinie"})
        return camera
    lue = _focale(modele, pose, float(distance_relative), taille_ref, forme_reference)
    if lue is None:
        camera.update({"champ_objet_deg": None, "champ_image_deg": None, "focale_equivalente_mm": None,
                       "champ_motif": "étendue projetée ou silhouette de référence indéterminée"})
        return camera
    camera["champ_objet_deg"], camera["focale_equivalente_mm"], camera["champ_image_deg"] = lue
    return camera


# ------------------------------------------------------------------------------------------------ entrée

def _silhouette_sous(modele: rendu_3d.ModeleTexture, alpha_ref: np.ndarray, cote: int, position: np.ndarray,
                     verticale: str, distance: float | None = None, roulis: float = 0.0) -> dict[str, Any] | None:
    """Mesures de silhouette seules, sur la grille de mesure, sous une caméra donnée."""
    _, sur_grille = _vue_sur_grille(modele, position, verticale, cote, SURECHANTILLONNAGE, distance, roulis)
    if sur_grille is None:
        return None
    _, couv_r, _ = _ramener(np.zeros(alpha_ref.shape + (3,)), alpha_ref, alpha_ref, cote)
    return _silhouettes(sur_grille[1] > 0.5, couv_r > 0.5, cote)


def mesurer(maillage: str | Path | rendu_3d.ModeleTexture, reference_rgba: str | Path | np.ndarray,
            pose: dict[str, Any] | None = None, planche: str | Path | None = None,
            camera_libre: bool = True, retirer_fond: bool = False) -> dict[str, Any]:
    """Fidélité du modèle à sa référence détourée. Rend un dictionnaire sérialisable, qui dit toujours
    `mesurable` : vrai seulement si la silhouette ET la couleur ont été mesurées.

    `pose` : caméra de départ imposée, `{"position": [x, y, z], "verticale": "Y"|"Z"}` (ou le rapport de
    `pose_reference.retrouver`), avec au besoin `"roulis_deg"` et `"distance_relative"` (en rayons de l'objet,
    absente ou None = orthographique), affinée sauf avec `"affiner": False` ; sans elle, la caméra est
    retrouvée. `camera_libre` : chercher aussi le roulis et la distance (perspective) ; faux = caméra
    orthographique droite, comme avant. `retirer_fond` : ne pas compter dans la silhouette de référence les
    pixels couleur du fond d'origine (ombre au sol, fond vu par un trou) que le modèle ne couvre pas
    (`couleur_de_fond`) ; la silhouette brute reste rapportée. `planche` : chemin d'un PNG où écrire côte à côte
    le modèle et la référence sur la grille de mesure, pour inspection.
    """
    rapport: dict[str, Any] = {"schema": SCHEMA,
                               "fichier": None if isinstance(maillage, rendu_3d.ModeleTexture) else str(maillage),
                               "reference": str(reference_rgba) if isinstance(reference_rgba, (str, Path)) else None,
                               "limites": []}
    couleur_ref, alpha_ref, motif = lire_reference(reference_rgba)
    if motif:
        rapport.update({"mesurable": False, "motif": motif})
        return rapport
    if isinstance(maillage, rendu_3d.ModeleTexture):
        modele = maillage
    else:
        try:
            modele = rendu_3d.charger(maillage)
        except rendu_3d.ERREURS_DE_LECTURE as erreur:
            rapport.update({"mesurable": False,
                            "motif": "fichier illisible : %s: %s" % (type(erreur).__name__, str(erreur)[:200])})
            return rapport
    rapport["limites"] = list(modele.limites)
    if len(modele.faces) == 0:
        rapport.update({"mesurable": False, "motif": "aucun triangle dans le modèle"})
        return rapport
    lignes, colonnes = np.nonzero(alpha_ref > 0.5)
    taille_ref = int(max(np.ptp(lignes), np.ptp(colonnes)) + 1)
    if min(TAILLE_GRILLE, taille_ref) < TAILLE_GRILLE_MINIMALE:
        rapport.update({"mesurable": False,
                        "motif": "silhouette de référence trop petite (%d px de plus grande dimension)" % taille_ref})
        return rapport

    fond = None
    alpha_recherche = alpha_ref
    if retirer_fond:
        fond, rapport["fond_dans_la_silhouette"] = couleur_de_fond(couleur_ref, alpha_ref)
    if fond is not None:
        alpha_recherche = _sans_fond_exterieur(alpha_ref, fond)
        rapport["fond_dans_la_silhouette"]["part_retiree_pour_la_recherche"] = round(
            1.0 - float((alpha_recherche > 0.5).sum()) / max(int((alpha_ref > 0.5).sum()), 1), 6)
        l2, c2 = np.nonzero(alpha_recherche > 0.5)
        if not len(l2) or min(TAILLE_GRILLE, int(max(np.ptp(l2), np.ptp(c2)) + 1)) < TAILLE_GRILLE_MINIMALE:
            alpha_recherche = alpha_ref
        else:
            taille_ref = int(max(np.ptp(l2), np.ptp(c2)) + 1)
    lectures = _Lectures(modele, couleur_ref, alpha_recherche, taille_ref)
    rivale = None
    if pose is None:
        rapport["pose"], rivale = _retrouver(modele, alpha_recherche, lectures, camera_libre)
        autre = rapport["pose"]["verticales"].get("meilleure_autre_verticale")
        if rapport["pose"]["verticales"].get("autre_verticale_nettement_meilleure"):
            lue = rapport["pose"]["verticales"].get("lecture_autre_verticale") or {}
            rapport["limites"].append(
                "la référence est mieux reproduite avec le haut du modèle sur %s (recouvrement %s, contours %s, "
                "contre %s et %s sur %s, la verticale du format) : le modèle est livré couché, ou sa forme est "
                "fausse ; la caméra reste mesurée sur la verticale du format"
                % (autre["verticale"], lue.get("recouvrement_recherche", autre["recouvrement"]),
                   lue.get("accord_contours"), rapport["pose"].get("recouvrement_recherche"),
                   rapport["pose"].get("accord_contours"), "/".join(rapport["pose"]["verticales"]["cherchees"])))
    else:
        position, verticale, motif = _pose_donnee(pose)
        if motif:
            rapport.update({"mesurable": False, "motif": motif})
            return rapport
        roulis = float(pose.get("roulis_deg") or 0.0)
        distance = pose.get("distance_relative")
        if distance is not None and not (np.isfinite(float(distance)) and float(distance) > 1.0):
            rapport.update({"mesurable": False, "motif": "distance de caméra imposée %s : elle se compte en rayons "
                                                          "de l'objet et doit dépasser 1" % (distance,)})
            return rapport
        force = 0.0 if distance is None else 1.0 / float(distance)
        imposee = {"methode": "imposee", "camera_imposee": [round(float(v), 6) for v in position],
                   "verticale": verticale}
        azimut, hauteur = _angles(verticale, position)
        if pose.get("affiner", True):
            imposee.update(_lecture_affinee(lectures, verticale, azimut, hauteur, camera_libre, roulis, force))
        else:
            imposee.update({"azimut_deg": round(azimut, 4), "hauteur_deg": round(hauteur, 4),
                            "roulis_deg": round(roulis, 4), "force_perspective": round(force, 6),
                            "distance_relative": None if distance is None else float(distance),
                            "projection": "orthographique" if distance is None else "perspective",
                            "camera_depuis": imposee["camera_imposee"], "critere": "aucun (pose imposée telle quelle)"})
        rapport["pose"] = imposee
    position = np.asarray(rapport["pose"]["camera_depuis"], dtype=np.float64)
    rapport["pose"]["lectures_evaluees"] = len(lectures.vues)

    def camera_de(p: dict[str, Any]) -> tuple[float | None, float]:
        return _distance(float(p.get("force_perspective") or 0.0)), float(p.get("roulis_deg") or 0.0)

    distance, roulis = camera_de(rapport["pose"])
    verticale = rapport["pose"]["verticale"]
    alpha_mesure = alpha_ref
    if fond is not None:
        alpha_mesure, part = _retirer_le_fond(modele, alpha_ref, alpha_recherche, fond, position, verticale,
                                              distance, roulis)
        if part > 0 and rapport["pose"].get("critere", "").startswith("silhouettes") and camera_libre:
            # La caméra a été cherchée sans le fond relié au bord extérieur ; le modèle dit maintenant ce qu'il
            # couvre (un trou fermé, l'anse d'une poignée, peut aussi être du fond) : elle est reprise aux pas fins
            # sur la silhouette nette, puis le fond est relu sous la caméra finale.
            l2, c2 = np.nonzero(alpha_mesure > 0.5)
            lectures_nettes = _Lectures(modele, couleur_ref, alpha_mesure, int(max(np.ptp(l2), np.ptp(c2)) + 1))
            p = rapport["pose"]
            grille = p.get("depart") or {"azimut_deg": p["azimut_deg"], "hauteur_deg": p["hauteur_deg"]}
            a, e, r, f = _camera_libre(lectures_nettes, verticale, p["azimut_deg"], p["hauteur_deg"],
                                       (grille["azimut_deg"], grille["hauteur_deg"]), p["roulis_deg"],
                                       p["force_perspective"], niveau_depart=NIVEAU_REPRISE)
            lecture = lectures_nettes(verticale, a, e, r, f) or {}
            position = _position(verticale, a, e)
            p.update({"azimut_deg": round(a, 4), "hauteur_deg": round(e, 4), "roulis_deg": round(r, 4),
                      "force_perspective": round(f, 4), "distance_relative": _arrondi(_distance(f)),
                      "projection": "perspective" if f > FORCE_NULLE else "orthographique",
                      "camera_depuis": [round(float(x), 6) for x in position],
                      "accord_contours": _arrondi(lecture.get("accord")),
                      "recouvrement_recherche": None if not lecture else round(lecture["recouvrement"], 4),
                      "reprise_sans_fond": True})
            p["lectures_evaluees"] += len(lectures_nettes.vues)
            distance, roulis = camera_de(p)
            alpha_mesure, part = _retirer_le_fond(modele, alpha_ref, alpha_mesure, fond, position, verticale,
                                                  distance, roulis)
        rapport["fond_dans_la_silhouette"]["part_retiree"] = round(part, 6)
    mesures, images = _mesures(modele, couleur_ref, alpha_mesure, position, verticale, distance, roulis)
    limites_vue = mesures.pop("limites", [])
    rapport.update(mesures)
    rapport["limites"] = list(dict.fromkeys(rapport["limites"] + limites_vue))
    profil = None
    if camera_libre and (pose is None or pose.get("affiner", True)):
        # La caméra a été cherchée : sa distance l'a été aussi, et le rapport dit ce que la référence en fixe.
        profil = _profil_de_distance(lectures, rapport["pose"])
    rapport["camera"] = _camera_retrouvee(modele, rapport["pose"], mesures, alpha_ref.shape, profil)
    rapport["camera"].update(_butees(rapport["pose"]))
    if profil is not None and not profil["distance_determinee"]:
        rapport["limites"].append("distance de caméra non déterminée : %s ; champ et focale rapportés ne mesurent "
                                  "rien" % profil["motif"])
    for butee in rapport["camera"]["en_butee"]:
        rapport["limites"].append("caméra retrouvée en butée de la recherche (%s) : ce n'est pas un optimum, la "
                                  "pose et la fidélité sous elle ne sont pas conclues" % butee)
    if fond is not None and "silhouette" in rapport:
        # La même caméra contre la silhouette de référence telle que détourée, fond compris.
        rapport["fond_dans_la_silhouette"]["silhouette_brute"] = _silhouette_sous(
            modele, alpha_ref, rapport["grille"]["taille_silhouette_px"], position, verticale, distance, roulis)
    ortho = rapport["pose"].get("orthographique")
    if ortho is not None and "silhouette" in rapport:
        # La même silhouette de référence sous la caméra orthographique droite dont la recherche est partie :
        # ce que la perspective, le roulis et la hauteur continue ont changé, sur la grille de mesure.
        sous_ortho = _silhouette_sous(modele, alpha_mesure, rapport["grille"]["taille_silhouette_px"],
                                      np.asarray(ortho["camera_depuis"]), verticale)
        if sous_ortho is not None:
            ortho["silhouette"] = sous_ortho
            rapport["pose"]["gain_recouvrement"] = round(rapport["silhouette"]["recouvrement"]
                                                         - sous_ortho["recouvrement"], 6)
    if rivale is not None:
        d_rival, r_rival = camera_de(rivale)
        position_rivale = np.asarray(rivale["camera_depuis"])
        alpha_rival = alpha_ref
        if fond is not None:
            alpha_rival, part_rival = _retirer_le_fond(modele, alpha_ref, alpha_recherche, fond, position_rivale,
                                                       rivale["verticale"], d_rival, r_rival)
            rivale["part_fond_retiree"] = round(part_rival, 6)
        sous_rival, _ = _mesures(modele, couleur_ref, alpha_rival, position_rivale, rivale["verticale"],
                                 d_rival, r_rival)
        sous_rival.pop("limites", None)
        rapport["pose_rivale"] = {**rivale, **sous_rival,
                                  "camera": _camera_retrouvee(modele, rivale, sous_rival, alpha_ref.shape)}
    rapport["definitions"] = {
        "recouvrement": "intersection sur union des silhouettes sur la grille de mesure",
        "ecart_contour": "distance moyenne symétrique entre contours / plus grande dimension de la silhouette",
        "source_albedo": "part des pixels du modèle dont la couleur de base vient d'une texture, de couleurs de "
                         "sommets, d'un facteur constant de matériau, ou est inconnue",
        "couleur": "CIEDE2000 en CIE Lab D65 ; grossière = lissage gaussien d'écart type %.4g × taille"
                   % ECHELLE_GROSSIERE,
        "decalage_global": "moyenne Lab (modèle − référence) ; exposition = log2 du rapport des luminances "
                           "modèle / référence ; correction = gain par canal en lumière linéaire",
        "structure": "corrélation des gradients de L* aux écarts types %s px (grille de 256)"
                     % ", ".join("%.3g" % s for s in ECHELLES_STRUCTURE),
        "detail": "énergie de L* − lissage gaussien de %.3g px, modèle / référence" % ECHELLE_DETAIL,
        "relief": "angle (degrés, moyenne quadratique) entre la normale géométrique du modèle et sa normale lissée "
                  "à la même échelle que le détail, sur les seuls pixels où la référence est plate (détail local de "
                  "L* sous %.3g, moyenne quadratique sur deux écarts types) : relief que rien n'atteste"
                  % PLAT_REFERENCE_L,
        "echelle": "mesures d'image sur une grille où la silhouette mesure grille.taille_silhouette_px pixels ; "
                   "le détail et les centiles de ΔE dépendent de cette échelle : ne comparer que des rapports "
                   "de même grille",
        "camera": "caméra libre : roulis (degrés, positif = image tournée dans le sens horaire) et force de "
                  "perspective = rayon de l'objet / distance du centre optique (0 = orthographique), cherchés "
                  "silhouettes d'abord puis contours internes ; orthographique = lecture droite de départ",
        "fond_dans_la_silhouette": "pixels de la silhouette de référence de la couleur du fond d'origine, atténuée "
                                   "d'un facteur commun aux trois canaux (ombre portée) ou non (fond vu par un "
                                   "trou) ; ceux que le modèle ne couvre pas sont retirés avant la mesure",
        "pose": "silhouettes sur la grille de pose_reference (hauteurs %s°, verticale du format), puis lecture "
                "plausible (recouvrement à moins de %.3g du meilleur) qui superpose le mieux les contours internes "
                "(échelles %s px à 256, grille de %d), puis affinage continu dans ±%.3g° d'azimut (en arc) et ±%.3g° "
                "de hauteur ; caméra libre : %.3g demi-pas"
                % ("/".join("%g" % h for h in HAUTEURS_BALAYAGE_DEG), BANDE_SILHOUETTE,
                   ", ".join("%.3g" % s for s in ECHELLES_RECHERCHE), TAILLE_RECHERCHE,
                   DEMI_PAS_AZIMUT, DEMI_PAS_HAUTEUR, ETENDUE_LIBRE),
        "incertitude_distance": "forces de perspective dont le recouvrement reste à moins de sa précision de celui "
                                "de la caméra retenue, angles fixés : borne inférieure de l'incertitude"}
    if planche is not None and images:
        _ecrire_planche(images, planche)
    return rapport


def _ecrire_planche(images: dict[str, np.ndarray], chemin: str | Path) -> Path:
    from PIL import Image

    def en_octets(couleur: np.ndarray, masque: np.ndarray) -> np.ndarray:
        sortie = np.full(couleur.shape, 255, dtype=np.uint8)
        sortie[masque] = np.rint(rendu_3d.lineaire_vers_srgb(couleur[masque]) * 255)
        return sortie

    planche = np.concatenate([en_octets(images["modele"], images["masque_modele"]),
                              en_octets(images["reference"], images["masque_reference"])], axis=1)
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(planche, "RGB").save(chemin)
    return chemin


# ------------------------------------------------------------------------------------------- étalonnage

SCHEMA_ETALONNAGE = "aurora.juge-3d.fidelite.etalonnage.v1"
MODELE_DU_BANC = Path("modele") / "modele_couleurs.glb"        # disposition d'une livraison du banc
REFERENCE_DU_BANC = Path("reference") / "face_detouree.png"


def livraisons_du_banc(dossiers: list[str | Path]) -> list[dict[str, Any]]:
    """Livraisons du banc qui ont un modèle texturé ET une référence détourée : `DOSSIER/*/modele/…` et
    `DOSSIER/*/reference/…`. Une livraison sans l'un des deux n'est pas mesurable contre une référence ; elle est
    rendue avec son motif, jamais passée sous silence. Les dossiers cachés (`.nom` : reçus, caches) ne sont pas
    des livraisons."""
    livraisons = []
    for dossier in dossiers:
        for sujet in sorted(p for p in Path(dossier).iterdir() if p.is_dir() and not p.name.startswith(".")):
            modele, reference = sujet / MODELE_DU_BANC, sujet / REFERENCE_DU_BANC
            manque = [str(c.relative_to(sujet)) for c in (modele, reference) if not c.is_file()]
            livraisons.append({"nom": "%s__%s" % (Path(dossier).name, sujet.name), "modele": str(modele),
                               "reference": str(reference), "manque": manque})
    return livraisons


def _resume_etalonnage(rapport: dict[str, Any]) -> dict[str, Any]:
    """Une ligne du tableau : les mesures de silhouette sous la caméra retrouvée et sous la lecture
    orthographique droite dont elle est partie, la caméra, et ce qui permet de lire une hésitation de pose."""
    if not rapport.get("mesurable") and "silhouette" not in rapport:
        return {"mesurable": False, "motif": rapport.get("motif")}
    pose = rapport.get("pose") or {}
    ortho = (pose.get("orthographique") or {}).get("silhouette") or {}
    camera = rapport.get("camera") or {}
    couleur = rapport.get("couleur") or {}
    ligne = {"mesurable": bool(rapport.get("mesurable")), "motif": rapport.get("motif"),
             "silhouette": rapport.get("silhouette"),
             "silhouette_orthographique_droite": ortho or None,
             "gain_recouvrement": pose.get("gain_recouvrement"),
             "camera": {k: camera.get(k) for k in ("projection", "verticale", "azimut_deg", "elevation_deg",
                                                   "roulis_deg", "distance_relative", "champ_objet_deg",
                                                   "champ_image_deg", "focale_equivalente_mm", "ecart_residuel")},
             "structure": (rapport.get("structure") or {}).get("correlation_gradients"),
             "couleur_grossiere_mediane": (couleur.get("grossiere_apres_correction") or couleur.get("grossiere")
                                           or {}).get("mediane"),
             "marge_pose": pose.get("marge"), "marge_faible": pose.get("marge_faible"),
             "lectures_evaluees": pose.get("lectures_evaluees")}
    rivale = rapport.get("pose_rivale")
    if rivale is not None:
        ligne["rivale"] = {"silhouette": rivale.get("silhouette"),
                           "structure": (rivale.get("structure") or {}).get("correlation_gradients"),
                           "camera": {k: (rivale.get("camera") or {}).get(k)
                                      for k in ("azimut_deg", "elevation_deg", "roulis_deg", "distance_relative")}}
    return ligne


MESURES_DE_SILHOUETTE = ("recouvrement", "part_reference_non_couverte", "part_modele_hors_reference",
                         "ecart_contour_moyen")


def synthese_etalonnage(lignes: list[dict[str, Any]]) -> dict[str, Any]:
    """Distribution de chaque mesure de silhouette sur les livraisons mesurées, par mode de caméra, et, livraison
    par livraison, ce que chaque mode change contre la caméra orthographique droite. Des faits, pas un seuil : le
    tableau dit où tombent les livraisons ; ce qui est bon ou mauvais ne s'y lit pas."""
    par_mode: dict[str, dict[str, Any]] = {}
    for mode in dict.fromkeys(l.get("mode") for l in lignes):
        mesurees = [l for l in lignes if l.get("mode") == mode and l.get("mesurable") and l.get("silhouette")]
        bloc: dict[str, Any] = {"livraisons_mesurees": len(mesurees),
                                "non_mesurables": sorted(l["nom"] for l in lignes
                                                         if l.get("mode") == mode and not l.get("mesurable"))}
        for cle in MESURES_DE_SILHOUETTE:
            valeurs = sorted(float(l["silhouette"][cle]) for l in mesurees if l["silhouette"].get(cle) is not None)
            if valeurs:
                bloc[cle] = {"min": round(valeurs[0], 4), "mediane": round(float(np.median(valeurs)), 4),
                             "max": round(valeurs[-1], 4)}
        for cle in ("duree_s", "memoire_residente_max_mo"):
            valeurs = sorted(float(l[cle]) for l in mesurees if l.get(cle) is not None)
            if valeurs:
                bloc[cle] = {"min": valeurs[0], "mediane": round(float(np.median(valeurs)), 2), "max": valeurs[-1]}
        par_mode[mode] = bloc
    ecarts = []
    droites = {l["nom"]: l for l in lignes if l.get("mode") == "orthographique" and l.get("silhouette")}
    for l in lignes:
        if l.get("mode") == "orthographique" or not l.get("silhouette") or l["nom"] not in droites:
            continue
        d = droites[l["nom"]]["silhouette"]
        ecarts.append({"nom": l["nom"], "mode": l["mode"],
                       **{"delta_" + cle: round(float(l["silhouette"][cle]) - float(d[cle]), 4)
                          for cle in MESURES_DE_SILHOUETTE if l["silhouette"].get(cle) is not None
                          and d.get(cle) is not None}})
    return {"par_mode": par_mode, "contre_orthographique": ecarts}


def empreinte_instrument() -> str:
    """SHA-256 du CODE de l'instrument (ce module, le rendu, la pose de référence) : arbre syntaxique sans
    commentaires ni docstrings, qui ne changent aucune mesure. Deux tableaux de même empreinte ont été mesurés par
    le même code."""
    import ast
    import hashlib

    h = hashlib.sha256()
    for module in (Path(__file__), Path(rendu_3d.__file__), Path(pose_reference.__file__)):
        arbre = ast.parse(module.read_text(encoding="utf-8"))
        for noeud in ast.walk(arbre):
            corps = getattr(noeud, "body", None)
            if isinstance(noeud, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and corps \
                    and isinstance(corps[0], ast.Expr) and isinstance(corps[0].value, ast.Constant) \
                    and isinstance(corps[0].value.value, str):
                noeud.body = corps[1:] or [ast.Pass()]
        h.update(ast.dump(arbre).encode("utf-8"))
    return h.hexdigest()


def _ligne_aboutie(ligne: dict[str, Any]) -> bool:
    """La ligne est-elle une mesure faite (rapport de l'instrument lu, ou livraison sans fichier à mesurer) ?"""
    if not ligne.get("termine"):
        return False
    if "rapport_lu" in ligne:
        return bool(ligne["rapport_lu"])
    # Ligne d'un tableau plus ancien, sans `rapport_lu` : son motif dit si le rapport manquait.
    return not str(ligne.get("motif") or "").startswith("aucun rapport lisible")


def _attendre_avec_pic_memoire(processus: Any) -> float | None:
    """Attend la fin de `processus` (un `subprocess.Popen`), règle son `returncode` et rend le maximum de SA
    mémoire résidente en Mo, celle de ce processus seul (pas l'héritage du parent) : `os.wait4` sous Unix
    (`ru_maxrss` en kibioctets sous Linux, en octets sous macOS), `PeakWorkingSetSize` du processus fini sous
    Windows. None si le système ne la donne pas."""
    import os

    if hasattr(os, "wait4"):
        _, statut, usage = os.wait4(processus.pid, 0)
        processus.returncode = os.waitstatus_to_exitcode(statut)
        unite = 1.0 if sys.platform == "darwin" else 1024.0
        return round(usage.ru_maxrss * unite / (1024.0 * 1024.0), 1)
    processus.wait()
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class _Compteurs(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                            ("PeakPagefileUsage", ctypes.c_size_t)]

            compteurs = _Compteurs()
            compteurs.cb = ctypes.sizeof(compteurs)
            psapi = ctypes.WinDLL("psapi")
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Compteurs), wintypes.DWORD]
            # Le handle de Popen reste ouvert après la fin du processus : ses compteurs restent lisibles.
            if psapi.GetProcessMemoryInfo(int(processus._handle), ctypes.byref(compteurs), compteurs.cb):
                return round(compteurs.PeakWorkingSetSize / (1024.0 * 1024.0), 1)
        except (OSError, AttributeError, TypeError, ValueError):
            pass
    return None


def etalonner(livraisons: list[dict[str, Any]], sortie: str | Path, orthographique: bool = False,
              reprendre: bool = False, python: str | None = None, sans_fond: bool = False) -> dict[str, Any]:
    """Mesure chaque livraison dans un processus à part et écrit, sous `sortie`, son rapport complet
    (`NOM.MODE.json`), sa planche (`NOM.MODE.png`) et le tableau `etalonnage.json`, réécrit après chaque fichier :
    un lot interrompu garde ce qui est fait.

    Un processus par fichier : sa durée murale et le maximum de sa mémoire résidente (`_attendre_avec_pic_memoire`, celle de ce
    processus seul) sont ceux d'une mesure, chargement du modèle compris, sans ce qu'une mesure précédente a laissé
    en mémoire. Un processus tué (manque de mémoire) ou en panne est une ligne non mesurable avec son motif.
    `orthographique` : mesurer aussi chaque fichier sous la caméra orthographique droite d'avant
    (`camera_libre=False`), pour lire ce que la caméra libre change. `sans_fond` : mesurer aussi chaque fichier
    sous la caméra libre avec le fond d'origine retiré de la silhouette de référence (`retirer_fond=True`, mode
    `sans_fond`). Le tableau porte sa synthèse (`synthese_etalonnage`). Ne décide rien.
    """
    import os
    import subprocess
    import time

    sortie = Path(sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    tableau_chemin = sortie / "etalonnage.json"
    empreinte = empreinte_instrument()
    donnees: dict[str, Any] = {"schema": SCHEMA_ETALONNAGE, "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
                               "instrument": SCHEMA, "empreinte_instrument": empreinte, "lignes": []}
    deja: dict[tuple[str, str], dict[str, Any]] = {}
    if reprendre and tableau_chemin.is_file():
        try:
            ancien = json.loads(tableau_chemin.read_text(encoding="utf-8"))
            # Une reprise ne garde que ce que le MÊME instrument a réellement mesuré : un tableau d'un autre code
            # mêlerait deux versions de la mesure, et une ligne sans rapport lisible (processus tué, panne) n'est
            # pas une mesure faite mais un échec à retenter.
            if ancien.get("empreinte_instrument") == empreinte:
                deja = {(l["nom"], l["mode"]): l for l in ancien.get("lignes", []) if _ligne_aboutie(l)}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            deja = {}
    racine_services = Path(__file__).resolve().parents[1]
    modes = ["libre"] + (["orthographique"] if orthographique else []) + (["sans_fond"] if sans_fond else [])
    for livraison in livraisons:
        for mode in modes:
            nom = livraison["nom"]
            if (nom, mode) in deja:
                donnees["lignes"].append(deja[(nom, mode)])
                continue
            ligne: dict[str, Any] = {"nom": nom, "mode": mode, "modele": livraison["modele"],
                                     "reference": livraison["reference"]}
            if livraison.get("manque"):
                ligne.update({"mesurable": False, "termine": True,
                              "motif": "livraison sans %s" % ", ".join(livraison["manque"])})
            else:
                rapport_chemin = sortie / ("%s.%s.json" % (nom, mode))
                commande = [python or sys.executable, "-m", "juge_3d.fidelite", livraison["modele"],
                            livraison["reference"], "--planche", str(sortie / ("%s.%s.png" % (nom, mode)))]
                if mode == "orthographique":
                    commande.append("--orthographique")
                elif mode == "sans_fond":
                    commande.append("--retirer-fond")
                debut = time.monotonic()
                # Rapport lu en UTF-8 : le sous-processus doit l'écrire ainsi (sous Windows, sa sortie vers un
                # fichier serait sinon en cp1252, et un caractère hors de cette page le ferait planter).
                with open(rapport_chemin, "w", encoding="utf-8") as flux, \
                        open(sortie / ("%s.%s.erreurs.txt" % (nom, mode)), "w", encoding="utf-8") as erreurs:
                    processus = subprocess.Popen(commande, stdout=flux, stderr=erreurs, cwd=str(racine_services),
                                                 env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONPATH": os.pathsep.join(
                                                     filter(None, [str(racine_services),
                                                                   os.environ.get("PYTHONPATH")]))})
                    memoire_max_mo = _attendre_avec_pic_memoire(processus)
                duree = time.monotonic() - debut
                ligne.update({"duree_s": round(duree, 2), "memoire_residente_max_mo": memoire_max_mo,
                              "code_retour": processus.returncode, "termine": True})
                try:
                    rapport = json.loads(rapport_chemin.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    rapport = None
                ligne["rapport_lu"] = rapport is not None
                if rapport is None:
                    try:
                        fin = (sortie / ("%s.%s.erreurs.txt" % (nom, mode))).read_text(
                            encoding="utf-8", errors="replace").strip().splitlines()[-1:]
                    except OSError:
                        fin = []
                    if fin:
                        ligne["derniere_erreur"] = fin[0][:300]
                    ligne.update({"mesurable": False,
                                  "motif": "aucun rapport lisible (code de retour %d%s)"
                                           % (processus.returncode, " : processus tué par un signal, manque de "
                                              "mémoire probable" if processus.returncode < 0 else "")})
                else:
                    ligne.update(_resume_etalonnage(rapport))
            donnees["lignes"].append(ligne)
            donnees["synthese"] = synthese_etalonnage(donnees["lignes"])
            provisoire = tableau_chemin.with_suffix(".json.tmp")
            provisoire.write_text(json.dumps(donnees, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(provisoire, tableau_chemin)
    return donnees


def main(arguments: list[str] | None = None) -> int:
    analyse = argparse.ArgumentParser(prog="python -m juge_3d.fidelite",
                                      description="Fidélité mesurée d'un modèle texturé à sa référence détourée.")
    analyse.add_argument("maillage", nargs="?")
    analyse.add_argument("reference", nargs="?")
    analyse.add_argument("--planche", default=None, help="PNG : modèle et référence sur la grille de mesure")
    analyse.add_argument("--orthographique", action="store_true",
                         help="caméra orthographique droite seulement (ni roulis ni perspective), comme avant")
    analyse.add_argument("--retirer-fond", action="store_true",
                         help="EXPÉRIMENTAL : retirer de la silhouette de référence les pixels couleur de fond (ombre "
                              "au sol) ; retire aussi des matières neutres sur fond neutre (étalonnage du 21/11/2026) ; "
                              "avec --etalonner : mesurer aussi chaque livraison ainsi (mode sans_fond)")
    analyse.add_argument("--etalonner", nargs="+", metavar="DOSSIER_DU_BANC", default=None,
                         help="mesurer toutes les livraisons de ces dossiers du banc (*/modele/modele_couleurs.glb "
                              "contre */reference/face_detouree.png), un processus par fichier")
    analyse.add_argument("--sortie", default=None, help="avec --etalonner : dossier des rapports et du tableau")
    analyse.add_argument("--reprendre", action="store_true", help="avec --etalonner : garder les lignes déjà faites")
    a = analyse.parse_args(sys.argv[1:] if arguments is None else arguments)
    if a.etalonner:
        if not a.sortie:
            analyse.error("--etalonner demande --sortie")
        donnees = etalonner(livraisons_du_banc(a.etalonner), a.sortie, orthographique=a.orthographique,
                            reprendre=a.reprendre, sans_fond=a.retirer_fond)
        print(json.dumps({"tableau": str(Path(a.sortie) / "etalonnage.json"), "lignes": len(donnees["lignes"])},
                         ensure_ascii=False))
        return 0
    if not a.maillage or not a.reference:
        analyse.error("MAILLAGE et REFERENCE sont requis (ou --etalonner)")
    rapport = mesurer(a.maillage, a.reference, planche=a.planche, camera_libre=not a.orthographique,
                      retirer_fond=a.retirer_fond)
    print(json.dumps(rapport, ensure_ascii=False, indent=1))
    return 0 if rapport.get("mesurable") else 1


if __name__ == "__main__":
    raise SystemExit(main())
