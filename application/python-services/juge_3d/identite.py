"""Identité et voisins : le sujet livré est-il reconnaissable, et est-il le seul à avoir été modélisé ?

Deux exigences du juge n'avaient aucun contrôle et laissaient le verdict « incomplet » : `fidelite_identite` (un
personnage nommé, ou une personne photographiée, doit se reconnaître dans le modèle livré) et `aucun_voisin`
(depuis une photo où figurent d'autres personnes ou objets, seul le sujet est modélisé). Cet instrument les
MESURE ; le verdict confronte ensuite ces mesures à la demande. Il ne connaît aucun sujet, aucun nom : il ne lit
que des images, et l'identité n'est jamais tirée de la mémoire d'un modèle de langage.

RECONNAISSANCE (section `reconnaissance`). Le modèle livré est rendu texturé (`juge_3d.rendu`) sous `VUES_IDENTITE`
caméras : la vue de la référence retrouvée par l'instrument de fidélité (ou, sans elle, la face glTF : caméra sur
+Z, Y en haut), et ses voisines à un pas de la grille de `pose_reference` (15°) de part et d'autre. Chaque rendu
est soumis, avec chaque ancre du dossier d'identité, au MÊME vote « même individu » que celui qui a validé les
ancres (`identite_visuelle._epreuve_des_ancres`, fonction de vote injectée : la vision locale en production, de
faux juges dans les tests). Le taux de « même individu » seul ne suffit pas : un rendu 3D n'est pas un dessin ni
une photo, et un juge de vision peut refuser un changement de médium (il dit « différent » à tout rendu) ou
l'ignorer (il dit « même » à tout personnage de la même nature). Trois familles de paires, vues sous le MÊME
changement de médium, séparent ces biais de la reconnaissance :

1. **ancres** : (rendu, ancre) — le taux brut `taux_meme_individu` (p) ;
2. **sensibilité au médium** (contrôle positif) : (rendu d'une vue, même modèle rendu sous une AUTRE vue puis
   changé de médium par une transformation connue — aplats de couleur et traits de contour). C'est le même
   individu par construction : le taux de « même » mesure ce que le juge accorde à un même individu d'un médium
   à l'autre (s) ;
3. **témoins** (contrôle négatif) : (rendu, image d'un AUTRE individu de la même nature, la recherche témoin du
   dossier d'identité) : le taux de fausses alarmes sous ce même changement (f).

La reconnaissance est le taux corrigé r = (p − f) / (s − f), la correction classique d'un taux de détection par
le taux de réussite d'un juge parfait et le taux de fausses alarmes : 1 si le juge accorde au modèle tout ce
qu'il accorde à un même individu, 0 s'il ne lui accorde pas plus qu'à un étranger. Mesuré avec de faux votes
biaisés (`etudier_le_biais_de_medium`, preuves sous `application/output/3d/juge/identite/`) : un juge qui
refuse une part q des paires d'un médium à l'autre fait chuter p à 1 − q et la majorité brute tombe dès q = 0,5,
alors que r reste 1 ; un juge qui dit « même » à tout ne passe jamais (s = f : l'instrument dit qu'il ne peut
pas conclure). Sans témoins, f n'est pas mesuré : r = p / s, et le rapport le dit (`methode`). Chaque famille
doit avoir tranché (abstentions au plus la moitié) ; sinon la mesure n'est pas faite et le motif est rendu.
Présentation commune : le rendu est éclairé de face (le modelé seul, aucune ombre portée) et cadré sur l'objet ;
le juge pose lui-même chaque image sur blanc, ancres comprises.

VOISINS (section `voisins`). Trois comptes indépendants du nombre de sujets distincts dans le modèle, chacun
confronté au nombre attendu (exemplaires de la lecture de la demande) :

- **amas géométriques** : composantes connexes après soudure, réunies quand leurs surfaces se touchent (à
  `solidite.CONTACT_RELATIF` de la diagonale près, ou deux pas d'échantillonnage) ; un amas compte comme sujet
  quand son aire atteint `PART_SUJET` de celle du principal. Une soupe de triangles faite de milliers d'îlots
  qui se touchent reste UN amas ;
- **silhouettes séparées** : sous six caméras (les trois axes, dans les deux sens), composantes de la couverture
  du rendu d'au moins `PART_SUJET` de la plus grande ; on garde le plus grand compte. Deux silhouettes séparées
  dans une vue sont forcément deux objets séparés ; deux sujets qui se touchent n'en font qu'une ;
- **vision** (si une fonction de compte est fournie) : le compte de la vision sur chaque rendu de vue, sa
  médiane. Elle voit deux personnes accolées que la géométrie fond en un seul amas.

Puis, quand la photo d'entrée est fournie avec la référence détourée (le masque du sujet) : la référence est
retrouvée dans la photo (corrélation masquée, échelle et translation), le modèle est rendu sous la pose de la
référence et posé sur le masque du sujet (échelle et translation qui maximisent le recouvrement), et l'on mesure
la part de la silhouette du modèle qui tombe, dans la photo, hors du sujet : brute, au-delà d'une frange de
contour (`FRANGE_RELATIVE`), et COPIÉE de la photo — là où la couleur du modèle (corrigée du gain de lumière
mesuré sur le sujet) est plus proche de ce que la photo montre à cet endroit que de la couleur du sujet le plus
proche. Un bourrelet de silhouette prend la couleur du sujet ; un voisin modélisé prend celle du voisin. Des
masques d'instances (`autres`, fournis par un segmenteur) donnent en plus la part posée sur un autre sujet.

Un instrument qui ne peut pas conclure le DIT : chaque section porte `mesurable` et, sinon, son `motif` (pas
d'ancres, vision indisponible, juge non discriminant, photo non retrouvée…), jamais un succès par défaut.

CLI : `python -m juge_3d.identite MODELE [--reference R] [--identite identite.json] [--ancre A ...] [--temoin T
...] [--fidelite rapport.json] [--photo P] [--exemplaires N] [--vision] [--sortie DOSSIER]` ;
`python -m juge_3d.identite --etude-biais DOSSIER` rejoue l'étude du biais de médium sur des formes construites.
"""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from juge_3d import pose_reference
from juge_3d import rendu as rendu_3d

SCHEMA = "aurora.juge-3d.identite.v1"

# ------------------------------------------------------------------------------------------- reconnaissance
RESOLUTION_VUE = 512             # côté des rendus soumis à la vision : la taille des ancres du dossier (≈ 360 à
#                                  630 px mesurés le 21/11/2026 sur les retenues d'un personnage nommé)
PAS_DE_VUE_DEG = 360.0 / pose_reference.TOUR   # 15° : les voisines de la vue de référence sur la grille de pose
VUES_IDENTITE = 3                # la vue de la référence et ses deux voisines : l'identité ne tient pas à un angle
TEMOINS_MAX = 2                  # témoins soumis par vue : le coût (3 votes de vision par paire) reste borné
LUMIERE_AMBIANTE = 0.35          # éclairage de présentation, pas une mesure : modelé lisible, aucun noir ; la
#                                  décision ne dépend que de taux relatifs vus sous le même éclairage
NIVEAUX_APLAT = 8                # changement de médium connu du contrôle positif : 8 aplats de couleur…
TRAIT_APLAT_PX = 2               # …cernés d'un trait de 2 px à 512 (l'épaisseur d'un trait de dessin réduit)
GRIS_INCONNU = 0.5               # couleur de présentation d'un pixel dont l'albédo est inconnu (rapporté)

# ------------------------------------------------------------------------------------------- voisins
PART_SUJET = 0.25                # définition provisoire : un amas (ou une silhouette) d'au moins le quart de
#                                  l'aire du principal compte comme un sujet. Un exemplaire en plus a une aire du
#                                  même ordre que le sujet ; un accessoire détaché ou un débris, une petite
#                                  fraction. À étalonner sur des livraisons à plusieurs exemplaires.
POINTS_DE_SURFACE = 200_000      # comme `solidite` : points répartis à l'aire, au moins un par face
VOISINS_PAR_POINT = 12           # plus proches voisins examinés par point pour trouver un contact entre amas
RESOLUTION_SILHOUETTES = 384
FERMETURE_PX = 1                 # deux silhouettes séparées par moins de 2 px (0,5 % de la taille à 384) n'en font
#                                  qu'une : une fente de soupe de triangles, plus fine qu'un pixel, n'est pas un écart
COTE_PHOTO = 512                 # plus grand côté de la photo pour la mesure du voisinage
COTE_RECALAGE = 256              # plus grand côté de la photo pour la recherche grossière de la référence
ECHELLES_RECALAGE = np.geomspace(1.0 / 3.0, 3.0, 49)   # rapport taille référence / taille photo cherché
RECALAGE_MINIMAL = 0.8           # corrélation masquée sous laquelle la référence n'est pas retrouvée dans la photo
FRANGE_RELATIVE = 0.02           # définition : 2 % de la taille du sujet, l'ordre de l'erreur de contour laissée
#                                  par une pose affinée (pas final 0,94° : un point au bord se déplace de
#                                  sin(0,94°) ≈ 1,6 % du rayon) et par le détourage
EROSION_GAIN_PX = 2              # le gain de lumière se lit à l'intérieur du sujet, loin des bords mêlés

Vote = Callable[..., Any]
Compter = Callable[[str, str], Any]


# ===================================================================================== outils d'image

def _lire_rgba(source: str | Path | np.ndarray) -> np.ndarray:
    """Image → tableau uint8 RGBA (alpha plein si l'image n'en a pas), orientation EXIF appliquée."""
    if isinstance(source, np.ndarray):
        tableau = np.asarray(source)
        if tableau.dtype != np.uint8:
            tableau = np.clip(np.rint(tableau * 255.0), 0, 255).astype(np.uint8)
        if tableau.ndim == 2:
            tableau = np.stack([tableau] * 3 + [np.full_like(tableau, 255)], axis=-1)
        if tableau.shape[2] == 3:
            tableau = np.concatenate([tableau, np.full(tableau.shape[:2] + (1,), 255, np.uint8)], axis=-1)
        return tableau
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = None
    with Image.open(source) as im:
        return np.asarray(ImageOps.exif_transpose(im).convert("RGBA"))


def _ecrire_png(tableau: np.ndarray, chemin: Path) -> str:
    from PIL import Image

    chemin.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.asarray(tableau, dtype=np.uint8)).save(chemin)
    return str(chemin)


def _reduire(image: np.ndarray, cote: int) -> np.ndarray:
    """Réduction en moyenne de surface au plus grand côté `cote` (jamais d'agrandissement)."""
    import cv2

    h, w = image.shape[:2]
    f = min(1.0, cote / float(max(h, w)))
    if f >= 1.0:
        return image.copy()
    return cv2.resize(image, (max(1, round(w * f)), max(1, round(h * f))), interpolation=cv2.INTER_AREA)


# ===================================================================================== caméras et rendus

def _position(verticale: str, azimut: float, hauteur: float) -> np.ndarray:
    """Direction de caméra dans la convention de `pose_reference.positions_candidates`."""
    haut = pose_reference.VERTICALES[verticale]
    avant = np.array([0.0, 0.0, 1.0]) if verticale == "Y" else np.array([0.0, -1.0, 0.0])
    cote = np.cross(haut, avant)
    a, e = np.radians(azimut), np.radians(hauteur)
    return np.cos(e) * (np.cos(a) * avant + np.sin(a) * cote) + np.sin(e) * haut


def pose_de_depart(fidelite: dict[str, Any] | str | Path | None) -> dict[str, Any]:
    """Caméra de la référence : celle que l'instrument de fidélité a retrouvée, sinon la face glTF.

    Rend {verticale, azimut_deg, hauteur_deg, roulis_deg, distance_relative, origine}.
    """
    rapport = fidelite
    if isinstance(fidelite, (str, Path)):
        try:
            rapport = json.loads(Path(fidelite).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rapport = None
    if isinstance(rapport, dict) and isinstance(rapport.get("instruments"), dict):
        rapport = rapport["instruments"].get("fidelite")
    pose = rapport.get("pose") if isinstance(rapport, dict) and rapport.get("mesurable") is not False else None
    if isinstance(pose, dict) and pose.get("verticale") in pose_reference.VERTICALES \
            and isinstance(pose.get("azimut_deg"), (int, float)):
        distance = pose.get("distance_relative")
        if distance is None and float(pose.get("force_perspective") or 0.0) > 1e-9:
            distance = 1.0 / float(pose["force_perspective"])
        return {"verticale": pose["verticale"], "azimut_deg": float(pose["azimut_deg"]),
                "hauteur_deg": float(pose.get("hauteur_deg") or 0.0), "roulis_deg": float(pose.get("roulis_deg") or 0.0),
                "distance_relative": None if distance is None else float(distance),
                "origine": "pose retrouvée par l'instrument de fidélité"}
    return {"verticale": "Y", "azimut_deg": 0.0, "hauteur_deg": 0.0, "roulis_deg": 0.0, "distance_relative": None,
            "origine": "face glTF (caméra sur +Z, Y en haut) : aucune pose de fidélité fournie"}


def _rendre(modele: rendu_3d.ModeleTexture, pose: dict[str, Any], resolution: int,
            decalage_azimut: float = 0.0) -> rendu_3d.Rendu:
    position = _position(pose["verticale"], pose["azimut_deg"] + decalage_azimut, pose["hauteur_deg"])
    return rendu_3d.rendre(modele, position, pose["verticale"], resolution, pose.get("distance_relative"),
                           pose.get("roulis_deg") or 0.0)


def image_presentee(vue: rendu_3d.Rendu) -> np.ndarray:
    """Rendu de mesure → image RGBA présentable à la vision : albédo éclairé de face (lumière ambiante plus un
    terme de Lambert dans l'axe du regard, sans ombre portée), sRGB, fond transparent."""
    h, w = vue.couverture.shape
    sortie = np.zeros((h, w, 4), dtype=np.uint8)
    if not vue.mesurable:
        return sortie
    regard = np.asarray(vue.camera["regard"], dtype=np.float64)
    couvert = vue.couverture
    albedo = np.where(vue.albedo_connu[..., None], np.nan_to_num(vue.albedo, nan=GRIS_INCONNU), GRIS_INCONNU)
    lambert = np.abs(np.nan_to_num(vue.normale) @ regard)
    lumiere = LUMIERE_AMBIANTE + (1.0 - LUMIERE_AMBIANTE) * lambert
    srgb = rendu_3d.lineaire_vers_srgb(np.clip(albedo * lumiere[..., None], 0.0, 1.0))
    sortie[couvert, :3] = np.rint(srgb[couvert] * 255.0)
    sortie[couvert, 3] = 255
    return sortie


def changer_de_medium(image: np.ndarray) -> np.ndarray:
    """Le changement de médium CONNU du contrôle positif : `NIVEAUX_APLAT` aplats (coupe médiane des couleurs du
    sujet) cernés d'un trait noir de `TRAIT_APLAT_PX` aux frontières d'aplats et au contour. Même individu par
    construction : seule la manière de le montrer change."""
    from PIL import Image
    from scipy import ndimage

    rgba = _lire_rgba(image)
    couvert = rgba[..., 3] > 127
    sortie = np.zeros_like(rgba)
    if not couvert.any():
        return sortie
    pixels = rgba[couvert][:, :3]
    bande = Image.fromarray(pixels[None, :, :], "RGB").quantize(colors=NIVEAUX_APLAT, method=Image.Quantize.MEDIANCUT)
    palette = np.asarray(bande.getpalette()[: 3 * NIVEAUX_APLAT], dtype=np.uint8).reshape(-1, 3)
    indice = np.asarray(bande)[0]
    etiquette = np.full(couvert.shape, -1, dtype=np.int64)
    etiquette[couvert] = indice
    sortie[couvert, :3] = palette[np.clip(indice, 0, len(palette) - 1)]
    sortie[couvert, 3] = 255
    frontiere = np.zeros(couvert.shape, dtype=bool)
    frontiere[:, 1:] |= etiquette[:, 1:] != etiquette[:, :-1]
    frontiere[1:, :] |= etiquette[1:, :] != etiquette[:-1, :]
    frontiere = ndimage.binary_dilation(frontiere, iterations=max(1, TRAIT_APLAT_PX // 2))
    contour = couvert & ~ndimage.binary_erosion(couvert, iterations=TRAIT_APLAT_PX)
    trait = (frontiere & ndimage.binary_dilation(couvert, iterations=TRAIT_APLAT_PX)) | contour
    sortie[trait, :3] = 0
    sortie[trait, 3] = 255
    return sortie


# ===================================================================================== votes

def _voter(meme_individu: Vote, a: str, b: str, nature: str) -> dict[str, Any]:
    """Un vote « même individu » par la MÊME épreuve que celle qui a validé les ancres."""
    import identite_visuelle

    epreuve = identite_visuelle._epreuve_des_ancres(meme_individu, [a, b], ["a", "b"], nature)
    return {"a": a, "b": b, "decision": epreuve.get("decision"), "motif": epreuve.get("motif"),
            "votes": epreuve.get("votes") or []}


def _famille(paires: list[dict[str, Any]]) -> dict[str, Any]:
    """Compte d'une famille de paires. Une abstention (juge en panne, « je ne sais pas ») ne rejoint aucun camp,
    et la famille n'a tranché que si les abstentions sont au plus la moitié des paires."""
    n = len(paires)
    meme = sum(1 for p in paires if p["decision"] is True)
    differents = sum(1 for p in paires if p["decision"] is False)
    abstentions = n - meme - differents
    return {"paires": n, "meme_individu": meme, "individus_differents": differents, "abstentions": abstentions,
            "taux_meme_individu": round(meme / n, 6) if n else None,
            "tranche": bool(n) and 2 * abstentions <= n, "detail": paires}


def reconnaissance_corrigee(p: float, s: float, f: float | None) -> tuple[float | None, str, str | None]:
    """Taux corrigé (p − f) / (s − f), borné à [0, 1] ; f absent : p / s. Rend (valeur, méthode, motif)."""
    if f is None:
        if not s > 0:
            return None, "sans_temoins", ("le juge ne reconnaît pas un même individu d'un médium à l'autre "
                                          "(contrôle positif à %.3g) : il ne peut pas juger un rendu" % s)
        return float(min(1.0, max(0.0, p / s))), "sans_temoins", None
    if not s - f > 0:
        return None, "corrigee_par_les_temoins", (
            "le juge ne sépare pas un même individu d'un étranger sous ce changement de médium (contrôle positif "
            "%.3g, fausses alarmes %.3g) : il ne peut pas conclure" % (s, f))
    return float(min(1.0, max(0.0, (p - f) / (s - f)))), "corrigee_par_les_temoins", None


def _accepte_votes(fonction: Callable) -> bool:
    try:
        parametres = inspect.signature(fonction).parameters
    except (TypeError, ValueError):
        return False
    return "votes" in parametres or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parametres.values())


# ===================================================================================== dossier d'identité

def lire_dossier(identite: str | Path | dict | None, sujet: int | None = None) -> dict[str, Any]:
    """Ancres, nature, témoins et état d'un sujet du dossier `aurora.identite-visuelle.v1` (fichier `identite.json`
    du journal ou dictionnaire). `sujet` : son index ; par défaut le premier sujet établi."""
    if identite is None:
        return {"lu": False, "motif": "aucun dossier d'identité fourni"}
    dossier = identite
    if not isinstance(identite, dict):
        try:
            dossier = json.loads(Path(identite).read_text(encoding="utf-8"))
        except (OSError, ValueError) as erreur:
            return {"lu": False, "motif": "dossier d'identité illisible : %s: %s" % (type(erreur).__name__, erreur)}
    sujets = [s for s in dossier.get("sujets") or [] if isinstance(s, dict)]
    if not sujets:
        return {"lu": False, "motif": "le dossier d'identité ne porte aucun sujet"}
    choisi = next((s for s in sujets if s.get("index") == sujet), None) if sujet is not None else \
        next((s for s in sujets if s.get("etabli")), sujets[0])
    if choisi is None:
        return {"lu": False, "motif": "sujet %s absent du dossier d'identité" % sujet}
    nom = choisi.get("nom")
    temoins = []
    par_sujet = ((dossier.get("journal") or {}).get("temoins") or {}).get("par_sujet") or {}
    for t in (par_sujet.get(nom) or {}).get("retenus") or []:
        if isinstance(t, dict) and t.get("chemin"):
            temoins.append({"chemin": t["chemin"], "domaine": t.get("domaine")})
    return {"lu": True, "index": choisi.get("index"), "etabli": bool(choisi.get("etabli")),
            "categorie": bool(choisi.get("categorie")), "raison": choisi.get("raison"),
            "nature": choisi.get("nature_en") or "subject", "ancres": list(choisi.get("ancres") or []),
            "epreuve_des_ancres": choisi.get("epreuve_des_ancres"), "temoins": temoins}


def _choisir_temoins(temoins: Sequence[dict | str], maximum: int) -> list[str]:
    """Au plus `maximum` témoins lisibles, un par domaine d'abord (des sources indépendantes)."""
    lus = [t if isinstance(t, dict) else {"chemin": t, "domaine": None} for t in temoins]
    lus = [t for t in lus if t.get("chemin") and Path(t["chemin"]).is_file()]
    choisis, domaines = [], set()
    for t in lus:
        if t.get("domaine") not in domaines or t.get("domaine") is None:
            choisis.append(t["chemin"])
            domaines.add(t.get("domaine"))
        if len(choisis) >= maximum:
            return choisis
    for t in lus:
        if t["chemin"] not in choisis and len(choisis) < maximum:
            choisis.append(t["chemin"])
    return choisis


# ===================================================================================== reconnaissance

def mesurer_reconnaissance(modele: rendu_3d.ModeleTexture, dossier: Path, *, ancres: Sequence[str],
                           nature: str, meme_individu: Vote | None, temoins: Sequence[str] = (),
                           pose: dict[str, Any] | None = None, reference: str | Path | None = None,
                           vues: int = VUES_IDENTITE) -> dict[str, Any]:
    """Section `reconnaissance` : le modèle livré, rendu sous les vues de la référence, est-il le même individu
    que les ancres pour le juge qui a validé les ancres ? Voir le docstring du module."""
    rapport: dict[str, Any] = {"nature": nature, "ancres": list(ancres), "temoins": list(temoins), "limites": []}
    ancres = [a for a in ancres if a and Path(a).is_file()]
    if not ancres:
        rapport.update({"mesurable": False, "motif": "aucune ancre d'identité lisible : rien à quoi comparer le modèle"})
        return rapport
    pose = pose or pose_de_depart(None)
    rapport["pose"] = pose
    decalages = [0.0] + [s * k * PAS_DE_VUE_DEG for k in range(1, vues) for s in (-1.0, 1.0)][: max(0, vues - 1)]
    rendus, aplats, infos = [], [], []
    for k, d in enumerate(decalages):
        vue = _rendre(modele, pose, RESOLUTION_VUE, d)
        if not vue.mesurable:
            infos.append({"decalage_azimut_deg": d, "mesurable": False, "limites": list(vue.limites)})
            continue
        image = image_presentee(vue)
        rendus.append(_ecrire_png(image, dossier / "vues" / ("vue_%d.png" % k)))
        aplats.append(_ecrire_png(changer_de_medium(image), dossier / "vues" / ("vue_%d_aplats.png" % k)))
        meta = vue.metadonnees()
        infos.append({"decalage_azimut_deg": d, "mesurable": True, "image": rendus[-1], "aplats": aplats[-1],
                      "part_albedo_connu": meta["part_albedo_connu"], "source_albedo": meta["source_albedo"]})
    rapport["vues"] = infos
    if not rendus:
        rapport.update({"mesurable": False, "motif": "aucune vue du modèle n'a pu être rendue"})
        return rapport
    k = len(rendus)
    rapport["paires_prevues"] = {"ancres": k * len(ancres), "sensibilite_medium": k * max(1, k - 1),
                                 "temoins": k * len(temoins),
                                 "reference": len(ancres) if reference is not None and Path(reference).is_file() else 0}
    # chaque paire coûte VOTES_MEME_INDIVIDU appels de vision au juge de production
    import identite_visuelle

    rapport["appels_de_vision_prevus"] = identite_visuelle.VOTES_MEME_INDIVIDU * sum(rapport["paires_prevues"].values())
    if meme_individu is None:
        rapport.update({"mesurable": False, "motif": "aucun juge « même individu » fourni (vision indisponible) : "
                                                     "la reconnaissance ne se mesure pas (vues rendues, aucun vote)"})
        return rapport
    familles: dict[str, list[dict[str, Any]]] = {"ancres": [], "sensibilite_medium": [], "temoins": []}
    for k, r in enumerate(rendus):
        for a in ancres:
            familles["ancres"].append(_voter(meme_individu, r, a, nature))
        # Contrôle positif : chaque rendu contre chaque AUTRE vue changée de médium (la sienne s'il est seul).
        for j in [j for j in range(len(rendus)) if j != k] or [k]:
            familles["sensibilite_medium"].append(_voter(meme_individu, r, aplats[j], nature))
        for t in temoins:
            familles["temoins"].append(_voter(meme_individu, r, t, nature))
    if reference is not None and Path(reference).is_file():
        familles["reference"] = [_voter(meme_individu, str(reference), a, nature) for a in ancres]
    comptes = {nom: _famille(p) for nom, p in familles.items() if p}
    rapport["familles"] = comptes
    a, s = comptes["ancres"], comptes["sensibilite_medium"]
    rapport["taux_meme_individu"] = a["taux_meme_individu"]
    rapport["sensibilite_medium"] = s["taux_meme_individu"]
    t = comptes.get("temoins")
    rapport["temoins_mesures"] = bool(t and t["tranche"])
    rapport["fausses_alarmes"] = t["taux_meme_individu"] if t else None
    if "reference" in comptes:
        # La référence est dans le médium des ancres : ce que le juge perd en passant au rendu.
        ref = comptes["reference"]["taux_meme_individu"]
        rapport["perte_au_rendu"] = None if ref is None else round(ref - a["taux_meme_individu"], 6)
    for nom in ("ancres", "sensibilite_medium"):
        if not comptes[nom]["tranche"]:
            rapport.update({"mesurable": False, "motif": "le juge n'a pas tranché sur la famille « %s » (%d abstentions "
                                                         "sur %d paires) : la reconnaissance ne se mesure pas"
                                                         % (nom, comptes[nom]["abstentions"], comptes[nom]["paires"])})
            return rapport
    if t and not t["tranche"]:
        rapport["limites"].append("témoins sans décision (%d abstentions sur %d) : fausses alarmes non mesurées"
                                  % (t["abstentions"], t["paires"]))
    if not temoins:
        rapport["limites"].append("aucun témoin d'un autre individu : fausses alarmes non mesurées, un juge qui dit "
                                  "« même » à tout n'est pas détecté")
    valeur, methode, motif = reconnaissance_corrigee(
        float(a["taux_meme_individu"]), float(s["taux_meme_individu"]),
        float(t["taux_meme_individu"]) if rapport["temoins_mesures"] else None)
    rapport["methode"] = methode
    if motif:
        rapport.update({"mesurable": False, "motif": motif, "valeur": None})
        return rapport
    rapport.update({"mesurable": True, "valeur": round(valeur, 6)})
    return rapport


# ===================================================================================== voisins : comptes

def compter_amas(modele: rendu_3d.ModeleTexture) -> dict[str, Any]:
    """Amas de surfaces qui se touchent, après soudure, et ceux qui comptent comme sujets (`PART_SUJET`)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    from juge_3d import maillage as lecture
    from juge_3d import solidite

    m = lecture.souder(modele.maillage())
    if len(m.faces) == 0:
        return {"mesurable": False, "motif": "aucun triangle dans le modèle"}
    n, f = len(m.sommets), m.faces
    graphe = coo_matrix((np.ones(3 * len(f), dtype=np.int8), (f.reshape(-1), f[:, [1, 2, 0]].reshape(-1))),
                        shape=(n, n))
    _, etiquette = connected_components(graphe, directed=False)
    _, composante_face = np.unique(etiquette[f[:, 0]], return_inverse=True)
    composante_face = composante_face.reshape(-1)
    aire_face = lecture.aires(m)
    nombre = int(composante_face.max()) + 1
    aire_comp = np.bincount(composante_face, weights=aire_face, minlength=nombre)
    total = float(aire_comp.sum())
    if not total > 0:
        return {"mesurable": False, "motif": "aire de surface nulle"}
    diagonale = float(np.linalg.norm(np.ptp(m.sommets, axis=0)))
    par_face = np.maximum(1, np.ceil(aire_face / total * POINTS_DE_SURFACE)).astype(np.int64)
    face, points = solidite._points_sur_faces(m.triangles, par_face)
    pas = float(np.sqrt(total / len(points)))
    contact = max(solidite.CONTACT_RELATIF * diagonale, 2.0 * pas)
    comp_point = composante_face[face]
    paires = np.zeros((0, 2), dtype=np.int64)
    if nombre > 1:
        distance, voisin = cKDTree(points).query(points, k=min(VOISINS_PAR_POINT, len(points)),
                                                 distance_upper_bound=contact, workers=4)
        valide = np.isfinite(distance)
        source = np.broadcast_to(np.arange(len(points))[:, None], voisin.shape)[valide]
        cible = voisin[valide]
        differents = comp_point[source] != comp_point[cible]
        paires = np.unique(np.stack([comp_point[source][differents], comp_point[cible][differents]], axis=1), axis=0)
    liens = coo_matrix((np.ones(len(paires), dtype=np.int8), (paires[:, 0], paires[:, 1])), shape=(nombre, nombre))
    nombre_amas, amas_comp = connected_components(liens, directed=False)
    aire_amas = np.bincount(amas_comp, weights=aire_comp, minlength=nombre_amas)
    ordre = np.argsort(-aire_amas)
    rapport_au_principal = aire_amas[ordre] / float(aire_amas[ordre[0]])
    sujets = int((rapport_au_principal >= PART_SUJET).sum())
    return {"mesurable": True, "composantes": int(nombre), "amas": int(nombre_amas), "sujets": sujets,
            "contact_relatif": round(contact / diagonale, 6) if diagonale > 0 else None,
            "parts_d_aire": [round(float(v), 6) for v in (aire_amas[ordre] / total)[:10]],
            "rapports_au_principal": [round(float(v), 6) for v in rapport_au_principal[:10]]}


_DIRECTIONS = (("+X", [1.0, 0.0, 0.0], "Y"), ("-X", [-1.0, 0.0, 0.0], "Y"), ("+Z", [0.0, 0.0, 1.0], "Y"),
               ("-Z", [0.0, 0.0, -1.0], "Y"), ("+Y", [0.0, 1.0, 0.0], "Z"), ("-Y", [0.0, -1.0, 0.0], "Z"))


def compter_silhouettes(modele: rendu_3d.ModeleTexture, resolution: int = RESOLUTION_SILHOUETTES) -> dict[str, Any]:
    """Silhouettes séparées sous les six caméras des axes ; le plus grand compte de sujets (`PART_SUJET`)."""
    from scipy import ndimage

    vues = {}
    for nom, position, verticale in _DIRECTIONS:
        vue = rendu_3d.rendre(modele, position, verticale, resolution)
        if not vue.mesurable:
            vues[nom] = {"mesurable": False}
            continue
        couverture = ndimage.binary_closing(np.pad(vue.couverture, FERMETURE_PX), iterations=FERMETURE_PX)
        etiquettes, n = ndimage.label(couverture, structure=np.ones((3, 3), dtype=bool))
        aires = np.sort(np.bincount(etiquettes.reshape(-1))[1:])[::-1].astype(np.float64)
        rapports = aires / aires[0] if len(aires) else aires
        vues[nom] = {"mesurable": True, "silhouettes": int(n), "sujets": int((rapports >= PART_SUJET).sum()),
                     "rapports_au_principal": [round(float(v), 6) for v in rapports[:6]]}
    comptes = [v["sujets"] for v in vues.values() if v.get("mesurable")]
    if not comptes:
        return {"mesurable": False, "motif": "aucune vue rendue", "vues": vues}
    meilleure = max((k for k, v in vues.items() if v.get("mesurable")), key=lambda k: vues[k]["sujets"])
    return {"mesurable": True, "sujets": int(max(comptes)), "vue_du_compte": meilleure, "vues": vues}


def _lire_nombre(valeur: Any) -> int | None:
    if isinstance(valeur, dict):
        valeur = valeur.get("nombre", valeur.get("count"))
    if isinstance(valeur, bool) or valeur is None:
        return None
    try:
        n = int(valeur)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 and n == float(valeur) else None


def compter_par_la_vision(compter: Compter | None, images: Sequence[str], nature: str) -> dict[str, Any]:
    """Médiane des comptes de la vision sur les rendus de vue ; une panne ou une réponse illisible s'abstient."""
    if compter is None:
        return {"mesurable": False, "motif": "aucune fonction de compte fournie (vision indisponible)"}
    reponses = []
    for chemin in images:
        try:
            brut = compter(chemin, nature)
            reponses.append({"image": chemin, "nombre": _lire_nombre(brut)})
        except Exception as erreur:  # noqa: BLE001 - une panne de la vision est une abstention, rapportée
            reponses.append({"image": chemin, "nombre": None, "erreur": "%s: %s" % (type(erreur).__name__, erreur)})
    nombres = [r["nombre"] for r in reponses if r["nombre"] is not None]
    if 2 * len(nombres) <= len(reponses) or not nombres:
        return {"mesurable": False, "motif": "la vision n'a pas compté sur la majorité des vues", "reponses": reponses}
    return {"mesurable": True, "sujets": int(round(statistics.median(nombres))), "reponses": reponses}


_QUESTION_COMPTE = (
    "How many distinct, separate {nature} individuals are shown in this image? Count each separate person, "
    "character, animal or object of that kind once; parts or accessories of one individual are not separate.\n"
    'Reply STRICTLY in JSON: {{"nombre": <integer> | null}} (null if you cannot tell).')


def compter_par_defaut(chemin: str, nature: str) -> int | None:
    """Compte par la vision locale, comme les votes d'identité (`identite_visuelle._demander_vision`, délai
    chaud : appelé après les votes qui ont chargé le modèle). Production seulement : jamais dans les tests."""
    import identite_visuelle
    from PIL import Image

    with Image.open(chemin) as im:
        plat = identite_visuelle.sur_blanc(im)
    cible = Path(chemin).with_name(Path(chemin).stem + "_blanc.png")
    plat.save(cible)
    reponse = identite_visuelle._demander_vision([str(cible)], _QUESTION_COMPTE.format(nature=nature or "subject"),
                                                 identite_visuelle.DELAI_VISION_CHAUD_S)
    return _lire_nombre(reponse)


# ===================================================================================== voisins : photo

def retrouver_dans_la_photo(reference: np.ndarray, photo: np.ndarray) -> dict[str, Any]:
    """Où la référence détourée se trouve-t-elle dans la photo d'entrée ? Échelle et translation par corrélation
    normalisée masquée par l'alpha, en luminance : grossière sur une grille d'échelles, puis affinée.

    Rend {retrouvee, echelle (px photo par px référence), decalage [x, y] (px photo du coin de la référence),
    correlation}. La photo a pu être restaurée (netteté, exposition) avant détourage : la corrélation normalisée
    ignore un gain et un décalage de lumière.
    """
    import cv2

    alpha = reference[..., 3] > 127
    if not alpha.any():
        return {"retrouvee": False, "motif": "référence sans silhouette"}
    lignes, colonnes = np.nonzero(alpha)
    y0, y1, x0, x1 = lignes.min(), lignes.max() + 1, colonnes.min(), colonnes.max() + 1
    lum_ref = cv2.cvtColor(np.ascontiguousarray(reference[y0:y1, x0:x1, :3]), cv2.COLOR_RGB2GRAY).astype(np.float32)
    masque_ref = alpha[y0:y1, x0:x1].astype(np.float32)
    lum_photo = cv2.cvtColor(np.ascontiguousarray(photo[..., :3]), cv2.COLOR_RGB2GRAY).astype(np.float32)

    def essayer(f_photo: float, echelle: float, autour: tuple[float, float] | None = None, rayon: int = 0):
        """f_photo : réduction de la photo ; echelle : px photo pleine résolution par px référence."""
        hp, wp = lum_photo.shape
        image = cv2.resize(lum_photo, (max(1, round(wp * f_photo)), max(1, round(hp * f_photo))),
                           interpolation=cv2.INTER_AREA)
        k = echelle * f_photo
        hr, wr = round(lum_ref.shape[0] * k), round(lum_ref.shape[1] * k)
        if hr < 8 or wr < 8 or hr > image.shape[0] or wr > image.shape[1]:
            return None
        gabarit = cv2.resize(lum_ref, (wr, hr), interpolation=cv2.INTER_AREA)
        masque = (cv2.resize(masque_ref, (wr, hr), interpolation=cv2.INTER_AREA) > 0.5).astype(np.float32)
        if masque.sum() < 32:
            return None
        decoupe, ox, oy = image, 0, 0
        if autour is not None:
            cx, cy = round(autour[0] * f_photo), round(autour[1] * f_photo)
            ox, oy = max(0, cx - rayon), max(0, cy - rayon)
            decoupe = image[oy:min(image.shape[0], cy + rayon + hr), ox:min(image.shape[1], cx + rayon + wr)]
            if decoupe.shape[0] < hr or decoupe.shape[1] < wr:
                return None
        carte = cv2.matchTemplate(decoupe, gabarit, cv2.TM_CCOEFF_NORMED, mask=masque)
        carte = np.where(np.isfinite(carte), carte, -1.0)
        iy, ix = np.unravel_index(int(np.argmax(carte)), carte.shape)
        return float(carte[iy, ix]), ((ix + ox) / f_photo, (iy + oy) / f_photo)

    f_grossier = min(1.0, COTE_RECALAGE / float(max(lum_photo.shape)))
    meilleur = None
    for e in ECHELLES_RECALAGE:
        r = essayer(f_grossier, float(e))
        if r is not None and (meilleur is None or r[0] > meilleur[0]):
            meilleur = (r[0], float(e), r[1])
    if meilleur is None:
        return {"retrouvee": False, "motif": "la référence ne tient dans la photo à aucune échelle essayée"}
    # Affinage à double résolution autour de la lecture grossière : les corrélations de deux résolutions ne se
    # comparent pas (la plus fine voit plus de détail), la meilleure lecture fine remplace donc la grossière.
    # Chaque échelle essayée garde le CENTRE de la lecture précédente (changer d'échelle autour du coin déplacerait
    # le sujet hors de la fenêtre cherchée) ; deux passes : ±2 pas de la grille grossière, puis ±1/4 de pas.
    f_fin = min(1.0, 2.0 * COTE_RECALAGE / float(max(lum_photo.shape)))
    pas = float(ECHELLES_RECALAGE[1] / ECHELLES_RECALAGE[0])
    demi = 0.5 * np.array([lum_ref.shape[1], lum_ref.shape[0]], dtype=np.float64)
    fin, courant = None, meilleur
    for etendue, nombre in ((2.0, 17), (0.25, 9)):
        centre = np.asarray(courant[2]) + demi * courant[1]
        for e in courant[1] * pas ** np.linspace(-etendue, etendue, nombre):
            coin = centre - demi * e
            r = essayer(f_fin, float(e), (float(coin[0]), float(coin[1])),
                        rayon=max(4, round(f_fin * (1.0 / f_grossier + 0.5 * etendue * (pas - 1.0) * demi.max() * e))))
            if r is not None and (fin is None or r[0] > fin[0]):
                fin = (r[0], float(e), r[1])
        courant = fin or courant
    correlation, echelle, (dx, dy) = fin or meilleur
    sortie = {"retrouvee": correlation >= RECALAGE_MINIMAL, "correlation": round(correlation, 6),
              "echelle": round(echelle, 6), "decalage": [round(dx - x0 * echelle, 3), round(dy - y0 * echelle, 3)]}
    # Contraste au contour : le bord d'un sujet détouré est une frontière de la photo. Rapporté (un sujet en
    # aplats sur un fond uni laisse l'échelle ambiguë sous une corrélation masquée : ce rapport le révèle).
    try:
        from scipy import ndimage

        lum = cv2.resize(lum_photo, (max(1, round(lum_photo.shape[1] * f_fin)), max(1, round(lum_photo.shape[0] * f_fin))),
                         interpolation=cv2.INTER_AREA)
        gradient = np.hypot(ndimage.sobel(lum, 0), ndimage.sobel(lum, 1))
        k = echelle * f_fin
        masque = cv2.resize(masque_ref, (max(1, round(masque_ref.shape[1] * k)), max(1, round(masque_ref.shape[0] * k))),
                            interpolation=cv2.INTER_AREA) > 0.5
        bord = masque & ~ndimage.binary_erosion(masque)
        ly, lx = np.nonzero(bord)
        ly, lx = ly + round(dy * f_fin), lx + round(dx * f_fin)
        dedans = (ly >= 0) & (ly < lum.shape[0]) & (lx >= 0) & (lx < lum.shape[1])
        if dedans.any() and gradient.mean() > 0:
            sortie["contraste_au_contour"] = round(float(gradient[ly[dedans], lx[dedans]].mean() / gradient.mean()), 4)
    except Exception:  # noqa: BLE001 - une mesure de contrôle en panne n'empêche pas le recalage
        pass
    if not sortie["retrouvee"]:
        sortie["motif"] = ("référence non retrouvée dans la photo (corrélation %.3g < %.3g) : le masque du sujet ne "
                           "se pose pas sur la photo" % (correlation, RECALAGE_MINIMAL))
    return sortie


def _poser(source: np.ndarray, matrice: np.ndarray, forme: tuple[int, int], lineaire: bool = True) -> np.ndarray:
    import cv2

    return cv2.warpAffine(np.ascontiguousarray(source, dtype=np.float32), matrice, (forme[1], forme[0]),
                          flags=cv2.INTER_LINEAR if lineaire else cv2.INTER_NEAREST, borderValue=0.0)


def _matrice(echelle: float, cx: float, cy: float, x: float, y: float) -> np.ndarray:
    """Pixel du rendu → pixel de la photo : le point (cx, cy) du rendu va en (x, y), agrandi de `echelle`."""
    return np.array([[echelle, 0.0, x - echelle * cx], [0.0, echelle, y - echelle * cy]], dtype=np.float32)


def _recouvrement(m: np.ndarray, s: np.ndarray) -> float:
    union = float(np.logical_or(m, s).sum())
    return float(np.logical_and(m, s).sum()) / union if union else 0.0


def poser_le_modele(couverture: np.ndarray, sujet: np.ndarray) -> dict[str, Any]:
    """Échelle et translation qui posent la silhouette du modèle sur le masque du sujet : départ sur les boîtes
    (comme la grille de fidélité), puis recherche par motifs du meilleur recouvrement. Un voisin modélisé en plus
    ne déplace pas l'optimum : la part du sujet s'aligne sur le sujet, celle du voisin tombe à côté."""
    import cv2

    lm, cm = np.nonzero(couverture)
    ls, cs = np.nonzero(sujet)
    taille_m = float(max(np.ptp(lm), np.ptp(cm)) + 1)
    taille_s = float(max(np.ptp(ls), np.ptp(cs)) + 1)
    cx, cy = 0.5 * (cm.min() + cm.max()), 0.5 * (lm.min() + lm.max())
    source = couverture.astype(np.float32)
    # Départ global : pour chaque échelle d'une grille (de la boîte du sujet sur celle du modèle jusqu'à trois
    # fois plus, quand le modèle porte plus que le sujet), la translation qui maximise l'intersection — donc le
    # recouvrement, l'aire du modèle étant fixée à cette échelle — par corrélation sur une grille réduite.
    f = min(1.0, COTE_RECALAGE / float(max(sujet.shape)))
    s_petit = cv2.resize(sujet.astype(np.float32), (max(1, round(sujet.shape[1] * f)), max(1, round(sujet.shape[0] * f))),
                         interpolation=cv2.INTER_AREA)
    depart, meilleur_depart = None, -1.0
    for k in np.geomspace(0.7, 3.0, 13):
        e = k * taille_s / taille_m
        m_petit = cv2.resize(source, (max(2, round(source.shape[1] * e * f)), max(2, round(source.shape[0] * e * f))),
                             interpolation=cv2.INTER_AREA)
        h, w = m_petit.shape
        fond = cv2.copyMakeBorder(s_petit, h, h, w, w, cv2.BORDER_CONSTANT, value=0.0)
        carte = cv2.matchTemplate(fond, m_petit, cv2.TM_CCORR)
        iy, ix = np.unravel_index(int(np.argmax(carte)), carte.shape)
        inter = float(carte[iy, ix])
        union = float(m_petit.sum() + s_petit.sum()) - inter
        if union > 0 and inter / union > meilleur_depart:
            meilleur_depart = inter / union
            # coin (ix - w, iy - h) du modèle réduit dans la grille réduite → centre (cx, cy) dans la photo
            depart = [e, (ix - w + cx * e * f) / f, (iy - h + cy * e * f) / f]
    etat = depart or [taille_s / taille_m, 0.5 * (cs.min() + cs.max()), 0.5 * (ls.min() + ls.max())]

    def score(e: list[float]) -> float:
        return _recouvrement(_poser(source, _matrice(e[0], cx, cy, e[1], e[2]), sujet.shape) > 0.5, sujet)

    actuel = score(etat)
    pas_echelle, pas_px = 0.08, 0.04 * taille_s
    for _ in range(6):
        ameliore = True
        while ameliore:
            ameliore = False
            for i, d in ((0, pas_echelle), (0, -pas_echelle), (1, pas_px), (1, -pas_px), (2, pas_px), (2, -pas_px)):
                essai = list(etat)
                essai[i] = essai[i] * (1.0 + d) if i == 0 else essai[i] + d
                v = score(essai)
                if v > actuel + 1e-6:
                    etat, actuel, ameliore = essai, v, True
        pas_echelle, pas_px = 0.5 * pas_echelle, 0.5 * pas_px
    return {"echelle": etat[0], "centre_rendu": [cx, cy], "position": [etat[1], etat[2]],
            "recouvrement": round(actuel, 6), "matrice": _matrice(etat[0], cx, cy, etat[1], etat[2])}


def _boites_vers_masque(boites: Sequence[Sequence[float]], forme: tuple[int, int]) -> np.ndarray:
    """Boîtes [x0, y0, x1, y1] en fraction de la photo (0..1) → masque à la forme de travail."""
    h, w = forme
    masque = np.zeros(forme, dtype=bool)
    for b in boites:
        x0, y0, x1, y1 = (float(v) for v in b)
        masque[max(0, int(np.floor(y0 * h))):min(h, int(np.ceil(y1 * h))),
               max(0, int(np.floor(x0 * w))):min(w, int(np.ceil(x1 * w)))] = True
    return masque


def mesurer_dans_la_photo(modele: rendu_3d.ModeleTexture, reference: str | Path | np.ndarray,
                          photo: str | Path | np.ndarray, pose: dict[str, Any],
                          autres: Sequence[Any] | None = None, planche: Path | None = None) -> dict[str, Any]:
    """Part de la silhouette du modèle, posée sur la photo d'entrée, qui tombe sur autre chose que le sujet."""
    import cv2
    from scipy import ndimage
    from skimage.color import deltaE_ciede2000

    from juge_3d import fidelite

    ref = _lire_rgba(reference)
    if not (ref[..., 3] > 127).any() or (ref[..., 3] > 127).all():
        return {"mesurable": False, "motif": "la référence ne porte pas de masque du sujet (alpha absent ou plein)"}
    image = _lire_rgba(photo)
    recalage = retrouver_dans_la_photo(ref, image)
    rapport: dict[str, Any] = {"recalage": recalage, "pose": pose}
    if not recalage.get("retrouvee"):
        rapport.update({"mesurable": False, "motif": recalage.get("motif")})
        return rapport
    f = min(1.0, COTE_PHOTO / float(max(image.shape[:2])))
    travail = _reduire(image, COTE_PHOTO)
    forme = travail.shape[:2]
    e, (dx, dy) = recalage["echelle"] * f, (recalage["decalage"][0] * f, recalage["decalage"][1] * f)
    vers_photo = np.array([[e, 0.0, dx], [0.0, e, dy]], dtype=np.float32)
    alpha_ref = ref[..., 3].astype(np.float32) / 255.0
    if e < 1.0:   # réduction : moyenne de surface avant de poser, pour ne pas replier le contour
        alpha_ref = cv2.resize(alpha_ref, (max(1, round(alpha_ref.shape[1] * e)), max(1, round(alpha_ref.shape[0] * e))),
                               interpolation=cv2.INTER_AREA)
        vers_photo = np.array([[1.0, 0.0, dx], [0.0, 1.0, dy]], dtype=np.float32)
    sujet = _poser(alpha_ref, vers_photo, forme) > 0.5
    if sujet.sum() < 64:
        rapport.update({"mesurable": False, "motif": "masque du sujet trop petit dans la photo"})
        return rapport
    vue = _rendre(modele, pose, RESOLUTION_VUE)
    if not vue.mesurable:
        rapport.update({"mesurable": False, "motif": "le modèle ne se rend pas sous la pose de la référence"})
        return rapport
    pose_2d = poser_le_modele(vue.couverture, sujet)
    matrice = pose_2d.pop("matrice")
    modele_photo = _poser(vue.couverture.astype(np.float32), matrice, forme) > 0.5
    # Un voisin modélisé borne le recouvrement à |sujet| / (|sujet| + |voisin|) : la part du sujet couverte dit
    # si le sujet, lui, est bien posé.
    pose_2d["part_du_sujet_couverte"] = float((modele_photo & sujet).sum()) / max(int(sujet.sum()), 1)
    rapport["placement"] = {k: (round(float(v), 4) if isinstance(v, float) else v) for k, v in pose_2d.items()}
    attendu = float(vue.couverture.sum()) * pose_2d["echelle"] ** 2
    dans = int(modele_photo.sum())
    rapport["part_hors_cadre"] = round(max(0.0, 1.0 - dans / attendu), 6) if attendu > 0 else None
    if dans < 64:
        rapport.update({"mesurable": False, "motif": "la silhouette posée du modèle sort de la photo"})
        return rapport
    hors = modele_photo & ~sujet
    taille = float(max(np.ptp(np.nonzero(sujet)[0]), np.ptp(np.nonzero(sujet)[1])) + 1)
    distance = ndimage.distance_transform_edt(~sujet)
    au_dela = hors & (distance > FRANGE_RELATIVE * taille)
    # Couleur du sujet le plus proche, lue à l'intérieur (le bord du détourage mêle sujet et fond).
    interieur = ndimage.binary_erosion(sujet, iterations=EROSION_GAIN_PX)
    _, (iy, ix) = ndimage.distance_transform_edt(~(interieur if interieur.any() else sujet), return_indices=True)
    # Couleurs : albédo du modèle posé, gain de lumière mesuré sur l'intérieur commun du sujet.
    # Albédo posé en prémultiplié : un bord de silhouette n'est pas assombri par le fond vide du rendu.
    poids = vue.albedo_connu.astype(np.float32)
    albedo = np.where(vue.albedo_connu[..., None], np.nan_to_num(vue.albedo), 0.0)
    poids_photo = _poser(poids, matrice, forme)
    connu = poids_photo > 0.5
    m_lin = np.stack([_poser(albedo[..., k] * poids, matrice, forme) for k in range(3)], axis=-1) \
        / np.maximum(poids_photo, 1e-6)[..., None]
    p_lin = rendu_3d.SRGB_VERS_LINEAIRE[travail[..., :3]]
    commun = ndimage.binary_erosion(modele_photo & sujet, iterations=EROSION_GAIN_PX) & connu
    rapport.update({"pixels_modele": dans, "taille_sujet_px": int(taille),
                    "part_hors_sujet": round(float(hors.sum()) / dans, 6),
                    "part_hors_sujet_au_dela_de_la_frange": round(float(au_dela.sum()) / dans, 6)})
    rapport["copie"] = {"mesurable": False, "motif": "intérieur commun trop petit pour mesurer le gain de lumière"}
    if commun.sum() >= 16:
        gain = fidelite._gain_de_lumiere(m_lin[commun], p_lin[commun])
        cible = au_dela & connu
        if cible.any():
            m_corr = np.clip(m_lin[cible] * gain["gain"][None, :], 0.0, 1.0)
            de_photo = deltaE_ciede2000(fidelite.lineaire_vers_lab(m_corr), fidelite.lineaire_vers_lab(p_lin[cible]))
            proche = p_lin[iy[cible], ix[cible]]
            de_sujet = deltaE_ciede2000(fidelite.lineaire_vers_lab(m_corr), fidelite.lineaire_vers_lab(proche))
            copie = de_photo < de_sujet
            carte_copie = np.zeros(forme, dtype=bool)
            carte_copie[cible] = copie
            rapport["copie"] = {"mesurable": True, "part_copiee_hors_sujet": round(float(copie.sum()) / dans, 6),
                                "de_photo_median": round(float(np.median(de_photo)), 3),
                                "de_sujet_median": round(float(np.median(de_sujet)), 3),
                                "gain": [None if not d else round(float(g), 4) for g, d in zip(gain["gain"], gain["defini"])]}
        else:
            carte_copie = np.zeros(forme, dtype=bool)
            rapport["copie"] = {"mesurable": True, "part_copiee_hors_sujet": 0.0, "de_photo_median": None,
                                "de_sujet_median": None}
    else:
        carte_copie = np.zeros(forme, dtype=bool)
    if autres:
        masque_autres = np.zeros(forme, dtype=bool)
        boites = [a for a in autres if isinstance(a, (list, tuple)) and len(a) == 4
                  and all(isinstance(v, (int, float)) for v in a)]
        masque_autres |= _boites_vers_masque(boites, forme)
        for a in autres:
            if isinstance(a, (str, Path, np.ndarray)):
                m = _lire_rgba(a)
                canal = m[..., 3] if (m[..., 3] < 255).any() else m[..., :3].max(axis=-1)
                masque_autres |= cv2.resize((canal > 127).astype(np.uint8), (forme[1], forme[0]),
                                            interpolation=cv2.INTER_NEAREST).astype(bool)
        rapport["part_sur_autres"] = round(float((hors & masque_autres).sum()) / dans, 6)
    rapport["mesurable"] = True
    if planche is not None:
        vue_planche = (0.45 * travail[..., :3]).astype(np.uint8)
        contour = sujet & ~ndimage.binary_erosion(sujet, iterations=2)
        vue_planche[modele_photo & sujet] = (0.5 * travail[..., :3][modele_photo & sujet] + 0.5 * np.array([60, 120, 255])).astype(np.uint8)
        vue_planche[hors & ~au_dela] = (255, 200, 0)
        vue_planche[au_dela & ~carte_copie] = (255, 120, 0)
        vue_planche[carte_copie] = (255, 0, 0)
        vue_planche[contour] = (0, 255, 0)
        rapport["planche"] = _ecrire_png(vue_planche, planche)
    return rapport


def mesurer_voisins(modele: rendu_3d.ModeleTexture, *, attendus: int | None, nature: str = "subject",
                    compter: Compter | None = None, images_de_vue: Sequence[str] = (),
                    reference: str | Path | None = None, photo: str | Path | None = None,
                    pose: dict[str, Any] | None = None, autres: Sequence[Any] | None = None,
                    planche: Path | None = None) -> dict[str, Any]:
    """Section `voisins` : sujets distincts dans le modèle contre le nombre attendu, et part du modèle qui, dans la
    photo d'entrée, correspond à autre chose que le sujet."""
    rapport: dict[str, Any] = {"attendus": attendus, "limites": []}
    if attendus is None:
        rapport["limites"].append("nombre de sujets attendu non fourni : les comptes sont rendus sans écart")
    for nom, fonction in (("amas", lambda: compter_amas(modele)), ("silhouettes", lambda: compter_silhouettes(modele)),
                          ("vision", lambda: compter_par_la_vision(compter, images_de_vue, nature))):
        try:
            section = fonction()
        except Exception as erreur:  # noqa: BLE001 - la panne d'un compte est un résultat, rapporté
            section = {"mesurable": False, "motif": "panne : %s: %s" % (type(erreur).__name__, erreur)}
        if section.get("mesurable") and attendus is not None:
            section["ecart_au_nombre_attendu"] = int(section["sujets"]) - int(attendus)
        rapport[nom] = section
    if photo is None or reference is None:
        rapport["photo"] = {"mesurable": False, "motif": "photo d'entrée ou masque du sujet (référence détourée) non "
                                                         "fourni : le voisinage dans la photo ne se mesure pas"}
    else:
        try:
            rapport["photo"] = mesurer_dans_la_photo(modele, reference, photo, pose or pose_de_depart(None), autres,
                                                     planche)
        except Exception as erreur:  # noqa: BLE001
            rapport["photo"] = {"mesurable": False, "motif": "panne : %s: %s" % (type(erreur).__name__, erreur)}
    rapport["mesurable"] = any(isinstance(rapport[k], dict) and rapport[k].get("mesurable")
                               for k in ("amas", "silhouettes", "vision", "photo"))
    if not rapport["mesurable"]:
        rapport["motif"] = "aucun compte ni aucune mesure dans la photo n'a pu être fait"
    return rapport


# ===================================================================================== entrée

def mesurer(source: str | Path | rendu_3d.ModeleTexture, reference: str | Path | None = None, *,
            identite: str | Path | dict | None = None, sujet: int | None = None,
            ancres: Sequence[str] | None = None, temoins: Sequence[Any] | None = None, nature: str | None = None,
            meme_individu: Vote | None = None, fidelite: dict | str | Path | None = None,
            photo: str | Path | None = None, exemplaires_attendus: int | None = None,
            compter: Compter | None = None, autres: Sequence[Any] | None = None,
            dossier: str | Path | None = None, vues: int = VUES_IDENTITE,
            temoins_max: int = TEMOINS_MAX) -> dict[str, Any]:
    """Rapport de l'instrument : sections `reconnaissance` et `voisins`, chacune `mesurable` ou avec son motif.

    `identite` : dossier d'identité (`journal/identite.json`) d'où viennent ancres, nature et témoins ; `ancres`,
    `temoins`, `nature` les remplacent quand ils sont donnés (une personne photographiée : la référence détourée
    est son ancre). `meme_individu` : la fonction de vote d'`identite_visuelle` (vision injectée). `fidelite` :
    rapport de l'instrument de fidélité, dont la pose est reprise. `photo` : photo d'entrée, avec `reference`
    pour masque du sujet. `exemplaires_attendus` : sujets attendus (lecture de la demande). `compter` : compte de
    la vision. `autres` : masques ou boîtes (fractions de la photo) des autres sujets. `dossier` : où écrire les
    rendus soumis à la vision et la planche ; sans lui, un dossier temporaire, effacé après la mesure.
    """
    debut = time.monotonic()
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": None if isinstance(source, rendu_3d.ModeleTexture)
                               else str(source), "reference": None if reference is None else str(reference),
                               "photo": None if photo is None else str(photo)}
    if isinstance(source, rendu_3d.ModeleTexture):
        modele = source
    else:
        try:
            modele = rendu_3d.charger(source)
        except rendu_3d.ERREURS_DE_LECTURE as erreur:
            rapport.update({"mesurable": False, "motif": "fichier illisible : %s: %s" % (type(erreur).__name__, erreur)})
            return rapport
    if len(modele.faces) == 0:
        rapport.update({"mesurable": False, "motif": "aucun triangle dans le modèle"})
        return rapport
    rapport["limites"] = list(modele.limites)
    lu = lire_dossier(identite, sujet)
    rapport["dossier_identite"] = {k: lu.get(k) for k in ("lu", "motif", "index", "etabli", "categorie", "raison",
                                                         "epreuve_des_ancres")}
    nature = nature or lu.get("nature") or "subject"
    les_ancres = list(ancres) if ancres is not None else list(lu.get("ancres") or [])
    les_temoins = _choisir_temoins(temoins if temoins is not None else lu.get("temoins") or [], temoins_max)
    pose = pose_de_depart(fidelite)
    provisoire = None
    if dossier is None:
        provisoire = tempfile.TemporaryDirectory(prefix="aurora_identite_")
        travail = Path(provisoire.name)
    else:
        travail = Path(dossier)
        travail.mkdir(parents=True, exist_ok=True)
    try:
        if lu.get("lu") and ancres is None and not lu.get("etabli"):
            rapport["reconnaissance"] = {
                "mesurable": False, "motif": "le dossier d'identité n'établit pas l'identité du sujet (%s) : aucune ancre "
                                             "à reconnaître" % (lu.get("raison") or ("catégorie" if lu.get("categorie")
                                                                                     else "non établie"))}
        else:
            try:
                rapport["reconnaissance"] = mesurer_reconnaissance(
                    modele, travail, ancres=les_ancres, nature=nature, meme_individu=meme_individu,
                    temoins=les_temoins, pose=pose, reference=reference if photo is None else None, vues=vues)
            except Exception as erreur:  # noqa: BLE001 - la panne est un résultat, rapporté
                rapport["reconnaissance"] = {"mesurable": False,
                                             "motif": "panne : %s: %s" % (type(erreur).__name__, erreur)}
        images = [v["image"] for v in (rapport["reconnaissance"].get("vues") or []) if v.get("image")]
        if compter is not None and not images:
            for k, d in enumerate((0.0,)):
                vue = _rendre(modele, pose, RESOLUTION_VUE, d)
                if vue.mesurable:
                    images.append(_ecrire_png(image_presentee(vue), travail / "vues" / ("compte_%d.png" % k)))
        rapport["voisins"] = mesurer_voisins(modele, attendus=exemplaires_attendus, nature=nature, compter=compter,
                                             images_de_vue=images, reference=reference, photo=photo, pose=pose,
                                             autres=autres, planche=None if provisoire else travail / "voisins_planche.png")
    finally:
        if provisoire is not None:
            provisoire.cleanup()
            for section in ("reconnaissance",):
                for v in rapport.get(section, {}).get("vues") or []:
                    v["image"] = v["aplats"] = None
            rapport["limites"].append("rendus soumis à la vision non conservés (aucun dossier fourni)")
    rapport["mesurable"] = bool(rapport["reconnaissance"].get("mesurable") or rapport["voisins"].get("mesurable"))
    if not rapport["mesurable"]:
        rapport["motif"] = "reconnaissance : %s ; voisins : %s" % (rapport["reconnaissance"].get("motif"),
                                                                   rapport["voisins"].get("motif"))
    rapport["definitions"] = {
        "reconnaissance.valeur": "(p − f) / (s − f) borné à [0, 1] : p = taux « même individu » (rendu, ancre), "
                                 "s = taux sur (rendu, autre vue du même modèle changée de médium), f = taux sur "
                                 "(rendu, témoin d'un autre individu) ; sans témoins p / s",
        "voisins.*.sujets": "amas, silhouettes ou individus comptés d'au moins %.3g de l'aire du principal" % PART_SUJET,
        "voisins.photo.part_hors_sujet": "part des pixels du modèle posé sur la photo hors du masque du sujet",
        "voisins.photo.copie.part_copiee_hors_sujet": "part des pixels du modèle, au-delà de la frange de %.3g × "
                                                      "la taille du sujet, dont la couleur corrigée est plus proche "
                                                      "de la photo à cet endroit que du sujet le plus proche (ΔE00)"
                                                      % FRANGE_RELATIVE}
    rapport["duree_s"] = round(time.monotonic() - debut, 2)
    return rapport


# ===================================================================================== étude du biais de médium

def _signature_bicolore(chemin: str) -> tuple[np.ndarray, np.ndarray] | None:
    """Teinte (a*, b*) médiane de la moitié haute et de la moitié basse du sujet : ce qui fait l'individu des
    formes construites de l'étude, insensible à l'éclairage et aux aplats."""
    from juge_3d import fidelite

    rgba = _lire_rgba(chemin)
    couvert = rgba[..., 3] > 127
    sombre = rgba[..., :3].max(axis=-1) < 40           # les traits de contour ne portent pas de teinte
    garde = couvert & ~sombre
    if garde.sum() < 16:
        return None
    lignes = np.nonzero(couvert)[0]
    milieu = 0.5 * (lignes.min() + lignes.max())
    lab = fidelite.lineaire_vers_lab(rendu_3d.SRGB_VERS_LINEAIRE[rgba[..., :3]])
    yy = np.arange(rgba.shape[0])[:, None] * np.ones((1, rgba.shape[1]))
    haut, bas = garde & (yy < milieu), garde & (yy >= milieu)
    if haut.sum() < 8 or bas.sum() < 8:
        return None
    return np.median(lab[haut][:, 1:], axis=0), np.median(lab[bas][:, 1:], axis=0)


def medium_de(chemin: str) -> str:
    """« rendu » si l'intérieur du sujet porte un modelé continu (beaucoup de niveaux de luminance), « dessin »
    s'il est fait d'aplats. Mesurable sur l'image : c'est ce que le faux juge biaisé « voit » du médium."""
    rgba = _lire_rgba(chemin)
    couvert = rgba[..., 3] > 127
    if not couvert.any():
        return "dessin"
    lum = np.rint(rgba[..., :3][couvert] @ np.array([0.299, 0.587, 0.114])).astype(np.int64)
    return "rendu" if len(np.unique(lum)) > 3 * NIVEAUX_APLAT else "dessin"


class JugeSimule:
    """Faux juge « même individu » de l'étude et des tests : décide sur la signature bicolore (écart de teinte
    sous `ecart`), puis applique un biais de médium — sur une part `q` des paires de médiums différents, choisie
    de façon déterministe par l'empreinte de la paire, il répond « différents » (`biais="non"`) ou « même »
    (`biais="oui"`). `abstention` : part des paires où il ne tranche pas (None)."""

    def __init__(self, biais: str | None = None, q: float = 0.0, ecart: float = 15.0, abstention: float = 0.0,
                 graine: int = 0):
        self.biais, self.q, self.ecart, self.abstention = biais, float(q), float(ecart), float(abstention)
        self.graine, self.appels = int(graine), 0

    def _tirage(self, a: str, b: str, sel: str) -> float:
        cle = "|".join(sorted([Path(a).name + str(Path(a).stat().st_size), Path(b).name + str(Path(b).stat().st_size)]))
        return int(hashlib.sha1(("%d|%s|%s" % (self.graine, sel, cle)).encode()).hexdigest()[:8], 16) / float(0xFFFFFFFF)

    def __call__(self, a: str, b: str, nature: str, votes: list | None = None) -> bool | None:
        self.appels += 1
        if self.abstention and self._tirage(a, b, "abstention") < self.abstention:
            decision = None
        else:
            sa, sb = _signature_bicolore(a), _signature_bicolore(b)
            decision = None if sa is None or sb is None else bool(
                np.linalg.norm(sa[0] - sb[0]) < self.ecart and np.linalg.norm(sa[1] - sb[1]) < self.ecart)
            if decision is not None and self.biais and medium_de(a) != medium_de(b) \
                    and self._tirage(a, b, "biais") < self.q:
                decision = self.biais == "oui"
        if votes is not None:
            votes.append({"vote": decision, "juge": "simule", "biais": self.biais, "q": self.q})
        return decision


def figurine(couleur_haut: Sequence[float], couleur_bas: Sequence[float], decalage: Sequence[float] = (0.0, 0.0, 0.0),
             subdivisions: int = 24) -> rendu_3d.ModeleTexture:
    """Forme construite : deux sphères empilées (tête et corps) de couleurs de sommets données, en lumière
    linéaire. Elle ne représente aucun sujet : sa seule identité est son couple de couleurs."""
    sommets, faces, couleurs = [], [], []
    for centre, rayon, couleur in (((0.0, 1.45, 0.0), 0.45, couleur_haut), ((0.0, 0.5, 0.0), 0.6, couleur_bas)):
        theta = np.linspace(0.0, np.pi, subdivisions + 1)
        phi = np.linspace(0.0, 2.0 * np.pi, 2 * subdivisions, endpoint=False)
        t, p = np.meshgrid(theta, phi, indexing="ij")
        v = np.stack([np.sin(t) * np.cos(p), np.cos(t), np.sin(t) * np.sin(p)], axis=-1).reshape(-1, 3)
        base = sum(len(s) for s in sommets)
        sommets.append(v * rayon + np.asarray(centre) + np.asarray(decalage, dtype=np.float64))
        n_phi = 2 * subdivisions
        for i in range(subdivisions):
            for j in range(n_phi):
                a, b = i * n_phi + j, i * n_phi + (j + 1) % n_phi
                c, d = (i + 1) * n_phi + j, (i + 1) * n_phi + (j + 1) % n_phi
                faces += [[base + a, base + c, base + b], [base + b, base + c, base + d]]
        couleurs.append(np.tile(list(couleur) + [1.0], (len(v), 1)))
    return assembler([(np.concatenate(sommets), np.asarray(faces), np.concatenate(couleurs))])


def assembler(morceaux: Sequence[tuple[np.ndarray, np.ndarray, np.ndarray]]) -> rendu_3d.ModeleTexture:
    """Modèle de mesure fait de morceaux (sommets, faces, couleurs RGBA linéaires de sommets), une primitive par
    morceau (le rendu dit alors, pixel par pixel, quel morceau il voit)."""
    sommets, faces, couleurs, pieces, base = [], [], [], [], 0
    for rang, (s, f, c) in enumerate(morceaux):
        sommets.append(np.asarray(s, dtype=np.float64))
        faces.append(np.asarray(f, dtype=np.int64) + base)
        couleurs.append(np.asarray(c, dtype=np.float64))
        pieces.append(np.full(len(f), rang, dtype=np.int64))
        base += len(s)
    s = np.concatenate(sommets)
    f = np.concatenate(faces)
    n = len(morceaux)
    return rendu_3d.ModeleTexture(sommets=s, faces=f, piece=np.concatenate(pieces), uv=np.full((len(s), 2), np.nan),
                                  couleur=np.concatenate(couleurs), materiau_piece=np.zeros(n, np.int64),
                                  materiaux=[rendu_3d.Materiau(facteur=np.ones(4))], images={},
                                  couleur_piece=np.ones(n, dtype=bool))


def dessin_bicolore(couleur_haut: Sequence[float], couleur_bas: Sequence[float], cote: int = 360) -> np.ndarray:
    """Ancre ou témoin de l'étude : le même couple de couleurs DESSINÉ (deux disques en aplats cernés de noir)."""
    image = np.zeros((cote, cote, 4), dtype=np.uint8)
    yy, xx = np.mgrid[0:cote, 0:cote].astype(np.float64)
    for (cy, r), couleur in (((0.27, 0.17), couleur_haut), ((0.66, 0.24), couleur_bas)):
        d = np.hypot(xx - 0.5 * cote, yy - cy * cote)
        disque = d <= r * cote
        image[disque, :3] = np.rint(rendu_3d.lineaire_vers_srgb(np.asarray(couleur, dtype=np.float64)) * 255)
        image[disque, 3] = 255
        image[disque & (d > r * cote - 3)] = (0, 0, 0, 255)
    return image


_INDIVIDUS = {"sujet": ((0.80, 0.05, 0.05), (0.05, 0.10, 0.80)), "autre": ((0.05, 0.70, 0.10), (0.85, 0.75, 0.05)),
              "temoin_1": ((0.70, 0.10, 0.70), (0.05, 0.60, 0.65)), "temoin_2": ((0.90, 0.45, 0.05), (0.30, 0.30, 0.30))}


def etudier_le_biais_de_medium(sortie: str | Path, parts: Sequence[float] = (0.0, 0.2, 0.4, 0.6, 0.8),
                               graines: int = 3, vues: int = 5) -> dict[str, Any]:
    """Étude rejouable : formes construites (le sujet, un autre individu), deux ancres et deux témoins dessinés,
    faux juges biaisés d'une part q des paires d'un médium à l'autre, sous `graines` tirages des paires biaisées.
    Pour chaque cas : majorité brute contre reconnaissance corrigée. Écrit `etude_biais_medium.json`.

    La correction tient en ESPÉRANCE : elle divise par la sensibilité mesurée sur d'autres paires que celles des
    ancres. Sur peu de paires, le tirage des paires biaisées la rend bruitée ; l'étude en donne la dispersion."""
    sortie = Path(sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    dessins = sortie / "dessins"
    images = {nom: _ecrire_png(dessin_bicolore(*c), dessins / ("%s.png" % nom)) for nom, c in _INDIVIDUS.items()}
    ancres = [images["sujet"], _ecrire_png(dessin_bicolore(*_INDIVIDUS["sujet"], cote=300), dessins / "sujet_bis.png")]
    temoins = [images["temoin_1"], images["temoin_2"]]
    lignes = []
    for modele_nom in ("sujet", "autre"):
        modele = figurine(*_INDIVIDUS[modele_nom])
        for biais in ("non", "oui"):
            for q in parts:
                for graine in range(graines):
                    juge = JugeSimule(biais=biais, q=q, graine=graine)
                    r = mesurer_reconnaissance(modele, sortie / "rendus" / modele_nom, ancres=ancres, nature="subject",
                                               meme_individu=juge, temoins=temoins, vues=vues)
                    brute = r.get("familles", {}).get("ancres", {}).get("taux_meme_individu")
                    valeur = r.get("valeur")
                    attendu = modele_nom == "sujet"
                    verdict = None if valeur is None else valeur >= 0.5
                    lignes.append({"modele": modele_nom, "attendu": attendu, "biais": biais, "q": q, "graine": graine,
                                   "taux_brut": brute, "majorite_brute": None if brute is None else brute > 0.5,
                                   "sensibilite_medium": r.get("sensibilite_medium"),
                                   "fausses_alarmes": r.get("fausses_alarmes"), "reconnaissance": valeur,
                                   "verdict_corrige": verdict, "motif": r.get("motif"), "appels_du_juge": juge.appels,
                                   "paires": {k: v["paires"] for k, v in (r.get("familles") or {}).items()}})
    groupes: dict[str, dict[str, Any]] = {}
    for l in lignes:
        g = groupes.setdefault("%s|%s|%.1f" % (l["modele"], l["biais"], l["q"]), {"cas": []})
        g["cas"].append(l)
    synthese = []
    for cle, g in groupes.items():
        modele_nom, biais, q = cle.split("|")
        cas, attendu = g["cas"], g["cas"][0]["attendu"]
        valeurs = [c["reconnaissance"] for c in cas if c["reconnaissance"] is not None]
        synthese.append({"modele": modele_nom, "biais": biais, "q": float(q), "attendu": attendu,
                         "taux_brut_moyen": round(float(np.mean([c["taux_brut"] for c in cas])), 4),
                         "reconnaissance_moyenne": None if not valeurs else round(float(np.mean(valeurs)), 4),
                         "brut_justes": sum(c["majorite_brute"] == attendu for c in cas),
                         "corriges_justes": sum(c["verdict_corrige"] == attendu for c in cas),
                         "sans_conclusion": sum(c["verdict_corrige"] is None for c in cas),
                         "faux_positifs_corriges": sum(c["verdict_corrige"] is True and not attendu for c in cas),
                         "faux_positifs_bruts": sum(c["majorite_brute"] is True and not attendu for c in cas),
                         "tirages": len(cas)})
    resume = {"cas": len(lignes), "brut_justes": sum(s["brut_justes"] for s in synthese),
              "corriges_justes": sum(s["corriges_justes"] for s in synthese),
              "corriges_sans_conclusion": sum(s["sans_conclusion"] for s in synthese),
              "faux_positifs_corriges": sum(s["faux_positifs_corriges"] for s in synthese),
              "faux_positifs_bruts": sum(s["faux_positifs_bruts"] for s in synthese)}
    etude = {"schema": SCHEMA + ".etude-biais", "date": time.strftime("%Y-%m-%d"), "vues": vues, "graines": graines,
             "resume": resume, "synthese": synthese, "cas": lignes,
             "definition": "faux juge JugeSimule : signature bicolore (teinte a*b* médiane haut/bas), puis sur une part q "
                           "des paires de médiums différents (modelé continu contre aplats) réponse forcée « différents » "
                           "(biais non) ou « même » (biais oui), paires tirées par l'empreinte de la paire et la graine"}
    (sortie / "etude_biais_medium.json").write_text(json.dumps(etude, ensure_ascii=False, indent=1), encoding="utf-8")
    return etude


# ===================================================================================== CLI

def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description="Reconnaissance d'identité et voisins d'un modèle 3D livré")
    a.add_argument("modele", nargs="?")
    a.add_argument("--reference", help="référence détourée (masque du sujet)")
    a.add_argument("--identite", help="dossier d'identité (journal/identite.json)")
    a.add_argument("--sujet", type=int)
    a.add_argument("--ancre", action="append")
    a.add_argument("--temoin", action="append")
    a.add_argument("--nature")
    a.add_argument("--fidelite", help="rapport JSON de l'instrument de fidélité (sa pose est reprise)")
    a.add_argument("--photo", help="photo d'entrée (avec voisins)")
    a.add_argument("--exemplaires", type=int, help="nombre de sujets attendus")
    a.add_argument("--autre", action="append", help="masque d'un autre sujet dans la photo")
    a.add_argument("--vision", action="store_true", help="vote et compte par la vision locale (production)")
    a.add_argument("--sortie", help="dossier des rendus, de la planche et du rapport identite.json")
    a.add_argument("--etude-biais", help="rejoue l'étude du biais de médium dans ce dossier")
    args = a.parse_args(arguments)
    if args.etude_biais:
        etude = etudier_le_biais_de_medium(args.etude_biais)
        print(json.dumps(etude["resume"], ensure_ascii=False))
        return 0
    if not args.modele:
        a.error("MODELE requis (ou --etude-biais)")
    meme_individu = compter = None
    if args.vision:
        import identite_visuelle

        meme_individu, compter = identite_visuelle.meme_individu_par_defaut, compter_par_defaut
    rapport = mesurer(args.modele, args.reference, identite=args.identite, sujet=args.sujet, ancres=args.ancre,
                      temoins=args.temoin, nature=args.nature, meme_individu=meme_individu, fidelite=args.fidelite,
                      photo=args.photo, exemplaires_attendus=args.exemplaires, compter=compter, autres=args.autre,
                      dossier=args.sortie)
    texte = json.dumps(rapport, ensure_ascii=False, indent=1, default=str)
    if args.sortie:
        (Path(args.sortie) / "identite.json").write_text(texte, encoding="utf-8")
    print(texte)
    return 0 if rapport.get("mesurable") else 3


if __name__ == "__main__":
    raise SystemExit(main())
