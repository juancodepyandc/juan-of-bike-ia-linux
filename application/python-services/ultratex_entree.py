"""Entrée d'UltraTex rendue depuis un GLB : le G-buffer canonique 6 vues de G-buffer TexVerse et la référence.

UltraTex (arXiv 2609.23169, MIT) peint 6 vues d'albédo (ou de métal/rugosité) en 2048 à partir de trois choses
seulement, lues par `ultratex/data/dataset.py` : la grille des NORMALES MONDE des 6 vues canoniques, une image de
référence détourée (`render_ref_*`), et l'alpha de la cible (qui choisit les jetons de premier plan). Les
positions, les poses et les intrinsèques du dossier ne sont pas lues à l'inférence ; on les écrit quand même, aux
mêmes conventions, pour que le dossier soit complet et que la projection retour sur le maillage les relise.

Conventions mesurées le 05/12/2026 sur les quatre objets d'exemple du dépôt (`data/*_2048`), et vérifiées par
`verifier_conventions` contre ces fichiers :

* caméra en perspective, focale 6400 px pour une image de 4096 (`intrinsics.npy` = [[fx, fy], [cx, cy], [W, H]]),
  centre optique à 1,55 du centre de l'objet, reculé seulement quand l'objet remplirait plus de 0,86 du cadre dans
  une des six vues (exemples : 1,55, 1,55, 1,67 et 1,69 pour des remplissages maximaux de 0,81, 0,67, 0,86 et
  0,88) ;
* poses = matrices caméra → monde 3 × 4 au format OpenGL (x à droite, y en haut, la caméra regarde vers −z), dans le
  repère de Blender (z en haut) : vues 0 à 3 autour de l'objet depuis −y, −x, +y, +x, vue 4 au-dessus, vue 5
  au-dessous ;
* positions dans le repère glTF du fichier (y en haut ; Blender = (x, −z, y)), objet centré sur le milieu de sa
  boîte et ramené à une diagonale de boîte égale à 1 (coordonnées dans ±0,5 environ), codées (p + 1) / 2 sur 8 bits ;
* normales monde dans le repère du maillage avec l'axe z retourné : (nx, ny, −nz), codées (n + 1) / 2. Les quatre
  exemples portent chacun un repère local différent (nœuds racine des fichiers d'origine) mais toujours ce même
  miroir ; pour un maillage sans transformation de nœud, comme ceux d'AuroraIA, c'est (nx, ny, −nz) en glTF ;
* normales caméra = vraie normale dans le repère OpenGL de la caméra ;
* alpha binaire (0 ou 255), fond RGBA (0, 0, 0, 0), images de 4096 que le chargeur réduit à 2048.

Les normales sont celles de la surface lissée (moyenne des faces pondérée par l'aire, sommets soudés par position
pour que les coutures UV ne cassent pas l'ombrage) ; une surface vue par son envers a sa normale retournée vers la
caméra, comme celle d'un maillage fermé, et le rapport compte ces pixels.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

DISTANCE_MIN = 1.55                        # distance des objets qui tiennent dans le cadre (2 exemples sur 4)
REMPLISSAGE_MAX = 0.86                     # part du cadre au-delà de laquelle le jeu recule la caméra (1,67 et 1,69)
FOCALE_RELATIVE = 6400.0 / 4096.0          # focale en largeurs d'image
RESOLUTION_RENDU = 4096                    # celle du jeu d'entraînement (le chargeur réduit à 2048)
VUES = 6
NOMBRE_REFERENCES = 4                      # render_ref_k/000…003 : le chargeur en tire une au hasard

# Blender (z en haut) depuis glTF (y en haut).
BLENDER_DEPUIS_GLTF = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])
MIROIR_NORMALE_MONDE = np.diag([1.0, 1.0, -1.0])


# ------------------------------------------------------------------------------------------------ caméras

def _pose(position: np.ndarray, haut: np.ndarray) -> np.ndarray:
    """Caméra → monde 3 × 4 au format OpenGL pour une caméra en `position` qui regarde l'origine."""
    arriere = position / np.linalg.norm(position)
    droite = np.cross(haut, arriere)
    droite /= np.linalg.norm(droite)
    vrai_haut = np.cross(arriere, droite)
    return np.c_[droite, vrai_haut, arriere, position]


def poses_canoniques(distance: float = DISTANCE_MIN) -> list[np.ndarray]:
    """Les six poses de G-buffer TexVerse (repère Blender)."""
    z, y = np.array([0.0, 0.0, 1.0]), np.array([0.0, 1.0, 0.0])
    positions = [(0, -1, 0), (-1, 0, 0), (0, 1, 0), (1, 0, 0), (0, 0, 1), (0, 0, -1)]
    hauts = [z, z, z, z, y, y]
    poses = [_pose(distance * np.asarray(p, dtype=np.float64), h) for p, h in zip(positions, hauts)]
    return [np.where(np.abs(p) < 1e-12, 0.0, p) for p in poses]


def remplissage(points_blender: np.ndarray, distance: float) -> float:
    """Plus grande part du cadre occupée par la boîte des points projetés, sur les six vues."""
    plus = 0.0
    for pose in poses_canoniques(distance):
        x, y, _ = projeter(points_blender, pose, 1)
        plus = max(plus, float(np.ptp(x)), float(np.ptp(y)))
    return plus


def distance_de_cadrage(points_blender: np.ndarray) -> float:
    """1,55, ou la distance (dichotomie) à laquelle l'objet remplit exactement 0,86 du cadre s'il le dépasse."""
    if remplissage(points_blender, DISTANCE_MIN) <= REMPLISSAGE_MAX:
        return DISTANCE_MIN
    bas, haut = DISTANCE_MIN, DISTANCE_MIN
    while remplissage(points_blender, haut) > REMPLISSAGE_MAX:
        haut *= 1.5
    for _ in range(40):
        milieu = 0.5 * (bas + haut)
        bas, haut = (milieu, haut) if remplissage(points_blender, milieu) > REMPLISSAGE_MAX else (bas, milieu)
    return haut


def intrinseques(resolution: int) -> np.ndarray:
    f = FOCALE_RELATIVE * resolution
    return np.array([[f, f], [resolution / 2.0, resolution / 2.0], [float(resolution), float(resolution)]])


def projeter(points_blender: np.ndarray, pose: np.ndarray, resolution: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Pixels (centres aux coordonnées entières, ligne 0 en haut) et profondeur le long du regard."""
    rotation, centre = pose[:, :3], pose[:, 3]
    c = (points_blender - centre) @ rotation
    profondeur = -c[:, 2]
    f = FOCALE_RELATIVE * resolution
    x = f * c[:, 0] / profondeur + resolution / 2.0 - 0.5
    y = -f * c[:, 1] / profondeur + resolution / 2.0 - 0.5
    return x, y, profondeur


# ---------------------------------------------------------------------------------------------- maillage

def normaliser(sommets: np.ndarray, servis: np.ndarray) -> tuple[np.ndarray, dict[str, Any]]:
    """Centre sur le milieu de la boîte et ramène la diagonale de la boîte à 1 (repère glTF conservé)."""
    s = sommets[servis]
    bas, haut = s.min(axis=0), s.max(axis=0)
    centre = 0.5 * (bas + haut)
    diagonale = float(np.linalg.norm(haut - bas))
    if diagonale <= 0.0:
        raise ValueError("maillage dégénéré : boîte de diagonale nulle")
    return (sommets - centre) / diagonale, {"centre": centre.tolist(), "diagonale": diagonale}


def normales_lissees(sommets: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Normales par sommet, moyenne des faces pondérée par l'aire, sommets soudés par position."""
    echelle = float(np.ptp(sommets, axis=0).max()) or 1.0
    cles = np.round(sommets / (echelle * 1e-7)).astype(np.int64)
    _, soude = np.unique(cles, axis=0, return_inverse=True)
    soude = soude.reshape(-1)
    a, b, c = sommets[faces[:, 0]], sommets[faces[:, 1]], sommets[faces[:, 2]]
    pondere = np.cross(b - a, c - a)                     # norme = 2 × aire
    somme = np.zeros((int(soude.max()) + 1, 3))
    for k in range(3):
        np.add.at(somme, soude[faces[:, k]], pondere)
    n = somme[soude]
    longueur = np.linalg.norm(n, axis=1, keepdims=True)
    faces_n = pondere / np.maximum(np.linalg.norm(pondere, axis=1, keepdims=True), 1e-30)
    # Sommet isolé de normale nulle : la normale de la première face qui le porte.
    nul = longueur[:, 0] < 1e-30
    if nul.any():
        porteuse = np.full(len(sommets), -1)
        porteuse[faces.reshape(-1)] = np.repeat(np.arange(len(faces)), 3)
        n[nul] = faces_n[np.maximum(porteuse[nul], 0)]
        longueur[nul] = 1.0
    return n / longueur


def _coder(valeurs: np.ndarray) -> np.ndarray:
    return np.clip(np.round((valeurs + 1.0) * 0.5 * 255.0), 0, 255).astype(np.uint8)


def _image(rgb: np.ndarray | None, couvert: np.ndarray, resolution: int) -> Image.Image:
    sortie = np.zeros((resolution, resolution, 4), np.uint8)
    if rgb is not None:
        sortie[couvert, :3] = rgb
    sortie[couvert, 3] = 255
    return Image.fromarray(sortie, "RGBA")


def _ecrire(image: Image.Image, chemin: Path) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    image.save(chemin, format="WEBP", lossless=True, quality=100, method=4)


def rendre_vue(modele, sommets_gltf: np.ndarray, normales_gltf: np.ndarray, pose: np.ndarray, resolution: int
               ) -> dict[str, Any]:
    """Positions, normales monde et caméra, albédo actuel et couverture d'une vue canonique."""
    from juge_3d import rendu

    b = sommets_gltf @ BLENDER_DEPUIS_GLTF.T
    x, y, prof = projeter(b, pose, resolution)
    faces = modele.faces
    face_px, l0, l1 = rendu._premiere_surface(x[faces], y[faces], prof[faces], resolution,
                                              inverse_z=(1.0 / prof)[faces])
    face_px = face_px.reshape(resolution, resolution)
    couvert = face_px >= 0
    f = face_px[couvert]
    a, bb = l0.reshape(resolution, resolution)[couvert], l1.reshape(resolution, resolution)[couvert]
    c = 1.0 - a - bb
    coins = faces[f]

    def interpoler(valeurs: np.ndarray) -> np.ndarray:
        return a[:, None] * valeurs[coins[:, 0]] + bb[:, None] * valeurs[coins[:, 1]] + c[:, None] * valeurs[coins[:, 2]]

    p = interpoler(sommets_gltf)
    n = interpoler(normales_gltf)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)
    # Vers la caméra : une surface vue par son envers garde la normale qu'aurait un maillage fermé.
    rotation, centre = pose[:, :3], pose[:, 3]
    vers_camera = centre[None, :] - p @ BLENDER_DEPUIS_GLTF.T
    n_blender = n @ BLENDER_DEPUIS_GLTF.T
    envers = np.einsum("ij,ij->i", n_blender, vers_camera) < 0.0
    n[envers] *= -1.0
    n_blender[envers] *= -1.0
    n_camera = n_blender @ rotation
    rgba, connue, _ = rendu.couleur_de_base(modele, f, a, bb, None)
    albedo = np.clip(np.round(rendu.lineaire_vers_srgb(np.clip(rgba[:, :3], 0.0, 1.0)) * 255.0), 0, 255
                     ).astype(np.uint8)
    return {"couvert": couvert, "position": _coder(np.clip(p, -1.0, 1.0)),
            "normale_monde": _coder(n @ MIROIR_NORMALE_MONDE), "normale_camera": _coder(n_camera),
            "albedo": albedo, "part_envers": float(envers.mean()) if len(envers) else 0.0,
            "part_couleur_connue": float(np.mean(connue)) if len(connue) else 0.0}


# --------------------------------------------------------------------------------------------- référence

def pose_de_reference(modele, image_rgba: np.ndarray, normalisation: dict[str, Any]) -> tuple[np.ndarray | None, dict[str, Any]]:
    """Pose caméra → monde (repère Blender, distance canonique) de la photo, retrouvée par le juge (fidélité)."""
    from juge_3d import rendu
    from texture_reference_hd import _camera_du_juge

    camera, resume = _camera_du_juge(modele, image_rgba)
    if camera is None:
        return None, resume
    regard, droite, haut = rendu.axes_de_camera(camera["depuis"], camera["verticale"], camera["roulis_deg"])
    regard_b = BLENDER_DEPUIS_GLTF @ regard
    droite_b, haut_b = BLENDER_DEPUIS_GLTF @ droite, BLENDER_DEPUIS_GLTF @ haut
    pose = np.c_[droite_b, haut_b, -regard_b, -regard_b * normalisation["distance_camera"]]
    return pose, resume | {"camera": {k: (np.asarray(v).tolist() if isinstance(v, np.ndarray) else v)
                                      for k, v in camera.items()}}


def cadrer_reference(image_rgba: np.ndarray, cible: np.ndarray, resolution: int) -> Image.Image:
    """Place la photo détourée dans une image carrée : boîte de son alpha sur la boîte `cible` (x0, y0, x1, y1)
    de la silhouette du modèle vue de la même caméra (échelle uniforme, centres confondus). Le chargeur
    d'UltraTex redimensionne la référence en carré sans garder ses proportions : elle doit déjà l'être."""
    alpha = image_rgba[..., 3]
    lignes, colonnes = np.nonzero(alpha > 0)
    if not len(lignes):
        raise ValueError("référence sans premier plan (alpha vide)")
    y0, y1, x0, x1 = lignes.min(), lignes.max() + 1, colonnes.min(), colonnes.max() + 1
    morceau = Image.fromarray(image_rgba[y0:y1, x0:x1], "RGBA")
    cx0, cy0, cx1, cy1 = cible
    echelle = min((cx1 - cx0) / (x1 - x0), (cy1 - cy0) / (y1 - y0))
    largeur, hauteur = max(1, round((x1 - x0) * echelle)), max(1, round((y1 - y0) * echelle))
    morceau = morceau.resize((largeur, hauteur), Image.Resampling.LANCZOS)
    toile = Image.new("RGBA", (resolution, resolution), (0, 0, 0, 0))
    toile.paste(morceau, (round(0.5 * (cx0 + cx1) - largeur / 2), round(0.5 * (cy0 + cy1) - hauteur / 2)))
    return toile


def _boite(couvert: np.ndarray) -> tuple[float, float, float, float]:
    lignes, colonnes = np.nonzero(couvert)
    return float(colonnes.min()), float(lignes.min()), float(colonnes.max() + 1), float(lignes.max() + 1)


# --------------------------------------------------------------------------------------------- principal

def preparer(glb: str | Path, reference: str | Path, sortie: str | Path, *, resolution: int = RESOLUTION_RENDU,
             invite: str = "", avec_pose_reference: bool = True) -> dict[str, Any]:
    """Écrit `sortie/<nom>_<résolution>/` au format G-buffer TexVerse et `sortie/eval.json`. Rend le rapport."""
    from juge_3d import rendu

    debut = time.time()
    glb, sortie = Path(glb), Path(sortie)
    modele = rendu.charger(glb)
    if modele.verticale_du_format not in (None, "Y"):
        raise ValueError("repère vertical %r non pris en charge" % modele.verticale_du_format)
    servis = modele.servis()
    sommets, normalisation = normaliser(modele.sommets, servis)
    normales = normales_lissees(sommets, modele.faces)
    identifiant = "%s_%d" % (glb.stem, 2048)
    dossier = sortie / identifiant
    servis_b = sommets[servis] @ BLENDER_DEPUIS_GLTF.T
    normalisation["distance_camera"] = distance_de_cadrage(servis_b)
    normalisation["remplissage_max"] = round(remplissage(servis_b, normalisation["distance_camera"]), 4)
    poses = poses_canoniques(normalisation["distance_camera"])
    rapport: dict[str, Any] = {"schema": "aurora.ultratex-entree.v1", "glb": str(glb), "reference": str(reference),
                               "dossier": str(dossier), "resolution_rendu": resolution,
                               "normalisation": normalisation, "vues": []}
    couverts = []
    for k, pose in enumerate(poses):
        t = time.time()
        vue = rendre_vue(modele, sommets, normales, pose, resolution)
        nom = "%03d.webp" % k
        couvert = vue["couvert"]
        couverts.append(couvert)
        _ecrire(_image(vue["position"], couvert, resolution), dossier / "position" / nom)
        _ecrire(_image(vue["normale_monde"], couvert, resolution), dossier / "bump_normal_world" / nom)
        _ecrire(_image(vue["normale_camera"], couvert, resolution), dossier / "bump_normal_camera" / nom)
        # Cible : seul son alpha compte à l'inférence ; on y met l'albédo actuel, que la planche compare.
        _ecrire(_image(vue["albedo"], couvert, resolution), dossier / "albedo" / nom)
        _ecrire(_image(np.full((int(couvert.sum()), 3), 128, np.uint8), couvert, resolution),
                dossier / "roughness_metallic" / nom)
        dossier.joinpath("pose").mkdir(parents=True, exist_ok=True)
        np.save(dossier / "pose" / ("%03d.npy" % k), pose)
        rapport["vues"].append({"vue": k, "part_couverte": round(float(couvert.mean()), 4),
                                "part_envers": round(vue["part_envers"], 4),
                                "part_couleur_connue": round(vue["part_couleur_connue"], 4),
                                "duree_s": round(time.time() - t, 1)})
        if not couvert.any():
            raise RuntimeError("vue %d vide : le modèle sort du cadre canonique" % k)
    np.save(dossier / "intrinsics.npy", intrinseques(resolution))

    image = np.asarray(Image.open(reference).convert("RGBA"))
    pose_ref, resume = (pose_de_reference(modele, image, normalisation) if avec_pose_reference
                        else (None, {"motif": "pose non demandée"}))
    rapport["pose_reference"] = resume
    if pose_ref is not None:
        vue_ref = rendre_vue(modele, sommets, normales, pose_ref, resolution)
        cible = _boite(vue_ref["couvert"]) if vue_ref["couvert"].any() else _boite(couverts[0])
    else:
        pose_ref, cible = poses[0], _boite(couverts[0])
    toile = cadrer_reference(image, cible, resolution)
    for groupe in range(3):
        for i in range(NOMBRE_REFERENCES):
            _ecrire(toile, dossier / ("render_ref_%d" % groupe) / ("%03d.webp" % i))
            dossier.joinpath("render_ref_%d_poses" % groupe).mkdir(parents=True, exist_ok=True)
            np.save(dossier / ("render_ref_%d_poses" % groupe) / ("%03d.npy" % i), pose_ref)
        (dossier / ("render_ref_%d" % groupe) / "env_id.txt").write_text("0")
        # La tâche métal/rugosité tire parfois `render_<k>/000.webp` (vue 0 éclairée) : la référence y est aussi.
        _ecrire(toile, dossier / ("render_%d" % groupe) / "000.webp")
    (dossier / "env_indices.txt").write_text("[0, 0, 0]")
    entree = [{"prompt": invite, "image_dir": str(dossier), "id": identifiant, "id_only": glb.stem}]
    (sortie / "eval.json").write_text(json.dumps(entree, ensure_ascii=False, indent=2))
    rapport["eval_json"] = str(sortie / "eval.json")
    rapport["duree_s"] = round(time.time() - debut, 1)
    (sortie / "ultratex_entree.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1))
    return rapport


# ------------------------------------------------------------------------------------------- vérification

def verifier_conventions(dossier_exemple: str | Path) -> dict[str, Any]:
    """Compare nos lois à un objet d'exemple du dépôt : intrinsèques et poses au chiffre près (à sa distance), et
    reprojection de ses propres positions par notre caméra sur ses pixels. Les positions sont sur 8 bits (un pas
    de 2/255 en coordonnées), d'où un écart absolu de l'ordre du pas mais un biais moyen signé proche de zéro si
    les lois sont justes : c'est le biais qui juge."""
    d = Path(dossier_exemple)
    k = np.load(d / "intrinsics.npy")
    resolution = int(k[2, 0])
    distance = float(np.linalg.norm(np.load(d / "pose" / "000.npy")[:, 3]))
    ecarts_poses, vues = [], []
    pas = FOCALE_RELATIVE * resolution * (2.0 / 255.0) / distance
    for v, pose in enumerate(poses_canoniques(distance)):
        ecarts_poses.append(float(np.abs(np.load(d / "pose" / ("%03d.npy" % v)) - pose).max()))
        p = np.asarray(Image.open(d / "position" / ("%03d.webp" % v)))
        masque = p[..., 3] == 255
        lignes, colonnes = np.nonzero(masque)
        gltf = p[masque][:, :3].astype(np.float64) / 255.0 * 2.0 - 1.0
        x, y, _ = projeter(gltf @ BLENDER_DEPUIS_GLTF.T, pose, resolution)
        dx, dy = x - colonnes, y - lignes
        vues.append({"vue": v, "biais_px": [round(float(dx.mean()), 2), round(float(dy.mean()), 2)],
                     "ecart_median_px": round(float(np.median(np.hypot(dx, dy))), 2),
                     "pas_de_quantification_px": round(pas, 2)})
    return {"dossier": str(d), "distance": distance,
            "ecart_intrinseques": float(np.abs(k - intrinseques(resolution)).max()),
            "ecart_poses_max": max(ecarts_poses), "vues": vues}


def main(arguments: list[str] | None = None) -> int:
    analyse = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    analyse.add_argument("glb", nargs="?")
    analyse.add_argument("reference", nargs="?", help="photo détourée (RGBA)")
    analyse.add_argument("sortie", nargs="?")
    analyse.add_argument("--resolution", type=int, default=RESOLUTION_RENDU)
    analyse.add_argument("--invite", default="")
    analyse.add_argument("--sans-pose-reference", action="store_true")
    analyse.add_argument("--verifier", metavar="DOSSIER_EXEMPLE", help="compare les lois à un exemple du dépôt")
    a = analyse.parse_args(arguments)
    if a.verifier:
        print(json.dumps(verifier_conventions(a.verifier), ensure_ascii=False, indent=1))
        return 0
    if not (a.glb and a.reference and a.sortie):
        analyse.error("glb, reference et sortie sont requis")
    r = preparer(a.glb, a.reference, a.sortie, resolution=a.resolution, invite=a.invite,
                 avec_pose_reference=not a.sans_pose_reference)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
