"""Donner à un maillage la CONSTRUCTION qu'un style demande : facettes planes, ou blocs alignés sur une grille.

Un style qui change la forme (« low-poly », « en cubes ») doit la changer réellement : peindre des facettes dans
la texture d'une surface lisse et dense ne fait pas un modèle à facettes. Les deux constructions repartent du
VOLUME du sujet, jamais d'un gabarit : aucune dimension, aucune couleur et aucun nom de sujet n'y figurent.

Volume. Les maillages reconstruits sont rarement fermés (bords libres, nappes doublées). Le volume est lu sur
une grille régulière par des rayons parallèles aux trois axes, tramés exactement (test barycentrique) : un point
est intérieur quand au moins deux des trois rayons qui y passent ont traversé la surface un nombre impair de
fois avant lui. Un trou dans la surface ne fausse qu'une colonne de rayons d'un axe, que les deux autres axes
corrigent. Une ENTRÉE OUVERTE est donc refermée par son propre volume : un petit trou est bouché, une calotte
ouverte devient le solide que fermerait sa corde. Une nappe qui n'enferme aucun volume ne donne rien, et le
rapport le dit.

- `facetter` : le volume est lu comme l'union du solide et d'une coque de 0,6 pas autour de la surface (une
  vitre ou une tige plus mince qu'un pas ne disparaît pas entre deux nœuds), sa surface extraite par cubes
  marchants sur la distance signée, puis réduite par effondrement d'arêtes à erreur quadrique — en gardant à
  chaque tour une variété fermée (condition de lien, aucune face retournée) — jusqu'au PLUS PETIT nombre de
  faces qui tient le critère `erreur_de_forme` : le 99e centile de la distance de la surface d'origine aux
  facettes ne dépasse celui du volume relu que de cette erreur, rapportée à la diagonale. Le nombre de faces en
  découle et suit la forme : une boule en reçoit peu, une partie fine et détaillée davantage. Chaque facette
  reçoit la moyenne, en lumière linéaire, de l'albédo de la surface d'origine qui s'y projette (point de la
  surface d'origine → facette la plus proche), portée par des couleurs de sommets ; les sommets sont dédoublés
  et portent la normale de leur face (ombrage par facette).
- `en_blocs` : le volume est rempli sur une grille de cubes alignée sur les axes (`cellules` le long de la plus
  grande dimension). Un cube est plein quand son centre est intérieur OU à moins d'une demi-cellule de la
  surface : aucune partie plus mince qu'un cube ne disparaît, au prix d'un débord d'au plus une demi-cellule.
  Les contacts par une seule arête ou un seul coin (configurations critiques de Latecki) sont comblés par le
  cube le plus intérieur, sans quoi la surface ne serait pas une variété. Chaque cube prend la couleur moyenne
  de la surface d'origine qu'il contient, ou à défaut celle du point de surface le plus proche ; seules les
  faces visibles sont gardées. Les faces coplanaires de même couleur ne sont PAS fusionnées : une fusion crée
  des jonctions en T (un sommet au milieu de l'arête d'une autre face), qui rouvrent la surface.

Les deux écrivent à côté puis remplacent, après VÉRIFICATION par la mesure du fichier écrit, relu : volume fermé
(aucune arête libre ni multiple, `juge_3d.solidite`), pas de fragment flottant de plus qu'à l'entrée, écart de
forme (distance de la surface d'origine à la nouvelle, 99e centile pondéré par l'aire) sous la borne de la
construction. La distance inverse (de la nouvelle surface à l'origine) est rapportée sans être exigée :
refermer une entrée ouverte ajoute légitimement une surface loin de tout point d'origine. Sinon le fichier n'est pas écrit et le rapport dit pourquoi. La
construction elle-même est mesurée par `juge_3d.style` et rapportée.

Matière : rugosité et métal moyens de chaque matériau d'origine sont reportés sur un matériau de sortie (une
primitive par matériau d'origine, la facette ou le cube allant au matériau qui en couvre le plus). Ce qui n'a
pas de sens par facette sans texture est perdu et nommé : cartes de normales, d'occlusion, d'émission, variation
de rugosité et de métal, extensions de matière, transparence, peau et animations.

    python style_geometrique.py facettes|blocs ENTREE.glb SORTIE.glb [--erreur-de-forme E] [--cellules N]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from juge_3d import maillage as lecture  # noqa: E402
from juge_3d import solidite, style  # noqa: E402
from scipy.spatial import cKDTree  # noqa: E402

SCHEMA = "aurora.style-geometrique.v1"

# Erreur de forme : un demi-centième de la diagonale, cinq pixels d'une vue d'ensemble de mille — la silhouette
# ne change pas à l'œil. C'est la flèche entre une facette et la courbe qu'elle remplace qui fixe la taille des
# facettes : sur une boule de rayon R, une facette sécante dont le cercle circonscrit a le rayon r s'écarte de
# ±r²/(4R) de part et d'autre de la surface. Le critère admet l'écart du volume relu plus l'erreur demandée
# (≈ 0,0082 de la diagonale au défaut), d'où au moins ~150 faces pour une boule ; la réduction en donne 226
# (mesuré le 28/11/2026, facettes_unitaire.jsonl), contre 580 quand les sommets ne pouvaient rester que sur la
# surface lue (21/11/2026). Un pavé, quelle que soit son orientation, en garde 12 à 14.
ERREUR_DE_FORME = 0.005
# Pas du volume : l'erreur admise. Les cubes marchants interpolent la distance signée entre nœuds et placent la
# surface à une fraction de pas près ; la coque qui garde les parties minces (EPAISSISSEMENT) en prend 0,6.
NOEUDS_PAR_ERREUR = 1.0
# Un peu plus d'un demi-pas : toute nappe, où qu'elle passe entre deux couches de nœuds, en a une à moins de ρ.
EPAISSISSEMENT = 0.6
# Ce que la lecture du volume s'autorise, en pas : la coque des parties minces (0,6), le placement de la surface
# par les cubes marchants entre deux nœuds (un demi-pas) et la distance lue au point de surface le plus proche,
# espacés d'un demi-pas (un demi-pas). La borne de l'écart des facettes y ajoute l'erreur de forme demandée.
LECTURE_DU_VOLUME_EN_PAS = EPAISSISSEMENT + 0.5 + 0.5
# La recherche du nombre de faces vise 90 % de la borne : la vérification relit le fichier écrit avec d'autres
# points, dont la lecture de l'écart diffère de quelques pour cent.
MARGE_DE_RECHERCHE = 0.9
# Aire d'une boule de deux pas de rayon (16π pas²) : sous elle, une composante du volume relu n'est pas résolue.
BULLE_EN_PAS2 = 16.0 * np.pi
# Paliers de la réduction : l'écart est mesuré chaque fois que le nombre de faces a baissé de 30 %, puis, à
# partir du dernier palier tenu, de 3 % : le résultat est à 3 % près le plus petit nombre de faces tenu.
PALIERS = (0.7, 0.97)
# Sélections par tour : une arête refusée est écartée et la sélection refaite, au plus huit fois.
SELECTIONS_PAR_TOUR = 8
# Fraction des arêtes effondrables, les moins chères de toute la surface, candidates à chaque tour : le lot suit
# l'ordre glouton de Garland et Heckbert (la moins chère d'abord) à un huitième près.
LOT_GLOBAL = 0.125
# Pseudo-inverse de la quadrique : une direction dont la valeur propre est sous ce millième de la plus grande
# n'est pas contrainte par les plans voisins (seuil de Lindstrom).
PSEUDO_INVERSE_RELATIVE = 1e-3
# Fin de la recherche, un effondrement à la fois : elle s'arrête après huit effondrements de suite mesurés
# au-delà de la visée, et ne mesure pas plus de 96 fois (un quart de seconde la mesure sur un pavé).
ECHECS_UNITAIRES = 8
MESURES_UNITAIRES = 96
# Une face voisine d'un effondrement ne doit pas tourner de plus de 75° : au-delà, elle se replie sur ses voisines.
COS_RETOURNEMENT = float(np.cos(np.radians(75.0)))
# Le 99e centile de 50 000 points d'origine pris à pas régulier est connu au demi-millième de rang près.
TEMOINS_DE_RECHERCHE = 50_000
# Trente-deux cubes le long de la plus grande dimension : un cube couvre trente pixels d'une vue d'ensemble
# de mille et se lit comme un cube, et une partie d'un dixième de la taille garde trois cubes (au-delà des
# deux qu'exige l'échantillonnage de Nyquist).
CELLULES = 32
# Un cube plein déborde d'au plus une demi-cellule et ses coins sont à √3/2 cellule de son centre : la diagonale
# d'une cellule borne l'écart des blocs. Celui des facettes est la lecture du volume plus l'erreur de forme.
ECART_BLOCS_EN_CELLULES = float(np.sqrt(3.0))
QUANTILE_ECART = 0.99
# Points de surface des blocs : au moins trois par cellule, pour que la distance lue au point le plus proche ne
# se trompe que d'une fraction de cellule ; bornés pour la mémoire (le plafond est dit dans `limites`).
POINTS_PAR_PAS = 3.0
POINTS_MIN, POINTS_MAX = 200_000, 2_500_000
NOEUDS_MAX = 8_000_000
CANDIDATS_PAR_LOT = 4_000_000
# Les colonnes de rayons et les points testés sont décalés d'une fraction irrationnelle de pas : une arête ou un
# sommet ne tombe jamais exactement sur un rayon (il serait compté deux fois), ni une face sur un point testé.
DECALAGE = (np.sqrt(2.0) - 1.0) * 1e-3, (np.sqrt(3.0) - 1.0) * 1e-3, (np.sqrt(5.0) - 2.0) * 1e-3
# Deux traversées d'une même colonne à moins d'un milliardième de pas l'une de l'autre sont une nappe doublée.
DOUBLON_EN_PAS = 1e-9
# Précision des coordonnées lues : un GLB les stocke en flottants de 32 bits (2⁻²³ en relatif), et la lecture
# en repère monde en ajoute quelques arrondis. Une étendue qui vaut un nombre entier de pas à cette précision
# près EST ce nombre entier : sans quoi la même forme en mètres et en millimètres gagne ou perd une couche de
# cubes (mesuré le 28/11/2026 : 386 cubes contre 306 ; une tolérance de 1e-9 pas était sous cette précision).
PRECISION_DES_COORDONNEES = 4.0 * float(np.finfo(np.float32).eps)
# Recherche du plus proche point en temps borné (voir `_Semis`). Chaque finesse compte seize fois moins de points
# que la précédente (espacement × 4) et ne répond qu'aux requêtes à moins de seize de ses espacements ; une
# réponse d'une finesse plus grossière surestime la distance d'au plus 4/16² = 1,6 %.
RAPPORT_DE_FINESSE = 16
PORTEE_EN_ESPACEMENTS = 16.0
POINTS_DE_LA_FINESSE_LA_PLUS_GROSSIERE = 2048
SUREVALUATION_LOIN = 4.0 / PORTEE_EN_ESPACEMENTS ** 2
# Grille des blocs : mémoire de travail par cellule, mesurée sur la construction entière (booléens du volume, du
# plein et des contacts, distance et priorité en 64 bits, numéros des cubes visibles, transformée de distance des
# couleurs quand elle sert). Le plafond tient la grille sous 1,6 Gio de travail ; au-delà, la demande est refusée
# et le rapport dit combien de cellules la forme admet. Le temps est linéaire en cellules (aucune requête par
# cube intérieur) et en points de surface (bornés par POINTS_MAX).
OCTETS_PAR_CELLULE = 56
GRILLE_BLOCS_MAX = 30_000_000

CONSTRUCTIONS = ("facettes", "blocs")


def _nombre_de_pas(etendue: np.ndarray, pas: float, ampleur: float) -> np.ndarray:
    """Nombre de pas qui couvrent chaque étendue, à la précision des coordonnées près (`PRECISION_DES_COORDONNEES`
    rapportée à l'ampleur des coordonnées, en pas)."""
    tolerance = max(PRECISION_DES_COORDONNEES * ampleur / pas, 1e-9)
    return np.ceil(np.asarray(etendue, dtype=np.float64) / pas - tolerance)


class _Semis:
    """Points répartis sur une surface, et la distance au plus proche d'entre eux en temps borné.

    Un arbre k-d répond vite tant que la requête est à quelques espacements des points ; loin d'un semis dense, il
    visite tous les points à peine plus loin que le plus proche. Mesuré le 28/11/2026 (aiguille au milieu de la
    colonne de cubes qui l'enferme, à cent espacements) : 1,6 ms par requête sur 2,5 millions de points, 3 µs sur
    16 000 points à quinze espacements. La recherche est donc faite par finesses : la finesse fine répond, exacte,
    aux requêtes à moins de `PORTEE_EN_ESPACEMENTS` de ses espacements (la recherche y est bornée, donc rapide) ;
    les autres passent à la finesse suivante, seize fois plus clairsemée, et ainsi de suite. Une réponse est donc
    toujours donnée à moins de seize espacements de sa finesse, et ne surestime la distance que de
    `SUREVALUATION_LOIN` au plus. Les finesses grossières sont des sous-suites du semis fin (un point sur seize) :
    le semis de `style.tirer` est réparti selon l'aire cumulée, une sous-suite l'est aussi."""

    def __init__(self, points: np.ndarray, aire: float, element: np.ndarray | None = None):
        self.niveaux: list[list[Any]] = []
        element = np.arange(len(points)) if element is None else np.asarray(element)
        pas_de_sous_suite = 1
        while True:
            choisis = points[::pas_de_sous_suite]
            espacement = float(np.sqrt(max(aire, 0.0) / max(len(choisis), 1)))
            self.niveaux.append([espacement, choisis, element[::pas_de_sous_suite], None])
            if len(choisis) // RAPPORT_DE_FINESSE < POINTS_DE_LA_FINESSE_LA_PLUS_GROSSIERE:
                break
            pas_de_sous_suite *= RAPPORT_DE_FINESSE

    @property
    def espacement(self) -> float:
        return self.niveaux[0][0]

    def _arbre(self, k: int) -> cKDTree:
        if self.niveaux[k][3] is None:
            self.niveaux[k][3] = cKDTree(self.niveaux[k][1])
        return self.niveaux[k][3]

    def plus_proche(self, requetes: np.ndarray, borne: float = np.inf) -> tuple[np.ndarray, np.ndarray]:
        """(distance, élément du point le plus proche) ; (inf, -1) au-delà de `borne`."""
        requetes = np.asarray(requetes, dtype=np.float64).reshape(-1, 3)
        distance = np.full(len(requetes), np.inf)
        element = np.full(len(requetes), -1, dtype=np.int64)
        restant = np.arange(len(requetes))
        if len(self.niveaux[0][1]) == 0:
            return distance, element
        for k, (espacement, _, elements, _) in enumerate(self.niveaux):
            if len(restant) == 0:
                break
            dernier = k == len(self.niveaux) - 1
            portee = borne if dernier else min(borne, PORTEE_EN_ESPACEMENTS * espacement)
            d, j = self._arbre(k).query(requetes[restant], k=1, distance_upper_bound=portee)
            trouve = np.isfinite(d)
            distance[restant[trouve]] = d[trouve]
            element[restant[trouve]] = elements[j[trouve]]
            restant = restant[~trouve]
            if portee >= borne:
                break
        return distance, element


# --------------------------------------------------------------------------------------------- volume


def _traversees(triangles: np.ndarray, axe: int, origine: np.ndarray, pas: float,
                forme: tuple[int, int, int]) -> tuple[np.ndarray, np.ndarray]:
    """Rencontres des rayons parallèles à `axe` (un par colonne de nœuds) avec les faces.

    Rend (colonne, profondeur en pas). Les coordonnées sont en pas de grille ; la colonne (i, j) passe par les
    nœuds d'indices i et j sur les deux autres axes, décalée de `DECALAGE`."""
    b, c = (axe + 1) % 3, (axe + 2) % 3
    u = (triangles[:, :, b] - origine[b]) / pas - DECALAGE[b]
    v = (triangles[:, :, c] - origine[c]) / pas - DECALAGE[c]
    w = (triangles[:, :, axe] - origine[axe]) / pas
    nb, nc = forme[b], forme[c]
    aire2 = (v[:, 1] - v[:, 2]) * (u[:, 0] - u[:, 2]) + (u[:, 2] - u[:, 1]) * (v[:, 0] - v[:, 2])
    i0 = np.clip(np.ceil(u.min(axis=1)), 0, nb - 1).astype(np.int64)
    i1 = np.clip(np.floor(u.max(axis=1)), -1, nb - 1).astype(np.int64)
    j0 = np.clip(np.ceil(v.min(axis=1)), 0, nc - 1).astype(np.int64)
    j1 = np.clip(np.floor(v.max(axis=1)), -1, nc - 1).astype(np.int64)
    largeur = np.maximum(i1 - i0 + 1, 0)
    candidats = largeur * np.maximum(j1 - j0 + 1, 0)
    f = np.flatnonzero((candidats > 0) & (aire2 != 0))
    colonnes, profondeurs = [], []
    if len(f) == 0:
        return np.zeros(0, np.int64), np.zeros(0)
    candidats, largeur, i0, j0 = candidats[f], largeur[f], i0[f], j0[f]
    bornes = np.searchsorted(np.cumsum(candidats), np.arange(0, candidats.sum() + CANDIDATS_PAR_LOT,
                                                             CANDIDATS_PAR_LOT))
    bornes = np.unique(np.concatenate([[0], bornes, [len(f)]]))
    for debut, fin in zip(bornes[:-1], bornes[1:]):
        if fin <= debut:
            continue
        n = candidats[debut:fin]
        local = np.repeat(np.arange(debut, fin), n)
        rang = np.arange(len(local)) - np.repeat(np.cumsum(n) - n, n)
        pi = i0[local] + rang % largeur[local]
        pj = j0[local] + rang // largeur[local]
        g = f[local]
        l0 = ((v[g, 1] - v[g, 2]) * (pi - u[g, 2]) + (u[g, 2] - u[g, 1]) * (pj - v[g, 2])) / aire2[g]
        l1 = ((v[g, 2] - v[g, 0]) * (pi - u[g, 2]) + (u[g, 0] - u[g, 2]) * (pj - v[g, 2])) / aire2[g]
        l2 = 1.0 - l0 - l1
        dedans = (l0 >= 0) & (l1 >= 0) & (l2 >= 0)
        colonnes.append((pi * nc + pj)[dedans])
        profondeurs.append((l0 * w[g, 0] + l1 * w[g, 1] + l2 * w[g, 2])[dedans])
    return np.concatenate(colonnes), np.concatenate(profondeurs)


def interieur(triangles: np.ndarray, origine: np.ndarray, pas: float, forme: tuple[int, int, int]) -> np.ndarray:
    """Nœuds intérieurs d'une grille (origine + pas · indice) : vote de parité des rayons sur les trois axes.

    Chaque traversée bascule la parité de tous les nœuds de sa colonne situés après elle : elle est posée sur le
    premier de ces nœuds, et un ou-exclusif cumulé le long de l'axe donne la parité de chaque nœud. Trois octets
    par nœud, un temps linéaire en nœuds et en traversées, et des profondeurs comparées en pas, sans les mêler
    au numéro de colonne (une clé unique colonne · bande + profondeur perdait la précision des profondeurs au
    million de colonnes)."""
    votes = np.zeros(forme, dtype=np.uint8)
    for axe in range(3):
        b, c = (axe + 1) % 3, (axe + 2) % 3
        colonne, profondeur = _traversees(triangles, axe, origine, pas, forme)
        if len(colonne) == 0:
            continue
        na = forme[axe]
        ordre = np.lexsort((profondeur, colonne))
        colonne, profondeur = colonne[ordre], profondeur[ordre]
        # Deux nappes confondues (surface doublée) se traversent au même point : elles ne comptent qu'une fois,
        # sinon elles s'annuleraient et le volume derrière elles disparaîtrait.
        garde = np.ones(len(colonne), dtype=bool)
        garde[1:] = (colonne[1:] != colonne[:-1]) | (np.diff(profondeur) > DOUBLON_EN_PAS)
        colonne, profondeur = colonne[garde], profondeur[garde]
        # La traversée compte pour le nœud k quand elle est avant lui : profondeur < k + décalage.
        premier = np.floor(np.clip(profondeur - DECALAGE[axe], -1.0, float(na))).astype(np.int64) + 1
        ici = premier < na
        index = [np.zeros(0, np.int64)] * 3
        index[axe], index[b], index[c] = premier[ici], colonne[ici] // forme[c], colonne[ici] % forme[c]
        bascule = np.zeros(forme, dtype=np.uint8)
        np.bitwise_xor.at(bascule.reshape(-1), np.ravel_multi_index(tuple(index), forme), np.uint8(1))
        votes += np.bitwise_xor.accumulate(bascule, axis=axe)
        del bascule
    return votes >= 2


# --------------------------------------------------------------------------------------------- source


class _Source:
    """La surface d'origine soudée, ses points répartis selon l'aire, leur couleur et leur matière."""

    def __init__(self, chemin: Path, espacement_relatif: float):
        self.surface = style.lire_surface(chemin)
        self.limites = list(self.surface.limites)
        garde = np.isfinite(self.surface.triangles).all(axis=(1, 2)) if len(self.surface.faces) else np.zeros(0, bool)
        faces = self.surface.faces[garde]
        # Seule la surface dessine le sujet : un sommet qu'aucun triangle ne référence n'entre ni dans la boîte,
        # ni dans la diagonale, ni dans la tolérance de soudure (constat du 28/11/2026 : un sommet orphelin à
        # cinquante unités d'un cube de côté 1 faisait refuser les deux constructions).
        utiles, faces = np.unique(faces, return_inverse=True) if len(faces) else (np.zeros(0, np.int64), faces)
        faces = faces.reshape(-1, 3)
        orphelins = len(self.surface.sommets) - len(utiles)
        if orphelins and len(faces):
            self.limites.append("%d sommets qu'aucun triangle ne référence ignorés" % orphelins)
        self.soude = lecture.souder(lecture.Maillage(self.surface.sommets[utiles], faces, self.surface.piece[garde]))
        self.origine = np.flatnonzero(garde)[self.soude.origine] if len(self.soude.faces) else np.zeros(0, np.int64)
        self.aire_faces = lecture.aires(self.soude) if len(self.soude.faces) else np.zeros(0)
        self.aire = float(self.aire_faces.sum())
        # La diagonale de l'instrument (plus grande distance entre deux points) : critère et écart se lisent
        # dans la même unité que la mesure qui les vérifie.
        self.diagonale, limite = style.diagonale_objet(self.soude.sommets) if len(self.soude.faces) else (0.0, None)
        if limite:
            self.limites.append(limite)
        self.espacement_relatif = espacement_relatif

    def lisible(self) -> str | None:
        if len(self.soude.faces) == 0:
            return "aucun triangle lisible dans le fichier"
        if not np.isfinite(self.aire) or self.aire <= 0 or self.diagonale <= 0:
            return "aire ou étendue nulle"
        return None

    def echantillonner(self) -> str | None:
        """Lit la surface en points ; rend le motif d'échec quand aucune couleur ne s'y lit."""
        voulu = int(np.ceil(self.aire / (self.espacement_relatif * self.diagonale) ** 2))
        nombre = int(np.clip(voulu, POINTS_MIN, POINTS_MAX))
        if voulu > POINTS_MAX:
            self.limites.append("surface lue en %d points (au lieu de %d) : la distance au plus proche point se "
                                "trompe d'au plus %.2g de la diagonale" % (nombre, voulu,
                                                                            np.sqrt(self.aire / nombre) / self.diagonale))
        face, bary = style.tirer(self.aire_faces, nombre)
        t = self.soude.triangles[face]
        self.points = np.einsum("nk,nkd->nd", bary, t)
        self.face_du_point = face
        lecteur = style.Lecteur(self.surface)
        brute = self.origine[face]
        albedo = lecteur.albedo(brute, bary)
        self.rugosite, self.metal = lecteur.matiere(brute, bary)
        self.materiau = self.surface.materiau[brute]
        self.limites.extend(dict.fromkeys(lecteur.limites))
        connu = np.isfinite(albedo).all(axis=1)
        self.couleur_lue = float(connu.mean())
        if not connu.any():
            return "aucune couleur lisible sur la surface : " + "; ".join(self.limites[-3:])
        if not connu.all():
            # Un point dont la couleur ne se lit pas prend celle du point lisible le plus proche : la moyenne
            # d'une facette ne doit pas devenir NaN pour un texel manquant. La part lue est rapportée.
            lisibles = np.flatnonzero(connu)
            _, j = _Semis(self.points[lisibles], self.aire * len(lisibles) / nombre, lisibles).plus_proche(
                self.points[~connu])
            albedo[~connu] = albedo[j]
        self.albedo = albedo
        self._matiere_finie()
        self.espacement = float(np.sqrt(self.aire / nombre))
        self.semis = _Semis(self.points, self.aire)
        return None

    def _matiere_finie(self) -> None:
        """Rugosité et métal finis en chaque point. Une carte métal-rugosité illisible en un point (coordonnées de
        texture non finies, texel manquant) y laisse NaN, qui deviendrait `NaN` dans le JSON du GLB — invalide pour
        tout chargeur (constat du 28/11/2026). Le point prend la valeur du point lisible le plus proche du même
        matériau ; sans aucun point lisible, le facteur du matériau, seul défini par glTF quand la carte manque.
        La part non lue est nommée."""
        gltf = self.surface.gltf or {}
        for nom, valeurs, cle in (("rugosité", self.rugosite, "roughnessFactor"), ("métal", self.metal, "metallicFactor")):
            illisible = ~np.isfinite(valeurs)
            if not illisible.any():
                continue
            for m in np.unique(self.materiau[illisible]):
                ici = self.materiau == m
                lisibles = np.flatnonzero(ici & ~illisible)
                manque = np.flatnonzero(ici & illisible)
                if len(lisibles):
                    _, j = _Semis(self.points[lisibles], self.aire * len(lisibles) / len(self.points),
                                  lisibles).plus_proche(self.points[manque])
                    valeurs[manque] = valeurs[j]
                    origine = "le point lisible le plus proche"
                else:
                    pbr = style._materiau_gltf(gltf, int(m)).get("pbrMetallicRoughness", {})
                    facteur = float(pbr.get(cle, 1.0))
                    valeurs[manque] = facteur if np.isfinite(facteur) else 1.0
                    origine = "le facteur du matériau"
                self.limites.append("%s illisible sur %.3g %% de la surface du matériau %d : prise sur %s"
                                    % (nom, 100.0 * len(manque) / max(int(ici.sum()), 1), int(m), origine))

    def distance(self, points: np.ndarray, borne: float) -> np.ndarray:
        d, _ = self.semis.plus_proche(points, borne)
        return np.minimum(d, borne)

    def boite(self) -> tuple[np.ndarray, np.ndarray]:
        return self.soude.sommets.min(axis=0), self.soude.sommets.max(axis=0)

    @property
    def ampleur(self) -> float:
        """Plus grande valeur absolue des coordonnées : l'échelle de leur précision."""
        bas, haut = self.boite()
        return float(np.abs(np.concatenate([bas, haut])).max())

    def grille(self, pas: float, marge: int) -> tuple[np.ndarray, tuple[int, int, int]]:
        """Grille centrée sur la boîte englobante : un sujet symétrique donne une grille symétrique."""
        bas, haut = self.boite()
        forme = tuple(int(n) for n in _nombre_de_pas(haut - bas, pas, self.ampleur).astype(np.int64) + 1 + 2 * marge)
        origine = 0.5 * (bas + haut) - 0.5 * pas * (np.asarray(forme) - 1)
        return origine, forme


# --------------------------------------------------------------------------------------------- écriture


def _ecrire_glb(chemin: Path, primitives: list[dict[str, Any]]) -> None:
    from monde import animation_gltf

    gltf: dict[str, Any] = {"asset": {"version": "2.0", "generator": SCHEMA}, "scene": 0,
                            "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": "construction"}],
                            "meshes": [{"name": "construction", "primitives": []}], "materials": [],
                            "accessors": [], "bufferViews": [], "buffers": [{}]}
    binaire = bytearray()

    def accesseur(valeurs: np.ndarray, type_: str, cible: int, bornes: bool = False) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        brut = np.ascontiguousarray(valeurs)
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(binaire), "byteLength": brut.nbytes,
                                    "target": cible})
        binaire.extend(brut.tobytes())
        code = 5125 if brut.dtype == np.uint32 else 5126
        acc = {"bufferView": len(gltf["bufferViews"]) - 1, "componentType": code, "count": int(len(brut)),
               "type": type_}
        if bornes:
            acc["min"] = [float(x) for x in brut.min(axis=0)]
            acc["max"] = [float(x) for x in brut.max(axis=0)]
        gltf["accessors"].append(acc)
        return len(gltf["accessors"]) - 1

    for p in primitives:
        if len(p["indices"]) == 0:
            continue
        gltf["materials"].append(p["materiau"])
        prim = {"attributes": {"POSITION": accesseur(p["positions"].astype(np.float32), "VEC3", 34962, True),
                               "NORMAL": accesseur(p["normales"].astype(np.float32), "VEC3", 34962),
                               "COLOR_0": accesseur(p["couleurs"].astype(np.float32), "VEC3", 34962)},
                "indices": accesseur(p["indices"].astype(np.uint32).reshape(-1), "SCALAR", 34963),
                "material": len(gltf["materials"]) - 1, "mode": 4}
        gltf["meshes"][0]["primitives"].append(prim)
    animation_gltf._ecrire(chemin, gltf, binaire)


def _materiaux_de_sortie(source: _Source, materiau_element: np.ndarray) -> tuple[dict[int, dict[str, Any]], list[dict[str, Any]]]:
    """Matériau de sortie de chaque matériau d'origine : rugosité et métal moyens sur sa surface."""
    gltf = source.surface.gltf or {}
    sortie, rapport = {}, []
    def moyenne(valeurs: np.ndarray, facteur: Any) -> float:
        # Les valeurs sont finies (`_Source._matiere_finie`) ; le facteur du matériau reste le repli, et rien de
        # non fini n'atteint le JSON du fichier.
        x = float(np.mean(valeurs)) if len(valeurs) else float("nan")
        if not np.isfinite(x):
            x = float(facteur) if isinstance(facteur, (int, float)) and np.isfinite(facteur) else 1.0
        return round(min(max(x, 0.0), 1.0), 4)

    for m in np.unique(materiau_element):
        ici = source.materiau == m
        rug, met = source.rugosite[ici], source.metal[ici]
        origine = style._materiau_gltf(gltf, int(m))
        pbr = origine.get("pbrMetallicRoughness", {})
        nom = (origine.get("name") or "materiau_%d" % m) if m >= 0 else "par_defaut"
        sortie[int(m)] = {"name": "%s_%s" % (nom, "construction"),
                          "pbrMetallicRoughness": {"baseColorFactor": [1.0, 1.0, 1.0, 1.0],
                                                   "metallicFactor": moyenne(met, pbr.get("metallicFactor", 1.0)),
                                                   "roughnessFactor": moyenne(rug, pbr.get("roughnessFactor", 1.0))},
                          "doubleSided": False}
        rapport.append({"materiau_source": int(m), "nom": nom, "part_aire_source": round(float(ici.mean()), 6),
                        "rugosite_moyenne": sortie[int(m)]["pbrMetallicRoughness"]["roughnessFactor"],
                        "metal_moyen": sortie[int(m)]["pbrMetallicRoughness"]["metallicFactor"],
                        "ecart_type_rugosite_perdu": round(float(np.std(rug)), 4) if ici.any() else None,
                        "ecart_type_metal_perdu": round(float(np.std(met)), 4) if ici.any() else None})
    return sortie, rapport


def _perdu(source: _Source) -> list[str]:
    from juge_3d.texture import CARTES, _carte

    gltf = source.surface.gltf or {}
    perdu = ["détail de couleur plus fin qu'un élément (une couleur unie par facette ou par cube)",
             "coordonnées de texture et textures"]
    for m in np.unique(source.surface.materiau):
        mat = style._materiau_gltf(gltf, int(m))
        nom = mat.get("name") or "matériau %d" % m
        for carte in CARTES:
            if carte != "couleur_de_base" and _carte(mat, carte) is not None:
                perdu.append("%s : carte %s" % (nom, carte))
        for ext in sorted(mat.get("extensions", {})):
            perdu.append("%s : extension %s" % (nom, ext))
        if mat.get("alphaMode") in ("BLEND", "MASK"):
            perdu.append("%s : transparence (%s)" % (nom, mat["alphaMode"]))
        if any(float(x) > 0 for x in mat.get("emissiveFactor", [0, 0, 0])):
            perdu.append("%s : émission" % nom)
    if gltf.get("skins"):
        perdu.append("peau (%d) : la géométrie change, les poids ne la suivent pas" % len(gltf["skins"]))
    if gltf.get("animations"):
        perdu.append("animations (%d)" % len(gltf["animations"]))
    if any(p.get("targets") for m in gltf.get("meshes", []) for p in m.get("primitives", [])):
        perdu.append("cibles de morphing")
    return perdu


# --------------------------------------------------------------------------------------------- vérification


def _verifier(provisoire: Path, source: _Source, borne_relative: float, fragments_avant: int
              ) -> tuple[bool, dict[str, Any]]:
    mesure = solidite.mesurer(provisoire)
    verification: dict[str, Any] = {}
    if not mesure.get("mesurable"):
        return False, {"motif": "le fichier écrit ne se relit pas : %s" % "; ".join(mesure.get("limites", []))}
    bords, morceaux = mesure["bords"], mesure["morceaux"]
    verification["solidite"] = {"aretes_libres": bords["aretes_libres"], "aretes_multiples": bords["aretes_multiples"],
                                "morceaux": morceaux["nombre"], "fragments_flottants": morceaux["flottants"],
                                "fragments_flottants_entree": fragments_avant, "forme": mesure.get("forme")}
    ferme = bords["aretes_libres"] == 0 and bords["aretes_multiples"] == 0
    sans_fragment = morceaux["flottants"] <= fragments_avant
    verification["solidite"]["volume_ferme"] = bool(ferme)

    relue = style.lire_surface(provisoire)
    m = lecture.Maillage(relue.sommets, relue.faces, relue.piece)
    aire = lecture.aires(m)
    nombre = int(np.clip(np.ceil(float(aire.sum()) / source.espacement ** 2), POINTS_MIN, POINTS_MAX))
    face, bary = style.tirer(aire, nombre)
    points = np.einsum("nk,nkd->nd", bary, m.triangles[face])
    # Distances lues par finesses (`_Semis`) : exactes près des surfaces, surestimées d'au plus 1,6 % au-delà de
    # seize espacements — une aiguille au milieu de sa colonne de cubes ne coûte plus 322 s.
    vers_nouvelle, _ = _Semis(points, float(aire.sum())).plus_proche(source.points)
    vers_origine, _ = source.semis.plus_proche(points)
    d = source.diagonale

    def resume(x: np.ndarray) -> dict[str, float]:
        return {"moyen": round(float(x.mean()) / d, 6), "p99": round(float(np.quantile(x, QUANTILE_ECART)) / d, 6),
                "max": round(float(x.max()) / d, 6)}

    erreur = max(source.espacement, float(np.sqrt(aire.sum() / nombre))) / d
    verification["ecart_de_forme"] = {"origine_vers_nouvelle": resume(vers_nouvelle),
                                      "nouvelle_vers_origine": resume(vers_origine),
                                      "borne_p99": round(borne_relative, 6),
                                      "erreur_de_mesure": round(erreur, 6),
                                      "surevaluation_relative_au_dela_de_seize_espacements": round(SUREVALUATION_LOIN, 6),
                                      "unite": "fraction de la diagonale de l'original"}
    # L'écart de forme est celui de la surface d'origine à la nouvelle : tout ce que l'original montrait doit s'y
    # retrouver. L'inverse n'est pas une faute en soi — refermer une entrée ouverte ajoute une surface loin de
    # tout point d'origine — il est rapporté comme la part de la nouvelle surface au-delà de la borne.
    verification["ecart_de_forme"]["part_nouvelle_surface_au_dela_de_la_borne"] = round(
        float((vers_origine > borne_relative * d).mean()), 6)
    fidele = verification["ecart_de_forme"]["origine_vers_nouvelle"]["p99"] <= borne_relative
    mesure_style = style.mesurer(provisoire)
    if mesure_style.get("mesurable"):
        f, o, b, c = (mesure_style[k] for k in ("facettes", "ombrage", "blocs", "couleur"))
        verification["style"] = {
            "facettes": f["nombre"], "taille_mediane_ponderee_aire": f["taille_mediane_ponderee_aire"],
            "part_aire_grandes_facettes": f["part_aire_grandes"], "ombrage": o.get("ombrage"),
            "part_aire_alignee_axes": b["part_aire_alignee_axes"],
            "pas_de_grille_sur_diagonale": b.get("grille", {}).get("pas_commun_sur_diagonale"),
            "residu_de_grille_rms": b.get("grille", {}).get("residu_rms"),
            "part_aire_unie_par_facette": c.get("part_aire_unie_par_facette"),
            "couleurs_distinctes": c.get("couleurs_distinctes"),
            "texture_de_couleur": c.get("texture_de_couleur"), "couleurs_de_sommets": c.get("couleurs_de_sommets")}
    motifs = []
    if not ferme:
        motifs.append("le résultat n'est pas un volume fermé (%d arêtes libres, %d multiples)"
                      % (bords["aretes_libres"], bords["aretes_multiples"]))
    if not sans_fragment:
        motifs.append("%d fragments flottants (l'entrée en avait %d)" % (morceaux["flottants"], fragments_avant))
    if not fidele:
        motifs.append("écart de forme au-delà de la borne (%.4g de la diagonale au 99e centile)" % borne_relative)
    if motifs:
        verification["motif"] = " ; ".join(motifs)
    return not motifs, verification


def _conclure(rapport: dict[str, Any], source: _Source, primitives: list[dict[str, Any]], cible: Path,
              borne: float, fragments_avant: int, debut: float) -> dict[str, Any]:
    """Écrit à côté, vérifie le fichier écrit, puis le met à sa place ou le retire."""
    cible.parent.mkdir(parents=True, exist_ok=True)
    descripteur, nom = tempfile.mkstemp(dir=str(cible.parent), prefix=cible.stem + ".", suffix=".provisoire.glb")
    os.close(descripteur)
    provisoire = Path(nom)
    try:
        _ecrire_glb(provisoire, primitives)
        bon, verification = _verifier(provisoire, source, borne, fragments_avant)
        rapport["verification"] = verification
        if bon:
            os.replace(provisoire, cible)
            rapport.update({"ecrit": True, "sortie": str(cible)})
        else:
            rapport["motif"] = verification.get("motif", "vérification impossible") + " : fichier non écrit"
    finally:
        if provisoire.exists():
            provisoire.unlink()
    rapport["limites"] = list(dict.fromkeys(source.limites + rapport.get("limites", [])))
    rapport["duree_s"] = round(time.time() - debut, 2)
    return rapport


def _ouvrir(source_glb: str | Path, sortie_glb: str | Path, construction: str, espacement_relatif: float
            ) -> tuple[dict[str, Any], _Source | None, int]:
    chemin = Path(source_glb)
    rapport: dict[str, Any] = {"schema": SCHEMA, "construction": construction, "fichier": str(chemin),
                               "sortie": None, "ecrit": False, "limites": []}
    if chemin.suffix.lower() != ".glb" or not chemin.is_file():
        rapport["motif"] = "seul un fichier GLB existant est traité"
        return rapport, None, 0
    if Path(sortie_glb).resolve() == chemin.resolve():
        rapport["motif"] = "la sortie remplacerait l'entrée : la construction change la forme, l'original est gardé"
        return rapport, None, 0
    try:
        source = _Source(chemin, espacement_relatif)
    except Exception as erreur:  # noqa: BLE001 - un fichier illisible est rapporté, jamais une exception
        rapport["motif"] = "GLB illisible : %s: %s" % (type(erreur).__name__, str(erreur)[:200])
        return rapport, None, 0
    motif = source.lisible()
    if motif:
        rapport["motif"] = motif
        rapport["limites"] = source.limites
        return rapport, None, 0
    avant = solidite.mesurer(source.soude)
    fragments = int((avant.get("morceaux") or {}).get("flottants", 0))
    gltf = source.surface.gltf or {}
    texturee = any(style._materiau_gltf(gltf, int(m)).get("pbrMetallicRoughness", {}).get("baseColorTexture")
                   is not None for m in np.unique(source.surface.materiau))
    rapport["entree"] = {"faces": int(len(source.soude.faces)), "aretes_libres": avant["bords"]["aretes_libres"],
                         "aretes_multiples": avant["bords"]["aretes_multiples"], "fragments_flottants": fragments,
                         "texture_de_couleur": texturee,
                         "couleurs_de_sommets": bool(np.isfinite(source.surface.couleurs).all(axis=1).any())}
    if avant["bords"]["aretes_libres"] or avant["bords"]["aretes_multiples"]:
        rapport["entree"]["ouverte"] = ("surface d'entrée ouverte ou doublée : elle est refermée par son volume "
                                        "(vote de parité des rayons sur trois axes)")
    if not texturee:
        rapport["entree"]["couleur"] = ("aucune texture de couleur : la couleur vient du facteur de matériau et des "
                                        "couleurs de sommets")
    motif = source.echantillonner()
    if motif:
        rapport["motif"] = motif
        rapport["limites"] = source.limites
        return rapport, None, 0
    return rapport, source, fragments


def _colorer(source: _Source, element_de_point: np.ndarray, n: int, repli: np.ndarray, borne: float,
             plus_proche_colore: Any) -> tuple[np.ndarray, np.ndarray, dict[str, int]]:
    """Couleur linéaire moyenne et matériau majoritaire des points d'origine de chaque élément (facette, cube).

    Un point d'élément négatif n'appartient à aucun élément. Un élément sans point prend ceux du point d'origine le
    plus proche de `repli` (son centre) s'il en est un à moins de `borne` ; au-delà (une surface qui referme une
    entrée ouverte, loin de toute surface d'origine), ceux de l'élément coloré le plus proche, que
    `plus_proche_colore(sans_couleur, colores)` désigne. Aucune recherche n'est donc faite sans borne parmi les
    points d'origine : le temps est borné quel que soit le nombre d'éléments."""
    a_un = element_de_point >= 0
    element_de_point, albedo, materiau_point = element_de_point[a_un], source.albedo[a_un], source.materiau[a_un]
    poids = np.bincount(element_de_point, minlength=n).astype(np.float64)
    couleur = np.stack([np.bincount(element_de_point, weights=albedo[:, k], minlength=n)
                        for k in range(3)], axis=1) / np.maximum(poids, 1.0)[:, None]
    materiaux = np.unique(source.materiau)
    rang = np.searchsorted(materiaux, materiau_point)
    compte = np.zeros((n, len(materiaux)))
    np.add.at(compte, (element_de_point, rang), 1.0)
    materiau = materiaux[np.argmax(compte, axis=1)]
    vide = np.flatnonzero(poids == 0)
    bilan = {"elements": int(n), "sans_point": int(len(vide)), "par_l_element_colore_le_plus_proche": 0}
    if len(vide):
        _, j = source.semis.plus_proche(repli[vide], borne)
        lu = j >= 0
        couleur[vide[lu]] = source.albedo[j[lu], :3]
        materiau[vide[lu]] = source.materiau[j[lu]]
        reste = vide[~lu]
        if len(reste):
            colores = np.setdiff1d(np.arange(n), reste, assume_unique=True)
            if len(colores):
                k = plus_proche_colore(reste, colores)
                couleur[reste], materiau[reste] = couleur[k], materiau[k]
                bilan["par_l_element_colore_le_plus_proche"] = int(len(reste))
    return couleur, materiau, bilan


# --------------------------------------------------------------------------------------------- facettes


def _petites_pieces_portant_la_surface(source: _Source, sommets: np.ndarray, faces: np.ndarray, composante: np.ndarray,
                                       petite: np.ndarray, tolerance: float) -> np.ndarray:
    """Petites composantes du volume relu les plus proches d'une surface d'origine que les autres composantes ne
    montrent pas (aucun de leurs sommets à moins de `tolerance`). Recherches bornées par `tolerance`."""
    if not petite.any():
        return np.zeros(0, np.int64)
    petite_face = petite[composante]
    grands = np.unique(faces[~petite_face])
    if len(grands):
        d, _ = cKDTree(sommets[grands]).query(source.points, k=1, distance_upper_bound=tolerance)
        non_montres = source.points[~np.isfinite(d)]
    else:
        non_montres = source.points
    if len(non_montres) == 0:
        return np.zeros(0, np.int64)
    petits = np.unique(faces[petite_face])
    sommet_composante = np.full(len(sommets), -1, dtype=np.int64)
    sommet_composante[faces.reshape(-1)] = np.repeat(composante, 3)
    d, j = cKDTree(sommets[petits]).query(non_montres, k=1, distance_upper_bound=tolerance)
    return np.unique(sommet_composante[petits[j[np.isfinite(d)]]])


def _ferme(faces: np.ndarray) -> bool:
    """Chaque arête est bordée d'exactement deux faces (surface fermée, sans arête multiple)."""
    aretes = np.sort(faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
    _, compte = np.unique(aretes, axis=0, return_counts=True)
    return bool(len(faces)) and bool((compte == 2).all())


def _ecart(points: np.ndarray, triangles: np.ndarray, espacement: float) -> float:
    """99e centile de la distance de `points` à la surface faite de `triangles`, lue sur un semis de la surface."""
    aire = 0.5 * np.linalg.norm(np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]), axis=1)
    face, bary = style.tirer(aire, int(np.clip(aire.sum() / espacement ** 2, POINTS_MIN, POINTS_MAX)))
    d, _ = _Semis(np.einsum("nk,nkd->nd", bary, triangles[face]), float(aire.sum())).plus_proche(points)
    return float(np.quantile(d, QUANTILE_ECART))


def _composantes(faces: np.ndarray, n: int) -> np.ndarray:
    """Composante connexe de chaque face (par les sommets partagés)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    lien = coo_matrix((np.ones(2 * len(faces)), (np.concatenate([faces[:, 0], faces[:, 0]]),
                                                 np.concatenate([faces[:, 1], faces[:, 2]]))), shape=(n, n))
    return connected_components(lien, directed=False)[1][faces[:, 0]]


def _place_optimale(q: np.ndarray, milieu: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Le point qui minimise l'erreur quadrique q (Garland et Heckbert), cherché autour du milieu de l'arête par
    la pseudo-inverse de sa partie 3×3 (Lindstrom) : dans une direction où les plans ne contraignent rien (valeur
    propre sous un millième de la plus grande), le point reste au milieu. C'est ce point qui retrouve une arête
    ou un coin vifs à l'intersection des plans voisins — une boîte arrondie par la lecture du volume redevient
    une boîte. Un point à plus d'une longueur d'arête du milieu (plans presque parallèles) est remplacé par le
    milieu."""
    m = q[:, :3, :3]
    lam, vec = np.linalg.eigh(m)
    garde = lam > PSEUDO_INVERSE_RELATIVE * np.maximum(lam[:, -1:], 1e-300)
    inverse = np.where(garde, 1.0 / np.where(garde, lam, 1.0), 0.0)
    residu = -(q[:, :3, 3] + np.einsum("eij,ej->ei", m, milieu))
    x = milieu + np.einsum("eij,ej,ej->ei", vec, inverse, np.einsum("eji,ej->ei", vec, residu))
    loin = np.linalg.norm(x - milieu, axis=1) > np.linalg.norm(b - a, axis=1)
    x[loin | ~np.isfinite(x).all(axis=1)] = milieu[loin | ~np.isfinite(x).all(axis=1)]
    return x


class _Reduction:
    """Réduction par effondrement d'arêtes à erreur quadrique (Garland et Heckbert) qui garde une variété fermée.

    Chaque tour effondre à la fois un ensemble d'arêtes indépendantes : une arête n'est prise que si son coût est
    le plus faible de tout le voisinage à deux anneaux de ses deux sommets, de sorte qu'aucune face ne touche deux
    effondrements. Une arête n'est effondrée que si ses deux sommets ont exactement deux voisins communs
    (condition de lien d'Edelsbrunner : la topologie ne change pas, aucune arête ne devient multiple) et si aucune
    face voisine ne se retourne. Le sommet restant prend la meilleure des quatre places : l'un des deux sommets,
    leur milieu, ou le point qui minimise l'erreur quadrique (`_place_optimale`, qui retrouve arêtes et coins vifs).
    Chaque tour prend ses arêtes parmi la fraction la moins chère de toute la surface (`LOT_GLOBAL`)."""

    def __init__(self, sommets: np.ndarray, faces: np.ndarray):
        self.sommets = sommets.astype(np.float64).copy()
        self.faces = faces.astype(np.int64).copy()
        t = self.sommets[self.faces]
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        aire = 0.5 * np.linalg.norm(n, axis=1)
        n = n / np.maximum(2.0 * aire, 1e-300)[:, None]
        plan = np.concatenate([n, -(n * t[:, 0]).sum(axis=1, keepdims=True)], axis=1)
        k = aire[:, None, None] * plan[:, :, None] * plan[:, None, :]
        self.q = np.zeros((len(self.sommets), 4, 4))
        for i in range(3):
            np.add.at(self.q, self.faces[:, i], k)
        self.composante = _composantes(self.faces, len(self.sommets))
        # Arêtes (paire de sommets) dont l'effondrement a été mesuré au-delà de l'écart visé : plus jamais prises.
        self.interdites = np.zeros(0, dtype=np.int64)
        self.dernieres = np.zeros(0, dtype=np.int64)

    def interdire(self, cles: np.ndarray) -> None:
        self.interdites = np.union1d(self.interdites, cles)

    def tour(self, au_plus: int | None = None) -> int:
        """Un tour d'effondrements simultanés (au plus `au_plus`, les moins chers). Rend le nombre d'arêtes
        effondrées ; leurs clés sont dans `dernieres`."""
        from scipy.sparse import csr_matrix

        f, v = self.faces, self.sommets
        nv = len(v)
        aretes = np.unique(np.sort(f[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1), axis=0)
        a, b = aretes[:, 0], aretes[:, 1]
        # Une composante réduite à un tétraèdre ne s'effondre plus : elle deviendrait plate.
        taille = np.bincount(self.composante, minlength=self.composante.max() + 1) if len(f) else np.zeros(1)
        par_sommet = np.zeros(nv, dtype=np.int64)
        par_sommet[f[:, 0]] = self.composante
        q = self.q[a] + self.q[b]
        milieu = 0.5 * (v[a] + v[b])
        places = np.stack([v[a], v[b], milieu, _place_optimale(q, milieu, v[a], v[b])], axis=1)   # (E, 4, 3)
        h = np.concatenate([places, np.ones(places.shape[:2] + (1,))], axis=2)
        couts = np.einsum("eki,eij,ekj->ek", h, q, h)
        rang_e = np.arange(len(a))
        # Place de repli : la meilleure des trois places sur la surface (un sommet ou le milieu), prise quand la
        # place optimale retournerait une face.
        repli = np.argmin(couts[:, :3], axis=1)
        cout_repli, place_repli = np.maximum(couts[rang_e, repli], 0.0), places[rang_e, repli]
        optimale = couts[:, 3] < couts[rang_e, repli]
        cout = np.where(optimale, np.maximum(couts[:, 3], 0.0), cout_repli)
        place = np.where(optimale[:, None], places[:, 3], place_repli)
        valide = taille[par_sommet[a]] > 4
        # Condition de lien : exactement deux voisins communs.
        adj = csr_matrix((np.ones(2 * len(a)), (np.concatenate([a, b]), np.concatenate([b, a]))), shape=(nv, nv))
        communs = np.asarray((adj @ adj)[a, b]).reshape(-1)
        valide &= communs == 2
        cles = a * len(v) + b
        if len(self.interdites):
            valide &= ~np.isin(cles, self.interdites)
        if not valide.any():
            return 0
        # Lot glouton : seules les arêtes parmi la fraction LOT_GLOBAL la moins chère de TOUTE la surface sont
        # candidates. Sans ce seuil global, une arête n'a qu'à être la moins chère de son voisinage : en fin de
        # réduction, ce minimum local peut être un effondrement très coûteux, et l'écart saute d'un palier à
        # l'autre — la recherche s'arrêtait alors loin du plus petit nombre de faces (constat du 28/11/2026 : un
        # pavé gardait 56 faces aligné et 132 tourné, au lieu de 12). Si rien du lot ne s'effondre, toutes les
        # arêtes valides redeviennent candidates : le lot ordonne la réduction, il ne l'arrête jamais.
        lot = valide.copy()
        if int(valide.sum()) > 1:
            k = int(LOT_GLOBAL * (int(valide.sum()) - 1))
            lot &= cout <= np.partition(cout[valide], k)[k]
        pris = np.zeros(0, np.int64)
        for candidats in (lot, valide.copy()):
            pris = self._choisir(candidats, cout, place, optimale, cout_repli, place_repli, a, b, nv)
            if len(pris):
                break
        if len(pris) == 0:
            return 0
        if au_plus is not None:
            pris = pris[np.argsort(cout[pris], kind="stable")[:au_plus]]
        self.dernieres = cles[pris]
        ga, gb = a[pris], b[pris]
        v[ga] = place[pris]
        self.q[ga] += self.q[gb]
        vers = np.arange(nv)
        vers[gb] = ga
        f = vers[f]
        garde = (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])
        self.faces = f[garde]
        self.composante = self.composante[garde]
        return int(len(pris))

    def _choisir(self, candidats: np.ndarray, cout: np.ndarray, place: np.ndarray, optimale: np.ndarray,
                 cout_repli: np.ndarray, place_repli: np.ndarray, a: np.ndarray, b: np.ndarray, nv: int) -> np.ndarray:
        """Arêtes indépendantes à effondrer parmi `candidats` : rang strict (coût puis indice), une arête n'est prise
        que si elle est la moins chère à deux anneaux de ses deux sommets. Une arête qui retournerait une face à sa
        place optimale est reprise à sa place de repli ; refusée encore, elle est écartée et la sélection refaite :
        sinon, restée la moins chère, elle bloquerait son voisinage à chaque tour."""
        pris = np.zeros(0, np.int64)
        refuse = np.zeros(0, dtype=bool)
        for _ in range(SELECTIONS_PAR_TOUR):
            rang = np.empty(len(a), dtype=np.int64)
            rang[np.lexsort((np.arange(len(a)), cout))] = np.arange(len(a))
            rang[~candidats] = len(a) + 1
            anneau1 = np.full(nv, len(a) + 1, dtype=np.int64)
            np.minimum.at(anneau1, a, rang)
            np.minimum.at(anneau1, b, rang)
            anneau2 = anneau1.copy()
            np.minimum.at(anneau2, a, anneau1[b])
            np.minimum.at(anneau2, b, anneau1[a])
            pris = np.flatnonzero(candidats & (rang == anneau2[a]) & (rang == anneau2[b]))
            if len(pris) == 0:
                return pris
            refuse = self._retournerait(pris, a, b, place)
            if not refuse.any():
                return pris
            r = pris[refuse]
            reprise = r[optimale[r]]
            candidats[r[~optimale[r]]] = False
            optimale[reprise] = False
            place[reprise], cout[reprise] = place_repli[reprise], cout_repli[reprise]
        return pris[~refuse]

    def _retournerait(self, pris: np.ndarray, a: np.ndarray, b: np.ndarray, place: np.ndarray) -> np.ndarray:
        """Pour chaque arête prise : une face voisine se retournerait-elle, ou deviendrait-elle plate ?"""
        f, v = self.faces, self.sommets
        proprio = np.full(len(v), -1, dtype=np.int64)
        proprio[a[pris]] = np.arange(len(pris))
        proprio[b[pris]] = np.arange(len(pris))
        touche = proprio[f].max(axis=1)
        ici = np.flatnonzero(touche >= 0)
        k = touche[ici]
        fa, fb = a[pris][k], b[pris][k]
        fi = f[ici]
        remplace = (fi == fa[:, None]) | (fi == fb[:, None])
        deux = remplace.sum(axis=1) == 2
        avant = v[fi]
        apres = avant.copy()
        apres[remplace] = np.repeat(place[pris][k], 3, axis=0).reshape(-1, 3, 3)[remplace]
        n0 = np.cross(avant[:, 1] - avant[:, 0], avant[:, 2] - avant[:, 0])
        n1 = np.cross(apres[:, 1] - apres[:, 0], apres[:, 2] - apres[:, 0])
        l0, l1 = np.linalg.norm(n0, axis=1), np.linalg.norm(n1, axis=1)
        mauvais = ~deux & ((np.einsum("ij,ij->i", n0, n1) < COS_RETOURNEMENT * l0 * l1) | (l1 <= 1e-12 * l0))
        refuse = np.zeros(len(pris), dtype=bool)
        np.logical_or.at(refuse, k, mauvais)
        return refuse

    def triangles(self) -> np.ndarray:
        return self.sommets[self.faces]


def _nommer_sortie_ancienne(rapport: dict[str, Any], source_glb: str | Path, sortie_glb: str | Path) -> dict[str, Any]:
    """Un échec ne laisse jamais croire qu'il a écrit : si un fichier existe déjà à la sortie demandée, il n'est
    ni effacé (il peut être un résultat antérieur valide) ni tu — le rapport le nomme comme ancien et conservé."""
    try:
        sortie = Path(sortie_glb)
        existe = not rapport.get("ecrit") and sortie.exists()
        meme = existe and Path(source_glb).exists() and sortie.resolve() == Path(source_glb).resolve()
    except (OSError, TypeError, ValueError):
        return rapport
    if existe and not meme:
        rapport["sortie_ancienne"] = str(sortie)
        rapport.setdefault("limites", []).append(
            "un fichier ancien existe déjà à %s : il est laissé en place, intact, et ne vient pas de cet appel"
            % sortie)
    return rapport


def _refus(construction: str, source_glb: str | Path, motif: str) -> dict[str, Any]:
    return {"schema": SCHEMA, "construction": construction, "fichier": str(source_glb), "sortie": None,
            "ecrit": False, "limites": [], "motif": motif}


def facetter(source_glb: str | Path, sortie_glb: str | Path, erreur_de_forme: float = ERREUR_DE_FORME) -> dict[str, Any]:
    """Rend un modèle à facettes planes et unies. Rend le rapport (voir la docstring du module)."""
    return _nommer_sortie_ancienne(_facetter(source_glb, sortie_glb, erreur_de_forme), source_glb, sortie_glb)


def _facetter(source_glb: str | Path, sortie_glb: str | Path, erreur_de_forme: Any) -> dict[str, Any]:
    debut = time.time()
    nombre = isinstance(erreur_de_forme, (int, float, np.integer, np.floating)) and not isinstance(erreur_de_forme, bool)
    if not nombre or not np.isfinite(erreur_de_forme) or not (0 < erreur_de_forme < 1):
        return _refus("facettes", source_glb, "erreur de forme hors de ]0, 1[ (fraction de la diagonale) : %r"
                      % (erreur_de_forme,))
    erreur_de_forme = float(erreur_de_forme)
    # Points d'origine espacés d'une demi-erreur : un écart lu au point le plus proche ne se trompe alors que de
    # quelques pour cent de l'erreur admise.
    rapport, source, fragments = _ouvrir(source_glb, sortie_glb, "facettes", 0.5 * erreur_de_forme)
    if source is None:
        return rapport
    from skimage import measure

    d = source.diagonale
    pas = NOEUDS_PAR_ERREUR * erreur_de_forme * d
    origine, forme = source.grille(pas, 2)
    if np.prod(forme) > NOEUDS_MAX:
        facteur = float(np.cbrt(np.prod(forme) / NOEUDS_MAX))
        pas *= facteur
        origine, forme = source.grille(pas, 2)
        rapport["limites"].append("grille du volume élargie %.2g fois (plafond de %d nœuds)" % (facteur, NOEUDS_MAX))
    dedans = interieur(source.soude.triangles, origine, pas, forme)
    if not dedans.any():
        rapport["motif"] = "la surface n'enferme aucun volume à cette échelle : rien à facetter"
        rapport["limites"] = source.limites + rapport["limites"]
        return rapport
    # Volume = solide ∪ coque d'épaisseur ρ autour de la surface : une partie plus mince qu'un pas (vitre, tige,
    # nappe) garde ainsi un volume au lieu de disparaître entre deux nœuds, au prix d'un débord uniforme de ρ.
    # La distance n'est lue qu'aux coins des cellules qui contiennent de la surface : ailleurs, le signe suffit.
    rho = EPAISSISSEMENT * pas
    cellule = np.floor((source.points - origine) / pas).astype(np.int64)
    cellule = np.unique(np.clip(cellule, 0, np.asarray(forme) - 2), axis=0)
    coins = np.unique((cellule[:, None, :] + np.array(list(np.ndindex(2, 2, 2)))[None]).reshape(-1, 3), axis=0)
    distance = np.full(forme, 2.0 * pas)
    distance[tuple(coins.T)] = source.distance(origine + pas * coins, 2.0 * pas)
    champ = np.minimum(np.where(dedans, -distance, distance), distance - rho)
    # Un nœud exactement sur la surface ferait coïncider plusieurs sommets des cubes marchants en un triangle
    # plat, que l'extraction retire en ouvrant une fente : il est poussé d'un milliardième de pas vers l'extérieur.
    champ[champ == 0.0] = 1e-9 * pas
    volume_s, volume_f, _, _ = measure.marching_cubes(champ.astype(np.float32), level=0.0, spacing=(pas, pas, pas),
                                                      allow_degenerate=False)
    volume_s = volume_s.astype(np.float64) + origine
    volume_f = volume_f.astype(np.int64)
    t = volume_s[volume_f]
    if np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() < 0:
        volume_f = volume_f[:, ::-1]
    # Une composante dont la surface est sous celle d'une boule de deux pas de rayon peut être une bulle du vote de
    # parité (un nœud mal voté) ou une vraie petite pièce. Elle n'est une bulle que si elle ne porte aucune
    # surface d'origine que le reste du volume ne montre pas déjà : une pièce séparée porte la sienne et reste.
    # (Constat du 28/11/2026 : une bille de 0,6 % de l'aire disparaissait, et le 99e centile de l'écart ne le
    # voyait pas.)
    t = volume_s[volume_f]
    aire_face = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    composante = _composantes(volume_f, len(volume_s))
    aire_composante = np.bincount(composante, weights=aire_face)
    petite = (aire_composante < BULLE_EN_PAS2 * pas * pas) & (aire_composante > 0)
    porteuses = _petites_pieces_portant_la_surface(source, volume_s, volume_f, composante, petite,
                                                   (LECTURE_DU_VOLUME_EN_PAS + 1.0) * pas)
    bulle = petite.copy()
    bulle[porteuses] = False
    bulle |= aire_composante <= 0
    retirees = int((bulle & (aire_composante > 0)).sum())
    if bulle.all():
        rapport["motif"] = "le volume relu n'a aucune partie plus grande qu'une boule de deux pas : rien à facetter"
        return rapport
    volume_f = volume_f[~bulle[composante]]

    # Le moins de faces possible dont l'écart ne dépasse celui du volume relu que de l'erreur de forme. L'écart
    # est lu sur un sous-ensemble fixe des points d'origine et vise une fraction de l'erreur, la vérification
    # relisant le fichier écrit avec tous les points.
    temoins = source.points[:: max(1, len(source.points) // TEMOINS_DE_RECHERCHE)]
    espacement = 0.5 * erreur_de_forme * d
    ecart_du_volume = _ecart(temoins, volume_s[volume_f], espacement)
    borne = erreur_de_forme * d + LECTURE_DU_VOLUME_EN_PAS * pas
    if ecart_du_volume > LECTURE_DU_VOLUME_EN_PAS * pas:
        rapport["motif"] = ("le volume relu s'écarte de l'original de %.4g de la diagonale (99e centile), au-delà des "
                            "%.4g que sa lecture s'autorise : une partie de la surface n'a pas été retrouvée"
                            % (ecart_du_volume / d, LECTURE_DU_VOLUME_EN_PAS * pas / d))
        rapport["limites"] = source.limites + rapport["limites"]
        return rapport
    visee = min(ecart_du_volume + MARGE_DE_RECHERCHE * erreur_de_forme * d, MARGE_DE_RECHERCHE * borne)
    # On effondre en mesurant l'écart à chaque palier ; au premier palier hors de la visée, on repart du dernier
    # palier tenu avec des paliers plus fins. Le résultat est à un pas de palier fin près le plus petit tenu.
    reduction = _Reduction(volume_s, volume_f)
    tenu = (_ecart(temoins, reduction.triangles(), espacement), reduction.faces.copy(), reduction.sommets.copy(),
            reduction.q.copy(), reduction.composante.copy())
    essais = 1
    arret = "écart"
    for palier in PALIERS:
        prochain = len(reduction.faces) * palier
        while True:
            if reduction.tour() == 0:
                arret = "topologie"
                break
            if len(reduction.faces) > prochain:
                continue
            essais += 1
            ecart = _ecart(temoins, reduction.triangles(), espacement)
            if ecart > visee:
                arret = "écart"
                break
            tenu = (ecart, reduction.faces.copy(), reduction.sommets.copy(), reduction.q.copy(),
                    reduction.composante.copy())
            prochain = len(reduction.faces) * palier
        reduction.faces, reduction.sommets, reduction.q, reduction.composante = (x.copy() for x in tenu[1:])
    # Effondrements un à un depuis le dernier état tenu : l'erreur quadrique (somme des carrés des distances aux
    # plans, pondérée par l'aire) sous-estime un coin coupé, que l'écart mesuré (99e centile) voit. Un
    # effondrement mesuré au-delà de la visée est interdit et le suivant essayé ; la recherche s'arrête après
    # ECHECS_UNITAIRES refus de suite (constat du 28/11/2026 : un pavé tourné restait à 36 faces parce qu'un seul
    # effondrement, celui d'un coin, dépassait la visée).
    echecs = unitaires = 0
    while arret == "écart" and echecs < ECHECS_UNITAIRES and unitaires < MESURES_UNITAIRES:
        if reduction.tour(au_plus=1) == 0:
            arret = "topologie"
            break
        unitaires += 1
        essais += 1
        ecart = _ecart(temoins, reduction.triangles(), espacement)
        if ecart > visee:
            reduction.interdire(reduction.dernieres)
            reduction.faces, reduction.sommets, reduction.q, reduction.composante = (x.copy() for x in tenu[1:])
            echecs += 1
            continue
        echecs = 0
        tenu = (ecart, reduction.faces.copy(), reduction.sommets.copy(), reduction.q.copy(),
                reduction.composante.copy())
    ecart_atteint, faces, sommets = tenu[0], tenu[1], tenu[2]
    t = sommets[faces]
    croix = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    aire = 0.5 * np.linalg.norm(croix, axis=1)
    garde = aire > 0
    faces, t, croix, aire = faces[garde], t[garde], croix[garde], aire[garde]
    normale = croix / (2.0 * aire)[:, None]

    # Chaque point de la surface d'origine va à la facette la plus proche : lue sur un semis dense de la nouvelle
    # surface, à moins d'un espacement près.
    semis_face, semis_bary = style.tirer(aire, int(np.clip(aire.sum() / source.espacement ** 2, POINTS_MIN, POINTS_MAX)))
    semis = np.einsum("nk,nkd->nd", semis_bary, t[semis_face])
    _, facette_du_point = _Semis(semis, float(aire.sum()), semis_face).plus_proche(source.points)
    centres = t.mean(axis=1)

    def facette_coloree_la_plus_proche(sans_couleur: np.ndarray, colorees: np.ndarray) -> np.ndarray:
        # Peu de facettes : un arbre de leurs centres suffit, sa recherche est bornée par leur nombre.
        _, k = cKDTree(centres[colorees]).query(centres[sans_couleur], k=1)
        return colorees[k]

    couleur, materiau, bilan_couleur = _colorer(source, facette_du_point, len(faces), centres, borne,
                                                facette_coloree_la_plus_proche)
    materiaux_sortie, rapport_matiere = _materiaux_de_sortie(source, materiau)
    primitives = []
    for m, mat in materiaux_sortie.items():
        ici = np.flatnonzero(materiau == m)
        primitives.append({"positions": t[ici].reshape(-1, 3), "normales": np.repeat(normale[ici], 3, axis=0),
                           "couleurs": np.repeat(couleur[ici], 3, axis=0),
                           "indices": np.arange(3 * len(ici)).reshape(-1, 3), "materiau": mat})
    taille_moyenne = float(np.sqrt(aire.sum() / len(faces) / (np.sqrt(3.0) / 4.0))) / d
    rapport.update({
        "fait": ["volume lu sur une grille de %s nœuds (pas %.4g de la diagonale), vote de parité sur trois axes"
                 % ("×".join(map(str, forme)), pas / d),
                 "surface du volume par cubes marchants : %d faces, %d bulles sous la résolution retirées (aucune "
                 "ne portait de surface d'origine), %d petites pièces gardées parce qu'elles en portent"
                 % (len(volume_f), retirees, len(porteuses)),
                 "réduction par effondrement d'arêtes à erreur quadrique, variété fermée gardée à chaque tour, "
                 "jusqu'au plus petit nombre de faces qui tient l'erreur de forme (%d mesures)" % essais,
                 "une couleur unie par facette (moyenne linéaire de l'albédo d'origine projeté), sommets dédoublés "
                 "aux normales de face"],
        "faces_avant": int(len(source.soude.faces)), "faces_apres": int(len(faces)),
        "critere": {"nom": "erreur de forme maximale : 99e centile de la distance de la surface d'origine aux "
                            "facettes, rapporté à la diagonale",
                    "demande": erreur_de_forme, "atteint": round((ecart_atteint - ecart_du_volume) / d, 6),
                    "ecart_du_volume_relu": round(ecart_du_volume / d, 6),
                    "pas_du_volume_sur_diagonale": round(pas / d, 9),
                    "ecart_des_facettes": round(ecart_atteint / d, 6),
                    "faces": int(len(faces)),
                    "arret": (("l'écart visé est atteint : les %d effondrements suivants les moins chers le "
                               "dépassent tous" % echecs if echecs >= ECHECS_UNITAIRES else
                               "plafond de %d mesures un à un atteint sous l'écart visé" % MESURES_UNITAIRES)
                              if arret == "écart" else
                              "plus aucune arête ne s'effondre sans changer la topologie (anses, pièces) ni "
                              "retourner une face : l'écart reste sous la visée"),
                    "cote_moyen_d_une_facette_sur_diagonale": round(taille_moyenne, 6)},
        "matiere": {"reportee": rapport_matiere, "perdue": _perdu(source)},
        "couleur": {"lue_sur_la_surface": round(source.couleur_lue, 6), "elements": bilan_couleur,
                    "source": "texture" if rapport["entree"]["texture_de_couleur"] else "facteur et couleurs de sommets"},
        "cout": {"noeuds_du_volume": int(np.prod(forme)), "plafond_de_noeuds": NOEUDS_MAX,
                 "points_de_surface": int(len(source.points)), "plafond_de_points": POINTS_MAX}})
    return _conclure(rapport, source, primitives, Path(sortie_glb), borne / d, fragments, debut)


# --------------------------------------------------------------------------------------------- blocs


def _sans_contact_critique(plein: np.ndarray, priorite: np.ndarray) -> int:
    """Comble les contacts par une seule arête ou un seul coin (configurations critiques de Latecki), pour le
    plein comme pour le vide, en remplissant le cube de plus haute priorité. Rend le nombre de cubes ajoutés."""
    ajoutes = 0
    tranches = (slice(None, -1), slice(1, None))
    while True:
        avant = int(plein.sum())
        # Arêtes : dans chaque carré 2×2 d'un plan d'axes, deux cubes en diagonale et les deux autres vides.
        for a in range(3):
            b, c = [k for k in range(3) if k != a]

            def coin(db: int, dc: int) -> tuple[slice, ...]:
                s = [slice(None)] * 3
                s[b], s[c] = tranches[db], tranches[dc]
                return tuple(s)

            for p, q, r, s in (((0, 0), (1, 1), (1, 0), (0, 1)), ((1, 0), (0, 1), (0, 0), (1, 1))):
                a1, a2 = coin(*p), coin(*q)
                v1, v2 = coin(*r), coin(*s)
                critique = plein[a1] & plein[a2] & ~plein[v1] & ~plein[v2]
                if critique.any():
                    premier = priorite[v1] >= priorite[v2]
                    vue1, vue2 = plein[v1], plein[v2]
                    vue1 |= critique & premier
                    vue2 |= critique & ~premier
        # Coins : dans chaque cube 2×2×2, deux coins opposés d'un côté et les six autres de l'autre.
        for coins in (((0, 0, 0), (1, 1, 1)), ((1, 0, 0), (0, 1, 1)), ((0, 1, 0), (1, 0, 1)), ((0, 0, 1), (1, 1, 0))):
            vues = {o: plein[tuple(tranches[k] for k in o)] for o in np.ndindex(2, 2, 2)}
            autres = [o for o in vues if o not in coins]
            for etat in (True, False):
                deux = (vues[coins[0]] == etat) & (vues[coins[1]] == etat)
                for o in autres:
                    deux &= vues[o] != etat
                if deux.any():
                    # Le plein isolé se relie par un voisin du premier coin ; le vide isolé est comblé.
                    cible = coins[0] if not etat else tuple(1 - k if i == 0 else k for i, k in enumerate(coins[0]))
                    vue = plein[tuple(tranches[k] for k in cible)]
                    vue |= deux
        apres = int(plein.sum())
        ajoutes += apres - avant
        if apres == avant:
            return ajoutes


def en_blocs(source_glb: str | Path, sortie_glb: str | Path, cellules: int = CELLULES) -> dict[str, Any]:
    """Rend un modèle fait de cubes alignés sur les axes. Rend le rapport (voir la docstring du module)."""
    return _nommer_sortie_ancienne(_en_blocs(source_glb, sortie_glb, cellules), source_glb, sortie_glb)


def _forme_des_blocs(etendue: np.ndarray, cellules: int, ampleur: float) -> tuple[float, np.ndarray, tuple[int, ...]]:
    """(pas, cellules par axe, forme de la grille avec une couche vide de chaque côté)."""
    pas = float(etendue.max()) / cellules
    n = np.maximum(_nombre_de_pas(etendue, pas, ampleur), 1).astype(np.int64)
    return pas, n, tuple(int(k) for k in n + 2)


def _bords_vides(plein: np.ndarray) -> None:
    plein[0, :, :] = plein[-1, :, :] = plein[:, 0, :] = plein[:, -1, :] = plein[:, :, 0] = plein[:, :, -1] = False


def _pieces_sans_cube(source: _Source, plein: np.ndarray, cellule_point: np.ndarray) -> int:
    """Une pièce de la surface d'origine (composante connexe) plus petite qu'un cube, posée loin des centres de
    cellules, n'a aucun cube plein : elle reçoit celui de la cellule qui contient le plus de ses points, sans quoi
    elle disparaîtrait. Rend le nombre de cubes ajoutés."""
    composante = _composantes(source.soude.faces, len(source.soude.sommets))
    du_point = composante[source.face_du_point]
    plat = np.ravel_multi_index(tuple(cellule_point.T), plein.shape)
    couvert = np.zeros(int(composante.max()) + 1, dtype=bool)
    np.logical_or.at(couvert, du_point, plein.reshape(-1)[plat])
    a_des_points = np.zeros_like(couvert)
    a_des_points[du_point] = True
    manque = np.flatnonzero(a_des_points & ~couvert)
    if len(manque) == 0:
        return 0
    ici = np.isin(du_point, manque)
    cle, compte = np.unique(np.stack([du_point[ici], plat[ici]], axis=1), axis=0, return_counts=True)
    cle = cle[np.lexsort((-compte, cle[:, 0]))]                 # par pièce, la cellule la plus peuplée d'abord
    premier = np.ones(len(cle), dtype=bool)
    premier[1:] = cle[1:, 0] != cle[:-1, 0]
    plein.reshape(-1)[cle[premier, 1]] = True
    return int(premier.sum())


def _plafond_de_cellules(etendue: np.ndarray, cellules: int, ampleur: float) -> int:
    """Le plus grand nombre de cellules (le long de la plus grande dimension) dont la grille tient sous le plafond."""
    c = max(2, int(cellules * (GRILLE_BLOCS_MAX / np.prod(_forme_des_blocs(etendue, cellules, ampleur)[2])) ** (1 / 3)) + 2)
    while c > 2 and np.prod(_forme_des_blocs(etendue, c, ampleur)[2]) > GRILLE_BLOCS_MAX:
        c -= 1
    return c


def _en_blocs(source_glb: str | Path, sortie_glb: str | Path, cellules: Any) -> dict[str, Any]:
    debut = time.time()
    if isinstance(cellules, bool) or not isinstance(cellules, (int, np.integer)) or cellules < 2:
        return _refus("blocs", source_glb, "il faut au moins deux cellules (un nombre entier) le long de la plus grande "
                                           "dimension : %r" % (cellules,))
    cellules = int(cellules)
    # Le pas relatif à la diagonale n'est connu qu'après lecture ; l'échantillonnage suit le pas réel ci-dessous.
    rapport, source, fragments = _ouvrir(source_glb, sortie_glb, "blocs",
                                         1.0 / (POINTS_PAR_PAS * cellules * np.sqrt(3.0)))
    if source is None:
        return rapport
    # Les cellules bordent exactement la plus grande dimension (N cellules de bord à bord) et sont centrées sur
    # les autres : un sujet symétrique donne des cubes symétriques. Une couche vide de chaque côté ferme le volume.
    bas, haut = source.boite()
    etendue = haut - bas
    pas, n, forme = _forme_des_blocs(etendue, cellules, source.ampleur)
    total = int(np.prod(forme))
    rapport["cout"] = {"cellules_de_grille": total, "plafond_de_cellules": GRILLE_BLOCS_MAX,
                       "memoire_de_grille_estimee_mo": round(total * OCTETS_PAR_CELLULE / 2 ** 20, 1),
                       "points_de_surface": int(len(source.points)), "plafond_de_points": POINTS_MAX}
    if total > GRILLE_BLOCS_MAX:
        rapport["motif"] = ("%d cellules le long de la plus grande dimension font une grille de %s = %d cellules, "
                            "au-delà du plafond de %d (%.0f Mo de travail) : cette forme en admet au plus %d"
                            % (cellules, "×".join(map(str, forme)), total, GRILLE_BLOCS_MAX,
                               GRILLE_BLOCS_MAX * OCTETS_PAR_CELLULE / 2 ** 20,
                               _plafond_de_cellules(etendue, cellules, source.ampleur)))
        rapport["limites"] = list(dict.fromkeys(source.limites + rapport["limites"]))
        return rapport
    if source.espacement > pas / POINTS_PAR_PAS:
        source.espacement_relatif = pas / POINTS_PAR_PAS / source.diagonale
        motif = source.echantillonner()
        if motif:
            rapport["motif"] = motif
            return rapport
        rapport["cout"]["points_de_surface"] = int(len(source.points))
    noeuds_origine = 0.5 * (bas + haut) - 0.5 * pas * n - pas
    centres_origine = noeuds_origine + 0.5 * pas
    dedans = interieur(source.soude.triangles, centres_origine, pas, forme)
    # Un point posé sur la face la plus haute tomberait dans la couche vide du bord : il va à la cellule voisine.
    cellule_point = np.clip(np.floor((source.points - noeuds_origine) / pas).astype(np.int64), 1,
                            np.asarray(forme) - 2)
    # La distance à la surface n'est lue qu'aux centres à moins de deux cellules d'un point de surface : un centre
    # plus loin est à plus de 2,5 pas de tout point, donc au-delà de la borne de 2 pas que la lecture s'impose —
    # le résultat est celui d'une lecture en chaque centre, en un temps qui suit l'aire et non le volume.
    from scipy import ndimage

    occupe = np.zeros(forme, dtype=bool)
    occupe[tuple(cellule_point.T)] = True
    proches = np.argwhere(ndimage.binary_dilation(occupe, structure=np.ones((3, 3, 3), dtype=bool), iterations=2))
    del occupe
    distance = np.full(forme, 2.0 * pas)
    distance[tuple(proches.T)] = source.distance(centres_origine + pas * proches, 2.0 * pas)
    del proches
    # Strictement sous la demi-cellule : une face plane posée sur un bord de cellule ne déborde pas d'un cube.
    plein = dedans | (distance < 0.5 * pas)
    _bords_vides(plein)
    gardees = _pieces_sans_cube(source, plein, cellule_point)
    if not plein.any():
        rapport["motif"] = "aucun cube plein : la surface est plus petite qu'une cellule"
        return rapport
    priorite = np.where(dedans, distance, -distance)
    del dedans, distance
    ajoutes = _sans_contact_critique(plein, priorite)
    del priorite
    _bords_vides(plein)

    # Faces visibles : un cube plein contre une cellule vide. Seuls les cubes qui en ont une sont numérotés et
    # colorés ; un cube intérieur ne se voit pas et ne coûte rien.
    carre = np.array([[0, 0], [1, 0], [1, 1], [0, 1]])
    faces_visibles, normales, plats = [], [], []
    for a in range(3):
        b, c = (a + 1) % 3, (a + 2) % 3
        for signe in (1, -1):
            visibles = np.argwhere(plein & ~np.roll(plein, -signe, axis=a))
            if len(visibles) == 0:
                continue
            coins = np.repeat(visibles[:, None, :], 4, axis=1).astype(np.float64)
            coins[:, :, a] += 1.0 if signe > 0 else 0.0
            ordre = carre if signe > 0 else carre[::-1]
            coins[:, :, b] += ordre[:, 0]
            coins[:, :, c] += ordre[:, 1]
            faces_visibles.append(noeuds_origine + pas * coins)
            normale = np.zeros(3)
            normale[a] = signe
            normales.append(np.tile(normale, (len(visibles), 1)))
            plats.append(np.ravel_multi_index(tuple(visibles.T), forme))
    quads, normales, plats = np.concatenate(faces_visibles), np.concatenate(normales), np.concatenate(plats)
    cubes_visibles, porteur = np.unique(plats, return_inverse=True)
    centres_visibles = centres_origine + pas * np.column_stack(np.unravel_index(cubes_visibles, forme))

    # Chaque point de surface va au cube qui le contient ; s'il tombe dans une cellule vide (la surface frôle un
    # cube sans y entrer), au cube visible le plus proche — à moins de 2,5 pas, sinon à la cellule pleine la plus
    # proche par la transformée de distance de la grille (temps linéaire en cellules).
    plat_point = np.ravel_multi_index(tuple(cellule_point.T), forme)
    element = np.searchsorted(cubes_visibles, plat_point)
    element = np.minimum(element, len(cubes_visibles) - 1)
    element[cubes_visibles[element] != plat_point] = -1
    hors = np.flatnonzero(~plein.reshape(-1)[plat_point])
    if len(hors):
        d, j = cKDTree(centres_visibles).query(source.points[hors], k=1, distance_upper_bound=2.5 * pas)
        lu = np.isfinite(d)
        element[hors[lu]] = j[lu]
        reste = hors[~lu]
        if len(reste):
            indices = ndimage.distance_transform_edt(~plein, return_distances=False, return_indices=True)
            voisin = np.ravel_multi_index(tuple(indices[:, cellule_point[reste, 0], cellule_point[reste, 1],
                                                        cellule_point[reste, 2]]), forme)
            del indices
            k = np.minimum(np.searchsorted(cubes_visibles, voisin), len(cubes_visibles) - 1)
            element[reste] = np.where(cubes_visibles[k] == voisin, k, -1)

    def cube_colore_le_plus_proche(sans_couleur: np.ndarray, colores: np.ndarray) -> np.ndarray:
        graine = np.zeros(forme, dtype=bool)
        graine.reshape(-1)[cubes_visibles[colores]] = True
        indices = ndimage.distance_transform_edt(~graine, return_distances=False, return_indices=True)
        cible = np.unravel_index(cubes_visibles[sans_couleur], forme)
        voisin = np.ravel_multi_index(tuple(indices[:, cible[0], cible[1], cible[2]]), forme)
        return np.searchsorted(cubes_visibles, voisin)

    couleur, materiau, bilan_couleur = _colorer(source, element, len(cubes_visibles), centres_visibles, 2.5 * pas,
                                                cube_colore_le_plus_proche)
    materiaux_sortie, rapport_matiere = _materiaux_de_sortie(source, materiau)
    primitives = []
    for m, mat in materiaux_sortie.items():
        ici = np.flatnonzero(materiau[porteur] == m)
        base = 4 * np.arange(len(ici))[:, None]
        primitives.append({"positions": quads[ici].reshape(-1, 3), "normales": np.repeat(normales[ici], 4, axis=0),
                           "couleurs": np.repeat(couleur[porteur[ici]], 4, axis=0),
                           "indices": np.concatenate([base + [0, 1, 2], base + [0, 2, 3]], axis=1).reshape(-1, 3),
                           "materiau": mat})
    axe = int(np.argmax(etendue))
    occupe_axe = np.flatnonzero(plein.any(axis=tuple(k for k in range(3) if k != axe)))
    rapport.update({
        "fait": ["volume lu aux centres d'une grille de %s cellules (pas %.4g de la diagonale), vote de parité sur "
                 "trois axes" % ("×".join(str(k - 2) for k in forme), pas / source.diagonale),
                 "cube plein : centre intérieur ou à moins d'une demi-cellule de la surface",
                 "%d cubes ajoutés pour garder les pièces plus petites qu'un cube" % gardees,
                 "%d cubes ajoutés pour supprimer les contacts par une arête ou un coin" % ajoutes,
                 "une couleur par cube visible (moyenne linéaire de la surface d'origine qu'il contient), faces "
                 "visibles seules, sommets dédoublés aux normales de face",
                 "faces coplanaires de même couleur non fusionnées (une fusion crée des jonctions en T qui "
                 "rouvrent la surface)"],
        "faces_avant": int(len(source.soude.faces)), "faces_apres": int(2 * len(quads)),
        "critere": {"nom": "cellules le long de la plus grande dimension", "demande": int(cellules),
                    "atteint": int(np.ptp(occupe_axe) + 1), "pas": pas,
                    "pas_sur_diagonale": round(pas / source.diagonale, 6), "cubes": int(plein.sum()),
                    "cubes_visibles": int(len(cubes_visibles))},
        "matiere": {"reportee": rapport_matiere, "perdue": _perdu(source)},
        "couleur": {"lue_sur_la_surface": round(source.couleur_lue, 6), "elements": bilan_couleur,
                    "source": "texture" if rapport["entree"]["texture_de_couleur"] else "facteur et couleurs de sommets"}})
    del plein
    return _conclure(rapport, source, primitives, Path(sortie_glb),
                     ECART_BLOCS_EN_CELLULES * pas / source.diagonale, fragments, debut)


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description="Donner à un maillage une construction de style (facettes ou blocs)")
    a.add_argument("construction", choices=CONSTRUCTIONS)
    a.add_argument("entree")
    a.add_argument("sortie")
    a.add_argument("--erreur-de-forme", type=float, default=ERREUR_DE_FORME,
                   help="écart maximal (99e centile) à la surface d'origine, en fraction de la diagonale "
                        "(défaut %(default)s)")
    a.add_argument("--cellules", type=int, default=CELLULES,
                   help="cubes le long de la plus grande dimension (défaut %(default)s)")
    args = a.parse_args(arguments)
    if args.construction == "facettes":
        rapport = facetter(args.entree, args.sortie, args.erreur_de_forme)
    else:
        rapport = en_blocs(args.entree, args.sortie, args.cellules)
    print(json.dumps(rapport, ensure_ascii=False, indent=1))
    return 0 if rapport.get("ecrit") else 2


if __name__ == "__main__":
    raise SystemExit(main())
