"""Écart mesuré entre un livrable 3D et sa vérité terrain : à quel point la reconstruction EST l'objet.

Le banc fabrique un objet connu, en rend des vues, les donne au pipeline et récupère une reconstruction. Ce
module compare les deux surfaces, sans rien savoir de ce qu'elles représentent. C'est la seule mesure de justesse
absolue du juge : les autres instruments mesurent un fichier seul ou sa ressemblance à une image.

**Recalage.** Le livrable est ramené sur la vérité par une similitude x ↦ s·R·x + t (échelle, rotation,
translation), qui rend les mesures indépendantes de l'unité de chaque fichier :

1. candidats : les vingt-quatre rotations axiales (permutations signées de déterminant +1), chacune composée avec
   27 petites rotations (l'identité et ±30° autour des 13 directions d'un cube) pour la recherche fine. Pour
   chacun, l'échelle de départ est la MÉDIANE des rapports d'étendue axe par axe — un axe tronqué (une moitié
   manquante) ou allongé (une excroissance) ne la fausse pas, les deux autres la fixent — et les centres des
   boîtes sont superposés ;
2. chaque candidat est noté par la distance symétrique robuste (ci-dessous) entre petits tirages de points ; les
   meilleurs candidats distincts passent au recalage itératif ;
3. recalage itératif par plus proches points de SURFACE (point exact du triangle le plus proche, pas le plus
   proche point tiré), dans les deux sens, tronqué à la manière de TrICP (Chetverikov et al., 2002) : à chaque
   itération et dans chaque sens, seule la part ξ des appariements les plus courts est gardée, ξ minimisant
   e(ξ)/ξ^(1+λ) avec λ = 4 (e = erreur quadratique moyenne des appariements gardés). Une partie manquante, une
   partie inventée sont ainsi écartées au lieu de tirer le recalage. Chaque pas résout la petite similitude qui
   rapproche chaque point du plan tangent de son appariement (point-plan, linéarisé) : sur une surface arrondie,
   un recalage point à point ne glisse qu'à pas comptés. Le recalage grossier s'apparie à un nuage dense tiré
   sur la surface ; le recalage fin, au point exact du triangle le plus proche ;
4. la distance symétrique robuste d'un recalage est la moyenne, sur les deux sens, de √(min ψ(ξ)) : c'est le
   critère que le recalage minimise, rapporté à la diagonale de la vérité. Le meilleur candidat l'emporte.
   Le critère tronqué écarte jusqu'à 60 % des appariements, il est donc aveugle à un détail localisé qui seul
   distingue deux recalages d'un objet presque symétrique (une copie exacte d'un cube à bosse tournée de 180° a
   deux recalages de critère nul). Les candidats dont les critères diffèrent de moins de la plus fine
   tolérance du F-score sont donc départagés par la distance symétrique NON tronquée.

Si le critère, dans un sens, garde sa part plancher (40 %), plus de 60 % de la surface ne s'apparie pas : le
recalage n'est plus contraint par une majorité de la surface. C'est rapporté (`au_plancher`), et le recalage
n'est alors pas déclaré sûr.

Le rapport donne la rotation (son angle est l'erreur d'orientation du livrable : les deux fichiers sont censés
suivre la convention glTF, +Y vertical, face vers +Z), l'échelle appliquée (et son inverse, la taille livrée
rapportée à la vraie : l'erreur d'échelle), la translation, et la MARGE avec le meilleur recalage rival dont la
rotation s'écarte de plus de 45°. Un objet symétrique a plusieurs recalages équivalents : sa marge est faible,
et le rapport donne alors aussi les mesures sous le recalage rival — le verdict choisira. Les recalages en
MIROIR (le livrable inversé gauche-droite, x ↦ −x dans son repère, puis une similitude directe) sont cherchés à
part : si un miroir s'ajuste mieux, c'est rapporté, et rien n'est corrigé — les mesures principales restent
celles du recalage direct, c'est-à-dire de l'objet tel qu'il a été livré.

**Distances.** Chaque surface est couverte d'un tirage déterministe de points répartis selon l'aire (chaque
point représente la même aire : les mesures ne dépendent ni du découpage en triangles ni du nombre de sommets).
Pour chaque point, la distance à l'AUTRE surface est la distance exacte au triangle le plus proche — deux
surfaces identiques sont à distance nulle, quel que soit leur tirage. Toutes les distances sont rapportées à la
diagonale de la boîte de la vérité.

- **justesse** : du livrable vers la vérité — ce qui a été inventé ou déformé ;
- **complétude** : de la vérité vers le livrable — ce qui manque ;
- médiane, 90e et 99e centiles, maximum, moyenne ; **Chamfer** symétrique = moyenne des deux moyennes ;
- **F-score** aux tolérances τ = 0,5 %, 1 %, 2 %, 5 % de la diagonale : précision = part de l'aire du livrable
  à moins de τ de la vérité, rappel = part de l'aire de la vérité à moins de τ du livrable, F = 2PR/(P+R) ;
- **normales** aux points appariés : cosinus moyen entre la normale du point et celle du triangle le plus proche
  (1 = mêmes orientations, −1 = surface retournée), et la moyenne de sa valeur absolue (indépendante d'une
  orientation inversée des faces) ;
- **directions** : justesse et complétude par demi-espace des axes de la vérité, chaque point pesant la part de
  son aire tournée vers l'axe (max(0, n·e), l'aire projetée) : on sait si c'est le dos (−Z), les côtés ou le
  dessus qui sont faux ;
- **sans alignement** : les mêmes distances dans le repère livré, après superposition des centres des boîtes et
  égalisation de leurs diagonales seulement — c'est ce que voit l'utilisateur qui ouvre le fichier.

Exactitude. La recherche du triangle le plus proche découpe chaque surface en pièces de rayon au plus h (√ de
l'aire sur 200 000, agrandi si nécessaire pour que le nombre de pièces reste borné par la taille du fichier :
c'est alors écrit dans les limites) et examine les pièces dont le centre est parmi les plus proches. Une distance est PROUVÉE
exacte quand aucune pièce non examinée ne peut être plus proche (son centre est au-delà de la meilleure distance
plus h) ; sinon le rapport donne la part non prouvée et l'écart maximal possible, borne inférieure comprise, et
chaque F-score dit la part des points INDÉCIS à sa tolérance (distance retenue au-delà, borne inférieure en deçà) :
la précision et le rappel sont exacts à cette part près, par défaut. Loin de la surface, la borne prouvée reste
lâche (jusqu'à 2h) alors que la distance retenue est en pratique exacte au second ordre près.

**Volumes**, quand les deux surfaces sont fermées (chaque arête soudée bordée par deux faces) : rapport des
volumes (formule de la divergence, exacte) et recouvrement volumique (intersection sur union) sur une grille
d'occupation de 128 voxels par côté, remplie le long de rayons parallèles : chaque traversée de surface compte
±1 selon le sens de la normale (le nombre d'enroulement, qui se réduit à la parité de rayons pour des nappes qui
ne se chevauchent pas, et reste juste là où deux pièces fermées s'interpénètrent). Chaque face est tramée
exactement, si petite soit-elle : le recouvrement ne dépend pas du découpage. Les rayons sont décalés d'une
fraction irrationnelle de voxel : aucun ne passe exactement par une arête. Une surface fermée dont des faces
sont retournées est d'abord réorientée de façon cohérente (propagation par composante connexe, chaque
composante tournée vers l'extérieur) ; une surface fermée non orientable n'a pas de volume mesurable.

**Non mesurable** : fichier absent, illisible ou d'un format non pris en charge, hiérarchie de nœuds glTF
cyclique, aucun triangle d'aire non nulle, positions dont l'arrondi du calcul dépasse la tolérance de soudure
(1e-6 de la diagonale), surface plane (une seule face, ou plusieurs dans un même plan : son miroir est une
rotation, le recalage 3D n'y est pas déterminé).

**Couleur**, quand les deux fichiers portent un albédo : couleur de base glTF (en lumière linéaire,
`juge_3d.rendu.couleur_de_base`) aux points de la vérité et au point le plus proche du livrable, lue à une même
échelle physique (empreinte de 1/512 de la diagonale : plus fin, la comparaison lirait le grain de deux
textures différentes, et dépendrait de leur résolution). Écart CIEDE2000 (CIE Lab D65), médiane et 90e
centile, avant et après retrait d'un gain global de lumière par canal (`juge_3d.fidelite`). Les points de la
vérité sans surface livrée à moins de 5 % de la diagonale ne sont pas comparés (leur manque est déjà la
complétude) ; leur part est rapportée.

Le module mesure ; il ne juge pas. Une uniforme épaisseur ajoutée à une sphère est indiscernable d'un
changement d'échelle : en échelle libre (défaut), elle est rapportée comme une erreur d'échelle et les distances
sont nulles. Quand les deux fichiers partagent la même unité, `echelle_libre=False` (option `--echelle-fixee`)
recale par un déplacement seul et la même épaisseur se lit en distance.

Usage :
    python -m juge_3d.verite LIVRABLE VERITE [--points N] [--echelle-fixee]
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d import fidelite
from juge_3d import maillage as lecture
from juge_3d import rendu as rendu_3d
from juge_3d import solidite

SCHEMA = "aurora.juge-3d.verite.v1"

# Définitions de mesure (pas des seuils de qualité) : elles fixent ce que l'on mesure et à quelle échelle.
POINTS = 200_000                    # points tirés sur chaque surface pour les mesures
POINTS_MINIMAUX = 1_000             # en deçà, un 99e centile reposerait sur moins de dix points
TOLERANCES = (0.005, 0.01, 0.02, 0.05)   # tolérances du F-score, en fraction de la diagonale de la vérité
PIECES_PAR_SURFACE = 200_000        # rayon des pièces de la recherche exacte : h = √(aire / 200 000)
PIECES_MAXIMALES_PAR_VISEE = 4      # budget : 4 × 200 000 pièces, ou une par face plus 200 000 si le fichier en a plus
# Un triangle dont toutes les arêtes valent au plus ℓ tient dans la boule de rayon (2√2/3)·ℓ/√2 autour de son
# centre : deux tiers de sa plus longue médiane, elle-même au plus ℓ. Le découpage en trapèzes de côté p, coupés
# par leur plus courte diagonale (au plus √2·p), rend donc des pièces de rayon au plus (2√2/3)·p.
RAYON_SUR_PAS = 2.0 * np.sqrt(2.0) / 3.0
VOISINS = 8                        # pièces examinées par point au premier passage
VOISINS_SECOND = 64                 # puis pour les distances non prouvées
VOISINS_RECALAGE = 4                # pendant le recalage : un appariement approché d'au plus 2h suffit
PAIRES_PAR_LOT = 400_000            # paires point-triangle calculées d'un coup : borne la mémoire
POINTS_NOTATION = 2_000             # tirage qui note les candidats de départ
POINTS_RECALAGE_GROSSIER = 2_000
NUAGE_GROSSIER = 20_000             # points de surface (avec leur normale) contre lesquels se fait le recalage grossier
POINTS_RECALAGE_FIN = 20_000
ITERATIONS_GROSSIER = 30
ITERATIONS_FIN = 60
ITERATIONS_CONCURRENTS = 20         # le rival et le miroir ne servent qu'à une comparaison de critères
CONVERGENCE = 1e-10                 # variation relative de la similitude sous laquelle le recalage est fini
PALIER = 6                          # itérations sans gain de critère (au-delà de l'arrondi) qui finissent un recalage
GAIN_NEGLIGEABLE = 1e-9             # gain de critère, en fraction de la diagonale, qui n'est que de l'arrondi
FILS = 4                            # fils de calcul des recherches de voisins : une génération tourne souvent à côté
POINTS_PAR_FIL = 8_192              # en deçà, lancer des fils coûte plus que la recherche elle-même
LAMBDA_TRICP = 4.0                  # exposant de Chetverikov et al. : pénalise un recouvrement trop faible. Ils
                                    # proposent 2 pour des recouvrements partiels bruités ; mais entre deux surfaces
                                    # proches qui se croisent, les écarts se concentrent près de zéro, et à 2 le
                                    # recalage ne garde que 40 % des points (leurs lignes de croisement) et saute
                                    # d'un optimum à l'autre selon le découpage. À 4, un écart réparti partout garde
                                    # tous ses points ; une partie manquante ou ajoutée est toujours écartée.
RECOUVREMENT_MINIMAL = 0.4          # part minimale des appariements gardés dans chaque sens
ANGLE_PERTURBATION_DEG = 30.0       # pas de la recherche fine autour des rotations axiales
CANDIDATS_RECALES = 6               # candidats distincts (plus de 30° entre eux) recalés par sens de rotation
ANGLE_CONFONDU_DEG = 2.0            # deux recalages convergés à moins de 2° sont le même
ANGLE_RIVAL_DEG = 45.0              # un recalage rival tourne de plus de 45° par rapport au meilleur
MARGE_CONFONDUE = TOLERANCES[0]     # deux recalages dont les critères diffèrent de moins de la plus fine tolérance
                                    # du F-score ne se distinguent pas à l'échelle où l'on mesure
GRILLE_VOLUME = 128                 # voxels par côté de la grille d'occupation
MARGE_GRILLE_VOXELS = 2             # voxels vides de part et d'autre de la boîte commune
# Décalage de la grille, en fractions irrationnelles de voxel : aucun rayon ne passe exactement par une arête (il
# y compterait deux fois), aucun centre de voxel ne tombe sur une face alignée sur les axes.
DECALAGE_GRILLE = ((np.sqrt(2.0) - 1.0) * 0.01, (np.sqrt(3.0) - 1.0) * 0.01, (np.sqrt(5.0) - 2.0) * 0.01)
ECHELLE_COULEUR = 1.0 / 512.0       # empreinte de lecture de la couleur, en fraction de la diagonale
DIRECTIONS = {"+X": (1, 0, 0), "-X": (-1, 0, 0), "+Y": (0, 1, 0), "-Y": (0, -1, 0), "+Z": (0, 0, 1),
              "-Z": (0, 0, -1)}
MIROIR = np.diag([-1.0, 1.0, 1.0])  # gauche-droite dans la convention glTF (+Y vertical, face vers +Z)
# Tolérance de soudure de `juge_3d.maillage` (1e-6 de la diagonale) : deux positions plus proches sont un même
# point. Une surface dont l'épaisseur hors de son plan moyen n'atteint pas cette tolérance est plane ; des
# positions dont l'arrondi du calcul (précision relative du float64) l'atteint ont perdu leur forme.
RESOLUTION_RELATIVE = 1e-6
PRECISION_CALCUL = float(np.finfo(np.float64).eps)
ERREURS_DE_LECTURE = rendu_3d.ERREURS_DE_LECTURE + (NotImplementedError,)   # trimesh : format non pris en charge


def _sig(valeur: float | None, chiffres: int = 6) -> float | None:
    """Arrondi à des chiffres significatifs : une distance de 1e-9 arrondie à six décimales se lirait 0."""
    if valeur is None or not np.isfinite(valeur):
        return None
    return float("%.*g" % (chiffres, float(valeur)))


def _fils(n: int) -> int:
    return FILS if n >= POINTS_PAR_FIL else 1


def _liste(v: np.ndarray, chiffres: int = 9) -> list:
    return [[_sig(x, chiffres) for x in ligne] for ligne in v] if np.ndim(v) == 2 else [_sig(x, chiffres) for x in v]


# ------------------------------------------------------------------------------------------- géométrie exacte

def _plus_proches_sur_triangles(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Point du triangle (a, b, c) le plus proche de p, ligne par ligne (régions de Voronoï, Ericson 2005).

    Les régions sont posées de la moins prioritaire à la plus prioritaire : la dernière qui s'applique est celle
    que l'algorithme séquentiel aurait retenue la première.
    """
    ab, ac = b - a, c - a
    ap, bp, cp = p - a, p - b, p - c
    d1, d2 = np.einsum("ij,ij->i", ab, ap), np.einsum("ij,ij->i", ac, ap)
    d3, d4 = np.einsum("ij,ij->i", ab, bp), np.einsum("ij,ij->i", ac, bp)
    d5, d6 = np.einsum("ij,ij->i", ab, cp), np.einsum("ij,ij->i", ac, cp)
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2
    with np.errstate(divide="ignore", invalid="ignore"):
        somme = va + vb + vc
        v = np.where(somme > 0, vb / somme, 0.0)
        w = np.where(somme > 0, vc / somme, 0.0)
        m = (va <= 0) & (d4 - d3 >= 0) & (d5 - d6 >= 0)
        denominateur = (d4 - d3) + (d5 - d6)
        w_bc = np.where(denominateur > 0, (d4 - d3) / denominateur, 0.0)
        v, w = np.where(m, 1.0 - w_bc, v), np.where(m, w_bc, w)
        m = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
        w_ac = np.where(d2 - d6 > 0, d2 / (d2 - d6), 0.0)
        v, w = np.where(m, 0.0, v), np.where(m, w_ac, w)
        m = (d6 >= 0) & (d5 <= d6)
        v, w = np.where(m, 0.0, v), np.where(m, 1.0, w)
        m = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
        v_ab = np.where(d1 - d3 > 0, d1 / (d1 - d3), 0.0)
        v, w = np.where(m, v_ab, v), np.where(m, 0.0, w)
        m = (d3 >= 0) & (d4 <= d3)
        v, w = np.where(m, 1.0, v), np.where(m, 0.0, w)
        m = (d1 <= 0) & (d2 <= 0)
        v, w = np.where(m, 0.0, v), np.where(m, 0.0, w)
    return a + v[:, None] * ab + w[:, None] * ac


def _barycentriques(p: np.ndarray, t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Poids des sommets 0 et 1 du triangle t pour un point p posé sur lui."""
    v0, v1, v2 = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0], p - t[:, 0]
    d00, d01, d11 = (v0 * v0).sum(1), (v0 * v1).sum(1), (v1 * v1).sum(1)
    d20, d21 = (v2 * v0).sum(1), (v2 * v1).sum(1)
    determinant = np.where(d00 * d11 - d01 * d01 > 0, d00 * d11 - d01 * d01, 1.0)
    b1 = np.clip((d11 * d20 - d01 * d21) / determinant, 0.0, 1.0)
    b2 = np.clip((d00 * d21 - d01 * d20) / determinant, 0.0, 1.0 - b1)
    return 1.0 - b1 - b2, b1


def _sommet_et_rayons(triangles: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Chaque triangle réécrit (A, B, C), A opposé à sa plus courte arête BC, ordre cyclique (enroulement gardé).

    Rend aussi la plus longue des deux arêtes issues de A (longueur des rayons) et |BC| (largeur de la base).
    """
    a, b, c = triangles[:, 0], triangles[:, 1], triangles[:, 2]
    longueurs = np.stack([np.linalg.norm(c - b, axis=1), np.linalg.norm(a - c, axis=1),
                          np.linalg.norm(b - a, axis=1)], axis=1)        # arête opposée à a, b, c
    choix = np.argmin(longueurs, axis=1)
    sommet = np.choose(choix[:, None], [a, b, c])
    gauche = np.choose(choix[:, None], [b, c, a])
    droite = np.choose(choix[:, None], [c, a, b])
    rang = np.arange(len(triangles))
    base = longueurs[rang, choix]
    rayons = np.maximum(longueurs[rang, (choix + 1) % 3], longueurs[rang, (choix + 2) % 3])
    return sommet, gauche, droite, rayons, base


def _cellules(rayons: np.ndarray, base: np.ndarray, pas: float) -> tuple[np.ndarray, np.ndarray]:
    return (np.maximum(1, np.ceil(rayons / pas)).astype(np.int64),
            np.maximum(1, np.ceil(base / pas)).astype(np.int64))


def _nombre_de_pieces(rayons: np.ndarray, base: np.ndarray, pas: float) -> int:
    m, n = _cellules(rayons, base, pas)
    return int((2 * m * n - n).sum())


def _decouper(triangles: np.ndarray, pas: float) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Pièces de côté au plus `pas`, couvrant exactement chaque triangle. Rend (a, b, c, face d'origine).

    Le triangle est paramétré par P(s, t) = A + s·(B − A) + s·t·(C − B), s, t ∈ [0, 1] : les lignes de t fixé
    sont des rayons issus de A, celles de s fixé des segments parallèles à la base BC. Une grille de m rangées
    (le long des rayons) sur n colonnes (le long de la base) le découpe en trapèzes plans, la première rangée en
    triangles. Une aiguille de longueur L et de largeur w < pas donne ainsi ≈ 2L/pas pièces ; la bissection
    répétée de la plus longue arête en donnait ≈ (L/pas)², ses filles restant des aiguilles aussi effilées.
    """
    sommet, gauche, droite, rayons, base = _sommet_et_rayons(triangles)
    m, n = _cellules(rayons, base, pas)
    par_triangle = m * n
    tri = np.repeat(np.arange(len(triangles)), par_triangle)
    local = np.arange(len(tri)) - np.repeat(np.cumsum(par_triangle) - par_triangle, par_triangle)
    mt, nt = m[tri].astype(np.float64), n[tri]
    k, j = local // nt, local % nt
    a, ab, bc = sommet[tri], (gauche - sommet)[tri], (droite - gauche)[tri]

    def point(rangee: np.ndarray, colonne: np.ndarray) -> np.ndarray:
        s = rangee / mt
        return a + s[:, None] * ab + (s * colonne / nt)[:, None] * bc

    p00, p01, p10, p11 = point(k, j), point(k, j + 1), point(k + 1, j), point(k + 1, j + 1)
    # Le trapèze est coupé par sa plus courte diagonale : c'est elle qui borne le rayon des deux moitiés. La
    # première rangée n'a qu'une moitié non dégénérée (p00 = p01 = A), celle de la diagonale p00–p11.
    courte = ((((p00 - p11) ** 2).sum(1) <= ((p01 - p10) ** 2).sum(1)) | (k == 0))[:, None]
    seconde = k > 0
    # Diagonale p00–p11 : (p00, p10, p11) et (p00, p11, p01) ; diagonale p01–p10 : (p00, p10, p01) et
    # (p10, p11, p01). Les quatre gardent le sens de parcours (s puis t) du triangle d'origine.
    return (np.concatenate([p00, np.where(courte, p00, p10)[seconde]]),
            np.concatenate([p10, p11[seconde]]),
            np.concatenate([np.where(courte, p11, p01), p01[seconde]]),
            np.concatenate([tri, tri[seconde]]))


class _Surface:
    """Recherche exacte du point de surface le plus proche.

    Les triangles sont découpés en pièces (`_decouper`) qui tiennent chacune dans une boule de rayon h autour de
    leur centre. Une pièce dont le centre est à la distance D d'un point en est donc au moins à D − h : dès que
    la k-ième pièce la plus proche (par son centre) est au-delà de la meilleure distance exacte plus h, aucune
    pièce non examinée ne peut faire mieux, et la distance est prouvée.

    Le rayon visé est h₀ = √(aire / 200 000). Le nombre de pièces est borné par la taille du fichier : au plus
    quatre fois 200 000, ou une pièce par face plus 200 000. Quand h₀ en demanderait davantage (surfaces faites
    de longues faces étroites : câble, tige, ruban), le pas est agrandi jusqu'à tenir dans ce budget ; h, mesuré
    sur les pièces, est alors plus grand, et seule la part des distances PROUVÉES diminue — elles restent
    calculées sur les triangles exacts.
    """

    def __init__(self, triangles: np.ndarray, aire_totale: float):
        from scipy.spatial import cKDTree

        self.h_vise = float(np.sqrt(aire_totale / PIECES_PAR_SURFACE))
        budget = max(PIECES_MAXIMALES_PAR_VISEE * PIECES_PAR_SURFACE, len(triangles) + PIECES_PAR_SURFACE)
        _, _, _, rayons, base = _sommet_et_rayons(triangles)
        pas = self.h_vise / RAYON_SUR_PAS
        if _nombre_de_pieces(rayons, base, pas) > budget:
            # Le nombre de pièces décroît avec le pas ; au pas de la plus longue arête, chaque face est une
            # pièce, et le budget en admet toujours autant.
            bas, haut = pas, max(float(rayons.max()), pas) * (1.0 + 1e-9)
            for _ in range(60):
                milieu = float(np.sqrt(bas * haut))
                if _nombre_de_pieces(rayons, base, milieu) > budget:
                    bas = milieu
                else:
                    haut = milieu
                if haut <= bas * (1.0 + 1e-6):
                    break
            pas = haut
        self.pas = pas
        self.a, self.b, self.c, self.parent = _decouper(triangles, pas)
        centre = (self.a + self.b + self.c) / 3.0
        self.h = float(np.sqrt(np.max([((s - centre) ** 2).sum(1) for s in (self.a, self.b, self.c)],
                                      axis=0)).max())
        self.arbre = cKDTree(centre)
        self.pieces = len(self.a)

    def _examiner(self, points: np.ndarray, voisins: int) -> tuple[np.ndarray, ...]:
        k = min(voisins, self.pieces)
        distance_centre, indice = self.arbre.query(points, k=k, workers=_fils(len(points)))
        distance_centre = distance_centre.reshape(len(points), k)
        indice = indice.reshape(len(points), k)
        meilleure = np.empty(len(points))
        point = np.empty((len(points), 3))
        piece = np.empty(len(points), dtype=np.int64)
        lot = max(1, PAIRES_PAR_LOT // k)
        for debut in range(0, len(points), lot):
            fin = min(debut + lot, len(points))
            i = indice[debut:fin].reshape(-1)
            source = np.repeat(points[debut:fin], k, axis=0)
            proche = _plus_proches_sur_triangles(source, self.a[i], self.b[i], self.c[i])
            d2 = ((source - proche) ** 2).sum(1).reshape(-1, k)
            j = d2.argmin(1)
            lignes = np.arange(fin - debut)
            meilleure[debut:fin] = np.sqrt(d2[lignes, j])
            point[debut:fin] = proche.reshape(-1, k, 3)[lignes, j]
            piece[debut:fin] = indice[debut:fin][lignes, j]
        tout_vu = k >= self.pieces
        prouve = np.full(len(points), True) if tout_vu else distance_centre[:, -1] - self.h >= meilleure
        borne_basse = meilleure if tout_vu else np.minimum(meilleure, np.maximum(distance_centre[:, -1] - self.h, 0.0))
        return meilleure, point, piece, prouve, borne_basse

    def interroger(self, points: np.ndarray, prouver: bool = True,
                   voisins: int = VOISINS) -> dict[str, np.ndarray]:
        """Distance exacte, point le plus proche et face d'origine pour chaque point (repère de la surface)."""
        distance, point, piece, prouve, borne_basse = self._examiner(points, voisins)
        if prouver and not prouve.all():
            reste = np.flatnonzero(~prouve)
            d2, p2, i2, ok2, b2 = self._examiner(points[reste], VOISINS_SECOND)
            mieux = d2 < distance[reste]
            distance[reste[mieux]], point[reste[mieux]], piece[reste[mieux]] = d2[mieux], p2[mieux], i2[mieux]
            prouve[reste] = ok2
            borne_basse[reste] = np.minimum(distance[reste], b2)
        return {"distance": distance, "point": point, "face": self.parent[piece], "prouve": prouve,
                "borne_basse": borne_basse}


# ------------------------------------------------------------------------------------------------- lecture

@dataclass
class _Objet:
    modele: rendu_3d.ModeleTexture
    face_origine: np.ndarray            # indice dans modele.faces de chaque face gardée
    triangles: np.ndarray
    aires: np.ndarray
    normales: np.ndarray
    diagonale: float
    centre: np.ndarray
    surface: _Surface
    limites: list[str]
    _tirages: dict[int, tuple[np.ndarray, np.ndarray]] = field(default_factory=dict)
    _nuage: Any = None

    def tirer(self, nombre: int) -> tuple[np.ndarray, np.ndarray]:
        """`nombre` points de même aire chacun : tirage systématique le long de l'aire cumulée des faces.

        Le k-ième point tombe dans la face qui contient l'abscisse (k + ½)/n de l'aire cumulée ; dans sa face,
        les points suivent la suite à faible discordance de `juge_3d.solidite`. Aucun hasard : deux appels
        rendent les mêmes points, et un même maillage transformé rend les mêmes points transformés.
        """
        if nombre not in self._tirages:
            cumul = np.cumsum(self.aires)
            abscisse = (np.arange(nombre) + 0.5) / nombre * cumul[-1]
            face = np.minimum(np.searchsorted(cumul, abscisse, side="right"), len(cumul) - 1)
            self._tirages[nombre] = solidite._points_sur_faces(self.triangles,
                                                                np.bincount(face, minlength=len(cumul)))
        return self._tirages[nombre]

    def apparier(self, points: np.ndarray, exacte: bool) -> dict[str, np.ndarray]:
        """Point apparié sur cette surface, sa normale et la distance, pour le recalage.

        `exacte` : point le plus proche de la surface elle-même. Sinon, point le plus proche d'un nuage dense
        tiré sur la surface : le coût ne dépend plus du nombre de faces ni de l'éloignement d'un départ encore
        mal recalé, et la distance au plan tangent qu'on minimise efface au premier ordre l'écart dû au tirage.
        """
        if exacte:
            q = self.surface.interroger(points, prouver=False, voisins=VOISINS_RECALAGE)
            return {"distance": q["distance"], "point": q["point"], "normale": self.normales[q["face"]]}
        if self._nuage is None:
            from scipy.spatial import cKDTree

            face, p = self.tirer(NUAGE_GROSSIER)
            self._nuage = (p, self.normales[face], cKDTree(p))
        p, n, arbre = self._nuage
        distance, i = arbre.query(points, workers=_fils(len(points)))
        return {"distance": distance, "point": p[i], "normale": n[i]}


def _hierarchie_lisible(chemin: Path) -> str | None:
    """Motif d'un GLB dont la hiérarchie de nœuds n'est pas une forêt d'arbres, None sinon.

    glTF 2.0 exige des arbres disjoints : aucun cycle, au plus un parent par nœud. La lecture partagée
    (`monde.glb_lecture.matrices_monde`) descend les enfants sans mémoire des nœuds vus : un cycle la fait
    tourner sans fin, un nœud à plusieurs parents la fait repasser par chaque chemin (une chaîne de losanges
    double le travail à chaque étage). Seul l'en-tête JSON est lu ici ; le reste du fichier est laissé à la
    lecture, qui donnera son propre motif s'il est mal formé.
    """
    import struct

    try:
        with open(chemin, "rb") as fichier:
            tete = fichier.read(20)
            if len(tete) < 20 or tete[:4] != b"glTF":
                return None
            gltf = json.loads(fichier.read(struct.unpack("<I", tete[12:16])[0]))
        noeuds = gltf.get("nodes", []) if isinstance(gltf, dict) else []
        parents = np.zeros(len(noeuds), dtype=np.int64)
        enfants: list[list[int]] = []
        for noeud in noeuds:
            liste = [int(i) for i in (noeud.get("children", []) if isinstance(noeud, dict) else [])]
            if any(i < 0 or i >= len(noeuds) for i in liste):
                return "hiérarchie de nœuds : enfant hors des %d nœuds" % len(noeuds)
            enfants.append(liste)
            np.add.at(parents, np.asarray(liste, dtype=np.int64), 1)
    except (OSError, ValueError, TypeError, AttributeError) as erreur:
        return "en-tête JSON illisible : %s: %s" % (type(erreur).__name__, str(erreur)[:200])
    if (parents > 1).any():
        return "hiérarchie de nœuds : %d nœuds à plusieurs parents (glTF 2.0 exige des arbres)" % int(
            (parents > 1).sum())
    # Chaque nœud a au plus un parent : ceux qu'aucune racine n'atteint sont pris dans un cycle.
    atteint = parents == 0
    front = list(np.flatnonzero(atteint))
    while front:
        suivant = [e for i in front for e in enfants[i] if not atteint[e]]
        atteint[suivant] = True
        front = suivant
    if not atteint.all():
        return "hiérarchie de nœuds cyclique : %d nœuds sont leurs propres ancêtres" % int((~atteint).sum())
    return None


def _lire(source: str | Path | rendu_3d.ModeleTexture) -> tuple[_Objet | None, str | None]:
    if isinstance(source, rendu_3d.ModeleTexture):
        modele = source
    else:
        chemin = Path(source)
        if chemin.suffix.lower() == ".glb" and chemin.is_file():
            motif = _hierarchie_lisible(chemin)
            if motif:
                return None, "fichier illisible : %s" % motif
        try:
            modele = rendu_3d.charger(source)
        except ERREURS_DE_LECTURE as erreur:
            return None, "fichier illisible : %s: %s" % (type(erreur).__name__, str(erreur)[:200])
    if len(modele.faces) == 0:
        return None, "aucun triangle dans le fichier"
    triangles = modele.sommets[modele.faces]
    with np.errstate(over="ignore", invalid="ignore"):
        produit = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        aires = 0.5 * np.linalg.norm(produit, axis=1)
    garde = np.isfinite(triangles).all(axis=(1, 2)) & np.isfinite(aires) & (aires > 0)
    if not garde.any():
        return None, "aucun triangle d'aire non nulle et de positions finies"
    limites = list(modele.limites)
    if not garde.all():
        limites.append("%d faces d'aire nulle ou de positions non finies écartées (elles n'ont pas de surface)"
                       % int((~garde).sum()))
    triangles, aires, produit = triangles[garde], aires[garde], produit[garde]
    bas, haut = triangles.reshape(-1, 3).min(axis=0), triangles.reshape(-1, 3).max(axis=0)
    diagonale = float(np.linalg.norm(haut - bas))
    if not np.isfinite(diagonale) or diagonale <= 0:
        return None, "étendue nulle ou non finie"
    eloignement = float(np.abs(triangles).max())
    if eloignement * PRECISION_CALCUL > RESOLUTION_RELATIVE * diagonale:
        return None, ("positions trop éloignées de l'origine pour leur étendue (%.3g contre une diagonale de "
                      "%.3g) : leur arrondi dépasse %g de la diagonale, la forme est perdue"
                      % (eloignement, diagonale, RESOLUTION_RELATIVE))
    sommets = triangles.reshape(-1, 3)
    relatifs = sommets - sommets.mean(axis=0)
    _, vecteurs = np.linalg.eigh(relatifs.T @ relatifs)
    epaisseur = float(np.ptp(relatifs @ vecteurs[:, 0]))
    if epaisseur <= RESOLUTION_RELATIVE * diagonale:
        # Une surface plane est sa propre image par la symétrie de son plan : son miroir ne se distingue pas
        # d'une rotation, son endroit de son envers, et elle n'enclôt rien. Le recalage en similitude 3D n'y est
        # pas déterminé.
        return None, ("surface plane (épaisseur hors de son plan %.3g de la diagonale) : orientation 3D, "
                      "miroir et volume indéterminés" % (epaisseur / diagonale))
    return _Objet(modele, np.flatnonzero(garde), triangles, aires, produit / (2.0 * aires[:, None]), diagonale,
                  0.5 * (bas + haut), _Surface(triangles, float(aires.sum())), limites), None


def _volumes_signes(triangles: np.ndarray) -> np.ndarray:
    """Volume signé du tétraèdre (origine, face) de chaque face : leur somme sur une surface fermée orientée
    est le volume enclos (formule de la divergence)."""
    return np.einsum("ij,ij->i", triangles[:, 0], np.cross(triangles[:, 1], triangles[:, 2])) / 6.0


def _orienter(faces: np.ndarray, sommets: np.ndarray) -> tuple[np.ndarray | None, np.ndarray | None]:
    """Orientation cohérente d'une surface fermée dont certaines faces sont retournées.

    Deux faces qui partagent une arête sont d'orientations cohérentes quand elles la parcourent en sens
    contraires. Le retournement de chaque face se propage le long d'un arbre couvrant de chaque composante
    connexe (parcours en largeur depuis une racine virtuelle reliée à une face par composante) ; la parité du
    chemin jusqu'à la racine se calcule par sauts de pointeurs (log₂ de la profondeur passes vectorisées). Une
    arête dont les deux faces restent incohérentes trahit une surface non orientable : rend (None, None).

    Une fois cohérente, chaque composante est tournée de sorte que son volume signé soit positif (normales vers
    l'extérieur). L'orientation lue étant fausse, une cavité intérieure ne se distingue plus d'une seconde pièce :
    elle est comptée comme de la matière. Rend (faces orientées, faces retournées par rapport à la lecture).
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import breadth_first_order, connected_components

    nf = len(faces)
    dirigees = faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    proprietaire = np.repeat(np.arange(nf), 3)
    tri = np.sort(dirigees, axis=1)
    cle = tri[:, 0] * (len(sommets) + 1) + tri[:, 1]
    paires = np.argsort(cle, kind="stable").reshape(-1, 2)    # surface fermée : chaque arête a deux faces
    f1, f2 = proprietaire[paires[:, 0]], proprietaire[paires[:, 1]]
    discordance = dirigees[paires[:, 0], 0] == dirigees[paires[:, 1], 0]   # même sens : l'une est retournée
    graphe = coo_matrix((np.ones(len(f1)), (f1, f2)), shape=(nf, nf)).tocsr()
    nombre, composante = connected_components(graphe, directed=False)
    premieres = np.unique(composante, return_index=True)[1]
    racine = nf
    lignes = np.concatenate([f1, np.full(nombre, racine)])
    colonnes = np.concatenate([f2, premieres])
    arbre = coo_matrix((np.ones(len(lignes)), (lignes, colonnes)), shape=(nf + 1, nf + 1)).tocsr()
    _, parent = breadth_first_order(arbre, racine, directed=False, return_predecessors=True)
    parent = parent.astype(np.int64)
    parent[racine] = racine
    # Parité de l'arête (face, parent) : celle de la paire qui les relie, lue dans une table triée.
    cle_paire = np.minimum(f1, f2) * (nf + 1) + np.maximum(f1, f2)
    ordre = np.argsort(cle_paire, kind="stable")
    cle_triee, parite_triee = cle_paire[ordre], discordance[ordre]
    v = np.arange(nf)
    p = parent[:nf]
    cherchee = np.minimum(v, p) * (nf + 1) + np.maximum(v, p)
    rang = np.minimum(np.searchsorted(cle_triee, cherchee), len(cle_triee) - 1)
    parite = np.zeros(nf + 1, dtype=bool)
    parite[:nf] = np.where(p == racine, False, parite_triee[rang])
    ancetre = parent.copy()
    while (ancetre != racine).any():
        parite, ancetre = parite ^ parite[ancetre], ancetre[ancetre]
    retournee = parite[:nf]
    if ((retournee[f1] ^ retournee[f2]) != discordance).any():
        return None, None
    orientees = np.where(retournee[:, None], faces[:, ::-1], faces)
    volume = np.bincount(composante, weights=_volumes_signes(sommets[orientees]), minlength=nombre)
    exterieur = volume[composante] < 0
    orientees = np.where(exterieur[:, None], orientees[:, ::-1], orientees)
    return orientees, retournee ^ exterieur


def _fermeture(objet: _Objet) -> dict[str, Any]:
    """Surface fermée (chaque arête soudée bordée par exactement deux faces) et orientée de façon cohérente.

    Une surface fermée dont des faces sont retournées (fréquent dans une reconstruction) est réorientée par
    `_orienter` : son volume et sa grille d'occupation sont alors ceux de la surface réorientée, et la part de
    l'aire retournée est rapportée. Rend aussi les triangles soudés (orientés) qui servent aux volumes.
    """
    m = objet.modele
    soude = lecture.souder(lecture.Maillage(m.sommets, m.faces[objet.face_origine], m.piece[objet.face_origine]))
    if len(soude.faces) == 0:
        return {"fermee": False, "orientee": False, "aretes_libres": None, "volume": None, "triangles": None}
    n = len(soude.sommets) + 1
    dirigees = soude.faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    non_dirigees = np.sort(dirigees, axis=1)
    _, compte = np.unique(non_dirigees[:, 0] * n + non_dirigees[:, 1], return_counts=True)
    _, compte_dirige = np.unique(dirigees[:, 0] * n + dirigees[:, 1], return_counts=True)
    fermee = bool((compte == 2).all())
    orientee = fermee and bool((compte_dirige == 1).all())
    sortie: dict[str, Any] = {"fermee": fermee, "orientee": orientee, "aretes_libres": int((compte == 1).sum()),
                              "aretes_multiples": int((compte > 2).sum()), "volume": None, "triangles": None}
    if not fermee:
        return sortie
    faces = soude.faces
    if not orientee:
        faces, retournees = _orienter(soude.faces, soude.sommets)
        sortie["orientable"] = faces is not None
        if faces is None:
            return sortie
        aires = np.linalg.norm(np.cross(soude.triangles[:, 1] - soude.triangles[:, 0],
                                        soude.triangles[:, 2] - soude.triangles[:, 0]), axis=1)
        sortie["orientation_retablie"] = True
        sortie["part_aire_retournee"] = _sig(float(aires[retournees].sum() / aires.sum()))
    triangles = soude.sommets[faces]
    sortie["triangles"] = triangles
    sortie["volume"] = abs(float(_volumes_signes(triangles).sum()))
    return sortie


# ------------------------------------------------------------------------------------------------- recalage

@dataclass
class _Recalage:
    """x ↦ s·R·M·x + t, M = identité ou miroir gauche-droite du livrable, R rotation propre."""

    s: float
    r: np.ndarray
    t: np.ndarray
    m: np.ndarray
    critere: float = np.inf
    iterations: int = 0
    complet: float = np.inf             # distance symétrique NON tronquée : départage les critères ex æquo

    @property
    def lineaire(self) -> np.ndarray:
        return self.r @ self.m

    def appliquer(self, x: np.ndarray) -> np.ndarray:
        return self.s * (x @ self.lineaire.T) + self.t

    def inverser(self, y: np.ndarray) -> np.ndarray:
        return ((y - self.t) / self.s) @ self.lineaire

    def fini(self) -> bool:
        return bool(np.isfinite(self.s) and self.s > 0 and np.isfinite(self.r).all() and np.isfinite(self.t).all())

    def copie(self) -> "_Recalage":
        return _Recalage(self.s, self.r.copy(), self.t.copy(), self.m, self.critere, self.iterations, self.complet)


def _angle(r: np.ndarray) -> float:
    return float(np.degrees(np.arccos(np.clip(0.5 * (np.trace(r) - 1.0), -1.0, 1.0))))


def _rotations_axiales() -> list[np.ndarray]:
    import itertools

    sortie = []
    for ordre in itertools.permutations(range(3)):
        for signes in itertools.product((1.0, -1.0), repeat=3):
            r = np.zeros((3, 3))
            r[range(3), ordre] = signes
            if np.linalg.det(r) > 0:
                sortie.append(r)
    return sortie


def _perturbations() -> list[np.ndarray]:
    from scipy.spatial.transform import Rotation

    angle = np.radians(ANGLE_PERTURBATION_DEG)
    return [np.eye(3)] + [Rotation.from_rotvec(signe * angle * d).as_matrix()
                          for d in solidite.directions()[:13] for signe in (1.0, -1.0)]


def _part_gardee(distance: np.ndarray, arrondi: float = 0.0) -> tuple[np.ndarray, float, float, bool]:
    """Appariements gardés (TrICP) : (indices, ψ minimal = e(ξ)/ξ^(1+λ), ξ, ξ au plancher).

    À ψ égal, la plus grande part l'emporte : des appariements exacts (ψ nul) sont tous gardés, au lieu des
    seuls 40 % du plancher. ξ au plancher dit que le critère n'a pu écarter tout ce qui ne s'apparie pas : plus
    de 60 % de la surface manque ou a été inventé, et le recalage n'est plus contraint par une majorité.
    `arrondi` : distance sous laquelle deux appariements sont également exacts. Sans elle, entre deux surfaces
    confondues, les écarts d'arrondi (1e-17) s'étalent sur des ordres de grandeur et la troncature trierait du
    bruit : elle garderait 40 % des points au hasard des arrondis.
    """
    n = len(distance)
    if arrondi > 0:
        distance = np.maximum(distance, arrondi)
    ordre = np.argsort(distance, kind="stable")
    cumul = np.cumsum(distance[ordre] ** 2)
    k = np.arange(max(1, int(np.ceil(RECOUVREMENT_MINIMAL * n))), n + 1)
    psi = cumul[k - 1] / k / (k / n) ** (1.0 + LAMBDA_TRICP)
    j = len(psi) - 1 - int(np.argmin(psi[::-1]))
    return ordre[:k[j]], float(psi[j]), float(k[j] / n), bool(j == 0 and len(psi) > 1)


def _critere(distance_livre: np.ndarray, distance_vraie: np.ndarray) -> float:
    return 0.5 * (np.sqrt(_part_gardee(distance_livre)[1]) + np.sqrt(_part_gardee(distance_vraie)[1]))


def _complet(distance_livre: np.ndarray, distance_vraie: np.ndarray) -> float:
    return 0.5 * (float(distance_livre.mean()) + float(distance_vraie.mean()))


def _ordonner(recalages: list[_Recalage], diagonale: float) -> list[_Recalage]:
    """Recalages par critère croissant ; ceux qui ne s'en distinguent pas du meilleur (écart sous la plus fine
    tolérance du F-score) sont départagés par la distance non tronquée.

    Le critère tronqué écarte jusqu'à 60 % des appariements : il ne voit pas un détail localisé (une
    excroissance, une anse) qui seul distingue deux recalages d'un objet presque symétrique. La distance non
    tronquée le voit ; elle ne sert qu'entre ex æquo, là où le critère tronqué ne tranche pas, pour ne pas
    rendre le recalage sensible aux parties manquantes.
    """
    tries = sorted(recalages, key=lambda c: c.critere)
    if not tries:
        return tries
    seuil = tries[0].critere + MARGE_CONFONDUE * diagonale
    ex_aequo = [c for c in tries if c.critere <= seuil]
    return sorted(ex_aequo, key=lambda c: c.complet) + tries[len(ex_aequo):]


def _pas_point_plan(mobile: np.ndarray, cible: np.ndarray, normale: np.ndarray,
                    echelle_libre: bool) -> tuple[float, np.ndarray, np.ndarray, np.ndarray]:
    """Petite similitude qui rapproche chaque point mobile du PLAN tangent de sa cible (moindres carrés).

    Au point de contact, glisser le long de la surface ne coûte rien : la distance au plan tangent est
    l'écart réel au premier ordre. Un recalage point à point, lui, retient chaque point près d'un point tiré
    et ne glisse qu'à pas comptés sur une surface arrondie. Rend (ln de l'échelle, rotation, centre, translation)
    de x ↦ c + e^δ·Rω·(x − c) + τ.
    """
    from scipy.spatial.transform import Rotation

    centre = mobile.mean(axis=0)
    q = mobile - centre
    colonnes = [np.cross(q, normale)] + ([np.einsum("ij,ij->i", normale, q)[:, None]] if echelle_libre else [])
    a = np.concatenate(colonnes + [normale], axis=1)
    b = -np.einsum("ij,ij->i", normale, mobile - cible)
    solution = np.linalg.lstsq(a, b, rcond=None)[0]
    delta = float(solution[3]) if echelle_libre else 0.0
    return delta, Rotation.from_rotvec(solution[:3]).as_matrix(), centre, solution[-3:]


def _recaler(livre: _Objet, vrai: _Objet, depart: _Recalage, points: int, iterations: int,
             echelle_libre: bool, exacte: bool = True) -> _Recalage:
    """Recalage itératif tronqué, dans les deux sens, par plus proches points de surface et plans tangents."""
    _, p_livre = livre.tirer(points)
    face_vraie, p_vrai = vrai.tirer(points)
    courant = _Recalage(depart.s, depart.r.copy(), depart.t.copy(), depart.m)
    meilleur, sans_gain, converge = None, 0, False
    for rang in range(iterations + 1):
        aller = vrai.apparier(courant.appliquer(p_livre), exacte)
        retour = livre.apparier(courant.inverser(p_vrai), exacte)
        d_aller, d_retour = aller["distance"], retour["distance"] * courant.s
        courant.critere, courant.iterations = _critere(d_aller, d_retour), rang
        courant.complet = _complet(d_aller, d_retour)
        # La part gardée change d'une itération à l'autre : le critère peut osciller au lieu de décroître. On
        # garde le meilleur état vu, et un palier sans gain met fin au recalage.
        if meilleur is None or courant.critere < meilleur.critere - GAIN_NEGLIGEABLE * vrai.diagonale:
            sans_gain = 0
        else:
            sans_gain += 1
        if meilleur is None or courant.critere < meilleur.critere:
            meilleur = courant.copie()
        if rang == iterations or sans_gain >= PALIER or converge:
            return meilleur
        garde_aller = _part_gardee(d_aller)[0]
        garde_retour = _part_gardee(d_retour)[0]
        # Les deux sens s'expriment dans le repère de la vérité, contre ses plans tangents.
        mobile = np.concatenate([courant.appliquer(p_livre[garde_aller]),
                                 courant.appliquer(retour["point"][garde_retour])])
        cible = np.concatenate([aller["point"][garde_aller], p_vrai[garde_retour]])
        normale = np.concatenate([aller["normale"][garde_aller], vrai.normales[face_vraie[garde_retour]]])
        delta, rotation, centre, translation = _pas_point_plan(mobile, cible, normale, echelle_libre)
        facteur = float(np.exp(delta))
        suivant = _Recalage(courant.s * facteur, rotation @ courant.r,
                            centre + facteur * (rotation @ (courant.t - centre)) + translation, courant.m)
        if not suivant.fini():
            # Un pas mal conditionné (appariements tous confondus) ne rend pas de similitude : le meilleur
            # état vu reste la réponse, et une recherche de voisins sur des positions non finies échouerait.
            return meilleur
        courant.s, courant.r, courant.t = suivant.s, suivant.r, suivant.t
        variation = max(abs(delta), float(np.abs(rotation - np.eye(3)).max()),
                        float(np.abs(translation).max()) / vrai.diagonale)
        converge = variation < CONVERGENCE
    return meilleur


def _evaluer(livre: _Objet, vrai: _Objet, recalage: _Recalage, points: int) -> _Recalage:
    """Critère exact (plus proches points de surface) d'un recalage, sans le modifier."""
    _, p_livre = livre.tirer(points)
    _, p_vrai = vrai.tirer(points)
    aller = vrai.apparier(recalage.appliquer(p_livre), exacte=True)
    retour = livre.apparier(recalage.inverser(p_vrai), exacte=True)
    recalage.critere = _critere(aller["distance"], retour["distance"] * recalage.s)
    recalage.complet = _complet(aller["distance"], retour["distance"] * recalage.s)
    return recalage


def _concurrent(livre: _Objet, vrai: _Objet, depart: _Recalage, echelle_libre: bool) -> _Recalage:
    """Rival ou miroir : affiné contre le nuage, puis noté exactement. Il ne sert qu'à comparer des critères."""
    affine = _recaler(livre, vrai, depart, POINTS_RECALAGE_FIN, ITERATIONS_CONCURRENTS, echelle_libre, exacte=False)
    return _evaluer(livre, vrai, affine, POINTS_RECALAGE_FIN)


def _candidats(livre: _Objet, vrai: _Objet, miroir: np.ndarray, echelle_libre: bool) -> list[_Recalage]:
    """Départs notés par la distance symétrique robuste entre petits tirages, sans recalage."""
    from scipy.spatial import cKDTree

    _, p_livre = livre.tirer(POINTS_NOTATION)
    _, p_vrai = vrai.tirer(POINTS_NOTATION)
    arbre_livre, arbre_vrai = cKDTree(p_livre), cKDTree(p_vrai)
    etendue_vraie = np.ptp(p_vrai, axis=0)
    centre_vrai = 0.5 * (p_vrai.max(axis=0) + p_vrai.min(axis=0))
    sortie = []
    for axiale in _rotations_axiales():
        for fine in _perturbations():
            r = fine @ axiale
            tourne = p_livre @ (r @ miroir).T
            etendue = np.ptp(tourne, axis=0)
            s = 1.0
            if echelle_libre:
                with np.errstate(divide="ignore", invalid="ignore"):
                    rapports = etendue_vraie / etendue
                rapports = rapports[np.isfinite(rapports) & (rapports > 0)]
                s = float(np.median(rapports)) if len(rapports) else vrai.diagonale / livre.diagonale
            t = centre_vrai - s * 0.5 * (tourne.max(axis=0) + tourne.min(axis=0))
            depart = _Recalage(s, r, t, miroir)
            if not depart.fini():
                continue
            d_aller, _ = arbre_vrai.query(depart.appliquer(p_livre))
            d_retour, _ = arbre_livre.query(depart.inverser(p_vrai))
            depart.critere = _critere(d_aller, d_retour * s)
            depart.complet = _complet(d_aller, d_retour * s)
            sortie.append(depart)
    return _ordonner(sortie, vrai.diagonale)


def _distincts(recalages: list[_Recalage], angle: float, nombre: int) -> list[_Recalage]:
    gardes: list[_Recalage] = []
    for c in recalages:
        if all(_angle(c.r.T @ g.r) > angle for g in gardes):
            gardes.append(c)
            if len(gardes) == nombre:
                break
    return gardes


def _aligner(livre: _Objet, vrai: _Objet, echelle_libre: bool) -> dict[str, Any]:
    """Meilleur recalage direct, son rival (plus de 45° de rotation) et meilleur recalage en miroir."""
    resultats = {}
    evalues = 0
    confondu = MARGE_CONFONDUE * vrai.diagonale
    for nom, miroir in (("direct", np.eye(3)), ("miroir", MIROIR)):
        departs = _candidats(livre, vrai, miroir, echelle_libre)
        evalues += len(departs)
        recales = [r for r in (_recaler(livre, vrai, d, POINTS_RECALAGE_GROSSIER, ITERATIONS_GROSSIER,
                                        echelle_libre, exacte=False)
                               for d in _distincts(departs, ANGLE_PERTURBATION_DEG, CANDIDATS_RECALES))
                   if r is not None and r.fini()]
        if not recales:
            return {"motif": "aucun départ de recalage %s n'a de similitude finie" % nom}
        recales = _distincts(_ordonner(recales, vrai.diagonale), ANGLE_CONFONDU_DEG, len(recales))
        if nom == "direct":
            meilleur = _recaler(livre, vrai, recales[0], POINTS_RECALAGE_FIN, ITERATIONS_FIN, echelle_libre)
        else:
            meilleur = _concurrent(livre, vrai, recales[0], echelle_libre)
        rival = None
        eloignes = [c for c in recales[1:] if _angle(c.r.T @ meilleur.r) > ANGLE_RIVAL_DEG]
        if nom == "direct" and eloignes:
            rival = _concurrent(livre, vrai, eloignes[0], echelle_libre)
            if abs(rival.critere - meilleur.critere) <= confondu:
                # Ex æquo au critère tronqué : le rival est affiné jusqu'au bout lui aussi, et la distance non
                # tronquée, qui voit les détails localisés, les départage.
                rival = _recaler(livre, vrai, rival, POINTS_RECALAGE_FIN, ITERATIONS_FIN, echelle_libre)
                if rival.complet < meilleur.complet:
                    meilleur, rival = rival, meilleur
            elif rival.critere < meilleur.critere:
                # Le rival affiné l'emporte : c'est lui qu'on affine jusqu'au bout.
                meilleur, rival = _recaler(livre, vrai, rival, POINTS_RECALAGE_FIN, ITERATIONS_FIN,
                                           echelle_libre), meilleur
        resultats[nom] = (meilleur, rival)
    direct, miroir = resultats["direct"][0], resultats["miroir"][0]
    if not direct.fini():
        return {"motif": "le recalage n'a pas convergé vers une similitude finie"}
    if miroir.critere < direct.critere - MARGE_CONFONDUE * vrai.diagonale:
        # Le miroir l'emporte : ses mesures seront rapportées, il est affiné jusqu'au bout comme le direct.
        miroir = _recaler(livre, vrai, miroir, POINTS_RECALAGE_FIN, ITERATIONS_FIN, echelle_libre)
    return {"direct": direct, "rival": resultats["direct"][1], "miroir": miroir, "candidats_evalues": evalues}


def _decrire(recalage: _Recalage, vrai: _Objet) -> dict[str, Any]:
    from scipy.spatial.transform import Rotation

    vecteur = Rotation.from_matrix(recalage.r).as_rotvec()
    angle = float(np.linalg.norm(vecteur))
    return {"rotation": _liste(recalage.r), "angle_deg": _sig(_angle(recalage.r)),
            "axe": _liste(vecteur / angle) if angle > 0 else None,
            "echelle": _sig(recalage.s, 9), "taille_livree_sur_verite": _sig(1.0 / recalage.s, 9),
            "translation": _liste(recalage.t), "translation_relative": _liste(recalage.t / vrai.diagonale),
            "critere": _sig(recalage.critere / vrai.diagonale), "iterations": recalage.iterations}


# -------------------------------------------------------------------------------------------------- mesures

def _centile(valeurs: np.ndarray, poids: np.ndarray, q: float) -> float:
    ordre = np.argsort(valeurs, kind="stable")
    cumul = np.cumsum(poids[ordre])
    if cumul[-1] <= 0:
        return float("nan")
    return float(valeurs[ordre][min(int(np.searchsorted(cumul, q * cumul[-1])), len(valeurs) - 1)])


def _statistiques(d: np.ndarray) -> dict[str, float | None]:
    return {"moyenne": _sig(d.mean()), "mediane": _sig(np.median(d)), "centile_90": _sig(np.percentile(d, 90)),
            "centile_99": _sig(np.percentile(d, 99)), "maximum": _sig(d.max())}


def _f_scores(aller: np.ndarray, retour: np.ndarray, bas_aller: np.ndarray,
              bas_retour: np.ndarray) -> dict[str, dict[str, float | None]]:
    """F-score par tolérance. `bas_*` : bornes inférieures des distances ; un point dont la distance retenue
    dépasse τ mais dont la borne inférieure ne la dépasse pas est indécis à cette tolérance."""
    sortie = {}
    for tau in TOLERANCES:
        p, r = float((aller <= tau).mean()), float((retour <= tau).mean())
        indecis = np.concatenate([(bas_aller <= tau) & (aller > tau), (bas_retour <= tau) & (retour > tau)])
        sortie["%g" % tau] = {"f": _sig(2 * p * r / (p + r) if p + r > 0 else 0.0), "precision": _sig(p),
                              "rappel": _sig(r), "indecis": _sig(float(indecis.mean()))}
    return sortie


def _preuve(*interrogations: dict[str, np.ndarray], diagonale: float, echelles: tuple[float, ...]) -> dict:
    prouve = np.concatenate([q["prouve"] for q in interrogations])
    ecart = np.concatenate([(q["distance"] - q["borne_basse"]) * e for q, e in zip(interrogations, echelles)])
    return {"part_prouvee": _sig(prouve.mean()), "ecart_maximal_non_prouve": _sig(ecart.max() / diagonale)}


def _normales(normale: np.ndarray, normale_appariee: np.ndarray) -> dict[str, float | None]:
    cosinus = np.einsum("ij,ij->i", normale, normale_appariee)
    return {"cos_moyen": _sig(cosinus.mean()), "cos_abs_moyen": _sig(np.abs(cosinus).mean())}


def _par_direction(rel_aller: np.ndarray, n_aller: np.ndarray, rel_retour: np.ndarray,
                   n_retour: np.ndarray) -> dict[str, Any]:
    sortie = {}
    for nom, axe in DIRECTIONS.items():
        e = np.asarray(axe, dtype=np.float64)
        w_aller, w_retour = np.maximum(n_aller @ e, 0.0), np.maximum(n_retour @ e, 0.0)
        bloc: dict[str, Any] = {"part_aire_livree": _sig(w_aller.sum() / max(np.abs(n_aller).sum(), 1e-300)),
                                "part_aire_vraie": _sig(w_retour.sum() / max(np.abs(n_retour).sum(), 1e-300))}
        for cle, d, w in (("justesse", rel_aller, w_aller), ("completude", rel_retour, w_retour)):
            if w.sum() <= 0:
                bloc[cle] = None
                continue
            bloc[cle] = {"moyenne": _sig(float((d * w).sum() / w.sum())), "mediane": _sig(_centile(d, w, 0.5)),
                         "centile_90": _sig(_centile(d, w, 0.9)),
                         "dans_la_tolerance": {"%g" % tau: _sig(float(w[d <= tau].sum() / w.sum()))
                                               for tau in TOLERANCES}}
        sortie[nom] = bloc
    return sortie


def _mesures(livre: _Objet, vrai: _Objet, recalage: _Recalage, points: int,
             complet: bool = True) -> tuple[dict[str, Any], dict[str, Any]]:
    """Distances, F-score, normales et directions sous un recalage. Rend (rapport, appariements)."""
    face_livre, p_livre = livre.tirer(points)
    face_vraie, p_vrai = vrai.tirer(points)
    aller = vrai.surface.interroger(recalage.appliquer(p_livre))
    retour = livre.surface.interroger(recalage.inverser(p_vrai))
    rel_aller = aller["distance"] / vrai.diagonale
    rel_retour = retour["distance"] * recalage.s / vrai.diagonale
    rapport: dict[str, Any] = {
        "justesse": _statistiques(rel_aller), "completude": _statistiques(rel_retour),
        "chamfer": _sig(0.5 * (rel_aller.mean() + rel_retour.mean())),
        "f_score": _f_scores(rel_aller, rel_retour, aller["borne_basse"] / vrai.diagonale,
                             retour["borne_basse"] * recalage.s / vrai.diagonale),
        "preuve": _preuve(aller, retour, diagonale=vrai.diagonale, echelles=(1.0, recalage.s))}
    if complet:
        # Normales du livrable portées dans le repère de la vérité : M·n garde l'extérieur d'une surface en miroir.
        n_livre = livre.normales[face_livre] @ recalage.lineaire.T
        n_livre_appariee = livre.normales[retour["face"]] @ recalage.lineaire.T
        rapport["normales"] = {"justesse": _normales(n_livre, vrai.normales[aller["face"]]),
                               "completude": _normales(vrai.normales[face_vraie], n_livre_appariee)}
        rapport["directions"] = _par_direction(rel_aller, n_livre, rel_retour, vrai.normales[face_vraie])
    return rapport, {"face_vraie": face_vraie, "p_vrai": p_vrai, "retour": retour, "rel_retour": rel_retour,
                     "rel_aller": rel_aller}


# -------------------------------------------------------------------------------------------------- volumes

def _traversees(triangles: np.ndarray, decale: np.ndarray, rayon: float,
                resolution: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Traversées exactes des rayons parallèles à +Z par les faces. Rend (pixel, profondeur, signe).

    Chaque face, si petite soit-elle, est tramée exactement : un centre de rayon est dedans quand les trois
    fonctions d'arête (produits vectoriels, sans division) ont le signe de son aire projetée. Une face plus
    petite qu'un pixel en contient zéro ou un centre ; poser les faces minuscules par leur centre, avec une
    aire fractionnaire, rendait le recouvrement dépendant du découpage (1 % d'écart pour une même surface
    subdivisée). Le décalage irrationnel de la grille garde les centres hors des arêtes partagées, qui sans cela
    compteraient deux fois ou pas du tout.
    """
    echelle = 0.5 * (resolution - 1) / rayon
    x = (triangles[..., 0] - decale[0]) * echelle + 0.5 * (resolution - 1)
    y = (triangles[..., 1] - decale[1]) * echelle + 0.5 * (resolution - 1)
    z = triangles[..., 2] - decale[2]
    aire2 = (y[:, 1] - y[:, 2]) * (x[:, 0] - x[:, 2]) + (x[:, 2] - x[:, 1]) * (y[:, 0] - y[:, 2])
    x0 = np.clip(np.ceil(x.min(axis=1)), 0, resolution - 1).astype(np.int64)
    x1 = np.clip(np.floor(x.max(axis=1)), 0, resolution - 1).astype(np.int64)
    y0 = np.clip(np.ceil(y.min(axis=1)), 0, resolution - 1).astype(np.int64)
    y1 = np.clip(np.floor(y.max(axis=1)), 0, resolution - 1).astype(np.int64)
    largeur = np.maximum(x1 - x0 + 1, 0)
    candidats = largeur * np.maximum(y1 - y0 + 1, 0)
    # Une face vue de profil (aire projetée nulle) n'est traversée par aucun rayon.
    f = np.flatnonzero((candidats > 0) & (aire2 != 0))
    pixels, profondeurs, signes = [], [], []
    if len(f):
        x0, y0, largeur, candidats = x0[f], y0[f], largeur[f], candidats[f]
        bornes = np.searchsorted(np.cumsum(candidats), np.arange(0, candidats.sum() + solidite.CANDIDATS_PAR_LOT,
                                                                 solidite.CANDIDATS_PAR_LOT))
        bornes = np.unique(np.concatenate([[0], bornes, [len(f)]]))
        for debut, fin in zip(bornes[:-1], bornes[1:]):
            if fin <= debut:
                continue
            n = candidats[debut:fin]
            local = np.repeat(np.arange(debut, fin), n)
            rang = np.arange(len(local)) - np.repeat(np.cumsum(n) - n, n)
            px = (x0[local] + rang % largeur[local]).astype(np.float64)
            py = (y0[local] + rang // largeur[local]).astype(np.float64)
            g = f[local]
            w0 = (y[g, 1] - y[g, 2]) * (px - x[g, 2]) + (x[g, 2] - x[g, 1]) * (py - y[g, 2])
            w1 = (y[g, 2] - y[g, 0]) * (px - x[g, 0]) + (x[g, 0] - x[g, 2]) * (py - y[g, 0])
            w2 = (y[g, 0] - y[g, 1]) * (px - x[g, 1]) + (x[g, 1] - x[g, 0]) * (py - y[g, 1])
            sens = np.sign(aire2[g])
            dedans = (w0 * sens >= 0) & (w1 * sens >= 0) & (w2 * sens >= 0)
            g, w0, w1, w2 = g[dedans], w0[dedans], w1[dedans], w2[dedans]
            somme = w0 + w1 + w2
            profondeur = (w0 * z[g, 0] + w1 * z[g, 1] + w2 * z[g, 2]) / somme
            pixels.append((py[dedans] * resolution + px[dedans]).astype(np.int64))
            profondeurs.append(np.clip(profondeur, z[g].min(axis=1), z[g].max(axis=1)))
            # On entre dans la matière quand la normale fait face au rayon (n·Z < 0).
            signes.append(-np.sign(aire2[g]))
    if not pixels:
        return np.zeros(0, dtype=np.int64), np.zeros(0), np.zeros(0)
    return np.concatenate(pixels), np.concatenate(profondeurs), np.concatenate(signes)


def _occupation(triangles: np.ndarray, centre: np.ndarray, rayon: float, resolution: int) -> np.ndarray:
    """Voxels intérieurs (nombre d'enroulement non nul) le long de rayons parallèles à +Z.

    Chaque traversée compte ±1, signe opposé à n·Z ; le nombre d'enroulement d'un voxel est la somme des
    traversées situées avant son centre le long du rayon.
    """
    pas = 2.0 * rayon / (resolution - 1)
    decale = centre + np.array([DECALAGE_GRILLE[0], DECALAGE_GRILLE[1], 0.0]) * pas
    pixel, profondeur, signe = _traversees(triangles, decale, rayon, resolution)
    tranche = np.clip(np.floor((profondeur + rayon) / pas - DECALAGE_GRILLE[2]).astype(np.int64) + 1, 0, resolution)
    cumul = np.bincount(pixel * (resolution + 1) + tranche, weights=signe,
                        minlength=resolution * resolution * (resolution + 1)).reshape(resolution * resolution, -1)
    return np.abs(np.cumsum(cumul[:, :resolution], axis=1)) > 0.5


def recouvrement_volumique(triangles_a: np.ndarray, triangles_b: np.ndarray,
                           resolution: int = GRILLE_VOLUME) -> dict[str, float]:
    """Intersection sur union de deux solides fermés, dans un même repère, sur une grille commune.

    La grille est un cube de `resolution` voxels par côté qui enveloppe les deux objets (deux voxels de marge).
    Rend aussi les volumes de chacun lus sur la grille, dans l'unité du repère.
    """
    sommets = np.concatenate([triangles_a.reshape(-1, 3), triangles_b.reshape(-1, 3)])
    bas, haut = sommets.min(axis=0), sommets.max(axis=0)
    rayon = 0.5 * float(np.max(haut - bas)) / (1.0 - 2.0 * MARGE_GRILLE_VOXELS / (resolution - 1))
    centre = 0.5 * (bas + haut)
    a = _occupation(triangles_a, centre, rayon, resolution)
    b = _occupation(triangles_b, centre, rayon, resolution)
    voxel = (2.0 * rayon / (resolution - 1)) ** 3
    union = int((a | b).sum())
    return {"intersection_sur_union": float((a & b).sum()) / union if union else float("nan"),
            "volume_a": float(a.sum()) * voxel, "volume_b": float(b.sum()) * voxel,
            "voxel": float(voxel) ** (1.0 / 3.0)}


def _volumes(livre: _Objet, vrai: _Objet, recalage: _Recalage) -> dict[str, Any]:
    f_livre, f_vrai = _fermeture(livre), _fermeture(vrai)
    rapport: dict[str, Any] = {"livrable": {k: v for k, v in f_livre.items() if k not in ("volume", "triangles")},
                               "verite": {k: v for k, v in f_vrai.items() if k not in ("volume", "triangles")}}
    ouvertes = [nom for nom, f in (("livrable", f_livre), ("vérité", f_vrai)) if not f["fermee"]]
    if ouvertes:
        rapport.update({"mesurable": False,
                        "motif": "surface ouverte (%s) : aucun volume n'y est enclos" % ", ".join(ouvertes)})
        return rapport
    non_orientables = [nom for nom, f in (("livrable", f_livre), ("vérité", f_vrai)) if f["volume"] is None]
    if non_orientables:
        rapport.update({"mesurable": False,
                        "motif": "surface fermée non orientable (%s) : ni intérieur ni volume définis"
                                 % ", ".join(non_orientables)})
        return rapport
    grille = recouvrement_volumique(recalage.appliquer(f_livre["triangles"].reshape(-1, 3)).reshape(-1, 3, 3),
                                    f_vrai["triangles"])
    retablies = [nom for nom, f in (("livrable", f_livre), ("vérité", f_vrai)) if f.get("orientation_retablie")]
    methode = "divergence" + (", orientation rétablie (%s)" % ", ".join(retablies) if retablies else "")
    rapport_volumes = f_livre["volume"] * recalage.s ** 3 / f_vrai["volume"] if f_vrai["volume"] > 0 else None
    rapport.update({"mesurable": rapport_volumes is not None,
                    "rapport_des_volumes": _sig(rapport_volumes), "methode_du_rapport": methode,
                    "rapport_des_volumes_grille": _sig(grille["volume_a"] / grille["volume_b"])
                    if grille["volume_b"] > 0 else None,
                    "intersection_sur_union": _sig(grille["intersection_sur_union"]),
                    "voxel_relatif": _sig(grille["voxel"] / vrai.diagonale)})
    if rapport_volumes is None:
        rapport["motif"] = "volume de la vérité nul sur la grille"
    return rapport


# --------------------------------------------------------------------------------------------------- couleur

def _empreinte(objet: _Objet, face: np.ndarray, longueur: float) -> np.ndarray:
    """Dérivées des coordonnées de texture sur une empreinte carrée de côté `longueur` posée sur la face.

    Rend (n, 2, 2) au format de `juge_3d.rendu.couleur_de_base` ; NaN là où la face n'a pas d'UV ou est plate
    dans l'atlas (la texture est alors lue au niveau 0).
    """
    t = objet.triangles[face]
    m = objet.modele
    uv = m.uv[m.faces[objet.face_origine[face]]]
    e1 = t[:, 1] - t[:, 0]
    e1 /= np.linalg.norm(e1, axis=1, keepdims=True)
    e2 = np.cross(objet.normales[face], e1)
    aretes = np.stack([t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]], axis=2)          # (n, 3, 2)
    locales = np.stack([np.einsum("ij,ijk->ik", e1, aretes), np.einsum("ij,ijk->ik", e2, aretes)], axis=1)
    duv = np.stack([uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]], axis=2)          # (n, 2, 2)
    with np.errstate(divide="ignore", invalid="ignore"):
        determinant = np.linalg.det(locales)
        inverse = np.linalg.inv(np.where(np.abs(determinant)[:, None, None] > 0, locales, np.eye(2)))
        pied = duv @ inverse * longueur
    pied[~(np.abs(determinant) > 0)] = np.nan
    return pied


def _couleurs(objet: _Objet, face: np.ndarray, point: np.ndarray, longueur: float):
    l0, l1 = _barycentriques(point, objet.triangles[face])
    return rendu_3d.couleur_de_base(objet.modele, objet.face_origine[face], l0, l1,
                                    _empreinte(objet, face, longueur))


def _couleur(livre: _Objet, vrai: _Objet, recalage: _Recalage, apparies: dict[str, Any]) -> dict[str, Any]:
    from skimage.color import deltaE_ciede2000

    proche = apparies["rel_retour"] <= TOLERANCES[-1]
    rapport: dict[str, Any] = {"part_de_la_verite_appariee": _sig(proche.mean())}
    if not proche.any():
        rapport.update({"mesurable": False, "motif": "aucune surface livrée à moins de %g de la diagonale"
                                                     % TOLERANCES[-1]})
        return rapport
    longueur = ECHELLE_COULEUR * vrai.diagonale
    rgba_vrai, connue_vraie, source_vraie = _couleurs(vrai, apparies["face_vraie"][proche],
                                                      apparies["p_vrai"][proche], longueur)
    rgba_livre, connue_livree, source_livree = _couleurs(livre, apparies["retour"]["face"][proche],
                                                         apparies["retour"]["point"][proche], longueur / recalage.s)

    def sources(code: np.ndarray) -> dict[str, float]:
        return {nom: _sig(float((code == k).mean())) for k, nom in rendu_3d.NOMS_SOURCES.items()
                if k != rendu_3d.SOURCE_HORS}

    rapport["source_albedo"] = {"livrable": sources(source_livree), "verite": sources(source_vraie)}
    for nom, connue in (("livrable", connue_livree), ("vérité", connue_vraie)):
        if not connue.any():
            rapport.update({"mesurable": False, "motif": "%s sans couleur de base déclarée ni lisible" % nom})
            return rapport
    les_deux = connue_livree & connue_vraie
    rapport["part_comparee"] = _sig(float(les_deux.mean()))
    livree, vraie = rgba_livre[les_deux, :3], rgba_vrai[les_deux, :3]
    lab_vrai = fidelite.lineaire_vers_lab(vraie)

    def ecarts(couleur: np.ndarray) -> dict[str, float | None]:
        e = deltaE_ciede2000(fidelite.lineaire_vers_lab(couleur), lab_vrai)
        return {"mediane": _sig(np.median(e), 5), "centile_90": _sig(np.percentile(e, 90), 5),
                "moyenne": _sig(e.mean(), 5)}

    rapport["mesurable"] = True
    rapport["ecart"] = ecarts(livree)
    gain = fidelite._gain_de_lumiere(livree, vraie)
    rapport["gain_de_lumiere"] = {
        "par_canal": [_sig(g) if d else None for g, d in zip(gain["gain"], gain["defini"])],
        "exposition_il": _sig(-np.log2(gain["exposition"])) if gain["exposition"] else None,
        "motif": gain["motif"]}
    rapport["ecart_apres_gain"] = None if gain["motif"] else ecarts(livree * gain["gain"])
    return rapport


# -------------------------------------------------------------------------------------------------- rapport

def mesurer(livrable: str | Path | rendu_3d.ModeleTexture, verite: str | Path | rendu_3d.ModeleTexture,
            points: int = POINTS, echelle_libre: bool = True) -> dict[str, Any]:
    """Écart entre un livrable et sa vérité terrain. Rend un dictionnaire sérialisable.

    `points` : nombre de points tirés sur chaque surface pour les mesures (le recalage, lui, travaille sur des
    tirages de taille fixe : il ne dépend pas de ce nombre). `echelle_libre=False` : les deux fichiers sont
    déclarés dans la même unité, le recalage est un déplacement.
    """
    rapport: dict[str, Any] = {
        "schema": SCHEMA, "fichier": None if isinstance(livrable, rendu_3d.ModeleTexture) else str(livrable),
        "verite": None if isinstance(verite, rendu_3d.ModeleTexture) else str(verite),
        "points": int(points), "echelle": "libre" if echelle_libre else "fixée", "limites": []}
    if int(points) < POINTS_MINIMAUX:
        rapport.update({"mesurable": False, "motif": "au moins %d points par surface" % POINTS_MINIMAUX})
        return rapport
    livre, motif = _lire(livrable)
    if motif:
        rapport.update({"mesurable": False, "motif": "livrable : %s" % motif})
        return rapport
    vrai, motif = _lire(verite)
    if motif:
        rapport.update({"mesurable": False, "motif": "vérité : %s" % motif})
        return rapport
    rapport["limites"] = (["livrable : " + x for x in livre.limites] + ["vérité : " + x for x in vrai.limites])
    rapport["surfaces"] = {nom: {"faces": int(len(o.triangles)), "pieces_de_recherche": o.surface.pieces,
                                 "aire_relative": _sig(o.aires.sum() / o.diagonale ** 2),
                                 "etendue_relative": _liste(np.ptp(o.triangles.reshape(-1, 3), axis=0) / o.diagonale),
                                 "rayon_des_pieces_relatif": _sig(o.surface.h / o.diagonale),
                                 "rayon_vise_relatif": _sig(o.surface.h_vise / o.diagonale)}
                           for nom, o in (("livrable", livre), ("verite", vrai))}
    for nom, o in (("livrable", livre), ("vérité", vrai)):
        if o.surface.pas * RAYON_SUR_PAS > o.surface.h_vise * (1.0 + 1e-9):
            rapport["limites"].append(
                "%s : pièces de recherche agrandies (rayon %.3g au lieu de %.3g de la diagonale) pour tenir dans "
                "le budget de %d pièces ; les distances restent exactes, une part moindre est prouvée"
                % (nom, o.surface.h / o.diagonale, o.surface.h_vise / o.diagonale, o.surface.pieces))

    alignes = _aligner(livre, vrai, echelle_libre)
    if "motif" in alignes:
        rapport.update({"mesurable": False, "motif": "alignement : %s" % alignes["motif"]})
        return rapport
    direct, rival, miroir = alignes["direct"], alignes["rival"], alignes["miroir"]
    marge = None if rival is None else (rival.critere - direct.critere) / vrai.diagonale
    marge_complete = None if rival is None else (rival.complet - direct.complet) / vrai.diagonale
    alignement = _decrire(direct, vrai)
    alignement.update({
        "candidats_evalues": alignes["candidats_evalues"],
        "rival": None if rival is None else dict(_decrire(rival, vrai),
                                                 angle_au_meilleur_deg=_sig(_angle(rival.r.T @ direct.r))),
        "marge": _sig(marge), "marge_non_tronquee": _sig(marge_complete),
        "departage": None if marge is None else ("critère tronqué" if abs(marge) > MARGE_CONFONDUE
                                                 else "distance non tronquée (critères ex æquo)")})
    ecart_miroir = (direct.critere - miroir.critere) / vrai.diagonale
    alignement["miroir"] = dict(_decrire(miroir, vrai), s_ajuste_mieux=bool(ecart_miroir >= MARGE_CONFONDUE),
                                gain_de_critere=_sig(ecart_miroir))
    if marge is None:
        rapport["limites"].append("aucun recalage rival à plus de %g° parmi les départs recalés : la marge n'est "
                                  "pas mesurée" % ANGLE_RIVAL_DEG)

    mesures, apparies = _mesures(livre, vrai, direct, int(points))
    _, _, part_livree, plancher_livre = _part_gardee(apparies["rel_aller"], GAIN_NEGLIGEABLE)
    _, _, part_vraie, plancher_vrai = _part_gardee(apparies["rel_retour"], GAIN_NEGLIGEABLE)
    alignement["part_gardee"] = {"livrable": _sig(part_livree), "verite": _sig(part_vraie),
                                 "plancher": RECOUVREMENT_MINIMAL}
    plancher = plancher_livre or plancher_vrai
    alignement["au_plancher"] = plancher
    alignement["sur"] = bool((marge is None or marge >= MARGE_CONFONDUE) and not plancher)
    if plancher:
        rapport["limites"].append(
            "recalage au plancher de recouvrement (%g) : plus de %g %% de la surface %s ne s'apparie pas, le "
            "critère n'a pu l'écarter, et le recalage n'est pas contraint par une majorité de la surface"
            % (RECOUVREMENT_MINIMAL, 100 * (1 - RECOUVREMENT_MINIMAL),
               " et de la ".join(nom for nom, p in (("livrée", plancher_livre), ("vraie", plancher_vrai)) if p)))
    rapport["alignement"] = alignement
    rapport.update(mesures)
    rapport["volumes"] = _volumes(livre, vrai, direct)
    rapport["couleur"] = _couleur(livre, vrai, direct, apparies)
    s0 = vrai.diagonale / livre.diagonale if echelle_libre else 1.0
    brut = _Recalage(s0, np.eye(3), vrai.centre - s0 * livre.centre, np.eye(3))
    rapport["sans_alignement"] = dict(_mesures(livre, vrai, brut, int(points), complet=False)[0],
                                      echelle=_sig(s0, 9))
    if alignement["miroir"]["s_ajuste_mieux"]:
        rapport["sous_le_miroir"] = _mesures(livre, vrai, miroir, int(points), complet=False)[0]
    if not alignement["sur"] and rival is not None:
        rapport["sous_le_rival"] = _mesures(livre, vrai, rival, int(points))[0]

    non_prouve = 1.0 - (rapport["preuve"]["part_prouvee"] or 0.0)
    if non_prouve > 0:
        rapport["limites"].append("%.3g %% des distances sont des bornes supérieures non prouvées exactes, d'au plus "
                                  "%.3g de la diagonale au-dessus de la vraie" %
                                  (100 * non_prouve, rapport["preuve"]["ecart_maximal_non_prouve"]))
    rapport["limites"].append("recalage sur des tirages fixes de %d puis %d points par surface ; mesures sur %d "
                              "points par surface, chacun de même aire" %
                              (POINTS_RECALAGE_GROSSIER, POINTS_RECALAGE_FIN, int(points)))
    rapport["limites"].append(
        "le critère tronqué garde au moins %g %% des appariements dans chaque sens : il écarte jusqu'à %g %% de "
        "surface manquante ou inventée ; au-delà, un recalage faux peut apparier davantage que le vrai, et seule "
        "une marge faible (recalage non sûr) le signale"
        % (100 * RECOUVREMENT_MINIMAL, 100 * (1 - RECOUVREMENT_MINIMAL)))
    rapport["mesurable"] = True
    rapport["definitions"] = {
        "distances": "distance exacte de chaque point tiré à la surface la plus proche de l'autre fichier, "
                     "rapportée à la diagonale de la boîte de la vérité ; justesse = livrable → vérité, "
                     "complétude = vérité → livrable ; chamfer = moyenne des deux moyennes",
        "f_score": "précision = part de l'aire du livrable à moins de τ, rappel = part de l'aire de la vérité "
                   "à moins de τ, F = 2PR/(P+R), τ en fraction de la diagonale ; indécis = part des points dont la "
                   "distance retenue (borne supérieure) dépasse τ sans que sa borne inférieure prouvée la dépasse : "
                   "précision et rappel sont exacts à cette part près, par défaut",
        "recalage": "similitude x ↦ s·R·x + t (s = 1 en échelle fixée) ; critère = moyenne sur les deux sens de "
                    "√min_ξ e(ξ)/ξ^%g (TrICP, ξ ≥ %g), rapporté à la diagonale ; %d départs (24 rotations "
                    "axiales × 27 rotations fines de ±%g°) par sens de rotation"
                    % (1 + LAMBDA_TRICP, RECOUVREMENT_MINIMAL, 24 * 27, ANGLE_PERTURBATION_DEG),
        "marge": "critère du meilleur recalage direct tourné de plus de %g° moins critère du meilleur ; sûr "
                 "si la marge atteint %g (la plus fine tolérance du F-score) et si aucun sens n'est au plancher "
                 "de recouvrement (part gardée %g) ; deux recalages dont les critères diffèrent de moins de %g "
                 "sont départagés par la distance symétrique non tronquée (marge_non_tronquee)"
                 % (ANGLE_RIVAL_DEG, MARGE_CONFONDUE, RECOUVREMENT_MINIMAL, MARGE_CONFONDUE),
        "miroir": "livrable inversé x ↦ −x dans son repère puis recalé ; s'ajuste mieux si son critère est plus "
                  "bas d'au moins %g ; les mesures principales restent celles du recalage direct"
                  % MARGE_CONFONDUE,
        "normales": "cosinus entre la normale géométrique du point et celle de la face appariée, moyenne et "
                    "moyenne de la valeur absolue",
        "directions": "chaque point pèse max(0, n·e) pour l'axe e de la vérité (aire projetée vers e)",
        "volumes": "surfaces fermées et orientables seulement (faces retournées réorientées par propagation, "
                   "chaque composante vers l'extérieur) ; rapport = volume livré × s³ / volume vrai (divergence) ; "
                   "intersection sur union sur une grille de %d voxels par côté, nombre d'enroulement le long de "
                   "rayons +Z, chaque face tramée exactement" % GRILLE_VOLUME,
        "couleur": "CIEDE2000 en CIE Lab D65 entre couleurs de base linéaires lues sur une empreinte de %g de "
                   "la diagonale, aux points de la vérité appariés à moins de %g ; gain = rapport des sommes par "
                   "canal (vérité / livrable) ; exposition en IL (+1 = livrable deux fois plus clair)"
                   % (ECHELLE_COULEUR, TOLERANCES[-1]),
        "sans_alignement": "livrable tel que livré, centre de sa boîte posé sur celui de la vérité, diagonale "
                           "égalisée (échelle libre) ; ni rotation ni recalage"}
    return rapport


def main(arguments: list[str] | None = None) -> int:
    analyse = argparse.ArgumentParser(prog="python -m juge_3d.verite",
                                      description="Écart entre un livrable 3D et sa vérité terrain.")
    analyse.add_argument("livrable")
    analyse.add_argument("verite")
    analyse.add_argument("--points", type=int, default=POINTS)
    analyse.add_argument("--echelle-fixee", action="store_true",
                         help="les deux fichiers partagent la même unité : recalage sans échelle")
    a = analyse.parse_args(sys.argv[1:] if arguments is None else arguments)
    rapport = mesurer(a.livrable, a.verite, points=a.points, echelle_libre=not a.echelle_fixee)
    print(json.dumps(rapport, ensure_ascii=False, indent=1))
    return 0 if rapport.get("mesurable") else 1


if __name__ == "__main__":
    raise SystemExit(main())
