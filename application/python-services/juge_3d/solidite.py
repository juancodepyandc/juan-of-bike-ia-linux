"""Solidité d'un maillage : est-ce un volume fermé, une plaque, ou une coque (feuille emboutie) ?

Mesures, toutes sans dimension et indépendantes du découpage en triangles, de l'indexation et de l'unité :

- **ouverture** : longueur des bords libres rapportée à la racine de l'aire. Une surface fermée vaut 0, un
  carré 4, une demi-sphère 2,5.
- **morceaux** : composantes connexes après soudure, part d'aire de chacune, et écart au reste de l'objet. Un
  morceau qui touche le reste (directement ou par une chaîne de pièces) est une pièce ; un morceau séparé par
  du vide est un fragment flottant.
- **intérieur visible** : depuis 26 directions, part des rayons dont la première surface rencontrée présente
  son envers. Un solide fermé vaut 0 ; une coque ouverte vue de dos vaut 1.
- **épaisseur traversante** : le long de chaque direction, distance entre la première et la dernière surface,
  rapportée à la largeur de la silhouette. Une boule vaut 0,75 ; une feuille de papier 0,0004.
- **emboutissage** : le long de la direction la plus mince, corrélation entre le relief de la face et la
  position du dos. Un volume plein a un dos qui s'éloigne quand la face avance (corrélation négative) ; une
  feuille emboutie a un dos qui suit la face (corrélation proche de +1) avec un relief bien plus grand que
  son épaisseur. C'est la signature d'une reconstruction 2.5D : une photo extrudée, sans arrière.

Le module mesure ; il ne juge pas. Une vraie coque (bol, masque posé seul, feuille d'arbre) a légitimement la
forme `coque` : c'est le verdict, qui connaît la demande, qui dit si cette forme était attendue.

Les rayons sont parallèles, un par pixel d'une grille. Chaque face assez grande pour contenir un centre de
pixel est tramée exactement (test barycentrique) ; les faces plus petites qu'un dixième de pixel, qui
n'existent que dans les maillages très denses, sont posées par leur centre. Un cube de 12 triangles et un
maillage de 600 000 faces sont ainsi mesurés de la même façon, sur processeur, en quelques secondes.
"""
from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d import maillage as lecture

SCHEMA = "aurora.juge-3d.solidite.v1"

# Définitions géométriques (pas des seuils de qualité) : elles nomment une forme, elles ne la condamnent pas.
RESOLUTION = 256                  # rayons par côté
FACE_TRAMEE_PX2 = 0.1             # aire projetée (pixels²) à partir de laquelle une face est tramée exactement
CANDIDATS_PAR_LOT = 4_000_000     # pixels candidats traités d'un coup pendant le tramage
RASANT = 0.2                      # cosinus sous lequel un envers vu de profil n'est pas compté
CONTACT_RELATIF = 0.005           # deux pièces plus proches que 0,5 % de la diagonale se touchent
POINTS_DE_SURFACE = 200_000       # points répartis sur la surface pour mesurer l'écart entre morceaux
ENFERME_PART_DES_RAYONS = 0.95    # part des rayons d'une direction qui trouvent le fragment entre deux surfaces
ENFERME_DIRECTIONS_MANQUEES = 0   # un fragment inclus est enfermé sous TOUTES les directions examinées
COQUE_CORRELATION = 0.8           # le dos suit la face
COQUE_RELIEF_SUR_EPAISSEUR = 3.0  # le relief dépasse trois fois l'épaisseur
COQUE_EPAISSEUR_SUR_LARGEUR = 0.15
PLAQUE_EPAISSEUR_SUR_LARGEUR = 0.05

_NOMBRE_PLASTIQUE = 1.32471795724474602596


def directions() -> np.ndarray:
    """Les 26 directions d'un cube : 6 faces, 12 arêtes, 8 coins. Les 13 premières ne sont jamais opposées."""
    toutes = [np.array(v, dtype=np.float64) for v in itertools.product((-1, 0, 1), repeat=3) if any(v)]
    demi = [v for v in toutes if tuple(v) > tuple(-v)]
    return np.array([v / np.linalg.norm(v) for v in demi + [-v for v in demi]])


def _repere(direction: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    haut = np.array([0.0, 1.0, 0.0]) if abs(direction[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    droite = np.cross(haut, direction)
    droite /= np.linalg.norm(droite)
    return droite, np.cross(direction, droite)


def _points_sur_faces(triangles: np.ndarray, nombre: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """`nombre[i]` points sur la face i (son centre quand il n'y en a qu'un). Rend (face, point)."""
    face = np.repeat(np.arange(len(triangles)), nombre)
    rang = np.arange(len(face)) - np.repeat(np.cumsum(nombre) - nombre, nombre)
    # Suite à faible discordance (Roberts) : déterministe, sans tirage, uniforme sur le triangle.
    r1 = (0.5 + (rang + 1) / _NOMBRE_PLASTIQUE) % 1.0
    r2 = (0.5 + (rang + 1) / _NOMBRE_PLASTIQUE ** 2) % 1.0
    racine = np.sqrt(r1)
    b0, b1, b2 = 1.0 - racine, racine * (1.0 - r2), racine * r2
    seul = np.repeat(nombre == 1, nombre)
    b0[seul] = b1[seul] = b2[seul] = 1.0 / 3.0
    t = triangles[face]
    return face, b0[:, None] * t[:, 0] + b1[:, None] * t[:, 1] + b2[:, None] * t[:, 2]


def _tramer(triangles: np.ndarray, direction: np.ndarray, centre: np.ndarray, rayon: float,
            resolution: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rencontres des rayons parallèles à `direction` avec les faces. Rend (face, pixel, profondeur)."""
    droite, haut = _repere(direction)
    echelle = 0.5 * (resolution - 1) / rayon
    relatif = triangles - centre
    x = relatif @ droite * echelle + 0.5 * (resolution - 1)
    y = relatif @ haut * echelle + 0.5 * (resolution - 1)
    z = relatif @ direction
    aire2 = (y[:, 1] - y[:, 2]) * (x[:, 0] - x[:, 2]) + (x[:, 2] - x[:, 1]) * (y[:, 0] - y[:, 2])
    grande = np.abs(aire2) * 0.5 >= FACE_TRAMEE_PX2
    faces, pixels, profondeurs = [], [], []

    # Faces minuscules d'un maillage très dense : leur centre suffit, dix au moins tombent dans chaque pixel.
    petite = np.flatnonzero(~grande)
    if len(petite):
        cx = np.rint(x[petite].mean(axis=1)).astype(np.int64)
        cy = np.rint(y[petite].mean(axis=1)).astype(np.int64)
        dedans = (cx >= 0) & (cx < resolution) & (cy >= 0) & (cy < resolution)
        faces.append(petite[dedans])
        pixels.append(cy[dedans] * resolution + cx[dedans])
        profondeurs.append(z[petite].mean(axis=1)[dedans])

    # Les autres : test barycentrique des centres de pixels de leur boîte englobante.
    f = np.flatnonzero(grande)
    if len(f):
        x0 = np.clip(np.ceil(x[f].min(axis=1)), 0, resolution - 1).astype(np.int64)
        x1 = np.clip(np.floor(x[f].max(axis=1)), 0, resolution - 1).astype(np.int64)
        y0 = np.clip(np.ceil(y[f].min(axis=1)), 0, resolution - 1).astype(np.int64)
        y1 = np.clip(np.floor(y[f].max(axis=1)), 0, resolution - 1).astype(np.int64)
        largeur = np.maximum(x1 - x0 + 1, 0)
        candidats = largeur * np.maximum(y1 - y0 + 1, 0)
        utile = candidats > 0
        f, x0, y0, largeur, candidats = f[utile], x0[utile], y0[utile], largeur[utile], candidats[utile]
        bornes = np.searchsorted(np.cumsum(candidats), np.arange(0, candidats.sum() + CANDIDATS_PAR_LOT,
                                                                 CANDIDATS_PAR_LOT))
        bornes = np.unique(np.concatenate([[0], bornes, [len(f)]]))
        for debut, fin in zip(bornes[:-1], bornes[1:]):
            if fin <= debut:
                continue
            n = candidats[debut:fin]
            local = np.repeat(np.arange(debut, fin), n)
            rang = np.arange(len(local)) - np.repeat(np.cumsum(n) - n, n)
            px = x0[local] + rang % largeur[local]
            py = y0[local] + rang // largeur[local]
            g = f[local]
            l0 = ((y[g, 1] - y[g, 2]) * (px - x[g, 2]) + (x[g, 2] - x[g, 1]) * (py - y[g, 2])) / aire2[g]
            l1 = ((y[g, 2] - y[g, 0]) * (px - x[g, 2]) + (x[g, 0] - x[g, 2]) * (py - y[g, 2])) / aire2[g]
            l2 = 1.0 - l0 - l1
            dedans = (l0 >= -1e-9) & (l1 >= -1e-9) & (l2 >= -1e-9)
            faces.append(g[dedans])
            pixels.append((py * resolution + px)[dedans])
            profondeurs.append((l0 * z[g, 0] + l1 * z[g, 1] + l2 * z[g, 2])[dedans])
    if not faces:
        vide = np.zeros(0, dtype=np.int64)
        return vide, vide, np.zeros(0)
    return np.concatenate(faces), np.concatenate(pixels), np.concatenate(profondeurs)


def _vue(pixel: np.ndarray, profondeur: np.ndarray, cote: np.ndarray, rayon: float,
         resolution: int) -> dict[str, np.ndarray]:
    """Première et dernière surface de chaque rayon, et côté présenté par la première."""
    ordre = np.lexsort((profondeur, pixel))
    pixel_trie, profondeur_triee = pixel[ordre], profondeur[ordre]
    debut = np.ones(len(ordre), dtype=bool)
    debut[1:] = pixel_trie[1:] != pixel_trie[:-1]
    fin = np.ones(len(ordre), dtype=bool)
    fin[:-1] = debut[1:]
    couverts = pixel_trie[debut]
    proche = np.full(resolution * resolution, np.nan)
    loin = np.full(resolution * resolution, np.nan)
    proche[couverts] = profondeur_triee[debut]
    loin[pixel_trie[fin]] = profondeur_triee[fin]
    # Côté de la première surface. Ce qui se trouve à moins d'un pixel et demi derrière elle lui appartient
    # encore (les faces posées par leur centre ne sont situées qu'au pixel près). Un endroit dans cette couche,
    # même vu de profil, suffit à dire que le rayon a rencontré l'extérieur de l'objet ; un envers n'y compte
    # que s'il est franchement tourné vers le regard.
    tolerance = 1.5 * (2.0 * rayon / (resolution - 1))
    dans_la_couche = profondeur - proche[pixel] <= tolerance
    envers = np.bincount(pixel[dans_la_couche & (cote > RASANT)], minlength=resolution * resolution)
    endroit = np.bincount(pixel[dans_la_couche & (cote < 0)], minlength=resolution * resolution)
    return {"proche": proche, "loin": loin, "couverts": couverts,
            "interieur": (envers > 0) & (endroit == 0), "double_nappe": (envers > 0) & (endroit > 0)}


def _aretes(faces: np.ndarray, sommets: np.ndarray) -> dict[str, Any]:
    extremites = np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
    cle = extremites[:, 0] * (len(sommets) + 1) + extremites[:, 1]
    _, premier, compte = np.unique(cle, return_index=True, return_counts=True)
    uniques = extremites[premier]
    longueur = np.linalg.norm(sommets[uniques[:, 0]] - sommets[uniques[:, 1]], axis=1)
    return {"aretes": uniques, "compte": compte, "longueur": longueur}


def _morceaux(soude: lecture.Maillage, aretes: dict[str, Any], aire_faces: np.ndarray,
              diagonale: float) -> tuple[dict[str, Any], np.ndarray]:
    """Rend le rapport des morceaux et, pour chaque face, si elle appartient à un fragment flottant."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    n = len(soude.sommets)
    a = aretes["aretes"]
    graphe = coo_matrix((np.ones(len(a), dtype=np.int8), (a[:, 0], a[:, 1])), shape=(n, n))
    _, etiquette = connected_components(graphe, directed=False)
    identifiants, morceau_face = np.unique(etiquette[soude.faces[:, 0]], return_inverse=True)
    morceau_face = morceau_face.reshape(-1)
    nombre_morceaux = len(identifiants)
    aire = np.bincount(morceau_face, weights=aire_faces, minlength=nombre_morceaux)
    part = aire / max(float(aire.sum()), 1e-300)
    ordre = np.argsort(-part)
    principal = int(ordre[0])

    # Écart mesuré entre SURFACES et non entre sommets : une petite pièce posée au milieu d'une grande face
    # plane est loin de tout sommet de cette face. Les points suivent l'aire, au moins un par face.
    par_face = np.maximum(1, np.ceil(aire_faces / max(float(aire.sum()), 1e-300) * POINTS_DE_SURFACE)).astype(np.int64)
    face, points = _points_sur_faces(soude.triangles, par_face)
    morceau_point = morceau_face[face]
    pas = float(np.sqrt(aire.sum() / len(points)))
    # Deux surfaces en contact sont vues à un pas d'échantillonnage près : le contact tolère deux pas.
    contact = max(CONTACT_RELATIF * diagonale, 2.0 * pas)

    # Une pièce est attachée si elle touche le morceau principal, ou une pièce déjà attachée (chaîne).
    attache = np.zeros(nombre_morceaux, dtype=bool)
    attache[principal] = True
    ecart = np.zeros(nombre_morceaux)
    while not attache.all():
        libres = np.flatnonzero(~attache[morceau_point])
        distance, _ = cKDTree(points[attache[morceau_point]]).query(points[libres], k=1)
        plus_proche = np.full(nombre_morceaux, np.inf)
        np.minimum.at(plus_proche, morceau_point[libres], distance)
        ecart[~attache] = plus_proche[~attache]
        nouveaux = ~attache & (plus_proche <= contact)
        if not nouveaux.any():
            break
        attache |= nouveaux
    flottant = ~attache
    detail = [{"part_aire": round(float(part[i]), 6), "ecart_relatif": round(float(ecart[i] / diagonale), 6),
               "flottant": bool(flottant[i])} for i in ordre[1:21]]
    rapport = {"nombre": int(nombre_morceaux), "part_aire_du_principal": round(float(part[principal]), 6),
               "flottants": int(flottant.sum()), "part_aire_flottante": round(float(part[flottant].sum()), 6),
               "contact_relatif": round(contact / diagonale, 6), "secondaires": detail}
    rapport["_morceau_face"], rapport["_flottant"] = morceau_face, flottant
    return rapport, flottant[morceau_face]


def _voter_l_inclusion(face: np.ndarray, pixel: np.ndarray, profondeur: np.ndarray, morceau_face: np.ndarray,
                       flottant: np.ndarray, enferme: np.ndarray, vu: np.ndarray, resolution: int,
                       tolerance: float) -> None:
    """Pour une direction : chaque fragment flottant est-il pris entre deux surfaces du corps ?

    Le corps est l'ensemble des pièces attachées. Le long d'un rayon, un point est enfermé s'il se trouve
    strictement entre la première et la dernière surface du corps. La mesure ne dépend pas du découpage en
    triangles (elle ne compte pas les traversées, elle compare des profondeurs).
    """
    morceau = morceau_face[face]
    du_corps = ~flottant[morceau]
    if not du_corps.any() or du_corps.all():
        return
    premier = np.full(resolution * resolution, np.inf)
    dernier = np.full(resolution * resolution, -np.inf)
    np.minimum.at(premier, pixel[du_corps], profondeur[du_corps])
    np.maximum.at(dernier, pixel[du_corps], profondeur[du_corps])
    px, z, m = pixel[~du_corps], profondeur[~du_corps], morceau[~du_corps]
    dedans = (z > premier[px] + tolerance) & (z < dernier[px] - tolerance)
    total = np.bincount(m, minlength=len(flottant))
    pris = np.bincount(m, weights=dedans, minlength=len(flottant))
    presents = total > 0
    vu[presents] += 1
    enferme[presents & (pris >= ENFERME_PART_DES_RAYONS * total)] += 1


def faces_flottantes(maillage: lecture.Maillage) -> np.ndarray:
    """Pour chaque face d'un maillage SOUDÉ : vrai si elle appartient à un fragment séparé du reste par du vide."""
    if len(maillage.faces) == 0:
        return np.zeros(0, dtype=bool)
    diagonale = float(np.linalg.norm(np.ptp(maillage.sommets, axis=0)))
    # Toute pièce séparée du reste par du vide, inclusions comprises : pour nettoyer un sujet d'un seul tenant,
    # un débris caché à l'intérieur reste un débris.
    return _morceaux(maillage, _aretes(maillage.faces, maillage.sommets), lecture.aires(maillage), diagonale)[1]


def mesurer(source: str | Path | lecture.Maillage, resolution: int = RESOLUTION) -> dict[str, Any]:
    """Mesure la solidité d'un fichier ou d'un maillage déjà lu. Rend un dictionnaire sérialisable."""
    brut = source if isinstance(source, lecture.Maillage) else lecture.lire(source)
    rapport: dict[str, Any] = {"schema": SCHEMA,
                               "fichier": None if isinstance(source, lecture.Maillage) else str(source),
                               "limites": list(brut.limites)}
    soude = lecture.souder(brut) if len(brut.faces) else brut
    if len(soude.faces) == 0:
        rapport.update({"mesurable": False, "forme": "vide"})
        rapport["limites"].append("aucun triangle mesurable dans le fichier")
        return rapport
    aire_faces = lecture.aires(soude)
    aire = float(aire_faces.sum())
    etendue = np.ptp(soude.sommets, axis=0)
    diagonale = float(np.linalg.norm(etendue))
    centre = 0.5 * (soude.sommets.max(axis=0) + soude.sommets.min(axis=0))
    rayon = float(np.linalg.norm(soude.sommets - centre, axis=1).max()) or 1.0

    aretes = _aretes(soude.faces, soude.sommets)
    bord = aretes["compte"] == 1
    multiple = aretes["compte"] > 2
    rapport.update({
        "mesurable": True,
        "sommets_fichier": int(len(brut.sommets)), "sommets_soudes": int(len(soude.sommets)),
        "faces": int(len(soude.faces)), "faces_degenerees_retirees": int(len(brut.faces) - len(soude.faces)),
        "etendue": [round(float(v), 6) for v in etendue],
        "bords": {"aretes_libres": int(bord.sum()), "aretes_multiples": int(multiple.sum()),
                  "ouverture": round(float(aretes["longueur"][bord].sum() / np.sqrt(aire)), 6),
                  "multiplicite": round(float(aretes["longueur"][multiple].sum() / np.sqrt(aire)), 6)},
        "morceaux": _morceaux(soude, aretes, aire_faces, diagonale)[0],
    })
    morceau_face = rapport["morceaux"].pop("_morceau_face")
    flottant = rapport["morceaux"].pop("_flottant")
    enferme = np.zeros(len(flottant), dtype=np.int64)
    vu = np.zeros(len(flottant), dtype=np.int64)

    triangles = soude.triangles
    normale = lecture.normales(soude)
    pixel_monde = 2.0 * rayon / (resolution - 1)
    interieur_px = double_px = couvert_px = 0
    pire = {"part": -1.0, "direction": None}
    axes = []
    for rang, d in enumerate(directions()):
        face, pixel, profondeur = _tramer(triangles, d, centre, rayon, resolution)
        if len(face) == 0:
            continue
        if rang < 13 and flottant.any():
            _voter_l_inclusion(face, pixel, profondeur, morceau_face, flottant, enferme, vu, resolution,
                               1.5 * pixel_monde)
        vue = _vue(pixel, profondeur, normale[face] @ d, rayon, resolution)
        n_couverts = len(vue["couverts"])
        n_interieur = int(vue["interieur"].sum())
        interieur_px += n_interieur
        double_px += int(vue["double_nappe"].sum())
        couvert_px += n_couverts
        if n_interieur / n_couverts > pire["part"]:
            pire = {"part": n_interieur / n_couverts, "direction": [round(float(v), 3) for v in -d]}
        if rang < 13 and n_couverts >= 16:
            avant, arriere = -vue["proche"][vue["couverts"]], -vue["loin"][vue["couverts"]]
            largeur = float(np.sqrt(n_couverts) * pixel_monde)
            mediane = float(np.median(avant - arriere))
            # Le relief est ce qui reste une fois l'inclinaison retirée : une plaque plane regardée de biais
            # présente deux faces parallèles et inclinées, qui ne sont pas un emboutissage.
            ligne, colonne = np.divmod(vue["couverts"], resolution)
            base = np.column_stack([colonne, ligne, np.ones(n_couverts)]).astype(np.float64)
            avant = avant - base @ np.linalg.lstsq(base, avant, rcond=None)[0]
            arriere = arriere - base @ np.linalg.lstsq(base, arriere, rcond=None)[0]
            relief = float(np.percentile(avant, 95) - np.percentile(avant, 5))
            # Une face plane n'a aucun relief à suivre : la corrélation est alors sans objet.
            plan = 1e-6 * rayon
            suit = float(np.corrcoef(avant, arriere)[0, 1]) if np.std(avant) > plan and np.std(arriere) > plan else 0.0
            axes.append({"direction": [round(float(v), 3) for v in d],
                         "epaisseur_sur_largeur": mediane / largeur,
                         "relief_sur_epaisseur": relief / max(mediane, 1e-9 * rayon),
                         "relief_sur_largeur": relief / largeur,
                         "correlation_face_dos": suit})

    # Un fragment enfermé dans le corps sous toutes les directions est une INCLUSION (un objet pris dans un
    # volume transparent, une bulle), pas un débris flottant : il est compté à part.
    inclus = flottant & (vu > 0) & (enferme >= vu - ENFERME_DIRECTIONS_MANQUEES)
    aire_par_morceau = np.bincount(morceau_face, weights=aire_faces, minlength=len(flottant))
    rapport["morceaux"]["inclus"] = int(inclus.sum())
    rapport["morceaux"]["flottants"] = int((flottant & ~inclus).sum())
    rapport["morceaux"]["part_aire_flottante"] = round(float(aire_par_morceau[flottant & ~inclus].sum() / aire), 6)
    rapport["morceaux"]["part_aire_incluse"] = round(float(aire_par_morceau[inclus].sum() / aire), 6)

    rapport["interieur_visible"] = {
        "part": round(interieur_px / max(couvert_px, 1), 6),
        "pire_vue": {"part": round(max(pire["part"], 0.0), 6), "regard_depuis": pire["direction"]},
        "part_double_nappe": round(double_px / max(couvert_px, 1), 6)}
    if not axes:
        rapport.update({"epaisseur": None, "forme": "indéterminée"})
        rapport["limites"].append("silhouette trop petite pour mesurer l'épaisseur")
        return rapport

    # Une coque l'est le long d'UNE direction : celle où son dos suit sa face. La chercher seulement dans la
    # direction la plus mince la manque dès que plusieurs directions sont à égalité (une calotte ouverte a une
    # épaisseur médiane nulle sous plusieurs angles). Chaque direction est donc examinée.
    def est_une_coque(a: dict[str, Any]) -> bool:
        return (a["correlation_face_dos"] > COQUE_CORRELATION
                and a["relief_sur_epaisseur"] > COQUE_RELIEF_SUR_EPAISSEUR
                and a["epaisseur_sur_largeur"] < COQUE_EPAISSEUR_SUR_LARGEUR)

    mince = min(axes, key=lambda a: a["epaisseur_sur_largeur"])
    coques = [a for a in axes if est_une_coque(a)]
    if coques:
        forme, temoin = "coque", max(coques, key=lambda a: a["correlation_face_dos"])
    elif mince["epaisseur_sur_largeur"] < PLAQUE_EPAISSEUR_SUR_LARGEUR:
        forme, temoin = "plaque", mince
    else:
        forme, temoin = "volume", mince
    rapport["epaisseur"] = {
        "direction": temoin["direction"],
        "epaisseur_sur_largeur": round(temoin["epaisseur_sur_largeur"], 6),
        "relief_sur_epaisseur": round(min(temoin["relief_sur_epaisseur"], 1e9), 4),
        "relief_sur_largeur": round(temoin["relief_sur_largeur"], 6),
        "correlation_face_dos": round(temoin["correlation_face_dos"], 4),
        "epaisseur_sur_largeur_minimale": round(mince["epaisseur_sur_largeur"], 6),
        "epaisseur_sur_largeur_maximale": round(max(a["epaisseur_sur_largeur"] for a in axes), 6),
        "axes": [{"direction": a["direction"],
                  "epaisseur_sur_largeur": round(a["epaisseur_sur_largeur"], 6),
                  "relief_sur_epaisseur": round(min(a["relief_sur_epaisseur"], 1e9), 4),
                  "correlation_face_dos": round(a["correlation_face_dos"], 4)} for a in axes]}
    rapport["forme"] = forme
    rapport["definitions"] = {
        "coque": "le dos suit la face (corrélation > %.1f), relief > %.0f × épaisseur, épaisseur < %.2f × largeur"
                 % (COQUE_CORRELATION, COQUE_RELIEF_SUR_EPAISSEUR, COQUE_EPAISSEUR_SUR_LARGEUR),
        "plaque": "épaisseur < %.2f × largeur, sans emboutissage" % PLAQUE_EPAISSEUR_SUR_LARGEUR,
        "volume": "tout le reste"}
    return rapport


def main(arguments: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    if not arguments:
        print("usage: python -m juge_3d.solidite FICHIER [FICHIER...]", file=sys.stderr)
        return 2
    for chemin in arguments:
        print(json.dumps(mesurer(chemin), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
