"""Physique secondaire d'un GLB skinné : chaînes d'os pour les parties libres, simulées et cuites dans le clip.

Décision du 20/11/2026 : un rig complet comprend la physique secondaire. Le défaut corrigé (banc du 21/11/2026,
escrimeuse animée) : une cape SOUDÉE aux deux bras par les poids de peau, qui suit les bras comme une manche ;
aucune étape ne produisait de mouvement secondaire, et l'exigence `physique_secondaire` n'avait aucun contrôle.

La loi, sans rien savoir du sujet ni d'un nom d'os :

1. **Parties libres.** Trouvées par `juge_3d.secondaire.parties_libres` (détour le long de la surface : un pan
   qui ne rejoint le squelette qu'en remontant jusqu'à son attache), la même définition que l'instrument qui le
   jugera. Une livraison sans partie libre le dit et n'est pas touchée.
2. **Supports.** L'attache d'une partie est découpée en racines espacées d'un pas Δ = étendue / `SEGMENTS`
   (tirage du point le plus éloigné, au plus `CHAINES_MAX`). Une racine ne porte une chaîne que si elle est un
   SUPPORT : au-dessus du centre de masse de la partie (équilibre d'un corps suspendu : son centre de masse est
   sous son point de suspension). Une racine plus basse est un contact, que la collision traite.
3. **Chaînes.** Chaque sommet de la partie va à la chaîne de la racine la plus proche le long de la surface
   (Dijkstra multi-source). Le long de chaque chaîne, la distance géodésique à sa racine g_c est découpée en
   anneaux de largeur Δ ; l'articulation k est le centre (pondéré par l'aire) de l'anneau g_c ≈ k·Δ. L'os k va
   de l'articulation k à k + 1 ; la racine est rangée sous l'os du corps qui porte le plus de poids sur sa part
   d'attache (la surface vue qui la borde garde ainsi le même porteur des deux côtés du raccord).
4. **Poids recalculés pour la partie, lisses le long de la surface.** Pour un sommet de coordonnée s = g_c/Δ, les
   os de sa chaîne reçoivent des fonctions chapeau centrées au milieu de chaque os (deux os voisins au plus) ; la
   chaîne voisine la plus proche le long de la surface prend une part qui décroît de ½ (à égale distance) à 0
   (une racine plus loin) ; le raccord à l'attache est progressif : λ = lissé(g/Δ) passe de 0 à 1 sur le premier
   segment, le reste allant aux poids de l'attache la plus proche (et non aux poids d'origine du pan, qui sont
   le défaut corrigé). Quatre influences gardées, diminuées de la cinquième (aucune marche), normées à 1.
5. **Simulation par dynamique à positions (XPBD, Macklin et al. 2016 ; petits pas, Macklin et al. 2019).** Une
   particule par articulation ; les racines suivent l'os porteur animé. Gravité g₀ ; inextensibilité le long
   des chaînes et entre chaînes voisines (même anneau) ; flexion vers la forme de repos portée par le segment
   précédent, de souplesse α = ℓ³/B où B = (m/ℓ)·g·c³ (longueur de flexion de Peirce c de la matière) ; traînée
   de l'air ½·ρ_air·C_x·A·|v⊥|·v⊥ sur la vitesse normale au fil ; collisions avec des capsules du corps (un
   segment par os du corps, rayon MESURÉ : distance médiane des sommets vus qu'il porte), jamais au-delà de la
   distance de repos d'une particule à la capsule (une cape posée sur le dos n'est pas repoussée). Le clip est
   précédé de `PRE_ROULEMENT_S` secondes figées sur sa première pose, pour que le drapé s'y pose.
6. **Cuisson.** Rotation de chaque os par image : l'arc le plus court qui porte la direction de repos (tournée
   par l'os parent) sur la direction simulée, sans torsion ajoutée ; translation locale exacte. Les pistes
   (translation, rotation, LINEAR) sont ajoutées à l'animation simulée ; les nœuds ajoutés portent
   `extras.aurora_secondaire`. Une livraison statique reçoit le drapé au repos sous gravité dans la pose de repos
   de ses nœuds.
7. **Jugement avant / après** par `juge_3d.secondaire` (et, en contrôle complet, `juge_3d.rig` et
   `juge_3d.mouvement`). Le fichier n'est remplacé que si la partie ne suit plus rigidement un membre éloigné
   plus qu'avant, ne pénètre pas davantage le corps, ne s'étire pas davantage, ne tremble pas et n'est pas tenue
   au-dessus de son attache contre la gravité plus qu'avant (ajout du 06/12/2026) ; sinon il est
   gardé tel quel, et le rapport dit pourquoi.

Matières (la lecture de la demande les donne ; à défaut, la forme mesurée : une feuille est un tissu, une mèche des
cheveux) — chaque valeur porte son origine dans `MATIERES`.

    python physique_secondaire.py ENTREE.glb [--sortie SORTIE.glb] [--matiere tissu|cheveux|chair]
                                             [--controle-complet]
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d.secondaire import SEGMENTS

SCHEMA = "aurora.physique-secondaire.v1"

# Définitions et constantes physiques.
GRAVITE = 9.80665                 # m/s², pesanteur normale (3ᵉ CGPM, 1901)
RHO_AIR = 1.204                   # kg/m³, air sec à 20 °C sous 101 325 Pa
CX_PLAQUE = 1.17                  # traînée d'une plaque plane normale à l'écoulement (Hoerner, Fluid-Dynamic Drag,
#                                   1965, ch. 3) ; un fil de cheveux (cylindre, Re 10³–10⁵) vaut 1,2 : même ordre
CHAINES_MAX = 16                  # chaînes par partie au plus (budget : 16 × 7 articulations par partie)
SOUS_PAS = 16                     # sous-pas par image (petits pas XPBD : une itération par sous-pas)
PRE_ROULEMENT_S = 2.0             # secondes figées sur la première pose : la période d'un pendule d'un mètre
DRAPE_S = 4.0                     # durée du drapé d'une livraison statique (deux périodes d'un pendule d'un mètre)
COS_LATERAL_MAX = 0.9             # repère de nappe : voisin latéral à plus de ~26° du fil (sinon repère dégénéré)
VOIE = "nappe"                    # voie par défaut : "nappe" (physique_nappe.py) ou "chaines"
BALAYAGE_DES_HYPOTHESES = True     # voie nappe : toutes les hypothèses essayées, chaque partie garde la meilleure acceptée
#   Banc distant du 06/12/2026 (escrimeuse qui salue puis se met en garde) : toutes les variantes « chaines » sont
#   refusées par le juge (cape p99 1,06 → 2,8 et 3,2) ; la nappe est adoptée (p99 0,72, pénétration 0,27 → 0,01).
MASSE_MIN_RELATIVE = 1e-3         # une particule a au moins ce rapport de la masse moyenne (anneau vide)

MATIERES: dict[str, dict[str, Any]] = {
    "tissu": {
        "longueur_de_flexion": 0.025,
        "masse_surfacique": 0.25,
        "allongement_admissible": 0.05,
        "origine": "longueur de flexion de Peirce 2,5 cm (Peirce 1930 ; essai en porte-à-faux ASTM D1388 : 1 à "
                   "5 cm pour les tissus d'habillement) ; 250 g/m² (grammage d'un drap de laine, ISO 3801 : "
                   "200–300 g/m²) ; allongement 5 % (ordre de grandeur de l'allongement d'un tissu tissé sous "
                   "charge d'essai KES-F, 2 à 8 %)",
    },
    "cheveux": {
        "longueur_de_flexion": 0.044,
        "masse_surfacique": 0.40,
        "allongement_admissible": 0.02,
        "origine": "fibre de kératine (Robbins, Chemical and Physical Behavior of Human Hair) : E ≈ 3,5 GPa, "
                   "ρ = 1 300 kg/m³, diamètre 70 µm → c = (E·I/(ρ·g·S))^⅓ = 4,4 cm ; domaine hookéen jusqu'à "
                   "2 % d'allongement ; 0,40 kg/m² : 10⁵ fibres (0,5 kg par mètre de chevelure) sur la largeur "
                   "projetée mesurée de la chevelure du banc (1,2 m, 22/11/2026)",
    },
    "chair": {
        "module": 2.0e4,
        "masse_volumique": 1050.0,
        "allongement_admissible": 0.30,
        "origine": "tissu mou sous-cutané : E de l'ordre de 10 à 30 kPa en indentation (valeur médiane retenue, "
                   "NON étalonnée ici) ; ρ = 1 050 kg/m³ (tissus mous, ICRP 23) ; c d'une tige de diamètre h : "
                   "c³ = E·h²/(16·ρ·g), h = largeur/π (une partie fermée : aire/longueur = circonférence) ; "
                   "allongement de la peau dans le domaine physiologique : 30 %",
    },
}
FORME_VERS_MATIERE = {"feuille": "tissu", "meche": "cheveux"}


def _r(v: Any, chiffres: int = 6) -> Any:
    if v is None:
        return None
    v = float(v)
    return round(v, chiffres) if math.isfinite(v) else None


def _lisse(t: np.ndarray) -> np.ndarray:
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def parametres_matiere(nom: str, partie: dict[str, Any]) -> dict[str, Any]:
    """Longueur de flexion, masse surfacique et allongement admissible d'une matière pour une partie."""
    m = MATIERES[nom]
    if nom == "chair":
        h = max(partie["largeur"] / math.pi, 1e-6)
        c = (m["module"] * h * h / (16.0 * m["masse_volumique"] * GRAVITE)) ** (1.0 / 3.0)
        return {"matiere": nom, "longueur_de_flexion": c, "masse_surfacique": m["masse_volumique"] * math.pi * h / 4.0,
                "allongement_admissible": m["allongement_admissible"], "origine": m["origine"]}
    return {"matiere": nom, "longueur_de_flexion": m["longueur_de_flexion"], "masse_surfacique": m["masse_surfacique"],
            "allongement_admissible": m["allongement_admissible"], "origine": m["origine"]}


# --------------------------------------------------------------------------- rotations

def arc_le_plus_court(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Rotations (n, 3, 3) qui portent les directions a sur b par le plus petit angle (aucune torsion)."""
    a = a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-30)
    b = b / np.maximum(np.linalg.norm(b, axis=-1, keepdims=True), 1e-30)
    v = np.cross(a, b)
    c = np.einsum("ij,ij->i", a, b)
    k = np.zeros((len(a), 3, 3))
    k[:, 0, 1], k[:, 0, 2], k[:, 1, 2] = -v[:, 2], v[:, 1], -v[:, 0]
    k[:, 1, 0], k[:, 2, 0], k[:, 2, 1] = v[:, 2], -v[:, 1], v[:, 0]
    oppose = c < -1.0 + 1e-9
    facteur = np.where(oppose, 0.0, 1.0 / np.maximum(1.0 + c, 1e-30))
    r = np.eye(3)[None] + k + np.einsum("nij,njk->nik", k, k) * facteur[:, None, None]
    if oppose.any():
        # Demi-tour autour d'un axe perpendiculaire à a (le moins aligné des axes du repère).
        for i in np.flatnonzero(oppose):
            axe = np.eye(3)[int(np.argmin(np.abs(a[i])))]
            u = np.cross(a[i], axe)
            u /= np.linalg.norm(u)
            r[i] = 2.0 * np.outer(u, u) - np.eye(3)
    return r


def orthonormer(m: np.ndarray) -> np.ndarray:
    """Rotation la plus proche (décomposition polaire) de matrices (..., 3, 3)."""
    u, _, vt = np.linalg.svd(m)
    d = np.sign(np.linalg.det(u @ vt))
    u[..., :, 2] *= d[..., None]
    return u @ vt


# --------------------------------------------------------------------------- chaînes et poids

def construire_chaines(peau: dict[str, Any], partie: dict[str, Any], rang: int) -> dict[str, Any]:
    """Racines, chaînes d'articulations (positions de liaison) et poids des sommets de la partie."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra

    from juge_3d import secondaire

    s, aire = peau["sommets"], peau["aire"]
    v, att = partie["sommets"], partie["attache"]
    delta = partie["etendue"] / SEGMENTS
    plancher = 1e-12 * peau["diag"]
    # Racines : tirage du point le plus éloigné sur l'attache, au pas Δ (au plus CHAINES_MAX).
    pa = s[att]
    racines = [int(np.argmax(pa[:, 1]))]
    d = np.linalg.norm(pa - pa[racines[0]], axis=1)
    # Pas latéral : la résolution suit la LARGEUR de la partie, pas la longueur de sa couture. Des chaînes posées au
    # pas Δ sur la couture s'écartent en éventail jusqu'à l'ourlet ; entre deux chaînes, les sommets sont posés le
    # long d'une corde droite qui traverse le corps (mesuré le 05/12/2026 sur la cape de l'escrimeuse : couture de
    # 0,53 m, ourlet de 2,1 m, 4 chaînes, ~0,5 m entre deux chaînes à l'ourlet). Racines resserrées dans le rapport
    # couture/largeur, pour qu'à l'ourlet l'écart reste près de Δ (au plus CHAINES_MAX chaînes).
    couture = float(partie.get("diametre_attache") or 0.0)
    largeur = float(partie.get("largeur") or 0.0)
    pas_lateral = delta * (min(1.0, couture / largeur) if couture > 0.0 and largeur > 0.0 else 1.0)
    while len(racines) < CHAINES_MAX and d.max() > pas_lateral:
        racines.append(int(np.argmax(d)))
        d = np.minimum(d, np.linalg.norm(pa - pa[racines[-1]], axis=1))
    if d.max() > pas_lateral:
        pas_lateral = float(d.max())
    groupe = np.argmin(np.linalg.norm(pa[:, None] - pa[racines][None], axis=-1), axis=1)
    # Supports : groupes d'attache au-dessus du centre de masse de la partie.
    centre_y = float(np.average(s[v, 1], weights=np.maximum(aire[v], plancher)))
    hauteur = np.array([float(np.average(pa[groupe == k, 1], weights=np.maximum(aire[att][groupe == k], plancher)))
                        for k in range(len(racines))])
    support = hauteur >= centre_y
    if not support.any():
        support[int(np.argmax(hauteur))] = True
    supports = np.flatnonzero(support)

    # Graphe de la région (partie + attache), sommets locaux : 0..nv-1 partie, nv.. attache.
    region = np.concatenate([v, att])
    local = np.full(len(s), -1, dtype=np.int64)
    local[region] = np.arange(len(region))
    a, longueur = peau["aretes"], peau["longueur"]
    garde = (local[a[:, 0]] >= 0) & (local[a[:, 1]] >= 0)
    la, lb = local[a[garde, 0]], local[a[garde, 1]]
    lw = np.maximum(longueur[garde], plancher)
    graphe = coo_matrix((np.concatenate([lw, lw]), (np.concatenate([la, lb]), np.concatenate([lb, la]))),
                        shape=(len(region), len(region))).tocsr()
    nv = len(v)
    sources_support = [nv + np.flatnonzero(groupe == k) for k in supports]
    g_chaine = np.full((len(supports), len(region)), np.inf)
    for c, src in enumerate(sources_support):
        g_chaine[c] = dijkstra(graphe, directed=False, indices=src, min_only=True)
    g_chaine = g_chaine[:, :nv]
    atteint = np.isfinite(g_chaine).any(axis=0)
    g_chaine = np.where(np.isfinite(g_chaine), g_chaine, 1e30)
    ordre = np.argsort(g_chaine, axis=0)
    c1 = ordre[0]
    c2 = ordre[1] if len(supports) > 1 else ordre[0]
    g1 = g_chaine[c1, np.arange(nv)]
    g2 = g_chaine[c2, np.arange(nv)]
    # Support le plus proche le long de la surface (pour le raccord des poids). Seuls les SUPPORTS raccordent :
    # une attache plus basse que le centre de masse est un contact (la collision le traite) ; y raccorder les
    # poids ferait encore porter la partie par le membre qu'elle touche, ce qui est le défaut corrigé.
    tous_supports = np.concatenate(sources_support)
    _, _, source = dijkstra(graphe, directed=False, indices=tous_supports, min_only=True,
                            return_predecessors=True)
    attache_proche = region[np.where(source[:nv] >= 0, source[:nv], tous_supports[0])]

    # Articulations de chaque chaîne : centres des anneaux g_c ≈ k·Δ (racine : centre de son groupe d'attache).
    chaines = []
    for c, k_groupe in enumerate(supports):
        membres = np.flatnonzero((c1 == c) & atteint)
        pts_att = np.flatnonzero(groupe == k_groupe)
        w_att = np.maximum(aire[att[pts_att]], plancher)
        positions = [np.average(pa[pts_att], axis=0, weights=w_att)]
        aires = [0.0]
        niveau = g1[membres] / delta
        k = 1
        while True:
            anneau = membres[np.abs(niveau - k) <= 0.5]
            if len(anneau) == 0:
                break
            positions.append(np.average(s[v[anneau]], axis=0, weights=np.maximum(aire[v[anneau]], plancher)))
            aires.append(float(aire[v[anneau]].sum()))
            k += 1
        if len(positions) < 2:
            continue
        # Porteur : l'os du corps qui portait le plus la PARTIE au pied de la chaîne (premier anneau, g ≤ Δ), à
        # défaut le groupe d'attache. L'attache est la surface voisine touchée, pas forcément ce qui tient la
        # partie : une mèche posée sur l'épaule touche l'épaule mais pend de la tête (mesuré le 05/12/2026 sur
        # l'escrimeuse : attache sur l'épaule, 315 sommets sur 315 portés par la tête ; chaîne portée par l'épaule,
        # étirement p99 0,07 → 2,2 quand la tête s'incline).
        pied = v[membres[g1[membres] <= delta]]
        source_porteur = pied if len(pied) else att[pts_att]
        poids_source = np.maximum(aire[source_porteur], plancher)
        jj, ww = peau["j"][source_porteur], peau["w"][source_porteur] * poids_source[:, None]
        total = np.bincount(jj.reshape(-1), weights=ww.reshape(-1), minlength=len(peau["articulations"]))
        chaines.append({"support": int(c), "positions": np.array(positions), "aires": np.array(aires),
                        "porteur": int(np.argmax(total)), "sommets": int(len(membres))})
    if not chaines:
        return {"chaines": [], "motif": "aucune chaîne d'au moins deux articulations"}
    # Une partie dont les poids d'origine mêlent deux membres éloignés (une cape tenue par les deux bras) ne
    # peut être portée rigidement par chacun d'eux : ses supports sont portés par l'ancêtre commun le plus
    # proche de leurs porteurs (ce qui tient la partie entière : le buste pour une cape sur les deux bras).
    porteur_commun = None
    if partie.get("part_membres_eloignes", 0.0) > secondaire.MELANGE_SUSPECT:
        commun = secondaire.ancetre_commun([ch["porteur"] for ch in chaines], peau["parent"])
        if commun >= 0:
            porteur_commun = int(commun)
            for ch in chaines:
                ch["porteur"] = porteur_commun
    # Renumérotation des supports qui portent une chaîne.
    garde_c = {ch["support"]: i for i, ch in enumerate(chaines)}

    # Voisinage des chaînes : leurs sommets partagent une arête.
    voisins: set[tuple[int, int]] = set()
    ca, cb = c1[la[(la < nv) & (lb < nv)]], c1[lb[(la < nv) & (lb < nv)]]
    for x, y in set(zip(ca.tolist(), cb.tolist())):
        if x != y and x in garde_c and y in garde_c:
            voisins.add((min(garde_c[x], garde_c[y]), max(garde_c[x], garde_c[y])))

    # Poids : chapeaux le long de la chaîne, part de la chaîne voisine, raccord à l'attache.
    candidats_os: list[np.ndarray] = []
    candidats_w: list[np.ndarray] = []
    lam = _lisse(np.where(atteint, g1, partie["g"]) / delta)
    alpha2 = np.where(c2 != c1, 0.5 * (1.0 - _lisse((g2 - g1) / pas_lateral)), 0.0)
    for chaine_c, part in ((c1, 1.0 - alpha2), (c2, alpha2)):
        gc = g_chaine[chaine_c, np.arange(nv)]
        idx_chaine = np.array([garde_c.get(int(c), -1) for c in range(len(supports))])[chaine_c]
        longueurs = np.array([len(ch["positions"]) - 1 for ch in chaines])
        nb_os = np.where(idx_chaine >= 0, longueurs[np.maximum(idx_chaine, 0)], 0)
        s_coord = gc / delta
        # Deux os voisins au plus : celui qui contient s (centre k + ½) et son voisin.
        k0 = np.clip(np.floor(s_coord - 0.5), 0, np.maximum(nb_os - 1, 0)).astype(np.int64)
        k1 = np.minimum(k0 + 1, np.maximum(nb_os - 1, 0))
        t = np.clip(s_coord - 0.5 - k0, 0.0, 1.0)
        t = np.where(k1 == k0, 0.0, t)
        for kk, ww in ((k0, 1.0 - t), (k1, t)):
            candidats_os.append(np.stack([idx_chaine, kk], axis=1))
            candidats_w.append(np.where(idx_chaine >= 0, ww * part * lam, 0.0))
    # Os de chaîne → indice global provisoire (après les articulations existantes).
    debut = np.cumsum([0] + [len(ch["positions"]) - 1 for ch in chaines])
    nj = len(peau["articulations"])
    colonnes_os = [np.where(o[:, 0] >= 0, nj + debut[np.maximum(o[:, 0], 0)] + o[:, 1], 0) for o in candidats_os]
    j_att, w_att_v = peau["j"][attache_proche], peau["w"][attache_proche] * (1.0 - lam)[:, None]
    # Le raccord (1 − λ) va à l'os qui porte la RACINE de la chaîne du sommet, pas aux poids d'origine de
    # l'attache : la racine est fixée à son porteur, un raccord sur d'autres os s'ouvre dès qu'ils divergent.
    # Mesuré le 05/12/2026 sur l'escrimeuse (salue puis se met en garde) : cape à racines sur le buste et raccord
    # sur les deux bras, la bande s'ouvrait entre eux (étirement p99 1,71 → 1,26 avec ce raccord) ; mèches à
    # raccord tête/cou/épaule et racine sur un seul os, même défaut. Sommet non atteint par une chaîne : poids
    # d'origine de son attache.
    idx_c1 = np.array([garde_c.get(int(c), -1) for c in range(len(supports))])[c1]
    porte = atteint & (idx_c1 >= 0)
    porteur_racine = np.array([ch["porteur"] for ch in chaines])[np.maximum(idx_c1, 0)]
    j_att = np.where(porte[:, None], 0, j_att)
    j_att[porte, 0] = porteur_racine[porte]
    w_att_v = np.where(porte[:, None], 0.0, w_att_v)
    w_att_v[porte, 0] = (1.0 - lam)[porte]
    tous_os = np.concatenate([np.stack(colonnes_os, axis=1), j_att], axis=1)
    tous_w = np.concatenate([np.stack(candidats_w, axis=1), w_att_v], axis=1)
    # Somme des doublons, puis quatre plus forts diminués du cinquième.
    os_final, w_final = _quatre_influences(tous_os, tous_w)
    return {"chaines": chaines, "voisins": sorted(voisins), "delta": delta, "pas_lateral": pas_lateral,
            "racines": len(racines), "supports": int(len(supports)), "os": os_final, "poids": w_final,
            "sommets": v, "non_atteints": int((~atteint).sum()), "rang": rang, "porteur_commun": porteur_commun}


def _quatre_influences(os_: np.ndarray, w: np.ndarray, n: int = 4) -> tuple[np.ndarray, np.ndarray]:
    """Somme les influences d'un même os, garde les n plus fortes diminuées de la (n+1)-ième, norme à 1."""
    ordre = np.argsort(os_, axis=1, kind="stable")
    o = np.take_along_axis(os_, ordre, axis=1)
    p = np.take_along_axis(w, ordre, axis=1)
    for col in range(1, o.shape[1]):
        meme = o[:, col] == o[:, col - 1]
        p[meme, col] += p[meme, col - 1]
        p[meme, col - 1] = 0.0
    tri = np.argsort(-p, axis=1, kind="stable")
    o = np.take_along_axis(o, tri, axis=1)
    p = np.take_along_axis(p, tri, axis=1)
    cinquieme = p[:, n] if p.shape[1] > n else np.zeros(len(p))
    p = np.maximum(p[:, :n] - cinquieme[:, None], 0.0)
    o = o[:, :n]
    somme = p.sum(axis=1, keepdims=True)
    vide = somme[:, 0] <= 0
    p = np.where(vide[:, None], np.eye(n)[0][None], p / np.where(somme > 0, somme, 1.0))
    return o, p


# --------------------------------------------------------------------------- simulation

class Systeme:
    """Particules, contraintes et capsules d'une simulation XPBD de chaînes (toutes parties confondues)."""

    def __init__(self) -> None:
        self.repos: list[np.ndarray] = []      # positions de liaison des particules
        self.masse: list[float] = []
        self.precedent: list[int] = []         # particule précédente sur la chaîne (−1 : racine)
        self.porteur: list[int] = []           # os porteur (racines) ; −1 sinon
        self.rho_surf: list[float] = []        # masse surfacique (traînée)
        self.c_flexion: list[float] = []       # longueur de flexion
        self.distances: list[tuple[int, int]] = []
        self.laterales: list[tuple[int, int]] = []   # liens entre chaînes voisines d'un même pan (même anneau)

    def ajouter_chaine(self, positions: np.ndarray, aires: np.ndarray, porteur: int, matiere: dict[str, Any]
                       ) -> list[int]:
        indices = []
        moyenne = float(np.mean(aires[1:])) if len(aires) > 1 else 1.0
        for k, p in enumerate(positions):
            i = len(self.repos)
            self.repos.append(np.asarray(p, dtype=np.float64))
            # Une seule face : la surface d'un pan fermé compte ses deux faces.
            self.masse.append(max(aires[k], MASSE_MIN_RELATIVE * moyenne) * 0.5 * matiere["masse_surfacique"])
            self.precedent.append(indices[-1] if k else -1)
            self.porteur.append(porteur if k == 0 else -1)
            self.rho_surf.append(matiere["masse_surfacique"])
            self.c_flexion.append(matiere["longueur_de_flexion"])
            if k:
                self.distances.append((indices[-1], i))
            indices.append(i)
        return indices

    def figer(self) -> None:
        self.repos = np.array(self.repos)
        self.masse = np.array(self.masse)
        self.precedent = np.array(self.precedent, dtype=np.int64)
        self.porteur = np.array(self.porteur, dtype=np.int64)
        self.rho_surf = np.array(self.rho_surf)
        self.c_flexion = np.array(self.c_flexion)
        paires = np.array(self.distances, dtype=np.int64).reshape(-1, 2)
        self.paires = paires
        self.longueur_repos = np.linalg.norm(self.repos[paires[:, 0]] - self.repos[paires[:, 1]], axis=1)
        self.couleurs = _colorier(paires, len(self.repos))
        self.racine = self.precedent < 0
        self.w_inv = np.where(self.racine, 0.0, 1.0 / self.masse)
        # Niveaux le long des chaînes (pour les repères et la flexion), du haut vers le bas.
        niveau = np.zeros(len(self.repos), dtype=np.int64)
        for i in range(len(self.repos)):
            if self.precedent[i] >= 0:
                niveau[i] = niveau[self.precedent[i]] + 1
        self.niveau = niveau
        self.par_niveau = [np.flatnonzero(niveau == k) for k in range(1, int(niveau.max()) + 1)]
        self.d_repos = np.where(self.racine[:, None], 0.0,
                                self.repos - self.repos[np.maximum(self.precedent, 0)])
        ell = np.linalg.norm(self.d_repos, axis=1)
        self.ell = np.where(self.racine, 1.0, np.maximum(ell, 1e-9))
        # Flexion : souplesse α = ℓ³/B, B = (m/ℓ)·g·c³ (rigidité de flexion de la bande que porte la particule).
        b = (self.masse / self.ell) * GRAVITE * self.c_flexion ** 3
        self.souplesse_flexion = np.where(self.racine, 0.0, self.ell ** 3 / np.maximum(b, 1e-30))
        # Voisin latéral de chaque particule pour le repère de nappe (voir `mondes_des_os`) : parmi ses voisines
        # du même anneau sur les chaînes voisines, celle dont la direction de repos est la plus perpendiculaire
        # au segment qui part de la particule ; −1 sans voisine, bout de chaîne, ou direction presque parallèle.
        n = len(self.repos)
        self.suivant = np.full(n, -1, dtype=np.int64)
        for i, p in enumerate(self.precedent):
            if p >= 0:
                self.suivant[p] = i
        self.voisin_lateral = np.full(n, -1, dtype=np.int64)
        meilleur = np.full(n, COS_LATERAL_MAX)
        for a, b in getattr(self, "laterales", []):
            for i, j in ((a, b), (b, a)):
                if self.suivant[i] < 0:
                    continue
                t = self.repos[self.suivant[i]] - self.repos[i]
                d = self.repos[j] - self.repos[i]
                c = abs(float(t @ d)) / max(float(np.linalg.norm(t) * np.linalg.norm(d)), 1e-30)
                if c < meilleur[i]:
                    meilleur[i], self.voisin_lateral[i] = c, j


def _colorier(paires: np.ndarray, n: int) -> list[np.ndarray]:
    """Coloration gloutonne des contraintes : deux contraintes d'une même couleur ne partagent aucune particule
    (Gauss-Seidel vectorisé couleur par couleur)."""
    couleur = np.full(len(paires), -1, dtype=np.int64)
    pris: list[set[int]] = [set() for _ in range(n)]
    for e, (a, b) in enumerate(paires.tolist()):
        c = 0
        while c in pris[a] or c in pris[b]:
            c += 1
        couleur[e] = c
        pris[a].add(c)
        pris[b].add(c)
    return [np.flatnonzero(couleur == c) for c in range(int(couleur.max()) + 1)] if len(paires) else []


def _projeter_distances(x: np.ndarray, w: np.ndarray, paires: np.ndarray, l0: np.ndarray,
                        couleurs: list[np.ndarray]) -> None:
    for sel in couleurs:
        a, b = paires[sel, 0], paires[sel, 1]
        d = x[b] - x[a]
        l = np.linalg.norm(d, axis=1)
        somme = w[a] + w[b]
        ok = (l > 1e-12) & (somme > 0)
        corr = np.where(ok, (l - l0[sel]) / np.where(ok, somme * l, 1.0), 0.0)[:, None] * d
        x[a] += w[a][:, None] * corr
        x[b] -= w[b][:, None] * corr


def _reperes(systeme: Systeme, x: np.ndarray, r_porteur: np.ndarray) -> np.ndarray:
    """Rotation du segment qui arrive à chaque particule (racine : rotation de son os porteur), sans torsion
    ajoutée : arc le plus court depuis la direction de repos tournée par le segment précédent."""
    r = np.empty((len(x), 3, 3))
    r[systeme.racine] = r_porteur
    for niveau in systeme.par_niveau:
        p = systeme.precedent[niveau]
        attendu = np.einsum("nij,nj->ni", r[p], systeme.d_repos[niveau])
        r[niveau] = arc_le_plus_court(attendu, x[niveau] - x[p]) @ r[p]
    return r


def simuler(systeme: Systeme, k_porteurs: np.ndarray, caps: dict[str, np.ndarray] | None, h: float,
            pre_roulement: int) -> np.ndarray:
    """Positions des particules à chaque instant d'échantillonnage.

    `k_porteurs` : (T_sous, n_racines, 4, 4) matrices de peau des os porteurs à chaque sous-pas (le premier
    instant répété `pre_roulement` fois en tête) ; `caps` : extrémités (T_sous, c, 3) et rayons effectifs
    (n_particules, c) ; h : durée d'un sous-pas. Rend (T_sous − pre_roulement) // SOUS_PAS + 1 instants.
    """
    racines = np.flatnonzero(systeme.racine)
    rep = systeme.repos

    def pose_racines(t: int) -> tuple[np.ndarray, np.ndarray]:
        k = k_porteurs[t]
        pos = np.einsum("nij,nj->ni", k[:, :3, :3], rep[racines]) + k[:, :3, 3]
        return pos, orthonormer(k[:, :3, :3])

    # État initial : chaque chaîne portée rigidement par son os porteur.
    pos0, rot0 = pose_racines(0)
    x = np.empty_like(rep)
    x[racines] = pos0
    racine_de = np.empty(len(rep), dtype=np.int64)
    rang_racine = {int(i): k for k, i in enumerate(racines)}
    for i in range(len(rep)):
        a = i
        while systeme.precedent[a] >= 0:
            a = systeme.precedent[a]
        racine_de[i] = rang_racine[a]
    k0 = k_porteurs[0][racine_de]
    x = np.einsum("nij,nj->ni", k0[:, :3, :3], rep) + k0[:, :3, 3]
    v = np.zeros_like(x)
    w = systeme.w_inv
    g = np.array([0.0, -GRAVITE, 0.0])
    kappa = 0.5 * RHO_AIR * CX_PLAQUE / systeme.rho_surf
    alpha_flex = systeme.souplesse_flexion / (h * h)
    sorties = []
    total = len(k_porteurs)
    for t in range(total):
        pos, rot = pose_racines(t)
        v[~systeme.racine] += g * h
        # Traînée de l'air sur la vitesse normale au fil (implicite : elle ne peut pas inverser la vitesse).
        tangente = np.where(systeme.racine[:, None], 0.0, x - x[np.maximum(systeme.precedent, 0)])
        tangente /= np.maximum(np.linalg.norm(tangente, axis=1, keepdims=True), 1e-30)
        v_n = v - np.einsum("ij,ij->i", v, tangente)[:, None] * tangente
        frein = np.minimum(1.0, kappa * h * np.linalg.norm(v_n, axis=1))
        v -= frein[:, None] * v_n
        x_prec = x.copy()
        x = x + v * h
        x[racines] = pos
        # Flexion vers la forme de repos portée par le segment précédent (zéro-longueur, XPBD).
        r = _reperes(systeme, x, rot)
        for niveau in systeme.par_niveau:
            p = systeme.precedent[niveau]
            cible = x[p] + np.einsum("nij,nj->ni", r[p], systeme.d_repos[niveau])
            d = x[niveau] - cible
            denom = w[niveau] + w[p] + alpha_flex[niveau]
            corr = d / np.maximum(denom, 1e-30)[:, None]
            x[niveau] -= w[niveau][:, None] * corr
            x[p] += w[p][:, None] * corr
        # Inextensibilité (souplesse nulle).
        _projeter_distances(x, w, systeme.paires, systeme.longueur_repos, systeme.couleurs)
        # Collisions avec les capsules du corps.
        if caps is not None:
            a, b, r_eff = caps["a"][t], caps["b"][t], caps["rayon"]
            ab = b - a
            l2 = np.maximum(np.einsum("ck,ck->c", ab, ab), 1e-30)
            tt = np.clip(np.einsum("nck,ck->nc", x[:, None, :] - a[None], ab) / l2, 0.0, 1.0)
            proj = a[None] + tt[..., None] * ab[None]
            dv = x[:, None, :] - proj
            dist = np.linalg.norm(dv, axis=-1)
            prof = r_eff - dist
            prof[systeme.racine] = -np.inf
            pire = np.argmax(prof, axis=1)
            dedans = prof[np.arange(len(x)), pire] > 0
            if dedans.any():
                i = np.flatnonzero(dedans)
                c = pire[i]
                dist_i = np.maximum(dist[i, c], 1e-12)
                x[i] = proj[i, c] + dv[i, c] / dist_i[:, None] * r_eff[i, c][:, None]
        x[racines] = pos
        v = (x - x_prec) / h
        if t >= pre_roulement and (t - pre_roulement) % SOUS_PAS == 0:
            sorties.append(x.copy())
    return np.array(sorties)


# --------------------------------------------------------------------------- cuisson

def _globaux_noeuds(peau: dict[str, Any], k: np.ndarray, porteurs: np.ndarray) -> np.ndarray:
    """Repère monde G du nœud de chaque os porteur, depuis sa matrice de peau : G = K · (IBM·m⁻¹)⁻¹."""
    return k[:, porteurs] @ np.linalg.inv(peau["ibm"][porteurs])[None]


def mondes_des_os(systeme: Systeme, x: np.ndarray, rot_porteurs: np.ndarray) -> np.ndarray:
    """Repère monde [R | x] de chaque articulation de chaîne à chaque instant (T, n, 4, 4) : R est la rotation
    du segment qui PART de l'articulation (celle du segment qui y arrive pour un bout de chaîne)."""
    nt, n = x.shape[:2]
    suivant = np.full(n, -1, dtype=np.int64)
    for i, p in enumerate(systeme.precedent):
        if p >= 0:
            suivant[p] = i
    sortie = np.zeros((nt, n, 4, 4))
    sortie[:, :, 3, 3] = 1.0
    for t in range(nt):
        r_arrivee = _reperes(systeme, x[t], rot_porteurs[t])
        r = r_arrivee.copy()
        a_suivant = suivant >= 0
        # L'os qui part de i a pour rotation celle du segment i → suivant(i).
        r[a_suivant] = r_arrivee[suivant[a_suivant]]
        nappe = _reperes_de_nappe(systeme, x[t])
        r[nappe[0]] = nappe[1]
        sortie[t, :, :3, :3] = r
        sortie[t, :, :3, 3] = x[t]
    return sortie


def _repere(t: np.ndarray, d: np.ndarray) -> np.ndarray:
    """Repères orthonormés (n, 3, 3) de colonnes (fil, normale, binormale) depuis le fil t et une direction d."""
    t = t / np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-30)
    nrm = np.cross(t, d)
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-30)
    return np.stack([t, nrm, np.cross(nrm, t)], axis=2)


def _reperes_de_nappe(systeme: Systeme, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Rotation de l'os qui part de chaque particule d'un pan, portée par la NAPPE et non par l'arc le plus court.

    L'arc le plus court ne donne aucune torsion à un os : deux chaînes voisines qui se courbent différemment
    tournent alors les décalages latéraux de leurs sommets dans des sens différents, et les arêtes entre elles
    s'étirent. Mesuré le 06/12/2026 sur la cape de l'escrimeuse (salue puis se met en garde) : étirement réparti
    sur tout le pan (p90 de 0,34 à 0,40 dans chaque anneau), pires arêtes toutes entre deux chaînes voisines
    (×5 à ×8). Loi : le repère de l'os est (fil, normale du plan fil × voisin latéral, binormale), au repos comme à
    chaque instant ; R = F_t · F_repos⁻¹ tourne les décalages comme la nappe tourne. Rend (indices, rotations)."""
    i = np.flatnonzero(systeme.voisin_lateral >= 0)
    if not len(i):
        return i, np.empty((0, 3, 3))
    s, j, rep = systeme.suivant[i], systeme.voisin_lateral[i], systeme.repos
    f0 = _repere(rep[s] - rep[i], rep[j] - rep[i])
    ft = _repere(x[s] - x[i], x[j] - x[i])
    # Instant dégénéré (voisin passé dans l'axe du fil) : on garde l'arc le plus court.
    tt = (x[s] - x[i]) / np.maximum(np.linalg.norm(x[s] - x[i], axis=1, keepdims=True), 1e-30)
    dd = (x[j] - x[i]) / np.maximum(np.linalg.norm(x[j] - x[i], axis=1, keepdims=True), 1e-30)
    ok = np.abs(np.einsum("ij,ij->i", tt, dd)) < COS_LATERAL_MAX
    return i[ok], np.einsum("nij,nkj->nik", ft[ok], f0[ok])


def _ajouter_accesseur(gltf: dict, binaire: bytearray, valeurs: np.ndarray, type_: str, code: int = 5126,
                       bornes: bool = False, cible: int | None = None, normalise: bool = False) -> int:
    from monde import glb_lecture

    while len(binaire) % 4:
        binaire.append(0)
    a = np.ascontiguousarray(valeurs, dtype=np.dtype(glb_lecture.TYPES[code]))
    debut = len(binaire)
    binaire += a.tobytes()
    vue = {"buffer": 0, "byteOffset": debut, "byteLength": a.nbytes}
    if cible:
        vue["target"] = cible
    gltf.setdefault("bufferViews", []).append(vue)
    acc = {"bufferView": len(gltf["bufferViews"]) - 1, "componentType": code, "count": int(a.shape[0]),
           "type": type_}
    if normalise:
        acc["normalized"] = True
    if bornes:
        acc["min"] = [float(v) for v in np.atleast_1d(a.min(axis=0))]
        acc["max"] = [float(v) for v in np.atleast_1d(a.max(axis=0))]
    gltf.setdefault("accessors", []).append(acc)
    return len(gltf["accessors"]) - 1


def _trs(m: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    from juge_3d import mouvement
    return mouvement._decomposer(m)


def cuire(peau: dict[str, Any], plans: list[dict[str, Any]], systeme: Systeme, indices: list[list[int]],
          trajectoires: dict[int, np.ndarray], instants: dict[int, np.ndarray], repos: np.ndarray | None,
          sortie: Path) -> dict[str, Any]:
    """Écrit le GLB : nœuds de chaîne, peaux, poids, pistes. `trajectoires[rang_animation]` : (T, n, 3)."""
    from juge_3d import secondaire
    from monde import animation_gltf

    gltf = copy.deepcopy(peau["gltf"])
    binaire = bytearray(peau["binaire"])
    noeuds = gltf["nodes"]
    nj = len(peau["articulations"])
    n = len(systeme.repos)
    suivant = np.full(n, -1, dtype=np.int64)
    for i, p in enumerate(systeme.precedent):
        if p >= 0:
            suivant[p] = i
    # Racine de chaque particule et son porteur.
    porteur_de = np.empty(n, dtype=np.int64)
    for i in range(n):
        a = i
        while systeme.precedent[a] >= 0:
            a = systeme.precedent[a]
        porteur_de[i] = systeme.porteur[a]
    premier_noeud = len(noeuds)
    noeud_de = premier_noeud + np.arange(n)
    for i in range(n):
        p = systeme.precedent[i]
        noeud_parent = peau["articulations"][int(porteur_de[i])] if p < 0 else int(noeud_de[p])
        noeuds.append({"name": "secondaire_%d" % i,
                       "extras": {secondaire.MARQUE: {"particule": int(i), "niveau": int(systeme.niveau[i])}}})
        noeuds[noeud_parent].setdefault("children", []).append(int(noeud_de[i]))
    # Pose de repos des nœuds : celle de la liaison (ou le drapé d'une livraison statique), relative au parent
    # dans la pose rangée des nœuds.
    k_repos = secondaire.matrices_de_peau(peau, None, np.zeros(1))
    g_repos_porteurs = _globaux_noeuds(peau, k_repos, porteur_de)[0]
    if repos is None:
        monde_repos = np.tile(np.eye(4), (n, 1, 1))
        monde_repos[:, :3, 3] = systeme.repos
        # La liaison suit le porteur dans la pose rangée : B' = K_porteur(repos) · B.
        monde_repos = k_repos[0, porteur_de] @ monde_repos
    else:
        monde_repos = repos
    for i in range(n):
        p = systeme.precedent[i]
        parent_monde = g_repos_porteurs[i] if p < 0 else monde_repos[p]
        t, q, s = _trs(np.linalg.inv(parent_monde) @ monde_repos[i])
        noeuds[int(noeud_de[i])].update({"translation": [float(v) for v in t], "rotation": [float(v) for v in q]})
        if np.abs(s - 1.0).max() > 1e-6:
            noeuds[int(noeud_de[i])]["scale"] = [float(v) for v in s]
    # Os qui portent des poids : toutes les articulations sauf les bouts de chaîne.
    porte_poids = np.flatnonzero(suivant >= 0)
    rang_os = {int(i): k for k, i in enumerate(porte_poids)}
    # Peaux : chaque peau dont une primitive touche une partie reçoit les nouveaux os.
    touche = np.zeros(len(peau["sommets"]), dtype=bool)
    for plan in plans:
        touche[plan["sommets"]] = True
    touche_brut = touche[peau["inverse"]]
    ecritures = []
    peaux_modifiees: dict[int, int] = {}
    for ip, prim in enumerate(peau["prims"]):
        d0, d1 = int(peau["decalages"][ip]), int(peau["decalages"][ip + 1])
        if not touche_brut[d0:d1].any():
            continue
        i_peau = prim["peau"]
        skin = gltf["skins"][i_peau]
        if i_peau not in peaux_modifiees:
            ancien = len(skin["joints"])
            if "inverseBindMatrices" in skin:
                ibm = secondaire.outils_rig._accesseur(gltf, binaire, skin["inverseBindMatrices"]).reshape(-1, 4, 4)
            else:
                ibm = np.tile(np.eye(4), (ancien, 1, 1)).transpose(0, 2, 1)
            m = prim["matrice"]
            nouvelles = []
            for i in porte_poids:
                b = np.eye(4)
                b[:3, 3] = systeme.repos[i]
                nouvelles.append((np.linalg.inv(b) @ m).T)
            ibm = np.concatenate([ibm[:ancien], np.array(nouvelles)]).reshape(-1, 16)
            skin["inverseBindMatrices"] = _ajouter_accesseur(gltf, binaire, ibm, "MAT4")
            skin["joints"] = list(skin["joints"]) + [int(noeud_de[i]) for i in porte_poids]
            peaux_modifiees[i_peau] = ancien
        ancien = peaux_modifiees[i_peau]
        # La primitive de la COPIE écrite (celle de la peau lue appartient au fichier d'origine).
        brut = gltf["meshes"][prim["maillage"]]["primitives"][prim["primitive"]]
        # Poids : ceux d'origine, remplacés sur les sommets des parties.
        local_de_global = {int(g): l for l, g in enumerate(prim["globaux"])}
        j_brut = secondaire.outils_rig._accesseur(gltf, binaire, brut["attributes"]["JOINTS_0"]).astype(np.int64)
        w_brut = secondaire.outils_rig._accesseur(gltf, binaire, brut["attributes"]["WEIGHTS_0"])
        j_brut, w_brut = j_brut.copy(), w_brut.copy()
        for plan in plans:
            dans = np.zeros(len(peau["sommets"]), dtype=bool)
            dans[plan["sommets"]] = True
            ligne = np.full(len(peau["sommets"]), -1, dtype=np.int64)
            ligne[plan["sommets"]] = np.arange(len(plan["sommets"]))
            bruts = np.flatnonzero(dans[peau["inverse"][d0:d1]])
            li = ligne[peau["inverse"][d0 + bruts]]
            os_g, w_g = plan["os_ecrits"][li], plan["poids"][li]
            locaux = np.zeros_like(os_g)
            for col in range(os_g.shape[1]):
                for g in np.unique(os_g[:, col]):
                    sel = os_g[:, col] == g
                    if g >= nj:
                        locaux[sel, col] = ancien + rang_os[int(g - nj)]
                    else:
                        locaux[sel, col] = local_de_global.get(int(g), 0)
                        if int(g) not in local_de_global:
                            w_g[sel, col] = 0.0
            somme = w_g.sum(axis=1, keepdims=True)
            w_g = np.where(somme > 0, w_g / np.where(somme > 0, somme, 1.0), 0.0)
            j_brut[bruts] = np.where(w_g > 0, locaux, 0)
            w_brut[bruts] = w_g
        attrs = brut["attributes"]
        total_joints = len(gltf["skins"][i_peau]["joints"])
        code_j = 5121 if total_joints <= 256 else 5123
        attrs["JOINTS_0"] = _ajouter_accesseur(gltf, binaire, j_brut, "VEC4", code_j, cible=34962)
        attrs["WEIGHTS_0"] = _ajouter_accesseur(gltf, binaire, w_brut.astype(np.float32), "VEC4", 5126, cible=34962)
        k = 1
        while "JOINTS_%d" % k in attrs:
            # Un jeu supplémentaire garderait d'anciens poids sur les sommets des parties : ils y sont annulés.
            wk = secondaire.outils_rig._accesseur(gltf, binaire, attrs["WEIGHTS_%d" % k]).copy()
            wk[touche_brut[d0:d1]] = 0.0
            attrs["WEIGHTS_%d" % k] = _ajouter_accesseur(gltf, binaire, wk.astype(np.float32), "VEC4", 5126,
                                                       cible=34962)
            k += 1
        ecritures.append({"noeud": prim["noeud"], "sommets_modifies": int(touche_brut[d0:d1].sum())})
    # Pistes : une par nœud de chaîne et par animation simulée.
    pistes_ecrites = 0
    for rang_a, x in trajectoires.items():
        animation = gltf["animations"][rang_a]
        t = instants[rang_a]
        anim = next(a for a in peau["animations"] if a["rang"] == rang_a)
        k_t = secondaire.matrices_de_peau(peau, anim, t)
        rot_porteurs = orthonormer(k_t[:, porteur_de[systeme.racine]][:, :, :3, :3])
        mondes = mondes_des_os(systeme, x, rot_porteurs)
        g_porteurs = _globaux_noeuds(peau, k_t, porteur_de)
        entree = _ajouter_accesseur(gltf, binaire, t.astype(np.float32), "SCALAR", bornes=True)
        for i in range(n):
            p = systeme.precedent[i]
            parent = g_porteurs[:, i] if p < 0 else mondes[:, p]
            locale = np.linalg.inv(parent) @ mondes[:, i]
            trs = [_trs(m) for m in locale]
            tt = np.array([a[0] for a in trs])
            qq = np.array([a[1] for a in trs])
            # Quaternions du même hémisphère d'une clé à l'autre (q et −q sont la même rotation).
            for j in range(1, len(qq)):
                if qq[j] @ qq[j - 1] < 0:
                    qq[j] = -qq[j]
            for chemin, valeurs, type_ in (("translation", tt, "VEC3"), ("rotation", qq, "VEC4")):
                sortie_acc = _ajouter_accesseur(gltf, binaire, valeurs, type_)
                animation["samplers"].append({"input": entree, "output": sortie_acc, "interpolation": "LINEAR"})
                animation["channels"].append({"sampler": len(animation["samplers"]) - 1,
                                              "target": {"node": int(noeud_de[i]), "path": chemin}})
                pistes_ecrites += 1
    sortie.parent.mkdir(parents=True, exist_ok=True)
    provisoire = sortie.with_suffix(".provisoire.glb")
    animation_gltf._ecrire(provisoire, gltf, binaire)
    provisoire.replace(sortie)
    return {"noeuds_ajoutes": n, "os_ajoutes": int(len(porte_poids)), "pistes": pistes_ecrites,
            "primitives": ecritures}


# --------------------------------------------------------------------------- étape complète

def _capsules_effectives(peau: dict[str, Any], exclus: np.ndarray, repos: np.ndarray) -> dict[str, np.ndarray]:
    """Capsules de collision : rayon médian (la capsule épouse la peau), plafonné pour chaque particule par sa
    distance de repos à la capsule."""
    from juge_3d import secondaire

    caps = secondaire.capsules(peau, exclus, centile=50.0)
    if not caps:
        return {}
    a = np.stack([c["a"] for c in caps])
    b = np.stack([c["b"] for c in caps])
    r = np.array([c["rayon"] for c in caps])
    os_ = np.array([c["os"] for c in caps])
    d = np.stack([secondaire.distance_segment(repos, a[i], b[i]) for i in range(len(caps))], axis=1)
    return {"a": a, "b": b, "rayon": np.minimum(r[None], d), "os": os_, "rayon_mesure": r}


def _bilan(rapport: dict[str, Any], rangs: set[int] | None = None) -> dict[str, Any]:
    """Grandeurs comparées avant / après, sommées sur les parties (premier clip) ; `rangs` : les seules parties
    comptées."""
    totaux = {"rigide_membre_eloigne": 0.0, "penetration": 0.0, "etirement_p99": 0.0, "inversions_excedent": 0.0,
              "retard_s": 0.0, "tenue_contre_gravite": 0.0}
    aire = 0.0
    for p in rapport.get("parties", []):
        if rangs is not None and p.get("rang") not in rangs:
            continue
        if not p.get("clips"):
            continue
        c = p["clips"][0]
        a = p["aire"] or 0.0
        aire += a
        totaux["rigide_membre_eloigne"] += a * ((c.get("suivi_rigide") or {}).get("part_rigide_membre_eloigne") or 0.0)
        totaux["penetration"] += a * ((c.get("penetration") or {}).get("part_des_points") or 0.0)
        totaux["etirement_p99"] = max(totaux["etirement_p99"], (c.get("etirement") or {}).get("p99") or 0.0)
        en = c.get("energie") or {}
        if en.get("part_inversions_acceleration") is not None:
            totaux["inversions_excedent"] = max(totaux["inversions_excedent"], en["part_inversions_acceleration"]
                                                - (en.get("inversions_acceleration_suivi_rigide") or 0.0))
        totaux["retard_s"] += a * ((c.get("retard") or {}).get("retard_s") or 0.0)
        totaux["tenue_contre_gravite"] += a * ((c.get("tenue_contre_gravite") or {}).get("part_point_instant") or 0.0)
    if aire > 0:
        for cle in ("rigide_membre_eloigne", "penetration", "retard_s", "tenue_contre_gravite"):
            totaux[cle] /= aire
    return {k: _r(v) for k, v in totaux.items()}


def _meilleur(avant: dict[str, Any], apres: dict[str, Any], statique: bool) -> tuple[bool, list[str]]:
    """Le candidat est gardé s'il ne régresse sur aucune grandeur : suivi rigide d'un membre éloigné, pénétration,
    étirement, tremblement (excédent d'inversions sur le suivi rigide) ; tolérance : l'arrondi d'une part de
    points (un point sur `POINTS_PAR_PARTIE`)."""
    from juge_3d import secondaire

    tol = 1.0 / secondaire.POINTS_PAR_PARTIE
    motifs = []
    if (apres["penetration"] or 0) > (avant["penetration"] or 0) + tol:
        motifs.append("pénétration accrue (%.4f → %.4f)" % (avant["penetration"], apres["penetration"]))
    if (apres["etirement_p99"] or 0) > (avant["etirement_p99"] or 0) + 1e-6:
        motifs.append("étirement accru (p99 %.4f → %.4f)" % (avant["etirement_p99"], apres["etirement_p99"]))
    if not statique:
        if (apres["rigide_membre_eloigne"] or 0) > (avant["rigide_membre_eloigne"] or 0) + tol:
            motifs.append("suivi rigide d'un membre éloigné accru")
        # Ajout du 06/12/2026 (juge durci, rien relâché) : un pan ne peut pas être tenu au-dessus de son attache,
        # sans appui, plus longtemps qu'un vol balistique, et pas plus qu'avant.
        if (apres.get("tenue_contre_gravite") or 0) > (avant.get("tenue_contre_gravite") or 0) + tol:
            motifs.append("tenue contre la gravité accrue (%.4f → %.4f)" % (avant.get("tenue_contre_gravite") or 0,
                                                                            apres["tenue_contre_gravite"]))
        if (apres["inversions_excedent"] or 0) > max(avant["inversions_excedent"] or 0, 0.0) + 0.05:
            motifs.append("tremblement : excédent d'inversions %.3f → %.3f" % (avant["inversions_excedent"] or 0,
                                                                                apres["inversions_excedent"]))
    return not motifs, motifs


GRANDEURS_COMPAREES = ("penetration", "etirement_p99", "rigide_membre_eloigne", "tenue_contre_gravite",
                       "inversions_excedent")
GRANDEURS_STATIQUES = ("penetration", "etirement_p99")


def _tolerances() -> dict[str, float]:
    """Écart en dessous duquel deux mesures d'une grandeur sont égales : les mêmes que `_meilleur`."""
    from juge_3d import secondaire

    part = 1.0 / secondaire.POINTS_PAR_PARTIE
    return {"penetration": part, "rigide_membre_eloigne": part, "tenue_contre_gravite": part,
            "etirement_p99": 1e-6, "inversions_excedent": 0.05}


def _gain(avant: dict[str, Any], apres: dict[str, Any], statique: bool) -> float:
    """Gain d'une hypothèse acceptée sur une partie : somme des baisses ABSOLUES des grandeurs jugées. Toutes sont
    des proportions sans unité (part des points, allongement relatif p99, part d'inversions) : leurs écarts
    s'additionnent tels quels. Une baisse relative surpondérait une grandeur proche de zéro (lot 5, 06/12/2026 :
    pénétration 0,01 → 0, soit « 100 % », l'emportait sur un étirement 0,40 → 0,48). Un écart sous la tolérance
    du juge (`_tolerances`) ne compte pas."""
    tol = _tolerances()
    total = 0.0
    for cle in (GRANDEURS_STATIQUES if statique else GRANDEURS_COMPAREES):
        a, b = avant.get(cle) or 0.0, apres.get(cle) or 0.0
        if abs(a - b) > tol[cle]:
            total += a - b
    return total


def _balayer_hypotheses(peau: dict[str, Any], parties: list[dict[str, Any]], matieres: dict[int, str] | str | None,
                        rapport: dict[str, Any], candidat: Path, avant: dict[str, Any], statique: bool
                        ) -> tuple[dict[int, Any], list[int]]:
    """Voie nappe : chaque hypothèse de `physique_nappe.HYPOTHESES` est essayée sur toutes les parties (l'attache
    « tronc » seulement là où elle change le support), puis chaque partie garde l'hypothèse ACCEPTÉE au plus grand
    gain (`_gain`) ; à égalité, la première dans l'ordre des hypothèses. Rend (hypothèse par partie, parties
    acceptées sous au moins une hypothèse)."""
    import physique_nappe
    from juge_3d import secondaire

    tous = list(range(len(parties)))
    resultats: dict[int, list[tuple[float, int, Any]]] = {i: [] for i in tous}
    distincts: set[int] = set()
    rapport["balayage"] = []
    for rang_h, h in enumerate(physique_nappe.HYPOTHESES):
        retenus = [i for i in tous if h[0] == physique_nappe.SUPPORTS[0] or i in distincts]
        if not retenus:
            continue
        essai = physique_nappe.essayer_nappes(peau, parties, retenus, matieres, rapport, candidat,
                                              {i: h for i in retenus})
        ligne: dict[str, Any] = {"hypothese": _hypothese_lisible(h, "nappe"), "parties": retenus}
        rapport["balayage"].append(ligne)
        if "motif" in essai:
            ligne["motif"] = essai["motif"]
            continue
        for i in retenus:
            if (rapport["parties"][i].get("nappe") or {}).get("tronc_distinct"):
                distincts.add(i)
        apres = secondaire.mesurer(candidat)
        correspondance = _apparier(avant, apres)
        ligne["par_partie"] = {}
        for i in retenus:
            j = correspondance.get(i)
            if j is None:
                ligne["par_partie"][str(i)] = {"acceptee": False, "motifs": ["partie plus trouvée après la cuisson"]}
                continue
            bilan = _bilan(apres, {j})
            garde, motifs = _meilleur(rapport["avant_par_partie"][i], bilan, statique)
            gain = _gain(rapport["avant_par_partie"][i], bilan, statique)
            ligne["par_partie"][str(i)] = {"acceptee": garde, "motifs": motifs, "gain": _r(gain), "apres": bilan}
            if garde:
                resultats[i].append((gain, rang_h, h))
    choix = {i: max(r, key=lambda t: (t[0], -t[1]))[2] for i, r in resultats.items() if r}
    rapport["hypotheses_choisies"] = {str(i): _hypothese_lisible(h, "nappe") for i, h in sorted(choix.items())}
    candidat.unlink(missing_ok=True)
    return choix, sorted(choix)


def _hypothese_lisible(valeur: Any, voie: str | None) -> Any:
    """Hypothèse d'une partie pour le rapport : « attache » ou « tronc », suivie du nombre de projections."""
    if (voie or VOIE) != "nappe":
        return valeur or "attache"
    import physique_nappe
    attache, projections = physique_nappe.hypothese(valeur if valeur is not None else physique_nappe.HYPOTHESES[0])
    return "%s, %d projections" % (attache, projections)


def animer(source: str | Path, sortie: str | Path | None = None, matieres: dict[int, str] | str | None = None,
           controle_complet: bool = False, copie_du_candidat: str | Path | None = None,
           voie: str | None = None) -> dict[str, Any]:
    """Ajoute la physique secondaire à `source` ; écrit `sortie` (ou remplace `source`) seulement si la mesure
    d'après n'est pas pire. Ne lève jamais d'exception sur un fichier : le motif est rendu. `copie_du_candidat`
    (diagnostic) y garde le fichier candidat, qu'il ait été retenu ou non."""
    from juge_3d import secondaire

    debut = time.monotonic()
    source = Path(source)
    cible = Path(sortie) if sortie else source
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(source), "sortie": None, "modifie": False,
                               "limites": []}
    if source.suffix.lower() != ".glb" or not source.is_file():
        rapport["motif"] = "seul un fichier GLB existant est traité"
        return rapport
    try:
        peau = secondaire.lire_peau(source)
    except Exception as erreur:  # noqa: BLE001 - un fichier illisible est rapporté avec son motif
        rapport["motif"] = "peau non lue : %s: %s" % (type(erreur).__name__, erreur)
        return rapport
    if secondaire.secondaires(peau).any():
        rapport["motif"] = "le fichier porte déjà des os de physique secondaire : laissé tel quel"
        return rapport
    rapport["limites"] += peau["limites"]
    parties = secondaire.parties_libres(peau)["parties"]
    rapport["parties"] = [secondaire.decrire_partie(peau, p) for p in parties]
    if not parties:
        rapport["motif"] = "aucune partie libre : rien ne demande de physique secondaire ; fichier laissé tel quel"
        return rapport
    avant = secondaire.mesurer(source)

    rapport["avant_par_partie"] = {i: _bilan(avant, {i}) for i in range(len(parties))}
    statique = not peau["animations"]
    retenus = list(range(len(parties)))
    rapport["essais"] = []
    candidat = cible.with_name(cible.stem + ".secondaire.glb")
    # Une partie n'est gardée que si SA mesure ne régresse pas ; les autres reprennent leurs poids d'origine et
    # l'essai recommence sans elles (au plus une fois par partie : l'ensemble retenu décroît strictement).
    supports: dict[int, Any] = {}
    if (voie or VOIE) == "nappe" and BALAYAGE_DES_HYPOTHESES:
        # Meilleure hypothèse par partie (06/12/2026) : la première acceptée n'est pas toujours la meilleure
        # (mèches lot 4 : 16 projections adoptées alors que 4 étiraient moins). L'essai qui suit rejuge le mélange.
        supports, retenus = _balayer_hypotheses(peau, parties, matieres, rapport, candidat, avant, statique)
        if not retenus:
            rapport["essais"].append({"parties": [], "rejetees": {
                str(i): ["refusée sous toutes les hypothèses"] for i in range(len(parties))}})
    while retenus:
        if (voie or VOIE) == "nappe":
            import physique_nappe
            essai = physique_nappe.essayer_nappes(peau, parties, retenus, matieres, rapport, candidat, supports)
        else:
            essai = _essayer(peau, parties, retenus, matieres, rapport, candidat)
        if "motif" in essai:
            rapport["motif"] = essai["motif"] + " : fichier laissé tel quel"
            candidat.unlink(missing_ok=True)
            break
        if copie_du_candidat:
            import shutil
            Path(copie_du_candidat).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(candidat, copie_du_candidat)
            rapport["copie_du_candidat"] = str(copie_du_candidat)
            # chaque essai garde aussi son candidat (diagnostic d'une partie refusée sous chaque hypothèse d'attache)
            par_essai = Path(copie_du_candidat).with_name("%s.essai%d.glb" % (Path(copie_du_candidat).stem,
                                                                              len(rapport["essais"])))
            shutil.copyfile(candidat, par_essai)
            rapport.setdefault("copies_par_essai", []).append(str(par_essai))
        apres = secondaire.mesurer(candidat)
        correspondance = _apparier(avant, apres)
        rejetees = {}
        for i in retenus:
            j = correspondance.get(i)
            if j is None:
                rejetees[i] = ["partie plus trouvée après la cuisson"]
                continue
            garde, motifs = _meilleur(rapport["avant_par_partie"][i], _bilan(apres, {j}), statique)
            if not garde:
                rejetees[i] = motifs
        rapport["essais"].append({"parties": list(retenus), "rejetees": {str(k): v for k, v in rejetees.items()},
                                  "apres_par_partie": {str(i): _bilan(apres, {correspondance[i]}) for i in retenus
                                                       if i in correspondance},
                                  "supports": {str(i): _hypothese_lisible(supports.get(i), voie) for i in retenus},
                                  "simulation": essai["simulation"], "ecriture": essai["ecriture"]})
        if not rejetees:
            rapport["simulation"], rapport["ecriture"] = essai["simulation"], essai["ecriture"]
            rapport["mesure_apres"] = apres
            rapport["apres"] = _bilan(apres, {correspondance[i] for i in retenus})
            rapport["apres_par_partie"] = {i: _bilan(apres, {correspondance[i]}) for i in retenus}
            break
        # Voie nappe : une partie refusée retente l'hypothèse suivante (attache, puis nombre de projections) avant
        # d'être écartée ; une hypothèse « tronc » qui ne change pas le support est sautée. L'ensemble (partie,
        # hypothèse) décroît strictement, la boucle termine.
        reprises = set()
        if (voie or VOIE) == "nappe":
            import physique_nappe
            hyps = physique_nappe.HYPOTHESES
            for i in rejetees:
                rang_h = hyps.index(physique_nappe.hypothese(supports.get(i, hyps[0])))
                distinct = (rapport["parties"][i].get("nappe") or {}).get("tronc_distinct")
                suivantes = [h for h in hyps[rang_h + 1:] if h[0] == physique_nappe.SUPPORTS[0] or distinct]
                if suivantes:
                    supports[i] = suivantes[0]
                    reprises.add(i)
        if reprises:
            rapport["essais"][-1]["reprises"] = {str(i): _hypothese_lisible(supports[i], voie) for i in sorted(reprises)}
        retenus = [i for i in retenus if i not in rejetees or i in reprises]
    else:
        rapport["motif"] = "aucune partie ne s'améliore à la mesure (" + " ; ".join(
            "partie %s : %s" % (k, ", ".join(v)) for k, v in rapport["essais"][-1]["rejetees"].items()) \
            + ") : fichier laissé tel quel"
        candidat.unlink(missing_ok=True)
    rapport["mesure_avant"] = avant
    rapport["avant"] = _bilan(avant, set(retenus) if retenus else None)
    rapport["parties_retenues"] = retenus
    if retenus and "motif" not in rapport:
        if controle_complet:
            rapport["controle_complet"] = _controle_complet(source, candidat)
        candidat.replace(cible)
        rapport.update({"modifie": True, "sortie": str(cible)})
    rapport["duree_s"] = round(time.monotonic() - debut, 1)
    return rapport


def _apparier(avant: dict[str, Any], apres: dict[str, Any]) -> dict[int, int]:
    """Partie d'après qui correspond à chaque partie d'avant : même nombre de sommets soudés (la géométrie n'est
    pas touchée, seule la peau change) et boîte la plus proche."""
    sortie: dict[int, int] = {}
    pris: set[int] = set()
    for a in avant.get("parties", []):
        meilleur, ecart = None, math.inf
        for b in apres.get("parties", []):
            if b["rang"] in pris or b["sommets"] != a["sommets"]:
                continue
            e = float(np.abs(np.subtract(a["boite"]["min"], b["boite"]["min"])).sum()
                      + np.abs(np.subtract(a["boite"]["max"], b["boite"]["max"])).sum())
            if e < ecart:
                meilleur, ecart = b["rang"], e
        if meilleur is not None:
            sortie[a["rang"]] = meilleur
            pris.add(meilleur)
    return sortie


def _essayer(peau: dict[str, Any], parties: list[dict[str, Any]], retenus: list[int],
             matieres: dict[int, str] | str | None, rapport: dict[str, Any], candidat: Path) -> dict[str, Any]:
    """Chaînes, simulation et cuisson des parties `retenus` dans `candidat`."""
    from juge_3d import secondaire

    systeme = Systeme()
    plans, indices = [], []
    for rang in retenus:
        p = parties[rang]
        nom = matieres if isinstance(matieres, str) else (matieres or {}).get(rang)
        lue = nom in MATIERES
        nom = nom if lue else FORME_VERS_MATIERE[p["forme"]]
        matiere = parametres_matiere(nom, p)
        plan = construire_chaines(peau, p, rang)
        rapport["parties"][rang]["matiere"] = {k: (_r(v) if isinstance(v, float) else v) for k, v in matiere.items()}
        rapport["parties"][rang]["matiere"]["lue"] = lue
        if not plan["chaines"]:
            rapport["parties"][rang]["chaines"] = {"nombre": 0, "motif": plan.get("motif")}
            continue
        base = len(systeme.repos)
        par_chaine = []
        for ch in plan["chaines"]:
            par_chaine.append(systeme.ajouter_chaine(ch["positions"], ch["aires"], ch["porteur"], matiere))
        # Liens entre chaînes voisines, anneau par anneau (le pan garde sa largeur).
        for a, b in plan["voisins"]:
            for k in range(1, min(len(par_chaine[a]), len(par_chaine[b]))):
                systeme.distances.append((par_chaine[a][k], par_chaine[b][k]))
                systeme.laterales.append((par_chaine[a][k], par_chaine[b][k]))
        # Os écrits : indice provisoire nj + (os de chaîne) → particule de départ de l'os.
        nj = len(peau["articulations"])
        departs = [i for ch in par_chaine for i in ch[:-1]]
        os_ecrits = plan["os"].copy()
        chaine_os = os_ecrits >= nj
        os_ecrits[chaine_os] = nj + np.array(departs)[os_ecrits[chaine_os] - nj]
        plan["os_ecrits"] = os_ecrits
        plans.append(plan)
        indices.append(par_chaine)
        rapport["parties"][rang]["chaines"] = {
            "nombre": len(plan["chaines"]), "racines": plan["racines"], "supports": plan["supports"],
            "articulations": len(systeme.repos) - base, "pas": _r(plan["delta"]), "pas_lateral": _r(plan["pas_lateral"]),
            "liens_lateraux": len(plan["voisins"]), "sommets_non_atteints": plan["non_atteints"],
            "porteurs": sorted({peau["noms"][ch["porteur"]] for ch in plan["chaines"]}),
            "porteur_commun": peau["noms"][plan["porteur_commun"]] if plan["porteur_commun"] is not None else None}
    if not plans:
        return {"motif": "aucune chaîne construite"}
    systeme.figer()
    # Les capsules excluent TOUTES les parties libres (une cape n'est pas un obstacle pour la chevelure).
    tout_libre = np.zeros(len(peau["sommets"]), dtype=bool)
    for p in parties:
        tout_libre[p["sommets"]] = True
    caps = _capsules_effectives(peau, tout_libre, systeme.repos)
    porteurs_racines = systeme.porteur[systeme.racine]

    def capsules_posees(k: np.ndarray) -> dict[str, np.ndarray] | None:
        if not caps:
            return None
        kc = k[:, caps["os"]]
        return {"a": np.einsum("tcij,cj->tci", kc[:, :, :3, :3], caps["a"]) + kc[:, :, :3, 3],
                "b": np.einsum("tcij,cj->tci", kc[:, :, :3, :3], caps["b"]) + kc[:, :, :3, 3],
                "rayon": caps["rayon"]}

    trajectoires, instants_par_clip, repos = {}, {}, None
    if peau["animations"]:
        for anim in peau["animations"]:
            t_images = secondaire.instants_du_clip(anim)
            h_image = float(np.median(np.diff(t_images))) if len(t_images) > 1 else 1.0 / secondaire.CADENCE
            h = h_image / SOUS_PAS
            pre = int(round(PRE_ROULEMENT_S / h))
            t_sous = np.concatenate([np.full(pre, t_images[0]),
                                     np.linspace(t_images[0], t_images[-1], (len(t_images) - 1) * SOUS_PAS + 1)])
            k = secondaire.matrices_de_peau(peau, anim, t_sous)
            x = simuler(systeme, k[:, porteurs_racines], capsules_posees(k), h, pre)
            trajectoires[anim["rang"]] = x[:len(t_images)]
            instants_par_clip[anim["rang"]] = t_images
    else:
        # Livraison statique : drapé au repos sous gravité dans la pose rangée des nœuds.
        h = 1.0 / (secondaire.CADENCE * SOUS_PAS)
        pas = int(round(DRAPE_S / h))
        k = secondaire.matrices_de_peau(peau, None, np.zeros(1))
        k = np.repeat(k, pas + 1, axis=0)
        x = simuler(systeme, k[:, porteurs_racines], capsules_posees(k), h, pas)
        rot = orthonormer(k[:1, porteurs_racines][:, :, :3, :3])
        repos = mondes_des_os(systeme, x[-1:], rot)[0]
    simulation = {"particules": int(len(systeme.repos)), "contraintes_de_distance": int(len(systeme.paires)),
                  "capsules": int(len(caps.get("rayon_mesure", []))) if caps else 0,
                  "sous_pas_par_image": SOUS_PAS, "pre_roulement_s": PRE_ROULEMENT_S,
                  "statique": not peau["animations"]}
    try:
        ecriture = cuire(peau, plans, systeme, indices, trajectoires, instants_par_clip, repos, candidat)
    except Exception as erreur:  # noqa: BLE001 - une écriture qui échoue laisse le fichier tel quel
        candidat.unlink(missing_ok=True)
        return {"motif": "écriture impossible : %s: %s" % (type(erreur).__name__, erreur)}
    return {"simulation": simulation, "ecriture": ecriture}


def _controle_complet(source: Path, candidat: Path) -> dict[str, Any]:
    """Mesures de `juge_3d.rig` (lues par les contrôles de l'exigence `rig_complet`, seuils en vigueur) et de
    `juge_3d.mouvement` (déformation et continuité du premier clip), avant / après."""
    from juge_3d import controles  # noqa: F401 - inscrit les exigences
    from juge_3d import mouvement, rig, seuils
    from juge_3d.exigences import EXIGENCES

    def lire_rig(r: dict[str, Any]) -> dict[str, Any]:
        rapports = {"instruments": {"rig": r}}
        sortie = {"mesurable": r.get("mesurable"), "motif": r.get("motif"), "controles": {}}
        for c in EXIGENCES.get("rig_complet", []):
            if c.instrument != "rig":
                continue
            valeur = c.lire(rapports, {})
            try:
                seuil = seuils.valeur(c.cle)
            except Exception:  # noqa: BLE001 - un registre sans ce seuil garde la base déclarée
                seuil = c.base
            sortie["controles"][c.cle] = {"valeur": _r(valeur), "seuil": seuil, "sens": c.sens}
        return sortie

    def lire_mouvement(r: dict[str, Any]) -> dict[str, Any]:
        sortie = {"mesurable": r.get("mesurable"), "motif": r.get("motif")}
        anims = r.get("animations") or []
        if anims and isinstance(anims[0], dict):
            a = anims[0]
            sortie.update({k: a.get(k) for k in ("deformation", "continuite", "amplitude") if k in a})
        return sortie

    sortie: dict[str, Any] = {}
    for nom, chemin in (("avant", source), ("apres", candidat)):
        sortie[nom] = {}
        for instrument, lire in (("rig", lambda c: lire_rig(rig.mesurer(c))),
                                 ("mouvement", lambda c: lire_mouvement(mouvement.mesurer(c)))):
            try:
                sortie[nom][instrument] = lire(chemin)
            except Exception as erreur:  # noqa: BLE001 - une panne d'instrument est rapportée, jamais avalée
                sortie[nom][instrument] = {"mesurable": False, "motif": "%s: %s" % (type(erreur).__name__, erreur)}
    return sortie


def main(arguments: list[str] | None = None) -> int:
    analyse = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    analyse.add_argument("entree")
    analyse.add_argument("--sortie")
    analyse.add_argument("--matiere", choices=sorted(MATIERES))
    analyse.add_argument("--controle-complet", action="store_true")
    analyse.add_argument("--rapport", help="chemin du rapport JSON")
    analyse.add_argument("--copie-du-candidat", help="garde le fichier candidat ici (diagnostic)")
    analyse.add_argument("--voie", choices=["chaines", "nappe"], help="modèle de la physique (défaut : %s)" % VOIE)
    args = analyse.parse_args(arguments)
    rapport = animer(args.entree, args.sortie, args.matiere, args.controle_complet, args.copie_du_candidat,
                     args.voie)
    texte = json.dumps(rapport, ensure_ascii=False, indent=1, default=lambda o: o.tolist()
                       if isinstance(o, np.ndarray) else str(o))
    if args.rapport:
        Path(args.rapport).parent.mkdir(parents=True, exist_ok=True)
        Path(args.rapport).write_text(texte, encoding="utf-8")
    print(json.dumps({k: rapport.get(k) for k in ("modifie", "sortie", "motif", "avant", "apres", "duree_s")},
                     ensure_ascii=False, indent=1))
    return 0 if rapport.get("modifie") or rapport.get("motif", "").startswith("aucune partie") else 1


if __name__ == "__main__":
    raise SystemExit(main())
