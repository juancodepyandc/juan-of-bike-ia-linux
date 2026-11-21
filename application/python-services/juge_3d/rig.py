"""Rig d'un GLB skinné : mesuré en le POSANT, pas seulement au repos.

Un rig peut être irréprochable au repos (poids qui somment à 1, matrices de liaison exactes) et se déchirer dès
la première pose : le poids d'un os capté par un sommet voisin dans l'espace mais lointain sur la surface (une
main qui pend contre une cuisse), une transition de poids en marche d'escalier, deux sommets confondus d'une
couture qui ne portent pas les mêmes poids. Ce module pose donc le squelette, articulation par articulation, et
mesure ce que la surface devient. Il ne connaît aucun nom d'os pour mesurer : toutes les épreuves sont
géométriques ; les noms ne servent qu'à décrire le squelette et à recouper la symétrie, rapportés à part.

La déformation est celle d'un viewer glTF 2.0 : mélange linéaire des matrices (skinning linéaire),
`x = Σ_i w_i · G_i · IBM_i · v`, où G_i est le repère monde de l'articulation i et IBM_i sa matrice de liaison
inverse ; la transformation du nœud qui porte le maillage est ignorée (spécification glTF). Une primitive non
skinnée rangée sous une articulation la suit rigidement, comme dans un viewer.

Mesures, toutes sans dimension (longueurs rapportées à la diagonale de l'objet en pose de liaison), indépendantes du
découpage en triangles (statistiques pondérées par l'aire), de l'indexation (maillage soudé), de l'unité, de
l'ordre des articulations et de la numérotation des nœuds :

- **structure** : peaux, articulations, hiérarchie (racines, plus longue chaîne), écart de liaison lu sur les
  sommets que chaque articulation pilote (au repos, G·IBM doit rendre le repère du nœud du maillage : écart du
  sommet ainsi placé, rapporté à la taille), part de sommets pondérés, écart maximal de la somme des poids à 1,
  influences par sommet.
- **pose des nœuds** : la pose rangée dans les nœuds du fichier est elle-même une pose ; ce qu'elle fait subir
  au maillage de liaison (déplacement résiduel une fois retirée la similitude d'ensemble, étirement des arêtes,
  triangles retournés) dit si le fichier s'affiche déjà déformé avant toute animation. Les épreuves, elles,
  partent de la pose de liaison (repère B = M·IBM⁻¹ de chaque articulation) : c'est sur cette géométrie que
  les poids ont été peints, et une pose rangée déjà déchirée ne doit pas masquer ce que fait une rotation.
- **épreuve de pose** : chaque articulation qui pilote au moins un millième de la surface est tournée autour
  de son centre, de ±30° et ±60°, autour des trois axes orthogonaux de son repère local (douze épreuves).
  Pour chacune : étirement des arêtes |L'/L − 1| (99e centile et maximum) ; part de l'aire de la région
  éprouvée en triangles retournés ou effondrés ; fissure (ouverture, après pose, entre sommets confondus au
  repos, qui doit rester nulle) ; variation de volume autour de l'articulation (l'effet « papier de bonbon »
  d'une torsion en mélange linéaire) ; et déplacement parasite. Le centile de l'étirement est pondéré par
  l'aire que chaque arête couvre APRÈS la pose : c'est la surface que l'on voit. Pondéré par l'aire au repos,
  une déchirure (une rangée d'arêtes entre deux poids qui divergent) pèserait d'autant moins que le maillage
  est fin, et sortirait du centile alors qu'elle s'ouvre en une bande d'aire finie sous la même rotation.
- **déplacement parasite** : la région qu'une articulation emporte (sommets dont au moins un centième du poids
  appartient à son sous-arbre) devrait être d'un seul tenant le long de la surface. Ce qui bouge en étant
  séparé de la région principale par de la surface immobile est capté : la main qui suit la cuisse. Il est
  rapporté selon quatre cas, que seule la demande permet d'interpréter : morceau de la MÊME pièce de surface
  (atteint par un détour, distance géodésique sur le graphe des arêtes rapportée) ; pièce séparée emportée en
  partie (un vêtement, ou un objet voisin capté) ; pièce séparée skinnée, emportée entière sans toucher la
  région principale (un voisin capté par distance euclidienne, qui flotte à côté de ce qui se plie) ; pièce
  séparée emportée entière qui touche la région principale ou que la hiérarchie range sous l'articulation (un
  œil dans son orbite, un casque, un objet tenu). Les trois premiers cas forment la part parasite.
- **captation au repos** : pour chaque os, les sommets qu'il domine forment-ils une région d'un seul tenant
  (nombre de morceaux) ; part d'aire dominée par un os dans un morceau qui ne rejoint pas la région de cet os
  dans la partition géodésique de la surface (partition depuis les segments des os, par Dijkstra
  multi-source) : la jambe gauche portée par la cuisse droite, quel que soit le lien de parenté des deux os ;
  et part d'aire dominée par un os alors qu'un autre lui est plus proche le long de la surface. Cette dernière
  n'est pas nulle sur un rig correct (une transition de poids ne s'arrête pas à mi-chemin des os) : elle
  décrit où les poids basculent par rapport au squelette, et sa frontière est lue à l'intérieur des
  triangles pour ne pas dépendre de la finesse du maillage. Deux poids à moins d'un demi-pas de quantification
  8 bits sont indiscernables : l'os dominant est alors le plus proche du sommet, jamais celui qui porte le
  plus petit numéro.
- **symétrie** : plan de symétrie du squelette ajusté sur les positions de repos (appariement par miroir,
  jamais par le nom) ; part des poids des os latéraux portée par des sommets de l'autre côté du plan, brute et
  pondérée par l'éloignement au plan. Elle est lue dans la pose (liaison ou nœuds) qui apparie le plus
  d'articulations : un sujet lié dans la posture dissymétrique de sa référence est souvent rangé en pose T. Le côté lu dans le nom des os est un recoupement, rapporté séparément.
- **continuité** : saut de poids entre sommets voisins, distance de variation totale ½·Σ|w_a − w_b| ∈ [0, 1]
  (0 : mêmes poids, 1 : aucun os en commun) ; et le même saut divisé par la longueur relative de l'arête
  (gradient). Une marche d'escalier est une déchirure à la première pose. Les centiles du saut sont pondérés
  par la variation que chaque arête porte (saut × aire de l'arête / longueur, la discrétisation de ∫|∇w|) :
  une marche porte sa variation sur une ligne, quelle que soit la finesse, et reste au centile ; une
  transition lisse répartit la sienne en petits sauts.
- **rigidité** : part de la surface liée entièrement à un seul os, et si ces pièces rigides sont d'un seul
  tenant.
- **squelette décrit** : correspondance des noms avec un squelette humanoïde standard, par mots entiers ;
  cibles de morphing et formes ARKit présentes. Description seulement : un quadrupède n'a pas à couvrir un
  humanoïde, c'est le verdict qui sait ce que la demande attendait.

Lecture : sommets soudés à moins d'un millionième de la diagonale par grappes (distance réelle, et non arrondi
sur une grille, qui sépare deux sommets confondus tombés de part et d'autre d'une cellule) ; seuls les
triangles dont les trois sommets portent un poids sont posés (un sommet sans poids est placé par un viewer à
l'origine, c'est déclaré dans les limites) ; un graphe de nœuds cyclique, une valeur non finie, une primitive
qui n'est pas en triangles sont rapportés, jamais tus.

Le module mesure ; il ne juge pas.

Usage :
    python -m juge_3d.rig FICHIER [FICHIER...]
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d.solidite import CONTACT_RELATIF

SCHEMA = "aurora.juge-3d.rig.v2"

# Définitions géométriques (pas des seuils de qualité) : elles délimitent ce qui est mesuré.
ANGLES_DEG = (30.0, 60.0)          # angles d'épreuve, dans les deux sens
PART_PILOTEE = 0.001               # une articulation dont le poids couvre moins d'un millième de l'aire n'est pas posée
POIDS_MOBILE = 0.01                # un sommet qui porte moins d'un centième de poids du sous-arbre bouge de moins
#                                    d'un centième de son bras de levier : il n'est pas emporté
INDISCERNABLE = 0.5 / 255.0        # deux poids à moins d'un demi-pas de quantification 8 bits ne se distinguent pas :
#                                    un export en 8 bits les confond, un bruit plus petit ne doit rien départager
RIGIDE = 1.0 - INDISCERNABLE       # lié entièrement : indiscernable de 1
PRECISION_POIDS = 1e-6             # arrondi d'une somme de poids en simple précision (16 influences × 2⁻²⁴) : une
#                                    somme plus proche de 1 est 1, une différence plus petite est nulle
EFFONDRE = 0.1                     # un triangle réduit à moins d'un dixième de son aire n'a plus de normale fiable
SUBDIVISION_FACE = 8               # un triangle traversé par une frontière est lu en 8² sous-triangles égaux
APPARIEMENT_RELATIF = 0.05         # deux articulations sont en miroir à moins de 5 % de la taille du squelette
INFLUENCES_STANDARD = 4            # un jeu JOINTS_n / WEIGHTS_n porte quatre influences
SOUDURE_RELATIVE = 1e-6            # même tolérance que juge_3d.maillage.souder
FRACTIONS_DU_SEGMENT = (0.25, 0.5, 0.75)   # points de chaque os d'où part la partition géodésique
COLLIER = 1.2                      # graines d'un point d'os : sommets à moins de 1,2 fois le plus proche
ARETES_PAR_EPREUVE = 800_000       # au-delà, l'étirement est mesuré sur une arête sur k (pas fixe, déterministe)
EGAL = 1e-9

COMPRESSIONS = ("KHR_draco_mesh_compression", "EXT_meshopt_compression")

# 52 formes du standard ARKit (ARFaceAnchor.BlendShapeLocation) : une nomenclature publique, pas un sujet.
ARKIT = (
    "eyeBlinkLeft", "eyeLookDownLeft", "eyeLookInLeft", "eyeLookOutLeft", "eyeLookUpLeft", "eyeSquintLeft",
    "eyeWideLeft", "eyeBlinkRight", "eyeLookDownRight", "eyeLookInRight", "eyeLookOutRight", "eyeLookUpRight",
    "eyeSquintRight", "eyeWideRight", "jawForward", "jawLeft", "jawRight", "jawOpen", "mouthClose",
    "mouthFunnel", "mouthPucker", "mouthLeft", "mouthRight", "mouthSmileLeft", "mouthSmileRight",
    "mouthFrownLeft", "mouthFrownRight", "mouthDimpleLeft", "mouthDimpleRight", "mouthStretchLeft",
    "mouthStretchRight", "mouthRollLower", "mouthRollUpper", "mouthShrugLower", "mouthShrugUpper",
    "mouthPressLeft", "mouthPressRight", "mouthLowerDownLeft", "mouthLowerDownRight", "mouthUpperUpLeft",
    "mouthUpperUpRight", "browDownLeft", "browDownRight", "browInnerUp", "browOuterUpLeft", "browOuterUpRight",
    "cheekPuff", "cheekSquintLeft", "cheekSquintRight", "noseSneerLeft", "noseSneerRight", "tongueOut",
)

# Squelette humanoïde standard : groupe → nombre d'os attendus. Les doigts comptent 3 phalanges × 5 par main.
HUMANOIDE_ATTENDU = {"hanches": 1, "colonne": 1, "cou": 1, "tete": 1, "clavicules": 2, "bras": 2,
                     "avant_bras": 2, "mains": 2, "cuisses": 2, "tibias": 2, "pieds": 2, "orteils": 2,
                     "doigts": 30, "machoire": 1, "yeux": 2}
DOIGTS = {"thumb": "pouce", "index": "index", "middle": "majeur", "ring": "annulaire", "pinky": "auriculaire",
          "little": "auriculaire"}
_MOTS = re.compile(r"[A-Z]+(?![a-z])[0-9]*|[A-Z]?[a-z]+[0-9]*|[0-9]+")


def _r(valeur: float | None, chiffres: int = 6) -> float | None:
    if valeur is None or not np.isfinite(valeur):
        return None
    return round(float(valeur), chiffres)


def _r_sig(valeur: float | None, chiffres: int = 6) -> float | None:
    """Arrondi à des chiffres significatifs : un écart de 1e-7 arrondi à six décimales se lirait 0."""
    if valeur is None or not np.isfinite(valeur):
        return None
    return float("%.*g" % (chiffres, float(valeur)))


# --------------------------------------------------------------------------- lecture

def _accesseur(gltf: dict, binaire: bytes, index: int) -> np.ndarray:
    """Valeurs d'un accesseur, accesseurs clairsemés compris (fréquents pour les cibles de morphing)."""
    from monde import glb_lecture

    acc = gltf["accessors"][index]
    valeurs = glb_lecture.accesseur(gltf, binaire, index)
    clairseme = acc.get("sparse")
    if not clairseme:
        return valeurs
    n = int(clairseme["count"])
    k = glb_lecture.COMPOSANTES[acc["type"]]

    def tranche(spec: dict, type_composante: int, composantes: int) -> np.ndarray:
        vue = gltf["bufferViews"][spec["bufferView"]]
        debut = vue.get("byteOffset", 0) + spec.get("byteOffset", 0)
        dtype = np.dtype(glb_lecture.TYPES[type_composante])
        brut = bytes(binaire[debut:debut + n * composantes * dtype.itemsize])
        return np.frombuffer(brut, dtype=dtype).reshape(n, composantes)

    indices = tranche(clairseme["indices"], clairseme["indices"]["componentType"], 1).reshape(-1).astype(np.int64)
    nouvelles = tranche(clairseme["values"], acc["componentType"], k).astype(np.float64)
    if acc.get("normalized"):
        nouvelles /= float(np.iinfo(np.dtype(glb_lecture.TYPES[acc["componentType"]])).max)
    valeurs = valeurs.copy()
    valeurs[indices] = nouvelles
    return valeurs


def _placer(v: np.ndarray, j_local: np.ndarray, matrices: np.ndarray) -> np.ndarray:
    """Position de chaque sommet sous chacune de ses influences : matrices[j] · v, pour chaque colonne."""
    lie = np.empty(j_local.shape + (3,))
    for colonne in range(j_local.shape[1]):
        for l in np.unique(j_local[:, colonne]):
            choisis = j_local[:, colonne] == l
            lie[choisis, colonne] = v[choisis] @ matrices[l, :3, :3].T + matrices[l, :3, 3]
    return lie


def _repere_monde(gltf: dict, parent_noeud: dict[int, int], cache: dict[int, np.ndarray], i: int) -> np.ndarray:
    """Repère monde d'un nœud par la chaîne de ses parents (une articulation peut être hors de la scène affichée).

    Itératif : une chaîne d'os de plusieurs milliers de nœuds ne doit pas épuiser la pile d'appels.
    """
    from monde import glb_lecture

    chaine, a = [], i
    while a is not None and a not in cache:
        chaine.append(a)
        a = parent_noeud.get(a)
    m = cache[a] if a is not None else np.eye(4)
    for b in reversed(chaine):
        m = m @ glb_lecture._trs(gltf["nodes"][b])
        cache[b] = m
    return cache[i]


def _parents_des_noeuds(gltf: dict) -> dict[int, int]:
    """Parent de chaque nœud. Lève ValueError si le graphe n'est pas une forêt (glTF 2.0 l'exige).

    Un nœud rangé sous lui-même par un détour ferait tourner sans fin tout parcours de la hiérarchie : la lecture
    des repères ne s'arrêterait jamais. Le graphe est donc vérifié avant d'être parcouru.
    """
    noeuds = gltf.get("nodes", [])
    n = len(noeuds)
    parent: dict[int, int] = {}
    for i, noeud in enumerate(noeuds):
        for c in noeud.get("children", []):
            c = int(c)
            if not 0 <= c < n:
                raise ValueError("nœud %d : enfant %d inexistant" % (i, c))
            if c in parent:
                raise ValueError("nœud %d rangé sous deux parents (%d et %d) : la hiérarchie n'est pas un arbre"
                                 % (c, parent[c], i))
            parent[c] = i
    termine: set[int] = set()
    for i in range(n):
        chemin: list[int] = []
        en_cours: set[int] = set()
        a: int | None = i
        while a is not None and a not in termine:
            if a in en_cours:
                raise ValueError("graphe de nœuds cyclique : le nœud %d est son propre ancêtre" % a)
            en_cours.add(a)
            chemin.append(a)
            a = parent.get(a)
        termine.update(chemin)
    for scene in gltf.get("scenes", []):
        for r in scene.get("nodes", []):
            if not 0 <= int(r) < n:
                raise ValueError("la scène désigne un nœud inexistant (%d)" % int(r))
    return parent


def _finies(valeurs: np.ndarray, quoi: str) -> np.ndarray:
    if not np.isfinite(valeurs).all():
        raise ValueError("%s : valeurs non finies (NaN ou infini)" % quoi)
    return valeurs


def _lire(chemin: Path) -> dict[str, Any]:
    """Peaux, articulations et sommets pondérés du fichier. Lève ValueError avec un motif lisible."""
    from monde import glb_lecture

    gltf, binaire = glb_lecture.lire(chemin)
    compression = sorted(set(gltf.get("extensionsRequired", [])) & set(COMPRESSIONS))
    if compression:
        raise ValueError("géométrie compressée non lue : %s" % ", ".join(compression))
    noeuds = gltf.get("nodes", [])
    peaux = gltf.get("skins", [])
    if not peaux:
        raise ValueError("aucune peau (skin) dans le fichier : rien n'est rigué")
    parent_noeud = _parents_des_noeuds(gltf)
    cache: dict[int, np.ndarray] = dict(glb_lecture.matrices_monde(gltf))
    limites: list[str] = []

    prims = glb_lecture.primitives(gltf)
    skinnees, attachees, libres = [], [], 0
    skinnees_hors_triangles: list[int] = []
    noeuds_articulation = sorted({int(j) for p in peaux for j in p.get("joints", [])})
    if any(not 0 <= j < len(noeuds) for j in noeuds_articulation):
        raise ValueError("une peau désigne une articulation hors des nœuds du fichier")
    est_articulation = set(noeuds_articulation)

    def ancetre_articulation(i: int) -> int | None:
        p = parent_noeud.get(i)
        while p is not None and p not in est_articulation:
            p = parent_noeud.get(p)
        return p

    for prim in prims:
        brut = gltf["meshes"][prim["maillage"]]["primitives"][prim["primitive"]]
        if "POSITION" not in prim["attributs"]:
            continue
        peau = noeuds[prim["noeud"]].get("skin")
        mode = int(brut.get("mode", 4))
        if mode != 4:
            # Points, lignes, bandes et éventails : la pose n'est mesurée que sur des triangles déclarés comme tels.
            limites.append("primitive %d du maillage %d (nœud %d) ignorée : mode de tracé %d, seuls les triangles "
                           "(mode 4) sont mesurés" % (prim["primitive"], prim["maillage"], prim["noeud"], mode))
            if peau is not None:
                skinnees_hors_triangles.append(mode)
            continue
        if peau is not None:
            if "JOINTS_0" in prim["attributs"] and "WEIGHTS_0" in prim["attributs"]:
                skinnees.append(prim)
            else:
                limites.append("primitive du nœud %d liée à une peau sans JOINTS_0/WEIGHTS_0 : ignorée"
                               % prim["noeud"])
        elif ancetre_articulation(prim["noeud"]) is not None:
            attachees.append(prim)
        else:
            libres += 1
    if not skinnees:
        if skinnees_hors_triangles:
            raise ValueError("aucune primitive skinnée en triangles : %d primitive(s) skinnée(s) en mode de tracé %s, "
                             "non mesurée(s)" % (len(skinnees_hors_triangles),
                                                 ", ".join(str(m) for m in sorted(set(skinnees_hors_triangles)))))
        raise ValueError("le fichier déclare %d peau(x) mais aucune primitive affichée n'est skinnée" % len(peaux))

    rang = {n: k for k, n in enumerate(noeuds_articulation)}
    nj = len(noeuds_articulation)
    reperes = _finies(np.stack([_repere_monde(gltf, parent_noeud, cache, n) for n in noeuds_articulation]),
                      "repères des articulations")
    parent = np.full(nj, -1, dtype=np.int64)
    for k, n in enumerate(noeuds_articulation):
        a = ancetre_articulation(n)
        if a is not None:
            parent[k] = rang[a]
    noms = [str(noeuds[n].get("name") or "noeud_%d" % n) for n in noeuds_articulation]

    blocs: list[dict[str, Any]] = []
    reperes_liaison = np.tile(np.eye(4), (nj, 1, 1))
    connu = np.zeros(nj, dtype=bool)
    ecart_liaison = np.zeros(nj)
    ecart_sommet = 0.0
    dispersion = 0.0
    peaux_utilisees = set()
    for prim, attachee in [(x, False) for x in skinnees] + [(x, True) for x in attachees]:
        brut = gltf["meshes"][prim["maillage"]]["primitives"][prim["primitive"]]
        v = _accesseur(gltf, binaire, prim["attributs"]["POSITION"])
        poids_morphing = gltf["meshes"][prim["maillage"]].get("weights") or []
        for t, w in zip(brut.get("targets", []), poids_morphing):
            if w and "POSITION" in t:
                v = v + float(w) * _accesseur(gltf, binaire, t["POSITION"])
        _finies(v, "positions de la primitive du nœud %d" % prim["noeud"])
        if "indices" in brut:
            f = _accesseur(gltf, binaire, brut["indices"]).astype(np.int64).reshape(-1)
        else:
            f = np.arange(len(v), dtype=np.int64)
        f = f[: len(f) - len(f) % 3].reshape(-1, 3)
        if len(f) and (f.max() >= len(v) or f.min() < 0):
            raise ValueError("indices de faces hors des sommets (nœud %d)" % prim["noeud"])
        m = _finies(prim["matrice"], "repère du nœud %d" % prim["noeud"])
        statique = v @ m[:3, :3].T + m[:3, 3]
        if np.linalg.det(m[:3, :3]) < 0:
            f = f[:, ::-1]
        if attachee:
            ancetre = rang[ancetre_articulation(prim["noeud"])]
            blocs.append({"statique": statique, "faces": f, "articulation": np.full((len(v), 1), ancetre),
                          "poids": np.ones((len(v), 1)), "lie": statique[:, None, :].copy(), "peau": False})
            continue
        i_peau = int(noeuds[prim["noeud"]]["skin"])
        peaux_utilisees.add(i_peau)
        peau = peaux[i_peau]
        joints = [int(j) for j in peau.get("joints", [])]
        if "inverseBindMatrices" in peau:
            ibm = _accesseur(gltf, binaire, peau["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
            if len(ibm) < len(joints):
                raise ValueError("peau %d : %d matrices de liaison pour %d articulations"
                                 % (i_peau, len(ibm), len(joints)))
            _finies(ibm, "matrices de liaison inverses de la peau %d" % i_peau)
        else:
            ibm = np.tile(np.eye(4), (len(joints), 1, 1))
        liaison = np.stack([cache.get(j) if j in cache else _repere_monde(gltf, parent_noeud, cache, j)
                            for j in joints]) @ ibm[:len(joints)]
        jeux_j, jeux_w, k = [], [], 0
        while "JOINTS_%d" % k in prim["attributs"] and "WEIGHTS_%d" % k in prim["attributs"]:
            jeux_j.append(_accesseur(gltf, binaire, prim["attributs"]["JOINTS_%d" % k]).astype(np.int64))
            jeux_w.append(_finies(_accesseur(gltf, binaire, prim["attributs"]["WEIGHTS_%d" % k]),
                                  "poids WEIGHTS_%d de la primitive du nœud %d" % (k, prim["noeud"])))
            k += 1
        j_local, poids = np.concatenate(jeux_j, axis=1), np.concatenate(jeux_w, axis=1)
        hors = (j_local >= len(joints)) | (j_local < 0)
        if (hors & (poids != 0)).any():
            raise ValueError("peau %d : un sommet pondéré désigne une articulation inexistante (indice %d)"
                             % (i_peau, int(j_local[hors & (poids != 0)].max())))
        j_local = np.where(hors, 0, j_local)
        poids = np.where(hors, 0.0, poids)
        globaux = np.array([rang[j] for j in joints], dtype=np.int64)
        # Repère de liaison de chaque articulation : celui où son IBM ramène le maillage sur son nœud, B = M·IBM⁻¹.
        # La première primitive qui l'emploie le fixe ; une IBM singulière n'en définit aucun.
        for l, g in enumerate(globaux):
            if not connu[g] and abs(np.linalg.det(ibm[l, :3, :3])) > 0:
                reperes_liaison[g] = m @ np.linalg.inv(ibm[l])
                connu[g] = True
        lie = _placer(v, j_local, liaison)
        # Écart de liaison lu sur les sommets que chaque matrice pilote, au prorata de leur poids : lu ailleurs (aux
        # coins de la boîte englobante), une rotation de 2° d'un poignet se mesurerait au bras de levier du bras
        # entier, et un écart dépasserait la taille de l'objet.
        somme = poids.sum(axis=1)
        pondere = somme > 0
        if pondere.any():
            part = np.where(pondere[:, None], poids / np.where(pondere, somme, 1.0)[:, None], 0.0)
            ecart_influence = np.linalg.norm(lie - statique[:, None, :], axis=2) * part
            actifs = poids > 0
            np.maximum.at(ecart_liaison, globaux[j_local[actifs]], ecart_influence[actifs])
            moyen = np.einsum("nk,nkd->nd", part[pondere], lie[pondere])
            ecart_sommet = max(ecart_sommet, float(np.linalg.norm(moyen - statique[pondere], axis=1).max()))
            # Dispersion : où les influences d'un même sommet le placent les unes par rapport aux autres.
            ecart_interne = np.linalg.norm(lie[pondere] - moyen[:, None, :], axis=2)
            dispersion = max(dispersion, float(np.where(actifs[pondere], ecart_interne, 0.0).max()))
        blocs.append({"statique": statique, "faces": f, "articulation": globaux[j_local], "poids": poids,
                      "lie": lie, "peau": True, "_v": v, "_j": j_local, "_ibm": ibm[:len(joints)],
                      "_globaux": globaux})

    # Une articulation qu'aucune IBM inversible ne situe garde le repère de son nœud : sa pose de liaison est
    # inconnue, celle du fichier est la seule disponible.
    if not connu.all():
        limites.append("%d articulation(s) sans matrice de liaison inversible : repère du nœud pris pour la "
                       "liaison" % int((~connu).sum()))
        reperes_liaison[~connu] = reperes[~connu]
    for b in blocs:
        if b["peau"]:
            b["lie_liaison"] = _placer(b.pop("_v"), b.pop("_j"), reperes_liaison[b.pop("_globaux")] @ b.pop("_ibm"))
        else:
            a = b["articulation"][0, 0]
            suivi = reperes_liaison[a] @ np.linalg.inv(reperes[a])
            b["lie_liaison"] = (b["statique"] @ suivi[:3, :3].T + suivi[:3, 3])[:, None, :]

    k_max = max(b["articulation"].shape[1] for b in blocs)
    decalage, faces = 0, []
    for b in blocs:
        manque = k_max - b["articulation"].shape[1]
        if manque:
            n = len(b["statique"])
            b["articulation"] = np.concatenate([b["articulation"], np.full((n, manque), nj)], axis=1)
            b["poids"] = np.concatenate([b["poids"], np.zeros((n, manque))], axis=1)
            b["lie"] = np.concatenate([b["lie"], np.zeros((n, manque, 3))], axis=1)
            b["lie_liaison"] = np.concatenate([b["lie_liaison"], np.zeros((n, manque, 3))], axis=1)
        faces.append(b["faces"] + decalage)
        decalage += len(b["statique"])
    articulation = np.concatenate([b["articulation"] for b in blocs])
    poids = np.concatenate([b["poids"] for b in blocs])
    # Un emplacement vide (poids nul) désigne la colonne sentinelle nj, jamais une vraie articulation.
    articulation = np.where(poids == 0, nj, articulation)

    noms_cibles: list[str] = []
    nombre_cibles = 0
    for maillage in gltf.get("meshes", []):
        prims_m = maillage.get("primitives", [])
        n_cibles = max((len(p.get("targets", [])) for p in prims_m), default=0)
        nombre_cibles += n_cibles
        noms_cibles += [str(x) for x in (maillage.get("extras") or {}).get("targetNames", [])][:n_cibles]
    if libres:
        limites.append("%d primitive(s) ni skinnée(s) ni rangée(s) sous une articulation : hors de la mesure"
                       % libres)
    return {
        "noms": noms, "parent": parent, "reperes": reperes, "reperes_liaison": reperes_liaison,
        "statique": np.concatenate([b["statique"] for b in blocs]), "faces": np.concatenate(faces),
        "articulation": articulation, "poids": poids, "lie": np.concatenate([b["lie"] for b in blocs]),
        "lie_liaison": np.concatenate([b["lie_liaison"] for b in blocs]),
        "peau": np.concatenate([np.full(len(b["statique"]), b["peau"]) for b in blocs]),
        "ecart_liaison": ecart_liaison, "ecart_liaison_sommet": ecart_sommet, "dispersion_liaison": dispersion,
        "peaux": len(peaux), "peaux_utilisees": len(peaux_utilisees),
        "primitives": {"skinnees": len(skinnees), "attachees_a_une_articulation": len(attachees),
                       "libres": libres},
        "cibles": noms_cibles, "nombre_cibles": nombre_cibles, "limites": limites,
    }


# --------------------------------------------------------------------------- outils

def _centiles(valeurs: np.ndarray, masses: np.ndarray, qs: tuple[float, ...],
              masse_nulle: float = 0.0) -> list[float]:
    """Centiles pondérés de valeurs positives ; `masse_nulle` ajoute de la masse à la valeur 0."""
    total = masse_nulle + float(masses.sum())
    if total <= 0:
        return [0.0 for _ in qs]
    ordre = np.argsort(valeurs, kind="stable")
    cumul = masse_nulle + np.cumsum(masses[ordre])
    sortie = []
    for q in qs:
        cible = q / 100.0 * total
        if cible <= masse_nulle or not len(valeurs):
            sortie.append(0.0)
        else:
            sortie.append(float(valeurs[ordre][min(int(np.searchsorted(cumul, cible)), len(valeurs) - 1)]))
    return sortie


def _queue_ponderee(valeurs: np.ndarray, masses: np.ndarray, part: float, masse_nulle: float = 0.0) -> float:
    """Plus petite valeur au-dessus de laquelle se trouve la fraction `part` de la masse (centile 100·(1−part)).

    Seule la queue est triée : un centile élevé de 800 000 arêtes, douze fois par articulation, ne justifie pas
    un tri complet. Si la queue choisie ne porte pas assez de masse (masses très inégales), tout est trié.
    """
    total = masse_nulle + float(masses.sum())
    if total <= 0 or not len(valeurs):
        return 0.0
    cible = part * total
    k = min(len(valeurs), max(1024, int(4 * part * len(valeurs)) + 1))
    if k < len(valeurs):
        haut = np.argpartition(valeurs, len(valeurs) - k)[len(valeurs) - k:]
        if float(masses[haut].sum()) >= cible:
            ordre = haut[np.argsort(-valeurs[haut], kind="stable")]
            cumul = np.cumsum(masses[ordre])
            return float(valeurs[ordre[min(int(np.searchsorted(cumul, cible)), len(ordre) - 1)]])
    return _centiles(valeurs, masses, (100.0 * (1.0 - part),), masse_nulle)[0]


def _composantes(n: int, aretes: np.ndarray) -> np.ndarray:
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    graphe = coo_matrix((np.ones(len(aretes), dtype=np.int8), (aretes[:, 0], aretes[:, 1])), shape=(n, n))
    return connected_components(graphe, directed=False)[1]


def _graphe_longueurs(n: int, aretes: np.ndarray, longueur: np.ndarray, plancher: float):
    from scipy.sparse import coo_matrix

    # Une arête de longueur nulle disparaîtrait du graphe creux : elle reçoit un plancher infime.
    poids = np.maximum(longueur, plancher)
    return coo_matrix((poids, (aretes[:, 0], aretes[:, 1])), shape=(n, n)).tocsr()


def _rotation(axe: np.ndarray, angle: float) -> np.ndarray:
    a = axe / np.linalg.norm(axe)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * (k @ k)


def _orthonorme(m: np.ndarray) -> np.ndarray:
    """Rotation la plus proche (décomposition polaire) : l'échelle d'un repère ne déforme pas ses axes."""
    u, _, vt = np.linalg.svd(m)
    q = u @ vt
    if np.linalg.det(q) < 0:
        u[:, -1] *= -1
        q = u @ vt
    return q


def _sous_arbres(parent: np.ndarray) -> np.ndarray:
    """masque[j, i] : l'articulation i appartient au sous-arbre de j (j compris). Colonne sentinelle en plus."""
    nj = len(parent)
    masque = np.zeros((nj, nj + 1), dtype=bool)
    for i in range(nj):
        a = i
        while a >= 0:
            masque[a, i] = True
            a = parent[a]
    return masque


def _volumes(p: np.ndarray, faces: np.ndarray, sommet: np.ndarray) -> np.ndarray:
    """Volume signé du tétraèdre (sommet, face) : sa somme sur une surface fermée est son volume."""
    a, b, c = p[faces[:, 0]] - sommet, p[faces[:, 1]] - sommet, p[faces[:, 2]] - sommet
    return np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0


def _souder(points: np.ndarray, tolerance: float) -> tuple[np.ndarray, np.ndarray]:
    """Grappes de sommets distants de moins de `tolerance` (fermeture transitive des paires proches).

    Rend (premier, inverse) : un représentant par grappe (le plus petit indice) et la grappe de chaque sommet.
    Les grappes sont rangées par les coordonnées de leur représentant, et non par l'ordre du fichier : une soupe
    de triangles et le même maillage indexé donnent alors le même maillage soudé, dans le même ordre.
    """
    from scipy.spatial import cKDTree

    n = len(points)
    paires = cKDTree(points).query_pairs(tolerance, output_type="ndarray") if n else np.zeros((0, 2), np.int64)
    etiquette = _composantes(n, paires) if len(paires) else np.arange(n)
    representant = np.full(int(etiquette.max()) + 1 if n else 0, n, dtype=np.int64)
    np.minimum.at(representant, etiquette, np.arange(n))
    p = points[representant]
    ordre = np.lexsort((p[:, 2], p[:, 1], p[:, 0]))
    rang = np.empty(len(ordre), dtype=np.int64)
    rang[ordre] = np.arange(len(ordre))
    return representant[ordre], rang[etiquette]


def _aretes_et_incidence(faces: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Arêtes uniques (extrémités triées), nombre de faces de chacune, et les trois arêtes de chaque face."""
    extremites = np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
    cle = extremites[:, 0] * (n + 1) + extremites[:, 1]
    _, premier, inverse, compte = np.unique(cle, return_index=True, return_inverse=True, return_counts=True)
    return extremites[premier], compte, inverse.reshape(3, -1).T


def _total_par_articulation(j: np.ndarray, w: np.ndarray, nj: int) -> np.ndarray:
    """Poids total de l'articulation de chaque emplacement dans son sommet : une articulation citée deux fois
    dans un même sommet y porte la somme de ses deux poids."""
    egal = j[:, :, None] == j[:, None, :]
    total = np.einsum("nab,nb->na", egal, w)
    return np.where(j < nj, total, 0.0)


def _dominant(total: np.ndarray, j: np.ndarray, positions: np.ndarray, centres: np.ndarray,
              rang: np.ndarray) -> np.ndarray:
    """Articulation qui domine chaque point (le dernier axe de `total` et `j` porte les candidates).

    Les candidates sont celles dont le poids est indiscernable du plus fort ; parmi elles, la plus proche du
    point (centre de l'articulation en pose de liaison), puis le rang canonique (nom, profondeur), jamais le
    numéro du nœud, qui est arbitraire. `centres` et `rang` portent une ligne sentinelle en dernière position.
    """
    plus_fort = total.max(axis=-1, keepdims=True)
    candidate = (total >= plus_fort - INDISCERNABLE) & (total > 0)
    distance = np.linalg.norm(positions[..., None, :] - centres[j], axis=-1)
    distance = np.where(candidate, distance, np.inf)
    proche = candidate & (distance <= distance.min(axis=-1, keepdims=True))
    cle = np.where(proche, rang[j], np.iinfo(np.int64).max)
    choix = np.argmin(cle, axis=-1)
    return np.take_along_axis(j, choix[..., None], axis=-1)[..., 0]


def _barycentres(n: int) -> np.ndarray:
    """Centres des n² sous-triangles égaux d'un triangle découpé en n sur chaque côté (coordonnées barycentriques)."""
    points = []
    for i in range(n):
        for k in range(n - i):
            points.append(((i + 1 / 3) / n, (k + 1 / 3) / n))
            if i + k < n - 1:
                points.append(((i + 2 / 3) / n, (k + 2 / 3) / n))
    b = np.asarray(points)
    return np.column_stack([1.0 - b.sum(axis=1), b])


# --------------------------------------------------------------------------- squelette décrit

def _mots(nom: str) -> list[str]:
    return [m.lower() for m in _MOTS.findall(str(nom or ""))]


def _groupe_humanoide(nom: str) -> str | None:
    """Groupe d'un os humanoïde lu sur des mots entiers, chiffres de numérotation retirés."""
    mots = {re.sub(r"[0-9]+$", "", m) for m in _mots(nom)} - {""}
    if "end" in mots:
        return None                                  # os terminal d'export : une extrémité, pas un os
    if mots & set(DOIGTS):
        return "doigts"
    if mots & {"toe", "toes", "toebase", "ball"}:
        return "orteils"
    if "foot" in mots:
        return "pieds"
    if "jaw" in mots:
        return "machoire"
    if mots & {"eye", "eyeball"}:
        return "yeux"
    if mots & {"hand", "wrist"}:
        return "mains"
    if mots & {"forearm", "lowerarm", "elbow"} or ("arm" in mots and mots & {"fore", "lower"}):
        return "avant_bras"
    if "upperarm" in mots or "arm" in mots:
        return "bras"
    if mots & {"shoulder", "clavicle", "collar", "collarbone"}:
        return "clavicules"
    if mots & {"thigh", "upleg", "upperleg", "femur"} or ("leg" in mots and mots & {"up", "upper"}):
        return "cuisses"
    if mots & {"shin", "calf", "knee", "lowerleg", "leg"}:
        return "tibias"
    if "neck" in mots:
        return "cou"
    if "head" in mots:
        return "tete"
    if mots & {"spine", "chest", "upperchest", "torso", "abdomen", "lumbar"}:
        return "colonne"
    if mots & {"hips", "hip", "pelvis"}:
        return "hanches"
    return None


def _cote_par_le_nom(nom: str) -> tuple[int, str | None]:
    try:
        from universal_gltf_rigger import cote_d_un_os
    except ImportError as erreur:
        return 0, "côté par le nom indisponible (%s)" % erreur
    return int(cote_d_un_os(nom)), None


def decrire_squelette(noms: list[str], cibles: list[str] | None = None,
                      nombre_cibles: int | None = None) -> dict[str, Any]:
    """Correspondance des noms avec un squelette humanoïde standard et cibles ARKit. Ne juge rien."""
    groupes: dict[str, list[str]] = {g: [] for g in HUMANOIDE_ATTENDU}
    doigts = {"gauche": 0, "droite": 0, "sans_cote": 0}
    limites = []
    non_reconnus = 0
    for nom in noms:
        g = _groupe_humanoide(nom)
        if g is None:
            non_reconnus += 1
            continue
        groupes[g].append(nom)
        if g == "doigts":
            cote, motif = _cote_par_le_nom(nom)
            if motif and motif not in limites:
                limites.append(motif)
            doigts["gauche" if cote < 0 else "droite" if cote > 0 else "sans_cote"] += 1
    couverture = {g: {"trouves": len(v), "attendus": HUMANOIDE_ATTENDU[g],
                      "couverture": _r(min(len(v), HUMANOIDE_ATTENDU[g]) / HUMANOIDE_ATTENDU[g], 4),
                      "noms": v[:32]} for g, v in groupes.items()}
    attendus = sum(HUMANOIDE_ATTENDU.values())
    couverts = sum(min(len(v), HUMANOIDE_ATTENDU[g]) for g, v in groupes.items())
    cibles = list(cibles or [])
    normalise = {re.sub(r"[^a-z0-9]", "", re.split(r"[.:|/]", c)[-1].lower()) for c in cibles}
    presentes = [a for a in ARKIT if a.lower() in normalise]
    return {"humanoide": {"groupes": couverture, "doigts_par_main": doigts,
                          "couverture_globale": _r(couverts / attendus, 4),
                          "os_reconnus": len(noms) - non_reconnus, "os_non_reconnus": non_reconnus},
            "cibles_de_morphing": {"nombre": int(len(cibles) if nombre_cibles is None else nombre_cibles),
                                   "noms": cibles[:64], "arkit_presentes": len(presentes),
                                   "arkit_attendues": len(ARKIT), "arkit_absentes": [a for a in ARKIT
                                                                                     if a not in presentes]},
            "limites": limites}


# --------------------------------------------------------------------------- mesure

def _symetrie(ctx: dict[str, Any], p: np.ndarray, sommets: np.ndarray) -> dict[str, Any]:
    """Symétrie du squelette dans une pose : articulations `p`, sommets `sommets` de la même pose."""
    from scipy.spatial import cKDTree

    parent, noms = ctx["parent"], ctx["noms"]
    nj = len(p)
    if nj < 2:
        return {"bilateral": False, "motif": "moins de deux articulations"}
    taille = float(np.linalg.norm(np.ptp(p, axis=0)))
    if taille <= 0:
        return {"bilateral": False, "motif": "articulations confondues"}
    ancetre = ctx["sous_arbres"][:, :nj]
    tolerance = APPARIEMENT_RELATIF * taille
    arbre = cKDTree(p)
    centre = p - p.mean(axis=0)
    _, vecteurs = np.linalg.eigh(centre.T @ centre)
    meilleur = None
    for k in range(3):
        n = vecteurs[:, k].copy()
        d = float(np.median(p @ n))
        for _ in range(10):
            miroir = p - 2.0 * (p @ n - d)[:, None] * n
            distance, image = arbre.query(miroir)
            mutuel = image[image] == np.arange(nj)
            # Une articulation et son ancêtre ne sont jamais en miroir : une chaîne droite n'est pas bilatérale.
            lignee = ancetre[np.arange(nj), image] | ancetre[image, np.arange(nj)]
            proche = distance <= tolerance
            lateral = mutuel & proche & (image != np.arange(nj)) & ~lignee
            central = proche & (image == np.arange(nj))
            if not lateral.any():
                break
            i = np.flatnonzero(lateral)
            ecart = p[i] - p[image[i]]
            ecart *= np.sign(ecart @ n + EGAL)[:, None]
            nouveau = ecart.sum(axis=0)
            if np.linalg.norm(nouveau) <= 0:
                break
            nouveau /= np.linalg.norm(nouveau)
            appuis = np.concatenate([0.5 * (p[i] + p[image[i]]), p[central]])
            d_nouveau = float((appuis @ nouveau).mean())
            stable = abs(float(nouveau @ n)) > 1 - 1e-12 and abs(d_nouveau - d) < 1e-12 * taille
            n, d = nouveau, d_nouveau
            if stable:
                break
        miroir = p - 2.0 * (p @ n - d)[:, None] * n
        distance, image = arbre.query(miroir)
        mutuel = image[image] == np.arange(nj)
        lignee = ancetre[np.arange(nj), image] | ancetre[image, np.arange(nj)]
        lateral = mutuel & (distance <= tolerance) & (image != np.arange(nj)) & ~lignee
        central = (distance <= tolerance) & (image == np.arange(nj))
        apparies = lateral | central
        residu = float(distance[apparies].mean() / taille) if apparies.any() else float("inf")
        cle = (int(lateral.sum()), -residu)
        if meilleur is None or cle > meilleur["cle"]:
            meilleur = {"cle": cle, "n": n, "d": d, "lateral": lateral, "central": central, "image": image,
                        "residu": residu}
    lateral = meilleur["lateral"]
    rapport: dict[str, Any] = {
        "bilateral": bool(lateral.any()),
        "paires": int(lateral.sum() // 2), "centrales": int(meilleur["central"].sum()),
        "non_appariees": int(nj - lateral.sum() - meilleur["central"].sum()),
        "residu_relatif": _r(meilleur["residu"]),
    }
    if not lateral.any():
        return rapport
    n, d = meilleur["n"], meilleur["d"]
    cote_os = np.sign(p @ n - d)
    hauteur = sommets @ n - d
    cote_sommet = np.sign(hauteur)
    aire = ctx["aire_sommet"][:, None]
    j, w = ctx["j_s"], ctx["w_s"]
    lateral_s = np.append(lateral, False)[j]
    cote_slot = np.append(cote_os, 0.0)[j]

    def fuite(cote_des_os: np.ndarray) -> tuple[float | None, float | None]:
        oppose = lateral_s & (cote_des_os * cote_sommet[:, None] < 0)
        masse = aire * w * lateral_s
        brute = float((masse * oppose).sum() / masse.sum()) if masse.sum() > 0 else None
        masse_e = masse * np.abs(hauteur)[:, None]
        ponderee = float((masse_e * oppose).sum() / masse_e.sum()) if masse_e.sum() > 0 else None
        return brute, ponderee

    brute, ponderee = fuite(cote_slot)
    rapport.update({"normale_du_plan": [_r(v, 4) for v in n],
                    "part_des_poids_lateraux_de_l_autre_cote": _r(brute),
                    "part_ponderee_par_l_eloignement_au_plan": _r(ponderee)})
    # Recoupement par le nom : la géométrie a déjà répondu, le nom ne fait que confirmer ou contredire.
    cotes_nom, motif = np.zeros(nj), None
    for i in np.flatnonzero(lateral):
        cotes_nom[i], motif = _cote_par_le_nom(noms[i])
        if motif:
            break
    if motif:
        rapport["par_les_noms"] = {"mesurable": False, "motif": motif}
        return rapport
    nommes = lateral & (cotes_nom != 0)
    if not nommes.any():
        rapport["par_les_noms"] = {"mesurable": False, "motif": "aucun os latéral ne porte de côté dans son nom"}
        return rapport
    accord_direct = int((cotes_nom[nommes] == cote_os[nommes]).sum())
    accord_inverse = int((cotes_nom[nommes] == -cote_os[nommes]).sum())
    orientation = 1.0 if accord_direct >= accord_inverse else -1.0
    centrales_nommees = [noms[i] for i in np.flatnonzero(meilleur["central"])
                         if _cote_par_le_nom(noms[i])[0] != 0]
    brute_n, ponderee_n = fuite(np.append(cotes_nom * orientation, 0.0)[j])
    rapport["par_les_noms"] = {
        "mesurable": True, "os_lateraux_nommes": int(nommes.sum()),
        "part_en_accord_avec_la_geometrie": _r(max(accord_direct, accord_inverse) / nommes.sum(), 4),
        "os_centraux_nommes_d_un_cote": centrales_nommees[:16],
        "part_des_poids_lateraux_de_l_autre_cote": _r(brute_n),
        "part_ponderee_par_l_eloignement_au_plan": _r(ponderee_n)}
    return rapport


def _partition_geodesique(ctx: dict[str, Any]) -> dict[str, Any]:
    """Os le plus proche de chaque sommet le long de la surface, depuis des points pris sur les segments des os."""
    from scipy.sparse.csgraph import dijkstra
    from scipy.spatial import cKDTree

    nw = len(ctx["repos"])
    pondere, dominant = ctx["pondere"], ctx["dominant"]
    deformants = np.unique(dominant[pondere])
    candidats = np.flatnonzero(pondere)
    arbre = cKDTree(ctx["repos"][candidats])
    graines, os_graine, eloignement = [], [], []
    enfants = {b: np.flatnonzero(ctx["parent"] == b) for b in deformants}
    for b in deformants:
        tete = ctx["centres"][b]
        if len(enfants[b]):
            points = [tete + t * (ctx["centres"][e] - tete) for e in enfants[b] for t in FRACTIONS_DU_SEGMENT]
            sens = [ctx["centres"][e] - tete for e in enfants[b] for _ in FRACTIONS_DU_SEGMENT]
        else:
            # Os terminal : il prolonge son parent, dont il garde la direction.
            p = ctx["parent"][b]
            points, sens = [tete], [tete - ctx["centres"][p] if p >= 0 else np.zeros(3)]
        points = np.asarray(points)
        distance, _ = arbre.query(points)
        # Le collier entier, pas un seul sommet : sur un membre rond, tous les sommets d'un anneau sont à égale
        # distance de l'os, et en choisir un au hasard décalerait toute la partition. Chaque sommet du collier
        # part avec sa distance au plan de coupe de l'os en ce point (sa distance le long de l'os) : le front de
        # départ est alors celui que la surface propage, une fonction continue de la position, et non la liste
        # des anneaux qui tombent dans le collier, qui change avec la finesse du maillage.
        for point, d, axe in zip(points, distance, sens):
            norme = float(np.linalg.norm(axe))
            for s in arbre.query_ball_point(point, d * COLLIER + EGAL * ctx["diagonale"]):
                ecart = ctx["repos"][candidats[s]] - point
                graines.append(int(candidats[s]))
                os_graine.append(int(b))
                eloignement.append(abs(float(ecart @ axe)) / norme if norme > 0
                                   else max(0.0, float(np.linalg.norm(ecart)) - float(d)))
    graines, os_graine, eloignement = np.asarray(graines), np.asarray(os_graine), np.asarray(eloignement)
    # Un nœud virtuel par os, relié à ses graines par leur excès de distance : la source qui atteint un sommet
    # désigne l'os. Les sources sont rangées par rang canonique, jamais par numéro de nœud.
    os_tries = deformants[np.argsort(ctx["rang"][deformants], kind="stable")]
    virtuel = np.full(len(ctx["noms"]) + 1, -1, dtype=np.int64)
    virtuel[os_tries] = nw + np.arange(len(os_tries))
    plancher = 1e-12 * ctx["diagonale"]
    surface = _graphe_longueurs(nw, ctx["aretes"], ctx["longueur"], plancher).tocoo()
    taille = nw + len(os_tries)
    graphe = _min_des_doublons(surface, virtuel[os_graine], graines, np.maximum(eloignement, plancher), taille)
    distance, _, source = dijkstra(graphe, directed=False, indices=nw + np.arange(len(os_tries)), min_only=True,
                                   return_predecessors=True)
    distance, source = distance[:nw], source[:nw]
    atteint = pondere & (source >= 0)
    proche = np.full(nw, -1, dtype=np.int64)
    proche[atteint] = os_tries[source[atteint] - nw]
    return {"proche": proche, "distance": np.where(atteint, distance, np.inf), "atteint": atteint,
            "graines": graines, "os_graine": os_graine}


def _min_des_doublons(surface, lignes: np.ndarray, colonnes: np.ndarray, valeurs: np.ndarray, taille: int):
    """Graphe surface + liens virtuels. Un sommet pris dans deux colliers du même os garde le plus court de ses deux
    liens : le graphe creux additionnerait les doublons, et l'allongerait."""
    from scipy.sparse import coo_matrix

    cle = lignes * taille + colonnes
    ordre = np.lexsort((valeurs, cle))
    _, premier = np.unique(cle[ordre], return_index=True)
    choisis = ordre[premier]
    return coo_matrix((np.concatenate([surface.data, valeurs[choisis]]),
                       (np.concatenate([surface.row, lignes[choisis]]),
                        np.concatenate([surface.col, colonnes[choisis]]))), shape=(taille, taille)).tocsr()


def _fraction_dominee_par_un_autre(ctx: dict[str, Any], faces: np.ndarray, proche: np.ndarray,
                                   distance: np.ndarray, beta: np.ndarray) -> np.ndarray:
    """Part de l'aire de chaque face où l'os dominant n'est pas le plus proche le long de la surface.

    Lue en sous-triangles égaux : les poids y sont interpolés linéairement, et la distance à chaque os présent
    aux sommets aussi (à un sommet qui n'en relève pas, elle est prolongée depuis un sommet de la face qui en
    relève, par le côté qui les joint). Les deux frontières tombent ainsi à l'intérieur des triangles, là où
    elles sont, et non sur la rangée de sommets la plus proche.
    """
    j_s, total, repos = ctx["j_s"], ctx["total"], ctx["repos"]
    m, k = len(faces), j_s.shape[1]
    candidates = j_s[faces].reshape(m, 3 * k)
    egal = j_s[faces][:, :, None, :] == candidates[:, None, :, None]
    poids = np.where(egal, total[faces][:, :, None, :], 0.0).max(axis=3)              # (m, 3 sommets, 3k)
    poids_ech = np.einsum("mvs,tv->mts", poids, beta)
    x = repos[faces]
    position = np.einsum("mvd,tv->mtd", x, beta)
    forme = poids_ech.shape
    dominant = _dominant(poids_ech, np.broadcast_to(candidates[:, None, :], forme), position,
                         ctx["centres_sentinelle"], ctx["rang_sentinelle"])
    etiquette = proche[faces]                                                         # (m, 3)
    d_sommet = distance[faces]
    longueur = np.linalg.norm(x[:, :, None, :] - x[:, None, :, :], axis=3)           # (m, u, v)
    meme = etiquette[:, :, None] == etiquette[:, None, :]                             # (m, a, u)
    prolonge = np.where(meme[:, :, :, None], d_sommet[:, None, :, None] + longueur[:, None, :, :], np.inf)
    d_etiquette = prolonge.min(axis=2)                                                # (m, a, v)
    # Le voisin qui relève de l'autre os n'est pas toujours dans la face (la diagonale d'un quadrilatère sépare un
    # sommet de son voisin le long de l'os) : la meilleure distance par un voisin d'un autre os est aussi lue.
    second = np.where(ctx["seconde_etiquette"][faces][:, None, :] == etiquette[:, :, None],
                      ctx["seconde_distance"][faces][:, None, :], np.inf)
    d_etiquette = np.minimum(d_etiquette, second)
    d_ech = np.einsum("mav,tv->mta", d_etiquette, beta)
    plus_proche = np.take_along_axis(etiquette, np.argmin(d_ech, axis=2), axis=1)
    return (dominant != plus_proche).mean(axis=1)


def _captation_repos(ctx: dict[str, Any]) -> dict[str, Any]:
    nw = len(ctx["repos"])
    aretes, aire_v, composante = ctx["aretes"], ctx["aire_sommet"], ctx["composante"]
    pondere, dominant = ctx["pondere"], ctx["dominant"]
    aire_totale = float(aire_v[pondere].sum()) or 1.0
    # Morceaux dominés : arêtes dont les deux bouts ont le même os dominant.
    meme = pondere[aretes[:, 0]] & pondere[aretes[:, 1]] & (dominant[aretes[:, 0]] == dominant[aretes[:, 1]])
    morceau = _composantes(nw, aretes[meme])
    partition = _partition_geodesique(ctx)
    proche, atteint = partition["proche"], partition["atteint"]

    # Un morceau dominé par un os rejoint-il la région de cet os dans la partition géodésique ? Un sommet du
    # morceau, ou un voisin immédiat, ou une graine de l'os, suffit. Sinon le morceau est porté par un os dont la
    # région est ailleurs sur la surface, ou sur une autre pièce : la jambe gauche portée par la cuisse droite.
    rejoint = np.zeros(int(morceau.max()) + 1, dtype=bool)
    rejoint[morceau[pondere & (proche == dominant)]] = True
    for a, b in ((0, 1), (1, 0)):
        ok = pondere[aretes[:, a]] & (proche[aretes[:, b]] == dominant[aretes[:, a]])
        rejoint[morceau[aretes[ok, a]]] = True
    g, og = partition["graines"], partition["os_graine"]
    rejoint[morceau[g[dominant[g] == og]]] = True
    hors_region = pondere & ~rejoint[morceau]

    par_os = []
    secondaire_meme, secondaire_autre = 0.0, 0.0
    for b in np.unique(dominant[pondere]):
        sommets = np.flatnonzero(pondere & (dominant == b))
        etiquettes, rangs = np.unique(morceau[sommets], return_inverse=True)
        aires = np.bincount(rangs, weights=aire_v[sommets])
        principal = int(np.argmax(aires))
        comp_principale = composante[sommets[rangs == principal][0]]
        comp_morceau = np.zeros(len(etiquettes), dtype=np.int64)
        comp_morceau[rangs] = composante[sommets]
        autres = np.arange(len(etiquettes)) != principal
        a_meme = float(aires[autres & (comp_morceau == comp_principale)].sum())
        a_autre = float(aires[autres & (comp_morceau != comp_principale)].sum())
        secondaire_meme += a_meme
        secondaire_autre += a_autre
        par_os.append({"os": ctx["noms"][b], "morceaux": int(len(etiquettes)),
                       "part_aire_dominee": _r(aires.sum() / aire_totale),
                       "part_aire_hors_du_morceau_principal_meme_piece": _r(a_meme / aire_totale),
                       "part_aire_hors_du_morceau_principal_autre_piece": _r(a_autre / aire_totale),
                       "part_aire_hors_de_sa_region_geodesique": _r(float(aire_v[sommets][hors_region[sommets]].sum())
                                                                    / aire_totale)})
    par_os.sort(key=lambda x: (-(x["part_aire_hors_du_morceau_principal_meme_piece"]
                                 + x["part_aire_hors_du_morceau_principal_autre_piece"]
                                 + x["part_aire_hors_de_sa_region_geodesique"]), x["os"]))

    # Dominant et plus proche comparés à l'intérieur des faces : seules celles où l'un ou l'autre change d'un
    # sommet à l'autre sont découpées, les autres sont d'une seule classe.
    faces, aire_f = ctx["faces"], ctx["aire_face"]
    face_atteinte = atteint[faces].all(axis=1)
    sommet, voisin = np.concatenate([aretes[:, 0], aretes[:, 1]]), np.concatenate([aretes[:, 1], aretes[:, 0]])
    par_voisin = np.concatenate([ctx["longueur"], ctx["longueur"]]) + partition["distance"][voisin]
    autre = atteint[sommet] & atteint[voisin] & (proche[sommet] != proche[voisin])
    seconde_etiquette = np.full(nw, -1, dtype=np.int64)
    seconde_distance = np.full(nw, np.inf)
    if autre.any():
        s_, v_, d_ = sommet[autre], voisin[autre], par_voisin[autre]
        ordre = np.lexsort((ctx["rang"][proche[v_]], d_, s_))
        _, premier = np.unique(s_[ordre], return_index=True)
        choisis = ordre[premier]
        seconde_etiquette[s_[choisis]] = proche[v_[choisis]]
        seconde_distance[s_[choisis]] = d_[choisis]
    ctx = dict(ctx, seconde_etiquette=seconde_etiquette, seconde_distance=seconde_distance)
    classe = dominant != proche
    uniforme = ((dominant[faces] == dominant[faces[:, :1]]).all(axis=1)
                & (proche[faces] == proche[faces[:, :1]]).all(axis=1))
    plus_loin = float(aire_f[face_atteinte & uniforme & classe[faces[:, 0]]].sum())
    a_decouper = np.flatnonzero(face_atteinte & ~uniforme)
    beta = _barycentres(SUBDIVISION_FACE)
    for debut in range(0, len(a_decouper), 2048):
        lot = a_decouper[debut:debut + 2048]
        plus_loin += float((aire_f[lot] * _fraction_dominee_par_un_autre(
            ctx, faces[lot], proche, partition["distance"], beta)).sum())
    aire_atteinte = float(aire_f[face_atteinte].sum()) or 1.0
    return {
        "os_dominants": int(len(np.unique(dominant[pondere]))),
        "os_en_plusieurs_morceaux": int(sum(1 for x in par_os if x["morceaux"] > 1)),
        "part_aire_hors_morceau_principal": {"meme_piece": _r(secondaire_meme / aire_totale),
                                             "autre_piece": _r(secondaire_autre / aire_totale)},
        "geodesique": {
            "part_aire_dominee_par_un_os_plus_loin_qu_un_autre": _r(plus_loin / aire_atteinte),
            "part_aire_dominee_par_un_os_non_contigu_au_plus_proche": _r(float(aire_v[hors_region].sum())
                                                                         / aire_totale),
            "part_aire_hors_d_atteinte": _r(float(aire_f[~face_atteinte].sum())
                                            / (float(aire_f.sum()) or 1.0))},
        "par_os": par_os[:24],
    }


def _continuite(ctx: dict[str, Any]) -> dict[str, Any]:
    from scipy.sparse import csr_matrix

    nw, nj = len(ctx["repos"]), len(ctx["noms"])
    j, w = ctx["j_s"], ctx["w_s"]
    matrice = csr_matrix((w.reshape(-1), (np.repeat(np.arange(nw), j.shape[1]), j.reshape(-1))),
                         shape=(nw, nj + 1))
    # Géométrie de liaison, celle sur laquelle les poids ont été peints : un fichier enregistré posé étire
    # certaines arêtes (l'aisselle d'un bras baissé) et leur donnerait un poids qui n'est pas celui des poids.
    aretes, longueur, aire_e = ctx["aretes"], ctx["longueur_liaison"], ctx["aire_arete_liaison"]
    saut = 0.5 * np.asarray(abs(matrice[aretes[:, 0]] - matrice[aretes[:, 1]]).sum(axis=1)).reshape(-1)
    valide = longueur > 0
    gradient = np.where(valide, saut * ctx["diagonale_liaison"] / np.where(valide, longueur, 1.0), 0.0)
    # Le saut est pondéré par la variation qu'il porte (∫|∇w| discrétisé : saut × aire / longueur), le gradient
    # par l'aire : une marche garde sa masse quelle que soit la finesse du maillage, une pente douce aussi.
    variation = np.where(valide, saut * aire_e / np.where(valide, longueur, 1.0), 0.0)
    s50, s99 = _centiles(saut, variation, (50.0, 99.0))
    g50, g99 = _centiles(gradient, aire_e, (50.0, 99.0))
    # Sommets confondus d'une couture : ils devraient porter les mêmes poids, sinon la couture s'ouvre.
    o = ctx["doublons"]
    ecart_couture = 0.0
    if len(o):
        brut = csr_matrix((ctx["w"][o].reshape(-1), (np.repeat(np.arange(len(o)), ctx["j"].shape[1]),
                                                     ctx["j"][o].reshape(-1))), shape=(len(o), nj + 1))
        ecart_couture = float(0.5 * abs(brut - matrice[ctx["inverse"][o]]).sum(axis=1).max())
    return {"saut": {"p50": _r(s50), "p99": _r(s99), "max": _r(float(saut.max()) if len(saut) else 0.0)},
            "gradient_relatif": {"p50": _r(g50, 4), "p99": _r(g99, 4),
                                 "max": _r(float(gradient.max()) if len(gradient) else 0.0, 4)},
            "saut_entre_sommets_confondus_max": _r(ecart_couture)}


def _rigidite(ctx: dict[str, Any]) -> dict[str, Any]:
    nw = len(ctx["repos"])
    aire_v, pondere, dominant = ctx["aire_sommet"], ctx["pondere"], ctx["dominant"]
    rigide = pondere & (ctx["poids_max"] >= RIGIDE)
    aretes = ctx["aretes"]
    lien = rigide[aretes[:, 0]] & rigide[aretes[:, 1]] & (dominant[aretes[:, 0]] == dominant[aretes[:, 1]])
    morceau = _composantes(nw, aretes[lien])
    os_rigides = []
    for b in np.unique(dominant[rigide]):
        s = np.flatnonzero(rigide & (dominant == b))
        os_rigides.append({"os": ctx["noms"][b], "part_aire": _r(float(aire_v[s].sum()) / float(aire_v.sum())),
                           "morceaux": int(len(np.unique(morceau[s])))})
    os_rigides.sort(key=lambda x: (-x["part_aire"], x["os"]))
    return {"part_aire_liee_a_un_seul_os": _r(float(aire_v[rigide].sum()) / (float(aire_v.sum()) or 1.0)),
            "pieces_rigides": int(len(np.unique(morceau[rigide]))) if rigide.any() else 0,
            "os_dont_la_partie_rigide_est_en_plusieurs_morceaux": int(sum(1 for x in os_rigides
                                                                          if x["morceaux"] > 1)),
            "par_os": os_rigides[:24]}


def _epreuve(ctx: dict[str, Any], limites: list[str]) -> dict[str, Any]:
    from scipy.sparse.csgraph import dijkstra

    nw, nj = len(ctx["repos"]), len(ctx["noms"])
    repos, aretes, faces = ctx["repos"], ctx["aretes"], ctx["faces"]
    aire_v, diag, composante = ctx["aire_sommet"], ctx["diagonale"], ctx["composante"]
    j_s, w_s, lie_s = ctx["j_s"], ctx["w_s"], ctx["lie_s"]
    l0 = np.linalg.norm(repos[aretes[:, 0]] - repos[aretes[:, 1]], axis=1)
    n0 = np.cross(repos[faces[:, 1]] - repos[faces[:, 0]], repos[faces[:, 2]] - repos[faces[:, 0]])
    a0 = 0.5 * np.linalg.norm(n0, axis=1)
    aire_totale = float(aire_v.sum()) or 1.0
    orientation = np.sign(_volumes(repos, faces, repos.mean(axis=0)).sum()) or 1.0
    # Les sommets dédoublés d'une couture sont posés à part : c'est là qu'une fissure s'ouvrirait.
    o = ctx["doublons"]
    rep_o = ctx["inverse"][o]
    j_o, w_o, lie_o = ctx["j"][o], ctx["w"][o], ctx["lie"][o]
    taille_comp = np.bincount(composante, minlength=composante.max() + 1)
    face_aretes, aire_arete = ctx["face_aretes"], ctx["aire_arete"]
    peau_s = ctx["peau_s"]
    contact = max(CONTACT_RELATIF * diag, 2.0 * ctx["pas"])

    pilotage = np.zeros(nj + 1)
    np.add.at(pilotage, j_s.reshape(-1), (w_s * aire_v[:, None]).reshape(-1))
    pilotage = pilotage[:nj] / aire_totale
    eprouvees = [int(i) for i in np.flatnonzero(pilotage >= PART_PILOTEE)]
    sous_echantillonnage = False
    deforme_quelque_part = False
    resultats = []
    for jt in eprouvees:
        masque = ctx["sous_arbres"][jt][j_s]
        ws = (w_s * masque).sum(axis=1)
        c = ctx["centres"][jt]
        qrel = np.einsum("nk,nkd->nd", w_s * masque, lie_s) - ws[:, None] * c
        # Des poids en simple précision somment à 1 ± 1e-7 : comparer à 1e-9 ferait d'une rotation rigide de tout le
        # corps une déformation, éprouvée arête par arête pour un étirement d'arrondi.
        bouge = ws > PRECISION_POIDS
        immobile_ou_rigide = (ws <= PRECISION_POIDS) | (np.abs(ws - 1.0) <= PRECISION_POIDS)
        deforme_s = ~immobile_ou_rigide
        wa, wb = ws[aretes[:, 0]], ws[aretes[:, 1]]
        arete_mobile = bouge[aretes[:, 0]] | bouge[aretes[:, 1]]
        arete_deforme = deforme_s[aretes[:, 0]] | deforme_s[aretes[:, 1]] | (np.abs(wa - wb) > PRECISION_POIDS)
        arete_deforme &= l0 > 0
        wf = ws[faces]
        face_mobile = (wf > PRECISION_POIDS).any(axis=1)
        face_deforme = deforme_s[faces].any(axis=1) | ((wf.max(axis=1) - wf.min(axis=1)) > PRECISION_POIDS)
        idx_a = np.flatnonzero(arete_deforme)
        pas = 1
        if len(idx_a) > ARETES_PAR_EPREUVE:
            pas = int(np.ceil(len(idx_a) / ARETES_PAR_EPREUVE))
            idx_a = idx_a[::pas]
            sous_echantillonnage = True
        deforme_quelque_part |= bool(len(idx_a)) or bool(face_deforme.any())
        # Une arête emportée sans se déformer (rigide avec l'os) compte pour un étirement nul, avec son aire.
        masse_nulle = float(aire_arete[arete_mobile & ~arete_deforme].sum())
        idx_f = np.flatnonzero(face_deforme)
        # Chaque face déformée donne le tiers de son aire posée à chacune de ses arêtes éprouvées.
        rang_a = np.full(len(aretes), -1, dtype=np.int64)
        rang_a[idx_a] = np.arange(len(idx_a))
        aretes_des_faces = rang_a[face_aretes[idx_f]].reshape(-1)
        utile = aretes_des_faces >= 0
        aretes_des_faces = aretes_des_faces[utile]
        aire_region = float(a0[face_mobile].sum()) or 1.0
        # La pose est linéaire en (R − I) : x' = x + (R − I)·q. Les différences d'arêtes et les coins des faces,
        # relatifs au centre, sont donc préparés une fois par articulation et non à chaque épreuve.
        # Simple précision pendant les épreuves : l'erreur relative (1e-7) est sans effet sur un étirement ou un
        # retournement, et la bande passante mémoire, qui fait le coût, est divisée par deux. Les sommes restent
        # en double précision.
        ea, eb = aretes[idx_a, 0], aretes[idx_a, 1]
        arete_repos = (repos[ea] - repos[eb]).astype(np.float32)
        arete_q = (qrel[ea] - qrel[eb]).astype(np.float32)
        l0a = l0[idx_a].astype(np.float32)
        tri = faces[idx_f]
        coin_repos, coin_q = (repos[tri] - c).astype(np.float32), qrel[tri].astype(np.float32)
        n0f, a0f = n0[idx_f].astype(np.float32), a0[idx_f]
        v_repos = _volumes(repos, tri, c)
        v_local = float(np.abs(v_repos).sum())

        # Déplacement parasite : morceaux de la région emportée séparés de son morceau principal.
        mobile = ws >= POIDS_MOBILE
        lien = mobile[aretes[:, 0]] & mobile[aretes[:, 1]]
        morceau = _composantes(nw, aretes[lien])
        sm = np.flatnonzero(mobile)
        parasite = {"part_aire_meme_piece": 0.0, "part_aire_piece_separee_en_partie": 0.0,
                    "part_aire_piece_separee_entiere": 0.0, "part_aire_piece_separee_entiere_a_distance": 0.0,
                    "distance_geodesique_max": None, "distance_geodesique_mediane": None}
        sommets_parasites = np.zeros(0, dtype=np.int64)
        if len(sm):
            etiquettes, rangs = np.unique(morceau[sm], return_inverse=True)
            score = np.bincount(rangs, weights=aire_v[sm] * ws[sm])
            principal = int(np.argmax(score))
            comp_morceau = np.zeros(len(etiquettes), dtype=np.int64)
            comp_morceau[rangs] = composante[sm]
            mobiles_par_comp = np.bincount(composante[sm], minlength=len(taille_comp))
            entiere = mobiles_par_comp[comp_morceau] == taille_comp[comp_morceau]
            meme = comp_morceau == comp_morceau[principal]
            autres = np.arange(len(etiquettes)) != principal
            aire_morceau = np.bincount(rangs, weights=aire_v[sm])
            # Une pièce séparée emportée entière est un œil, un casque ou un objet tenu si elle touche ce qui la
            # porte, ou si la hiérarchie du fichier la range sous l'articulation. Skinnée et flottant à distance de
            # la région principale pendant que celle-ci se plie, c'est un voisin capté par distance euclidienne.
            # Quand l'articulation emporte sa pièce principale entière (une racine), rien ne se plie : rien n'est
            # capté.
            a_distance = np.zeros(len(etiquettes), dtype=bool)
            skinne = np.bincount(rangs, weights=peau_s[sm].astype(float)) > 0
            candidats = autres & ~meme & entiere & skinne
            if candidats.any() and not entiere[principal]:
                from scipy.spatial import cKDTree

                arbre = cKDTree(repos[sm[rangs == principal]])
                interroges = candidats[rangs]
                ecart, _ = arbre.query(repos[sm[interroges]])
                plus_court = np.full(len(etiquettes), np.inf)
                np.minimum.at(plus_court, rangs[interroges], ecart)
                a_distance = candidats & (plus_court > contact)
            parasite["part_aire_meme_piece"] = float(aire_morceau[autres & meme].sum()) / aire_totale
            parasite["part_aire_piece_separee_en_partie"] = float(
                aire_morceau[autres & ~meme & ~entiere].sum()) / aire_totale
            parasite["part_aire_piece_separee_entiere"] = float(
                aire_morceau[autres & ~meme & entiere & ~a_distance].sum()) / aire_totale
            parasite["part_aire_piece_separee_entiere_a_distance"] = float(aire_morceau[a_distance].sum()) / aire_totale
            capte = autres[rangs] & (meme[rangs] | ~entiere[rangs] | a_distance[rangs])
            sommets_parasites = sm[capte]
            detour = sm[autres[rangs] & meme[rangs]]
            if len(detour):
                graphe = _graphe_longueurs(nw, aretes, ctx["longueur"], 1e-12 * diag)
                distance = dijkstra(graphe, directed=False, indices=sm[rangs == principal], min_only=True)
                g = distance[detour] / diag
                parasite["distance_geodesique_max"] = float(g.max())
                parasite["distance_geodesique_mediane"] = _centiles(g, aire_v[detour], (50.0,))[0]

        mesures = []
        if len(o):
            q_o = np.einsum("nk,nkd->nd", w_o * ctx["sous_arbres"][jt][j_o], lie_o) - \
                (w_o * ctx["sous_arbres"][jt][j_o]).sum(axis=1)[:, None] * c
            # Seule l'ouverture causée par la pose compte : deux sommets soudés sont confondus à la tolérance de
            # soudure près, et cet écart de repos n'est pas une fissure.
            couture_q = q_o - qrel[rep_o]
        q_parasite = qrel[sommets_parasites]
        axes = _orthonorme(ctx["reperes"][jt][:3, :3])
        for k in range(3):
            for angle in ANGLES_DEG:
                for signe in (1.0, -1.0):
                    r = _rotation(axes[:, k], np.radians(signe * angle)) - np.eye(3)
                    r32 = r.astype(np.float32)
                    a1f = np.zeros(0)
                    if len(idx_f):
                        coin = coin_repos + coin_q @ r32.T
                        n1 = np.cross(coin[:, 1] - coin[:, 0], coin[:, 2] - coin[:, 0])
                        a1f = 0.5 * np.sqrt(np.einsum("ij,ij->i", n1, n1, dtype=np.float64))
                        retourne = np.einsum("ij,ij->i", n0f, n1) < 0
                        effondre = a1f < EFFONDRE * a0f
                        part_retournes = float(a0f[retourne].sum()) / aire_region
                        part_effondres = float(a0f[effondre & ~retourne].sum()) / aire_region
                        v1 = np.einsum("ij,ij->i", coin[:, 0], np.cross(coin[:, 1], coin[:, 2])) / 6.0
                        dv = float(v1.sum(dtype=np.float64) - v_repos.sum())
                        variation = orientation * dv / v_local if v_local > 0 else None
                    else:
                        part_retournes = part_effondres = 0.0
                        variation = 0.0
                    if len(idx_a):
                        d = arete_repos + arete_q @ r32.T
                        etirement = np.abs(np.sqrt(np.einsum("ij,ij->i", d, d)) / l0a - 1.0)
                        # Masse d'une arête : l'aire posée qu'elle couvre (un tiers de chaque face voisine) ; une
                        # arête prise une sur `pas` représente les `pas` arêtes de son intervalle.
                        masse_a = pas * np.bincount(aretes_des_faces, weights=np.repeat(a1f / 3.0, 3)[utile],
                                                    minlength=len(idx_a))
                        e99 = _queue_ponderee(etirement, masse_a, 0.01, masse_nulle)
                        emax = float(etirement.max())
                    else:
                        e99 = emax = 0.0
                    fissure = 0.0
                    if len(o):
                        ecart = couture_q @ r.T
                        fissure = float(np.sqrt(np.einsum("ij,ij->i", ecart, ecart).max())) / diag
                    deplacement_parasite = 0.0
                    if len(q_parasite):
                        deplace = q_parasite @ r.T
                        deplacement_parasite = float(np.sqrt(np.einsum("ij,ij->i", deplace, deplace).max())) / diag
                    mesures.append({"axe": k, "angle_deg": signe * angle, "etirement_p99": e99,
                                    "etirement_max": emax, "retournes": part_retournes,
                                    "effondres": part_effondres, "fissure": fissure, "volume": variation,
                                    "parasite": deplacement_parasite})
        pire = max(mesures, key=lambda m: m["etirement_p99"])
        volumes = [m["volume"] for m in mesures if m["volume"] is not None]
        resultats.append({
            "articulation": ctx["noms"][jt],
            "part_pilotee": _r(pilotage[jt]),
            "part_aire_emportee": _r(float(aire_v[mobile].sum()) / aire_totale),
            "etirement": {"p99": _r(max(m["etirement_p99"] for m in mesures)),
                          "max": _r(max(m["etirement_max"] for m in mesures)),
                          "pire_epreuve": ({"axe_local": pire["axe"], "angle_deg": pire["angle_deg"]}
                                           if pire["etirement_p99"] > 0 else None)},
            "part_triangles_retournes": _r(max(m["retournes"] for m in mesures)),
            "part_triangles_effondres": _r(max(m["effondres"] for m in mesures)),
            "fissure_relative": _r(max(m["fissure"] for m in mesures)),
            "variation_volume": {"min": _r(min(volumes)) if volumes else None,
                                 "max": _r(max(volumes)) if volumes else None},
            "deplacement_parasite": {
                "part_aire_meme_piece": _r(parasite["part_aire_meme_piece"]),
                "part_aire_piece_separee_en_partie": _r(parasite["part_aire_piece_separee_en_partie"]),
                "part_aire_piece_separee_entiere": _r(parasite["part_aire_piece_separee_entiere"]),
                "part_aire_piece_separee_entiere_a_distance": _r(parasite["part_aire_piece_separee_entiere_a_distance"]),
                "part_aire": _r(parasite["part_aire_meme_piece"] + parasite["part_aire_piece_separee_en_partie"]
                                + parasite["part_aire_piece_separee_entiere_a_distance"]),
                "deplacement_max_relatif": _r(max(m["parasite"] for m in mesures)),
                "distance_geodesique_max_relative": _r(parasite["distance_geodesique_max"]),
                "distance_geodesique_mediane_relative": _r(parasite["distance_geodesique_mediane"])},
        })
    if sous_echantillonnage:
        limites.append("étirement mesuré sur une arête sur k (pas fixe) quand une épreuve déforme plus de %d arêtes"
                       % ARETES_PAR_EPREUVE)
    if eprouvees and not deforme_quelque_part:
        limites.append("aucune épreuve ne déforme la surface : chaque articulation éprouvée l'emporte rigidement ou "
                       "pas du tout ; étirement, retournements et fissures sont nuls par construction, pas mesurés "
                       "sur une transition de poids")
    if not eprouvees:
        limites.append("aucune articulation ne pilote %g ‰ de l'aire : aucune épreuve de pose" % (PART_PILOTEE * 1000))

    def pire(cle: str, sous: str | None = None, minimum: bool = False) -> dict[str, Any]:
        valeurs = [(r[cle][sous] if sous else r[cle], r["articulation"]) for r in resultats]
        valeurs = [v for v in valeurs if v[0] is not None]
        if not valeurs:
            return {"valeur": None, "articulation": None}
        v = min(valeurs) if minimum else max(valeurs)
        # Une égalité à zéro ne désigne aucune articulation.
        return {"valeur": v[0], "articulation": v[1] if v[0] != 0 else None}

    agregat = {
        "etirement_p99": pire("etirement", "p99"), "etirement_max": pire("etirement", "max"),
        "etirement_p99_median": _r(float(np.median([r["etirement"]["p99"] for r in resultats]))) if resultats else None,
        "part_triangles_retournes": pire("part_triangles_retournes"),
        "part_triangles_effondres": pire("part_triangles_effondres"),
        "fissure_relative": pire("fissure_relative"),
        "variation_volume_min": pire("variation_volume", "min", minimum=True),
        "variation_volume_max": pire("variation_volume", "max"),
        "part_aire_parasite": pire("deplacement_parasite", "part_aire"),
        "part_aire_parasite_meme_piece": pire("deplacement_parasite", "part_aire_meme_piece"),
        "deplacement_parasite_max": pire("deplacement_parasite", "deplacement_max_relatif"),
        "part_aire_piece_separee_entiere": pire("deplacement_parasite", "part_aire_piece_separee_entiere"),
        "part_aire_piece_separee_entiere_a_distance": pire("deplacement_parasite",
                                                           "part_aire_piece_separee_entiere_a_distance"),
    }
    return {"angles_deg": list(ANGLES_DEG), "axes": "trois axes orthogonaux du repère local de l'articulation",
            "epreuves_par_articulation": 3 * 2 * len(ANGLES_DEG),
            "articulations_eprouvees": len(eprouvees), "articulations_non_eprouvees": nj - len(eprouvees),
            "agregat": agregat, "par_articulation": resultats}


def mesurer(source: str | Path) -> dict[str, Any]:
    """Mesure le rig d'un GLB skinné en le posant. Rend un dictionnaire sérialisable."""
    import struct

    chemin = Path(source)
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(chemin), "limites": []}
    if not chemin.is_file():
        rapport.update({"mesurable": False, "motif": "fichier introuvable"})
        return rapport
    if chemin.suffix.lower() != ".glb":
        rapport.update({"mesurable": False, "motif": "seul le GLB porte un rig lisible ici (%s)" % chemin.suffix})
        return rapport
    try:
        lu = _lire(chemin)
    except (ValueError, KeyError, IndexError, TypeError, struct.error, OSError, np.linalg.LinAlgError) as erreur:
        rapport.update({"mesurable": False, "motif": "%s: %s" % (type(erreur).__name__, erreur)})
        return rapport
    rapport["limites"] += lu["limites"]
    try:
        return _mesurer_rig(lu, rapport)
    except np.linalg.LinAlgError as erreur:
        # Un calcul matriciel qui ne converge pas sur des valeurs finies : le motif est rendu, aucune mesure partielle.
        return {"schema": SCHEMA, "fichier": str(chemin), "limites": rapport["limites"], "mesurable": False,
                "motif": "LinAlgError: %s" % erreur}


def _pose_des_noeuds(liaison: np.ndarray, repos: np.ndarray, faces: np.ndarray, aretes: np.ndarray,
                     aire_liaison: np.ndarray, face_aretes: np.ndarray) -> dict[str, Any]:
    """Ce que la pose enregistrée dans les nœuds fait déjà subir au maillage de liaison, avant toute épreuve.

    Un fichier peut être lié dans une pose (bras baissés) et ranger ses nœuds dans une autre (bras en croix) :
    un viewer affiche alors le maillage déjà déformé. Le placement d'ensemble (une similitude : translation,
    rotation, échelle uniforme, comme un export en centimètres sous une armature à 0,01) ne déforme rien ; il
    est retiré par recalage de Procuste avant de mesurer, pour que seule la déformation reste.
    """
    masse = aire_liaison / (float(aire_liaison.sum()) or 1.0)
    ca, cb = (masse[:, None] * liaison).sum(axis=0), (masse[:, None] * repos).sum(axis=0)
    a, b = liaison - ca, repos - cb
    # Rotation propre seulement : admettre un miroir au recalage choisirait, pour une forme presque plane, le
    # reflet aussi bien que l'original, et retournerait toutes ses normales sans raison.
    u, s, vt = np.linalg.svd((masse[:, None] * a).T @ b)
    correction = np.diag([1.0, 1.0, float(np.sign(np.linalg.det(u @ vt))) or 1.0])
    rotation = (u @ correction @ vt).T
    inertie = float((masse * np.einsum("ij,ij->i", a, a)).sum())
    echelle = float((s * np.diag(correction)).sum()) / inertie if inertie > 0 else 1.0
    place = echelle * a @ rotation.T
    diag = float(np.linalg.norm(np.ptp(repos, axis=0))) or 1.0
    ecart = np.linalg.norm(b - place, axis=1) / diag
    l0 = np.linalg.norm(liaison[aretes[:, 0]] - liaison[aretes[:, 1]], axis=1) * echelle
    l1 = np.linalg.norm(repos[aretes[:, 0]] - repos[aretes[:, 1]], axis=1)
    valide = l0 > 0
    etirement = np.abs(l1[valide] / l0[valide] - 1.0)
    n0 = np.cross(liaison[faces[:, 1]] - liaison[faces[:, 0]], liaison[faces[:, 2]] - liaison[faces[:, 0]])
    n1 = np.cross(repos[faces[:, 1]] - repos[faces[:, 0]], repos[faces[:, 2]] - repos[faces[:, 0]])
    a0 = 0.5 * np.linalg.norm(n0, axis=1)
    retourne = np.einsum("ij,ij->i", n0, n1) < 0
    d50, d99 = _centiles(ecart, masse, (50.0, 99.0))
    # Comme pour les épreuves : chaque arête pèse l'aire affichée qu'elle couvre (un tiers de ses faces voisines).
    aire_affichee = 0.5 * np.linalg.norm(n1, axis=1)
    masse_arete = np.bincount(face_aretes.reshape(-1), weights=np.repeat(aire_affichee / 3.0, 3),
                              minlength=len(aretes))
    e50, e99 = _centiles(etirement, masse_arete[valide], (50.0, 99.0))
    return {"echelle_globale": _r(echelle),
            "deplacement_residuel_relatif": {"p50": _r(d50), "p99": _r(d99), "max": _r(float(ecart.max()))},
            "etirement_des_aretes": {"p50": _r(e50), "p99": _r(e99),
                                     "max": _r(float(etirement.max()) if len(etirement) else 0.0)},
            "part_triangles_retournes": _r(float(a0[retourne].sum()) / (float(a0.sum()) or 1.0))}


def _mesurer_rig(lu: dict[str, Any], rapport: dict[str, Any]) -> dict[str, Any]:
    nj = len(lu["noms"])
    statique, faces_brutes = lu["statique"], lu["faces"]
    j, w, lie = lu["articulation"], lu["poids"], lu["lie_liaison"]
    if len(faces_brutes) == 0:
        rapport.update({"mesurable": False, "motif": "aucun triangle skinné"})
        return rapport
    # Les épreuves partent de la pose de liaison, la géométrie sur laquelle les poids ont été peints ; la pose
    # rangée dans les nœuds, celle qu'un viewer affiche sans animation, est mesurée à part (pose_des_noeuds).
    repos_fichier = np.einsum("nk,nkd->nd", w, lie)
    affiche_fichier = np.einsum("nk,nkd->nd", w, lu["lie"])
    diag_statique = float(np.linalg.norm(np.ptp(statique, axis=0)))
    premier, inverse = _souder(statique, diag_statique * SOUDURE_RELATIVE)
    faces = inverse[faces_brutes]
    garde = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])
    faces = faces[garde]
    if len(faces) == 0:
        rapport.update({"mesurable": False, "motif": "toutes les faces sont dégénérées après soudure"})
        return rapport
    # Un sommet sans aucun poids est placé par un viewer à l'origine du squelette : ses triangles ne disent rien des
    # poids, et leurs arêtes tendues vers l'origine passeraient pour un étirement ou un saut de poids.
    peau = lu["peau"]
    somme_fichier = w[peau].sum(axis=1)
    sans_poids = float((somme_fichier <= 0).mean()) if len(somme_fichier) else 0.0
    if sans_poids > 0:
        rapport["limites"].append("%.4g %% des sommets skinnés ne portent aucun poids : un viewer les place à "
                                  "l'origine ; leurs triangles sont exclus de toutes les mesures de pose"
                                  % (100.0 * sans_poids))
    pondere_soude = w[premier].sum(axis=1) > 0
    faces = faces[pondere_soude[faces].all(axis=1)]
    if len(faces) == 0:
        rapport.update({"mesurable": False, "motif": "aucun triangle dont les trois sommets portent un poids : "
                                                     "le squelette ne déforme rien"})
        return rapport
    utilises = np.unique(faces)
    compact = np.full(len(premier), -1, dtype=np.int64)
    compact[utilises] = np.arange(len(utilises))
    faces, premier, inverse = compact[faces], premier[utilises], compact[inverse]
    repos = repos_fichier[premier]
    diag = float(np.linalg.norm(np.ptp(repos, axis=0)))
    if diag <= 0:
        rapport.update({"mesurable": False, "motif": "le maillage en pose de liaison est réduit à un point : "
                                                     "matrices de liaison ou poids nuls"})
        return rapport
    nw = len(premier)
    # Longueurs et aires sur le maillage skinné en pose de liaison, et non sur les positions brutes : le
    # skinning ignore le repère du nœud du maillage, qui peut porter une autre échelle (un export en centimètres
    # sous une armature à 0,01).
    t = repos[faces]
    aire_f = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    aire_sommet = np.bincount(faces.reshape(-1), weights=np.repeat(aire_f / 3.0, 3), minlength=nw)
    aretes, compte, face_aretes = _aretes_et_incidence(faces, nw)
    longueur = np.linalg.norm(repos[aretes[:, 0]] - repos[aretes[:, 1]], axis=1)
    aire_arete = np.bincount(face_aretes.reshape(-1), weights=np.repeat(aire_f / 3.0, 3), minlength=len(aretes))
    statique_s = statique[premier]
    t_l = statique_s[faces]
    aire_f_liaison = 0.5 * np.linalg.norm(np.cross(t_l[:, 1] - t_l[:, 0], t_l[:, 2] - t_l[:, 0]), axis=1)
    j_s, w_s = j[premier], w[premier]
    pondere = w_s.sum(axis=1) > 0
    total = _total_par_articulation(j_s, w_s, nj)
    poids_max = total.max(axis=1)
    reperes = lu["reperes_liaison"]
    centres = reperes[:, :3, 3]
    # Rang canonique des articulations (nom, profondeur) : il ne départage que des égalités exactes de poids et de
    # distance, et ne doit pas dépendre de la numérotation des nœuds.
    profondeur = np.zeros(nj, dtype=np.int64)
    for i in range(nj):
        a_ = i
        while a_ >= 0:
            profondeur[i] += 1
            a_ = lu["parent"][a_]
    ordre_canonique = sorted(range(nj), key=lambda i: (lu["noms"][i], int(profondeur[i]), i))
    rang = np.empty(nj + 1, dtype=np.int64)
    rang[ordre_canonique] = np.arange(nj)
    rang[nj] = nj
    centres_sentinelle = np.vstack([centres, np.zeros((1, 3))])
    dominant = _dominant(total, j_s, repos, centres_sentinelle, rang)
    representant = premier[inverse]
    doublons = np.flatnonzero((inverse >= 0) & (np.arange(len(statique)) != np.where(inverse >= 0, representant, -1)))
    peau_s = np.zeros(nw, dtype=bool)
    np.logical_or.at(peau_s, inverse[inverse >= 0], peau[inverse >= 0])

    affiche = affiche_fichier[premier]
    ctx = {"noms": lu["noms"], "parent": lu["parent"], "reperes": reperes, "centres": centres,
           "centres_sentinelle": centres_sentinelle, "rang": rang, "rang_sentinelle": rang,
           "sous_arbres": _sous_arbres(lu["parent"]), "repos": repos, "faces": faces, "aretes": aretes,
           "face_aretes": face_aretes, "aire_arete": aire_arete, "aire_face": aire_f,
           "longueur": longueur, "aire_sommet": aire_sommet, "diagonale": diag,
           "pas": float(np.median(longueur)) if len(longueur) else 0.0,
           "longueur_liaison": np.linalg.norm(statique_s[aretes[:, 0]] - statique_s[aretes[:, 1]], axis=1),
           "aire_arete_liaison": np.bincount(face_aretes.reshape(-1), weights=np.repeat(aire_f_liaison / 3.0, 3),
                                             minlength=len(aretes)),
           "diagonale_liaison": float(np.linalg.norm(np.ptp(statique_s, axis=0))),
           "composante": _composantes(nw, aretes), "j_s": j_s, "w_s": w_s, "lie_s": lie[premier],
           "total": total, "pondere": pondere, "dominant": dominant, "poids_max": poids_max, "peau_s": peau_s,
           "j": j, "w": w, "lie": lie, "inverse": inverse, "doublons": doublons}

    bords = int((compte == 1).sum())
    if bords:
        rapport["limites"].append("surface ouverte : %d arête(s) de bord sur %d ; la variation de volume autour "
                                  "d'une articulation est celle du cône vu depuis son centre, pas celle d'un volume "
                                  "fermé" % (bords, len(aretes)))
    influences = (w[peau] > 0).sum(axis=1)
    racines = [lu["noms"][i] for i in np.flatnonzero(lu["parent"] < 0)]
    pire_liaison = int(np.argmax(lu["ecart_liaison"]))
    rapport.update({"mesurable": True, "structure": {
        "peaux": lu["peaux"], "peaux_utilisees": lu["peaux_utilisees"], "articulations": nj,
        "racines": racines[:16], "nombre_de_racines": len(racines),
        "plus_longue_chaine": int(profondeur.max()), "primitives": lu["primitives"],
        "sommets_fichier": int(len(statique)), "sommets_soudes": int(nw), "faces": int(len(faces)),
        "aretes_de_bord": bords,
        "liaison": {"ecart_au_repere_du_maillage_relatif": _r_sig(lu["ecart_liaison_sommet"] / diag),
                    "articulation": lu["noms"][pire_liaison] if lu["ecart_liaison"].max() > 0 else None,
                    "ecart_de_cette_articulation_relatif": _r_sig(float(lu["ecart_liaison"].max()) / diag),
                    "dispersion_relative_entre_articulations": _r_sig(lu["dispersion_liaison"] / diag),
                    "fissure_au_repos_relative": _r(float(np.linalg.norm(
                        affiche_fichier[doublons] - affiche[inverse[doublons]], axis=1).max()) / diag
                        if len(doublons) else 0.0)},
        "part_sommets_ponderes": _r(float((somme_fichier > 0).mean())) if len(somme_fichier) else None,
        "ecart_somme_poids_max": _r_sig(float(np.abs(somme_fichier[somme_fichier > 0] - 1.0).max())
                                        if (somme_fichier > 0).any() else None),
        "influences": {"max": int(influences.max()) if len(influences) else 0,
                       "part_au_dela_de_%d" % INFLUENCES_STANDARD: _r(float((influences > INFLUENCES_STANDARD).mean())
                                                                       if len(influences) else 0.0)},
    }})
    rapport["pose_des_noeuds"] = _pose_des_noeuds(repos, affiche, faces, aretes, aire_sommet, face_aretes)
    rapport["epreuve_de_pose"] = _epreuve(ctx, rapport["limites"])
    rapport["captation_au_repos"] = _captation_repos(ctx)
    rapport["continuite"] = _continuite(ctx)
    rapport["rigidite"] = _rigidite(ctx)
    # Un sujet peut être lié dans une posture dissymétrique (celle de sa référence) et rangé en pose T, ou
    # l'inverse : le miroir d'un squelette se lit dans la pose qui l'apparie le mieux, et cette pose est dite.
    poses = {"liaison": (ctx["centres"], repos), "noeuds": (lu["reperes"][:, :3, 3], affiche)}
    essais = {nom: _symetrie(ctx, *valeurs) for nom, valeurs in poses.items()}
    choisie = max(essais, key=lambda nom: (essais[nom].get("paires", 0), nom == "liaison"))
    rapport["symetrie"] = {"pose_mesuree": choisie, **essais[choisie],
                           "paires_par_pose": {nom: e.get("paires", 0) for nom, e in essais.items()}}
    description = decrire_squelette(lu["noms"], lu["cibles"], lu["nombre_cibles"])
    rapport["limites"] += description.pop("limites")
    rapport["squelette"] = description
    rapport["definitions"] = {
        "deformation": "mélange linéaire des matrices glTF : x = Σ w_i · G_i · IBM_i · v",
        "epreuve": "rotation de ±%s° autour du centre de l'articulation, axes de son repère local orthonormé ; "
                   "articulations pilotant au moins %.1f ‰ de l'aire" % ("/±".join("%g" % a for a in ANGLES_DEG),
                                                                       PART_PILOTEE * 1000),
        "etirement": "|L'/L − 1| par arête emportée ; centile pondéré par l'aire posée que couvre l'arête (un tiers "
                     "de chaque face voisine après la pose), une arête emportée rigidement comptant pour zéro avec "
                     "son aire ; maximum sur les arêtes",
        "retournes_effondres": "part de l'aire des triangles emportés dont la normale s'inverse, ou dont l'aire "
                               "tombe sous %g fois l'aire au repos" % EFFONDRE,
        "fissure": "ouverture maximale causée par la pose entre sommets confondus au repos (écart après pose moins "
                   "écart au repos, en vecteur), rapportée à la diagonale",
        "soudure": "sommets réunis par grappes de paires à moins de %g de la diagonale (distance réelle) ; seuls les "
                   "triangles dont les trois sommets portent un poids sont posés" % SOUDURE_RELATIVE,
        "variation_volume": "variation du volume vu depuis le centre de l'articulation, rapportée au volume des "
                            "faces qui se déforment (négatif : le volume s'effondre)",
        "deplacement_parasite": "région emportée = sommets portant au moins %g du poids du sous-arbre ; parasite = "
                                "morceau de cette région séparé du morceau principal par de la surface immobile sur "
                                "la même pièce, pièce séparée emportée en partie, ou pièce séparée skinnée emportée "
                                "entière à plus de max(%g × diagonale, 2 × longueur médiane d'arête) de tout sommet "
                                "du morceau principal pendant que la pièce principale se plie ; une pièce entière qui "
                                "touche, ou rangée sous l'articulation par la hiérarchie, ou emportée avec une pièce "
                                "principale elle aussi entière, est rapportée à part" % (POIDS_MOBILE, CONTACT_RELATIF),
        "dominant": "articulation de plus fort poids total dans le sommet (une articulation citée deux fois y somme "
                    "ses poids) ; des poids à moins de %.5f l'un de l'autre sont indiscernables, et l'égalité va à "
                    "l'articulation la plus proche du sommet, puis au rang (nom, profondeur)" % INDISCERNABLE,
        "captation_geodesique": "partition de la surface par Dijkstra depuis des points à %s de chaque segment d'os "
                                "(tête d'un os terminal), chaque sommet d'un collier partant de sa distance au plan de "
                                "coupe de l'os ; « non contigu » : aire dominée par un os dans un morceau qui ne "
                                "rejoint pas la région de cet os ; « plus loin qu'un autre » : aire où l'os dominant "
                                "n'est pas le plus proche, lue en %d² sous-triangles dans les triangles traversés par "
                                "une frontière" % ("/".join("%g" % f for f in FRACTIONS_DU_SEGMENT), SUBDIVISION_FACE),
        "saut": "distance de variation totale entre les poids de deux sommets voisins, ½·Σ|w_a − w_b| ; centiles du "
                "saut pondérés par la variation portée (saut × aire de l'arête / L), centiles du gradient "
                "(saut × diagonale / L) pondérés par l'aire de l'arête, sur la géométrie de liaison",
        "rigide": "poids maximal d'un sommet ≥ %.4f" % RIGIDE,
        "symetrie": "articulations appariées par miroir à moins de %g de la taille du squelette, jamais un ancêtre "
                    "avec son descendant" % APPARIEMENT_RELATIF,
        "longueurs": "rapportées à la diagonale du maillage skinné en pose de liaison",
        "pose_de_liaison": "repère de chaque articulation B = M·IBM⁻¹ (M : repère monde du nœud du maillage), "
                           "point de départ des épreuves, de la captation, de la symétrie et de la continuité",
        "pose_des_noeuds": "maillage de liaison recalé sur le maillage affiché par la similitude propre la plus "
                           "proche (Procuste pondéré par l'aire) ; déplacement résiduel rapporté à la diagonale, "
                           "étirement |L'/(s·L) − 1| pondéré par l'aire affichée de l'arête, triangles dont la "
                           "normale s'inverse",
        "hors_mesure": "rotations isolées (pas de combinaison de plusieurs articulations) ; déformation en mélange "
                       "linéaire seulement (un moteur en quaternions duaux pince moins) ; cibles de morphing "
                       "comptées, non posées ; contraintes et pilotes d'un logiciel d'animation absents du glTF",
        "liaison": "où les G·IBM d'un sommet le placent (moyenne de ses influences), comparé au repère du nœud qui "
                   "porte le maillage, lu sur les sommets pondérés ; l'articulation désignée est celle dont "
                   "l'influence (poids × écart) est la plus forte ; la dispersion est l'écart maximal d'une "
                   "influence à la moyenne de son sommet. Non nul "
                   "quand le fichier est enregistré dans une autre pose que sa pose de liaison, quand ce nœud porte "
                   "une transformation que le skinning ignore, ou quand des matrices sont fausses ; une dispersion "
                   "nulle entre articulations dit que toutes s'accordent et que seul le placement diffère",
    }
    return rapport


def main(arguments: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    if not arguments:
        print("usage: python -m juge_3d.rig FICHIER [FICHIER...]", file=sys.stderr)
        return 2
    for chemin in arguments:
        print(json.dumps(mesurer(chemin), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
