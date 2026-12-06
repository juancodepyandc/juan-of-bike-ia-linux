"""Physique secondaire d'un GLB skinné : trouver les parties libres, puis mesurer comment elles suivent le corps.

Exigence `physique_secondaire` (décision du 20/11/2026 : un rig complet comprend la physique secondaire). Une
partie LIBRE est une région de la surface qui doit suivre le corps avec inertie plutôt que rigidement : un pan
mince ou pendant, loin du squelette le long de la surface, tenu au corps par une ligne ou une petite zone (cape,
cheveux longs, queue, jupe, oreille tombante, ruban). Ce module la trouve sans rien savoir du sujet, puis la
mesure en JOUANT le clip.

**Trouver les parties libres (géométrie seule, aucun nom).** Le maillage est soudé comme le soude le juge.

1. *Os et segments.* Un os est une articulation qui porte un poids (le fichier dit lui-même ce qui déforme). Son
   segment va de son centre, en pose de liaison, au centre de chacun de ses enfants ; un os terminal se prolonge
   dans la direction de son parent, de la longueur de son parent au plus.
2. *Attache visible* (épreuve de Baran et Popović, 2007, lue sur la topologie comme dans `poids_de_peau`). Chaque
   sommet a un os le plus proche dans l'espace ; un morceau de surface d'une même étiquette est VU par son os
   s'il contient un point d'appui de l'os (le sommet le plus proche d'un point du segment).
3. *Détour.* d_surface(v) = min sur les attaches a de |a − os(a)| + g(a, v), g distance géodésique sur le
   graphe des arêtes : le plus court chemin vers le squelette qui reste SUR la surface. d_espace(v) : distance
   au segment le plus proche. Le détour δ = d_surface / d_espace vaut 1 partout où l'os voit la surface (tout
   un membre, même plié), et grandit sur un pan qui ne peut rejoindre le squelette qu'en remontant jusqu'à son
   attache : le bas d'une cape est à 30 cm de la jambe dans l'espace, à plus d'un mètre le long du tissu.
4. *Cœur et partie.* Le cœur est la surface où δ ≥ π/2 (`DETOUR_LIBRE`, définition : le rapport du demi-cercle
   à son diamètre ; la surface doit contourner au moins la moitié d'un obstacle pour rejoindre l'os le plus
   proche). Une partie est un morceau d'un seul tenant de surface NON VUE (hors des morceaux attachés) qui
   contient du cœur ; son ATTACHE est la surface vue qui la borde. Mesuré le 21/11/2026 sur l'escrimeuse animée du
   banc : la cape (2,06 m²) et la chevelure (1,55 m²) sortent seules, le corps reste à δ = 1.
5. *Une partie, pas un creux.* Elle n'est gardée que si elle dépasse de son attache d'au moins le rayon du membre
   qui la porte (distance médiane de l'attache à son os), d'au moins le rayon de l'attache elle-même (moitié de
   sa plus grande dimension), et d'au moins `SEGMENTS` fois la tolérance de contact du juge (une chaîne de six
   segments dont chacun bouge d'une quantité mesurable) : sinon c'est une poche entre deux doigts ou un pli, pas
   un pan qui se balance (définition ; mesuré le 21/11/2026 : les creux des mains font 1,2 à 3,1 cm, les mèches
   14 cm, la cape 98 cm). Une livraison sans partie libre le dit.

Les os qu'une étape de physique secondaire a ajoutés portent la marque `extras.aurora_secondaire` (glTF 2.0 :
`extras` est le champ réservé aux applications). Ils ne comptent pas dans le squelette du corps : sans quoi une
cape portée par sa propre chaîne serait « vue » par ses os et cesserait d'être une partie libre. Les mêmes
parties sont donc trouvées avant et après la cuisson.

Chaque partie porte aussi ses poids d'origine : les os qui la dominent, et la part de son aire dont les deux
plus forts os sont des membres ÉLOIGNÉS (aucun n'est l'ancêtre de l'autre, et leur ancêtre commun est à plus
d'une génération de chacun) : une cape tenue par les deux bras est suspecte.

**Mesurer, en jouant le clip** (échantillonné selon glTF 2.0 par `juge_3d.mouvement`, peau par mélange linéaire
x = Σ wᵢ·Gᵢ·IBMᵢ·v) :

- *repère de l'attache* : la transformation rigide (Kabsch) qui porte au mieux les sommets de l'attache depuis
  le premier instant ; son résidu, rapporté à la taille de l'attache, dit si l'attache elle-même est déchirée
  (deux membres qui la tirent chacun de son côté) ;
- *retard* : corrélation décalée, point par point, entre la vitesse réelle de l'extrémité de la partie et celle
  qu'elle aurait si ses chaînes de physique secondaire étaient soudées à l'os du corps qui les porte ; sans
  physique secondaire les deux sont la même (retard nul, corrélation 1), une partie inertielle culmine avec un
  retard positif ;
- *suivi rigide d'un membre éloigné* : pour chaque point de l'extrémité, l'os du corps dont le mouvement rigide
  l'explique le mieux et le résidu, rapporté au mouvement propre du point. Un os éloigné n'est ni le porteur de
  l'attache (l'os qui explique le mieux l'attache) ni un de ses ancêtres ;
- *pénétration* dans le corps : capsules inscrites dans le corps (segment de chaque os du corps, rayon : 10ᵉ
  centile des distances des sommets vus qu'il porte, donc dedans), posées à chaque instant ; un point qui y entre
  plus profond que la tolérance de contact du juge, et n'y était pas au premier instant, pénètre ;
- *tenue contre la gravité* (ajout du 06/12/2026) : un pan suspendu n'a qu'une attache pour le tenir ; sans appui,
  il ne peut se trouver AU-DESSUS du point le plus haut de son attache que lancé, en vol balistique, et un vol qui
  culmine à H au-dessus d'un niveau n'y reste que 2·√(2H/g) (la traînée et la tension du tissu, tirées vers
  l'attache plus basse, ne font que l'abréger). Un point de la partie est TENU contre la gravité pendant toute une
  excursion au-dessus de ce niveau (au-delà de la tolérance de contact) qui dure plus que ce vol, plus une image,
  sans appui sur le corps (aucun point du corps posé à moins de l'espacement des points du corps plus la tolérance
  de contact). Défaut mesuré qui l'a fait ajouter : pendant des pompes, la peau du rig colle la cape aux bras et
  la tend des mains jusqu'au-dessus de la tête, comme un drap porté par des perches ; aucune autre mesure ne le
  voyait ;
- *étirement* des arêtes de la partie, |ℓ/ℓ₀ − 1| depuis le premier instant, centile pondéré par la longueur ;
- *énergie et tremblement* : plus grande vitesse d'un point de la partie rapportée à la plus grande vitesse d'un
  point du corps ; rapport d'énergie haute fréquence Σ|x(t+1) − 2x(t) + x(t−1)|² / Σ|x(t+1) − x(t)|² de la
  partie, rapporté au même rapport sur son suivi rigide, et part des instants où l'accélération fait un zigzag
  d'une image à l'autre (cosinus < −1/2 avec l'accélération d'avant ET avec celle d'après : un tremblement).
  Correction du 05/12/2026 : le critère d'un seul couple comptait chaque passage par zéro d'une oscillation lisse
  (une partie qui se balance à 5 Hz, six images par période, rendait 33 % d'« inversions » sans aucun tremblement).
  Avec deux couples, une sinusoïde d'au moins quatre images par période (≤ 7,5 Hz à 30 images/s) rend 0 et une
  alternance pure (fréquence de Nyquist) rend 1.

Le module mesure ; il ne juge pas. Les `constats` disent en mots ce que les mesures montrent, à des bornes de
DÉFINITION écrites ci-dessous ; les seuils de refus sont ceux des contrôles du verdict.

Usage :
    python -m juge_3d.secondaire FICHIER [FICHIER...]
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d import rig as outils_rig

SCHEMA = "aurora.juge-3d.secondaire.v1"

# Définitions (pas des seuils de qualité).
DETOUR_LIBRE = math.pi / 2          # demi-cercle / diamètre : la surface contourne au moins la moitié d'un obstacle
SOUDURE_RELATIVE = outils_rig.SOUDURE_RELATIVE
CONTACT_RELATIF = 0.005             # même tolérance de contact que `solidite` (0,5 % de la diagonale)
CADENCE = 30.0                      # instants par seconde, comme `juge_3d.mouvement`
INSTANTS_MAX = 721                  # au-delà, cadence abaissée (24 s à 30 images/s), comme `juge_3d.mouvement`
POINTS_PAR_PARTIE = 2048            # points de mesure tirés sur une partie (au prorata de l'aire)
POINTS_D_ATTACHE = 512              # points de mesure tirés sur l'attache
POINTS_DU_CORPS = 2048              # points du corps pour la vitesse de référence
EXTREMITE = 2.0 / 3.0               # l'extrémité : le tiers de la partie le plus loin de l'attache (définition)
RETARD_MAX_S = 1.0                  # retards examinés : jusqu'à une seconde
CENTILE_INSCRIT = 10.0              # capsule inscrite : 10ᵉ centile des distances de la peau vue à son os
RESIDU_RIGIDE = 0.10                # un point suit RIGIDEMENT un os quand il s'écarte de son mouvement rigide de
#                                     moins d'un dixième de son propre mouvement (définition, à étalonner)
MOUVEMENT_PROPRE_MIN = CONTACT_RELATIF   # un point qui bouge moins que la tolérance de contact n'a pas de mouvement
#                                          propre mesurable : il n'entre pas dans le suivi rigide
BRUIT_ACCELERATION = 4.0 * 2.0 ** -23  # |x(t+1) − 2x(t) + x(t−1)| d'un point immobile écrit en flottants 32 bits
#                                     (glTF) : jusqu'à 4 ε (ε = 2⁻²³, IEEE 754 binary32) de la taille de la scène ;
#                                     une accélération plus petite est du bruit d'arrondi, pas un tremblement
INVERSION = -0.5                    # cosinus entre deux accélérations successives au-dessous duquel elle s'inverse
#                                     (un zigzag : inversion avec l'image d'avant et avec celle d'après)
SEGMENTS = 6                        # segments d'une chaîne : le mode n d'une chaîne pendante demande au moins 2n
#                                     segments (Nyquist) ; six résolvent ses trois premiers modes
MARQUE = "aurora_secondaire"        # clé `extras` des nœuds ajoutés par la physique secondaire
MELANGE_SUSPECT = 0.25              # part de l'aire dont les poids mêlent deux membres éloignés au-delà de laquelle
#                                     la partie est suspecte (définition : un quart de l'aire, borne des constats)
INFLUENCES_MAX = 8                  # influences lues par sommet (deux jeux JOINTS/WEIGHTS)
CENTILES = (50.0, 95.0, 99.0)
GRAVITE = 9.80665                   # m/s², pesanteur normale (3ᵉ CGPM, 1901) ; glTF 2.0 : +Y est le haut


def _r(v: Any, chiffres: int = 6) -> Any:
    if v is None:
        return None
    v = float(v)
    return round(v, chiffres) if math.isfinite(v) else None


# --------------------------------------------------------------------------- lecture de la peau

def lire_peau(source: str | Path) -> dict[str, Any]:
    """Peau d'un GLB : primitives skinnées, squelette (liaison et hiérarchie), maillage soudé, animations.

    Lève ValueError avec un motif quand le fichier n'a pas de peau lisible.
    """
    from juge_3d import mouvement
    from monde import glb_lecture

    gltf, binaire = glb_lecture.lire(source)
    compression = sorted(set(gltf.get("extensionsUsed", [])) & set(outils_rig.COMPRESSIONS))
    if compression:
        raise ValueError("géométrie compressée (%s) : non lue" % ", ".join(compression))
    peaux = gltf.get("skins", [])
    if not peaux:
        raise ValueError("aucune peau (skin) dans le fichier : rien n'est rigué")
    noeuds = gltf.get("nodes", [])
    parent_noeud = outils_rig._parents_des_noeuds(gltf)
    cache: dict[int, np.ndarray] = dict(glb_lecture.matrices_monde(gltf))
    articulations = sorted({int(j) for p in peaux for j in p.get("joints", [])})
    if any(not 0 <= j < len(noeuds) for j in articulations):
        raise ValueError("une peau désigne une articulation hors des nœuds du fichier")
    rang = {n: k for k, n in enumerate(articulations)}
    nj = len(articulations)
    parent = np.full(nj, -1, dtype=np.int64)
    for k, n in enumerate(articulations):
        a = parent_noeud.get(n)
        while a is not None and a not in rang:
            a = parent_noeud.get(a)
        if a is not None:
            parent[k] = rang[a]
    liaison = np.stack([outils_rig._repere_monde(gltf, parent_noeud, cache, n) for n in articulations])
    ibm_global = np.linalg.inv(liaison)
    connu = np.zeros(nj, dtype=bool)

    prims = []
    for prim in glb_lecture.primitives(gltf):
        peau = noeuds[prim["noeud"]].get("skin")
        if peau is None or "POSITION" not in prim["attributs"]:
            continue
        brut = gltf["meshes"][prim["maillage"]]["primitives"][prim["primitive"]]
        if int(brut.get("mode", 4)) != 4 or "JOINTS_0" not in prim["attributs"] \
                or "WEIGHTS_0" not in prim["attributs"]:
            continue
        v = outils_rig._accesseur(gltf, binaire, prim["attributs"]["POSITION"])
        poids_morphing = gltf["meshes"][prim["maillage"]].get("weights") or []
        for t, w in zip(brut.get("targets", []), poids_morphing):
            if w and "POSITION" in t:
                v = v + float(w) * outils_rig._accesseur(gltf, binaire, t["POSITION"])
        if not np.isfinite(v).all():
            raise ValueError("positions non finies (nœud %d)" % prim["noeud"])
        if "indices" in brut:
            f = outils_rig._accesseur(gltf, binaire, brut["indices"]).astype(np.int64).reshape(-1)
        else:
            f = np.arange(len(v), dtype=np.int64)
        f = f[: len(f) - len(f) % 3].reshape(-1, 3)
        if len(f) and (f.max() >= len(v) or f.min() < 0):
            raise ValueError("indices de faces hors des sommets (nœud %d)" % prim["noeud"])
        m = prim["matrice"]
        i_peau = int(peau)
        joints = [int(j) for j in peaux[i_peau].get("joints", [])]
        if "inverseBindMatrices" in peaux[i_peau]:
            ibm = outils_rig._accesseur(gltf, binaire, peaux[i_peau]["inverseBindMatrices"]).reshape(-1, 4, 4)
            ibm = ibm.transpose(0, 2, 1)
            if len(ibm) < len(joints):
                raise ValueError("peau %d : %d matrices de liaison pour %d articulations"
                                 % (i_peau, len(ibm), len(joints)))
        else:
            ibm = np.tile(np.eye(4), (len(joints), 1, 1))
        globaux = np.array([rang[j] for j in joints], dtype=np.int64)
        m_inv = np.linalg.inv(m)
        for l, g in enumerate(globaux):
            if not connu[g] and abs(np.linalg.det(ibm[l, :3, :3])) > 0:
                liaison[g] = m @ np.linalg.inv(ibm[l])
                # Matrice de peau rapportée à l'espace monde de la liaison : K = G · IBM · m⁻¹, de sorte que
                # x = Σ w·K·x_liaison avec x_liaison = m·v.
                ibm_global[g] = ibm[l] @ m_inv
                connu[g] = True
        jeux_j, jeux_w, k = [], [], 0
        while "JOINTS_%d" % k in prim["attributs"] and "WEIGHTS_%d" % k in prim["attributs"] \
                and k * 4 < INFLUENCES_MAX:
            jeux_j.append(outils_rig._accesseur(gltf, binaire, prim["attributs"]["JOINTS_%d" % k]).astype(np.int64))
            jeux_w.append(outils_rig._accesseur(gltf, binaire, prim["attributs"]["WEIGHTS_%d" % k]))
            k += 1
        j_local, w = np.concatenate(jeux_j, axis=1), np.concatenate(jeux_w, axis=1)
        hors = (j_local < 0) | (j_local >= len(joints))
        j_global = np.where(hors, 0, globaux[np.clip(j_local, 0, len(joints) - 1)])
        w = np.where(hors | ~np.isfinite(w), 0.0, w)
        s = w.sum(axis=1, keepdims=True)
        w = np.where(s > 0, w / np.where(s > 0, s, 1.0), 0.0)
        prims.append({"noeud": prim["noeud"], "maillage": prim["maillage"], "primitive": prim["primitive"],
                      "brut": brut, "peau": i_peau, "joints": joints, "globaux": globaux, "matrice": m,
                      "liaison": v @ m[:3, :3].T + m[:3, 3], "faces": f, "j": j_global, "w": w})
    if not prims:
        raise ValueError("le fichier déclare %d peau(x) mais aucune primitive en triangles n'est skinnée" % len(peaux))

    # Maillage soudé (mêmes tolérances que le juge) : un sommet par point matériel, ses poids pris sur le
    # premier sommet de sa grappe (une couture porte les mêmes poids des deux côtés).
    liaison_brute = np.concatenate([p["liaison"] for p in prims])
    decalages = np.cumsum([0] + [len(p["liaison"]) for p in prims])
    faces_brutes = np.concatenate([p["faces"] + d for p, d in zip(prims, decalages[:-1])])
    largeur = max(p["j"].shape[1] for p in prims)
    j_brut = np.concatenate([np.pad(p["j"], ((0, 0), (0, largeur - p["j"].shape[1]))) for p in prims])
    w_brut = np.concatenate([np.pad(p["w"], ((0, 0), (0, largeur - p["w"].shape[1]))) for p in prims])
    diag = float(np.linalg.norm(np.ptp(liaison_brute, axis=0))) or 1.0
    representant, inverse = outils_rig._souder(liaison_brute, SOUDURE_RELATIVE * diag)
    faces = inverse[faces_brutes]
    faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])]
    sommets = liaison_brute[representant]
    t = sommets[faces]
    aire_f = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    aire = np.bincount(faces.reshape(-1), weights=np.repeat(aire_f / 3.0, 3), minlength=len(sommets))
    limites = []
    if not connu.all():
        limites.append("%d articulation(s) sans matrice de liaison inversible : repère du nœud pris pour la liaison"
                       % int((~connu).sum()))
    animations = []
    for rang_a, animation in enumerate(gltf.get("animations", [])):
        pistes = mouvement._pistes(gltf, binaire, animation, limites)
        pistes = [p for p in pistes if p["chemin"] != "weights"]
        if pistes:
            debut = min(float(p["entree"][0]) for p in pistes)
            fin = max(float(p["entree"][-1]) for p in pistes)
            animations.append({"rang": rang_a, "nom": animation.get("name"), "pistes": pistes, "debut": debut,
                               "fin": fin})
    return {"gltf": gltf, "binaire": binaire, "prims": prims, "articulations": articulations,
            "noms": [str(noeuds[n].get("name") or "noeud_%d" % n) for n in articulations], "parent": parent,
            "liaison": liaison, "centres": liaison[:, :3, 3], "ibm": ibm_global, "sommets": sommets,
            "faces": faces, "aire": aire, "diag": diag, "representant": representant, "inverse": inverse,
            "j": j_brut[representant], "w": w_brut[representant], "decalages": decalages,
            "animations": animations, "scene": mouvement._Scene(gltf, limites), "limites": limites}


def matrices_de_peau(peau: dict[str, Any], animation: dict[str, Any] | None, instants: np.ndarray,
                     noeuds_en_plus: list[int] | None = None) -> np.ndarray:
    """K_j(t) = G_j(t) · IBM_j · m⁻¹ pour chaque articulation (et chaque nœud en plus, sans IBM) : (T, n, 4, 4).

    Sans animation, la pose rangée dans les nœuds (celle qu'un viewer affiche) est répétée."""
    scene = peau["scene"]
    voulus = list(peau["articulations"]) + list(noeuds_en_plus or [])
    monde = scene.monde(animation["pistes"] if animation else [], np.asarray(instants, dtype=np.float64),
                        garder=set(voulus))
    sortie = np.empty((len(instants), len(voulus), 4, 4))
    for k, n in enumerate(voulus):
        g = monde[n]
        sortie[:, k] = g if g.ndim == 3 else g[None]
    nj = len(peau["articulations"])
    sortie[:, :nj] = sortie[:, :nj] @ peau["ibm"][None]
    return sortie


def poser(points: np.ndarray, j: np.ndarray, w: np.ndarray, k: np.ndarray) -> np.ndarray:
    """Mélange linéaire des matrices : points (n, 3) en liaison, influences (n, i), matrices (n_art, 4, 4)."""
    a = np.einsum("ni,nirc->nrc", w, k[j][:, :, :3, :])
    return np.einsum("nrc,nc->nr", a[:, :, :3], points) + a[:, :, 3]


def instants_du_clip(animation: dict[str, Any] | None, cadence: float = CADENCE) -> np.ndarray:
    if animation is None:
        return np.zeros(1)
    duree = animation["fin"] - animation["debut"]
    if duree <= 0:
        return np.array([animation["debut"]])
    n = int(math.floor(duree * cadence + 1e-9)) + 1
    if n > INSTANTS_MAX:
        n = INSTANTS_MAX
    t = animation["debut"] + np.linspace(0.0, duree, max(n, 2))
    return t


# --------------------------------------------------------------------------- squelette et détour

def secondaires(peau: dict[str, Any]) -> np.ndarray:
    """Articulations marquées comme os de physique secondaire (`extras.aurora_secondaire`)."""
    noeuds = peau["gltf"].get("nodes", [])
    return np.array([isinstance(noeuds[n].get("extras"), dict) and MARQUE in noeuds[n]["extras"]
                     for n in peau["articulations"]], dtype=bool)


def porteur_du_corps(peau: dict[str, Any]) -> np.ndarray:
    """Pour chaque articulation, elle-même si elle est du corps, sinon son plus proche ancêtre du corps."""
    ajoutes = secondaires(peau)
    parent = peau["parent"]
    sortie = np.arange(len(parent))
    for b in np.flatnonzero(ajoutes):
        a = int(b)
        while a >= 0 and ajoutes[a]:
            a = int(parent[a])
        sortie[b] = a if a >= 0 else b
    return sortie


def os_deformants(peau: dict[str, Any]) -> np.ndarray:
    """Os du corps qui déforment : articulations qui portent un poids, hors des os de physique secondaire."""
    nj = len(peau["articulations"])
    ajoutes = secondaires(peau)
    porte = np.bincount(peau["j"].reshape(-1), weights=peau["w"].reshape(-1), minlength=nj)
    # Les poids d'un os de chaîne comptent pour l'os du corps qui la porte : après la cuisson, un os du corps
    # dont tous les poids sont passés à sa chaîne déforme toujours (par elle), et les mêmes parties sont trouvées.
    porte = np.bincount(porteur_du_corps(peau), weights=porte, minlength=nj)
    return (porte > outils_rig.PRECISION_POIDS) & ~ajoutes


def segments(peau: dict[str, Any], deformants: np.ndarray) -> dict[int, list[tuple[np.ndarray, np.ndarray]]]:
    """Segment(s) de chaque os déformant : vers chaque enfant ; un os terminal se prolonge dans la direction de
    son parent, de la longueur de son parent au plus (définition, comme `poids_de_peau`, sans le lancer de rayon).
    Les os de physique secondaire ne comptent ni comme os ni comme enfants."""
    c, parent, diag = peau["centres"], peau["parent"], peau["diag"]
    ajoutes = secondaires(peau)
    sortie: dict[int, list[tuple[np.ndarray, np.ndarray]]] = {}
    for b in np.flatnonzero(deformants):
        # Les enfants ajoutés par la physique secondaire ne prolongent pas l'os du corps.
        enfants = [k for k in np.flatnonzero((parent == b) & ~ajoutes) if np.linalg.norm(c[k] - c[b]) > 1e-9 * diag]
        if enfants:
            sortie[int(b)] = [(c[b], c[k]) for k in enfants]
            continue
        p = parent[b]
        longueur = float(np.linalg.norm(c[b] - c[p])) if p >= 0 else 0.0
        if longueur <= 1e-9 * diag:
            sortie[int(b)] = [(c[b], c[b])]
        else:
            sortie[int(b)] = [(c[b], 2.0 * c[b] - c[p])]
    return sortie


def distance_segment(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ab = b - a
    l2 = float(ab @ ab)
    if l2 <= 0:
        return np.linalg.norm(p - a, axis=-1)
    t = np.clip(((p - a) @ ab) / l2, 0.0, 1.0)
    return np.linalg.norm(p - (a + t[..., None] * ab), axis=-1)


def aretes(peau: dict[str, Any]) -> tuple[np.ndarray, np.ndarray]:
    if "aretes" not in peau:
        a, _, _ = outils_rig._aretes_et_incidence(peau["faces"], len(peau["sommets"]))
        peau["aretes"] = a
        peau["longueur"] = np.linalg.norm(peau["sommets"][a[:, 0]] - peau["sommets"][a[:, 1]], axis=1)
    return peau["aretes"], peau["longueur"]


def detour(peau: dict[str, Any]) -> dict[str, Any]:
    """Étapes 1 à 3 : étiquette (os le plus proche), surface vue, distance le long de la surface, détour."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components, dijkstra
    from scipy.spatial import cKDTree

    if "detour" in peau:
        return peau["detour"]
    s = peau["sommets"]
    n = len(s)
    deformants = os_deformants(peau)
    segs = segments(peau, deformants)
    os_ = np.array(sorted(segs), dtype=np.int64)
    a, longueur = aretes(peau)
    pas = float(np.median(longueur)) if len(longueur) else peau["diag"]
    d_espace = np.full(n, np.inf)
    etiquette = np.zeros(n, dtype=np.int64)
    for b in os_:
        d = np.min([distance_segment(s, p0, p1) for p0, p1 in segs[int(b)]], axis=0)
        plus_proche = d < d_espace
        etiquette[plus_proche] = b
        d_espace[plus_proche] = d[plus_proche]
    meme = etiquette[a[:, 0]] == etiquette[a[:, 1]]
    morceau = connected_components(coo_matrix((np.ones(int(meme.sum()), np.int8), (a[meme, 0], a[meme, 1])),
                                              shape=(n, n)), directed=False)[1]
    arbre = cKDTree(s)
    vu_morceau = np.zeros(int(morceau.max()) + 1, dtype=bool)
    for b in os_:
        points = []
        for p0, p1 in segs[int(b)]:
            k = int(np.clip(np.ceil(np.linalg.norm(p1 - p0) / pas), 1, 256))
            points.append(p0 + ((np.arange(k) + 0.5) / k)[:, None] * (p1 - p0))
        _, proches = arbre.query(np.concatenate(points))
        bons = proches[etiquette[proches] == b]
        vu_morceau[morceau[bons]] = True
    vu = vu_morceau[morceau]
    plancher = 1e-12 * peau["diag"]
    cibles = np.flatnonzero(vu)
    lignes = np.concatenate([a[:, 0], a[:, 1], np.full(len(cibles), n)])
    colonnes = np.concatenate([a[:, 1], a[:, 0], cibles])
    valeurs = np.concatenate([np.maximum(longueur, plancher), np.maximum(longueur, plancher),
                              np.maximum(d_espace[cibles], plancher)])
    graphe = coo_matrix((valeurs, (lignes, colonnes)), shape=(n + 1, n + 1)).tocsr()
    d_surface = dijkstra(graphe, directed=True, indices=n)[:n] if len(cibles) else np.full(n, np.inf)
    rapport = np.where(np.isfinite(d_surface), d_surface / np.maximum(d_espace, plancher), np.inf)
    peau["detour"] = {"deformants": deformants, "segments": segs, "os": os_, "etiquette": etiquette,
                      "d_espace": d_espace, "d_surface": d_surface, "vu": vu, "detour": rapport, "pas": pas}
    return peau["detour"]


def _ancetres(b: int, parent: np.ndarray) -> list[int]:
    lignee = []
    while b >= 0:
        lignee.append(int(b))
        b = int(parent[b])
    return lignee


def ancetre_commun(os_: list[int] | np.ndarray, parent: np.ndarray) -> int:
    lignees = [_ancetres(int(b), parent) for b in os_]
    if not lignees:
        return -1
    commun = set(lignees[0])
    for l in lignees[1:]:
        commun &= set(l)
    for b in lignees[0]:
        if b in commun:
            return b
    return -1


def membres_eloignes(a: np.ndarray, b: np.ndarray, parent: np.ndarray) -> np.ndarray:
    """Vrai quand ni a ni b n'est l'ancêtre de l'autre et que leur ancêtre commun est à plus d'une génération de
    chacun (deux bras, un bras et une jambe ; pas deux os voisins d'une même chaîne, ni deux frères)."""
    cache: dict[tuple[int, int], bool] = {}
    sortie = np.zeros(len(a), dtype=bool)
    for i, (x, y) in enumerate(zip(a.tolist(), b.tolist())):
        if (x, y) not in cache:
            lx, ly = _ancetres(x, parent), _ancetres(y, parent)
            if x == y or x in ly or y in lx:
                cache[(x, y)] = False
            else:
                commun = next((c for c in lx if c in ly), -1)
                cache[(x, y)] = commun < 0 or (lx.index(commun) > 1 and ly.index(commun) > 1)
        sortie[i] = cache[(x, y)]
    return sortie


# --------------------------------------------------------------------------- parties libres

def parties_libres(peau: dict[str, Any]) -> dict[str, Any]:
    """Étapes 4 et 5 : parties libres, leur attache, leur étendue le long de la surface, et ce qui est écarté."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components, dijkstra

    if "parties" in peau:
        return peau["parties"]
    det = detour(peau)
    s, aire, parent = peau["sommets"], peau["aire"], peau["parent"]
    n = len(s)
    a, longueur = aretes(peau)
    cache_vu = det["vu"]
    libre = ~cache_vu
    m = libre[a[:, 0]] & libre[a[:, 1]]
    etiquette_libre = connected_components(coo_matrix((np.ones(int(m.sum()), np.int8), (a[m, 0], a[m, 1])),
                                                      shape=(n, n)), directed=False)[1]
    coeur = libre & (det["detour"] >= DETOUR_LIBRE)
    candidates = np.unique(etiquette_libre[coeur])
    plancher = 1e-12 * peau["diag"]
    graphe = coo_matrix((np.concatenate([np.maximum(longueur, plancher)] * 2),
                         (np.concatenate([a[:, 0], a[:, 1]]), np.concatenate([a[:, 1], a[:, 0]]))),
                        shape=(n, n)).tocsr()
    # Un os de physique secondaire compte pour l'os du corps qui porte sa chaîne : deux chaînes voisines d'un
    # même pan ne sont pas deux membres éloignés.
    corps_de = porteur_du_corps(peau)
    dominant = corps_de[peau["j"][np.arange(n), np.argmax(peau["w"], axis=1)]]
    ordre_w = np.argsort(-peau["w"], axis=1)
    deux = corps_de[np.take_along_axis(peau["j"], ordre_w[:, :2], axis=1)]
    deux_w = np.take_along_axis(peau["w"], ordre_w[:, :2], axis=1)
    gardees, ecartees = [], []
    for etiq in candidates:
        sommets = np.flatnonzero((etiquette_libre == etiq) & libre)
        dans = np.zeros(n, dtype=bool)
        dans[sommets] = True
        bord = (dans[a[:, 0]] & cache_vu[a[:, 1]]) | (dans[a[:, 1]] & cache_vu[a[:, 0]])
        attache = np.unique(np.where(dans[a[bord, 0]], a[bord, 1], a[bord, 0]))
        aire_partie = float(aire[sommets].sum())
        if len(attache) == 0:
            ecartees.append({"sommets": int(len(sommets)), "aire": _r(aire_partie), "motif": "aucune attache vue"})
            continue
        region = np.concatenate([sommets, attache])
        sous = graphe[region][:, region]
        g = dijkstra(sous, directed=False, indices=np.arange(len(sommets), len(region)), min_only=True)[:len(sommets)]
        g = np.where(np.isfinite(g), g, 0.0)
        etendue = float(g.max()) if len(g) else 0.0
        rayon_porteur = float(np.median(det["d_espace"][attache]))
        pa = s[attache]
        diametre_attache = float(np.linalg.norm(np.ptp(pa, axis=0)))
        if len(pa) > 1:
            from juge_3d.mouvement import diametre
            diametre_attache = float(diametre(pa))
        if etendue < rayon_porteur or etendue < 0.5 * diametre_attache \
                or etendue < SEGMENTS * CONTACT_RELATIF * peau["diag"]:
            ecartees.append({"sommets": int(len(sommets)), "aire": _r(aire_partie), "etendue": _r(etendue),
                             "rayon_porteur": _r(rayon_porteur), "diametre_attache": _r(diametre_attache),
                             "motif": "creux ou pli : la partie ne dépasse pas de son attache"})
            continue
        eloignes = membres_eloignes(deux[sommets, 0], deux[sommets, 1], parent) & (deux_w[sommets, 1] > 0)
        u, c = np.unique(dominant[sommets], return_counts=True)
        largeur = aire_partie / max(etendue, plancher)
        gardees.append({
            "sommets": sommets, "attache": attache, "g": g, "etendue": etendue, "aire": aire_partie,
            "rayon_porteur": rayon_porteur, "diametre_attache": diametre_attache, "largeur": largeur,
            "forme": "meche" if largeur <= 2.0 * rayon_porteur else "feuille",
            "os_de_l_attache": sorted({int(b) for b in det["etiquette"][attache]}),
            "os_dominants": {peau["noms"][int(b)]: int(k) for b, k in sorted(zip(u, c), key=lambda x: -x[1])[:6]},
            "part_membres_eloignes": float(aire[sommets][eloignes].sum() / max(aire_partie, plancher)),
            "detour_median": float(np.median(det["detour"][sommets])),
        })
    gardees.sort(key=lambda p: -p["aire"])
    peau["parties"] = {"parties": gardees, "ecartees": ecartees, "aire_totale": float(aire.sum())}
    return peau["parties"]


def decrire_partie(peau: dict[str, Any], p: dict[str, Any]) -> dict[str, Any]:
    """Résumé lisible d'une partie (sans les tableaux)."""
    s = peau["sommets"][p["sommets"]]
    return {"sommets": int(len(p["sommets"])), "aire": _r(p["aire"]),
            "part_de_l_aire": _r(p["aire"] / max(peau["parties"]["aire_totale"], 1e-30)),
            "etendue": _r(p["etendue"]), "etendue_relative": _r(p["etendue"] / peau["diag"]),
            "largeur": _r(p["largeur"]), "forme": p["forme"], "rayon_porteur": _r(p["rayon_porteur"]),
            "attache": {"sommets": int(len(p["attache"])), "diametre": _r(p["diametre_attache"]),
                        "os": [peau["noms"][b] for b in p["os_de_l_attache"]]},
            "os_dominants": p["os_dominants"], "part_membres_eloignes": _r(p["part_membres_eloignes"]),
            "detour_median": _r(p["detour_median"]),
            "boite": {"min": [_r(v, 4) for v in s.min(axis=0)], "max": [_r(v, 4) for v in s.max(axis=0)]}}


# --------------------------------------------------------------------------- capsules du corps

def capsules(peau: dict[str, Any], exclus: np.ndarray, centile: float = CENTILE_INSCRIT) -> list[dict[str, Any]]:
    """Capsules du corps : pour chaque os déformant, ses segments et un rayon MESURÉ, le centile donné des
    distances à son segment des sommets VUS qu'il porte (étiquette), hors des sommets `exclus` (les parties)."""
    det = detour(peau)
    s = peau["sommets"]
    sortie = []
    for b in det["os"]:
        mien = (det["etiquette"] == b) & det["vu"] & ~exclus
        if mien.sum() < 8:
            continue
        rayon = float(np.percentile(det["d_espace"][mien], centile))
        for p0, p1 in det["segments"][int(b)]:
            sortie.append({"os": int(b), "a": p0, "b": p1, "rayon": rayon})
    return sortie


def distance_capsules(points: np.ndarray, caps_a: np.ndarray, caps_b: np.ndarray, rayons: np.ndarray
                      ) -> tuple[np.ndarray, np.ndarray]:
    """Profondeur signée (rayon − distance au segment, positive dedans) de chaque point dans chaque capsule, la
    plus profonde : (profondeur, indice de capsule). caps_a, caps_b : (..., c, 3) ; points (..., n, 3)."""
    ab = caps_b - caps_a
    l2 = np.maximum(np.einsum("...ck,...ck->...c", ab, ab), 1e-30)
    ap = points[..., :, None, :] - caps_a[..., None, :, :]
    t = np.clip(np.einsum("...nck,...ck->...nc", ap, ab) / l2[..., None, :], 0.0, 1.0)
    proj = caps_a[..., None, :, :] + t[..., None] * ab[..., None, :, :]
    d = np.linalg.norm(points[..., :, None, :] - proj, axis=-1)
    prof = rayons - d
    i = np.argmax(prof, axis=-1)
    return np.take_along_axis(prof, i[..., None], axis=-1)[..., 0], i


# --------------------------------------------------------------------------- mesures dans le temps

def _tirer(peau: dict[str, Any], sommets: np.ndarray, nombre: int) -> np.ndarray:
    """Sommets tirés au prorata de l'aire, sans remise, de façon déterministe (graine fixe)."""
    if len(sommets) <= nombre:
        return sommets
    p = peau["aire"][sommets]
    p = p / p.sum() if p.sum() > 0 else None
    return np.sort(np.random.default_rng(0).choice(sommets, nombre, replace=False, p=p))


def kabsch(x0: np.ndarray, x: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rotation et translation rigides qui portent x0 (n, 3) au plus près de x (T, n, 3) : R (T, 3, 3), t (T, 3),
    résidu rms (T,)."""
    c0 = x0.mean(axis=0)
    c = x.mean(axis=1)
    h = np.einsum("ni,tnj->tij", x0 - c0, x - c[:, None])
    u, _, vt = np.linalg.svd(h)
    d = np.sign(np.linalg.det(np.einsum("tij,tjk->tik", u, vt)))
    corr = np.ones((len(x), 3))
    corr[:, 2] = d
    r = np.einsum("tji,tj,tkj->tik", vt, corr, u)
    t = c - np.einsum("tij,j->ti", r, c0)
    pred = np.einsum("tij,nj->tni", r, x0) + t[:, None]
    residu = np.sqrt(np.mean(np.sum((x - pred) ** 2, axis=-1), axis=1))
    return r, t, residu


def correlation_decalee(reference: np.ndarray, signal: np.ndarray, decalage_max: int) -> np.ndarray:
    """ρ(τ) = Σ⟨ref(t), sig(t+τ)⟩ / √(Σ|ref|² Σ|sig|²) sur la partie commune, pour τ = 0..decalage_max."""
    sortie = np.full(decalage_max + 1, np.nan)
    for tau in range(decalage_max + 1):
        a, b = reference[:len(reference) - tau], signal[tau:]
        if len(a) < 2:
            break
        na, nb = float(np.sum(a * a)), float(np.sum(b * b))
        if na > 0 and nb > 0:
            sortie[tau] = float(np.sum(a * b)) / math.sqrt(na * nb)
    return sortie


def _haute_frequence(x: np.ndarray) -> float | None:
    """Σ|x(t+1) − 2x(t) + x(t−1)|² / Σ|x(t+1) − x(t)|² (x : (T, n, 3))."""
    if len(x) < 3:
        return None
    v = np.diff(x, axis=0)
    acc = np.diff(v, axis=0)
    den = float(np.sum(v * v))
    return float(np.sum(acc * acc)) / den if den > 0 else None


def mesurer_partie(peau: dict[str, Any], p: dict[str, Any], animation: dict[str, Any] | None,
                   instants: np.ndarray, k: np.ndarray, corps: np.ndarray, caps: list[dict[str, Any]],
                   os_du_corps: np.ndarray, espacement_corps: float | None = None) -> dict[str, Any]:
    """Mesures d'une partie pendant le clip (matrices de peau `k` : (T, n_art, 4, 4) déjà calculées) ;
    `espacement_corps` : distance typique entre deux points du corps tirés (√(aire du corps / nombre de points))."""
    s, j, w, diag = peau["sommets"], peau["j"], peau["w"], peau["diag"]
    contact = CONTACT_RELATIF * diag
    nt = len(instants)
    pts = _tirer(peau, p["sommets"], POINTS_PAR_PARTIE)
    g_pts = p["g"][np.searchsorted(p["sommets"], pts)]
    att = _tirer(peau, p["attache"], POINTS_D_ATTACHE)
    x = np.stack([poser(s[pts], j[pts], w[pts], k[t]) for t in range(nt)])
    xa = np.stack([poser(s[att], j[att], w[att], k[t]) for t in range(nt)])
    sortie: dict[str, Any] = {"instants": nt}

    # Pénétration (capsules inscrites posées par leur os, chaque extrémité par la matrice de son os).
    if caps:
        ca = np.stack([c["a"] for c in caps])
        cb = np.stack([c["b"] for c in caps])
        cr = np.array([c["rayon"] for c in caps])
        co = np.array([c["os"] for c in caps])
        kc = k[:, co]
        ca_t = np.einsum("tcij,cj->tci", kc[:, :, :3, :3], ca) + kc[:, :, :3, 3]
        cb_t = np.einsum("tcij,cj->tci", kc[:, :, :3, :3], cb) + kc[:, :, :3, 3]
        prof = np.empty((nt, len(pts)))
        for t in range(nt):
            prof[t] = distance_capsules(x[t], ca_t[t], cb_t[t], cr)[0]
        deja = prof[0] > contact
        entre = (prof > contact) & ~deja[None]
        sortie["penetration"] = {"part_point_instant": _r(entre.mean()),
                                 "part_des_points": _r(entre.any(axis=0).mean()),
                                 "profondeur_max_relative": _r(max(0.0, float(np.where(entre, prof, 0).max())) / diag),
                                 "points_deja_dedans_au_debut": _r(deja.mean()),
                                 "capsules": len(caps), "centile_du_rayon": CENTILE_INSCRIT}
    else:
        sortie["penetration"] = {"mesurable": False, "motif": "aucune capsule du corps mesurable"}

    # Étirement des arêtes de la partie (toutes, posées instant par instant).
    a, longueur = aretes(peau)
    dans = np.zeros(len(s), dtype=bool)
    dans[p["sommets"]] = True
    ap = a[dans[a[:, 0]] & dans[a[:, 1]]]
    if len(ap):
        idx, inv = np.unique(ap.reshape(-1), return_inverse=True)
        inv = inv.reshape(-1, 2)
        l0 = None
        etir_max = 0.0
        etir = []
        for t in range(nt):
            y = poser(s[idx], j[idx], w[idx], k[t])
            l = np.linalg.norm(y[inv[:, 0]] - y[inv[:, 1]], axis=1)
            if l0 is None:
                l0 = np.maximum(l, 1e-12 * diag)
            e = np.abs(l / l0 - 1.0)
            etir_max = max(etir_max, float(e.max()))
            etir.append(np.percentile(e, CENTILES))
        etir = np.array(etir)
        sortie["etirement"] = {"p50": _r(float(np.median(etir[:, 0]))), "p95": _r(float(etir[:, 1].max())),
                               "p99": _r(float(etir[:, 2].max())), "max": _r(etir_max), "aretes": int(len(ap))}
    if nt < 3:
        sortie["dynamique"] = {"mesurable": False, "motif": "pas de clip (pose fixe) : seule la pose est mesurée"}
        return sortie
    h = float(np.median(np.diff(instants)))
    sortie["tenue_contre_gravite"] = tenue_contre_gravite(x, xa, corps, h, contact, espacement_corps)

    # Repère de l'attache et suivi rigide.
    r, tr, residu = kabsch(xa[0], xa)
    taille_attache = max(float(np.sqrt(np.mean(np.sum((xa[0] - xa[0].mean(0)) ** 2, axis=1)))), 1e-12 * diag)
    rigide = np.einsum("tij,nj->tni", r, x[0]) + tr[:, None]
    extremite = g_pts >= EXTREMITE * p["etendue"]
    if not extremite.any():
        extremite = g_pts >= np.percentile(g_pts, 100 * EXTREMITE)
    # Retard sur ce qui porte la partie : la référence est le mouvement qu'aurait chaque point de l'extrémité si
    # ses chaînes de physique secondaire étaient soudées à l'os du corps qui les porte (chaque influence d'un os
    # de chaîne rendue à son porteur) ; sans physique secondaire, la référence EST le mouvement : retard nul,
    # corrélation 1. Corrélation point par point (aucune compensation entre deux moitiés symétriques).
    j_ref = porteur_du_corps(peau)[j[pts[extremite]]]
    x_ref = np.stack([poser(s[pts[extremite]], j_ref, w[pts[extremite]], k[t]) for t in range(nt)])
    v_reel = np.diff(x[:, extremite], axis=0) / h
    v_reference = np.diff(x_ref, axis=0) / h
    tau_max = int(min(RETARD_MAX_S / h, len(v_reel) // 2))
    rho = correlation_decalee(v_reference, v_reel, tau_max)
    mesurable = bool(np.isfinite(rho).any())
    meilleur = int(np.nanargmax(rho)) if mesurable else 0
    relatif = np.einsum("tji,tnj->tni", r, x - tr[:, None])          # dans le repère de l'attache
    ecart = np.linalg.norm(relatif - relatif[0], axis=-1)
    tiers = max(1, nt // 3)
    sortie["attache"] = {"residu_rigide_relatif_max": _r(float(residu.max()) / taille_attache),
                         "residu_rigide_relatif_median": _r(float(np.median(residu)) / taille_attache),
                         "taille": _r(taille_attache)}
    # Porteur immobile (vitesse de référence nulle) : la corrélation n'est pas définie, le retard n'est pas
    # mesurable ; il est rendu absent avec son motif, jamais nul (un retard nul dit « soudé à l'os »).
    sortie["retard"] = {"retard_s": _r(meilleur * h) if mesurable else None,
                        **({} if mesurable else {"motif": "porteur immobile pendant le clip : retard non mesurable"}),
                        "correlation_au_retard": _r(rho[meilleur]),
                        "correlation_sans_retard": _r(rho[0]),
                        "ecart_au_suivi_rigide_relatif": _r(float(np.sqrt(np.mean(ecart[:, extremite] ** 2)))
                                                            / p["etendue"]),
                        "ecart_debut_fin": [_r(float(np.sqrt(np.mean(ecart[:tiers][:, extremite] ** 2)))
                                               / p["etendue"]),
                                            _r(float(np.sqrt(np.mean(ecart[-tiers:][:, extremite] ** 2)))
                                               / p["etendue"])]}

    # Suivi rigide d'un os du corps : pour chaque point de l'extrémité, l'os qui l'explique le mieux.
    xe = x[:, extremite]
    propre = np.sqrt(np.mean(np.sum((xe - xe[0]) ** 2, axis=-1), axis=0))
    pts_e = s[pts[extremite]]
    meilleurs_res = np.full(len(pts_e), np.inf)
    meilleurs_os = np.full(len(pts_e), -1)
    k_rest = k[0]
    for b in os_du_corps:
        # Le point suit rigidement l'os b depuis le premier instant : x_b(t) = K_b(t) K_b(0)⁻¹ x(0).
        rel = k[:, b] @ np.linalg.inv(k_rest[b])
        pred = np.einsum("tij,nj->tni", rel[:, :3, :3], xe[0]) + rel[:, None, :3, 3]
        res = np.sqrt(np.mean(np.sum((xe - pred) ** 2, axis=-1), axis=0))
        mieux = res < meilleurs_res
        meilleurs_res[mieux] = res[mieux]
        meilleurs_os[mieux] = b
    mesurables = propre > MOUVEMENT_PROPRE_MIN * diag
    # Porteur de l'attache : l'os du corps dont le mouvement rigide explique le mieux l'attache.
    res_att = []
    for b in os_du_corps:
        rel = k[:, b] @ np.linalg.inv(k_rest[b])
        pred = np.einsum("tij,nj->tni", rel[:, :3, :3], xa[0]) + rel[:, None, :3, 3]
        res_att.append(float(np.sqrt(np.mean(np.sum((xa - pred) ** 2, axis=-1)))))
    porteur = int(os_du_corps[int(np.argmin(res_att))]) if len(os_du_corps) else -1
    lignee = set(_ancetres(porteur, peau["parent"])) if porteur >= 0 else set()
    relatif_res = np.where(mesurables, meilleurs_res / np.maximum(propre, 1e-30), np.inf)
    rigide_pt = mesurables & (relatif_res < RESIDU_RIGIDE)
    eloigne_pt = rigide_pt & np.array([b not in lignee for b in meilleurs_os])
    poids_pts = peau["aire"][pts[extremite]]
    total = float(poids_pts[mesurables].sum()) or 1.0
    u, c = np.unique(meilleurs_os[rigide_pt], return_counts=True)
    # Le suivi d'un membre éloigné se rapporte au mouvement du point RELATIF au repère de son attache, et non à son
    # déplacement absolu. Sur un clip qui voyage (marche), le déplacement absolu est dominé par le trajet commun du
    # corps : n'importe quel os l'explique à 10 % près. Mesuré le 06/12/2026 : cape de la marche (demande 3),
    # mouvement propre absolu médian 3,2 contre 0,05 à 0,13 relatif ; part « suit un bras » 0,08 → 0,75 à 0,87
    # en absolu, 0 en relatif. Sur le pan cousu aux deux bras du banc (vrai défaut), la part relative vaut 0,54
    # sur place comme en marchant, l'absolue passe de 0,54 à 0,80 dès que le corps avance. C'est la part relative
    # qui juge ; l'absolue reste rapportée (`part_rigide_membre_eloigne_absolu`).
    propre_relatif = np.sqrt(np.mean(np.sum((xe - rigide[:, extremite]) ** 2, axis=-1), axis=0))
    mesurables_rel = propre_relatif > MOUVEMENT_PROPRE_MIN * diag
    rel_res = np.where(mesurables_rel, meilleurs_res / np.maximum(propre_relatif, 1e-30), np.inf)
    rigide_rel = mesurables_rel & (rel_res < RESIDU_RIGIDE)
    eloigne_rel = rigide_rel & np.array([b not in lignee for b in meilleurs_os])
    total_rel = float(poids_pts[mesurables_rel].sum()) or 1.0
    u_r, c_r = np.unique(meilleurs_os[eloigne_rel], return_counts=True)
    sortie["suivi_rigide_hors_attache"] = {
        "part_rigide_membre_eloigne": _r(float(poids_pts[eloigne_rel].sum()) / total_rel),
        "part_mesurable": _r(float(mesurables_rel.mean())),
        "os_eloignes": {peau["noms"][int(b)]: int(n) for b, n in sorted(zip(u_r, c_r), key=lambda z: -z[1])[:6]},
        "mouvement_propre_absolu_median": _r(float(np.median(propre))) if len(propre) else None,
        "mouvement_propre_relatif_median": _r(float(np.median(propre_relatif))) if len(propre_relatif) else None}
    u_e, c_e = np.unique(meilleurs_os[eloigne_pt], return_counts=True)
    sortie["suivi_rigide"] = {
        "os_eloignes": {peau["noms"][int(b)]: int(n) for b, n in sorted(zip(u_r, c_r), key=lambda z: -z[1])[:6]},
        "os_eloignes_absolu": {peau["noms"][int(b)]: int(n) for b, n in sorted(zip(u_e, c_e),
                                                                             key=lambda z: -z[1])[:6]},
        "porteur_de_l_attache": peau["noms"][porteur] if porteur >= 0 else None,
        "part_rigide": _r(float(poids_pts[rigide_pt].sum()) / total),
        "part_rigide_membre_eloigne": _r(float(poids_pts[eloigne_rel].sum()) / total_rel),
        "part_rigide_membre_eloigne_absolu": _r(float(poids_pts[eloigne_pt].sum()) / total),
        "os_suivis_rigidement": {peau["noms"][int(b)]: int(n) for b, n in sorted(zip(u, c), key=lambda z: -z[1])[:6]},
        "part_mesurable": _r(float(mesurables.mean())),
        "residu_relatif_median": _r(float(np.median(relatif_res[mesurables]))) if mesurables.any() else None}

    # Énergie et tremblement.
    vit = np.linalg.norm(np.diff(x, axis=0), axis=-1) / h
    vit_corps = np.linalg.norm(np.diff(corps, axis=0), axis=-1) / h if len(corps[0]) else np.zeros((1, 1))
    hf, hf_rigide = _haute_frequence(x), _haute_frequence(rigide)
    sortie["energie"] = {
        "vitesse_max": _r(float(vit.max())), "vitesse_max_corps": _r(float(vit_corps.max())),
        "vitesse_relative_au_corps": _r(float(vit.max()) / max(float(vit_corps.max()), 1e-30)),
        "haute_frequence": _r(hf), "haute_frequence_suivi_rigide": _r(hf_rigide),
        "haute_frequence_relative": _r(hf / hf_rigide) if hf is not None and hf_rigide else None,
        "part_inversions_acceleration": _r(_inversions(x, diag)),
        "inversions_acceleration_suivi_rigide": _r(_inversions(rigide, diag)),
    }
    return sortie


def tenue_contre_gravite(x: np.ndarray, xa: np.ndarray, corps: np.ndarray, h: float, contact: float,
                         espacement_corps: float | None) -> dict[str, Any]:
    """Points de la partie tenus au-dessus du point le plus haut de l'attache plus longtemps qu'un vol balistique,
    sans appui sur le corps. `x` (T, N, 3) : partie ; `xa` (T, A, 3) : attache ; `corps` (T, C, 3) : corps."""
    from scipy.spatial import cKDTree

    nt, n = x.shape[:2]
    niveau = xa[:, :, 1].max(axis=1)
    dessus = x[:, :, 1] - niveau[:, None]
    appui = np.zeros((nt, n), dtype=bool)
    if corps.shape[1]:
        portee = (espacement_corps or 0.0) + contact
        for t in range(nt):
            d, _ = cKDTree(corps[t]).query(x[t], distance_upper_bound=portee)
            appui[t] = np.isfinite(d)
    libre_haut = (dessus > contact) & ~appui
    tenu = np.zeros_like(libre_haut)
    duree_max, hauteur_max = 0.0, 0.0
    for i in np.flatnonzero(libre_haut.any(axis=0)):
        col = np.concatenate([[False], libre_haut[:, i], [False]]).astype(np.int8)
        debuts = np.flatnonzero(np.diff(col) == 1)
        fins = np.flatnonzero(np.diff(col) == -1)
        for a, b in zip(debuts, fins):
            haut = float(dessus[a:b, i].max())
            duree = (b - a) * h
            if duree > 2.0 * math.sqrt(2.0 * haut / GRAVITE) + h:
                tenu[a:b, i] = True
                duree_max = max(duree_max, duree)
                hauteur_max = max(hauteur_max, haut)
    return {"part_point_instant": _r(float(tenu.mean())), "part_des_points": _r(float(tenu.any(axis=0).mean())),
            "duree_max_s": _r(duree_max), "hauteur_max": _r(hauteur_max),
            "part_au_dessus_sans_appui": _r(float(libre_haut.mean())),
            "portee_d_appui": _r((espacement_corps or 0.0) + contact)}


def _inversions(x: np.ndarray, diag: float) -> float:
    """Part des instants où l'accélération zigzague : elle s'inverse (cosinus < `INVERSION`) avec l'accélération de
    l'image précédente ET avec celle de la suivante, les trois au-dessus du bruit d'arrondi."""
    acc = np.diff(x, n=2, axis=0)
    if len(acc) < 3:
        return 0.0
    na = np.linalg.norm(acc, axis=-1)
    cos = np.einsum("tnk,tnk->tn", acc[1:], acc[:-1]) / np.maximum(na[1:] * na[:-1], 1e-30)
    fort = na > BRUIT_ACCELERATION * diag
    significatif = fort[:-2] & fort[1:-1] & fort[2:]
    zigzag = (cos[:-1] < INVERSION) & (cos[1:] < INVERSION) & significatif
    return float(zigzag.sum()) / max(int(significatif.sum()), 1)


def _constats(mesure: dict[str, Any], description: dict[str, Any]) -> list[str]:
    """Ce que les mesures montrent, en mots, aux bornes de définition du module (pas un verdict)."""
    dits = []
    if description["part_membres_eloignes"] and description["part_membres_eloignes"] > MELANGE_SUSPECT:
        dits.append("poids : %.0f %% de l'aire mêle deux membres éloignés" % (100 * description["part_membres_eloignes"]))
    sr = mesure.get("suivi_rigide") or {}
    if sr.get("part_rigide_membre_eloigne") is not None and sr["part_rigide_membre_eloigne"] > 0.0:
        dits.append("%.0f %% de l'extrémité suit rigidement un membre éloigné (%s)"
                    % (100 * sr["part_rigide_membre_eloigne"], ", ".join(sr["os_eloignes"])))
    rt = mesure.get("retard") or {}
    if rt.get("retard_s") is not None:
        if rt["retard_s"] == 0 and (rt.get("correlation_sans_retard") or 0) > 0.95:
            dits.append("aucun retard : l'extrémité suit son attache sans inertie")
        elif rt["retard_s"] > 0:
            dits.append("retard de %.3f s sur l'attache (corrélation %.2f)" % (rt["retard_s"],
                                                                             rt["correlation_au_retard"] or 0))
    pe = mesure.get("penetration") or {}
    if pe.get("part_des_points"):
        dits.append("%.1f %% des points entrent dans le corps à un instant du clip" % (100 * pe["part_des_points"]))
    tg = mesure.get("tenue_contre_gravite") or {}
    if tg.get("part_des_points"):
        dits.append("%.1f %% des points tenus au-dessus de l'attache contre la gravité, sans appui (jusqu'à %.2f s, "
                    "%.2f m plus haut)" % (100 * tg["part_des_points"], tg["duree_max_s"], tg["hauteur_max"]))
    en = mesure.get("energie") or {}
    if en.get("part_inversions_acceleration") is not None and en.get("inversions_acceleration_suivi_rigide") is not None \
            and en["part_inversions_acceleration"] > 2 * en["inversions_acceleration_suivi_rigide"] + 0.05:
        dits.append("tremblement : l'accélération s'inverse d'une image à l'autre (%.0f %% des instants)"
                    % (100 * en["part_inversions_acceleration"]))
    return dits


def mesurer(source: str | Path, cadence: float = CADENCE) -> dict[str, Any]:
    """Rapport de l'instrument : parties libres et, pour chacune, ses mesures pendant chaque clip."""
    source = Path(source)
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(source), "mesurable": False,
                               "definitions": _definitions()}
    try:
        peau = lire_peau(source)
    except (ValueError, KeyError, IndexError, TypeError, OSError) as erreur:
        rapport["motif"] = "peau non lue : %s: %s" % (type(erreur).__name__, erreur)
        return rapport
    rapport["limites"] = peau["limites"]
    parties = parties_libres(peau)
    rapport["mesurable"] = True
    rapport["diagonale"] = _r(peau["diag"])
    rapport["ecartees"] = parties["ecartees"][:20]
    rapport["nombre_ecartees"] = len(parties["ecartees"])
    rapport["nombre_de_parties"] = len(parties["parties"])
    if not parties["parties"]:
        rapport["parties"] = []
        rapport["conclusion"] = "aucune partie libre : rien ne demande de physique secondaire dans ce fichier"
        return rapport
    tout_libre = np.zeros(len(peau["sommets"]), dtype=bool)
    for p in parties["parties"]:
        tout_libre[p["sommets"]] = True
    caps = capsules(peau, tout_libre)
    # Os du corps : ceux dont la plus grande part du poids est portée hors des parties libres.
    nj = len(peau["articulations"])
    w_corps = np.bincount(peau["j"][~tout_libre].reshape(-1), weights=peau["w"][~tout_libre].reshape(-1), minlength=nj)
    w_tout = np.bincount(peau["j"].reshape(-1), weights=peau["w"].reshape(-1), minlength=nj)
    os_du_corps = np.flatnonzero((w_tout > outils_rig.PRECISION_POIDS) & (w_corps >= 0.5 * w_tout)
                                 & ~secondaires(peau))
    corps = _tirer(peau, np.flatnonzero(~tout_libre), POINTS_DU_CORPS)
    espacement_corps = math.sqrt(float(peau["aire"][~tout_libre].sum()) / max(len(corps), 1))
    clips = peau["animations"] or [None]
    rapport["parties"] = []
    for i, p in enumerate(parties["parties"]):
        description = decrire_partie(peau, p)
        entree = {"rang": i, **description, "clips": []}
        for animation in clips:
            instants = instants_du_clip(animation, cadence)
            k = matrices_de_peau(peau, animation, instants)
            xc = np.stack([poser(peau["sommets"][corps], peau["j"][corps], peau["w"][corps], k[t])
                           for t in range(len(instants))])
            m = mesurer_partie(peau, p, animation, instants, k, xc, caps, os_du_corps, espacement_corps)
            m["clip"] = None if animation is None else (animation["nom"] or animation["rang"])
            m["constats"] = _constats(m, description)
            entree["clips"].append(m)
        rapport["parties"].append(entree)
    rapport["conclusion"] = "%d partie(s) libre(s) mesurée(s)" % len(parties["parties"])
    return rapport


def _definitions() -> dict[str, str]:
    return {
        "detour": "d_surface / d_espace : distance au squelette le long de la surface (depuis la surface que l'os "
                  "voit) rapportée à la distance dans l'espace ; 1 sur tout membre",
        "partie_libre": "surface non vue d'un seul tenant contenant du cœur (détour ≥ π/2), qui dépasse de son "
                        "attache d'au moins le rayon du membre porteur et le rayon de l'attache",
        "retard_s": "décalage qui maximise la corrélation, point par point, entre la vitesse réelle de "
                    "l'extrémité et celle qu'elle aurait si ses chaînes de physique secondaire étaient soudées à "
                    "l'os du corps qui les porte (sans physique secondaire : retard nul, corrélation 1)",
        "part_rigide_membre_eloigne": "aire de l'extrémité qu'un os du corps hors de la lignée du porteur de "
                                      "l'attache explique à moins de %.0f %% de son propre mouvement, mouvement "
                                      "pris relativement au repère de l'attache (le trajet commun du corps ne "
                                      "compte pas)" % (100 * RESIDU_RIGIDE),
        "penetration": "points entrés de plus que la tolérance de contact (%.1f %% de la diagonale) dans une "
                       "capsule inscrite du corps (rayon : %g e centile), absents au premier instant"
                       % (100 * CONTACT_RELATIF, CENTILE_INSCRIT),
        "etirement": "|ℓ/ℓ₀ − 1| des arêtes de la partie depuis le premier instant",
        "tenue_contre_gravite": "points de la partie restés au-dessus du point le plus haut de l'attache, sans "
                                "appui sur le corps, plus longtemps qu'un vol balistique 2·√(2H/g) (+ une image)",
        "haute_frequence_relative": "rapport Σ|Δ²x|²/Σ|Δx|² de la partie à celui de son suivi rigide",
    }


def main(arguments: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    if not arguments:
        print(__doc__.strip().splitlines()[-1])
        return 2
    for chemin in arguments:
        print(json.dumps(mesurer(chemin), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
