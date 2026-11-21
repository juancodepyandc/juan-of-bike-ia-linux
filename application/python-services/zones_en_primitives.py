"""Une primitive et un matériau par zone de matière : découpe d'une primitive glTF selon des masques de zone.

Pourquoi. En glTF 2.0 la transmission se masque par une texture, mais l'indice (`KHR_materials_ior`), l'épaisseur
et la couleur d'atténuation (`KHR_materials_volume`), les facteurs de métal et de rugosité, le vernis sont des
scalaires PAR MATÉRIAU : aucune texture ne les restreint à une partie de la surface. Deux zones dont ces
propriétés diffèrent ne peuvent donc pas partager un matériau, quel que soit leur masque. Le 21/11/2026 (« un
verre à pied rempli de limonade… »), deux zones ont été écrites sur le même matériau : transmission, volume,
indice et vernis sur 100 % de la surface, citron et glaçons compris, rien d'opaque visible à travers la paroi.
La loi : on découpe la géométrie, une primitive par zone, chacune avec son matériau.

Ce module ne connaît ni sujet, ni nom de zone, ni couleur. Il lit des masques (images dans l'espace de la
texture) et la géométrie, et rend une étiquette par triangle.

Loi d'attribution d'un triangle :

1. **Couverture.** Pour chaque zone, part de l'aire du triangle que son masque couvre. Elle est estimée en neuf
   points, les centroïdes des neuf sous-triangles d'une subdivision régulière d'ordre 3 : neuf points à aire
   égale, tous intérieurs (un sommet tombe sur le bord de l'îlot UV, là où le masque est souvent dilaté ou
   rogné). Lecture bilinéaire, en répétition (l'échantillonneur glTF par défaut). Convention glTF : l'origine
   des UV est le coin HAUT-GAUCHE de l'image, v croît vers le bas ; la ligne lue est v·H, sans retournement
   (le retournement OpenGL `1 − v` est celui de trimesh, pas celui du fichier).
2. **Majorité.** Le triangle va à la zone de plus forte couverture si elle dépasse la moitié de son aire ; sinon
   il garde le matériau d'origine. Quand plusieurs masques le couvrent autant (masques qui se chevauchent : un
   contenu dessiné dans le cadre de son contenant), la zone la plus spécifique l'emporte : celle dont le masque
   couvre la plus petite aire du matériau. Une règle d'inclusion, pas d'ordre du manifeste.
3. **Vote sur le voisinage, contre le confetti.** Sur le maillage SOUDÉ (les coutures UV dédoublent les
   sommets : sans soudure, deux îlots voisins sur la surface ne se verraient pas), un triangle prend l'étiquette
   que portent au moins DEUX de ses voisins d'arête quand elle est strictement majoritaire dans son anneau ; on
   itère jusqu'au point fixe. Pourquoi cette règle et pas un seuil d'aire ou un filtre majoritaire simple :
   - un triangle isolé au milieu d'une autre zone (trois voisins sur trois) est rattaché, de même qu'un amas de
     deux ou trois triangles, qui se dissout de proche en proche ;
   - une frontière droite est un point fixe : chaque triangle de bord a deux voisins de son propre côté. Les
     zones ne s'érodent donc pas tour après tour, et une bande d'un seul triangle de large survit ;
   - elle est topologique : aucune longueur, aucune aire, aucun seuil d'échelle. Elle se comporte de même sur
     un maillage de mille ou d'un million de triangles, en mètres ou en millimètres.

Les primitives découpées partagent les accesseurs de sommets d'origine (positions, normales, UV, couleurs,
peau, cibles de morphing) : seules les listes d'indices sont nouvelles. Aucun sommet n'est déplacé, aucune
texture réécrite ; la peau et les animations, qui visent des nœuds et des accesseurs, restent valides.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import numpy as np
import scipy.sparse as sp

TRIANGLES = 4
TYPES = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
COMPOSANTES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
TAMPON_INDICES = 34963                 # ELEMENT_ARRAY_BUFFER
SOUDURE_RELATIVE = 1e-6                # deux sommets plus proches qu'un millionième de la diagonale sont confondus
MAJORITE = 0.5                         # « couvre majoritairement » : plus de la moitié de l'aire du triangle
VOIX_MINIMALES = 2                     # deux voisins d'arête sur trois : la majorité de l'anneau d'un triangle
TOURS_DE_VOTE_MAX = 10_000             # garde-fou : le point fixe est garanti (voir `voter`), atteint bien avant
TRIANGLES_PAR_LOT = 200_000            # lecture des masques par lots : mémoire bornée sur un maillage d'un million
ARETE_NON_MANIFOLD_MAX = 6             # au-delà, une arête est un nœud de soupe, pas un voisinage de surface


def _points_de_couverture(ordre: int = 3) -> np.ndarray:
    """Coordonnées barycentriques des centroïdes des ordre² sous-triangles d'une subdivision régulière."""
    pts = []
    for i in range(ordre):
        for j in range(ordre - i):
            a = np.array([[i, j], [i + 1, j], [i, j + 1]], float)              # sous-triangle « debout »
            pts.append(a.mean(0) / ordre)
            if i + j < ordre - 1:
                b = np.array([[i + 1, j], [i, j + 1], [i + 1, j + 1]], float)  # sous-triangle « renversé »
                pts.append(b.mean(0) / ordre)
    pts = np.asarray(pts)
    return np.column_stack([1.0 - pts.sum(1), pts[:, 0], pts[:, 1]])


POINTS = _points_de_couverture()        # 9 × 3


# --------------------------------------------------------------------------------------------- lecture


def _champ(objet: Any, nom: str, defaut: Any = None) -> Any:
    """Lit un champ sur un objet pygltflib comme sur le dictionnaire de repli de glb_material_writer."""
    if isinstance(objet, dict):
        valeur = objet.get(nom, defaut)
    else:
        valeur = getattr(objet, nom, defaut)
    return defaut if valeur is None else valeur


def motif_accesseur(g: Any, index: int) -> str | None:
    """Pourquoi un accesseur ne se lit pas tel quel dans le tampon du GLB (None s'il se lit)."""
    if index is None or not 0 <= int(index) < len(g.accessors or []):
        return "accesseur %r inexistant" % (index,)
    acc = g.accessors[int(index)]
    if _champ(acc, "sparse") is not None:
        return "accesseur %d creux (sparse)" % index
    if _champ(acc, "bufferView") is None:
        return "accesseur %d sans vue de tampon" % index
    vue = g.bufferViews[int(_champ(acc, "bufferView"))]
    if int(_champ(vue, "buffer", 0)) != 0:
        return "accesseur %d hors du tampon binaire du GLB" % index
    if int(_champ(acc, "componentType", 0)) not in TYPES or _champ(acc, "type") not in COMPOSANTES:
        return "accesseur %d de type inconnu" % index
    return None


def lire_accesseur(g: Any, index: int, blob: bytes | None = None) -> np.ndarray:
    """Valeurs d'un accesseur (n × composantes), entrelacement compris, dans leur type d'origine."""
    motif = motif_accesseur(g, index)
    if motif:
        raise ValueError(motif)
    blob = g.binary_blob() if blob is None else blob
    acc = g.accessors[int(index)]
    vue = g.bufferViews[int(_champ(acc, "bufferView"))]
    n, k = int(_champ(acc, "count")), COMPOSANTES[_champ(acc, "type")]
    dtype = np.dtype(TYPES[int(_champ(acc, "componentType"))])
    debut = int(_champ(vue, "byteOffset", 0)) + int(_champ(acc, "byteOffset", 0))
    pas = int(_champ(vue, "byteStride", 0) or k * dtype.itemsize)
    if n == 0:
        return np.zeros((0, k), dtype)
    fin = debut + pas * (n - 1) + k * dtype.itemsize
    if fin > len(blob):
        raise ValueError("accesseur %d déborde du tampon (%d > %d octets)" % (index, fin, len(blob)))
    brut = np.frombuffer(blob, dtype=np.uint8, count=fin - debut, offset=debut)
    lignes = np.lib.stride_tricks.as_strided(brut, shape=(n, k * dtype.itemsize), strides=(pas, 1))
    return np.ascontiguousarray(lignes).view(dtype).reshape(n, k)


def lire_masque(chemin: str | Path) -> np.ndarray:
    """Masque de zone en [0, 1] (luminance ; un masque à alpha est pris là où il est opaque)."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    with Image.open(chemin) as img:
        if img.mode in ("LA", "RGBA", "PA") or (img.mode == "P" and "transparency" in img.info):
            rgba = np.asarray(img.convert("RGBA"), np.float32) / 255.0
            lum = rgba[..., :3] @ np.array([0.2126, 0.7152, 0.0722], np.float32)
            return np.ascontiguousarray(lum * rgba[..., 3])
        return np.asarray(img.convert("L"), np.float32) / 255.0


# --------------------------------------------------------------------------------------------- géométrie


def _bilineaire(masque: np.ndarray, uv: np.ndarray) -> np.ndarray:
    """Lecture bilinéaire en répétition. uv (m × 2) en convention glTF (v vers le bas)."""
    h, w = masque.shape
    x = uv[:, 0] * w - 0.5
    y = uv[:, 1] * h - 0.5
    x0, y0 = np.floor(x), np.floor(y)
    fx, fy = (x - x0).astype(np.float32), (y - y0).astype(np.float32)
    x0 = x0.astype(np.int64) % w
    y0 = y0.astype(np.int64) % h
    x1, y1 = (x0 + 1) % w, (y0 + 1) % h
    haut = masque[y0, x0] * (1 - fx) + masque[y0, x1] * fx
    bas = masque[y1, x0] * (1 - fx) + masque[y1, x1] * fx
    return haut * (1 - fy) + bas * fy


def couverture(uv: np.ndarray, faces: np.ndarray, masque: np.ndarray) -> np.ndarray:
    """Part de l'aire de chaque triangle couverte par le masque (moyenne en 9 points à aire égale)."""
    n = len(faces)
    sortie = np.zeros(n, np.float32)
    uv = np.asarray(uv, np.float64)
    for debut in range(0, n, TRIANGLES_PAR_LOT):
        f = faces[debut:debut + TRIANGLES_PAR_LOT]
        coins = uv[f]                                                  # lot × 3 × 2
        points = np.einsum("pk,nkd->npd", POINTS, coins).reshape(-1, 2)
        finis = np.isfinite(points).all(1)
        valeurs = np.zeros(len(points), np.float32)
        valeurs[finis] = _bilineaire(masque, points[finis])
        sortie[debut:debut + len(f)] = valeurs.reshape(len(f), len(POINTS)).mean(1)
    return np.clip(sortie, 0.0, 1.0)


def aires(positions: np.ndarray, faces: np.ndarray) -> np.ndarray:
    p = np.asarray(positions, np.float64)
    t = p[faces]
    return 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)


def adjacence_soudee(positions: np.ndarray, faces: np.ndarray) -> sp.csr_matrix:
    """Adjacence triangle-triangle par arête, sur le maillage soudé (sommets confondus en position)."""
    p = np.asarray(positions, np.float64)
    n = len(faces)
    if n == 0:
        return sp.csr_matrix((0, 0))
    diag = float(np.linalg.norm(p.max(0) - p.min(0))) or 1.0
    pas = diag * SOUDURE_RELATIVE
    _, soude = np.unique(np.round(p / pas).astype(np.int64), axis=0, return_inverse=True)
    fw = soude.reshape(-1)[faces]
    aretes = np.concatenate([fw[:, [0, 1]], fw[:, [1, 2]], fw[:, [2, 0]]])
    aretes.sort(axis=1)
    tri = np.tile(np.arange(n), 3)
    utiles = aretes[:, 0] != aretes[:, 1]                              # arête d'un triangle dégénéré
    aretes, tri = aretes[utiles], tri[utiles]
    if not len(aretes):
        return sp.csr_matrix((n, n))
    _, eid, nombre = np.unique(aretes, axis=0, return_inverse=True, return_counts=True)
    eid = eid.reshape(-1)
    ordre = np.argsort(eid, kind="stable")
    eid_o, tri_o = eid[ordre], tri[ordre]
    paire = nombre[eid_o] == 2
    debuts = np.flatnonzero(paire & np.r_[True, eid_o[1:] != eid_o[:-1]])
    a, b = [tri_o[debuts]], [tri_o[debuts + 1]]
    multiples = np.flatnonzero((nombre > 2) & (nombre <= ARETE_NON_MANIFOLD_MAX))
    if len(multiples):
        dedans = np.isin(eid_o, multiples)
        groupes: dict[int, list[int]] = {}
        for e, t in zip(eid_o[dedans].tolist(), tri_o[dedans].tolist()):
            groupes.setdefault(e, []).append(t)
        for g in groupes.values():
            for i in range(len(g)):
                for k in range(i + 1, len(g)):
                    a.append(np.array([g[i]]))
                    b.append(np.array([g[k]]))
    a, b = np.concatenate(a), np.concatenate(b)
    garde = a != b
    a, b = a[garde], b[garde]
    adj = sp.coo_matrix((np.ones(2 * len(a), np.float32), (np.r_[a, b], np.r_[b, a])), shape=(n, n)).tocsr()
    adj.data[:] = 1.0                                                  # deux arêtes communes = un voisin
    return adj


def voter(etiquettes: np.ndarray, adjacence: sp.csr_matrix, n_etiquettes: int) -> tuple[np.ndarray, dict[str, Any]]:
    """Point fixe du vote d'anneau : prendre l'étiquette d'au moins deux voisins, strictement majoritaire.

    Convergence garantie. Un vote SYNCHRONE (tous les triangles à la fois) oscille : deux voisins d'étiquettes
    différentes peuvent s'échanger leur étiquette indéfiniment (mesuré : 64 tours sans point fixe sur un
    maillage TRELLIS de 520 000 triangles). Ici, à chaque pas, seuls basculent des triangles éligibles qui ne
    sont pas voisins entre eux (ensemble indépendant de Luby, priorité fixe par triangle). Chaque bascule fait
    passer le triangle de p à q > p voisins d'accord, sans que ses voisins bougent au même pas : le nombre
    d'arêtes entre étiquettes différentes décroît strictement, le point fixe est atteint en un nombre fini de pas,
    et le résultat ne dépend que du maillage et des masques (priorité déterministe).
    """
    lab = np.asarray(etiquettes, np.int64).copy()
    n = len(lab)
    if n == 0 or adjacence.nnz == 0:
        return lab, {"tours": 0, "converge": True, "triangles_rattaches": 0, "bascules": 0}
    lignes = np.arange(n)
    priorite = (np.random.default_rng(0).permutation(n) + 1).astype(np.float64)
    adj = adjacence.tocsr()
    bascules, tours, converge = 0, 0, False
    while tours < TOURS_DE_VOTE_MAX:
        tours += 1
        un = sp.csr_matrix((np.ones(n, np.float32), (lignes, lab)), shape=(n, n_etiquettes))
        voix = np.asarray((adj @ un).todense())
        meilleur = voix.argmax(1)
        haut = voix[lignes, meilleur]
        unique = (voix == haut[:, None]).sum(1) == 1
        propre = voix[lignes, lab]
        eligible = (meilleur != lab) & (haut >= VOIX_MINIMALES) & (haut > propre) & unique
        if not eligible.any():
            converge = True
            break
        p = np.where(eligible, priorite, 0.0)
        voisin_max = np.asarray(adj.multiply(p[None, :]).max(axis=1).todense()).reshape(-1)
        bascule = eligible & (p > voisin_max)
        lab[bascule] = meilleur[bascule]
        bascules += int(bascule.sum())
    return lab, {"tours": int(tours), "converge": bool(converge),
                 "triangles_rattaches": int((lab != np.asarray(etiquettes)).sum()), "bascules": bascules}


# --------------------------------------------------------------------------------------------- étiquetage


def _uv_du_materiau(g: Any, materiau: int) -> int:
    pbr = _champ(g.materials[materiau], "pbrMetallicRoughness")
    info = _champ(pbr, "baseColorTexture") if pbr is not None else None
    return int(_champ(info, "texCoord", 0)) if info is not None else 0


def primitives_du_materiau(g: Any, materiau: int) -> list[tuple[int, int]]:
    return [(i_m, i_p) for i_m, m in enumerate(g.meshes or [])
            for i_p, p in enumerate(_champ(m, "primitives", []) or [])
            if _champ(p, "material") is not None and int(_champ(p, "material")) == int(materiau)]


def _faces(g: Any, prim: Any, n_sommets: int, blob: bytes) -> np.ndarray:
    if _champ(prim, "indices") is not None:
        f = lire_accesseur(g, int(_champ(prim, "indices")), blob).astype(np.int64).reshape(-1)
    else:
        f = np.arange(n_sommets, dtype=np.int64)
    return f[: len(f) - len(f) % 3].reshape(-1, 3)


def etiqueter(g: Any, materiau: int, masques: list[np.ndarray]) -> dict[str, Any]:
    """Étiquette chaque triangle des primitives du matériau : 0 = matériau d'origine, k = k-ième masque.

    Rend {"ok", "primitives": [{maillage, primitive, faces, aire, initiales, etiquettes, vote}], "motif"?}.
    """
    blob = g.binary_blob()
    jeu = _uv_du_materiau(g, materiau)
    cle_uv = "TEXCOORD_%d" % jeu
    lues, motifs = [], []
    for i_m, i_p in primitives_du_materiau(g, materiau):
        prim = g.meshes[i_m].primitives[i_p]
        attributs = _champ(prim, "attributes")
        mode = int(_champ(prim, "mode", TRIANGLES))
        if mode != TRIANGLES:
            motifs.append("maillage %d primitive %d : mode de tracé %d (seuls les triangles se découpent)"
                          % (i_m, i_p, mode))
            continue
        if _champ(prim, "extensions"):
            exts = sorted(_champ(prim, "extensions"))
            motifs.append("maillage %d primitive %d : extensions de primitive %s (géométrie non lisible ici)"
                          % (i_m, i_p, ", ".join(exts)))
            continue
        i_pos, i_uv = _champ(attributs, "POSITION"), _champ(attributs, cle_uv)
        if i_pos is None or i_uv is None:
            motifs.append("maillage %d primitive %d : %s absent" % (i_m, i_p, "POSITION" if i_pos is None else cle_uv))
            continue
        motif = motif_accesseur(g, i_pos) or motif_accesseur(g, i_uv) or (
            motif_accesseur(g, _champ(prim, "indices")) if _champ(prim, "indices") is not None else None)
        if motif:
            motifs.append("maillage %d primitive %d : %s" % (i_m, i_p, motif))
            continue
        positions = lire_accesseur(g, i_pos, blob).astype(np.float64)
        uv = lire_accesseur(g, i_uv, blob).astype(np.float64)
        acc_uv = g.accessors[int(i_uv)]
        if _champ(acc_uv, "normalized", False):
            uv /= float(np.iinfo(TYPES[int(_champ(acc_uv, "componentType"))]).max)
        faces = _faces(g, prim, len(positions), blob)
        if len(faces) and (int(faces.max()) >= len(positions) or int(faces.min()) < 0):
            motifs.append("maillage %d primitive %d : un indice désigne un sommet inexistant" % (i_m, i_p))
            continue
        lues.append({"maillage": i_m, "primitive": i_p, "positions": positions, "uv": uv, "faces": faces})
    if not lues:
        return {"ok": False, "motif": "; ".join(motifs) or "aucune primitive ne porte ce matériau",
                "primitives": [], "motifs": motifs}
    if motifs:
        # Découper une partie des primitives d'un matériau et pas l'autre laisserait le matériau d'origine porter
        # des zones qu'il ne doit plus porter : on ne découpe que ce qui se lit entièrement.
        return {"ok": False, "motif": "; ".join(motifs), "primitives": [], "motifs": motifs}

    # Couverture de chaque zone sur chaque triangle, et aire de surface que chaque masque couvre (spécificité).
    k = len(masques)
    aire_masque = np.zeros(k)
    for p in lues:
        p["aire"] = aires(p["positions"], p["faces"])
        p["couverture"] = np.stack([couverture(p["uv"], p["faces"], m) for m in masques], 1) if k else \
            np.zeros((len(p["faces"]), 0), np.float32)
        aire_masque += (p["couverture"] * p["aire"][:, None]).sum(0)
    # Rang de spécificité : la plus petite aire couverte d'abord (à aire égale, l'ordre du manifeste).
    rang = np.empty(k, np.int64)
    rang[np.lexsort((np.arange(k), aire_masque))] = np.arange(k)

    for p in lues:
        c = p.pop("couverture")
        if k:
            haut = c.max(1)
            candidats = c >= haut[:, None] - 1e-6
            score = np.where(candidats, -rang[None, :], np.iinfo(np.int64).min)
            gagnant = score.argmax(1)
            initiales = np.where(haut > MAJORITE, gagnant + 1, 0).astype(np.int64)
        else:
            initiales = np.zeros(len(p["faces"]), np.int64)
        adj = adjacence_soudee(p["positions"], p["faces"])
        etiquettes, vote = voter(initiales, adj, k + 1)
        p.update({"initiales": initiales, "etiquettes": etiquettes, "vote": vote})
        del p["uv"]
    return {"ok": True, "primitives": lues, "aire_masque": aire_masque.tolist(), "jeu_uv": jeu}


# --------------------------------------------------------------------------------------------- écriture


def _ajouter_indices(g: Any, blob: bytearray, indices: np.ndarray, n_sommets: int) -> int:
    """Ajoute une liste d'indices au tampon : une vue et un accesseur neufs, rien d'existant n'est touché."""
    if n_sommets <= 0xFFFF:
        donnees, composante = indices.astype(np.uint16).tobytes(), 5123
    else:
        donnees, composante = indices.astype(np.uint32).tobytes(), 5125
    while len(blob) % 4:
        blob.append(0)
    decalage = len(blob)
    blob.extend(donnees)
    while len(blob) % 4:
        blob.append(0)
    VueType = type(g.bufferViews[0]) if g.bufferViews else dict
    AccType = type(g.accessors[0]) if g.accessors else dict
    g.bufferViews.append(VueType(buffer=0, byteOffset=decalage, byteLength=len(donnees), target=TAMPON_INDICES))
    acc = AccType(bufferView=len(g.bufferViews) - 1, byteOffset=0, componentType=composante,
                  count=int(len(indices)), type="SCALAR")
    for champ in ("min", "max"):                    # un accesseur d'indices n'a pas de bornes obligatoires
        try:
            setattr(acc, champ, None)
        except (AttributeError, TypeError):
            pass
    g.accessors.append(acc)
    return len(g.accessors) - 1


def reecrire_primitives(g: Any, etiquetage: dict[str, Any], materiau_par_etiquette: dict[int, int]) -> dict[str, Any]:
    """Remplace chaque primitive étiquetée par une primitive par étiquette non vide.

    `materiau_par_etiquette` : étiquette → indice de matériau (0 = matériau d'origine). Les primitives neuves
    copient la primitive d'origine (attributs, cibles de morphing, mode, extras) ; seuls `indices` et `material`
    changent. La primitive de l'étiquette 0 (s'il en reste) vient en premier, à la place de l'originale.
    """
    blob = bytearray(g.binary_blob())
    par_maillage: dict[int, dict[int, list]] = {}
    primitives_neuves = 0
    for p in etiquetage["primitives"]:
        i_m, i_p = p["maillage"], p["primitive"]
        prim = g.meshes[i_m].primitives[i_p]
        n_sommets = int(_champ(g.accessors[int(_champ(_champ(prim, "attributes"), "POSITION"))], "count"))
        morceaux = []
        for etiquette in sorted(set(int(e) for e in np.unique(p["etiquettes"]))):
            sel = np.flatnonzero(p["etiquettes"] == etiquette)
            if not len(sel):
                continue
            neuve = copy.deepcopy(prim)
            neuve.indices = _ajouter_indices(g, blob, p["faces"][sel].reshape(-1), n_sommets)
            neuve.material = int(materiau_par_etiquette[etiquette])
            morceaux.append(neuve)
            primitives_neuves += 1
        par_maillage.setdefault(i_m, {})[i_p] = morceaux
    for i_m, remplacements in par_maillage.items():
        anciennes = list(g.meshes[i_m].primitives)
        nouvelles = []
        for i_p, prim in enumerate(anciennes):
            nouvelles.extend(remplacements.get(i_p, [prim]))
        g.meshes[i_m].primitives = nouvelles
    if g.buffers:
        g.buffers[0].byteLength = len(blob)
    g.set_binary_blob(bytes(blob))
    return {"primitives_ecrites": primitives_neuves}
