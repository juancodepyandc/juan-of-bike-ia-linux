"""appuis_mouvement — appuis plantés et sol tenu : nettoyer un mouvement sans rien inventer de ce qu'il dit.

05/12/2026. Le juge de la source (juge_3d/source_mouvement.py) MESURE le glissement des appuis, la pénétration du sol
et le tremblement, et le choix de la source (mouvement_source.py) classe les candidats sur ces mesures ; mais aucun
candidat n'est jamais RÉPARÉ de ces défauts : étalonnage du 28/11/2026 sur 95 BVH du disque, les appuis glissent de
0,02 à 0,75 taille/s sans recalage (17,5 cm/s se voient). Tous les générateurs texte→mouvement publiés glissent
(HY-Motion 1.0, Tencent 2025, § 5 ; MoMask, Guo et al. CVPR 2024, tableau « foot skating ») ; la réponse classique
de l'animation est le verrouillage des appuis par cinématique inverse à deux os (Kovar, Schreiner & Gleicher,
« Footskate cleanup for motion capture editing », SCA 2002), et c'est ce que fait ce module, sans aucun nom d'os.

LOI (`nettoyer_appuis`) :
  1. Sol : le plan horizontal à la hauteur médiane du point le plus bas aux images où il est au repos (même définition
     que le juge, `juge_3d.source_mouvement.hauteur_du_sol` : un corps qui saute ne met pas le sol en l'air).
  2. Appuis : une articulation peut porter le corps si sa hauteur basse sur le clip (5e centile) est à moins de la
     hauteur d'une cheville au-dessus du sol (`PORTEE_APPUI`). Elle est EN APPUI à une image si elle est à moins de
     `CONTACT` au-dessus de sa propre hauteur basse ET que sa vitesse horizontale est sous `VITESSE_APPUI` ; les trous
     d'une ou deux images sont comblés et les appuis plus courts que `APPUI_MIN_S` ignorés.
  3. Chaîne : pour une articulation en appui c, la chaîne qui la porte est le premier triplet (hanche H, genou K,
     cheville A) en remontant de c tel que A soit c ou un ancêtre de c, que H et K n'aient qu'un enfant chacun, et que
     le membre H→K→A soit droit au repos (pli ≤ HYPEREXTENSION_MAX : un genou, un coude ; une cheville, à angle droit
     au repos, n'en est pas un). Reconnu par la STRUCTURE seule : bipède, quadrupède, mains au sol.
  4. Verrou : pendant un appui, la position horizontale de c est fixée à sa médiane sur l'appui ; la hauteur est
     posée sur le sol pendant l'appui (relevée si dessous, abaissée d'au plus la tolérance de contact sinon, voir
     `contact_vertical`). Le déplacement voulu de A est la
     moyenne des déplacements de ses appuis ; il entre et sort par une rampe en cosinus (`FONDU_APPUI_S`, bornée à la
     moitié du vol qui sépare deux appuis) ; la ROTATION MONDE du pied (A et ses descendants) est conservée : le
     déroulé talon-pointe de la source reste tel quel, le pied est seulement déplacé.
  5. Portée : chaque membre ne s'étend jamais plus que la source ne l'a elle-même étendu (sa plus grande distance
     H–A sur le clip) : pas de genou verrouillé tendu qui « claque ». Si une cible est hors de portée, le bassin
     descend du strict nécessaire (dilatation puis lissage : la descente lissée couvre toujours le besoin), et ce
     qui reste hors de portée est rendu (`residu_max_sur_taille`).
  6. Cinématique inverse analytique à deux os : le genou reste dans le plan (H, cible, genou de la source) — la
     direction de flexion de la source est gardée ; hanche et genou tournent de l'arc minimal (aucune torsion ajoutée).

Ce qui est GARDÉ, mesuré dans le rapport : toutes les articulations hors des membres d'appui ne bougent que de la
descente du bassin (0 quand toute cible est à portée) ; les rotations monde des pieds sont celles de la source ;
toutes les longueurs d'os sont exactes (BVH réécrit par mouvement_source.ecrire_bvh). Le rapport mesure la source et
le résultat par le MÊME juge (glissement, pénétration, sauts, amplitudes, tremblement) : une réparation qui ajoute un
défaut franc ou une hyperextension n'est pas adoptée (`adopte` faux, avec le motif).

Usage :
    python appuis_mouvement.py SOURCE.bvh SORTIE.bvh [--rapport R.json]
    python appuis_mouvement.py --banc DOSSIER --sortie DOSSIER_SORTIE      (tous les BVH d'un dossier, bilan)
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

SCHEMA = "aurora.appuis-mouvement.v1"

HAUT = np.array([0.0, 1.0, 0.0])          # vertical +Y : convention du BVH (Biovision) et de glTF 2.0
PORTEE_APPUI = 0.039 + 0.02               # × taille : hauteur de la cheville (0,039 × taille, Drillis & Contini,
#                                           « Body segment parameters », 1966 ; reprise par Winter 2009, fig. 4.1) plus
#                                           la tolérance de contact du juge (CONTACT_SOURCE) : une articulation qui ne
#                                           descend jamais plus bas que cela ne porte pas le corps
CONTACT = 0.02                            # × taille : tolérance de contact au-dessus de la hauteur basse de
#                                           l'articulation (juge_3d.source_mouvement.CONTACT_SOURCE, même étalonnage)
VITESSE_APPUI = 0.5                       # tailles/s : un appui va moins vite que cela. Origine : détection des
#                                           contacts de HumanML3D (Guo et al., CVPR 2022, motion_process.foot_detect :
#                                           carré de la vitesse < 0,002 m²/image à 20 images/s, soit 0,89 m/s, 0,51 taille
#                                           pour 1,75 m) ; les glissements à réparer valent 0,1 à 0,4 taille/s
APPUI_MIN_S = 0.1                         # s : un appui plus court qu'un dixième de seconde n'est pas un appui (le plus
#                                           court contact du pied en sprint dure 0,08 à 0,1 s : Weyand et al., J. Appl.
#                                           Physiol. 89:1991, 2000)
TROU_MAX = 2                              # images : un appui interrompu une ou deux images reste un appui (bruit)
FONDU_APPUI_S = 0.2                       # s : entrée et sortie d'un verrou ; borne basse des transitions de Bollo
#                                           (« Inertialization », GDC 2016 : 0,2 à 0,5 s), bornée à la moitié du vol
HYPEREXTENSION_MAX = 15.0                 # ° : membre « droit au repos » (juge_3d.source_mouvement, Norkin & White 2016)
PLI_LISIBLE = 5.0                         # ° : en dessous, le plan de flexion d'un membre presque tendu est du bruit
#                                           (banc du 05/12/2026 : à 2° et en bascule franche, 35 réparations sur 195
#                                           ajoutaient un saut de rotation à l'entrée ou à la sortie d'un verrou)
DESCENTE_MAX = 0.05                       # × taille : le bassin ne descend jamais plus que cela pour mettre une cible
#                                           à portée (5 % de la taille, la pénétration franche du juge : un corps entier
#                                           déplacé de plus se voit). Banc du 05/12/2026 : sans borne, des pompes faisaient
#                                           descendre le bassin de 44 cm ; au-delà, le reste hors de portée est rendu
VITESSE_GESTE_ORDINAIRE = 450.0           # °/s : vitesse angulaire de pointe du genou dans la marche ordinaire (350 à
#                                           450 °/s : Winter, Biomechanics and Motor Control of Human Movement, 4e éd.,
#                                           2009, annexe A : données de marche normale). Une réparation peut faire tourner une
#                                           articulation aussi vite qu'un genou qui marche, même si la source est plus
#                                           lente (banc du 05/12/2026 : marches HY-Motion très lisses, 8,4° par image au
#                                           plus, refusées pour un genou réparé à 10,5° par image, soit 315 °/s)
TOLERANCE_PAS_DEG = 1.0                   # ° : arrondi des angles écrits dans un BVH (six décimales) et de la
#                                           réécriture en angles d'Euler, très au-dessus ; en dessous, aucun geste ajouté
DERIVE_SIGMA_S = 0.5                      # s : écart-type du lissage de la dérive du sol ; un pas de marche dure 0,5 à
#                                           0,6 s (cadence de 100 à 120 pas/min, Winter 2009) : ce qui varie plus
#                                           lentement que cela n'est pas un pas mais le corps entier qui coule
DERIVE_APPUI_MIN_S = 0.25                 # s : un appui qui sert à mesurer le sol dure au moins cela ; le sommet d'un
#                                           saut de 10 cm reste sous VITESSE_APPUI pendant 2 × 0,89 / 9,81 = 0,18 s
#                                           (chute libre) : il est exclu (banc du 05/12/2026 : un saut bas « relevé »)
POIDS_EN_VOL = 1e-3                       # poids d'une articulation hors appui dans la moyenne d'un pied : assez petit
#                                           pour qu'un appui commande, non nul pour que la moyenne existe en vol
LISSAGES_CONTACT = (0.0, 0.25, 0.5, None)  # essais de pose au sol (× FONDU_APPUI_S ; None : relevé seul). Banc du
#                                          06/12/2026 : pose exacte 150 adoptés, enfoncement médian 0,018 % ; lissée
#                                          ¼ : 153, 0,098 % ; relevé seul : 157, 0,34 %
EPS = 1e-9


def _sm():
    from juge_3d import source_mouvement as sm
    return sm


def _tm():
    import transfert_mouvement as tm
    return tm


def _ms():
    import mouvement_source as ms
    return ms


def _plages(masque: np.ndarray) -> list[tuple[int, int]]:
    """Plages [début, fin] (incluses) des suites de vrais."""
    out, debut = [], None
    for t, v in enumerate(masque):
        if v and debut is None:
            debut = t
        elif not v and debut is not None:
            out.append((debut, t - 1))
            debut = None
    if debut is not None:
        out.append((debut, len(masque) - 1))
    return out


def _nettoyer_masque(brut: np.ndarray, min_images: int) -> np.ndarray:
    m = brut.copy()
    plages = _plages(m)
    for (a0, a1), (b0, _) in zip(plages, plages[1:]):
        if b0 - a1 - 1 <= TROU_MAX:
            m[a1 + 1:b0] = True
    out = np.zeros_like(m)
    for a, b in _plages(m):
        if b - a + 1 >= min_images:
            out[a:b + 1] = True
    return out


def _enfants(parents: list[int]) -> list[list[int]]:
    return [[k for k, q in enumerate(parents) if q == j] for j in range(len(parents))]


def chaine_d_appui(c: int, parents: list[int], repos: np.ndarray) -> tuple[int, int, int] | None:
    """Premier triplet (H, K, A) qui porte l'articulation c : A = c ou un ancêtre, K = parent(A), H = parent(K),
    H et K à un seul enfant, membre droit au repos. None si la structure n'en a pas."""
    enfants = _enfants(parents)
    a = c
    while a >= 0:
        k = parents[a]
        h = parents[k] if k >= 0 else -1
        if k < 0 or h < 0:
            return None
        if len(enfants[k]) == 1 and len(enfants[h]) == 1:
            u, v = repos[k] - repos[h], repos[a] - repos[k]
            nu, nv = np.linalg.norm(u), np.linalg.norm(v)
            if nu > EPS and nv > EPS:
                pli = math.degrees(math.acos(float(np.clip(u @ v / (nu * nv), -1.0, 1.0))))
                if pli <= HYPEREXTENSION_MAX:
                    return h, k, a
        a = k
    return None


def reperer_appuis(pos: np.ndarray, parents: list[int], pas: float, h: float) -> dict[str, Any]:
    """Masques d'appui (T, J), sol, articulations candidates."""
    hauteur = pos @ HAUT
    sol = _sm().hauteur_du_sol(pos, pas, h)      # même sol que le juge (médiane du plus bas AU REPOS)
    horizontal = pos - hauteur[..., None] * HAUT
    v = np.zeros(hauteur.shape)
    v[1:] = np.linalg.norm(np.diff(horizontal, axis=0), axis=2) / pas / h
    v[0] = v[1] if len(v) > 1 else 0.0
    # vitesse centrée : un appui est jugé sur le pas qui y entre ET celui qui en sort
    vc = v.copy()
    vc[:-1] = np.maximum(v[:-1], v[1:])
    basse = np.percentile(hauteur, 5, axis=0)
    candidates = np.nonzero(basse - sol <= PORTEE_APPUI * h)[0]
    min_images = max(2, int(math.ceil(APPUI_MIN_S / pas)))
    masques = np.zeros(hauteur.shape, dtype=bool)
    for j in candidates:
        brut = (hauteur[:, j] <= basse[j] + CONTACT * h) & (vc[:, j] <= VITESSE_APPUI)
        masques[:, j] = _nettoyer_masque(brut, min_images)
    return {"sol": sol, "masques": masques, "candidates": [int(j) for j in candidates], "hauteur_basse": basse}


def _rampe(n: int) -> np.ndarray:
    """Poids d'entrée (0 → 1 exclus) sur n images, en cosinus."""
    if n <= 0:
        return np.zeros(0)
    s = np.arange(1, n + 1, dtype=np.float64) / (n + 1)
    return 0.5 * (1.0 - np.cos(np.pi * s))


def _ramper(debut: np.ndarray, fin: np.ndarray, n: int) -> np.ndarray:
    """n valeurs (n, 3) qui vont de `debut` à `fin` (exclus) en cosinus : vitesse nulle aux deux bouts."""
    s = _rampe(n)[:, None]
    return (1.0 - s) * debut[None] + s * fin[None]


def _duree_de_rampe(ecart: float, pas: float, h: float, plafond: int) -> int:
    """Images pour amener un écart à zéro sans ajouter plus de VITESSE_APPUI au pied (rampe en cosinus : vitesse de
    pointe π/2 · écart / durée), au moins FONDU_APPUI_S, au plus `plafond`."""
    n = int(math.ceil(0.5 * math.pi * ecart / (VITESSE_APPUI * h * pas))) if ecart > 0 else 0
    return int(min(plafond, max(n, int(round(FONDU_APPUI_S / pas)))))


def deplacements_voulus(pos: np.ndarray, masques: np.ndarray, sol: float, groupes: dict[int, list[int]],
                        descendants: dict[int, list[int]], pas: float, h: float, lissage: float | None = 0.0
                        ) -> tuple[dict[int, np.ndarray], list[dict]]:
    """Pour chaque cheville A : déplacement monde voulu (T, 3). Horizontal : verrous des appuis ; vertical : sortir
    du sol (A et ses descendants).

    REPORT D'APPUI EN APPUI (banc du 05/12/2026 : avec une rampe de 0,2 s seulement, la jambe libre devait rattraper
    18 à 27 cm en 2 ou 3 images à la sortie d'un verrou — genou qui saute de 15 à 65° en une image) : pour chaque
    articulation d'appui, l'écart (verrou − source) est défini à TOUTE image et continu. Pendant un appui, c'est
    l'écart au verrou ; pendant le vol qui sépare deux appuis, il passe en cosinus de l'écart de fin du premier à
    l'écart de début du suivant, sur tout le vol (le décalage est réparti sur l'oscillation entière, comme le fait
    l'animateur, Kovar et al. 2002 § 4) ; avant le premier appui et après le dernier, il s'éteint en cosinus sur la
    durée qui n'ajoute pas plus de VITESSE_APPUI au pied (`_duree_de_rampe`). Les écarts des articulations d'un même
    pied (talon, pointe) sont moyennés avec un poids de 1 en appui, qui entre et sort en FONDU_APPUI_S, et un poids
    résiduel POIDS_EN_VOL hors appui : la moyenne est continue quand le jeu des appuis change."""
    t_n = len(pos)
    fondu = max(1, int(round(FONDU_APPUI_S / pas)))
    out: dict[int, np.ndarray] = {}
    verrous: list[dict] = []
    for a, cs in groupes.items():
        somme = np.zeros((t_n, 3))
        poids_tot = np.zeros(t_n)
        for c in cs:
            plages = _plages(masques[:, c])
            if not plages:
                continue
            ecart = np.zeros((t_n, 3))
            poids = np.full(t_n, POIDS_EN_VOL)
            for i, (d0, d1) in enumerate(plages):
                cible = np.median(pos[d0:d1 + 1, c], axis=0)
                e = cible[None] - pos[d0:d1 + 1, c]
                e[:, 1] = 0.0
                ecart[d0:d1 + 1] = e
                poids[d0:d1 + 1] = 1.0
                n_in = min(fondu, d0 - (plages[i - 1][1] + 1 if i else 0))
                n_out = min(fondu, (plages[i + 1][0] if i + 1 < len(plages) else t_n) - d1 - 1)
                if n_in > 0:
                    poids[d0 - n_in:d0] = np.maximum(poids[d0 - n_in:d0], POIDS_EN_VOL + (1 - POIDS_EN_VOL) * _rampe(n_in))
                if n_out > 0:
                    poids[d1 + 1:d1 + 1 + n_out] = np.maximum(poids[d1 + 1:d1 + 1 + n_out],
                                                              POIDS_EN_VOL + (1 - POIDS_EN_VOL) * _rampe(n_out)[::-1])
                glisse = float(np.linalg.norm(np.diff(pos[d0:d1 + 1, c] * [1, 0, 1], axis=0), axis=1).sum())
                verrous.append({"articulation": int(c), "cheville": int(a), "images": [int(d0), int(d1)],
                                "glissement_source_m": round(glisse, 5)})
            # vols entre deux appuis : de l'écart de fin à l'écart de début, sur tout le vol
            for (p0, p1), (q0, _) in zip(plages, plages[1:]):
                n = q0 - p1 - 1
                if n > 0:
                    ecart[p1 + 1:q0] = _ramper(ecart[p1], ecart[q0], n)
            # avant le premier appui, après le dernier : extinction à vitesse ajoutée bornée
            d0 = plages[0][0]
            if d0 > 0:
                n = _duree_de_rampe(float(np.linalg.norm(ecart[d0])), pas, h, d0)
                ecart[d0 - n:d0] = _ramper(np.zeros(3), ecart[d0], n)
            d1 = plages[-1][1]
            if d1 < t_n - 1:
                n = _duree_de_rampe(float(np.linalg.norm(ecart[d1])), pas, h, t_n - 1 - d1)
                ecart[d1 + 1:d1 + 1 + n] = _ramper(ecart[d1], np.zeros(3), n)
            somme += poids[:, None] * ecart
            poids_tot += poids
        d = somme / np.maximum(poids_tot, EPS)[:, None]
        pied = [a] + descendants[a]
        vc = (np.zeros(t_n) if lissage is None
              else contact_vertical(pos, masques[:, cs].any(axis=1), pied, sol, pas, h, lissage))
        sous = np.clip(sol - (pos[:, pied] @ HAUT + vc[:, None]), 0.0, None).max(axis=1)
        # plancher DOUX : la remontée hors du sol est l'enveloppe lisse qui couvre le besoin (aucune cassure de pente
        # dans la trajectoire du pied — banc du 05/12/2026 : un plancher dur pliait un coude de 9 à 23° en une image)
        d[:, 1] = vc + _dilater_lisser(sous, fondu)
        out[a] = d
    return out, verrous


def contact_vertical(pos: np.ndarray, appui: np.ndarray, pied: list[int], sol: float, pas: float, h: float,
                     lissage: float = 0.0) -> np.ndarray:
    """Déplacement vertical (T,) qui POSE le pied sur le sol pendant ses appuis : le plus bas de ses articulations va
    à la hauteur du sol, qu'il soit dessous (relevé) ou un peu au-dessus (abaissé d'au plus CONTACT × taille, la
    tolérance qui le faisait déjà compter comme appui). Entre deux appuis, l'écart passe en cosinus de l'un à
    l'autre sur tout le vol ; avant le premier et après le dernier, il s'éteint à vitesse ajoutée bornée.

    Pourquoi (banc du 06/12/2026) : relever seulement ce qui est sous le sol, par une enveloppe lisse, soulevait aussi
    les images voisines ; la médiane du point le plus bas (le sol, même définition que le juge) montait d'autant et
    les appuis restés à l'ancien sol passaient dessous : enfoncement résiduel médian de 0,35 % de la taille (5 mm),
    jusqu'à 3,4 cm sur un saut MoMask (toutes les images d'appui au même enfoncement : le sol avait monté, pas les
    pieds descendu). Un appui est un contact (Kovar et al. 2002 : la contrainte d'appui fixe la position entière,
    hauteur comprise) : posé exactement sur le sol, il tient le sol à sa hauteur et ne tremble plus verticalement."""
    t_n = len(pos)
    bas = (pos[:, pied] @ HAUT).min(axis=1)
    vc = np.zeros(t_n)
    plages = _plages(appui)
    if not plages:
        return vc
    fondu = max(1, int(round(FONDU_APPUI_S / pas)))
    for d0, d1 in plages:
        e = np.maximum(sol - bas[d0:d1 + 1], -CONTACT * h)
        # L'ABAISSEMENT entre et sort en cosinus sur FONDU_APPUI_S (au plus la moitié de l'appui) : au décollage et à
        # l'atterrissage le pied quitte déjà le sol en restant dans la tolérance ; le reposer exactement à la dernière
        # image d'appui puis le lâcher faisait sauter la cheville de 2,8 cm en une image (genou 34,9 → 36,4° par image
        # sur un saut MoMask, banc du 06/12/2026). Le relèvement (pied sous le sol) reste exact.
        n = d1 - d0 + 1
        k = min(fondu, n // 2)
        conique = np.ones(n)
        if k > 0:
            conique[:k] = _rampe(k)
            conique[n - k:] = np.minimum(conique[n - k:], _rampe(k)[::-1])
        vc[d0:d1 + 1] = np.where(e < 0.0, e * conique, e)
    for (_, p1), (q0, _) in zip(plages, plages[1:]):
        n = q0 - p1 - 1
        if n > 0:
            vc[p1 + 1:q0] = _ramper(np.array([vc[p1]]), np.array([vc[q0]]), n)[:, 0]
    d0, d1 = plages[0][0], plages[-1][1]
    if d0 > 0:
        n = _duree_de_rampe(abs(float(vc[d0])), pas, h, d0)
        vc[d0 - n:d0] = _ramper(np.zeros(1), np.array([vc[d0]]), n)[:, 0]
    if d1 < t_n - 1:
        n = _duree_de_rampe(abs(float(vc[d1])), pas, h, t_n - 1 - d1)
        vc[d1 + 1:d1 + 1 + n] = _ramper(np.array([vc[d1]]), np.zeros(1), n)[:, 0]
    # Lissage gaussien d'écart-type `lissage` × FONDU_APPUI_S (0 : pose exacte). Poser EXACTEMENT chaque image
    # recopie dans la jambe le tremblement vertical du pied de la source : sur certains clips le pied ou le genou
    # tournent alors de 2 à 6° par image de plus que la source (7 refus au banc du 06/12/2026) ; `nettoyer_appuis`
    # essaie la pose exacte puis des lissages croissants (LISSAGES_CONTACT). Ce qui reste sous le sol après lissage
    # est relevé par le plancher doux.
    if lissage <= 0.0:
        return vc
    sigma = max(1.0, lissage * FONDU_APPUI_S / pas)
    k = np.arange(-int(3 * sigma), int(3 * sigma) + 1)
    noyau = np.exp(-0.5 * (k / sigma) ** 2)
    noyau /= noyau.sum()
    return np.convolve(np.pad(vc, len(k) // 2, mode="edge"), noyau, mode="valid")


def derive_du_sol(pos: np.ndarray, masques: np.ndarray, pas: float, h: float) -> dict[str, Any]:
    """Dérive verticale LENTE du point d'appui : hauteur du plus bas des appuis aux images d'appui, interpolée sur les
    vols, lissée par une gaussienne d'écart-type DERIVE_SIGMA_S (ce qui reste est plus lent qu'un pas). Corrigée si
    son étendue dépasse CONTACT × taille (la tolérance de contact : en dessous, ce n'est pas une dérive mesurable).
    Une marche dans un escalier monte aussi lentement : la loi ne le distingue pas ; c'est le juge de la source qui
    nomme la dérive un défaut franc (aucun sol unique ne porte le clip) — elle ne s'applique pas sans appuis."""
    t_n = len(pos)
    hauteur = pos @ HAUT
    # appui sans masque : le point le plus bas du corps à chaque image, quand il va moins vite qu'un appui (dans les
    # trois directions : un pied qui tombe ou qui s'élève n'appuie pas). Les masques d'appui, eux, se rapportent à la
    # hauteur basse de chaque articulation sur le clip, que la dérive fausse.
    plus_bas = np.argmin(hauteur, axis=1)
    p = pos[np.arange(t_n), plus_bas]
    v = np.zeros(t_n)
    v[1:] = np.linalg.norm(np.diff(pos, axis=0)[np.arange(t_n - 1), plus_bas[1:]], axis=1) / pas / h
    v[0] = v[1] if t_n > 1 else 0.0
    appui = v <= VITESSE_APPUI
    out: dict[str, Any] = {"corrigee": False, "etendue_sur_taille": 0.0, "correction": np.zeros(t_n)}
    if appui.sum() < 2:
        out["motif"] = "moins de deux images d'appui"
        return out
    bas = p @ HAUT
    # un sommet de saut est immobile aussi : n'est appui que ce qui reste près du plus bas des appuis voisins (fenêtre
    # de ±DERIVE_SIGMA_S, sur laquelle une dérive lente bouge moins que la tolérance de contact)
    r = max(1, int(round(DERIVE_SIGMA_S / pas)))
    bas_appui = np.where(appui, bas, np.inf)
    voisin = np.array([bas_appui[max(0, i - r):i + r + 1].min() for i in range(t_n)])
    appui &= bas <= voisin + CONTACT * h
    # seuls les appuis TENUS comptent : un sommet de saut bas est immobile moins longtemps que DERIVE_APPUI_MIN_S
    min_images = max(2, int(math.ceil(DERIVE_APPUI_MIN_S / pas)))
    tenus = np.zeros_like(appui)
    for d0, d1 in _plages(appui):
        if d1 - d0 + 1 >= min_images:
            tenus[d0:d1 + 1] = True
    appui = tenus
    if appui.sum() < 2:
        out["motif"] = "aucun appui tenu"
        return out
    t = np.arange(t_n)
    g = np.interp(t, t[appui], bas[appui])
    sigma = max(1.0, DERIVE_SIGMA_S / pas)
    k = np.arange(-int(3 * sigma), int(3 * sigma) + 1)
    noyau = np.exp(-0.5 * (k / sigma) ** 2)
    noyau /= noyau.sum()
    lisse = np.convolve(np.pad(g, len(k) // 2, mode="edge"), noyau, mode="valid")
    correction = lisse - float(np.median(lisse))
    etendue = float(np.ptp(lisse)) / h
    out.update({"etendue_sur_taille": round(etendue, 5), "correction_max_sur_taille": round(
        float(np.abs(correction).max()) / h, 5)})
    if etendue > CONTACT:
        out.update({"corrigee": True, "correction": correction})
    return out


def _dilater_lisser(besoin: np.ndarray, rayon: int) -> np.ndarray:
    """Enveloppe lisse qui couvre `besoin` (≥ 0) : dilatation (maximum glissant de demi-largeur 2·rayon) puis lissage
    triangulaire de demi-largeur rayon ; la dilatation précède : le résultat couvre le besoin partout."""
    if rayon <= 0 or not np.any(besoin > 0):
        return besoin.copy()
    t_n = len(besoin)
    dil = np.array([besoin[max(0, t - 2 * rayon):t + 2 * rayon + 1].max() for t in range(t_n)])
    noyau = np.concatenate([np.arange(1, rayon + 2), np.arange(rayon, 0, -1)]).astype(np.float64)
    noyau /= noyau.sum()
    lisse = np.convolve(np.pad(dil, rayon, mode="edge"), noyau, mode="valid")
    return np.maximum(lisse, besoin)


def _deux_os(hanche: np.ndarray, cible: np.ndarray, genou_src: np.ndarray, cheville_src: np.ndarray, l1: float,
             l2: float, portee: float, flexion: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Genou et cheville (T, 3) qui amènent la cheville sur `cible`. Rend aussi la distance résiduelle à la cible.

    Le triangle de la SOURCE (hanche, genou, cheville) est d'abord tourné autour de la hanche de l'arc minimal qui
    porte sa cheville vers la cible, puis plié ou déplié dans son propre plan jusqu'à la distance voulue. Une cible
    confondue avec la cheville de la source rend donc la source EXACTEMENT (aucune image sans correction n'est
    touchée — banc du 05/12/2026 : un plan de flexion recalculé basculait au bord du clip, hors de tout appui).
    L'axe du pli est la normale du plan de la source, régularisée par la direction de flexion du membre (`flexion`)
    avec le poids d'un pli de PLI_LISIBLE : un membre presque tendu dont le plan n'est que du bruit plie du côté du
    membre ; l'angle du pli, lui, ne dépend pas de l'axe (aucun basculement quand le pli ne change pas)."""
    tm = _tm()
    d = cible - hanche
    dist = np.linalg.norm(d, axis=1)
    u = d / np.maximum(dist, EPS)[:, None]
    mini = abs(l1 - l2) + 1e-6
    dc = np.clip(dist, mini, max(portee, mini))
    r1 = tm.arc_minimal(cheville_src - hanche, d)
    k_rot = np.einsum("tab,tb->ta", r1, genou_src - hanche)                  # genou de la source, tourné
    c_voulu = np.clip((l1 ** 2 + dc ** 2 - l2 ** 2) / (2.0 * l1 * dc), -1.0, 1.0)
    c_src = np.clip(np.einsum("ti,ti->t", k_rot, u) / max(l1, EPS), -1.0, 1.0)
    delta = np.arccos(c_voulu) - np.arccos(c_src)                              # pli supplémentaire à la hanche
    axe = np.cross(u, k_rot)
    f = flexion - np.einsum("ti,ti->t", flexion, u)[:, None] * u
    f = f / np.maximum(np.linalg.norm(f, axis=1), EPS)[:, None]
    axe = axe + math.sin(math.radians(PLI_LISIBLE)) * l1 * np.cross(u, f)
    axe = axe / np.maximum(np.linalg.norm(axe, axis=1), EPS)[:, None]
    genou = hanche + np.einsum("tab,tb->ta", tm.rotation_axe_angle(axe, delta), k_rot)
    atteinte = hanche + dc[:, None] * u
    vers = atteinte - genou
    cheville = genou + l2 * vers / np.maximum(np.linalg.norm(vers, axis=1), EPS)[:, None]
    return genou, cheville, np.linalg.norm(cible - cheville, axis=1)


def direction_de_flexion(pos: np.ndarray, w: np.ndarray, h: int, k: int, a: int, pied: list[int]) -> np.ndarray:
    """Direction (T, 3, monde) vers laquelle le genou de la chaîne (h, k, a) plie quand l'image ne le dit pas.

    1. Le clip lui-même : la direction du genou hors de la droite hanche-cheville, exprimée dans le repère de la
       hanche et moyennée sur le clip, pondérée par le pli (une image pliée en dit plus qu'une image tendue).
    2. Membre jamais plié dans le clip : le côté vers lequel pointe le pied (ses descendants, à défaut l'axe du
       pied) — un genou plie du côté des orteils (anatomie : Norkin & White 2016). C'est dit dans le rapport."""
    u = pos[:, a] - pos[:, h]
    u = u / np.maximum(np.linalg.norm(u, axis=1), EPS)[:, None]
    p = pos[:, k] - pos[:, h]
    n = p - np.einsum("ti,ti->t", p, u)[:, None] * u
    poids = np.linalg.norm(n, axis=1)
    locale = np.einsum("tba,tb->ta", w[:, h], n)                     # dans le repère de la hanche, pondérée
    somme = locale.sum(axis=0)
    l1 = float(np.linalg.norm(pos[0, k] - pos[0, h]))
    if np.linalg.norm(somme) > math.sin(math.radians(PLI_LISIBLE)) * l1:
        d = somme / np.linalg.norm(somme)
        return np.einsum("tab,b->ta", w[:, h], d)
    if pied:
        vers = pos[:, pied].mean(axis=1) - pos[:, a]
    else:
        vers = np.einsum("tab,b->ta", w[:, a], [0.0, 0.0, 1.0])
    return vers


def nettoyer_appuis(chemin: str | Path, sortie: str | Path) -> dict[str, Any]:
    """Applique la loi du module à un BVH et écrit `sortie`. Rend le rapport (mesures avant/après du même juge).

    Pose des appuis sur le sol essayée dans l'ordre de LISSAGES_CONTACT : la première réparation adoptée par le juge
    est gardée (la plus exacte qui n'ajoute aucun geste) ; sans adoption, le dernier essai est rendu (sans pose :
    seulement relevé hors du sol, la loi d'avant le 06/12/2026). Le rapport liste les essais et leur motif."""
    sortie = Path(sortie)
    essais = []
    rapport: dict[str, Any] = {}
    for lissage in LISSAGES_CONTACT:
        rapport = _nettoyer_une_fois(chemin, sortie, lissage)
        essais.append({"lissage_contact": lissage, "adopte": rapport.get("adopte"), "motif": rapport.get("motif"),
                       "penetration_apres": (rapport.get("apres") or {}).get("penetration_max_sur_taille")})
        if rapport.get("adopte") or not rapport.get("fait"):
            break
    rapport["lissage_contact"] = essais[-1]["lissage_contact"]
    rapport["essais_de_pose"] = essais
    return rapport


def _nettoyer_une_fois(chemin: str | Path, sortie: str | Path, lissage: float | None) -> dict[str, Any]:
    """Un essai de la loi, avec la pose au sol lissée de `lissage` × FONDU_APPUI_S (None : sans pose)."""
    tm, sm, ms = _tm(), _sm(), _ms()
    rapport: dict[str, Any] = {"schema": SCHEMA, "source": str(chemin), "sortie": None, "fait": False,
                               "adopte": False, "motif": None}
    try:
        b = tm.lire_bvh(chemin)
    except (OSError, ValueError) as exc:
        rapport["motif"] = "BVH illisible : %s" % exc
        return rapport
    cin = tm.cinematique_bvh(b)
    pos, w = cin["positions"], cin["rotations"]
    parents = b["parents"]
    pas = float(b["pas_s"])
    t_n = len(pos)
    h = float(np.ptp(cin["positions_repos"] @ HAUT))
    if t_n < 3 or h <= EPS or not pas > 0:
        rapport["motif"] = "clip trop court ou squelette sans étendue"
        return rapport
    avant = sm.mesurer(chemin)
    rapport["avant"] = _resume(avant)
    pos0 = pos
    ap = reperer_appuis(pos, parents, pas, h)
    derive = derive_du_sol(pos, ap["masques"], pas, h)
    rapport["derive_du_sol"] = {k: v for k, v in derive.items() if k != "correction"}
    if derive["corrigee"]:
        # le corps entier coule (ou monte) lentement sous ses appuis : la racine est relevée de cette dérive lente
        # AVANT de verrouiller, sinon les jambes rattrapent un corps qui s'enfonce (banc du 05/12/2026)
        pos = pos - derive["correction"][:, None, None] * HAUT
        ap = reperer_appuis(pos, parents, pas, h)
    masques, sol = ap["masques"], ap["sol"]
    enfants = _enfants(parents)

    def desc(j: int) -> list[int]:
        out, pile = [], list(enfants[j])
        while pile:
            k = pile.pop()
            out.append(k)
            pile.extend(enfants[k])
        return out

    groupes: dict[int, list[int]] = {}
    chaines: dict[int, tuple[int, int, int]] = {}
    sans_chaine = []
    for c in ap["candidates"]:
        if not masques[:, c].any():
            continue
        ch = chaine_d_appui(c, parents, cin["positions_repos"])
        if ch is None:
            sans_chaine.append(b["noms"][c])
            continue
        chaines[ch[2]] = ch
        groupes.setdefault(ch[2], []).append(c)
    # les chaînes ne doivent pas s'emboîter (une main posée et la cheville du même membre : impossible ici, H et K à
    # un enfant) ; deux chevilles qui partagent la même hanche seraient résolues deux fois : la seconde est refusée
    hanches = {}
    for a, (hh, kk, _) in list(chaines.items()):
        if hh in hanches or kk in hanches:
            sans_chaine.append(b["noms"][a])
            del chaines[a]
            del groupes[a]
            continue
        hanches[hh] = hanches[kk] = a
    rapport["sol_m"] = round(sol, 5)
    rapport["appuis"] = {b["noms"][a]: {"chaine": [b["noms"][x] for x in chaines[a]],
                                        "articulations": [b["noms"][c] for c in groupes[a]],
                                        "part_du_temps": round(float(masques[:, groupes[a]].any(1).mean()), 4)}
                         for a in chaines}
    rapport["sans_chaine"] = sorted(set(sans_chaine))
    if not chaines:
        rapport["motif"] = "aucun appui porté par un membre à deux os : rien à verrouiller"
        return rapport
    descendants = {a: desc(a) for a in chaines}
    voulus, verrous = deplacements_voulus(pos, masques, sol, groupes, descendants, pas, h, lissage)
    rapport["verrous"] = len(verrous)
    # portée et descente du bassin
    racine = parents.index(-1)
    besoin = np.zeros(t_n)
    portees = {}
    for a, (hh, kk, _) in chaines.items():
        portee = float(np.linalg.norm(pos[:, a] - pos[:, hh], axis=1).max())
        portees[a] = portee
        v = pos[:, a] + voulus[a] - pos[:, hh]
        dist = np.linalg.norm(v, axis=1)
        hors = dist > portee
        if hors.any():
            ve = v @ HAUT
            disc = ve ** 2 - (dist ** 2 - portee ** 2)
            dy = np.where(disc >= 0, ve + np.sqrt(np.clip(disc, 0, None)), ve)     # ≤ 0 : le bassin descend
            besoin = np.maximum(besoin, np.where(hors, np.clip(-dy, 0.0, None), 0.0))
    descente = np.minimum(_dilater_lisser(besoin, max(1, int(round(FONDU_APPUI_S / pas)))), DESCENTE_MAX * h)
    decalage = -descente[:, None] * HAUT                                          # (T, 3)
    w2 = w.copy()
    residus = {}
    for a, (hh, kk, _) in chaines.items():
        l1 = float(np.linalg.norm(b["decalages"][kk]))
        l2 = float(np.linalg.norm(b["decalages"][a]))
        hanche = pos[:, hh] + decalage
        cible = pos[:, a] + voulus[a]
        flexion = direction_de_flexion(pos, w, hh, kk, a, descendants[a])
        genou, cheville, residu = _deux_os(hanche, cible, pos[:, kk] + decalage, pos[:, a] + decalage, l1, l2,
                                           portees[a], flexion)
        residus[b["noms"][a]] = round(float(residu.max()) / h, 6)
        r1 = tm.arc_minimal(pos[:, kk] - pos[:, hh], genou - hanche)
        w2[:, hh] = r1 @ w[:, hh]
        apres_r1 = np.einsum("tab,tb->ta", r1, pos[:, a] - pos[:, kk])
        r2 = tm.arc_minimal(apres_r1, cheville - genou)
        w2[:, kk] = r2 @ r1 @ w[:, kk]
        # cheville et pied : rotation monde de la source (w2[:, a] = w[:, a] déjà)
    locales = tm.locales_depuis_monde(w2, parents)
    racine_pos = pos[:, racine] + decalage
    nouvelles = ms._fk(b, locales, racine_pos)
    ms.ecrire_bvh(b, locales, racine_pos, sortie)
    apres = sm.mesurer(sortie)
    membres = set()
    for a, (hh, kk, _) in chaines.items():
        membres.update([hh, kk, a] + descendants[a])
    autres = [j for j in range(len(parents)) if j not in membres]
    ecart = np.linalg.norm(nouvelles - pos0, axis=2)
    rapport.update({
        "sortie": str(sortie), "fait": True, "apres": _resume(apres),
        "descente_bassin_max_sur_taille": round(float(descente.max()) / h, 6),
        "residu_max_sur_taille": residus,
        "ecart_hors_membres_max_sur_taille": round(float(ecart[:, autres].max()) / h, 6) if autres else 0.0,
        "ecart_membres_max_sur_taille": round(float(ecart[:, sorted(membres)].max()) / h, 6),
        "rotation_monde_des_pieds_gardee": bool(all(
            np.allclose(tm.cinematique_bvh(tm.lire_bvh(sortie))["rotations"][:, a], w[:, a], atol=1e-4)
            for a in chaines)),
    })
    # pas angulaire de chaque articulation touchée (rotation locale d'une image à la suivante) : avant, après, et où
    loc0 = tm.locales_depuis_monde(w, parents)
    pas_angulaires = {}
    for a, (hh, kk, _) in chaines.items():
        for j in (hh, kk, a):
            r0 = np.swapaxes(loc0[:-1, j], -1, -2) @ loc0[1:, j]
            r1 = np.swapaxes(locales[:-1, j], -1, -2) @ locales[1:, j]
            g0 = np.degrees(tm.angle_de_rotation(r0))
            g1 = np.degrees(tm.angle_de_rotation(r1))
            t = int(np.argmax(g1 - g0))
            pas_angulaires[b["noms"][j]] = {"avant_max_deg": round(float(g0.max()), 2),
                                            "apres_max_deg": round(float(g1.max()), 2),
                                            "hausse_max_deg": round(float((g1 - g0)[t]), 2), "image": t + 1}
    rapport["pas_angulaires"] = pas_angulaires
    r_tous = np.swapaxes(loc0[:-1], -1, -2) @ loc0[1:]
    pas_source_max = float(np.degrees(tm.angle_de_rotation(r_tous)).max())
    rapport["pas_source_max_deg"] = round(pas_source_max, 2)
    francs_avant = {d["type"] for d in avant.get("defauts", []) if d.get("gravite") == "franc"}
    francs_apres = {d["type"] for d in apres.get("defauts", []) if d.get("gravite") == "franc"}
    nouveaux = sorted(francs_apres - francs_avant)
    hyper_avant = len((avant.get("mesures") or {}).get("amplitudes", {}).get("hors_amplitude") or [])
    hyper_apres = len((apres.get("mesures") or {}).get("amplitudes", {}).get("hors_amplitude") or [])
    g0, g1 = rapport["avant"]["glissement_tailles_s"], rapport["apres"]["glissement_tailles_s"]
    if nouveaux:
        rapport["motif"] = "la réparation ajoute un défaut franc : %s" % ", ".join(nouveaux)
    elif max(v["apres_max_deg"] for v in pas_angulaires.values()) > max(pas_source_max + TOLERANCE_PAS_DEG,
                                                                         VITESSE_GESTE_ORDINAIRE * pas):
        # une réparation ne fait jamais tourner une articulation plus vite que la source ne fait tourner la plus
        # rapide des siennes : elle n'ajoute pas de geste que le mouvement n'a pas (banc du 05/12/2026 : genoux de
        # marche passés de 18 à 42° par image à la sortie des verrous, laissés passer par le seul défaut franc)
        pire = max(pas_angulaires.items(), key=lambda kv: kv[1]["apres_max_deg"])
        rapport["motif"] = ("la réparation fait tourner %s de %.1f° en une image (image %d) ; la source ne dépasse "
                            "jamais %.1f° et un geste ordinaire %.1f°" % (pire[0], pire[1]["apres_max_deg"],
                                                                         pire[1]["image"], pas_source_max,
                                                                         VITESSE_GESTE_ORDINAIRE * pas))
    elif hyper_apres > hyper_avant:
        rapport["motif"] = "la réparation plie une charnière à rebours"
    elif g0 is not None and g1 is not None and g1 > g0:
        rapport["motif"] = "le glissement augmente (%.4f → %.4f taille/s)" % (g0, g1)
    else:
        rapport["adopte"] = True
    return rapport


def _resume(m: dict[str, Any]) -> dict[str, Any]:
    me = m.get("mesures") or {}
    sol = me.get("sol") or {}
    tr = me.get("tremblement") or {}
    return {"utilisable": m.get("utilisable"),
            "francs": sorted({d["type"] for d in m.get("defauts", []) if d.get("gravite") == "franc"}),
            "notables": sorted({d["type"] for d in m.get("defauts", []) if d.get("gravite") == "notable"}),
            "glissement_tailles_s": (sol.get("glissement") or {}).get("vitesse_moyenne_tailles_s"),
            "glissement_p95_tailles_s": ((sol.get("glissement") or {}).get("vitesse_tailles_s") or {}).get("p95"),
            "penetration_max_sur_taille": (sol.get("penetration") or {}).get("max_sur_taille"),
            "tremblement": tr.get("part_au_dessus_de_6hz"),
            "saut_max_deg": (me.get("sauts") or {}).get("angle_max_deg"),
            "hors_amplitude": [c["articulation"] for c in (me.get("amplitudes") or {}).get("hors_amplitude") or []]}


SUFFIXE_CONVENTION_DE_COMPARAISON = "_rotations_t.bvh"   # nom que mouvement_source donne à la convention transposée


def banc(dossier: str | Path, sortie: str | Path) -> dict[str, Any]:
    """Tous les BVH d'un dossier (récursif) : rapport par fichier et bilan avant → après."""
    dossier, sortie = Path(dossier), Path(sortie)
    lignes = []
    for f in sorted(dossier.rglob("*.bvh")):
        if sortie in f.parents:
            continue
        if f.name.endswith(SUFFIXE_CONVENTION_DE_COMPARAISON):
            # mouvement_source écrit les rotations d'un générateur dans les deux conventions de matrice et n'en garde
            # qu'une (choisir_convention_rotations) : l'autre n'est pas un candidat, elle n'entre pas au banc
            continue
        cible = sortie / (f.relative_to(dossier).with_suffix("").as_posix().replace("/", "__") + "_appuis.bvh")
        try:
            r = nettoyer_appuis(f, cible)
        except Exception as exc:  # noqa: BLE001 - un fichier en panne est dit, le banc continue
            r = {"source": str(f), "fait": False, "motif": "%s: %s" % (type(exc).__name__, exc)}
        lignes.append(r)
    faits = [r for r in lignes if r.get("fait")]

    def med(cle: str, quand: str) -> float | None:
        v = [r[quand][cle] for r in faits if r[quand].get(cle) is not None]
        return round(float(np.median(v)), 5) if v else None

    bilan = {"schema": SCHEMA + ".banc", "dossier": str(dossier), "fichiers": len(lignes), "faits": len(faits),
             "adoptes": sum(1 for r in faits if r.get("adopte")),
             "glissement_median_tailles_s": {"avant": med("glissement_tailles_s", "avant"),
                                             "apres": med("glissement_tailles_s", "apres")},
             "glissement_p95_median_tailles_s": {"avant": med("glissement_p95_tailles_s", "avant"),
                                                 "apres": med("glissement_p95_tailles_s", "apres")},
             "penetration_mediane_sur_taille": {"avant": med("penetration_max_sur_taille", "avant"),
                                                "apres": med("penetration_max_sur_taille", "apres")},
             "refus": [{"source": r["source"], "motif": r.get("motif")} for r in lignes if not r.get("adopte")],
             "fichiers_detail": lignes}
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / "bilan.json").write_text(json.dumps(bilan, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    return bilan


def main(arguments: list[str] | None = None) -> int:
    import argparse
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("source", nargs="?")
    p.add_argument("sortie", nargs="?")
    p.add_argument("--rapport")
    p.add_argument("--banc")
    p.add_argument("--dossier-sortie")
    a = p.parse_args(arguments)
    if a.banc:
        b = banc(a.banc, a.dossier_sortie or Path(a.banc) / "appuis")
        print(json.dumps({k: v for k, v in b.items() if k not in ("fichiers_detail", "refus")}, ensure_ascii=False,
                         indent=1))
        return 0
    if not (a.source and a.sortie):
        p.error("SOURCE et SORTIE, ou --banc")
    r = nettoyer_appuis(a.source, a.sortie)
    texte = json.dumps(r, ensure_ascii=False, indent=1, default=float)
    if a.rapport:
        Path(a.rapport).write_text(texte, encoding="utf-8")
    print(texte)
    return 0 if r.get("fait") else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
