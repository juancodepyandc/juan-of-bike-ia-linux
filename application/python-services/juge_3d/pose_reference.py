"""D'où la référence regarde-t-elle le maillage ? Recalage par silhouette, sans aucune hypothèse de moteur.

Chaque générateur a sa convention d'axes (vertical en Y ou en Z, face vers +Z ou vers -Y), et une convention
supposée fausse retourne un modèle, peint son visage dans son dos ou fait juger son profil pour sa face. Ce
module ne suppose rien : il compare la silhouette de la référence à celle du maillage vu depuis un ensemble
de caméras (deux verticales possibles, tour complet, plusieurs hauteurs) et rend la caméra qui la reproduit le
mieux, avec le score obtenu et l'écart au meilleur candidat éloigné — une silhouette presque symétrique rend un
écart faible, et le rapport le dit au lieu de trancher au hasard.

(`juge_3d.fidelite`, lui, ne cherche que la verticale que le format du fichier définit — glTF : +Y — et garde
l'autre comme diagnostic d'un modèle couché ; ses hauteurs vont de -80° à 80°.)

La caméra est orthographique et regarde le centre de l'objet ; l'image a la droite de la caméra à droite et son
haut en haut (droite = regard × haut), comme une photo. Le score est le recouvrement (intersection sur union)
des deux silhouettes ramenées à la même échelle et centrées, proportions conservées.

Usage :
    python -m juge_3d.pose_reference MAILLAGE REFERENCE_AVEC_ALPHA
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d import maillage as lecture
from juge_3d.solidite import _points_sur_faces

SCHEMA = "aurora.juge-3d.pose-reference.v1"
RESOLUTION = 128
POINTS = 200_000
TOUR = 24                       # caméras par tour : une tous les 15 degrés
HAUTEURS_DEG = (-20.0, 0.0, 20.0, 40.0)
VERTICALES = {"Y": np.array([0.0, 1.0, 0.0]), "Z": np.array([0.0, 0.0, 1.0])}
ELOIGNE_DEG = 45.0              # un candidat à plus de 45 degrés du meilleur est une autre lecture de la pose


def _cadrer(masque: np.ndarray, cote: int = RESOLUTION) -> np.ndarray:
    """Silhouette ramenée dans un carré : même échelle sur les deux axes, centrée sur sa boîte."""
    lignes, colonnes = np.nonzero(masque)
    if len(lignes) == 0:
        return np.zeros((cote, cote), dtype=bool)
    boite = masque[lignes.min():lignes.max() + 1, colonnes.min():colonnes.max() + 1]
    h, l = boite.shape
    echelle = (cote - 2) / max(h, l)
    nh, nl = max(1, int(round(h * echelle))), max(1, int(round(l * echelle)))
    yi = np.minimum((np.arange(nh) / echelle).astype(np.int64), h - 1)
    xi = np.minimum((np.arange(nl) / echelle).astype(np.int64), l - 1)
    sortie = np.zeros((cote, cote), dtype=bool)
    y0, x0 = (cote - nh) // 2, (cote - nl) // 2
    sortie[y0:y0 + nh, x0:x0 + nl] = boite[np.ix_(yi, xi)]
    return sortie


def camera(position: np.ndarray, verticale: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Repère d'une caméra placée dans la direction `position` et qui regarde le centre : (regard, droite, haut)."""
    regard = -np.asarray(position, dtype=np.float64)
    regard /= np.linalg.norm(regard)
    droite = np.cross(regard, verticale)
    longueur = np.linalg.norm(droite)
    if longueur < 1e-9:
        # Caméra exactement au-dessus ou au-dessous : la verticale ne fixe plus le roulis. On prend l'axe du
        # monde le moins aligné avec le regard, choix stable d'un appel à l'autre.
        droite = np.cross(regard, np.eye(3)[int(np.argmin(np.abs(regard)))])
        longueur = np.linalg.norm(droite)
    droite /= longueur
    return regard, droite, np.cross(droite, regard)


def silhouette(points: np.ndarray, position: np.ndarray, verticale: np.ndarray,
               resolution: int = RESOLUTION) -> np.ndarray:
    """Silhouette d'un nuage de points de surface vu par la caméra, lignes de l'image vers le bas."""
    from scipy import ndimage

    _, droite, haut = camera(position, verticale)
    centre = 0.5 * (points.max(axis=0) + points.min(axis=0))
    relatif = points - centre
    rayon = float(np.linalg.norm(relatif, axis=1).max()) or 1.0
    echelle = 0.5 * (resolution - 1) / rayon
    colonne = np.clip(np.rint(relatif @ droite * echelle + 0.5 * (resolution - 1)), 0, resolution - 1).astype(np.int64)
    ligne = np.clip(np.rint(-(relatif @ haut) * echelle + 0.5 * (resolution - 1)), 0, resolution - 1).astype(np.int64)
    image = np.zeros((resolution, resolution), dtype=bool)
    image[ligne, colonne] = True
    # Les points sont denses mais discrets : une fermeture comble les pixels manqués à l'intérieur.
    return ndimage.binary_fill_holes(ndimage.binary_closing(image, iterations=2))


def silhouette_en_perspective(points: np.ndarray, position: np.ndarray, verticale: np.ndarray, force: float,
                              resolution: int = RESOLUTION) -> np.ndarray:
    """Silhouette du nuage vu par une caméra en perspective qui regarde son centre, lignes de l'image vers le bas.

    `force` = rayon du nuage / distance du centre optique à son centre (0 = orthographique, comme `silhouette`,
    qui reste la fonction de la grille droite). Le plan image passe par le centre : la projection d'un point
    est sa position orthographique multipliée par distance / (distance + profondeur).
    """
    if not force > 0:
        return silhouette(points, position, verticale, resolution)
    from scipy import ndimage

    regard, droite, haut = camera(position, verticale)
    centre = 0.5 * (points.max(axis=0) + points.min(axis=0))
    relatif = points - centre
    rayon = float(np.linalg.norm(relatif, axis=1).max()) or 1.0
    distance = rayon / float(force)
    facteur = distance / (distance + relatif @ regard)
    u, v = relatif @ droite * facteur, relatif @ haut * facteur
    echelle = 0.5 * (resolution - 1) / max(float(np.abs(u).max()), float(np.abs(v).max()), 1e-300)
    colonne = np.clip(np.rint(u * echelle + 0.5 * (resolution - 1)), 0, resolution - 1).astype(np.int64)
    ligne = np.clip(np.rint(-v * echelle + 0.5 * (resolution - 1)), 0, resolution - 1).astype(np.int64)
    image = np.zeros((resolution, resolution), dtype=bool)
    image[ligne, colonne] = True
    return ndimage.binary_fill_holes(ndimage.binary_closing(image, iterations=2))


def recouvrement(a: np.ndarray, b: np.ndarray) -> float:
    a, b = _cadrer(a), _cadrer(b)
    union = int((a | b).sum())
    return float((a & b).sum() / union) if union else 0.0


def positions_candidates(hauteurs_deg: tuple[float, ...] = HAUTEURS_DEG) -> list[dict[str, Any]]:
    candidats = []
    for nom, verticale in VERTICALES.items():
        # Deux horizontales perpendiculaires à la verticale, telles que (avant, cote, verticale) soit direct.
        avant = np.array([0.0, 0.0, 1.0]) if nom == "Y" else np.array([0.0, -1.0, 0.0])
        cote = np.cross(verticale, avant)
        for hauteur in hauteurs_deg:
            for k in range(TOUR):
                azimut = 360.0 * k / TOUR
                a, e = np.radians(azimut), np.radians(hauteur)
                position = np.cos(e) * (np.cos(a) * avant + np.sin(a) * cote) + np.sin(e) * verticale
                candidats.append({"verticale": nom, "azimut_deg": azimut, "hauteur_deg": hauteur,
                                  "position": position})
    return candidats


def retrouver(maillage: lecture.Maillage | str | Path, masque_reference: np.ndarray,
              hauteurs_deg: tuple[float, ...] = HAUTEURS_DEG) -> dict[str, Any]:
    """Caméra qui reproduit le mieux la silhouette de la référence. `masque_reference` : vrai = sujet.

    `hauteurs_deg=(0.0,)` cherche seulement autour de l'objet, à hauteur d'horizon : c'est ce qu'il faut pour
    remettre un modèle d'aplomb face à sa référence sans le pencher parce que la photo était prise d'en haut.
    """
    m = maillage if isinstance(maillage, lecture.Maillage) else lecture.lire(maillage)
    rapport: dict[str, Any] = {"schema": SCHEMA}
    if len(m.faces) == 0 or not np.asarray(masque_reference).any():
        rapport.update({"mesurable": False, "motif": "maillage ou silhouette de référence vide"})
        return rapport
    aire = lecture.aires(m)
    nombre = np.maximum(1, np.ceil(aire / max(float(aire.sum()), 1e-300) * POINTS)).astype(np.int64)
    _, points = _points_sur_faces(m.triangles, nombre)
    reference = _cadrer(np.asarray(masque_reference, dtype=bool))
    candidats = positions_candidates(tuple(hauteurs_deg))
    for c in candidats:
        vue = _cadrer(silhouette(points, c["position"], VERTICALES[c["verticale"]]))
        union = int((vue | reference).sum())
        c["recouvrement"] = float((vue & reference).sum() / union) if union else 0.0
    meilleur = max(candidats, key=lambda c: c["recouvrement"])
    cosinus_limite = np.cos(np.radians(ELOIGNE_DEG))
    eloignes = [c for c in candidats if float(c["position"] @ meilleur["position"]) < cosinus_limite]
    rival = max(eloignes, key=lambda c: c["recouvrement"]) if eloignes else None
    regard, droite, haut = camera(meilleur["position"], VERTICALES[meilleur["verticale"]])
    # Rotation qui amène le maillage dans la convention glTF : haut de la caméra = +Y, la caméra sur +Z.
    rotation = np.stack([droite, haut, -regard])
    rapport.update({
        "mesurable": True,
        "verticale": meilleur["verticale"], "azimut_deg": meilleur["azimut_deg"],
        "hauteur_deg": meilleur["hauteur_deg"],
        "camera_depuis": [round(float(v), 4) for v in meilleur["position"]],
        "recouvrement": round(meilleur["recouvrement"], 4),
        "rival_eloigne": None if rival is None else {
            "verticale": rival["verticale"], "azimut_deg": rival["azimut_deg"], "hauteur_deg": rival["hauteur_deg"],
            "recouvrement": round(rival["recouvrement"], 4)},
        "marge": None if rival is None else round(meilleur["recouvrement"] - rival["recouvrement"], 4),
        "rotation_vers_gltf": [[round(float(v), 6) for v in ligne] for ligne in rotation],
    })
    return rapport


def masque_d_une_image(chemin: str | Path) -> np.ndarray:
    """Silhouette d'une référence détourée : son canal alpha."""
    from PIL import Image

    image = Image.open(chemin)
    if image.mode != "RGBA":
        raise ValueError("la référence doit porter un canal alpha (image détourée) : %s" % chemin)
    return np.asarray(image)[..., 3] > 127


def main(arguments: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    if len(arguments) != 2:
        print("usage: python -m juge_3d.pose_reference MAILLAGE REFERENCE_AVEC_ALPHA", file=sys.stderr)
        return 2
    print(json.dumps(retrouver(arguments[0], masque_d_une_image(arguments[1])), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
