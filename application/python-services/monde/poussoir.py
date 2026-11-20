"""Le poussoir d'un vaporisateur s'enfonce, puis le jet part : l'appui est un vrai mouvement de pièce.

17/11/2026, Juan : « le pchit est mal fait… toutes les animations font juste tourner le décor ou les objets ».
Le pchit, c'est d'abord un doigt qui enfonce la pompe : la tête (poussoir) descend de quelques millimètres, le
liquide sous pression sort par la buse pendant que la tête est en bas, puis le ressort la remonte. Le modèle
reconstruit est un seul maillage : le poussoir y est retrouvé par la géométrie, à partir de la bouche repérée
sur la référence (`monde.reperage_emission`) :
- la pompe d'un flacon posé est verticale ; son axe passe par le centre de la section du poussoir à la hauteur
  de la bouche (cercle de Kåsa ajusté sur la tranche horizontale du maillage, limitée à la composante connexe
  qui touche la bouche : une oreille voisine n'y entre pas) ;
- le poussoir monte tant que la tranche garde ce rayon et descend jusqu'à la bague (rayon qui change de plus de
  25 %) ; ses sommets descendent de la course (cible de morphing glTF), avec une bande de raccord en bas ;
- le poids de la cible suit l'appui : enfoncée juste avant le jet, tenue pendant le jet, relâchée après.
Aucune coordonnée ni aucun sujet n'est écrit ici : seulement des mesures sur le maillage.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np


def _cercle(points: np.ndarray) -> tuple[np.ndarray, float]:
    """Cercle de Kåsa (moindres carrés algébriques) : centre (x, z) et rayon."""
    x, z = points[:, 0], points[:, 1]
    A = np.column_stack([x, z, np.ones_like(x)])
    b = x * x + z * z
    (a, c, e), *_ = np.linalg.lstsq(A, b, rcond=None)
    centre = np.array([a / 2.0, c / 2.0])
    return centre, float(math.sqrt(max(1e-12, e + centre @ centre)))


def _composante(points: np.ndarray, depart: np.ndarray, pas: float) -> np.ndarray:
    """Indices des points reliés à `depart` par des sauts de moins de `pas` (grille de hachage, croissance)."""
    if not len(points):
        return np.zeros(0, int)
    cles = np.floor(points / pas).astype(np.int64)
    cellules: dict[tuple, list[int]] = {}
    for i, k in enumerate(map(tuple, cles)):
        cellules.setdefault(k, []).append(i)
    graine = int(np.argmin(np.linalg.norm(points - depart, axis=1)))
    vus, pile = {graine}, [graine]
    while pile:
        i = pile.pop()
        cx, cz = cles[i]
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                for j in cellules.get((cx + dx, cz + dz), ()):
                    if j not in vus and np.linalg.norm(points[j] - points[i]) <= pas:
                        vus.add(j)
                        pile.append(j)
    return np.fromiter(vus, int)


def trouver_par_couleur(sommets: np.ndarray, couleurs: np.ndarray, bouche: np.ndarray, *,
                        y_min: float | None = None) -> dict[str, Any] | None:
    """La pièce qui porte la bouche, par sa MATIÈRE : région de sommets voisins (graphe de proximité : un maillage
    reconstruit est une soupe d'îlots) de même couleur que la pièce sous la bouche, bornée par la rupture de
    couleur (métal sombre du poussoir contre laiton de la bague et verre clair des oreilles du lapin, 17/11/2026 :
    une tranche horizontale emportait l'oreille, qui se déchirait)."""
    from scipy.spatial import cKDTree
    sommets = np.asarray(sommets, dtype=np.float64)
    couleurs = np.asarray(couleurs, dtype=np.float64)
    H = float(np.ptp(sommets[:, 1])) or 1.0
    arbre = cKDTree(sommets)
    _, proches = arbre.query(bouche, k=min(64, len(sommets)))
    c0 = np.median(couleurs[proches], axis=0)
    dispersion = float(np.median(np.linalg.norm(couleurs[proches] - c0, axis=1)))
    seuil = max(0.08, 2.5 * dispersion)
    autour = np.asarray(arbre.query_ball_point(bouche, r=0.15 * H), dtype=int)
    if len(autour) < 8:
        return None
    candidats = autour[np.linalg.norm(couleurs[autour] - c0, axis=1) < seuil]
    if len(candidats) < 8:
        return None
    sous_arbre = cKDTree(sommets[candidats])
    # pas du maillage : distance au plus proche voisin DISTINCT (les coutures d'UV dédoublent les sommets)
    distances = sous_arbre.query(sommets[candidats], k=min(8, len(candidats)))[0]
    distances = np.where(distances > 1e-9, distances, np.inf).min(axis=1)
    pas = float(np.median(distances[np.isfinite(distances)])) if np.isfinite(distances).any() else 0.01 * H
    rayon_lien = max(3.0 * pas, 1e-6)
    depart = int(np.argmin(np.linalg.norm(sommets[candidats] - bouche, axis=1)))
    vus = np.zeros(len(candidats), bool)
    vus[depart] = True
    front = np.array([depart])
    while len(front):
        voisins = sous_arbre.query_ball_point(sommets[candidats[front]], r=rayon_lien)
        nouveaux = np.unique(np.concatenate([np.asarray(v, dtype=int) for v in voisins])) if len(voisins) else np.zeros(0, int)
        nouveaux = nouveaux[~vus[nouveaux]]
        vus[nouveaux] = True
        front = nouveaux
    region = candidats[vus]
    if y_min is not None:                                      # sous l'arête de la référence : la bague, fixe
        region = region[sommets[region, 1] >= y_min]
    if len(region) < 20:
        return None
    p = sommets[region]
    hauteur = float(np.ptp(p[:, 1]))
    centre = p[:, [0, 2]].mean(axis=0)
    distance_region = np.linalg.norm(p[:, [0, 2]] - centre, axis=1)
    rayon = float(np.quantile(distance_region, 0.95))
    if not (0.004 * H < hauteur < 0.25 * H) or rayon > 0.12 * H:
        return None
    bas, haut = float(p[:, 1].min()), float(p[:, 1].max())
    rayon_interne = float(np.quantile(distance_region, 0.99))
    transition = max(rayon_interne - rayon, 3.0 * pas)
    rampe = 0.6 * hauteur
    radial = np.linalg.norm(sommets[:, [0, 2]] - centre, axis=1)
    # La couleur localise la pièce. Le déplacement est un champ continu, identique de part et d'autre
    # d'une couture UV, et rejoint le col immobile sans déplacer des sommets isolés en bloc.
    poids = (_lisser((sommets[:, 1] - bas) / rampe)
             * _lisser((haut + transition - sommets[:, 1]) / transition)
             * _lisser((rayon_interne + transition - radial) / transition))
    mobiles = np.flatnonzero(poids > 0.0)
    # La pente maximale du smoothstep vaut 3/2. Cette borne laisse la coordonnée verticale strictement
    # croissante après compression, même entre les sommets et à appui maximal.
    course_max = 0.9 * rampe / 1.5
    return {"axe_xz": centre.tolist(), "rayon": rayon, "bas": bas, "haut": haut,
            "hauteur": hauteur, "indices": mobiles, "poids": poids[mobiles], "sommets": len(mobiles),
            "course_max": course_max, "couleur": [round(float(c), 3) for c in c0], "seuil_couleur": round(seuil, 3)}


def _lisser(x: np.ndarray) -> np.ndarray:
    s = np.clip(x, 0.0, 1.0)
    return s * s * (3.0 - 2.0 * s)


def trouver(sommets: np.ndarray, bouche: np.ndarray, direction: np.ndarray, *,
            surface: np.ndarray | None = None) -> dict[str, Any] | None:
    """Le poussoir sous la bouche : axe, rayon, bas, haut, indices des sommets mobiles et leurs poids.

    La forme est mesurée sur `surface` (points tirés uniformément sur le maillage : un cylindre grossier n'a
    de sommets qu'à ses bords) ; les sommets à déplacer sont ensuite choisis dans la région trouvée."""
    sommets = np.asarray(sommets, dtype=np.float64)
    points = np.asarray(surface if surface is not None else sommets, dtype=np.float64)
    H = float(np.ptp(points[:, 1])) or 1.0
    epaisseur = 0.006 * H
    xz = points[:, [0, 2]]
    bouche_xz = np.asarray([bouche[0], bouche[2]], dtype=np.float64)
    tranche = np.flatnonzero((np.abs(points[:, 1] - bouche[1]) < epaisseur)
                             & (np.linalg.norm(xz - bouche_xz, axis=1) < 0.08 * H))
    if len(tranche) < 12:
        return None
    reliee = tranche[_composante(xz[tranche], bouche_xz, 0.012 * H)]
    if len(reliee) < 12:
        return None
    centre, rayon = _cercle(xz[reliee])
    for _ in range(2):                                        # rejette les points hors de l'anneau, réajuste
        ecart = np.abs(np.linalg.norm(xz[reliee] - centre, axis=1) - rayon)
        garde = reliee[ecart < 0.35 * rayon]
        if len(garde) < 8:
            break
        centre, rayon = _cercle(xz[garde])
    distance_bouche = float(np.linalg.norm(bouche_xz - centre))
    if not (0.003 * H < rayon < 0.09 * H) or abs(distance_bouche - rayon) > 0.6 * rayon + epaisseur:
        return None
    radial = np.linalg.norm(xz - centre, axis=1)
    pres = radial < 1.3 * rayon

    haut = bouche[1]
    niveau = bouche[1]
    while niveau < points[:, 1].max():
        niveau += epaisseur
        if not np.any(pres & (np.abs(points[:, 1] - niveau) < epaisseur)):
            break
        haut = niveau
    bas = bouche[1]
    niveau = bouche[1]
    autour = radial < 2.5 * rayon
    while niveau > bouche[1] - 0.25 * H:
        niveau -= epaisseur
        anneau = autour & (np.abs(points[:, 1] - niveau) < epaisseur)
        if anneau.sum() < 6:
            break
        r80 = float(np.quantile(radial[anneau], 0.8))
        if r80 > 1.25 * rayon or r80 < 0.75 * rayon:           # la bague (ou le col) commence
            break
        bas = niveau
    hauteur = haut - bas
    if hauteur < 2 * epaisseur:
        return None
    radial_s = np.linalg.norm(sommets[:, [0, 2]] - centre, axis=1)
    mobiles = np.flatnonzero((radial_s < 1.3 * rayon) & (sommets[:, 1] >= bas - 0.5 * epaisseur)
                             & (sommets[:, 1] <= haut + epaisseur))
    if len(mobiles) < 4:
        return None
    bande = max(epaisseur, 0.2 * hauteur)
    poids = _lisser((sommets[mobiles, 1] - bas) / bande)       # raccord doux contre la bague
    return {"axe_xz": centre.tolist(), "rayon": rayon, "bas": float(bas), "haut": float(haut), "hauteur": hauteur,
            "indices": mobiles, "poids": poids, "sommets": int(len(mobiles))}


def deplacements(poussoir: dict[str, Any], n_sommets: int, course: float) -> np.ndarray:
    """Cible de morphing (repère du maillage) : les sommets du poussoir descendent de `course`."""
    d = np.zeros((n_sommets, 3), dtype=np.float32)
    d[poussoir["indices"], 1] = -course * poussoir["poids"]
    return d


def cles_appui(debut_s: float, duree_s: float, boucle_s: float, maintien_s: float = 0.2,
               retour_s: float = 0.08) -> tuple[list[float], list[float]]:
    """Instants et poids de l'appui, dans l'ordre d'une vraie pompe : le poussoir DESCEND pendant le jet (le
    liquide sort du volume déplacé), tient en bas sans rien émettre, puis le ressort le remonte."""
    bas = debut_s + duree_s
    temps = [0.0, debut_s, bas, min(boucle_s, bas + maintien_s), min(boucle_s, bas + maintien_s + retour_s), boucle_s]
    poids = [0.0, 0.0, 1.0, 1.0, 0.0, 0.0]
    garde = [0] + [i for i in range(1, len(temps)) if temps[i] > temps[i - 1] + 1e-6]
    return [temps[i] for i in garde], [poids[i] for i in garde]
