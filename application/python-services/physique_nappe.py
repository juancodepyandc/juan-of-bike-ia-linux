"""Physique secondaire par NAPPE : déformation embarquée d'une partie libre par un treillis de particules simulé.

Pourquoi (mesuré le 06/12/2026 sur l'escrimeuse qui salue puis se met en garde, banc distant Kaggle) : la voie
« chaînes » de `physique_secondaire` pose des chaînes d'os pendantes et interpole la peau entre elles. Entre deux
chaînes rien ne contraint le tissu : 18 liens latéraux pour 31 040 sommets de cape. Résultat : chaque variante de
la voie chaînes étire PLUS que la peau d'origine. Étirement p99 de la cape 1,06 → 2,8 et 3,2. Même les mèches
presque rigides montent de 0,07 à 3,9. Le défaut est le modèle, pas un réglage.

La loi, sans rien savoir du sujet ni d'un nom d'os (déformation embarquée, Sumner, Schmid et Pauly 2007 ; XPBD,
Macklin et al. 2016, petits pas 2019) :

1. **Particules.** Tirage du point le plus éloigné au pas Δp sur toute la partie (distance euclidienne de repos :
   les deux faces d'un pan épais tombent sur les mêmes particules et bougent ensemble). Le tirage commence par
   l'attache qui SUPPORTE la partie, c'est-à-dire l'attache au-dessus de son centre de masse (équilibre d'un corps
   suspendu). Δp = max(Δ/2, √(aire/NAPPE_MAX)), avec Δ = étendue/SEGMENTS, le pas du juge.
2. **Épingles.** Les particules d'attache suivent le corps. Par défaut chacune suit la peau d'origine de son
   sommet. Si la partie mêle deux membres éloignés (une cape tenue par les deux bras,
   part > `MELANGE_SUSPECT`), elles sont portées rigidement par l'ancêtre commun de leurs os : la même loi que
   la voie chaînes, mesurée le 05/12/2026.
3. **Treillis.**
   - Inextensibilité (souplesse nulle) entre particules à moins de `RAYON_LIENS`·Δp au repos, au moins
     `VOISINS_MIN` voisines chacune.
   - Flexion portée par le second anneau (`RAYON_FLEXION`·Δp), de souplesse α = ℓ³/B avec
     B = (m/ℓ)·g·c³, où c est la longueur de flexion de Peirce de la matière.
   - Un treillis plan de distances plie librement hors de son plan (énergie nulle au premier ordre) et ne
     s'allonge pas dans son plan : c'est un tissu.
4. **Dynamique.** Gravité ; traînée de l'air ½·ρ·Cx·A·|v⊥|·v⊥ sur la vitesse normale à la nappe ; collisions avec les
   capsules mesurées du corps, jamais au-delà de la distance de repos ; pré-roulement figé sur la première pose.
5. **Os.** Un os par particule. Translation : la position simulée. Rotation : l'alignement de Kabsch des décalages
   vers ses voisines, du repos à l'instant. Il est régularisé vers la rotation de l'image précédente, si bien
   qu'une torsion indéterminée (voisines alignées) reste continue.
6. **Peau.** Chaque sommet de la partie reçoit ses `INFLUENCES` particules les plus proches au repos, avec les
   poids (1 − d/d₅)² normés (Sumner 2007, d₅ : distance à la cinquième). Un sommet suit ainsi un champ de rotations
   lisse, et l'allongement de ses arêtes est celui du treillis (≤ l'allongement admissible), plus l'erreur
   d'interpolation.

Le jugement avant / après reste celui de `physique_secondaire.animer` (juge_3d.secondaire, partie par partie).
"""
from __future__ import annotations

import copy
import math
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d.secondaire import MELANGE_SUSPECT, SEGMENTS

NAPPE_MAX = 1024                  # particules par partie au plus (budget : pistes de 1024 os × T images)
PAS_RELATIF = 0.25                # pas des particules au plus fin, en pas Δ du juge (étendue / SEGMENTS)
RAYON_LIENS = 1.6                 # premier anneau du treillis, en pas Δp (√2 < 1,6 < 2 : diagonales d'une maille)
RAYON_FLEXION = 2.6               # second anneau : flexion (au-delà de deux mailles)
VOISINS_MIN = 4                   # liens d'inextensibilité au moins par particule (rigidité d'un treillis plan)
INFLUENCES = 4                    # glTF JOINTS_0 : quatre influences par sommet
ITERATIONS = 16                   # projections des contraintes par sous-pas (une seule : treillis étiré de 14 % au p99)
ITERATIONS_HYPOTHESES = (16, 4)   # nombres de projections essayés dans l'ordre, partie par partie (le juge choisit)
#   Banc distant du 06/12/2026 (lots 2 et 3, cinq livraisons) : à 16 projections, la cape des pompes devient adoptable
#   (étirement 0,83 → 0,71, pénétration 0,34 % → 0, tenue contre la gravité 53 % → 2,8 % ; à 4 : 0,92, refusée ;
#   à 8 : pénétration 1,0 %, refusée) et chaque cape adoptée s'étire moins (salut 0,48 → 0,39, saut 0,41 → 0,40,
#   au revoir 0,32 → 0,24 ; la cape de la marche est adoptée à 0,32). Mais deux petites pièces s'étirent plus à 16
#   qu'à 4 (seconde pièce du salut 0,79 → 0,98, pan de la marche 0,148 → 0,159) : aucune valeur ne vaut pour toutes,
#   le nombre de projections est une hypothèse de plus, comme l'attache.
FLEXION_EN_PAS = 4.0              # longueur de flexion du treillis bornée en dessous par FLEXION_EN_PAS × Δp
#   Banc distant du 06/12/2026 (cape de l'escrimeuse, Δp = Δ/4 = 4,5 cm, quatre itérations) : étirement p99 de la
#   cape 0,95 sans plancher, 0,81 à 1·Δp, 0,72 à 2·Δp, 0,54 à 3·Δp, 0,48 à 4·Δp (avant : 1,06) ; pénétration 0,27 → 0,02 ;
#   à 4·Δp la seconde pièce de tissu est aussi adoptée (0,94 → 0,85) ; aucun tremblement.
#   Au-delà, 6·Δp (0,47) et 8·Δp (0,40) étirent moins mais font revenir un tremblement sur la seconde pièce
#   (excédent d'inversions d'accélération 0,004 et 0,009 ; 0 à 4·Δp) : 4·Δp est le plus haut plancher sans tremblement.
LISSAGE_ROTATION = 1              # passes de moyenne des rotations sur les voisines (champ de rotations lisse)
REGULARISATION_ROTATION = 0.05    # part de Σ|d₀|² ajoutée vers la rotation précédente (torsion indéterminée)
CONTACTS_DANS_LA_BOUCLE = False   # contacts projetés à chaque itération, avant les distances
CAPSULE_SOUS_L_ATTACHE = False    # rayon de capsule plafonné à sa distance aux épingles, à chaque instant
#   Les deux lois redressent les mèches (banc distant du 06/12/2026, escrimeuse, flexion 2·Δp : mèches p99 0,65 →
#   0,33, 1,37 → 0,52, 1,99 → 0,56, 2,80 → 0,97) sans les faire adopter (peau d'origine 0,07 à 0,24) ; sur la cape,
#   les contacts dans la boucle étirent moins (0,67 → 0,60) mais laissent passer le corps (pénétration 1,1 → 2,4 %),
#   et la capsule bornée par l'attache rétrécit les épaules qui portent la cape (0,72 ; pénétration 2,6 %).
#   Désactivées tant qu'aucune livraison n'y gagne ; l'anneau rigide est neutre sur la cape (mesures identiques).
SUPPORTS = ("attache", "tronc")   # hypothèses d'attache essayées dans l'ordre, partie par partie (le juge choisit)
#   « attache » : tout le pied qui supporte ; « tronc » : réduit au tronc commun quand l'attache couvre plusieurs
#   branches. Banc distant du 06/12/2026 : le tronc fait adopter la cape du personnage du banc (suivi rigide d'un
#   bras 0,05 → 0) mais fait refuser la seconde pièce de l'escrimeuse (0,94 → 1,04 ; adoptée à 0,79 avec l'attache).
CFL_EPINGLES = 0.5                # une épingle avance d'au plus un demi-pas de treillis par sous-pas (condition de type
#                                   Courant-Friedrichs-Lewy : une contrainte ne rattrape qu'un pas de treillis par
#                                   projection ; plus vite, la nappe décroche et s'étire). Mesuré le 06/12/2026 : capes
#                                   des mouvements vifs (macarena, tennis, saltos) à 1,2–1,5 au p99 contre 0,24–0,71.
SOUS_PAS_MAX = 64                 # plafond de coût (×4 le défaut) ; le rapport dit quand il est atteint
ANNEAU_RIGIDE = True              # épingles portées par le mouvement rigide le plus proche de leurs peaux
HYPOTHESES = tuple((support, iterations) for iterations in ITERATIONS_HYPOTHESES for support in SUPPORTS)


def hypothese(valeur: Any) -> tuple[str, int]:
    """(attache, projections) d'une hypothèse donnée en couple ou par sa seule attache (ancien contrat)."""
    if isinstance(valeur, (tuple, list)):
        return str(valeur[0]), int(valeur[1])
    return str(valeur or SUPPORTS[0]), ITERATIONS


def _tirage_le_plus_eloigne(points: np.ndarray, pas: float, nombre_max: int,
                            distance_initiale: np.ndarray | None = None, premier: int | None = None) -> list[int]:
    """Indices tirés du point le plus éloigné jusqu'à ce que tout point soit à moins de `pas` d'un tiré."""
    d = np.full(len(points), np.inf) if distance_initiale is None else distance_initiale.copy()
    tires: list[int] = []
    if premier is not None:
        tires.append(int(premier))
        d = np.minimum(d, np.linalg.norm(points - points[premier], axis=1))
    while len(tires) < nombre_max and len(points) and d.max() > pas:
        i = int(np.argmax(d))
        tires.append(i)
        d = np.minimum(d, np.linalg.norm(points - points[i], axis=1))
    return tires


def _support_sur_le_tronc(peau: dict[str, Any], support: np.ndarray, aire: np.ndarray) -> np.ndarray:
    """Attache réduite à ce qui peut la porter sans se déchirer.

    Une attache qui touche plusieurs branches cinématiques sous leur ancêtre commun A (le dos et les deux bras) ne
    peut pas y être cousue partout : ces branches bougent l'une par rapport à l'autre. Le support est alors le tronc,
    c'est-à-dire A et ses ancêtres. Les contacts avec les membres deviennent des collisions. Sans sommet sur le
    tronc, la branche qui porte le plus d'aire d'attache est retenue.
    Mesuré le 06/12/2026 sur le personnage du banc : sa cape touche les deux bras, 20 épingles sur 29 y tombent, à
    0,2 à 0,3 m de tout mouvement rigide commun, et elle est refusée (« suivi rigide d'un membre éloigné accru »).
    """
    from juge_3d import secondaire

    parent = peau["parent"]
    dom = peau["j"][support, np.argmax(peau["w"][support], axis=1)]
    os_ = sorted({int(b) for b in dom})
    if len(os_) < 2:
        return support
    a = int(secondaire.ancetre_commun(os_, parent))
    if a < 0:
        return support
    tronc = set()
    b = a
    while b >= 0:
        tronc.add(b)
        b = int(parent[b])

    def branche(b: int) -> int:
        if b in tronc:
            return -1
        while int(parent[b]) != a and int(parent[b]) >= 0:
            b = int(parent[b])
        return b

    br = np.array([branche(int(b)) for b in dom])
    if len(set(br.tolist()) - {-1}) < 2:
        return support                    # une seule branche (et le tronc) : une même chaîne, rien ne se déchire
    if (br == -1).any():
        return support[br == -1]
    poids = {int(c): float(aire[support[br == c]].sum()) for c in set(br.tolist())}
    return support[br == max(poids, key=poids.get)]


def construire_nappe(peau: dict[str, Any], partie: dict[str, Any], rang: int, matiere: dict[str, Any],
                     support_mode: str = "attache", iterations: int | None = None) -> dict[str, Any]:
    """Particules, épingles, treillis et poids de la peau d'une partie."""
    from scipy.spatial import cKDTree

    from juge_3d import secondaire
    from physique_secondaire import GRAVITE, MASSE_MIN_RELATIVE

    s, aire = peau["sommets"], peau["aire"]
    v, att = partie["sommets"], partie["attache"]
    plancher = 1e-12 * peau["diag"]
    delta = partie["etendue"] / SEGMENTS
    pas = max(PAS_RELATIF * delta, math.sqrt(partie["aire"] / NAPPE_MAX))
    centre_y = float(np.average(s[v, 1], weights=np.maximum(aire[v], plancher)))
    # Épingles posées sur la PARTIE, au pied de son attache (premier anneau : g ≤ g_min + Δp/2), et non sur la surface voisine touchée :
    # elles suivent ce qui tenait la partie. Mesuré le 06/12/2026 sur les mèches de l'escrimeuse : épingles sur
    # l'épaule touchée, mèches tenues par la tête, étirement p99 0,07 → 1,2 à 1,7 (même défaut que la voie chaînes
    # corrigé le 05/12/2026). Seul le pied au-dessus du centre de masse supporte (équilibre d'un corps suspendu).
    pied = v[partie["g"] <= float(np.min(partie["g"])) + 0.5 * pas]
    support = pied[s[pied, 1] >= centre_y]
    if not len(support):
        support = pied[[int(np.argmax(s[pied, 1]))]]
    tronc_distinct = False
    if partie.get("part_membres_eloignes", 0.0) <= MELANGE_SUSPECT:
        sur_tronc = _support_sur_le_tronc(peau, support, aire)
        tronc_distinct = len(sur_tronc) != len(support)
        if support_mode == "tronc":
            support = sur_tronc
    # Épingles : attache qui supporte, au pas Δp ; puis la partie, au même pas, loin des épingles.
    i_ep = _tirage_le_plus_eloigne(s[support], pas, NAPPE_MAX, premier=int(np.argmax(s[support, 1])))
    epingles = support[i_ep]
    d0 = np.min(np.linalg.norm(s[v][:, None] - s[epingles][None], axis=-1), axis=1)
    i_libres = _tirage_le_plus_eloigne(s[v], pas, max(NAPPE_MAX - len(epingles), 1), distance_initiale=d0)
    libres = v[i_libres]
    graines = np.concatenate([epingles, libres])
    n = len(graines)
    epingle = np.zeros(n, dtype=bool)
    epingle[:len(epingles)] = True
    repos = s[graines].astype(np.float64)
    arbre = cKDTree(repos)

    # Masses : aire de la partie rangée à la particule la plus proche (une face : un pan épais en compte deux).
    _, plus_proche = arbre.query(s[v])
    aires = np.bincount(plus_proche, weights=aire[v], minlength=n)
    moyenne = float(aires[~epingle].mean()) if (~epingle).any() else float(aires.mean() or 1.0)
    masse = np.maximum(aires, MASSE_MIN_RELATIVE * moyenne) * 0.5 * matiere["masse_surfacique"]

    # Treillis : premier anneau (inextensible), au moins VOISINS_MIN voisines ; second anneau (flexion).
    liens = set(map(tuple, arbre.query_pairs(RAYON_LIENS * pas, output_type="ndarray").tolist()))
    k = min(VOISINS_MIN + 1, n)
    _, proches = arbre.query(repos, k=k)
    for i in range(n):
        for j in np.atleast_1d(proches[i])[1:]:
            liens.add((min(i, int(j)), max(i, int(j))))
    liens = np.array(sorted((a, b) for a, b in liens if not (epingle[a] and epingle[b])), dtype=np.int64)
    second = arbre.query_pairs(RAYON_FLEXION * pas, output_type="ndarray")
    deja = {(int(a), int(b)) for a, b in liens}
    flexion = np.array([(int(a), int(b)) for a, b in second
                        if (int(a), int(b)) not in deja and not (epingle[a] and epingle[b])],
                       dtype=np.int64).reshape(-1, 2)

    # Porteur des épingles : la peau d'origine de chaque graine, ou l'ancêtre commun si la partie mêle des
    # membres éloignés.
    dominant = peau["j"][epingles, np.argmax(peau["w"][epingles], axis=1)]
    porteur_commun = None
    if partie.get("part_membres_eloignes", 0.0) > MELANGE_SUSPECT:
        # Ancêtre commun de ce qui tient TOUT le pied de la partie (pas seulement les épingles qui supportent :
        # sur un pan cousu aux deux bras, le pied au-dessus du centre de masse peut ne toucher qu'un bras).
        dom_pied = peau["j"][pied, np.argmax(peau["w"][pied], axis=1)]
        commun = secondaire.ancetre_commun(list({int(b) for b in dom_pied}), peau["parent"])
        if commun >= 0:
            porteur_commun = int(commun)
    parent_noeud = porteur_commun if porteur_commun is not None else \
        int(secondaire.ancetre_commun(list({int(b) for b in dominant}), peau["parent"]))
    if parent_noeud < 0:
        parent_noeud = int(np.bincount(dominant).argmax())

    # Poids des sommets de la partie : INFLUENCES particules les plus proches, (1 − d/d₅)², normés.
    kk = min(INFLUENCES + 1, n)
    d, idx = arbre.query(s[v], k=kk)
    d, idx = np.atleast_2d(d), np.atleast_2d(idx)
    if kk > INFLUENCES:
        w = (1.0 - d[:, :INFLUENCES] / np.maximum(d[:, INFLUENCES:INFLUENCES + 1], plancher)) ** 2
        idx = idx[:, :INFLUENCES]
    else:
        w = np.ones_like(d)
    somme = w.sum(axis=1, keepdims=True)
    w = np.where(somme > 0, w / np.where(somme > 0, somme, 1.0), 0.0)
    w[somme[:, 0] <= 0, 0] = 1.0
    if idx.shape[1] < INFLUENCES:
        idx = np.pad(idx, ((0, 0), (0, INFLUENCES - idx.shape[1])))
        w = np.pad(w, ((0, 0), (0, INFLUENCES - w.shape[1])))

    l0 = np.linalg.norm(repos[liens[:, 0]] - repos[liens[:, 1]], axis=1)
    lf = np.linalg.norm(repos[flexion[:, 0]] - repos[flexion[:, 1]], axis=1) if len(flexion) else np.zeros(0)
    mf = 0.5 * (masse[flexion[:, 0]] + masse[flexion[:, 1]]) if len(flexion) else np.zeros(0)
    # Longueur de flexion effective : un pli plus serré que la maille n'est pas représentable (Nyquist) ; la peau
    # interpolée entre particules s'y écrase. Mesuré le 06/12/2026 sur la cape de l'escrimeuse (pas 4,5 cm,
    # c = 2,5 cm) : second anneau replié à 0,72 de son repos dès la première image, pli qui s'ouvre et se ferme
    # (0,86 au p99), arêtes de la peau comprimées puis étirées (p99 0,87) alors que le premier anneau tient.
    c_eff = max(matiere["longueur_de_flexion"], FLEXION_EN_PAS * pas)
    b = (mf / np.maximum(lf, plancher)) * GRAVITE * c_eff ** 3
    souplesse = lf ** 3 / np.maximum(b, 1e-30)
    voisins = [[] for _ in range(n)]
    for a, c in liens.tolist():
        voisins[a].append(c)
        voisins[c].append(a)
    return {"rang": rang, "sommets": v, "graines": graines, "epingle": epingle, "repos": repos, "masse": masse,
            "liens": liens, "l0": l0, "flexion": flexion, "lf": lf, "souplesse_flexion": souplesse,
            "voisins": voisins, "pas": pas, "delta": delta, "parent": parent_noeud, "porteur_commun": porteur_commun,
            "support": support_mode, "tronc_distinct": tronc_distinct,
            "iterations": int(iterations or ITERATIONS),
            "os_locaux": idx, "poids": w, "matiere": matiere}


def sous_pas_cfl(peau: dict[str, Any], nappe: dict[str, Any], k_images: np.ndarray, sous_pas: int) -> int:
    """Sous-pas par image pour que les épingles avancent d'au plus `CFL_EPINGLES` pas de treillis par sous-pas :
    au moins `sous_pas`, au plus `SOUS_PAS_MAX`."""
    if len(k_images) < 2:
        return sous_pas
    pos, _ = _poses_epingles(peau, nappe, k_images)
    if not pos.size:
        return sous_pas
    d_max = float(np.linalg.norm(np.diff(pos, axis=0), axis=-1).max())
    besoin = int(math.ceil(d_max / max(CFL_EPINGLES * float(nappe["pas"]), 1e-9)))
    return int(min(SOUS_PAS_MAX, max(sous_pas, besoin)))


def _poses_epingles(peau: dict[str, Any], nappe: dict[str, Any], k: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Positions (T, e, 3) et rotations (T, e, 3, 3) des épingles sous les matrices de peau k (T, n_art, 4, 4)."""
    from physique_secondaire import orthonormer

    g = nappe["graines"][nappe["epingle"]]
    p = nappe["repos"][nappe["epingle"]]
    if nappe["porteur_commun"] is not None:
        kc = k[:, nappe["porteur_commun"]]
        pos = np.einsum("tij,ej->tei", kc[:, :3, :3], p) + kc[:, None, :3, 3]
        rot = np.repeat(orthonormer(kc[:, :3, :3])[:, None], len(p), axis=1)
        return pos, rot
    a = np.einsum("ei,teirc->terc", peau["w"][g], k[:, peau["j"][g]][:, :, :, :3, :])
    pos = np.einsum("terc,ec->ter", a[..., :3], p) + a[..., 3]
    if not ANNEAU_RIGIDE or len(p) < 3:
        return pos, orthonormer(a[..., :3])
    # Anneau d'attache rigide : mouvement rigide le plus proche (Kabsch pondéré par la masse) des peaux d'origine.
    # Les liens entre deux épingles sont exclus du treillis ; si chaque épingle suit sa propre peau mêlée
    # (tête, cou, épaule), leurs distances mutuelles changent et le premier anneau libre se déchire.
    m = nappe["masse"][nappe["epingle"]]
    m = m / m.sum()
    c0 = m @ p
    ct = np.einsum("e,tei->ti", m, pos)
    h = np.einsum("e,tei,ej->tij", m, pos - ct[:, None], p - c0)
    r = orthonormer(h)
    pos_r = np.einsum("tij,ej->tei", r, p - c0) + ct[:, None]
    return pos_r, np.repeat(r[:, None], len(p), axis=1)


def _flechir(x: np.ndarray, w: np.ndarray, flexion: np.ndarray, lf: np.ndarray, alpha: np.ndarray,
             couleurs: list[np.ndarray]) -> None:
    """Flexion par le second anneau : distances XPBD de souplesse α/h² (sans multiplicateur cumulé : petits pas)."""
    for sel in couleurs:
        a, b = flexion[sel, 0], flexion[sel, 1]
        d = x[b] - x[a]
        l = np.linalg.norm(d, axis=1)
        denom = w[a] + w[b] + alpha[sel]
        ok = (l > 1e-12) & (denom > 0)
        corr = np.where(ok, (l - lf[sel]) / np.where(ok, denom * l, 1.0), 0.0)[:, None] * d
        x[a] += w[a][:, None] * corr
        x[b] -= w[b][:, None] * corr


def _contacts(x: np.ndarray, ep: np.ndarray, a: np.ndarray, b: np.ndarray, r_eff: np.ndarray) -> None:
    """Sort chaque particule libre de la capsule la plus pénétrée (rayon plafonné à sa distance de repos)."""
    ab = b - a
    l2 = np.maximum(np.einsum("ck,ck->c", ab, ab), 1e-30)
    tt = np.clip(np.einsum("nck,ck->nc", x[:, None, :] - a[None], ab) / l2, 0.0, 1.0)
    proj = a[None] + tt[..., None] * ab[None]
    dv = x[:, None, :] - proj
    dist = np.linalg.norm(dv, axis=-1)
    prof = r_eff - dist
    prof[ep] = -np.inf
    pire = np.argmax(prof, axis=1)
    dedans = prof[np.arange(len(x)), pire] > 0
    if dedans.any():
        i = np.flatnonzero(dedans)
        c = pire[i]
        x[i] = proj[i, c] + dv[i, c] / np.maximum(dist[i, c], 1e-12)[:, None] * r_eff[i, c][:, None]


def simuler_nappe(peau: dict[str, Any], nappe: dict[str, Any], k: np.ndarray, caps: dict[str, np.ndarray] | None,
                  h: float, pre_roulement: int, sous_pas: int | None = None) -> np.ndarray:
    """Positions des particules à chaque instant d'échantillonnage (même contrat que `simuler` des chaînes)."""
    from physique_secondaire import CX_PLAQUE, GRAVITE, RHO_AIR, SOUS_PAS, _colorier, _projeter_distances
    from juge_3d import secondaire

    ep = nappe["epingle"]
    pos_ep, _ = _poses_epingles(peau, nappe, k)
    # État initial : la peau d'origine de chaque graine au premier instant.
    g = nappe["graines"]
    x = secondaire.poser(nappe["repos"], peau["j"][g], peau["w"][g], k[0])
    x[ep] = pos_ep[0]
    vit = np.zeros_like(x)
    w = np.where(ep, 0.0, 1.0 / nappe["masse"])
    gravite = np.array([0.0, -GRAVITE, 0.0])
    kappa = 0.5 * RHO_AIR * CX_PLAQUE / nappe["matiere"]["masse_surfacique"]
    liens, l0 = nappe["liens"], nappe["l0"]
    couleurs = _colorier(liens, len(x))
    flexion, lf = nappe["flexion"], nappe["lf"]
    couleurs_f = _colorier(flexion, len(x)) if len(flexion) else []
    alpha_f = nappe["souplesse_flexion"] / (h * h)
    voisins = nappe["voisins"]
    largeur = max(len(vv) for vv in voisins) if voisins else 0
    tableau = np.full((len(x), max(largeur, 1)), -1, dtype=np.int64)
    for i, vv in enumerate(voisins):
        tableau[i, :len(vv)] = vv
    present = tableau >= 0
    tableau = np.where(present, tableau, np.arange(len(x))[:, None])
    sorties = []
    for t in range(len(k)):
        vit[~ep] += gravite * h
        # Normale de la nappe : plus petite direction propre des décalages vers les voisines.
        dvois = (x[tableau] - x[:, None]) * present[..., None]
        cov = np.einsum("nki,nkj->nij", dvois, dvois)
        normale = np.linalg.eigh(cov)[1][:, :, 0]
        v_n = np.einsum("ij,ij->i", vit, normale)[:, None] * normale
        frein = np.minimum(1.0, kappa * h * np.linalg.norm(v_n, axis=1))
        vit -= frein[:, None] * v_n
        x_prec = x.copy()
        x = x + vit * h
        x[ep] = pos_ep[t]
        caps_t = None
        if caps is not None:
            ca, cb = caps["a"][t], caps["b"][t]
            r_t = caps["rayon"]
            if CAPSULE_SOUS_L_ATTACHE and ep.any():
                # Une capsule approche le corps de l'intérieur : elle ne peut pas contenir la surface où la partie
                # est attachée (les épingles sont des points de peau). Sinon aucun placement ne satisfait à la fois
                # le contact et le lien vers l'épingle. Mesuré le 06/12/2026 : mèche posée sur l'épaule, épingles
                # sur la tête, capsule d'épaule (10 cm) qui avale la racine quand l'épaule monte.
                ab = cb - ca
                l2 = np.maximum(np.einsum("ck,ck->c", ab, ab), 1e-30)
                pe = pos_ep[t]
                tt = np.clip(np.einsum("eck,ck->ec", pe[:, None, :] - ca[None], ab) / l2, 0.0, 1.0)
                d_ep = np.linalg.norm(pe[:, None, :] - (ca[None] + tt[..., None] * ab[None]), axis=-1).min(axis=0)
                r_t = np.minimum(r_t, d_ep[None, :])
            caps_t = (ca, cb, r_t)
        # Contacts projetés DANS la boucle, avant les distances : un contact appliqué après les contraintes les
        # écrase. Mesuré le 06/12/2026 sur une mèche de l'escrimeuse (223 particules) : liens voisins des épingles
        # étirés de 115 % au p99 par la capsule du cou qui balaie la racine ; sans capsules, 6 %.
        for _ in range(nappe.get("iterations", ITERATIONS)):
            if caps_t is not None and CONTACTS_DANS_LA_BOUCLE:
                _contacts(x, ep, *caps_t)
            _projeter_distances(x, w, liens, l0, couleurs)
            _flechir(x, w, flexion, lf, alpha_f, couleurs_f)
        if caps_t is not None and not CONTACTS_DANS_LA_BOUCLE:
            _contacts(x, ep, *caps_t)
        x[ep] = pos_ep[t]
        vit = (x - x_prec) / h
        if t >= pre_roulement and (t - pre_roulement) % (sous_pas or SOUS_PAS) == 0:
            sorties.append(x.copy())
    return np.array(sorties)


def rotations_nappe(nappe: dict[str, Any], x: np.ndarray, rot_epingles: np.ndarray, r_initiale: np.ndarray
                    ) -> np.ndarray:
    """Rotation de chaque os (T, n, 3, 3) : Kabsch des décalages vers les voisines, régularisé vers l'image
    précédente ; les épingles prennent la rotation du corps qui les porte."""
    from physique_secondaire import orthonormer

    rep, ep = nappe["repos"], nappe["epingle"]
    voisins = nappe["voisins"]
    n = len(rep)
    largeur = max(1, max((len(vv) for vv in voisins), default=1))
    tableau = np.full((n, largeur), -1, dtype=np.int64)
    for i, vv in enumerate(voisins):
        tableau[i, :len(vv)] = vv
    present = (tableau >= 0)[..., None]
    tableau = np.where(tableau >= 0, tableau, np.arange(n)[:, None])
    d0 = (rep[tableau] - rep[:, None]) * present
    mu = REGULARISATION_ROTATION * np.einsum("nki,nki->n", d0, d0)
    sortie = np.empty((len(x), n, 3, 3))
    r_prec = np.repeat(r_initiale[None], n, axis=0) if r_initiale.ndim == 2 else r_initiale.copy()
    for t in range(len(x)):
        d = (x[t][tableau] - x[t][:, None]) * present
        m = np.einsum("nki,nkj->nij", d, d0) + mu[:, None, None] * r_prec
        r = orthonormer(m)
        r[ep] = rot_epingles[t]
        # Champ de rotations lissé sur les voisines : deux particules voisines qui tournent différemment écartent
        # les sommets posés entre elles (décalage jusqu'à Δp). Mesuré le 06/12/2026 sur la cape : étirement p99
        # 0,87 → 0,81 avec une passe.
        for _ in range(LISSAGE_ROTATION):
            lisse = orthonormer(r + np.einsum("nk,nkij->nij", present[..., 0].astype(float), r[tableau]))
            lisse[ep] = rot_epingles[t]
            r = lisse
        sortie[t] = r
        r_prec = r
    return sortie


def cuire_nappes(peau: dict[str, Any], nappes: list[dict[str, Any]], mondes: dict[int, list[np.ndarray]],
                 instants: dict[int, np.ndarray], repos_mondes: list[np.ndarray] | None, sortie: Path
                 ) -> dict[str, Any]:
    """Écrit le GLB : un nœud par particule (enfant de l'os porteur de sa nappe), peaux, poids et pistes.

    `mondes[rang_animation][i]` : repères monde (T, n_i, 4, 4) des os de la nappe i ; `repos_mondes` : repères de la
    pose rangée (drapé d'une livraison statique), sinon la liaison portée par l'os porteur."""
    from juge_3d import secondaire
    from monde import animation_gltf
    from physique_secondaire import _ajouter_accesseur, _globaux_noeuds, _trs

    gltf = copy.deepcopy(peau["gltf"])
    binaire = bytearray(peau["binaire"])
    noeuds = gltf["nodes"]
    nj = len(peau["articulations"])
    k_repos = secondaire.matrices_de_peau(peau, None, np.zeros(1))
    debut, noeud_de = [], []
    for i_n, nappe in enumerate(nappes):
        debut.append(sum(len(x["repos"]) for x in nappes[:i_n]))
        parent = peau["articulations"][nappe["parent"]]
        premiers = len(noeuds)
        ids = premiers + np.arange(len(nappe["repos"]))
        noeud_de.append(ids)
        g_parent = _globaux_noeuds(peau, k_repos, np.array([nappe["parent"]]))[0, 0]
        for i in range(len(nappe["repos"])):
            if repos_mondes is None:
                b = np.eye(4)
                b[:3, 3] = nappe["repos"][i]
                monde = k_repos[0, nappe["parent"]] @ b
            else:
                monde = repos_mondes[i_n][i]
            t, q, sc = _trs(np.linalg.inv(g_parent) @ monde)
            noeud = {"name": "secondaire_nappe%d_%d" % (nappe["rang"], i),
                     "translation": [float(c) for c in t], "rotation": [float(c) for c in q],
                     "extras": {secondaire.MARQUE: {"nappe": int(nappe["rang"]), "particule": int(i),
                                                    "epingle": bool(nappe["epingle"][i])}}}
            if np.abs(sc - 1.0).max() > 1e-6:
                noeud["scale"] = [float(c) for c in sc]
            noeuds.append(noeud)
        noeuds[parent].setdefault("children", []).extend(int(c) for c in ids)
    total = sum(len(x["repos"]) for x in nappes)
    touche = np.zeros(len(peau["sommets"]), dtype=bool)
    for nappe in nappes:
        touche[nappe["sommets"]] = True
    touche_brut = touche[peau["inverse"]]
    ecritures, peaux_modifiees = [], {}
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
            for nappe in nappes:
                for p in nappe["repos"]:
                    b = np.eye(4)
                    b[:3, 3] = p
                    nouvelles.append((np.linalg.inv(b) @ m).T)
            ibm = np.concatenate([ibm[:ancien], np.array(nouvelles)]).reshape(-1, 16)
            skin["inverseBindMatrices"] = _ajouter_accesseur(gltf, binaire, ibm, "MAT4")
            skin["joints"] = list(skin["joints"]) + [int(c) for ids in noeud_de for c in ids]
            peaux_modifiees[i_peau] = ancien
        ancien = peaux_modifiees[i_peau]
        brut = gltf["meshes"][prim["maillage"]]["primitives"][prim["primitive"]]
        j_brut = secondaire.outils_rig._accesseur(gltf, binaire, brut["attributes"]["JOINTS_0"]).astype(np.int64)
        w_brut = secondaire.outils_rig._accesseur(gltf, binaire, brut["attributes"]["WEIGHTS_0"])
        j_brut, w_brut = j_brut.copy(), w_brut.copy()
        for i_n, nappe in enumerate(nappes):
            ligne = np.full(len(peau["sommets"]), -1, dtype=np.int64)
            ligne[nappe["sommets"]] = np.arange(len(nappe["sommets"]))
            li_tous = ligne[peau["inverse"][d0:d1]]
            bruts = np.flatnonzero(li_tous >= 0)
            li = li_tous[bruts]
            w_g = nappe["poids"][li]
            j_brut[bruts] = np.where(w_g > 0, ancien + debut[i_n] + nappe["os_locaux"][li], 0)
            w_brut[bruts] = w_g
        attrs = brut["attributes"]
        code_j = 5121 if len(gltf["skins"][i_peau]["joints"]) <= 256 else 5123
        attrs["JOINTS_0"] = _ajouter_accesseur(gltf, binaire, j_brut, "VEC4", code_j, cible=34962)
        attrs["WEIGHTS_0"] = _ajouter_accesseur(gltf, binaire, w_brut.astype(np.float32), "VEC4", 5126, cible=34962)
        kx = 1
        while "JOINTS_%d" % kx in attrs:
            wk = secondaire.outils_rig._accesseur(gltf, binaire, attrs["WEIGHTS_%d" % kx]).copy()
            wk[touche_brut[d0:d1]] = 0.0
            attrs["WEIGHTS_%d" % kx] = _ajouter_accesseur(gltf, binaire, wk.astype(np.float32), "VEC4", 5126,
                                                        cible=34962)
            kx += 1
        ecritures.append({"noeud": prim["noeud"], "sommets_modifies": int(touche_brut[d0:d1].sum())})
    pistes = 0
    for rang_a, par_nappe in mondes.items():
        animation = gltf["animations"][rang_a]
        t = instants[rang_a]
        anim = next(a for a in peau["animations"] if a["rang"] == rang_a)
        k_t = secondaire.matrices_de_peau(peau, anim, t)
        entree = _ajouter_accesseur(gltf, binaire, t.astype(np.float32), "SCALAR", bornes=True)
        for i_n, nappe in enumerate(nappes):
            g_parent = _globaux_noeuds(peau, k_t, np.array([nappe["parent"]]))[:, 0]
            locale = np.linalg.inv(g_parent)[:, None] @ par_nappe[i_n]
            for i in range(len(nappe["repos"])):
                trs = [_trs(mm) for mm in locale[:, i]]
                tt = np.array([a[0] for a in trs])
                qq = np.array([a[1] for a in trs])
                for j in range(1, len(qq)):
                    if qq[j] @ qq[j - 1] < 0:
                        qq[j] = -qq[j]
                for chemin, valeurs, type_ in (("translation", tt, "VEC3"), ("rotation", qq, "VEC4")):
                    acc = _ajouter_accesseur(gltf, binaire, valeurs, type_)
                    animation["samplers"].append({"input": entree, "output": acc, "interpolation": "LINEAR"})
                    animation["channels"].append({"sampler": len(animation["samplers"]) - 1,
                                                  "target": {"node": int(noeud_de[i_n][i]), "path": chemin}})
                    pistes += 1
    sortie.parent.mkdir(parents=True, exist_ok=True)
    provisoire = sortie.with_suffix(".provisoire.glb")
    animation_gltf._ecrire(provisoire, gltf, binaire)
    provisoire.replace(sortie)
    return {"noeuds_ajoutes": int(total), "os_ajoutes": int(total), "pistes": pistes, "primitives": ecritures}


def _mondes(rot: np.ndarray, x: np.ndarray) -> np.ndarray:
    m = np.zeros(x.shape[:2] + (4, 4))
    m[..., :3, :3] = rot
    m[..., :3, 3] = x
    m[..., 3, 3] = 1.0
    return m


def essayer_nappes(peau: dict[str, Any], parties: list[dict[str, Any]], retenus: list[int],
                   matieres: dict[int, str] | str | None, rapport: dict[str, Any], candidat: Path,
                   supports: dict[int, str] | None = None) -> dict[str, Any]:
    """Même contrat que `physique_secondaire._essayer`, par la voie nappe ; `supports` : hypothèse par partie
    (couple attache, projections de `HYPOTHESES`, ou la seule attache ; la première par défaut)."""
    from juge_3d import secondaire
    from physique_secondaire import (DRAPE_S, FORME_VERS_MATIERE, MATIERES, PRE_ROULEMENT_S, SOUS_PAS, _r,
                                     _capsules_effectives, orthonormer, parametres_matiere)

    nappes = []
    for rang in retenus:
        p = parties[rang]
        nom = matieres if isinstance(matieres, str) else (matieres or {}).get(rang)
        lue = nom in MATIERES
        nom = nom if lue else FORME_VERS_MATIERE[p["forme"]]
        matiere = parametres_matiere(nom, p)
        rapport["parties"][rang]["matiere"] = {kk: (_r(vv) if isinstance(vv, float) else vv)
                                               for kk, vv in matiere.items()}
        rapport["parties"][rang]["matiere"]["lue"] = lue
        attache, projections = hypothese((supports or {}).get(rang, HYPOTHESES[0]))
        nappe = construire_nappe(peau, p, rang, matiere, attache, projections)
        nappes.append(nappe)
        rapport["parties"][rang]["nappe"] = {
            "particules": int(len(nappe["repos"])), "epingles": int(nappe["epingle"].sum()),
            "liens": int(len(nappe["liens"])), "flexion": int(len(nappe["flexion"])), "pas": _r(nappe["pas"]),
            "porteur": peau["noms"][nappe["parent"]], "support": nappe["support"],
            "tronc_distinct": nappe["tronc_distinct"], "iterations": nappe["iterations"],
            "porteur_commun": peau["noms"][nappe["porteur_commun"]] if nappe["porteur_commun"] is not None else None}
    if not nappes:
        return {"motif": "aucune nappe construite"}
    tout_libre = np.zeros(len(peau["sommets"]), dtype=bool)
    for p in parties:
        tout_libre[p["sommets"]] = True

    def capsules_posees(caps: dict[str, np.ndarray], k: np.ndarray) -> dict[str, np.ndarray] | None:
        if not caps:
            return None
        kc = k[:, caps["os"]]
        return {"a": np.einsum("tcij,cj->tci", kc[:, :, :3, :3], caps["a"]) + kc[:, :, :3, 3],
                "b": np.einsum("tcij,cj->tci", kc[:, :, :3, :3], caps["b"]) + kc[:, :, :3, 3],
                "rayon": caps["rayon"]}

    caps_par_nappe = [_capsules_effectives(peau, tout_libre, nappe["repos"]) for nappe in nappes]
    mondes, instants, repos_mondes = {}, {}, None
    sous_pas_utilises: list[int] = []
    if peau["animations"]:
        for anim in peau["animations"]:
            t_images = secondaire.instants_du_clip(anim)
            h_image = float(np.median(np.diff(t_images))) if len(t_images) > 1 else 1.0 / secondaire.CADENCE
            k_img = secondaire.matrices_de_peau(peau, anim, t_images)
            par_nappe = []
            grilles: dict[int, tuple[np.ndarray, float, int]] = {}
            for nappe, caps in zip(nappes, caps_par_nappe):
                n_sous = sous_pas_cfl(peau, nappe, k_img, SOUS_PAS)
                sous_pas_utilises.append(n_sous)
                if n_sous not in grilles:
                    h = h_image / n_sous
                    pre = int(round(PRE_ROULEMENT_S / h))
                    t_sous = np.concatenate([np.full(pre, t_images[0]),
                                             np.linspace(t_images[0], t_images[-1], (len(t_images) - 1) * n_sous + 1)])
                    grilles[n_sous] = (secondaire.matrices_de_peau(peau, anim, t_sous), h, pre)
                k, h, pre = grilles[n_sous]
                x = simuler_nappe(peau, nappe, k, capsules_posees(caps, k), h, pre, n_sous)[:len(t_images)]
                _, rot_ep = _poses_epingles(peau, nappe, k_img)
                r0 = orthonormer(k_img[0, nappe["parent"], :3, :3])
                par_nappe.append(_mondes(rotations_nappe(nappe, x, rot_ep, r0), x))
            mondes[anim["rang"]] = par_nappe
            instants[anim["rang"]] = t_images
    else:
        h = 1.0 / (secondaire.CADENCE * SOUS_PAS)
        pas = int(round(DRAPE_S / h))
        k = np.repeat(secondaire.matrices_de_peau(peau, None, np.zeros(1)), pas + 1, axis=0)
        repos_mondes = []
        for nappe, caps in zip(nappes, caps_par_nappe):
            x = simuler_nappe(peau, nappe, k, capsules_posees(caps, k), h, pas)[-1:]
            _, rot_ep = _poses_epingles(peau, nappe, k[:1])
            r0 = orthonormer(k[0, nappe["parent"], :3, :3])
            repos_mondes.append(_mondes(rotations_nappe(nappe, x, rot_ep, r0), x)[0])
    simulation = {"voie": "nappe", "particules": int(sum(len(x["repos"]) for x in nappes)),
                  "liens": int(sum(len(x["liens"]) for x in nappes)),
                  "sous_pas_par_image": SOUS_PAS, "sous_pas_par_nappe_cfl": sous_pas_utilises,
                  "plafond_sous_pas_atteint": bool(sous_pas_utilises) and max(sous_pas_utilises) >= SOUS_PAS_MAX,
                  "pre_roulement_s": PRE_ROULEMENT_S,
                  "statique": not peau["animations"]}
    try:
        ecriture = cuire_nappes(peau, nappes, mondes, instants, repos_mondes, candidat)
    except Exception as erreur:  # noqa: BLE001 - une écriture qui échoue laisse le fichier tel quel
        candidat.unlink(missing_ok=True)
        return {"motif": "écriture impossible : %s: %s" % (type(erreur).__name__, erreur)}
    return {"simulation": simulation, "ecriture": ecriture}
