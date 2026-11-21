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
   `pose_reference` (deux verticales, tour complet tous les 15°, quatre hauteurs). C'est le recouvrement de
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

Le module mesure ; il ne juge pas. Limites physiques : une photo porte l'éclairage de sa prise de vue (ombres,
reflets) que l'albédo n'a pas ; seul son effet global est retiré par le gain, le reste compte dans l'écart de
couleur et dans la structure. Le détail compare la netteté de deux images, bruit de capteur et compression de
la référence compris. La caméra est orthographique et droite (aucun roulis) ; le recalage interne ne corrige
qu'une translation, ni une échelle ni une rotation.

Usage :
    python -m juge_3d.fidelite MAILLAGE REFERENCE_AVEC_ALPHA [--planche SORTIE.png]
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

SCHEMA = "aurora.juge-3d.fidelite.v2"

# Définitions de la mesure, pas des seuils de qualité.
TAILLE_GRILLE = 256               # plus grande dimension de la silhouette sur la grille de mesure (pixels)
TAILLE_GRILLE_MINIMALE = 32       # en dessous, une silhouette n'a plus de contours internes mesurables
MARGE_GRILLE = 8                  # pixels vides autour de la silhouette : place des lissages et des contours
SURECHANTILLONNAGE = 3            # rendu tramé à 3 échantillons par pixel de grille puis réduit en moyenne :
#                                   impair, un échantillon tombe au centre ; à 4 la mesure ne bouge plus
ECHELLE_GROSSIERE = 1.0 / 32.0    # écart type du lissage des aplats, rapporté à la taille
ECHELLES_STRUCTURE = (1.0, 2.0, 4.0)   # écarts types du lissage avant gradients, en pixels de grille à 256
ECHELLE_DETAIL = 1.0              # la haute fréquence est ce qu'un lissage d'un pixel de grille retire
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
AMELIORATION_MINIMALE = 1e-4      # un pas n'est accepté que s'il améliore l'accord au-delà du bruit d'arrondi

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
                    surechantillonnage: int) -> tuple[rendu_3d.Rendu, tuple[np.ndarray, np.ndarray, np.ndarray] | None]:
    """Rendu dont la plus grande étendue occupe exactement `surechantillonnage × cote` pixels, ramené à `cote`."""
    vue = rendu_3d.rendre(modele, position, verticale, surechantillonnage * cote + 2 * rendu_3d.MARGE_PX)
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
             position: np.ndarray, verticale: str) -> tuple[dict[str, Any], dict[str, np.ndarray]]:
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
    vue, sur_grille = _vue_sur_grille(modele, position, verticale, cote, SURECHANTILLONNAGE)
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
        self.vues: dict[tuple[str, float, float], dict[str, Any] | None] = {}

    def __call__(self, verticale: str, azimut: float, hauteur: float) -> dict[str, Any] | None:
        cle = (verticale, round(azimut, 6), round(hauteur, 6))
        if cle not in self.vues:
            self.vues[cle] = self._lire(verticale, azimut, hauteur)
        return self.vues[cle]

    def _lire(self, verticale: str, azimut: float, hauteur: float) -> dict[str, Any] | None:
        # Même filtrage que la mesure finale : un rendu à un échantillon par pixel, comparé à une référence
        # moyennée en surface, déplace le maximum de l'accord d'un degré environ.
        _, sur_grille = _vue_sur_grille(self.modele, _position(verticale, azimut, hauteur), verticale, self.cote,
                                        SURECHANTILLONNAGE)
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

    def valeur(self, critere: str, verticale: str, azimut: float, hauteur: float) -> float:
        lecture = self(verticale, azimut, hauteur)
        v = None if lecture is None else lecture[critere]
        return -np.inf if v is None else float(v)


def _affiner(lectures: _Lectures, critere: str, verticale: str, azimut: float, hauteur: float
             ) -> tuple[float, float, float]:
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
    meilleure = lectures.valeur(critere, verticale, azimut, hauteur)
    silhouette = lectures.valeur("recouvrement", verticale, azimut, hauteur)
    for pas in PAS_AFFINAGE_DEG:
        progres = True
        while progres:
            progres = False
            for da, de in ((pas, 0.0), (-pas, 0.0), (0.0, pas), (0.0, -pas)):
                a, e = azimut + da, hauteur + de
                if abs(a - a0) > DEMI_PAS_AZIMUT + 1e-9 or abs(e - e0) > DEMI_PAS_HAUTEUR + 1e-9 or abs(e) >= 89.0:
                    continue
                v = lectures.valeur(critere, verticale, a, e)
                s = lectures.valeur("recouvrement", verticale, a, e)
                if v > meilleure + AMELIORATION_MINIMALE and s >= silhouette - tolerance:
                    azimut, hauteur, meilleure, silhouette, progres = a, e, v, s, True
                    break
    return azimut, hauteur, meilleure


def _critere(lectures: _Lectures, verticale: str, azimut: float, hauteur: float) -> str:
    lecture = lectures(verticale, azimut, hauteur)
    return "accord" if lecture is not None and lecture["accord"] is not None else "recouvrement"


def _balayage_silhouette(modele: rendu_3d.ModeleTexture, masque: np.ndarray) -> list[dict[str, Any]]:
    """Recouvrement de silhouette de chaque caméra de la grille, exactement comme `pose_reference.retrouver`."""
    from juge_3d import maillage as lecture
    from juge_3d.solidite import _points_sur_faces

    m = modele.maillage()
    aire = lecture.aires(m)
    nombre = np.maximum(1, np.ceil(aire / max(float(aire.sum()), 1e-300) * pose_reference.POINTS)).astype(np.int64)
    _, points = _points_sur_faces(m.triangles, nombre)
    reference = pose_reference._cadrer(np.asarray(masque, dtype=bool))
    candidats = pose_reference.positions_candidates()
    for c in candidats:
        vue = pose_reference._cadrer(pose_reference.silhouette(points, c["position"],
                                                               pose_reference.VERTICALES[c["verticale"]]))
        union = int((vue | reference).sum())
        c["recouvrement"] = float((vue & reference).sum() / union) if union else 0.0
    return candidats


def _resume(c: dict[str, Any]) -> dict[str, Any]:
    return {"verticale": c["verticale"], "azimut_deg": c["azimut_deg"], "hauteur_deg": c["hauteur_deg"],
            "recouvrement": round(c["recouvrement"], 4)}


def _lecture_affinee(lectures: _Lectures, verticale: str, azimut: float, hauteur: float) -> dict[str, Any]:
    critere = _critere(lectures, verticale, azimut, hauteur)
    a, e, v = _affiner(lectures, critere, verticale, azimut, hauteur)
    lecture = lectures(verticale, a, e) or {}
    return {"verticale": verticale, "azimut_deg": round(a, 4), "hauteur_deg": round(e, 4),
            "camera_depuis": [round(float(x), 6) for x in _position(verticale, a, e)],
            "critere": "contours internes" if critere == "accord" else "silhouette",
            "accord_contours": None if lecture.get("accord") is None else round(lecture["accord"], 4),
            "recouvrement_recherche": None if not lecture else round(lecture["recouvrement"], 4),
            "depart": {"azimut_deg": round(azimut, 4), "hauteur_deg": round(hauteur, 4)}}


def _retrouver(modele: rendu_3d.ModeleTexture, alpha_ref: np.ndarray, lectures: _Lectures
               ) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Caméra retenue (silhouettes → contours internes → affinage) et, si la silhouette hésite, la rivale."""
    candidats = _balayage_silhouette(modele, alpha_ref > 0.5)
    meilleur = max(candidats, key=lambda c: c["recouvrement"])
    cosinus_eloigne = np.cos(np.radians(pose_reference.ELOIGNE_DEG))
    eloignes = [c for c in candidats if float(c["position"] @ meilleur["position"]) < cosinus_eloigne]
    rival_silhouette = max(eloignes, key=lambda c: c["recouvrement"]) if eloignes else None
    marge = None if rival_silhouette is None else meilleur["recouvrement"] - rival_silhouette["recouvrement"]
    plausibles = [c for c in candidats if c["recouvrement"] >= meilleur["recouvrement"] - BANDE_SILHOUETTE]

    def rang(c: dict[str, Any]) -> tuple[bool, float, float]:
        lecture = lectures(c["verticale"], c["azimut_deg"], c["hauteur_deg"])
        accord = None if lecture is None else lecture["accord"]
        return accord is not None, -np.inf if accord is None else accord, c["recouvrement"]

    depart = max(plausibles, key=rang)
    retenue = _lecture_affinee(lectures, depart["verticale"], depart["azimut_deg"], depart["hauteur_deg"])
    # La lecture que la silhouette seule aurait retenue, avec l'accord de ses contours : quand elle diffère de
    # la caméra retenue, le rapport montre ce que la silhouette ne voyait pas.
    seule = _resume(meilleur)
    lecture_seule = lectures(meilleur["verticale"], meilleur["azimut_deg"], meilleur["hauteur_deg"])
    seule["accord_contours"] = None if lecture_seule is None or lecture_seule["accord"] is None \
        else round(lecture_seule["accord"], 4)
    pose = {"methode": "retrouvee", **retenue,
            "silhouette_seule": seule, "recouvrement": round(meilleur["recouvrement"], 4),
            "lectures_plausibles": len(plausibles),
            "rival_eloigne": None if rival_silhouette is None else _resume(rival_silhouette),
            "marge": None if marge is None else round(marge, 4),
            "marge_faible": marge is not None and marge < MARGE_POSE_FAIBLE}
    if not pose["marge_faible"]:
        return pose, None
    # La silhouette hésite entre deux vues éloignées : la rivale est la meilleure lecture plausible loin de la
    # caméra retenue (à défaut, la rivale de silhouette), affinée de même.
    position = np.asarray(retenue["camera_depuis"])
    loin = [c for c in plausibles if float(c["position"] @ position) < cosinus_eloigne]
    rivale = max(loin, key=rang) if loin else rival_silhouette
    return pose, _lecture_affinee(lectures, rivale["verticale"], rivale["azimut_deg"], rivale["hauteur_deg"])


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


# ------------------------------------------------------------------------------------------------ entrée

def mesurer(maillage: str | Path | rendu_3d.ModeleTexture, reference_rgba: str | Path | np.ndarray,
            pose: dict[str, Any] | None = None, planche: str | Path | None = None) -> dict[str, Any]:
    """Fidélité du modèle à sa référence détourée. Rend un dictionnaire sérialisable, qui dit toujours
    `mesurable` : vrai seulement si la silhouette ET la couleur ont été mesurées.

    `pose` : caméra de départ imposée, `{"position": [x, y, z], "verticale": "Y"|"Z"}` (ou le rapport de
    `pose_reference.retrouver`), affinée dans le demi-pas de la grille sauf avec `"affiner": False` ; sans elle,
    la caméra est retrouvée. `planche` : chemin d'un PNG où écrire côte à côte le modèle et la référence sur la
    grille de mesure, pour inspection.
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

    lectures = _Lectures(modele, couleur_ref, alpha_ref, taille_ref)
    rivale = None
    if pose is None:
        rapport["pose"], rivale = _retrouver(modele, alpha_ref, lectures)
    else:
        position, verticale, motif = _pose_donnee(pose)
        if motif:
            rapport.update({"mesurable": False, "motif": motif})
            return rapport
        imposee = {"methode": "imposee", "camera_imposee": [round(float(v), 6) for v in position],
                   "verticale": verticale}
        azimut, hauteur = _angles(verticale, position)
        if pose.get("affiner", True):
            imposee.update(_lecture_affinee(lectures, verticale, azimut, hauteur))
        else:
            imposee.update({"azimut_deg": round(azimut, 4), "hauteur_deg": round(hauteur, 4),
                            "camera_depuis": imposee["camera_imposee"], "critere": "aucun (pose imposée telle quelle)"})
        rapport["pose"] = imposee
    position = np.asarray(rapport["pose"]["camera_depuis"], dtype=np.float64)
    rapport["pose"]["lectures_evaluees"] = len(lectures.vues)

    mesures, images = _mesures(modele, couleur_ref, alpha_ref, position, rapport["pose"]["verticale"])
    limites_vue = mesures.pop("limites", [])
    rapport.update(mesures)
    rapport["limites"] = list(dict.fromkeys(rapport["limites"] + limites_vue))
    if rivale is not None:
        sous_rival, _ = _mesures(modele, couleur_ref, alpha_ref, np.asarray(rivale["camera_depuis"]),
                                 rivale["verticale"])
        sous_rival.pop("limites", None)
        rapport["pose_rivale"] = {**rivale, **sous_rival}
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
        "echelle": "mesures d'image sur une grille où la silhouette mesure grille.taille_silhouette_px pixels ; "
                   "le détail et les centiles de ΔE dépendent de cette échelle : ne comparer que des rapports "
                   "de même grille",
        "pose": "silhouettes sur la grille de pose_reference, puis lecture plausible (recouvrement à moins de "
                "%.3g du meilleur) qui superpose le mieux les contours internes (échelles %s px à 256, grille de "
                "%d), puis affinage continu dans ±%.3g° d'azimut et ±%.3g° de hauteur"
                % (BANDE_SILHOUETTE, ", ".join("%.3g" % s for s in ECHELLES_RECHERCHE), TAILLE_RECHERCHE,
                   DEMI_PAS_AZIMUT, DEMI_PAS_HAUTEUR)}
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


def main(arguments: list[str] | None = None) -> int:
    analyse = argparse.ArgumentParser(prog="python -m juge_3d.fidelite",
                                      description="Fidélité mesurée d'un modèle texturé à sa référence détourée.")
    analyse.add_argument("maillage")
    analyse.add_argument("reference")
    analyse.add_argument("--planche", default=None, help="PNG : modèle et référence sur la grille de mesure")
    a = analyse.parse_args(sys.argv[1:] if arguments is None else arguments)
    rapport = mesurer(a.maillage, a.reference, planche=a.planche)
    print(json.dumps(rapport, ensure_ascii=False, indent=1))
    return 0 if rapport.get("mesurable") else 1


if __name__ == "__main__":
    raise SystemExit(main())
