"""Matière animée d'un GLB : l'eau qui coule, le jet qui retombe, le gaz qui monte, mesurés dans le FICHIER livré.

Une demande où une matière bouge (eau qui coule, jet, fontaine, gaz, fumée, feu, nageur dans l'eau) est livrée sous
quatre formes que le module 3D sait écrire. Ce module lit chacune comme un visualiseur la jouerait, et dit si elle
bouge vraiment, comme une matière ; il ne lit jamais la demande, ni un nom de nœud ou de matériau.

1. **Écoulement par carte de flux** (`extras.aurora_flow` d'un matériau, schéma `aurora.flow.v1`). Le visualiseur
   (`application/src/views/ModelView.tsx`, `_readFlowMeta` et `_collectFlowBindings`, lus le 21/11/2026) fait
   défiler la texture de couleur de base : en défilement continu, l'image est lue en uv + d·t·vitesse_uv, son
   motif avance donc de −d·vitesse_uv en coordonnées de texture ; en deux phases, l'écart est borné (amplitude
   0,12, cycle de min(1,5 ; max(0,02 ; 0,2·vitesse)) par seconde) et pondéré par un masque de saturation de la
   texture (smoothstep 0,28 → 0,52). Mesuré ici : la déclaration est-elle lue (schéma, vitesse, direction,
   texture de couleur présente), quelle part de la surface défile réellement (coordonnées de texture non
   dégénérées, masque non nul), à quelle vitesse en mètres par seconde (la vitesse en texture portée sur la
   surface par le Jacobien des coordonnées de texture de chaque triangle), et dans quel sens : sur une paroi plus
   raide que la plus raide des vagues (limite de déferlement), une eau libre descend la pente ; ailleurs, la
   direction est libre. Chaque îlot de texture a un amont (le bout d'où vient le motif) : une eau qui monte doit y
   être alimentée par une source, c'est-à-dire que son amont touche une autre surface (la buse d'un jet).
2. **Volume de gaz ou de fumée** (`extras.aurora_volume` d'un nœud, schéma `aurora.volume.v1`, lu par
   `application/src/services/matterVolume.ts`) : images de densité en racine sur 8 bits compressées par zlib.
   Mesuré : la densité évolue-t-elle d'une image à l'autre, sans saut ; se disperse-t-elle (la largeur du panache
   croît avec la distance à la source ; une bouffée s'étale dans le temps) ; monte-t-elle (centre de la masse, et
   de la chaleur quand elle est portée, au-dessus de la source) ; d'où part-elle (la source mesurée est le centre
   des cellules les plus denses du champ moyen) et touche-t-elle l'objet qui l'émet.
3. **Liquide animé en maillage** : surface déformable (cibles de morphing ou peau animées), ou déplacée en bloc par
   la piste de son nœud (un niveau qui monte : `mouvement_rigide`), dont le matériau déclare
   une matière qui transmet la lumière (KHR_materials_transmission, KHR_materials_volume, ou un mélange alpha
   BLEND dont l'opacité affichée est translucide sur la plus grande part de l'aire) ou un écoulement, ou
   dont le nœud porte `extras.aurora_milieu`. Mesuré en la posant comme `juge_3d.mouvement` : déplacement,
   continuité d'un instant au suivant, raccord de boucle, volume enclos conservé (un liquide est incompressible),
   intrusion dans les solides immobiles (le contenant), part immergée des corps animés qu'il entoure.
4. **Jet, gouttes, particules** : une population d'au moins trois corps rigides qui volent (chemin parcouru plus
   grand que deux fois leur taille), animés par leur translation. Chaque apparition d'un corps (sa taille affichée
   passe au-dessus du centième de sa taille) est une naissance ; les naissances proches forment une source dont
   l'origine est mesurée. Chaque vol est ajusté par une parabole x(t) = x₀ + v₀·t + ½·a·t² aux moindres carrés :
   l'écart à la parabole, l'accélération (comparée à la gravité normale, le mètre étant l'unité glTF), la part
   des corps qui retombent, les sauts (une goutte qui apparaît en glissant depuis sa cachette), et la part des
   positions visibles enfoncées dans un solide immobile (une goutte qui traverse la vasque). Un vol n'est libre que
   si la parabole le tient, à l'écart près que ses propres clés permettent, et si ses clés elles-mêmes sont sur une
   parabole (au-delà de trois clés : trois points sont toujours sur une parabole) ; une population n'émet que si la
   plupart des vies qu'elle fait naître sont des vols libres (sinon : des pièces qui bougent).

Un fichier sans aucune de ces formes reçoit `matiere_animee: false` et le motif ; une matière transparente
immobile (un liquide dans un verre) y est nommée sans être comptée comme animée.

Le vertical est +Y (convention glTF) ; la gravité est −Y. Le module mesure ; il ne juge pas : c'est le verdict,
qui connaît la demande, qui dit quelle forme était attendue.

Usage :
    python -m juge_3d.matiere FICHIER [FICHIER...] [--cadence 30]
"""
from __future__ import annotations

import json
import math
import sys
import zlib
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d import mouvement
from juge_3d import rig as outils_rig
from juge_3d.solidite import CONTACT_RELATIF

SCHEMA = "aurora.juge-3d.matiere.v1"
SCHEMA_ECOULEMENT = "aurora.flow.v1"
SCHEMA_VOLUME = "aurora.volume.v1"

# ---------------------------------------------------------------------------------------------- définitions
G = 9.80665                       # m/s² : pesanteur normale (3e CGPM, 1901) ; l'unité de longueur glTF est le mètre
GRAVITE = np.array([0.0, -G, 0.0])
# Pente au-delà de laquelle une surface n'est plus une surface libre de liquide : la vague la plus raide déferle à
# H/λ ≈ 0,142 (Michell 1893), soit k·a = π·0,142 ≈ 0,446 et une pente maximale atan(0,446) ≈ 24°. Une eau qui
# défile sur une paroi plus raide coule sous son poids : elle descend.
PENTE_LIBRE_MAX = math.atan(math.pi * 0.142)
CADENCE = mouvement.CADENCE       # instants par seconde (cadence d'un export d'animation courant)
SOUS_PAS_CLES = 4                 # une population est lue quatre fois par intervalle de clés : un viewer affiche
#                                   les états interpolés entre deux clés, et une apparition s'y joue
VISIBLE_RELATIF = 0.01            # un corps affiché à moins du centième de sa plus grande taille n'est plus visible
#                                   (une goutte de 1 cm réduite à 0,1 mm) : c'est la convention des émetteurs, qui
#                                   rangent une particule morte à l'échelle 1e-4
AJUSTE_RELATIF = 0.5              # la parabole est ajustée sur les instants où le corps est affiché à au moins la
#                                   moitié de sa taille du vol : les instants d'apparition sont jugés à part (sauts)
PARTICULES_MIN = 3                # en dessous, ce ne sont que des pièces qui bougent, pas une population
VOL_RELATIF = 2.0                 # un corps vole s'il parcourt plus de deux fois son diamètre
BOUT_RELATIF = 0.05               # amont et aval d'un îlot d'écoulement : les 5 % extrêmes le long du défilement
POINTS_ECOULEMENT = 20000         # points tirés sur les surfaces qui coulent, en proportion de l'aire
POINTS_LIQUIDE = mouvement.POINTS_PAR_PIECE
INSTANTS_CONTENANT = mouvement.INSTANTS_INTERPENETRATION
SOLIDES_MAX = 64                  # solides immobiles fermés examinés (les plus grands par l'aire, près de la matière)
POINTS_CONTACT_MAX = 200000       # points tirés sur les autres surfaces pour la distance de contact
SOURCE_PART = 0.01                # la source d'un volume : centre de la part la plus dense (1 % de la masse) du champ
#                                   moyen dans le temps ; un panache est le plus dense à sa bouche
MASSE_ANALYSE = 0.10              # images d'un volume dont la masse dépasse 10 % du pic : celles où le gaz est là
REGIME_BOUFFEE = 0.25             # une émission dont la première image porte moins du quart du pic de masse est une
#                                   bouffée (même critère que `monde.volume_gltf._dequantifier_champ`)
TRI_RESIDU = 3.0                  # un instant dont le résidu dépasse trois fois le résidu médian du vol est hors parabole
SAUT_VISIBLE = 2.0                # un pas deux fois plus long que celui que la parabole du vol prévoit est un saut
TRANCHES_PANACHE = 12             # tranches le long de l'axe du panache pour mesurer son élargissement
# Ce qui se voit bouger (réparation du 28/11/2026, contre-preuve D1 à D3) :
ECART_COULEUR_PERCEPTIBLE = 2.3   # ΔE*ab : plus petite différence de couleur perceptible (JND en CIELAB, Mahy, Van
#                                   Eycken et Oosterlinck 1994 ; Sharma 2003) ; un défilement qui ne change aucun
#                                   texel affiché d'au moins cet écart ne montre rien qui bouge
SEUIL_MOUVEMENT_RAD_S = math.radians(1.0 / 60.0)   # 1 minute d'arc par seconde : seuil de détection du mouvement
#                                   en présence de repères fixes (Aubert 1886), le plus sensible : sous lui, nul ne
#                                   voit bouger le motif
DECALAGES_MAX = 2048              # décalages lus le long du défilement (un par texel jusqu'à 2048 texels)
LECTURES_PAR_BLOC = 1 << 20       # lectures de texels par bloc (mémoire bornée)
# Contrat du visualiseur (ModelView.tsx, lu le 28/11/2026) : caméra de 46° de champ vertical, sphère englobante de
# la scène cadrée avec une marge de 1,08 (le champ horizontal, à l'aspect 1,4, est plus large).
VISU_CHAMP_VERTICAL = math.radians(46.0)
VISU_MARGE_CADRAGE = 1.08
# Vitesse sur la surface sous laquelle le motif ne se voit pas bouger, rapportée à la diagonale de la scène :
# à la distance de cadrage d = (diagonale/2)·marge/sin(champ/2), une vitesse transverse v se voit sous v/d rad/s.
VITESSE_PERCEPTIBLE_RELATIVE = SEUIL_MOUVEMENT_RAD_S * 0.5 * VISU_MARGE_CADRAGE / math.sin(0.5 * VISU_CHAMP_VERTICAL)

# Contrat du visualiseur (ModelView.tsx, lu le 21/11/2026) : ce qu'il fait d'une déclaration aurora.flow.v1.
VISU_AMPLITUDE_DEUX_PHASES = 0.12
VISU_CYCLE = (0.02, 1.5, 0.2)     # cycles par seconde = clamp(0,2·vitesse, 0,02, 1,5)
VISU_SATURATION = (0.28, 0.52)    # masque fluide : smoothstep de la saturation HSV du texel (valeurs linéaires)
REPETE = {10497, 33648}           # REPEAT, MIRRORED_REPEAT : un défilement continu reste dans l'image
FIXE = 33071                      # CLAMP_TO_EDGE : un défilement continu étire le bord de l'image

# Origine de chaque constante : une définition (ce que la grandeur veut dire, ou la finesse de la mesure), un contrat
# (ce que fait le visualiseur ou la norme), ou un étalonnage daté sur des livraisons réelles. Les étalonnages du
# 28/11/2026 balaient la constante sur les six livraisons de `application/output/3d/juge/matiere/20261121/` ; les
# mesures sont dans `application/output/3d/juge/matiere/20261128/tour2/etalonnage_constantes.json`, qui porte aussi
# le code du balayage. Un plateau dit que la mesure ne dépend pas de la valeur retenue sur ces fichiers ; il ne prouve
# rien hors d'eux.
ORIGINES: dict[str, str] = {
    "G": "définition : pesanteur normale, 3e CGPM (1901)",
    "GRAVITE": "définition : G vers −Y, vertical +Y de la convention glTF 2.0 (2017)",
    "PENTE_LIBRE_MAX": "définition : vague la plus raide avant déferlement, H/λ ≈ 0,142 (Michell 1893)",
    "CADENCE": "définition : juge_3d.mouvement (cadence d'un export d'animation courant, 20/11/2026)",
    "SOUS_PAS_CLES": "définition (21/11/2026) : quatre lectures par intervalle de clés montrent les états interpolés "
                     "qu'un visualiseur affiche entre deux clés, dont l'apparition",
    "VISIBLE_RELATIF": "étalonnage du 28/11/2026 : fontaine et enceinte identiques (naissances, sources, sauts, écart à "
                       "g) sur tout le balayage {0,001 ; 0,01 ; 0,1} : un corps caché y est plus de mille fois plus "
                       "petit que lui-même en vol",
    "AJUSTE_RELATIF": "étalonnage du 28/11/2026 : plateau sur {0,25 ; 0,5} (fontaine et enceinte identiques) ; à 0,75 "
                      "la fontaine perd deux de ses huit sources (vies trop courtes pour être ajustées)",
    "PARTICULES_MIN": "définition (21/11/2026) : une source est un groupe de naissances, et un groupe compte au moins "
                      "trois membres ; deux corps ne sont qu'une paire de pièces",
    "VOL_RELATIF": "étalonnage du 28/11/2026 : fontaine (1 200 corps en vol) et enceinte (90) identiques sur "
                   "{1 ; 2 ; 4} ; définition : un chemin de deux diamètres est un aller et retour hors de sa propre "
                   "empreinte",
    "BOUT_RELATIF": "étalonnage du 28/11/2026 : classes des îlots de la fontaine identiques sur {0,025 ; 0,05 ; 0,1}",
    "POINTS_ECOULEMENT": "définition (21/11/2026) : finesse de la mesure (points tirés en proportion de l'aire)",
    "POINTS_LIQUIDE": "définition : juge_3d.mouvement.POINTS_PAR_PIECE (20/11/2026)",
    "INSTANTS_CONTENANT": "définition : juge_3d.mouvement.INSTANTS_INTERPENETRATION (20/11/2026)",
    "SOLIDES_MAX": "définition (21/11/2026) : borne de mémoire, les plus grands solides fermés d'abord ; un "
                   "dépassement est écrit dans les limites",
    "POINTS_CONTACT_MAX": "définition (21/11/2026) : borne de mémoire ; chaque face garde au moins ses sommets",
    "SOURCE_PART": "étalonnage du 28/11/2026 : flamme identique sur {0,005 ; 0,01}, distance à l'émetteur de 2,9 % à "
                   "3,7 % de la diagonale à 0,02 ; fumée : distance à l'émetteur de 0,11 % à 2,1 % de la diagonale sur "
                   "{0,005 … 0,05}, montée de 0,120 à 0,102 : la plus petite part qui ne dépend pas d'une seule "
                   "cellule",
    "MASSE_ANALYSE": "étalonnage du 28/11/2026 : fumée et flamme identiques sur {0,05 ; 0,1 ; 0,2}",
    "REGIME_BOUFFEE": "contrat : même critère que monde.volume_gltf._dequantifier_champ (21/11/2026)",
    "TRI_RESIDU": "définition : la norme d'un bruit gaussien isotrope en 3D suit la loi de Maxwell, dont la médiane "
                  "vaut 1,538 σ ; trois médianes = 4,61 σ, dépassées par 9·10⁻⁵ des instants ; étalonnage du "
                  "28/11/2026 : à 2, 23 % des vols de la fontaine ne sont plus reconnus comme vols libres ; à 5, "
                  "l'apparition tord l'accélération (écart à g de la fontaine 0,00038 → 0,0099)",
    "SAUT_VISIBLE": "définition (28/11/2026) : un pas deux fois plus long que le pas prévu saute au moins un instant "
                    "entier du vol ; étalonnage : la part des vols qui sautent à l'apparition dans la fontaine vaut "
                    "0,99, 0,95, 0,68 pour 1,5, 2, 3 (pas de plateau : la constante définit la grandeur)",
    "TRANCHES_PANACHE": "étalonnage du 28/11/2026 : élargissement de la fumée 0,130 / 0,130 / 0,121 et de la flamme "
                        "0,063 / 0,066 / 0,067 pour 6 / 12 / 24 tranches (au plus 7 %)",
    "ECART_COULEUR_PERCEPTIBLE": "définition : plus petite différence perceptible ΔE*ab (Mahy, Van Eycken et "
                                 "Oosterlinck 1994)",
    "SEUIL_MOUVEMENT_RAD_S": "définition : seuil de détection du mouvement avec repères fixes (Aubert 1886)",
    "DECALAGES_MAX": "définition (28/11/2026) : un décalage par texel jusqu'à 2 048 texels",
    "LECTURES_PAR_BLOC": "définition (28/11/2026) : borne de mémoire des lectures de texels",
    "VISU_CHAMP_VERTICAL": "contrat : ModelView.tsx, lu le 28/11/2026",
    "VISU_MARGE_CADRAGE": "contrat : ModelView.tsx, lu le 28/11/2026",
    "VITESSE_PERCEPTIBLE_RELATIVE": "définition (28/11/2026) : SEUIL_MOUVEMENT_RAD_S à la distance de cadrage du "
                                    "visualiseur",
    "VISU_AMPLITUDE_DEUX_PHASES": "contrat : ModelView.tsx, lu le 21/11/2026",
    "VISU_CYCLE": "contrat : ModelView.tsx, lu le 21/11/2026",
    "VISU_SATURATION": "contrat : ModelView.tsx, lu le 21/11/2026",
    "REPETE": "contrat : glTF 2.0 (2017), codes des échantillonneurs REPEAT et MIRRORED_REPEAT",
    "FIXE": "contrat : glTF 2.0 (2017), code CLAMP_TO_EDGE",
    "CONTACT_RELATIF": "définition : juge_3d.solidite (20/11/2026)",
    "OPACITE_NIVEAU": "définition (28/11/2026) : un niveau d'un canal alpha sur 8 bits",
    "MAJORITE": "définition (28/11/2026) : au moins la moitié",
}
OPACITE_NIVEAU = 1.0 / 255.0      # une opacité à moins d'un niveau d'un canal 8 bits de 0 ou de 1 est 0 ou 1
MAJORITE = 0.5                    # la plupart : un vol tenu sur la majorité de ses instants, une émission dont la
#                                   majorité des vies nées volent librement
# Les clés d'un vol libre (troisième tour du 28/11/2026, pistons à clés espacées) : un vol libre a une accélération
# constante, ses clés sont donc sur une parabole. Trois points sont toujours sur une parabole : il en faut une
# quatrième pour qu'une clé puisse la contredire.
CLES_DETERMINANTES = 4
ECART_CLES_RELATIF = 1e-3         # écart quadratique moyen des clés à leur parabole, rapporté à la flèche |a|·T²/8 du
#                                   vol, au-delà duquel l'accélération n'est pas constante (voir ORIGINES)
MEMOIRE_CLES = 1 << 28            # octets des repères monde lus aux instants des clés (par blocs de corps)
ORIGINES.update({
    "CLES_DETERMINANTES": "définition (28/11/2026) : une parabole passe par trois points quelconques ; la quatrième "
                          "clé est la première qui peut la contredire",
    "ECART_CLES_RELATIF": "étalonnage du 28/11/2026 (troisième tour) : vols réels du 21/11/2026, rapport écart des "
                          "clés / flèche au plus 4,0·10⁻⁵ (fontaine, 1 333 vols) et 2,7·10⁻⁶ (enceinte, 162 vols) ; "
                          "mécaniques construites (demi-sinusoïde, quart de sinusoïde, rampes adoucies de degré 3 et "
                          "5, de 4 à 61 clés) au moins 1,8·10⁻², sauf quatre clés symétriques d'une demi-sinusoïde "
                          "(exactes sur une parabole : limite) ; classement identique sur {10⁻⁴ ; 10⁻³ ; 10⁻²}, valeur "
                          "au milieu logarithmique de l'écart : application/output/3d/juge/matiere/20261128/tour3/"
                          "etalonnage_cles.json",
    "MEMOIRE_CLES": "définition (28/11/2026) : borne de mémoire des repères lus aux instants des clés",
})

ERREURS_DE_LECTURE = mouvement.ERREURS_DE_LECTURE + (zlib.error,)
_r = outils_rig._r
_r_sig = outils_rig._r_sig


def _vec(v: Any, n: int = 4) -> list[float] | None:
    if v is None:
        return None
    return [_r(float(x), n) for x in np.asarray(v, dtype=np.float64).reshape(-1)]


def _nombre(x: Any) -> float | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(float(x)) else None


def _souder(points: np.ndarray, tolerance: float) -> tuple[np.ndarray, np.ndarray]:
    """La soudure de `juge_3d.rig`, précédée du regroupement des sommets exactement confondus.

    La recherche de paires proches énumère toutes les paires d'une grappe : n sommets confondus en un point en
    donnent n·(n−1)/2. Une scène qui range des milliers de sommets au même endroit (pièces réduites à l'échelle
    zéro, sommets dégénérés) épuisait ainsi la mémoire (6 Go, fontaine_place du 21/11/2026). Les sommets
    identiques appartiennent forcément à la même grappe : on les regroupe d'abord, exactement, puis on soude les
    points distincts. Le résultat est celui de `rig._souder` (mêmes grappes, même ordre des représentants).
    """
    n = len(points)
    if n == 0:
        return outils_rig._souder(points, tolerance)
    uniques, inverse_u = np.unique(points, axis=0, return_inverse=True)
    inverse_u = inverse_u.reshape(-1)
    if len(uniques) == n:
        return outils_rig._souder(points, tolerance)
    # représentant de chaque point distinct : le plus petit indice d'origine qui le porte
    plus_petit = np.full(len(uniques), n, dtype=np.int64)
    np.minimum.at(plus_petit, inverse_u, np.arange(n))
    ordre = np.argsort(plus_petit, kind="stable")      # les distincts dans l'ordre du fichier
    rang = np.empty_like(ordre)
    rang[ordre] = np.arange(len(ordre))
    premier_d, inverse_d = outils_rig._souder(uniques[ordre], tolerance)
    return plus_petit[ordre][premier_d], inverse_d[rang[inverse_u]]


def _lisse(a: float, b: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _lab(lineaire: np.ndarray) -> np.ndarray:
    """CIELAB (blanc D65) de couleurs sRGB linéaires (matrice de la norme IEC 61966-2-1)."""
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = np.clip(lineaire, 0.0, None) @ m.T / np.array([0.95047, 1.0, 1.08883])
    e = 216.0 / 24389.0
    f = np.where(xyz > e, np.cbrt(xyz), (24389.0 / 27.0 * xyz + 16.0) / 116.0)
    return np.stack([116.0 * f[..., 1] - 16.0, 500.0 * (f[..., 0] - f[..., 1]), 200.0 * (f[..., 1] - f[..., 2])],
                    axis=-1)


def _pas_de_reference(pas: np.ndarray, nul: float = 0.0) -> float:
    """Pas typique d'un mouvement : le pas médian, tant qu'il n'est pas nul ; le pas moyen sinon.

    Le saut est le plus grand pas rapporté à ce pas typique. Le pas médian est celui que fait la matière la plupart du
    temps : un mouvement par à-coups (un cran toutes les trois images) y garde tout son saut, alors qu'un pas moyen,
    dominé par les à-coups eux-mêmes, l'effacerait (contre-preuve V1 du 28/11/2026). Quand plus de la moitié des
    instants sont immobiles (pas médian au plus `nul`, la résolution de la mesure), il n'y a pas de pas typique ; le
    pas moyen est alors celui d'un mouvement qui parcourrait le même chemin régulièrement sur la même durée, et un
    mouvement fait tout entier en un instant y donne un saut égal au nombre de pas (réparation D4 du 28/11/2026 : un
    liquide ou un gaz figé puis changé d'un coup n'avait « pas de saut »).

    Le pas typique se lit sur les pas AUTRES que le plus grand (le pas jugé ne témoigne pas pour lui-même), et à
    égalité exacte entre deux pas (autant de crans que de pas fins : un cran une image sur deux) c'est le plus petit
    qui est typique : médiane basse. Sans cela, la médiane d'un escalier de période 2 tombait entre le cran et le pas
    fin ou sur l'un des deux selon la parité du nombre de pas, et le saut valait 2 ou 1 au lieu du rapport du cran au
    pas fin (troisième tour du 28/11/2026). Pour un mouvement régulier, ôter un pas sur des dizaines ne déplace la
    médiane que d'un rang."""
    if not len(pas):
        return 0.0
    autres = np.delete(np.asarray(pas, dtype=np.float64), int(np.argmax(pas))) if len(pas) > 1 else np.asarray(pas)
    mediane = float(np.quantile(autres, 0.5, method="lower"))
    return mediane if mediane > nul else float(np.mean(pas))


def _transport_hors_quantification(avant: np.ndarray, apres: np.ndarray) -> float:
    """Plus petit changement de densité Σ|Δρ| compatible avec deux images codées (octets en racine, aurora.volume.v1).

    L'écrivain (`monde.volume_gltf`) code un octet q = arrondi(255·√ρ) : l'octet q représente tout champ dont la
    racine est à moins d'un demi-niveau de q. Deux images d'un même champ, ou de deux champs qui ne diffèrent que d'un
    souffle, peuvent donc différer d'un niveau dans n'importe quelle cellule sans que rien n'ait bougé (bruit ou
    tremblement de quantification). La part du changement qu'aucune requantification ne produit est, par cellule,
    le plus petit écart entre les deux intervalles : ((q₂ − ½)² − (q₁ + ½)²)/255² = (|Δq| − 1)₊·(q₁ + q₂)/255²
    (définition, 28/11/2026 ; contre-preuve D3, second tour : un bruit d'un niveau sur toutes les cellules
    comptait comme une évolution).

    Limite (troisième tour, 28/11/2026, documentée et fixée par un test) : un tramage indépendant de ±1 niveau tiré à
    chaque image sur chaque cellule (deux niveaux d'écart possibles) compte comme une évolution. Aucune borne générale
    ne l'en sépare sans perdre un vrai transport : élargir l'intervalle d'un octet à ±1 niveau efface une dérive lente
    de 0,2 niveau par image (contre-preuve du second tour) ; additionner les intervalles par blocs de 2 × 2 × 2 (échelle
    de Nyquist) compense le tramage, mais la largeur des cellules restées immobiles d'un bloc y absorbe un front qui
    avance de deux niveaux dans le panache (0,013 contre 0,073 par cellule ; masse d'une cellule : 0,038) ;
    un test de signe (somme signée au-delà de trois écarts types) exige plus de neuf cellules cohérentes par bloc,
    qu'une couche d'une cellule n'a pas ; opposer la dérive depuis la première image au changement entre deux images
    (un tramage ne s'accumule pas) laisse un écart aléatoire qui croît comme la racine du nombre de cellules, alors
    que le seuil de « figé » est la masse d'une seule cellule. Mesures :
    application/output/3d/juge/matiere/20261128/tour3/tramage_limite.json. L'écrivain `monde.volume_gltf` arrondit
    sans tramage."""
    ecart = np.abs(apres - avant)
    utile = ecart >= 2
    if not utile.any():
        return 0.0
    return float(((ecart[utile] - 1) * (avant[utile] + apres[utile])).sum()) / (255.0 * 255.0)


def _retournements(x: np.ndarray, tolerance: float) -> int:
    """Plus grand nombre, sur un axe, de changements de sens d'une amplitude supérieure à `tolerance`.

    Sous une accélération constante, chaque composante de la vitesse est affine en temps : elle ne change de signe
    qu'une fois au plus. Un corps qui fait deux allers-retours visibles (plus grands que lui) n'est pas en vol libre."""
    pire = 0
    for c in range(x.shape[1]):
        v = x[:, c]
        d = np.diff(v)
        signes = np.sign(d[np.abs(d) > 0])
        if len(signes) < 2 or not np.any(signes[1:] != signes[:-1]):
            continue                                   # monotone sur cet axe : aucun changement de sens
        sens, extreme, bas, haut, n = 0, float(v[0]), float(v[0]), float(v[0]), 0
        for y in v[1:].tolist():
            if sens == 0:
                bas, haut = min(bas, y), max(haut, y)
                if y - bas > tolerance:
                    sens, extreme = 1, y
                elif haut - y > tolerance:
                    sens, extreme = -1, y
            elif sens == 1:
                if y > extreme:
                    extreme = y
                elif extreme - y > tolerance:
                    sens, extreme, n = -1, y, n + 1
            else:
                if y < extreme:
                    extreme = y
                elif y - extreme > tolerance:
                    sens, extreme, n = 1, y, n + 1
        pire = max(pire, n)
    return pire


# ---------------------------------------------------------------------------------------------- contexte

class _Contexte:
    """Ce que toutes les formes partagent : document, repères de repos, clips lus, nœuds animés, matières."""

    def __init__(self, gltf: dict, binaire: bytes, cadence: float, limites: list[str]) -> None:
        from monde import glb_lecture

        self.gltf, self.binaire, self.cadence, self.limites = gltf, binaire, cadence, limites
        self.scene = mouvement._Scene(gltf, limites)
        self.noeuds = self.scene.noeuds
        self.repos = self.scene.monde([], np.zeros(1))
        self.clips: list[dict[str, Any]] = []
        for rang, animation in enumerate(gltf.get("animations", [])):
            local: list[str] = []
            try:
                pistes = mouvement._pistes(gltf, binaire, animation, local)
            except ERREURS_DE_LECTURE as erreur:
                limites.append("animation %d illisible : %s: %s" % (rang, type(erreur).__name__, erreur))
                continue
            self.clips.append({"indice": rang, "nom": mouvement._nom(animation), "pistes": pistes})
        enfants: dict[int, list[int]] = {}
        for c, p in self.scene.parent.items():
            enfants.setdefault(p, []).append(c)
        self.enfants = enfants
        # Nœuds dont le repère bouge (piste TRS non constante sur lui ou un ancêtre) et nœuds dont les poids de
        # morphing bougent, sur l'ensemble des clips.
        trs = {p["noeud"] for c in self.clips for p in c["pistes"] if p["chemin"] != "weights" and not p["constante"]}
        self.morph = {p["noeud"] for c in self.clips for p in c["pistes"] if p["chemin"] == "weights"
                      and not p["constante"]}
        self.mobiles = set()
        for i in self.scene.ordre:
            parent = self.scene.parent.get(i)
            if i in trs or (parent is not None and parent in self.mobiles):
                self.mobiles.add(i)
        self.articulations = {int(j) for peau in gltf.get("skins", []) for j in peau.get("joints", [])}
        self.prims = [p for p in glb_lecture.primitives(gltf) if "POSITION" in p["attributs"]
                      and int(gltf["meshes"][p["maillage"]]["primitives"][p["primitive"]].get("mode", 4)) == 4]
        self.volumes = {i for i, nd in enumerate(self.noeuds) if isinstance((nd.get("extras") or {}).get(
            "aurora_volume"), dict)}
        self.milieux = {i for i, nd in enumerate(self.noeuds) if isinstance((nd.get("extras") or {}).get(
            "aurora_milieu"), dict)}
        self.fluides = {i for i, m in enumerate(gltf.get("materials", [])) if _materiau_fluide(m)}
        self.ecoulements = {i for i, m in enumerate(gltf.get("materials", []))
                            if isinstance((m.get("extras") or {}).get("aurora_flow"), dict)}
        self.naissances: list[np.ndarray] = []      # points où naissent les particules (rempli par les populations)
        self.rayon_particule = 0.0
        self.vitesses_naissance: list[np.ndarray] = []  # vitesse initiale de chaque naissance (NaN : vol non ajusté)
        self.noeuds_particules: set[int] = set()   # nœuds portés par les corps d'une population (rempli par elles)
        self._geometrie: dict[int, tuple[np.ndarray, np.ndarray]] = {}
        self._solides: list[dict[str, Any]] | None = None
        boites = [self.boite_prim(k) for k in range(len(self.prims))]
        boites = [b for b in boites if b is not None]
        self.taille = float(np.linalg.norm(np.max([b[1] for b in boites], axis=0) - np.min([b[0] for b in boites],
                                                                                            axis=0))) if boites else 0.0
        # une matière qui laisse passer la lumière par le mélange alpha (une eau écrite en BLEND sans transmission)
        self.opacites: dict[int, float | None] = {}
        self.translucides = _materiaux_translucides(self)
        self.fluides |= self.translucides

    # -- géométrie de repos, lue à la demande

    def geometrie(self, k: int) -> tuple[np.ndarray, np.ndarray]:
        """Positions monde au repos (poids de morphing de repos compris) et faces d'une primitive."""
        if k not in self._geometrie:
            p = self.prims[k]
            brut = self.gltf["meshes"][p["maillage"]]["primitives"][p["primitive"]]
            v = outils_rig._accesseur(self.gltf, self.binaire, p["attributs"]["POSITION"])
            cibles = brut.get("targets", [])
            if cibles:
                w = self.scene.poids_morphing(p["noeud"], len(cibles))
                for m, t in enumerate(cibles):
                    if w[m] and "POSITION" in t:
                        v = v + w[m] * outils_rig._accesseur(self.gltf, self.binaire, t["POSITION"])
            if "indices" in brut:
                f = outils_rig._accesseur(self.gltf, self.binaire, brut["indices"]).astype(np.int64).reshape(-1)
            else:
                f = np.arange(len(v), dtype=np.int64)
            f = f[: len(f) - len(f) % 3].reshape(-1, 3)
            if len(f) and (f.max() >= len(v) or f.min() < 0):
                raise ValueError("indices de faces hors des sommets (nœud %d)" % p["noeud"])
            m = p["matrice"]
            monde_v = v @ m[:3, :3].T + m[:3, 3]
            if not np.isfinite(monde_v).all():
                raise ValueError("positions non finies (nœud %d)" % p["noeud"])
            self._geometrie[k] = (monde_v, f)
        return self._geometrie[k]

    def boite_prim(self, k: int) -> tuple[np.ndarray, np.ndarray] | None:
        """Boîte monde d'une primitive au repos, par les bornes de son accesseur (obligatoires en glTF 2.0)."""
        p = self.prims[k]
        acc = self.gltf["accessors"][p["attributs"]["POSITION"]]
        if "min" not in acc or "max" not in acc:
            v, _ = self.geometrie(k)
            return (v.min(axis=0), v.max(axis=0)) if len(v) else None
        mn, mx = np.asarray(acc["min"], dtype=np.float64), np.asarray(acc["max"], dtype=np.float64)
        coins = np.array([[x, y, z] for x in (mn[0], mx[0]) for y in (mn[1], mx[1]) for z in (mn[2], mx[2])])
        m = p["matrice"]
        c = coins @ m[:3, :3].T + m[:3, 3]
        return c.min(axis=0), c.max(axis=0)

    def anime(self, noeud: int) -> bool:
        """Le nœud est déplacé, déformé par ses poids, ou porte une peau dont une articulation bouge."""
        if noeud in self.mobiles or noeud in self.morph:
            return True
        peau = self.noeuds[noeud].get("skin")
        if peau is not None:
            return any(int(j) in self.mobiles for j in self.gltf["skins"][int(peau)].get("joints", []))
        return False

    def materiere(self, k: int) -> str:
        """Nature déclarée de la matière d'une primitive : volume, écoulement, transparente, ou solide."""
        p = self.prims[k]
        if p["noeud"] in self.volumes:
            return "volume"
        if p["materiau"] in self.ecoulements:
            return "ecoulement"
        if p["materiau"] in self.fluides or p["noeud"] in self.milieux:
            return "transparente"
        return "solide"

    # -- solides immobiles (contenants, sol, vasques) et surfaces de contact

    def solides(self) -> list[dict[str, Any]]:
        """Solides immobiles fermés : nœuds non animés dont la matière est opaque, soudés par position."""
        if self._solides is not None:
            return self._solides
        par_noeud: dict[int, list[int]] = {}
        for k, p in enumerate(self.prims):
            if self.materiere(k) != "solide" or self.anime(p["noeud"]) or p["noeud"] in self.articulations:
                continue
            if self.noeuds[p["noeud"]].get("skin") is not None:
                continue
            par_noeud.setdefault(p["noeud"], []).append(k)
        self._solides = []
        for noeud, ks in par_noeud.items():
            boites = [self.boite_prim(k) for k in ks]
            boites = [b for b in boites if b is not None]
            if not boites:
                continue
            self._solides.append({"noeud": noeud, "prims": ks, "min": np.min([b[0] for b in boites], axis=0),
                                  "max": np.max([b[1] for b in boites], axis=0)})
        return self._solides

    def conteneurs(self, mn: np.ndarray, mx: np.ndarray) -> list[dict[str, Any]]:
        """Solides immobiles FERMÉS dont la boîte touche [mn, mx], prêts pour le test de parité (les plus grands)."""
        marge = CONTACT_RELATIF * max(self.taille, 1e-12)
        proches = [s for s in self.solides() if np.all(s["max"] >= mn - marge) and np.all(s["min"] <= mx + marge)]
        retenus = []
        for s in proches:
            if "ferme" not in s:
                morceaux = [self.geometrie(k) for k in s["prims"]]
                v = np.concatenate([m[0] for m in morceaux])
                decalages = np.cumsum([0] + [len(m[0]) for m in morceaux])
                f = np.concatenate([m[1] + d for m, d in zip(morceaux, decalages[:-1])])
                tolerance = mouvement.SOUDURE_RELATIVE * float(np.linalg.norm(np.ptp(v, axis=0)))
                premier, inverse = _souder(v, tolerance)
                fs = inverse[f]
                fs = fs[(fs[:, 0] != fs[:, 1]) & (fs[:, 1] != fs[:, 2]) & (fs[:, 0] != fs[:, 2])]
                ferme = len(fs) >= 4
                if ferme:
                    _, compte, _ = outils_rig._aretes_et_incidence(fs, len(premier))
                    ferme = bool(np.all(compte == 2))
                s["ferme"] = ferme
                if ferme:
                    s["sommets"], s["faces"] = v[premier], fs
                    t = s["sommets"][fs]
                    s["aire"] = float(0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum())
            if s["ferme"]:
                retenus.append(s)
        if len(retenus) > SOLIDES_MAX:
            self.limites.append("%d solides immobiles fermés près de la matière : les %d plus grands examinés"
                                % (len(retenus), SOLIDES_MAX))
            retenus = sorted(retenus, key=lambda s: -s["aire"])[:SOLIDES_MAX]
        for s in retenus:
            if "parite" not in s:
                s["parite"] = mouvement._preparer_conteneur(s["sommets"], s["faces"])
        return retenus

    def points_autres(self, mn: np.ndarray, mx: np.ndarray, exclure: set[int]) -> np.ndarray:
        """Points tirés en proportion de l'aire sur les surfaces affichées proches de [mn, mx], hors `exclure`."""
        marge = 0.1 * float(np.linalg.norm(mx - mn)) + CONTACT_RELATIF * self.taille
        triangles = []
        for k in range(len(self.prims)):
            if k in exclure:
                continue
            b = self.boite_prim(k)
            if b is None or np.any(b[1] < mn - marge) or np.any(b[0] > mx + marge):
                continue
            v, f = self.geometrie(k)
            if len(f):
                triangles.append(v[f])
        if not triangles:
            return np.zeros((0, 3))
        t = np.concatenate(triangles)
        aire = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
        nombre = mouvement._repartir(aire, int(min(POINTS_CONTACT_MAX, max(len(t), 1) * 4)))
        face, bary = mouvement._barycentres_sur_faces(nombre)
        points = np.einsum("pk,pkj->pj", bary, t[face])
        # chaque face garde au moins ses sommets : une petite buse ne doit pas disparaître entre deux tirages
        return np.concatenate([points, t.reshape(-1, 3)[:: max(1, len(t) * 3 // POINTS_CONTACT_MAX)]])


def _materiau_fluide(m: dict) -> bool:
    """Le matériau déclare une matière qui transmet la lumière, ou un écoulement."""
    if not isinstance(m, dict):
        return False
    ext = m.get("extensions") or {}
    trans = ext.get("KHR_materials_transmission")
    if isinstance(trans, dict) and (_nombre(trans.get("transmissionFactor")) or 0.0) > 0:
        return True
    if isinstance(ext.get("KHR_materials_volume"), dict):
        return True
    return isinstance((m.get("extras") or {}).get("aurora_flow"), dict)


def _alpha_texture(ctx: _Contexte, indice_texture: int) -> np.ndarray | None:
    """Canal alpha d'une texture du GLB, en [0, 1] (h, w, 1) ; None si l'image est illisible ou sans alpha."""
    import io

    from PIL import Image

    try:
        tex = ctx.gltf["textures"][indice_texture]
        vue = ctx.gltf["bufferViews"][ctx.gltf["images"][tex["source"]]["bufferView"]]
        debut = int(vue.get("byteOffset", 0))
        image = Image.open(io.BytesIO(bytes(ctx.binaire[debut:debut + int(vue["byteLength"])])))
        if "A" not in image.getbands() and image.mode != "P":
            return None
        return np.asarray(image.convert("RGBA"), dtype=np.float64)[..., 3:4] / 255.0
    except (KeyError, IndexError, OSError, ValueError, TypeError):
        return None


def _materiaux_translucides(ctx: _Contexte) -> set[int]:
    """Matériaux en mélange alpha (alphaMode BLEND) dont la plus grande part de la surface affichée est translucide.

    En glTF 2.0, l'alpha d'un matériau BLEND est son opacité : la couleur affichée est mêlée à ce qui est derrière.
    Une eau, une fumée de verre, un voile écrits ainsi laissent passer la lumière sans KHR_materials_transmission. Un
    détourage (feuillage, mèches, décalque écrits en BLEND) n'est pas une matière translucide : son alpha est presque
    partout 0 (rien n'est affiché) ou 1 (opaque). L'opacité affichée est facteur × alpha du texel (au centre de chaque
    face) × alpha de COLOR_0 ; le matériau est translucide si sa médiane, pondérée par l'aire, est à au moins un
    niveau d'un canal alpha sur 8 bits des deux bornes : 1/255 ≤ médiane ≤ 254/255 (définition, 28/11/2026 ;
    observation (b) de la contre-preuve : une eau en BLEND sans transmission n'était pas reconnue)."""
    retenus: set[int] = set()
    materiaux = ctx.gltf.get("materials") or []
    for i, m in enumerate(materiaux):
        if not isinstance(m, dict) or m.get("alphaMode") != "BLEND" or i in ctx.fluides:
            continue
        ks = [k for k, p in enumerate(ctx.prims) if p["materiau"] == i]
        if not ks:
            continue
        pbr = m.get("pbrMetallicRoughness") or {}
        facteur = pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0])
        alpha_facteur = _nombre(facteur[3]) if isinstance(facteur, list) and len(facteur) == 4 else 1.0
        alpha_facteur = 1.0 if alpha_facteur is None else min(max(alpha_facteur, 0.0), 1.0)
        texture = pbr.get("baseColorTexture") if isinstance(pbr.get("baseColorTexture"), dict) else None
        alpha_image = enveloppes = None
        if texture is not None and isinstance(texture.get("index"), int) and not isinstance(texture["index"], bool):
            alpha_image = _alpha_texture(ctx, texture["index"])
            if alpha_image is not None:
                tex = ctx.gltf["textures"][texture["index"]]
                echant = ctx.gltf.get("samplers", [])[tex["sampler"]] if "sampler" in tex else {}
                enveloppes = (int(echant.get("wrapS", 10497)), int(echant.get("wrapT", 10497)))
        valeurs, aires = [], []
        try:
            for k in ks:
                v, f = ctx.geometrie(k)
                if not len(f):
                    continue
                t = v[f]
                aire = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
                opacite = np.full(len(f), alpha_facteur)
                attributs = ctx.prims[k]["attributs"]
                cle_uv = "TEXCOORD_%d" % int(texture.get("texCoord", 0)) if texture is not None else None
                if alpha_image is not None and cle_uv in attributs:
                    uv = outils_rig._accesseur(ctx.gltf, ctx.binaire, attributs[cle_uv])
                    opacite = opacite * _lire_texel(alpha_image, uv[f].mean(axis=1), enveloppes)[:, 0]
                if "COLOR_0" in attributs:
                    couleur = outils_rig._accesseur(ctx.gltf, ctx.binaire, attributs["COLOR_0"])
                    if couleur.shape[1] == 4:
                        opacite = opacite * couleur[f, 3].mean(axis=1)
                valeurs.append(opacite)
                aires.append(aire)
        except ERREURS_DE_LECTURE as erreur:
            ctx.limites.append("opacité du matériau %d illisible : %s: %s" % (i, type(erreur).__name__, erreur))
            continue
        if not valeurs:
            continue
        mediane = mouvement._centiles(np.concatenate(valeurs), np.concatenate(aires), (50.0,))[0]
        ctx.opacites[i] = None if mediane is None else _r(mediane)
        if mediane is not None and OPACITE_NIVEAU <= mediane <= 1.0 - OPACITE_NIVEAU:
            retenus.add(i)
    return retenus


# ---------------------------------------------------------------------------------------------- 1. écoulement

def _lecture_visualiseur(flux: dict, materiau: dict, gltf: dict) -> tuple[bool, list[str], dict[str, Any]]:
    """Ce que `_readFlowMeta` et `_collectFlowBindings` retiennent de la déclaration, et pourquoi ils la rejettent."""
    motifs, rejete = [], False
    schema = flux.get("schema")
    if schema not in (None, "", SCHEMA_ECOULEMENT):
        motifs.append("schéma %r inconnu du visualiseur (attendu %s)" % (schema, SCHEMA_ECOULEMENT))
        rejete = True
    vitesse = _nombre(flux.get("vitesse"))
    if vitesse is None:
        motifs.append("« vitesse » absente ou non numérique : le visualiseur ignore l'écoulement")
        rejete = True
    direction = flux.get("direction")
    d = None
    if not isinstance(direction, list) or len(direction) < 2 or any(_nombre(x) is None for x in direction[:2]):
        motifs.append("« direction » absente ou mal formée (deux nombres attendus)")
        rejete = True
    else:
        d = np.array([float(direction[0]), float(direction[1])])
        d = d / (np.linalg.norm(d) or 1.0)       # le visualiseur divise par la norme, 1 si elle est nulle
    pbr = materiau.get("pbrMetallicRoughness") or {}
    texture = pbr.get("baseColorTexture")
    if not isinstance(texture, dict):
        motifs.append("aucune texture de couleur de base : le visualiseur n'a rien à faire défiler")
        rejete = True
    else:
        # le chargeur glTF ne donne une carte (`material.map`) que si la texture et son image existent
        indice = texture.get("index")
        textures = gltf.get("textures") or []
        if isinstance(indice, bool) or not isinstance(indice, int) or not 0 <= indice < len(textures):
            motifs.append("la texture de couleur de base %r n'existe pas : le visualiseur n'a pas de carte" % (indice,))
            rejete = True
            texture = None
        elif not textures[indice].get("extensions") and (
                not isinstance(textures[indice].get("source"), int)
                or not 0 <= textures[indice]["source"] < len(gltf.get("images") or [])):
            motifs.append("la texture de couleur de base %d n'a pas d'image : le visualiseur n'a pas de carte" % indice)
            rejete = True
            texture = None
    continu = flux.get("defilement") == "continu"
    vitesse_uv = _nombre(flux.get("vitesse_uv"))
    lu = {"vitesse": vitesse, "direction": None if d is None else _vec(d), "continu": continu,
          "masque_aucun": flux.get("masque") == "aucun", "vitesse_uv": vitesse_uv,
          "texcoord": int(texture.get("texCoord", 0)) if isinstance(texture, dict) else None,
          "texture": int(texture["index"]) if isinstance(texture, dict) and "index" in texture else None}
    if d is None or vitesse is None:
        lu["vitesse_texture"] = None
        return False, motifs, lu
    if continu:
        rythme = vitesse_uv or 0.0                       # Number.isFinite(...) ? vitesse_uv : 0
        if vitesse_uv is None:
            motifs.append("défilement continu sans « vitesse_uv » : le visualiseur fait défiler à 0 UV/s")
        lu["vitesse_texture"] = -d * rythme
    else:
        cycle = min(VISU_CYCLE[1], max(VISU_CYCLE[0], VISU_CYCLE[2] * vitesse))
        lu["cycles_par_seconde"] = _r(cycle)
        lu["vitesse_texture"] = -d * VISU_AMPLITUDE_DEUX_PHASES * cycle
    return not rejete, motifs, lu


def _texels_lineaires(ctx: _Contexte, indice_texture: int) -> tuple[np.ndarray, int, int] | None:
    """Image de la texture en valeurs linéaires (le visualiseur décode le sRGB avant le masque), et ses enveloppes."""
    from monde import glb_lecture

    try:
        image = np.asarray(glb_lecture.image(ctx.gltf, ctx.binaire, indice_texture), dtype=np.float64) / 255.0
    except (KeyError, IndexError, OSError, ValueError, TypeError):
        return None
    lin = np.where(image <= 0.04045, image / 12.92, ((image + 0.055) / 1.055) ** 2.4)
    tex = ctx.gltf["textures"][indice_texture]
    echant = ctx.gltf.get("samplers", [])[tex["sampler"]] if "sampler" in tex else {}
    return lin, int(echant.get("wrapS", 10497)), int(echant.get("wrapT", 10497))


def _lire_texel(image: np.ndarray, uv: np.ndarray, enveloppes: tuple[int, int]) -> np.ndarray:
    h, w = image.shape[:2]
    sortie = []
    for axe, (n, mode) in enumerate(((w, enveloppes[0]), (h, enveloppes[1]))):
        x = uv[:, axe]
        if mode == 33648:
            x = np.abs((x % 2.0 + 2.0) % 2.0 - 1.0)
            x = 1.0 - x
        elif mode == FIXE:
            x = np.clip(x, 0.0, 1.0 - 1e-9)
        else:
            x = x - np.floor(x)
        sortie.append(np.clip((x * n).astype(np.int64), 0, n - 1))
    return image[sortie[1], sortie[0]]


def _ecart_affiche(image: np.ndarray, enveloppes: tuple[int, int], facteur: np.ndarray, uv: np.ndarray,
                   masque: np.ndarray, direction: np.ndarray, continu: bool) -> np.ndarray:
    """Plus grand écart de couleur (ΔE*ab) que le visualiseur affiche en chaque point pendant le défilement.

    Le visualiseur lit la couleur en uv + s·direction. En défilement continu, s parcourt toute la ligne : le motif
    finit par passer en entier sous le point, et on lit la ligne sur une traversée de l'image le long de son axe
    dominant, un décalage par texel. En deux phases, s reste dans ±0,5·amplitude·masque autour de uv, et la couleur
    affichée est mêlée à la couleur de base dans la proportion du masque (`mix(_afBase, _afFlowed, _afMask)`).
    Une image sans motif le long de la direction (unie, ou à bandes parallèles au défilement) n'y change rien.
    """
    h, w = image.shape[:2]
    d = direction / (np.linalg.norm(direction) or 1.0)
    dominant = max(abs(float(d[0])), abs(float(d[1])))
    if continu:
        texels = w if abs(float(d[0])) >= abs(float(d[1])) else h
        k = int(min(DECALAGES_MAX, max(2, texels)))
        decalages = (np.arange(1, k + 1) / k / max(dominant, 1e-12))[None, :]                 # (1, K) en UV
    else:
        k = int(min(DECALAGES_MAX, max(3, math.ceil(VISU_AMPLITUDE_DEUX_PHASES * max(w, h)) + 1)))
        decalages = np.linspace(-0.5, 0.5, k)[None, :] * VISU_AMPLITUDE_DEUX_PHASES * masque[:, None]   # (P, K)
    rgb = facteur[None, :3]
    base = _lire_texel(image, uv, enveloppes)[:, :3] * rgb
    lab_base = _lab(base)
    ecart = np.zeros(len(uv))
    bloc = max(1, LECTURES_PAR_BLOC // k)
    for a in range(0, len(uv), bloc):
        b = min(len(uv), a + bloc)
        dec = decalages if decalages.shape[0] == 1 else decalages[a:b]
        lus = uv[a:b, None, :] + dec[..., None] * d[None, None, :]
        couleur = _lire_texel(image, lus.reshape(-1, 2), enveloppes)[:, :3].reshape(b - a, -1, 3) * rgb
        if not continu:
            m = masque[a:b, None, None]
            couleur = (1.0 - m) * base[a:b, None, :] + m * couleur
        ecart[a:b] = np.linalg.norm(_lab(couleur) - lab_base[a:b, None, :], axis=-1).max(axis=1)
    return ecart


def _ecoulement(ctx: _Contexte, i_mat: int) -> dict[str, Any]:
    materiau = ctx.gltf["materials"][i_mat]
    flux = materiau["extras"]["aurora_flow"]
    sortie: dict[str, Any] = {"materiau": i_mat, "declaration": {k: flux.get(k) for k in sorted(flux)}}
    lisible, motifs, lu = _lecture_visualiseur(flux, materiau, ctx.gltf)
    vt = lu.pop("vitesse_texture")
    sortie["visualiseur"] = {"lisible": lisible, "motifs": motifs, **lu,
                             "vitesse_texture_uv_s": None if vt is None else _vec(vt, 6)}
    ks = [k for k, p in enumerate(ctx.prims) if p["materiau"] == i_mat]
    if not ks:
        sortie.update({"mesurable": False, "motif": "aucune surface affichée n'emploie ce matériau"})
        return sortie
    sortie["primitives"] = len(ks)
    sortie["anime_par_un_clip"] = any(ctx.anime(ctx.prims[k]["noeud"]) for k in ks)
    cle_uv = "TEXCOORD_%d" % (lu["texcoord"] or 0)
    # triangles monde, coordonnées de texture, îlots (composantes des faces par les indices de chaque primitive)
    tri, uvt, ilot_face, sommets_ilot, uv_ilot, lab_ilot, f_glob = [], [], [], [], [], [], []
    sans_uv, base, decalage = 0.0, 0, 0
    for k in ks:
        v, f = ctx.geometrie(k)
        if not len(f):
            continue
        t = v[f]
        if cle_uv not in ctx.prims[k]["attributs"]:
            sans_uv += float(0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum())
            continue
        uv = outils_rig._accesseur(ctx.gltf, ctx.binaire, ctx.prims[k]["attributs"][cle_uv])
        aretes, _, _ = outils_rig._aretes_et_incidence(f, len(v))
        comp = outils_rig._composantes(len(v), aretes)
        tri.append(t)
        uvt.append(uv[f])
        ilot_face.append(comp[f[:, 0]] + base)
        utilises = np.unique(f)
        sommets_ilot.append(v[utilises])
        uv_ilot.append(uv[utilises])
        lab_ilot.append(comp[utilises] + base)
        f_glob.append(decalage + np.searchsorted(utilises, f))
        decalage += len(utilises)
        base += int(comp.max()) + 1
    if sans_uv:
        motifs.append("surfaces sans %s : rien n'y défile" % cle_uv)
    if not tri:
        sortie.update({"mesurable": False, "motif": "aucune surface de ce matériau ne porte %s" % cle_uv})
        return sortie
    t, uv, ilot = np.concatenate(tri), np.concatenate(uvt), np.concatenate(ilot_face)
    e1, e2 = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    normale = np.cross(e1, e2)
    aire = 0.5 * np.linalg.norm(normale, axis=1)
    a_tot = float(aire.sum()) + sans_uv
    d1, d2 = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    det = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
    echelle_uv = np.maximum(np.einsum("ij,ij->i", d1, d1), np.einsum("ij,ij->i", d2, d2))
    degeneree = ~(np.abs(det) > 1e-9 * echelle_uv) | (aire <= 0)
    m = np.zeros(2) if vt is None else np.asarray(vt, dtype=np.float64)
    # δP = J·δuv avec J = [e₁ e₂]·[δuv₁ δuv₂]⁻¹ : la vitesse du motif sur la surface est J·m
    a_ = np.where(degeneree, 1.0, det)
    c1 = (d2[:, 1] * m[0] - d2[:, 0] * m[1]) / a_
    c2 = (-d1[:, 1] * m[0] + d1[:, 0] * m[1]) / a_
    w = c1[:, None] * e1 + c2[:, None] * e2
    w[degeneree] = 0.0
    # image de la texture de couleur (valeurs linéaires), lue une fois : masque des deux phases et contraste
    texels = _texels_lineaires(ctx, lu["texture"]) if lu["texture"] is not None else None
    if lu["texture"] is not None and texels is None:
        motifs.append("image de la texture de couleur illisible : ni masque de saturation ni motif mesurés")
    # masque de saturation (deux phases), lu au texel du centre de chaque face
    masque = np.ones(len(t))
    if not lu["continu"] and not lu["masque_aucun"] and texels is not None:
        image, ws, wt = texels
        c = _lire_texel(image, uv.mean(axis=1), (ws, wt))[:, :3]
        mx, mn = c.max(axis=1), c.min(axis=1)
        sat = np.where(mx > 0.001, (mx - mn) / np.maximum(mx, 1e-12), 0.0)
        masque = _lisse(VISU_SATURATION[0], VISU_SATURATION[1], sat)
    vitesse = np.linalg.norm(w, axis=1) * masque
    geometrique = (~degeneree) & (masque > 0)
    # 1) le motif avance-t-il assez vite pour qu'on le voie bouger (seuil de détection du mouvement, au cadrage du
    #    visualiseur) ; 2) change-t-il la couleur affichée (un motif le long du défilement)
    vitesse_min = VITESSE_PERCEPTIBLE_RELATIVE * ctx.taille
    rapide = geometrique & (vitesse > 0) & (vitesse >= vitesse_min)
    part_vue = np.zeros(len(t))                         # part de l'aire de chaque face où la couleur change
    contraste: dict[str, Any] = {"ecart_perceptible_delta_e": ECART_COULEUR_PERCEPTIBLE}
    if texels is None:
        contraste.update({"mesurable": False, "motif": "image de la texture illisible : aucun motif lu, rien n'est "
                                                       "compté comme défilant"})
    elif rapide.any() and lu["direction"] is not None:
        image, ws, wt = texels
        nombre = mouvement._repartir(np.where(rapide, aire, 0.0), POINTS_ECOULEMENT)
        face_p, bary = mouvement._barycentres_sur_faces(nombre)
        uv_p = np.einsum("pk,pkj->pj", bary, uv[face_p])
        pbr = materiau.get("pbrMetallicRoughness") or {}
        facteur = np.asarray(pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0]), dtype=np.float64)
        ecart = _ecart_affiche(image, (ws, wt), facteur, uv_p, masque[face_p], np.asarray(lu["direction"]),
                               lu["continu"])
        change = ecart >= ECART_COULEUR_PERCEPTIBLE
        compte = np.bincount(face_p, minlength=len(t)).astype(np.float64)
        vus = np.bincount(face_p[change], minlength=len(t)).astype(np.float64)
        # une face trop petite pour recevoir un point garde la décision de ses voisines : la part moyenne
        moyenne = float(change.mean()) if len(change) else 0.0
        part_vue = np.where(compte > 0, vus / np.maximum(compte, 1.0), moyenne) * rapide
        a_rapide = float(aire[rapide].sum())
        contraste.update({"mesurable": True, "points": int(len(uv_p)),
                          "ecart_delta_e_p50": _r_sig(float(np.median(ecart))) if len(ecart) else None,
                          "part_des_surfaces_rapides_dont_la_couleur_change": _r(
                              float((aire * part_vue).sum()) / a_rapide) if a_rapide > 0 else None})
    else:
        contraste.update({"mesurable": True, "motif": "aucune surface ne défile assez vite pour être vue"})
    visible = rapide & (part_vue > 0)
    a_vis = float((aire * part_vue).sum())
    a_geo = float(aire[geometrique].sum())
    sortie.update({"mesurable": True, "aire": _r_sig(a_tot),
                   "part_illisible": _r((sans_uv + float(aire[degeneree].sum())) / a_tot) if a_tot > 0 else None,
                   "vitesse_perceptible_min_m_s": _r_sig(vitesse_min),
                   "part_trop_lente": _r(float(aire[geometrique & ~rapide].sum()) / a_tot) if a_tot > 0 else None,
                   "contraste_le_long_du_defilement": contraste,
                   "part_qui_defile": _r(a_vis / a_tot) if a_tot > 0 else None})
    if a_geo > 0:
        p50, p95 = mouvement._centiles(vitesse[geometrique], aire[geometrique], (50.0, 95.0))
        sortie["vitesse_m_s"] = {"p50": _r_sig(p50), "p95": _r_sig(p95),
                                 "max": _r_sig(float(vitesse[geometrique].max()))}
    else:
        sortie["vitesse_m_s"] = {"p50": 0.0, "p95": 0.0, "max": 0.0}
    if a_vis <= 0:
        sortie.update({"fige": True, "direction": {"mesurable": False, "motif": "rien ne se voit défiler : pas de "
                                                                                 "direction"}})
        return sortie
    sortie["fige"] = False
    if lu["continu"]:
        ws_ = wt_ = None
        if lu["texture"] is not None:
            tex = ctx.gltf["textures"][lu["texture"]]
            echant = ctx.gltf.get("samplers", [])[tex["sampler"]] if "sampler" in tex else {}
            ws_, wt_ = int(echant.get("wrapS", 10497)), int(echant.get("wrapT", 10497))
        bloque = [nom for nom, mode, comp in (("S", ws_, m[0]), ("T", wt_, m[1])) if comp and mode == FIXE]
        sortie["defilement_hors_image"] = bool(bloque)
        if bloque:
            motifs.append("défilement continu sur un échantillonneur CLAMP_TO_EDGE (%s) : le bord de l'image s'étire"
                          % "/".join(bloque))
    # sens : sur une paroi raide, une eau libre descend
    n_unit = normale / np.maximum(np.linalg.norm(normale, axis=1, keepdims=True), 1e-300)
    g = np.array([0.0, -1.0, 0.0])
    g_t = g - (n_unit @ g)[:, None] * n_unit
    raide = np.linalg.norm(g_t, axis=1) >= math.sin(PENTE_LIBRE_MAX)
    descend = np.einsum("ij,ij->i", w, g_t) > 0
    a_raide = float(aire[visible & raide].sum())
    sortie["direction"] = {"mesurable": True, "part_en_paroi_raide": _r(a_raide / a_vis),
                           "part_descendante_des_parois_raides": _r(float(aire[visible & raide & descend].sum())
                                                                    / a_raide) if a_raide > 0 else None}
    sortie["ilots"] = _ilots(ctx, set(ks), ilot, visible, aire, raide, descend, np.concatenate(sommets_ilot),
                             np.concatenate(uv_ilot), np.concatenate(lab_ilot), np.concatenate(f_glob), m,
                             w, t.mean(axis=1))
    return sortie


def _depart_contre_l_ecoulement(arbre_naiss: Any, vitesses: np.ndarray, amont: np.ndarray, tolerance: float,
                                faces: np.ndarray, w: np.ndarray | None, centres: np.ndarray | None
                                ) -> dict[str, Any]:
    """Naissances à l'amont d'un îlot : combien, et quelle part part CONTRE le sens local de l'écoulement.

    Le sens local est la vitesse du motif sur la face visible de l'îlot la plus proche de la naissance ; une
    naissance part contre lui si le cosinus entre sa vitesse initiale et cette vitesse est négatif."""
    from scipy.spatial import cKDTree

    proches = sorted({int(i) for vv in arbre_naiss.query_ball_point(amont, tolerance) for i in vv})
    sortie: dict[str, Any] = {"nombre": len(proches), "mesurees": 0, "part_contre_l_ecoulement": None,
                              "cosinus_median": None}
    if not proches or w is None or centres is None or not len(faces) or len(vitesses) != arbre_naiss.n:
        return sortie
    v0 = vitesses[proches]
    points = arbre_naiss.data[proches]
    _, k = cKDTree(centres[faces]).query(points, k=1)
    local = w[faces][k]
    nv, nl = np.linalg.norm(v0, axis=1), np.linalg.norm(local, axis=1)
    ok = np.isfinite(nv) & (nv > 0) & (nl > 0)
    if not ok.any():
        return sortie
    cos = np.einsum("ij,ij->i", v0[ok], local[ok]) / (nv[ok] * nl[ok])
    sortie.update({"mesurees": int(ok.sum()), "part_contre_l_ecoulement": _r(float(np.mean(cos < 0.0))),
                   "cosinus_median": _r(float(np.median(cos)))})
    return sortie


def _ilots(ctx: _Contexte, ks: set[int], ilot_face: np.ndarray, visible: np.ndarray, aire: np.ndarray,
           raide: np.ndarray, descend: np.ndarray, v: np.ndarray, uv: np.ndarray, lab: np.ndarray,
           f_glob: np.ndarray, m: np.ndarray, w: np.ndarray | None = None,
           centres_faces: np.ndarray | None = None) -> dict[str, Any]:
    """Chaque îlot de texture qui défile, jugé par la continuité : un liquide qui coule vient de quelque part.

    - fermé : la surface soudée de l'îlot n'a pas de bord (une goutte) ; le défilement n'y a pas de sens ;
    - à contre-courant : des particules naissent à son amont et pas à son aval (un jet se brise en gouttes, et
      éclabousse, en aval ; un écoulement qui en vient remonte vers sa source) ;
    - alimenté : son amont touche une surface qui n'est pas de la matière (une buse, un bec, une lèvre de pierre) ;
    - continu : son amont touche une autre surface qui coule (un îlot voisin d'une même nappe) ; sur une paroi
      raide, il doit alors descendre ;
    - amont libre : son amont ne touche rien, le liquide sortirait de nulle part.
    """
    from scipy.spatial import cKDTree

    m_unit = m / (np.linalg.norm(m) or 1.0)
    phi = uv @ m_unit                                   # abscisse le long du défilement : le motif va vers +phi
    mn, mx = v.min(axis=0), v.max(axis=0)
    exclure = {k for k in range(len(ctx.prims)) if k in ks or ctx.materiere(k) == "volume"}
    autres = ctx.points_autres(mn, mx, exclure)
    arbre_solide = cKDTree(autres) if len(autres) else None
    arbre_flux = cKDTree(v)
    naissances = np.concatenate(ctx.naissances) if ctx.naissances else np.zeros((0, 3))
    vitesses_n = np.concatenate(ctx.vitesses_naissance) if ctx.vitesses_naissance else np.zeros((0, 3))
    arbre_naiss = cKDTree(naissances) if len(naissances) else None
    # soudure de toutes les surfaces qui coulent : un îlot dont la composante soudée est sans bord est fermé
    tolerance_soudure = mouvement.SOUDURE_RELATIVE * float(np.linalg.norm(mx - mn))
    _, inverse = _souder(v, tolerance_soudure)
    nombre_soudes = int(inverse.max()) + 1
    fs_tout = inverse[f_glob]
    fs_tout = fs_tout[(fs_tout[:, 0] != fs_tout[:, 1]) & (fs_tout[:, 1] != fs_tout[:, 2])
                      & (fs_tout[:, 0] != fs_tout[:, 2])]
    aretes_s, compte_s, _ = outils_rig._aretes_et_incidence(fs_tout, nombre_soudes)
    composante = outils_rig._composantes(nombre_soudes, aretes_s)
    ouverte = np.zeros(int(composante.max()) + 1, dtype=bool)
    ouverte[composante[aretes_s[compte_s != 2, 0]]] = True
    classes = {"ferme": 0.0, "a_contre_courant": 0.0, "alimente": 0.0, "continu_descend": 0.0, "plat": 0.0,
               "continu_remonte": 0.0, "amont_libre": 0.0}
    coherentes = {"ferme", "alimente", "continu_descend", "plat"}
    detail, pire = [], None
    faces_ilot = {i: np.flatnonzero((ilot_face == i) & visible) for i in np.unique(ilot_face[visible])}
    for i, faces in faces_ilot.items():
        a = float(aire[faces].sum())
        a_raide = float(aire[faces][raide[faces]].sum())
        part_desc = float(aire[faces][raide[faces] & descend[faces]].sum()) / a_raide if a_raide > 0 else None
        sel = np.flatnonzero(lab == i)
        p_i, f_i = v[sel], phi[sel]
        diametre = float(np.linalg.norm(np.ptp(p_i, axis=0)))
        etendue = float(f_i.max() - f_i.min())
        bout_amont = f_i <= f_i.min() + BOUT_RELATIF * etendue
        bout_aval = f_i >= f_i.max() - BOUT_RELATIF * etendue
        amont, aval = p_i[bout_amont], p_i[bout_aval]
        c_amont, c_aval = amont.mean(axis=0), aval.mean(axis=0)

        def rayon(x: np.ndarray, c: np.ndarray) -> float:
            return float(np.sqrt(((x - c) ** 2).sum(axis=1).mean())) if len(x) > 1 else 0.0

        tolerance = max(rayon(amont, c_amont), CONTACT_RELATIF * diametre)
        d_solide = float(arbre_solide.query(amont, k=1)[0].min()) if arbre_solide is not None else None
        # une autre surface qui coule : un sommet d'un autre îlot à portée de l'amont
        voisins = arbre_flux.query_ball_point(amont, tolerance)
        continu = any(np.any(lab[np.asarray(vv, dtype=np.int64)] != i) for vv in voisins if len(vv))
        alimente = d_solide is not None and d_solide <= tolerance
        # bord de la composante soudée
        ids = np.unique(inverse[sel])
        ferme = not bool(ouverte[composante[ids]].any())
        contre = False
        if arbre_naiss is not None:
            tol_n = max(tolerance, max(rayon(aval, c_aval), CONTACT_RELATIF * diametre), ctx.rayon_particule)
            pres_amont = arbre_naiss.query(amont, k=1)[0].min() <= tol_n
            pres_aval = arbre_naiss.query(aval, k=1)[0].min() <= tol_n
            contre = bool(pres_amont and not pres_aval)
            depart = _depart_contre_l_ecoulement(arbre_naiss, vitesses_n, amont, tol_n, faces, w, centres_faces)
        if ferme:
            classe = "ferme"
        elif contre:
            classe = "a_contre_courant"
        elif alimente:
            classe = "alimente"
        elif continu:
            classe = "plat" if a_raide < 0.5 * a else ("continu_descend" if (part_desc or 0) >= 0.5
                                                       else "continu_remonte")
        else:
            classe = "amont_libre"
        classes[classe] += a
        ligne = {"aire": _r_sig(a), "classe": classe, "sommets": int(len(ids)), "part_raide": _r(a_raide / a)
                 if a > 0 else None, "part_descendante": _r(part_desc), "amont": _vec(c_amont), "aval": _vec(c_aval),
                 "denivele_amont_aval": _r_sig(float(c_amont[1] - c_aval[1])),
                 "distance_amont_solide": _r_sig(d_solide), "tolerance_contact": _r_sig(tolerance)}
        if arbre_naiss is not None:
            ligne["naissances_a_l_amont"] = depart
        detail.append(ligne)
        if classe not in coherentes and (pire is None or a > pire["aire"]):
            pire = ligne
    total = sum(classes.values())
    detail.sort(key=lambda l: -(l["aire"] or 0.0))
    return {"nombre": len(detail), "part_aire": {k: _r(x / total) if total > 0 else None for k, x in classes.items()},
            "part_coherente": _r(sum(classes[k] for k in coherentes) / total) if total > 0 else None,
            "plus_grand_incoherent": pire, "plus_grands": detail[:8]}


# ---------------------------------------------------------------------------------------------- 2. volume

def _lecture_volume(meta: dict) -> list[str]:
    """Les conditions de `readVolumeMeta` (matterVolume.ts) : sans elles le visualiseur ne rend pas le gaz."""
    motifs = []

    def triple(x: Any) -> bool:
        return isinstance(x, list) and len(x) == 3 and all(_nombre(c) is not None for c in x)

    if meta.get("schema") != SCHEMA_VOLUME:
        motifs.append("schéma %r (attendu %s)" % (meta.get("schema"), SCHEMA_VOLUME))
    boite = meta.get("boite")
    if not triple(meta.get("dims")) or not isinstance(boite, dict) or not triple(boite.get("min")) \
            or not triple(boite.get("max")):
        motifs.append("« dims » ou « boite » mal formés")
    if not isinstance(meta.get("optique"), dict):
        motifs.append("« optique » absente")
    dec = meta.get("decalages")
    images = _nombre(meta.get("images"))
    if not isinstance(dec, list) or images is None or len(dec) != int(images) + 1:
        motifs.append("« decalages » ne compte pas images + 1 bornes")
    if isinstance(meta.get("bufferView"), bool) or not isinstance(meta.get("bufferView"), int):
        motifs.append("« bufferView » n'est pas un entier")
    return motifs


def _volume(ctx: _Contexte, noeud: int) -> dict[str, Any]:
    meta = ctx.noeuds[noeud]["extras"]["aurora_volume"]
    sortie: dict[str, Any] = {"noeud": noeud, "milieu": meta.get("milieu"), "nature": meta.get("nature")}
    motifs = _lecture_volume(meta)
    sortie["visualiseur"] = {"lisible": not motifs, "motifs": motifs}
    if motifs:
        sortie.update({"mesurable": False, "motif": "le visualiseur ne lit pas ce volume : " + " ; ".join(motifs)})
        return sortie
    nx, ny, nz = (int(x) for x in meta["dims"])
    canaux = list(meta.get("canaux") or ["densite"])
    c = len(canaux)
    mn = np.asarray(meta["boite"]["min"], dtype=np.float64)
    mx = np.asarray(meta["boite"]["max"], dtype=np.float64)
    fps = _nombre(meta.get("fps"))
    if nx <= 0 or ny <= 0 or nz <= 0 or np.any(mx <= mn) or not fps or fps <= 0:
        sortie.update({"mesurable": False, "motif": "boîte, grille ou cadence dégénérée"})
        return sortie
    try:
        vue = ctx.gltf["bufferViews"][meta["bufferView"]]
        base = int(vue.get("byteOffset", 0))
        dec = [int(x) for x in meta["decalages"]]
        if any(b < a for a, b in zip(dec[:-1], dec[1:])) or dec[-1] > int(vue["byteLength"]):
            raise ValueError("bornes des images hors de la vue binaire")
    except (KeyError, IndexError, TypeError, ValueError) as erreur:
        sortie.update({"mesurable": False, "motif": "images introuvables : %s" % erreur})
        return sortie
    if not np.allclose(ctx.repos[noeud], np.eye(4)):
        ctx.limites.append("volume du nœud %d : boîte lue telle quelle dans le repère du monde, la transformation du "
                           "nœud n'y est pas appliquée (comme matterVolume.ts)" % noeud)
    pas = (mx - mn) / np.array([nx, ny, nz])
    xs = mn[0] + (np.arange(nx) + 0.5) * pas[0]
    ys = mn[1] + (np.arange(ny) + 0.5) * pas[1]
    zs = mn[2] + (np.arange(nz) + 0.5) * pas[2]
    Z, Y, X = np.meshgrid(zs, ys, xs, indexing="ij")              # images rangées (nz, ny, nx)
    taille = float(np.linalg.norm(mx - mn))
    i_chaleur = canaux.index("chaleur") if "chaleur" in canaux else None
    masses, centres, ecarts, changements, sommes2, depuis_le_debut = [], [], [], [], [], []
    transports, transports_depuis_le_debut = [], []
    moyen = np.zeros((nz, ny, nx))
    chaleur_moy = np.zeros((nz, ny, nx)) if i_chaleur is not None else None
    precedent = premier = None
    octets_prec = octets_premier = None
    for a, b in zip(dec[:-1], dec[1:]):
        brut = zlib.decompress(bytes(ctx.binaire[base + a:base + b]))
        if len(brut) != nx * ny * nz * c:
            raise ValueError("image de %d octets pour une grille de %d × %d canaux" % (len(brut), nx * ny * nz, c))
        octets = np.frombuffer(brut, np.uint8).reshape(nz, ny, nx, c)
        q = octets.astype(np.float64) / 255.0
        octets = octets[..., 0].astype(np.int64)
        rho = q[..., 0] ** 2
        moyen += rho
        if chaleur_moy is not None:
            chaleur_moy += q[..., i_chaleur] ** 2
        mm = float(rho.sum())
        masses.append(mm)
        sommes2.append(float((rho * rho).sum()))
        if mm > 0:
            cg = np.array([(rho * X).sum(), (rho * Y).sum(), (rho * Z).sum()]) / mm
            d2 = (X - cg[0]) ** 2 + (Y - cg[1]) ** 2 + (Z - cg[2]) ** 2
            centres.append(cg)
            ecarts.append(float(np.sqrt((rho * d2).sum() / mm)))
        else:
            centres.append(None)
            ecarts.append(None)
        if precedent is not None:
            changements.append(float(np.abs(rho - precedent).sum()))
            depuis_le_debut.append(float(np.abs(rho - premier).sum()))
            transports.append(_transport_hors_quantification(octets_prec, octets))
            transports_depuis_le_debut.append(_transport_hors_quantification(octets_premier, octets))
        else:
            premier = rho
            octets_premier = octets
        precedent = rho
        octets_prec = octets
    n = len(masses)
    sortie["images"] = n
    sortie["duree_s"] = _r(n / fps)
    pic = max(masses) if masses else 0.0
    if pic <= 0:
        sortie.update({"mesurable": True, "vide": True, "fige": True, "motif": "toutes les images sont vides"})
        return sortie
    moyen /= n
    masse_moy = float(np.mean(masses))
    rel = np.asarray(changements) / max(masse_moy, 1e-300)
    sortie["mesurable"] = True
    sortie["vide"] = False
    # Résolution de la grille : un changement total plus petit que la masse d'une cellule moyenne occupée (celles du
    # champ moyen dont la densité est non nulle) ne déplace même pas une cellule de gaz. Entre deux images, ou
    # depuis la première (une dérive lente qui s'accumule). Résolution du codage : seule compte la part du
    # changement qu'aucune requantification du même champ ne peut produire (`_transport_hors_quantification`) ; un
    # bruit d'un niveau d'octet sur toutes les cellules n'en a aucune, un transport, même lent, l'accumule depuis la
    # première image (réparation D3 du 28/11/2026, second tour).
    occupees = int(np.count_nonzero(moyen > 0))
    seuil = 1.0 / max(occupees, 1)
    derive = np.asarray(depuis_le_debut) / max(masse_moy, 1e-300)
    transport = np.asarray(transports) / max(masse_moy, 1e-300)
    transport_derive = np.asarray(transports_depuis_le_debut) / max(masse_moy, 1e-300)
    evolue = bool(n >= 2 and (float(transport.max()) >= seuil or float(transport_derive.max()) >= seuil))
    sortie["fige"] = not evolue
    mediane = float(np.median(rel)) if len(rel) else 0.0
    reference = _pas_de_reference(rel)        # une image codée identique est le seul changement nul
    sortie["evolution"] = {"changement_median_par_image": _r_sig(mediane),
                           "changement_max_par_image": _r_sig(float(rel.max())) if len(rel) else None,
                           "derive_max_depuis_la_premiere_image": _r_sig(float(derive.max())) if len(derive) else None,
                           "transport_hors_quantification_max_par_image": _r_sig(float(transport.max()))
                           if len(transport) else None,
                           "transport_hors_quantification_max_depuis_la_premiere_image": _r_sig(
                               float(transport_derive.max())) if len(transport_derive) else None,
                           "changement_perceptible_min": _r_sig(seuil), "cellules_occupees": occupees,
                           "saut": _r_sig(float(rel.max()) / reference) if evolue and reference > 0 else None,
                           "image_du_saut": int(np.argmax(rel)) + 1 if len(rel) else None}
    if evolue and reference > 0 and premier is not None:
        raccord = float(np.abs(premier - precedent).sum()) / max(masse_moy, 1e-300)
        sortie["evolution"]["raccord_de_boucle"] = _r_sig(raccord / reference)
    sortie["regime"] = "bouffee" if masses[0] < REGIME_BOUFFEE * pic else "continu"
    # source : centre de la part la plus dense du champ moyen
    plat = moyen.reshape(-1)
    ordre = np.argsort(-plat)
    cumul = np.cumsum(plat[ordre])
    k = int(np.searchsorted(cumul, SOURCE_PART * cumul[-1])) + 1
    choix = ordre[:k]
    P = np.stack([X.reshape(-1), Y.reshape(-1), Z.reshape(-1)], 1)
    source = (plat[choix, None] * P[choix]).sum(axis=0) / plat[choix].sum()
    centre_moy = (plat[:, None] * P).sum(axis=0) / plat.sum()
    deplacement = centre_moy - source
    portee = float(np.linalg.norm(deplacement))
    u = deplacement / portee if portee > 0 else np.array([0.0, 1.0, 0.0])
    declaree = meta.get("direction")
    cos_decl = None
    if isinstance(declaree, list) and len(declaree) == 3 and portee > 0:
        dd = np.asarray(declaree, dtype=np.float64)
        if np.linalg.norm(dd) > 0:
            cos_decl = float(dd @ u / np.linalg.norm(dd))
    sortie["source"] = {"origine": _vec(source), "direction_mesuree": _vec(u), "cosinus_avec_la_direction_declaree":
                        _r(cos_decl), "portee_du_centre_relative": _r_sig(portee / taille)}
    exclure = {kk for kk, p in enumerate(ctx.prims) if p["noeud"] == noeud or ctx.materiere(kk) == "volume"}
    autres = ctx.points_autres(mn, mx, exclure)
    if len(autres):
        from scipy.spatial import cKDTree
        dist = float(cKDTree(autres).query(source[None], k=1)[0][0])
        sortie["source"]["distance_a_la_surface_emettrice_relative"] = _r_sig(dist / taille)
    else:
        sortie["source"]["distance_a_la_surface_emettrice_relative"] = None
    # montée : centre de la masse (et de la chaleur) au-dessus de la source
    sortie["montee"] = {"centre_de_masse_au_dessus_de_la_source_relatif": _r_sig(float(deplacement[1]) / taille)}
    if chaleur_moy is not None and float(chaleur_moy.sum()) > 0:
        hc = chaleur_moy.reshape(-1)
        centre_c = (hc[:, None] * P).sum(axis=0) / hc.sum()
        sortie["montee"]["centre_de_chaleur_au_dessus_de_la_source_relatif"] = _r_sig(
            float(centre_c[1] - source[1]) / taille)
        sortie["chaude"] = True
    else:
        sortie["chaude"] = False
    # dispersion : largeur du panache contre la distance à la source (champ moyen) ; étalement d'une bouffée
    s = (P - source) @ u
    r = np.linalg.norm((P - source) - s[:, None] * u, axis=1)
    devant = s > 0
    disp: dict[str, Any] = {}
    if devant.any() and float(plat[devant].sum()) > 0:
        bornes = np.linspace(0.0, float(np.quantile(s[devant], 0.98)), TRANCHES_PANACHE + 1)
        abscisses, largeurs, poids = [], [], []
        for a, b in zip(bornes[:-1], bornes[1:]):
            dans = devant & (s >= a) & (s < b)
            mt = float(plat[dans].sum())
            if mt >= 0.01 * float(plat[devant].sum()):
                abscisses.append(0.5 * (a + b))
                largeurs.append(math.sqrt(float((plat[dans] * r[dans] ** 2).sum()) / mt))
                poids.append(mt)
        if len(abscisses) >= 3:
            A = np.column_stack([np.ones(len(abscisses)), abscisses])
            W = np.sqrt(np.asarray(poids))
            coef = np.linalg.lstsq(A * W[:, None], np.asarray(largeurs) * W, rcond=None)[0]
            disp["elargissement_par_unite_de_distance"] = _r_sig(float(coef[1]))
            disp["largeur_pres_de_la_source_relative"] = _r_sig(largeurs[0] / taille)
            disp["largeur_au_loin_relative"] = _r_sig(largeurs[-1] / taille)
        else:
            disp["elargissement_par_unite_de_distance"] = None
            disp["motif"] = "panache trop court (moins de trois tranches massives) pour mesurer un élargissement"
    presents = [i for i, mm in enumerate(masses) if mm >= MASSE_ANALYSE * pic and ecarts[i]]
    if len(presents) >= 2:
        e0, e1 = ecarts[presents[0]], ecarts[presents[-1]]
        disp["etalement_entre_premiere_et_derniere_image_presente"] = _r_sig(e1 / e0) if e0 else None
        dilution = [masses[i] ** 2 / max(sommes2[i], 1e-300) for i in presents]
        disp["volume_effectif_dernier_sur_premier"] = _r_sig(dilution[-1] / dilution[0]) if dilution[0] else None
    sortie["dispersion"] = disp
    # ce qu'un visualiseur glTF standard (f3d) en montre : les voiles du nœud et leur piste de poids
    voile = ctx.noeuds[noeud].get("mesh") is not None
    sortie["representation_standard"] = {"voiles": voile, "voiles_animes": voile and noeud in ctx.morph,
                                         "note": "un visualiseur glTF standard ne joue que la dérive des voiles ; "
                                                 "l'évolution de la densité n'est jouée que par matterVolume.ts"}
    return sortie


# ---------------------------------------------------------------------------------------------- 3. liquide animé

def _filtre(gltf: dict, maillages: set[int]) -> dict:
    """Document où seuls ces maillages portent des primitives : la surface posée ne contient qu'eux."""
    copie = dict(gltf)
    copie["meshes"] = [m if i in maillages else {**m, "primitives": []} for i, m in enumerate(gltf.get("meshes", []))]
    return copie


def _clips_qui_touchent(ctx: _Contexte, noeuds: set[int]) -> list[dict[str, Any]]:
    retenus = []
    for clip in ctx.clips:
        vivants = {p["noeud"] for p in clip["pistes"] if not p["constante"]}
        touche = False
        for n in noeuds:
            chaine = {n}
            a = n
            while a in ctx.scene.parent:
                a = ctx.scene.parent[a]
                chaine.add(a)
            peau = ctx.noeuds[n].get("skin")
            if peau is not None:
                for j in ctx.gltf["skins"][int(peau)].get("joints", []):
                    chaine.add(int(j))
                    a = int(j)
                    while a in ctx.scene.parent:
                        a = ctx.scene.parent[a]
                        chaine.add(a)
            if chaine & vivants:
                touche = True
                break
        if touche:
            retenus.append(clip)
    return retenus


def _poser(ctx: _Contexte, surface: Any, scene: Any, clip: dict, instants: np.ndarray):
    """Pose d'une surface de `juge_3d.mouvement` à chaque instant (générateur de sommets soudés)."""
    pistes = clip["pistes"]
    garder = {noeud for noeud, _ in surface.pilotes}
    monde = scene.monde(pistes, instants, garder)
    d = surface._matrices_pilotes(monde, len(instants))
    delta = None
    if surface.cibles:
        delta = np.zeros((len(instants), len(surface.cibles)))
        par_noeud = {p["noeud"]: p for p in pistes if p["chemin"] == "weights"}
        for s, cible in enumerate(surface.cibles):
            p = par_noeud.get(cible["noeud"])
            if p is not None:
                valeurs = mouvement.echantillonner(p["entree"], p["valeurs"], p["interpolation"], instants)
                delta[:, s] = valeurs[:, cible["cible"]] - cible["repos"]
    for i in range(len(instants)):
        yield surface.poser(d[i], None if delta is None else delta[i])[0]


def _instants_du_clip(ctx: _Contexte, clip: dict, plafond: int = mouvement.INSTANTS_MAX) -> np.ndarray:
    debut, fin = mouvement._bornes(clip["pistes"])
    fractions = mouvement._instants(fin - debut, ctx.cadence, ctx.limites, plafond)
    instants = debut + (fin - debut) * fractions
    instants[-1] = fin
    return instants


def _liquide(ctx: _Contexte, noeud: int) -> dict[str, Any]:
    i_m = ctx.noeuds[noeud]["mesh"]
    local: list[str] = []
    pilotage = "peau" if ctx.noeuds[noeud].get("skin") is not None else ("morphing" if noeud in ctx.morph
                                                                         else "noeud")
    materiaux_du_noeud = {p["materiau"] for p in ctx.prims if p["noeud"] == noeud}
    if noeud in ctx.milieux:
        declaration = "aurora_milieu"
    elif materiaux_du_noeud and materiaux_du_noeud <= ctx.translucides:
        declaration = "materiau_translucide_blend"      # seule l'opacité alpha mesurée le dit
    else:
        declaration = "materiau_transparent"
    sortie: dict[str, Any] = {"noeud": noeud, "maillage": i_m,
                              "declaration": declaration,
                              "pilotage": pilotage,
                              # déplacée en bloc par son nœud (un niveau qui monte, un récipient qui bouge), sans
                              # déformation propre : le verdict, qui connaît la demande, dit si c'est la matière attendue
                              "mouvement_rigide": pilotage == "noeud"}
    gltf_f = _filtre(ctx.gltf, {i_m})
    scene = mouvement._Scene(gltf_f, local)
    pistes_poids = {p["noeud"] for c in ctx.clips for p in c["pistes"] if p["chemin"] == "weights"}
    surface = mouvement._Surface(scene, ctx.binaire, local, pistes_poids)
    sortie["taille"] = _r_sig(surface.taille)
    sortie["part_aire_fermee"] = _r(surface.part_fermee)
    clips = _clips_qui_touchent(ctx, {noeud})
    mesures = []
    for clip in clips:
        instants = _instants_du_clip(ctx, clip)
        n = len(instants)
        faces = surface.faces
        v0 = None
        f_fermees = faces[surface.faces_fermees] if surface.faces_fermees.any() else None
        if f_fermees is not None:
            v0 = float(outils_rig._volumes(surface.repos, f_fermees, surface.repos.mean(axis=0)).sum())
        controle = set(np.unique(np.linspace(0, n - 1, min(n, INSTANTS_CONTENANT)).round().astype(int)).tolist())
        mn, mx = surface.repos.min(axis=0), surface.repos.max(axis=0)
        premier = precedent = None
        amplitude2 = np.zeros(len(surface.premier))
        pas, volumes, poses_controle = [], [], {}
        for i, x in enumerate(_poser(ctx, surface, scene, clip, instants)):
            if not np.isfinite(x).all():
                raise ValueError("pose non finie à t = %.4g s" % instants[i])
            mn, mx = np.minimum(mn, x.min(axis=0)), np.maximum(mx, x.max(axis=0))
            if premier is None:
                premier = x
            else:
                np.maximum(amplitude2, np.einsum("ij,ij->i", x - premier, x - premier), out=amplitude2)
                pas.append(float(np.sqrt(np.einsum("ij,ij->i", x - precedent, x - precedent).max())))
            if f_fermees is not None and v0:
                volumes.append(float(outils_rig._volumes(x, f_fermees, x.mean(axis=0)).sum()) / v0 - 1.0)
            if i in controle:
                poses_controle[i] = x
            precedent = x
        amplitude = np.sqrt(amplitude2)
        ligne: dict[str, Any] = {"clip": clip["indice"], "nom": clip["nom"], "instants": n,
                                 "duree_s": _r(float(instants[-1] - instants[0]))}
        taille = surface.taille
        fige = not np.any(amplitude > mouvement.IMMOBILE_RELATIF * taille)
        p50, p95 = mouvement._centiles(amplitude, surface.aire_sommet, (50.0, 95.0))
        ligne["fige"] = bool(fige)
        ligne["deplacement_relatif"] = {"p50": _r_sig((p50 or 0.0) / taille), "p95": _r_sig((p95 or 0.0) / taille),
                                        "max": _r_sig(float(amplitude.max()) / taille)}
        pas_a = np.asarray(pas)
        # un pas plus petit que le quantum d'une coordonnée en simple précision n'est pas un pas (mouvement)
        med = _pas_de_reference(pas_a, mouvement.IMMOBILE_RELATIF * taille) if not fige else 0.0
        ligne["continuite"] = {"saut": _r_sig(float(pas_a.max()) / med) if med > 0 else None,
                               "instant_du_saut_s": _r(float(instants[int(np.argmax(pas_a)) + 1])) if len(pas_a)
                               else None,
                               "raccord_de_boucle": _r_sig(float(np.sqrt(np.einsum(
                                   "ij,ij->i", precedent - premier, precedent - premier).max())) / med)
                               if med > 0 else None}
        if volumes:
            ligne["volume"] = {"mesurable": True, "variation_min": _r_sig(min(volumes)),
                               "variation_max": _r_sig(max(volumes)),
                               "variation_absolue_max": _r_sig(max(abs(min(volumes)), abs(max(volumes))))}
        else:
            ligne["volume"] = {"mesurable": False, "motif": "aucune composante fermée : volume enclos non défini"}
        ligne["contenant"] = _intrusion(ctx, surface, poses_controle, mn, mx)
        if f_fermees is not None:
            ligne["immersion"] = _immersion(ctx, clip, instants, poses_controle, f_fermees, {noeud})
        mesures.append(ligne)
    sortie["clips"] = mesures
    sortie["mesurable"] = bool(mesures)
    if not mesures:
        sortie["motif"] = "aucun clip ne déplace ni ne déforme ce liquide"
    sortie["limites"] = local[:8]
    return sortie


def _intrusion(ctx: _Contexte, surface: Any, poses: dict[int, np.ndarray], mn: np.ndarray, mx: np.ndarray
               ) -> dict[str, Any]:
    """Part de la surface du liquide enfoncée dans les solides immobiles fermés (au repos, et au pire instant)."""
    conteneurs = ctx.conteneurs(mn, mx)
    if not conteneurs:
        return {"mesurable": False, "motif": "aucun solide immobile fermé autour du liquide"}
    tol = CONTACT_RELATIF * surface.taille
    poids = surface.poids_points
    total = float(poids.sum())

    def part(x: np.ndarray) -> float:
        pts = surface.points @ x
        dedans = np.zeros(len(pts), dtype=bool)
        for c in conteneurs:
            proche = np.all((pts >= c["min"] - tol) & (pts <= c["max"] + tol), axis=1)
            if proche.any():
                dedans[proche] |= mouvement._dedans(c["parite"], pts[proche], tol)
        return float(poids[dedans].sum()) / total if total > 0 else 0.0

    repos = part(surface.repos)
    parts = {i: part(x) for i, x in poses.items()}
    pire = max(parts, key=parts.get) if parts else None
    return {"mesurable": True, "solides": len(conteneurs), "part_au_repos": _r(repos),
            "part_max": _r(parts[pire]) if pire is not None else None,
            "gain_sur_le_repos": _r(max(0.0, parts[pire] - repos)) if pire is not None else None}


def _immersion(ctx: _Contexte, clip: dict, instants: np.ndarray, poses: dict[int, np.ndarray],
               faces_liquide: np.ndarray, liquides: set[int]) -> dict[str, Any]:
    """Part de la surface des corps animés (hors matière) qui se trouve dans le liquide fermé, instant par instant."""
    corps = {p["maillage"] for k, p in enumerate(ctx.prims) if p["noeud"] not in liquides
             and ctx.materiere(k) == "solide" and ctx.anime(p["noeud"])}
    if not corps:
        return {"mesurable": False, "motif": "aucun corps animé hors de la matière"}
    local: list[str] = []
    scene = mouvement._Scene(_filtre(ctx.gltf, corps), local)
    pistes_poids = {p["noeud"] for c in ctx.clips for p in c["pistes"] if p["chemin"] == "weights"}
    try:
        surface = mouvement._Surface(scene, ctx.binaire, local, pistes_poids)
    except ERREURS_DE_LECTURE as erreur:
        return {"mesurable": False, "motif": "corps illisibles : %s" % erreur}
    indices = sorted(poses)
    poses_corps = {}
    for i, x in enumerate(_poser(ctx, surface, scene, clip, instants[indices])):
        poses_corps[indices[i]] = surface.points @ x
    poids = surface.poids_points
    total = float(poids.sum())
    parts = []
    for i in indices:
        conteneur = mouvement._preparer_conteneur(poses[i], faces_liquide)
        parts.append(float(poids[mouvement._dedans(conteneur, poses_corps[i])].sum()) / total if total > 0 else 0.0)
    return {"mesurable": True, "instants": len(indices), "part_immergee_min": _r(min(parts)),
            "part_immergee_moyenne": _r(float(np.mean(parts)))}


# ---------------------------------------------------------------------------------------------- 4. particules

def _corps_rigides(ctx: _Contexte, clip: dict) -> list[dict[str, Any]]:
    """Nœuds déplacés par une piste de translation qui portent une surface rigide (eux ou leurs descendants)."""
    from monde import glb_lecture

    deplaces = {p["noeud"] for p in clip["pistes"] if p["chemin"] == "translation" and not p["constante"]}
    animes_clip = {p["noeud"] for p in clip["pistes"] if not p["constante"]}
    corps = []
    for n in sorted(deplaces - ctx.articulations):
        coins = []
        pile = [(n, np.eye(4))]
        rigide = True
        portes: list[int] = []
        while pile:
            i, rel = pile.pop()
            portes.append(i)
            nd = ctx.noeuds[i]
            if nd.get("skin") is not None:
                rigide = False
                break
            if nd.get("mesh") is not None:
                for prim in ctx.gltf["meshes"][nd["mesh"]]["primitives"]:
                    acc_i = (prim.get("attributes") or {}).get("POSITION")
                    if acc_i is None:
                        continue
                    acc = ctx.gltf["accessors"][acc_i]
                    if "min" in acc and "max" in acc:
                        a, b = np.asarray(acc["min"], float), np.asarray(acc["max"], float)
                    else:
                        v = glb_lecture.accesseur(ctx.gltf, ctx.binaire, acc_i)
                        a, b = v.min(axis=0), v.max(axis=0)
                    c8 = np.array([[x, y, z] for x in (a[0], b[0]) for y in (a[1], b[1]) for z in (a[2], b[2])])
                    coins.append(c8 @ rel[:3, :3].T + rel[:3, 3])
            for e in ctx.enfants.get(i, []):
                if e in animes_clip:
                    continue                           # un enfant animé est un corps à part
                pile.append((e, rel @ ctx.scene.locales[e]))
        if not rigide or not coins:
            continue
        c = np.concatenate(coins)
        lo, hi = c.min(axis=0), c.max(axis=0)
        corps.append({"noeud": n, "centre": 0.5 * (lo + hi), "rayon": 0.5 * float(np.linalg.norm(hi - lo)),
                      "portes": portes})
    return corps


def _segments(visible: np.ndarray) -> list[tuple[int, int]]:
    """Plages [a, b] (incluses) d'instants consécutifs visibles."""
    bords = np.diff(np.concatenate([[0], visible.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(bords == 1), np.flatnonzero(bords == -1) - 1))


def _population(ctx: _Contexte, clip: dict) -> dict[str, Any] | None:
    corps = _corps_rigides(ctx, clip)
    if len(corps) < PARTICULES_MIN:
        return None
    debut, fin = mouvement._bornes(clip["pistes"])
    duree = fin - debut
    if duree <= 0:
        return None
    noeuds_corps = {c["noeud"] for c in corps}
    intervalles = np.concatenate([np.diff(p["entree"]) for p in clip["pistes"] if p["noeud"] in noeuds_corps
                                  and len(p["entree"]) > 1] or [np.zeros(0)])
    intervalles = intervalles[intervalles > 0]
    pas = 1.0 / ctx.cadence
    if len(intervalles):
        pas = min(pas, float(np.median(intervalles)) / SOUS_PAS_CLES)
    n = int(min(mouvement.INSTANTS_MAX, max(2, round(duree / pas) + 1)))
    if n == mouvement.INSTANTS_MAX:
        ctx.limites.append("population du clip %d lue sur %d instants (plafond)" % (clip["indice"], n))
    instants = np.linspace(debut, fin, n)
    h = float(instants[1] - instants[0])
    erosion = int(round(float(np.median(intervalles)) / h)) if len(intervalles) else 1
    monde = ctx.scene.monde(clip["pistes"], instants, noeuds_corps)
    aux_cles = _positions_aux_cles(ctx, clip, corps)
    segments, en_vol, renouveles, positions_visibles, rayons_visibles = [], 0, 0, [], []
    positions_vol: list[np.ndarray] = []
    portes_en_vol: list[int] = []
    for c in corps:
        W = monde[c["noeud"]]
        if W.ndim == 2:
            W = np.broadcast_to(W, (n, 4, 4))
        p = W[:, :3, :3] @ c["centre"] + W[:, :3, 3]
        echelle = np.linalg.norm(W[:, :3, :3], axis=1).max(axis=1)
        r = c["rayon"] * echelle
        if not np.isfinite(p).all() or r.max() <= 0:
            continue
        visible = r >= VISIBLE_RELATIF * r.max()
        pas_v = np.linalg.norm(np.diff(p, axis=0), axis=1)[visible[:-1] & visible[1:]]
        if float(pas_v.sum()) < VOL_RELATIF * 2.0 * float(r.max()):
            continue
        en_vol += 1
        portes_en_vol.extend(c["portes"])
        plages = _segments(visible)
        if any(a > 0 or b < n - 1 for a, b in plages):
            renouveles += 1
        positions_visibles.append(p[visible])
        rayons_visibles.append(r[visible])
        # clés qui écrivent ce corps : l'écart qu'un vol libre peut avoir à sa parabole en dépend
        siennes = [q for q in clip["pistes"] if q["noeud"] == c["noeud"] and not q["constante"]]
        cles = np.unique(np.concatenate([np.asarray(q["entree"], dtype=np.float64) for q in siennes])) \
            if siennes else None
        interpolation = "STEP" if any(q["interpolation"] == "STEP" for q in siennes) else "LINEAR"
        note = ("population du clip %d : clés CUBICSPLINE, écart permis à la parabole pris comme en interpolation "
                "linéaire" % clip["indice"])
        if any(q["interpolation"] == "CUBICSPLINE" for q in siennes) and note not in ctx.limites:
            ctx.limites.append(note)
        for a, b in plages:
            segments.append(_vol(c["noeud"], instants, p, r, a, b, h, n, erosion, cles, interpolation,
                                 aux_cles.get(c["noeud"])))
            if "en_vol" in segments[-1]:
                positions_vol.append(segments[-1].pop("en_vol"))
    sortie: dict[str, Any] = {"clip": clip["indice"], "nom": clip["nom"], "corps_rigides_deplaces": len(corps),
                              "corps_en_vol": en_vol}
    if en_vol < PARTICULES_MIN:
        return None
    ctx.noeuds_particules.update(portes_en_vol)        # ces nœuds sont des corps de la population, pas un liquide
    sortie["duree_s"] = _r(duree)
    sortie["instants"] = n
    sortie["part_renouvelee"] = _r(renouveles / en_vol)
    ajustes = [s for s in segments if s.get("acceleration") is not None]
    sortie["vols"] = len(segments)
    sortie["vols_ajustes"] = len(ajustes)
    if ajustes:
        acc = np.array([s["acceleration"] for s in ajustes])
        longueurs = np.array([s["longueur"] for s in ajustes])
        a_med = np.median(acc, axis=0)
        ecarts = np.linalg.norm(acc - GRAVITE, axis=1) / G
        residus = np.array([s["residu_relatif"] for s in ajustes])
        sortie["dynamique"] = {
            "acceleration_mediane_m_s2": _vec(a_med),
            "ecart_a_la_gravite_de_l_acceleration_mediane": _r_sig(float(np.linalg.norm(a_med - GRAVITE)) / G),
            "ecart_a_la_gravite": {"p50": _r_sig(float(np.median(ecarts))),
                                   "p95": _r_sig(float(np.quantile(ecarts, 0.95)))},
            "ecart_a_la_parabole": {"p50": _r_sig(float(np.median(residus))),
                                    "p95": _r_sig(float(np.quantile(residus, 0.95))),
                                    "max": _r_sig(float(residus.max()))},
            "part_des_instants_hors_parabole": _r(float(np.mean([s["part_hors_parabole"] for s in ajustes]))),
            "part_qui_retombe": _r(float(np.mean([s["retombe"] for s in ajustes]))),
            "part_qui_monte": _r(float(np.mean([s["monte"] for s in ajustes]))),
            "longueur_mediane_du_vol_m": _r_sig(float(np.median(longueurs)))}
        # La pesanteur ne se compare qu'à un vol libre : une accélération constante ne change le sens d'une vitesse
        # qu'une fois. Un corps qui va et vient (piston, oscillation) n'est pas en chute libre, quelle que soit la
        # pesanteur ; un jet sans pesanteur ou qui tombe vers le haut l'est, et garde tout son écart.
        balistiques = [s for s in ajustes if s["balistique"]]
        sortie["dynamique"]["part_des_vols_balistiques"] = _r(len(balistiques) / len(ajustes))
        sortie["dynamique"]["part_des_vols_tenus_par_la_parabole"] = _r(float(np.mean([s["parabole_tenue"]
                                                                                       for s in ajustes])))
        sortie["dynamique"]["ecart_a_la_parabole_sur_ecart_permis"] = {
            "p50": _r_sig(float(np.median([s["ecart_a_la_parabole_m"] / max(s["ecart_permis_par_les_cles_m"], 1e-300)
                                           for s in ajustes]))),
            "p95": _r_sig(float(np.quantile([s["ecart_a_la_parabole_m"] / max(s["ecart_permis_par_les_cles_m"],
                                                                              1e-300) for s in ajustes], 0.95)))}
        # les clés : un vol dont les clés ne sont pas sur une parabole n'est pas libre ; un vol écrit en trois clés
        # ou moins n'en dit rien (limite physique, dite au verdict)
        rapports_cles = [s["ecart_des_cles_sur_fleche"] for s in ajustes if s["ecart_des_cles_sur_fleche"] is not None]
        sortie["dynamique"]["ecart_des_cles_a_leur_parabole_sur_fleche"] = {
            "p50": _r_sig(float(np.median(rapports_cles))), "p95": _r_sig(float(np.quantile(rapports_cles, 0.95))),
            "max": _r_sig(float(max(rapports_cles)))} if rapports_cles else None
        sortie["dynamique"]["part_des_vols_indetermines_par_leurs_cles"] = _r(float(np.mean(
            [s["parabole_des_cles"] is None for s in ajustes])))
        sortie["dynamique"]["part_des_vols_balistiques_indetermines_par_leurs_cles"] = _r(float(np.mean(
            [s["parabole_des_cles"] is None for s in balistiques]))) if balistiques else None
        if balistiques:
            a_bal = np.median(np.array([s["acceleration"] for s in balistiques]), axis=0)
            sortie["dynamique"]["ecart_a_la_gravite_des_vols_balistiques"] = _r_sig(
                float(np.linalg.norm(a_bal - GRAVITE)) / G)
        else:
            sortie["dynamique"]["ecart_a_la_gravite_des_vols_balistiques"] = None
    # Une émission fait naître des corps qui volent librement (jet, gouttes, étincelles) ; des pièces qui disparaissent
    # et reparaissent en suivant un mouvement guidé (va-et-vient, oscillation : une mécanique qui clignote) n'émettent
    # rien. La part des vies nées en cours de clip dont la parabole tient le vol le dit ; la synthèse demande la
    # majorité (contre-preuve, observation (c) du 28/11/2026).
    nees = [s for s in ajustes if s["naissance"]]
    sortie["vies_nees_ajustees"] = len(nees)
    sortie["part_des_naissances_en_vol_libre"] = _r(float(np.mean([s["balistique"] for s in nees]))) if nees else None
    sauts = [s for s in segments if s.get("saut") is not None]
    if sauts:
        pire = max(sauts, key=lambda s: s["saut"])
        sortie["continuite"] = {"saut_p95": _r_sig(float(np.quantile([s["saut"] for s in sauts], 0.95))),
                                "saut_max": _r_sig(pire["saut"]), "noeud_du_saut": pire["noeud"],
                                "instant_du_saut_s": _r(pire["instant_du_saut"]),
                                "part_des_vols_qui_sautent_en_apparaissant_ou_disparaissant": _r(float(np.mean(
                                    [s["saut_en_apparaissant_ou_disparaissant"] for s in sauts]))),
                                "part_des_vols_qui_sautent_en_plein_vol": _r(float(np.mean(
                                    [s["saut_en_plein_vol"] for s in sauts])))}
    nes = [s["depart"] for s in segments if s["naissance"]]
    if nes:
        ctx.naissances.append(np.array(nes))
        ctx.vitesses_naissance.append(np.array([s.get("vitesse_initiale", np.full(3, np.nan)) for s in segments
                                                if s["naissance"]], dtype=np.float64).reshape(-1, 3))
        ctx.rayon_particule = max(ctx.rayon_particule, float(np.median(np.concatenate(rayons_visibles))))
    sortie["sources"] = _sources(segments, ajustes, rayons_visibles)
    rayon_median = float(np.median(np.concatenate(rayons_visibles))) if rayons_visibles else 0.0
    sortie["traversee"] = _traversee(ctx, positions_visibles, rayons_visibles, positions_vol, rayon_median)
    sortie["sous_le_sol"] = _sous_le_sol(ctx, positions_visibles, rayons_visibles)
    return sortie


def _positions_aux_cles(ctx: _Contexte, clip: dict, corps: list[dict[str, Any]]
                        ) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """Position jouée du centre de chaque corps aux instants des clés qui l'écrivent : (instants, positions).

    Les repères monde sont lus une fois aux instants de toutes les clés réunies, par blocs de corps dont la mémoire
    reste sous `MEMOIRE_CLES`."""
    cles: dict[int, np.ndarray] = {}
    for c in corps:
        siennes = [q for q in clip["pistes"] if q["noeud"] == c["noeud"] and not q["constante"]]
        if siennes:
            cles[c["noeud"]] = np.unique(np.concatenate([np.asarray(q["entree"], dtype=np.float64) for q in siennes]))
    if not cles:
        return {}
    union = np.unique(np.concatenate(list(cles.values())))
    centres = {c["noeud"]: c["centre"] for c in corps}
    ordre = sorted(cles)
    par_bloc = max(1, MEMOIRE_CLES // (128 * len(union)))
    sortie: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    for debut in range(0, len(ordre), par_bloc):
        bloc = ordre[debut:debut + par_bloc]
        monde = ctx.scene.monde(clip["pistes"], union, set(bloc))
        for noeud in bloc:
            W = monde[noeud]
            if W.ndim == 2:
                W = np.broadcast_to(W, (len(union), 4, 4))
            W = W[np.searchsorted(union, cles[noeud])]
            sortie[noeud] = (cles[noeud], W[:, :3, :3] @ centres[noeud] + W[:, :3, 3])
    return sortie


def _sous_le_sol(ctx: _Contexte, positions: list[np.ndarray], rayons: list[np.ndarray]) -> dict[str, Any]:
    """Une matière émise ne descend pas sous le point le plus bas des solides immobiles de la scène (le sol)."""
    solides = ctx.solides()
    if not solides or not positions:
        return {"mesurable": False, "motif": "aucun solide immobile : pas de sol"}
    sol = float(min(s["min"][1] for s in solides))
    etendue = float(np.linalg.norm(np.max([s["max"] for s in solides], axis=0) - np.min([s["min"] for s in solides],
                                                                                       axis=0)))
    p, r = np.concatenate(positions), np.concatenate(rayons)
    dessous = p[:, 1] + r < sol - CONTACT_RELATIF * etendue
    return {"mesurable": True, "sol_y": _r_sig(sol), "taille_des_solides": _r_sig(etendue),
            "part_des_positions_sous_le_sol": _r(float(dessous.mean())),
            "enfoncement_max_relatif": _r_sig(max(0.0, sol - float((p[:, 1] + r).min())) / etendue)
            if etendue > 0 else None}


def _ajuster_parabole(t: np.ndarray, x: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """x(t) = x₀ + v₀·τ + ½·a·τ², aux moindres carrés, puis une fois de plus sans les instants dont le résidu dépasse
    trois fois le résidu médian (une apparition en glissant ne doit pas tordre le vol qu'elle interrompt)."""
    garde = np.ones(len(t), dtype=bool)
    coef = None
    for _ in range(2):
        if garde.sum() < 5:
            return None
        tau = t - t[0]
        A = np.column_stack([np.ones(len(tau)), tau, 0.5 * tau ** 2])
        coef = np.linalg.lstsq(A[garde], x[garde], rcond=None)[0]
        residu = np.linalg.norm(x - A @ coef, axis=1)
        mediane = float(np.median(residu[garde]))
        nouveau = residu <= max(TRI_RESIDU * mediane, 1e-12 * (1.0 + float(np.abs(x).max())))
        if np.array_equal(nouveau, garde):
            break
        garde = nouveau
    return coef, garde


def _ecart_permis_par_les_cles(coef: np.ndarray, tg: np.ndarray, xg: np.ndarray, cles: np.ndarray | None,
                               interpolation: str, h: float) -> float:
    """Écart quadratique moyen à la parabole qu'un vol vraiment libre peut avoir une fois écrit en clés et joué.

    Un vol libre est une parabole ; le fichier n'en garde que des clés, entre lesquelles le visualiseur interpole.
    Clés posées sur la parabole et interpolation linéaire (ou spline cubique, prise ici comme linéaire) : entre deux
    clés distantes de Δ, la corde s'écarte de la parabole d'au plus |a|·Δ²/8. En paliers (STEP), la position tenue
    s'écarte d'au plus |v|·Δ. La parabole ajustée aux moindres carrés est au moins aussi proche des positions jouées
    que la vraie parabole : son écart quadratique moyen ne dépasse donc pas ce maximum. S'y ajoute l'arrondi des
    coordonnées en simple précision (√3 quanta de 2⁻²³). Au-delà, les positions ne sont celles d'aucun vol libre
    (définition, 28/11/2026 ; contre-preuve V2 : de petites oscillations, sans retournement plus grand que le corps,
    passaient pour des vols libres)."""
    t0, t1 = float(tg[0]), float(tg[-1])
    delta = h
    if cles is not None and len(cles) > 1:
        dans = (cles[1:] > t0) & (cles[:-1] < t1)          # intervalles de clés qui touchent le vol ajusté
        if dans.any():
            delta = float(np.diff(cles)[dans].max())
    acceleration = float(np.linalg.norm(coef[2]))
    if interpolation == "STEP":
        tau = np.array([0.0, t1 - t0])
        vitesse = float(np.linalg.norm(coef[1][None, :] + tau[:, None] * coef[2][None, :], axis=1).max())
        permis = vitesse * delta
    else:
        permis = acceleration * delta * delta / 8.0
    return permis + math.sqrt(3.0) * mouvement.IMMOBILE_RELATIF * float(np.abs(xg).max())


def _parabole_des_cles(tg: np.ndarray, h: float,
                       aux_cles: tuple[np.ndarray, np.ndarray] | None) -> dict[str, Any]:
    """Les clés du vol sont-elles sur une parabole, comme celles d'un vol libre ?

    La borne des cordes (`_ecart_permis_par_les_cles`) dit l'écart que l'interpolation entre deux clés ajoute ; elle
    croît avec le carré de l'intervalle de clés, alors que l'écart d'un mouvement guidé à sa parabole (une
    demi-sinusoïde : 0,02 de la flèche du vol, quel que soit le nombre de clés) n'en dépend pas : des pièces écrites à
    clés espacées passaient pour des vols libres (contre-preuve du second tour, 28/11/2026). Les clés elles-mêmes ne
    portent pas d'interpolation : sous une accélération constante, elles sont sur une parabole (leurs différences
    secondes sont constantes), à l'arrondi de leurs instants et de leurs coordonnées en simple précision près.
    Mesure : écart quadratique moyen des clés du vol (celles qui tombent sur les instants ajustés, apparition et
    disparition exclues) à leur propre parabole des moindres carrés, comparé à `ECART_CLES_RELATIF` fois la flèche
    |a|·T²/8 de cette parabole sur le vol, plus l'arrondi. Pour une accélération qui varie linéairement, ce rapport vaut
    environ 0,025·Δa/|a| (Δa : variation de l'accélération le long du vol). Limite physique : trois clés ne départagent
    rien (le vol est dit indéterminé par ses clés, et seule la borne des cordes le juge) ; des clés qui tombent par
    hasard sur une parabole (quatre clés symétriques d'une demi-sinusoïde) ne la contredisent pas non plus."""
    sortie: dict[str, Any] = {"cles": 0, "determine": False, "tenue": None, "ecart_sur_fleche": None}
    if aux_cles is None:
        return sortie
    tk, xk = aux_cles
    marge = 1e-9 * (1.0 + abs(float(tg[-1])))
    dans = (tk >= tg[0] - marge) & (tk <= tg[-1] + marge)
    tk, xk = tk[dans], xk[dans]
    if len(tk):
        j = np.clip(np.searchsorted(tg, tk), 1, len(tg) - 1)
        j = np.where(np.abs(tg[j - 1] - tk) <= np.abs(tg[j] - tk), j - 1, j)
        # une clé du vol est à moins d'un demi-pas d'un instant ajusté (apparition et disparition exclues) ; le tri
        # des instants hors parabole n'est pas appliqué aux clés : il ôte les coins des cordes, qui sont les clés
        # mêmes qui contredisent une parabole (une demi-sinusoïde à cinq clés n'en gardait que trois)
        dans_le_vol = np.abs(tg[j] - tk) <= 0.5 * h + marge
        tk, xk = tk[dans_le_vol], xk[dans_le_vol]
    sortie["cles"] = int(len(tk))
    if len(tk) < CLES_DETERMINANTES:
        return sortie
    tau = tk - tk[0]
    A = np.column_stack([np.ones(len(tau)), tau, 0.5 * tau ** 2])
    coef = np.linalg.lstsq(A, xk, rcond=None)[0]
    ecart = float(np.sqrt((np.linalg.norm(xk - A @ coef, axis=1) ** 2).mean()))
    duree = float(tau[-1])
    fleche = float(np.linalg.norm(coef[2])) * duree * duree / 8.0
    vitesse = float(max(np.linalg.norm(coef[1]), np.linalg.norm(coef[1] + duree * coef[2])))
    # arrondi en simple précision : √3 quanta par coordonnée, et un quantum de l'instant fois la vitesse
    arrondi = mouvement.IMMOBILE_RELATIF * (math.sqrt(3.0) * float(np.abs(xk).max())
                                            + vitesse * float(np.abs(tk).max()))
    sortie.update({"determine": True, "tenue": bool(ecart <= ECART_CLES_RELATIF * fleche + arrondi),
                   "ecart_m": ecart, "fleche_m": fleche, "arrondi_m": arrondi, "acceleration": coef[2],
                   "ecart_sur_fleche": ecart / fleche if fleche > 0 else None})
    return sortie


def _vol(noeud: int, instants: np.ndarray, p: np.ndarray, r: np.ndarray, a: int, b: int, h: float, n: int,
         erosion: int = 0, cles: np.ndarray | None = None, interpolation: str = "LINEAR",
         aux_cles: tuple[np.ndarray, np.ndarray] | None = None) -> dict[str, Any]:
    t, x, rr = instants[a:b + 1], p[a:b + 1], r[a:b + 1]
    s: dict[str, Any] = {"noeud": noeud, "naissance": a > 0, "mort": b < n - 1, "depart": x[0], "fin": x[-1],
                         "acceleration": None}
    ajuste = rr >= AJUSTE_RELATIF * rr.max()
    # l'intervalle de clés qui touche un instant invisible est l'apparition (ou la disparition) : un viewer y
    # interpole entre la cachette et le vol ; il n'appartient pas au vol
    if a > 0:
        ajuste[:erosion] = False
    if b < n - 1 and erosion:
        ajuste[-erosion:] = False
    if ajuste.sum() < 5 or float(t[ajuste][-1] - t[ajuste][0]) <= 0:
        return s
    resultat = _ajuster_parabole(t[ajuste], x[ajuste])
    if resultat is None:
        return s
    coef, garde = resultat
    tg, xg = t[ajuste], x[ajuste]
    tau = tg - tg[0]
    A = np.column_stack([np.ones(len(tau)), tau, 0.5 * tau ** 2])
    residu = np.linalg.norm(xg - A @ coef, axis=1)
    longueur = float(np.linalg.norm(np.diff(xg[garde], axis=0), axis=1).sum())
    if longueur <= 0:
        return s
    s["acceleration"] = coef[2]
    s["vitesse_initiale"] = coef[1] - coef[2] * (tg[0] - t[0])       # vitesse au premier instant visible
    s["residu_relatif"] = float(np.sqrt((residu[garde] ** 2).mean())) / longueur
    s["part_hors_parabole"] = float(1.0 - garde.mean())
    s["longueur"] = longueur
    vy_fin = coef[1][1] + coef[2][1] * tau[garde][-1]
    s["retombe"] = bool(vy_fin < 0 and xg[garde][:, 1].max() > xg[garde][-1, 1])
    s["monte"] = bool(xg[garde][-1, 1] > xg[garde][0, 1])
    # vol libre : la parabole le tient (écart au plus celui que les clés elles-mêmes permettent, sur la majorité des
    # instants du vol) et au plus un changement de sens par axe, d'une amplitude plus grande que le corps affiché
    s["retournements"] = _retournements(xg[garde], 2.0 * float(rr[ajuste].max()))
    ecart_m = float(np.sqrt((residu[garde] ** 2).mean()))
    permis = _ecart_permis_par_les_cles(coef, tg, xg, cles, interpolation, h)
    s["ecart_a_la_parabole_m"] = ecart_m
    s["ecart_permis_par_les_cles_m"] = permis
    des_cles = _parabole_des_cles(tg, h, aux_cles)
    s["cles_du_vol"] = des_cles["cles"]
    s["parabole_des_cles"] = des_cles["tenue"]          # None : trop peu de clés pour la contredire (indéterminé)
    s["ecart_des_cles_sur_fleche"] = des_cles["ecart_sur_fleche"]
    s["parabole_tenue"] = bool(ecart_m <= permis and float(garde.mean()) >= MAJORITE
                               and des_cles["tenue"] is not False)
    if des_cles["tenue"]:
        # l'accélération d'un vol libre se lit sur ses clés, que l'interpolation du visualiseur (cordes, paliers) ne
        # déforme pas (à quatre ou cinq clés, la parabole ajustée sur la corde jouée s'écarte de g : mesures dans
        # application/output/3d/juge/matiere/20261128/tour3/acceleration_des_cles.json)
        s["acceleration"] = des_cles["acceleration"]
    s["balistique"] = bool(s["retournements"] <= 1 and s["parabole_tenue"])
    s["apex"] = float(xg[garde][:, 1].max())
    s["depart"] = xg[garde][0]                         # la naissance : le premier instant du vol ajusté
    s["fin"] = xg[garde][-1]
    # saut : pas réel entre deux instants visibles rapporté au pas que la parabole du vol prévoit
    tau_t = t - tg[0]
    prevu = np.column_stack([np.ones(len(tau_t)), tau_t, 0.5 * tau_t ** 2]) @ coef
    reel = np.linalg.norm(np.diff(x, axis=0), axis=1)
    attendu = np.linalg.norm(np.diff(prevu, axis=0), axis=1) + 0.5 * G * h * h
    rapport = reel / np.maximum(attendu, 1e-300)
    k = int(np.argmax(rapport))
    s["saut"] = float(rapport[k])
    s["instant_du_saut"] = float(t[k + 1])
    au_bord = np.zeros(len(rapport), dtype=bool)        # pas dans l'intervalle d'apparition ou de disparition
    if a > 0:
        au_bord[:max(erosion, 1)] = True
    if b < n - 1:
        au_bord[-max(erosion, 1):] = True
    s["saut_en_apparaissant_ou_disparaissant"] = bool(np.any((rapport > SAUT_VISIBLE) & au_bord))
    s["saut_en_plein_vol"] = bool(np.any((rapport > SAUT_VISIBLE) & ~au_bord))
    s["plus_bas"] = float(x[:, 1].min())
    s["en_vol"] = x[ajuste]                            # positions du vol, apparition et disparition exclues
    return s


def _sources(segments: list[dict[str, Any]], ajustes: list[dict[str, Any]], rayons: list[np.ndarray]
             ) -> list[dict[str, Any]]:
    """Naissances regroupées par proximité : chaque groupe est une source, d'origine et de rayon mesurés."""
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    nes = [s for s in segments if s["naissance"]]
    if len(nes) < PARTICULES_MIN:
        return []
    departs = np.array([s["depart"] for s in nes])
    rayon_corps = float(np.median(np.concatenate(rayons))) if rayons else 0.0
    etendue = float(np.linalg.norm(np.ptp(np.concatenate([departs] + [np.array([s["fin"] for s in segments])]),
                                          axis=0)))
    tolerance = max(4.0 * rayon_corps, 0.02 * etendue)
    paires = cKDTree(departs).query_pairs(tolerance, output_type="ndarray")
    from scipy.sparse import coo_matrix
    graphe = coo_matrix((np.ones(len(paires)), (paires[:, 0], paires[:, 1])) if len(paires) else
                        (np.zeros(0), (np.zeros(0, int), np.zeros(0, int))), shape=(len(nes), len(nes)))
    _, etiquette = connected_components(graphe, directed=False)
    sources = []
    for e in np.unique(etiquette):
        membres = [nes[i] for i in np.flatnonzero(etiquette == e)]
        if len(membres) < PARTICULES_MIN:
            continue
        d = np.array([m["depart"] for m in membres])
        origine = np.median(d, axis=0)
        ligne: dict[str, Any] = {"naissances": len(membres), "origine": _vec(origine),
                                 "rayon_des_naissances": _r_sig(float(np.quantile(np.linalg.norm(d - origine, axis=1),
                                                                                  0.9)))}
        avec = [m for m in membres if m.get("acceleration") is not None]
        if avec:
            v0 = np.array([m["vitesse_initiale"] for m in avec])
            vn = np.linalg.norm(v0, axis=1)
            direction = (v0 / np.maximum(vn[:, None], 1e-300)).mean(axis=0)
            ligne["vitesse_initiale_mediane_m_s"] = _r_sig(float(np.median(vn)))
            ligne["direction_initiale_moyenne"] = _vec(direction / (np.linalg.norm(direction) or 1.0))
            ligne["hauteur_atteinte_p95_m"] = _r_sig(float(np.quantile([m["apex"] - origine[1] for m in avec], 0.95)))
            ligne["portee_p95_m"] = _r_sig(float(np.quantile([np.linalg.norm((m["fin"] - origine)[[0, 2]])
                                                              for m in avec], 0.95)))
        sources.append(ligne)
    sources.sort(key=lambda s: -s["naissances"])
    return sources


def _traversee(ctx: _Contexte, positions: list[np.ndarray], rayons: list[np.ndarray], vol: list[np.ndarray],
               tol: float) -> dict[str, Any]:
    """Part des positions dont le centre est enfoncé de plus que le rayon médian des corps dans un solide immobile :
    en vol (apparitions et disparitions exclues), et sur tous les instants visibles."""
    if not positions:
        return {"mesurable": False, "motif": "aucune position visible"}
    p = np.concatenate(positions)
    conteneurs = ctx.conteneurs(p.min(axis=0), p.max(axis=0))
    if not conteneurs:
        return {"mesurable": False, "motif": "aucun solide immobile fermé sur le trajet"}

    def part(q: np.ndarray) -> float | None:
        if not len(q):
            return None
        dedans = np.zeros(len(q), dtype=bool)
        for c in conteneurs:
            proche = np.all((q >= c["min"] - tol) & (q <= c["max"] + tol), axis=1)
            if proche.any():
                dedans[proche] |= mouvement._dedans(c["parite"], q[proche], tol)
        return float(dedans.mean())

    q = np.concatenate(vol) if vol else np.zeros((0, 3))
    return {"mesurable": True, "solides": len(conteneurs), "positions_en_vol": int(len(q)),
            "part_dans_un_solide": _r(part(q)), "part_dans_un_solide_instants_visibles": _r(part(p))}


# ---------------------------------------------------------------------------------------------- mesure

def mesurer(source: str | Path, cadence: float = CADENCE) -> dict[str, Any]:
    """Mesure la matière animée d'un GLB. Rend un dictionnaire sérialisable (voir le docstring du module)."""
    from monde import glb_lecture

    chemin = Path(source)
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(chemin), "limites": []}
    limites: list[str] = rapport["limites"]
    if not mouvement._cadence_valide(cadence):
        rapport.update({"mesurable": False, "motif": "cadence d'échantillonnage invalide (%r)" % (cadence,)})
        return rapport
    if not chemin.is_file():
        rapport.update({"mesurable": False, "motif": "fichier introuvable"})
        return rapport
    if chemin.suffix.lower() != ".glb":
        rapport.update({"mesurable": False, "motif": "seul le GLB est lu ici (%s)" % chemin.suffix})
        return rapport
    try:
        gltf, binaire = glb_lecture.lire(chemin)
        if not isinstance(gltf, dict):
            raise ValueError("en-tête JSON du GLB illisible")
        mouvement._verifier_structure(gltf)
        ctx = _Contexte(gltf, binaire, float(cadence), limites)
    except ERREURS_DE_LECTURE as erreur:
        rapport.update({"mesurable": False, "motif": "%s: %s" % (type(erreur).__name__, erreur)})
        return rapport
    rapport["mesurable"] = True
    formes: dict[str, list[dict[str, Any]]] = {"ecoulements": [], "volumes": [], "liquides": [], "particules": []}

    def garde(liste: list, fonction, *args) -> None:
        try:
            resultat = fonction(*args)
        except mouvement.GeometrieNonLue as erreur:
            resultat = {"mesurable": False, "motif": "géométrie non lue : %s" % erreur}
        except ERREURS_DE_LECTURE as erreur:
            resultat = {"mesurable": False, "motif": "%s: %s" % (type(erreur).__name__, erreur)}
        if resultat is not None:
            liste.append(resultat)

    for clip in ctx.clips:
        garde(formes["particules"], _population, ctx, clip)
    for i_mat in sorted(ctx.ecoulements):
        garde(formes["ecoulements"], _ecoulement, ctx, i_mat)
    for noeud in sorted(ctx.volumes):
        garde(formes["volumes"], _volume, ctx, noeud)
    candidats = set()
    for k, p in enumerate(ctx.prims):
        n = p["noeud"]
        if n in ctx.volumes or ctx.materiere(k) == "solide":
            continue
        deformable = n in ctx.morph or (ctx.noeuds[n].get("skin") is not None and ctx.anime(n))
        # un liquide déplacé par son nœud (un niveau d'eau qui monte, en translation ou en échelle) bouge aussi ; les
        # corps d'une population (gouttes, particules) sont mesurés comme tels, pas comme un liquide chacun
        deplace = n in ctx.mobiles and n not in ctx.noeuds_particules
        if deformable or deplace:
            candidats.add(n)
    for noeud in sorted(candidats):
        garde(formes["liquides"], _liquide, ctx, noeud)
    rapport["formes"] = formes
    rapport["synthese"] = _synthese(ctx, formes)
    limites.append("pose en mélange linéaire des matrices (comme un viewer glTF) ; KHR_animation_pointer et "
                   "KHR_texture_transform non joués")
    limites.append("écoulement mesuré sur la géométrie de repos (poids de morphing de repos) ; masque de "
                   "saturation lu au texel le plus proche")
    rapport["definitions"] = _definitions()
    return rapport


def _synthese(ctx: _Contexte, formes: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    presentes = []
    for e in formes["ecoulements"]:
        if e.get("mesurable") and e["visualiseur"]["lisible"] and not e.get("fige"):
            presentes.append("ecoulement")
    for v in formes["volumes"]:
        if v.get("mesurable") and not v.get("fige"):
            presentes.append("volume")
    for liq in formes["liquides"]:
        if any(not c.get("fige") for c in liq.get("clips", [])):
            presentes.append("liquide")
    for p in formes["particules"]:
        # des corps renouvelés dont la plupart des vies nées sont des vols libres : une émission ; sinon des pièces
        if (p.get("part_renouvelee") or 0) > 0 and (p.get("part_des_naissances_en_vol_libre") or 0.0) >= MAJORITE:
            presentes.append("emission_de_particules")
        else:
            presentes.append("corps_en_vol")
    immobiles = sorted({ctx.gltf["materials"][p["materiau"]].get("name") or "matériau %d" % p["materiau"]
                        for k, p in enumerate(ctx.prims) if ctx.materiere(k) == "transparente"
                        and not ctx.anime(p["noeud"]) and p["materiau"] is not None})
    sortie: dict[str, Any] = {
        "matiere_animee": any(f != "corps_en_vol" for f in presentes),
        "formes_animees": sorted(set(presentes)),
        "nombre": {k: len(v) for k, v in formes.items()},
        "matieres_transparentes_immobiles": immobiles}
    if not sortie["matiere_animee"]:
        sortie["motif"] = ("aucune matière animée : ni écoulement lu par le visualiseur, ni volume dont la densité "
                           "évolue, ni liquide qui bouge, ni émission de particules"
                           + (" ; matière transparente immobile : %s" % ", ".join(immobiles) if immobiles else ""))
    # grandeurs lues par le verdict (le pire de chaque forme)
    def pire(valeurs: list, haut: bool = True):
        valeurs = [v for v in valeurs if v is not None]
        return (max(valeurs) if haut else min(valeurs)) if valeurs else None

    lisibles = [e for e in formes["ecoulements"] if e.get("mesurable")]
    sortie["ecoulement"] = {
        "declares": len(formes["ecoulements"]),
        "lisibles_par_le_visualiseur": sum(1 for e in formes["ecoulements"] if e.get("visualiseur", {}).get("lisible")),
        "part_qui_defile_min": pire([e.get("part_qui_defile") for e in lisibles], haut=False),
        "vitesse_p50_min_m_s": pire([(e.get("vitesse_m_s") or {}).get("p50") for e in lisibles], haut=False),
        "part_coherente_min": pire([(e.get("ilots") or {}).get("part_coherente") for e in lisibles], haut=False),
        "part_descendante_des_parois_raides_min": pire([(e.get("direction") or {}).get(
            "part_descendante_des_parois_raides") for e in lisibles], haut=False)}
    vols = [v for v in formes["volumes"] if v.get("mesurable") and not v.get("vide")]
    sortie["volume"] = {
        "declares": len(formes["volumes"]),
        "lisibles_par_le_visualiseur": sum(1 for v in formes["volumes"] if v.get("visualiseur", {}).get("lisible")),
        "figes": sum(1 for v in formes["volumes"] if v.get("fige")),
        "saut_max": pire([(v.get("evolution") or {}).get("saut") for v in vols]),
        "raccord_de_boucle_max": pire([(v.get("evolution") or {}).get("raccord_de_boucle") for v in vols]),
        "elargissement_min": pire([(v.get("dispersion") or {}).get("elargissement_par_unite_de_distance")
                                   for v in vols], haut=False),
        "montee_des_chauds_min": pire([(v.get("montee") or {}).get("centre_de_chaleur_au_dessus_de_la_source_relatif")
                                       for v in vols if v.get("chaude")], haut=False)}
    clips = [c for liq in formes["liquides"] for c in liq.get("clips", [])]
    bougent = [liq for liq in formes["liquides"] if any(not c.get("fige") for c in liq.get("clips", []))]
    sortie["liquide"] = {
        "animes": len(formes["liquides"]),
        "figes": sum(1 for c in clips if c.get("fige")),
        # ceux qui bougent, déplacés en bloc par leur nœud (un niveau qui monte, mais aussi un verre qui tourne ou une
        # vitre qui coulisse) ou déformés (une surface qui ondule) : le verdict, qui connaît la demande, tranche
        "qui_bougent": len(bougent),
        "deplaces_en_bloc": sum(1 for liq in bougent if liq.get("mouvement_rigide")),
        "deformes": sum(1 for liq in bougent if not liq.get("mouvement_rigide")),
        "mouvement_rigide_seulement": bool(bougent) and all(liq.get("mouvement_rigide") for liq in bougent),
        "saut_max": pire([(c.get("continuite") or {}).get("saut") for c in clips]),
        "variation_de_volume_max": pire([(c.get("volume") or {}).get("variation_absolue_max") for c in clips]),
        "intrusion_dans_un_solide_max": pire([(c.get("contenant") or {}).get("gain_sur_le_repos") for c in clips]),
        "part_immergee_min": pire([(c.get("immersion") or {}).get("part_immergee_min") for c in clips], haut=False)}
    pops = formes["particules"]
    sortie["particules"] = {
        "populations": len(pops),
        # le pire écart des vols libres, quel que soit le sens de leur accélération (jet sans pesanteur : 1 g ;
        # qui tombe vers le haut : 2 g) ; les corps qui vont et viennent n'en sont pas
        "ecart_a_la_gravite_max": pire([(p.get("dynamique") or {}).get("ecart_a_la_gravite_des_vols_balistiques")
                                        for p in pops]),
        # part des vols libres que leurs clés ne départagent pas (trois clés ou moins) : l'écart à la gravité de ces
        # vols-là repose sur une parabole que rien ne contredit, sans qu'elle soit prouvée
        "part_des_vols_libres_indetermines_par_leurs_cles_max": pire([(p.get("dynamique") or {}).get(
            "part_des_vols_balistiques_indetermines_par_leurs_cles") for p in pops]),
        "ecart_a_la_parabole_p95_max": pire([((p.get("dynamique") or {}).get("ecart_a_la_parabole") or {}).get("p95")
                                             for p in pops]),
        "saut_max": pire([(p.get("continuite") or {}).get("saut_max") for p in pops]),
        "part_dans_un_solide_max": pire([(p.get("traversee") or {}).get("part_dans_un_solide") for p in pops]),
        "enfoncement_sous_le_sol_max": pire([(p.get("sous_le_sol") or {}).get("enfoncement_max_relatif")
                                            for p in pops]),
        "sources": sum(len(p.get("sources") or []) for p in pops)}
    return sortie


def _valeur_constante(nom: str) -> Any:
    v = globals()[nom]
    if isinstance(v, np.ndarray):
        return v.tolist()
    if isinstance(v, (set, frozenset)):
        return sorted(v)
    return list(v) if isinstance(v, tuple) else v


def _definitions() -> dict[str, Any]:
    return {
        "gravite": "%g m/s² vers −Y : pesanteur normale, l'unité de longueur glTF est le mètre" % G,
        "paroi_raide": "surface dont la pente dépasse %.1f° (atan(π·0,142), vague la plus raide avant déferlement, "
                       "Michell 1893) : une eau libre n'y tient pas, elle descend" % math.degrees(PENTE_LIBRE_MAX),
        "ecoulement": "vitesse du motif de texture portée sur la surface par le Jacobien des coordonnées de texture "
                      "(δP = [e₁ e₂]·[δuv₁ δuv₂]⁻¹·δuv), selon le contrat du visualiseur (ModelView.tsx) : continu "
                      "−direction·vitesse_uv ; deux phases −direction·%g·clamp(0,2·vitesse ; 0,02 ; 1,5) pondéré "
                      "par smoothstep(%g, %g, saturation linéaire du texel)" % ((VISU_AMPLITUDE_DEUX_PHASES,)
                                                                              + VISU_SATURATION),
        "ecoulement_vu": "une surface défile si (1) sa vitesse dépasse %.3g × la diagonale de la scène par seconde "
                         "(1 arcmin/s, seuil de détection du mouvement d'Aubert 1886, à la distance où le "
                         "visualiseur cadre la scène : champ vertical %g°, marge %g) et (2) la couleur affichée y "
                         "change d'au moins ΔE*ab = %g (plus petite différence perceptible, Mahy et al. 1994) le "
                         "long du défilement : toute la ligne en continu, ±0,5·%g·masque en deux phases"
                         % (VITESSE_PERCEPTIBLE_RELATIVE, math.degrees(VISU_CHAMP_VERTICAL), VISU_MARGE_CADRAGE,
                            ECART_COULEUR_PERCEPTIBLE, VISU_AMPLITUDE_DEUX_PHASES),
        "volume_evolue": "le volume évolue si son transport hors quantification (plus petit Σ|Δρ| compatible avec "
                         "les octets codés : (|Δq| − 1)₊·(q₁ + q₂)/255² par cellule), entre deux images ou depuis la "
                         "première, atteint la masse d'une cellule moyenne occupée du champ moyen (1 / cellules "
                         "occupées de la masse moyenne) : en dessous, ni le codage ni la grille ne résolvent un "
                         "déplacement",
        "saut": "plus grand pas rapporté au pas de référence = médiane basse des autres pas, ou pas moyen si elle est "
                "nulle (au plus le quantum d'une coordonnée en simple précision pour un liquide, une image codée "
                "identique pour un volume) ; non défini si figé",
        "parabole_des_cles": "les clés du vol (au moins %d) sont sur une parabole : écart quadratique moyen à leur "
                             "parabole au plus %g fois sa flèche |a|·T²/8, plus l'arrondi en simple précision des "
                             "coordonnées et des instants ; en deçà de %d clés, indéterminé (le vol n'est alors jugé "
                             "que par la borne des cordes) ; l'accélération d'un vol dont les clés tiennent se lit sur "
                             "elles" % (CLES_DETERMINANTES, ECART_CLES_RELATIF, CLES_DETERMINANTES),
        "naissances_a_l_amont": "naissances à portée de l'amont d'un îlot d'écoulement et part de celles dont la "
                                "vitesse initiale fait un cosinus négatif avec la vitesse du motif sur la face la plus "
                                "proche ; la classe « à contre-courant » reste celle des naissances (à l'amont et pas "
                                "à l'aval) : une bouche qui émet nappe et gouttes dans le sens du motif ne se "
                                "distingue pas, par le fichier, des éclaboussures d'une sortie dont le motif est "
                                "inversé",
        "vol_balistique": "vol libre : la parabole ajustée le tient (écart quadratique moyen au plus celui qu'un vol "
                          "libre écrit sur les mêmes clés peut avoir : |a|·Δ²/8 en linéaire, |v|·Δ en paliers, Δ le "
                          "plus long intervalle de clés du vol, plus l'arrondi en simple précision ; sur au moins %g "
                          "des instants), ses clés ne contredisent pas une parabole (parabole_des_cles) et au plus "
                          "un changement de sens par axe d'une amplitude supérieure au diamètre affiché du corps ; "
                          "l'écart à la gravité de la synthèse ne lit que ces vols"
                          % MAJORITE,
        "emission_de_particules": "population dont des corps sont renouvelés (disparaissent et renaissent) et dont "
                                  "au moins %g des vies nées en cours de clip sont des vols libres ; sinon des "
                                  "pièces qui bougent (corps_en_vol)" % MAJORITE,
        "translucide": "matériau alphaMode BLEND dont l'opacité médiane affichée (facteur × alpha du texel × alpha "
                       "de COLOR_0, pondérée par l'aire) est à au moins %.4g des bornes 0 et 1 : il compte comme une "
                       "matière transparente, comme KHR_materials_transmission" % OPACITE_NIVEAU,
        "constantes": {nom: {"valeur": _valeur_constante(nom), "origine": origine}
                       for nom, origine in ORIGINES.items()},
        "ilot": "composante connexe des faces d'une primitive par ses indices (un îlot de texture) ; amont et aval : "
                "les %d %% extrêmes de ses sommets le long du défilement ; plat si moins de la moitié de son aire "
                "est en paroi raide ; descend si la majorité de ses parois raides descend ; alimenté si son amont "
                "est à moins de max(rayon de l'amont, %g × taille) d'une autre surface ; sinon incohérent"
                % (int(100 * BOUT_RELATIF), CONTACT_RELATIF),
        "volume": "densité décodée ρ = (octet/255)², cellules centrées dans la boîte ; changement par image = Σ|ρₜ − "
                  "ρₜ₋₁| / masse moyenne ; saut = changement maximal / pas de référence ; raccord = changement entre "
                  "la dernière et la première image / pas de référence ; source = centre de la part la plus dense (%g de la "
                  "masse) du champ moyen ; élargissement = pente, aux moindres carrés pondérés par la masse, de la "
                  "largeur quadratique moyenne du panache en fonction de la distance à la source, sur %d tranches ; "
                  "montée = hauteur du centre de masse (de chaleur) moins celle de la source, sur la diagonale de "
                  "la boîte ; bouffée si la première image porte moins de %g du pic de masse"
                  % (SOURCE_PART, TRANCHES_PANACHE, REGIME_BOUFFEE),
        "liquide": "surface déformable, ou déplacée en bloc par son nœud (hors corps d'une population), posée comme "
                   "dans juge_3d.mouvement ; saut = plus grand pas d'un sommet entre deux instants / pas de "
                   "référence ; volume enclos des composantes fermées rapporté au repos ; intrusion "
                   "= part de l'aire dans un solide immobile fermé (test de parité, contact à %g × taille), "
                   "gain sur le repos au pire de %d instants ; immersion = part de l'aire des corps animés dans le "
                   "liquide fermé" % (CONTACT_RELATIF, INSTANTS_CONTENANT),
        "particules": "corps rigides déplacés par une piste de translation, lus %d fois par intervalle de clés ; "
                      "visible au-dessus de %g de sa plus grande taille ; en vol s'il parcourt plus de %g fois son "
                      "diamètre ; parabole ajustée sur les instants où il est affiché à plus de %g de sa taille ; "
                      "écart à la parabole = résidu quadratique moyen / longueur du vol ; sauts = plus grand pas / "
                      "pas médian du vol ; sources = naissances distantes de moins de max(4 rayons, 2 %% de "
                      "l'étendue)" % (SOUS_PAS_CLES, VISIBLE_RELATIF, VOL_RELATIF, AJUSTE_RELATIF),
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
        print("usage: python -m juge_3d.matiere FICHIER [FICHIER...] [--cadence 30]", file=sys.stderr)
        return 2
    for chemin in arguments:
        print(json.dumps(mesurer(chemin, cadence), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
