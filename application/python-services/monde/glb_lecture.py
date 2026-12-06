"""Lecture directe d'un GLB (JSON + tampon) : positions, coordonnées de texture, couleur de base, repères.

17/11/2026 : l'étape des émissions réécrivait le modèle livré par trimesh, ce qui effaçait ses extensions glTF
(transmission, volume, ior d'un verre). Elle travaille désormais sur une copie octet pour octet du fichier, à
laquelle elle AJOUTE nœuds, pistes et cibles de morphing ; ce module lui donne la géométrie et les couleurs du
fichier dans l'ordre exact de ses accesseurs (l'ordre que doit suivre une cible de morphing).
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import numpy as np

from monde import animation_gltf

TYPES = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
COMPOSANTES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def lire(chemin: str | Path) -> tuple[dict, bytearray]:
    return animation_gltf._lire(Path(chemin))


def accesseur(gltf: dict, binaire: bytes, index: int) -> np.ndarray:
    """Valeurs d'un accesseur (tampon binaire unique du GLB), entrelacement et normalisation compris."""
    acc = gltf["accessors"][index]
    n = int(acc["count"])
    k = COMPOSANTES[acc["type"]]
    dtype = np.dtype(TYPES[acc["componentType"]])
    if "bufferView" not in acc:
        return np.zeros((n, k), np.float32)
    vue = gltf["bufferViews"][acc["bufferView"]]
    debut = vue.get("byteOffset", 0) + acc.get("byteOffset", 0)
    pas = vue.get("byteStride") or k * dtype.itemsize
    if n <= 0:
        return np.zeros((0, k), np.float64)
    # Un accesseur qui annonce plus d'éléments que son tampon n'en porte doit être refusé AVANT as_strided : la vue à
    # pas imposés lirait au-delà de la tranche, donc hors de la mémoire allouée (segmentation fault mesurée sous macOS,
    # CI du 06/12/2026 ; sous Linux la lecture rendait des octets quelconques sans erreur).
    longueur = pas * (n - 1) + k * dtype.itemsize
    fin_vue = vue.get("byteOffset", 0) + int(vue.get("byteLength", len(binaire)))
    if debut < 0 or debut + longueur > min(len(binaire), fin_vue):
        raise ValueError(f"accesseur {index} : {n} éléments demandent {longueur} octets à partir de {debut}, "
                         f"le tampon s'arrête à {min(len(binaire), fin_vue)}")
    brut = np.frombuffer(bytes(binaire[debut:debut + longueur]), dtype=np.uint8)
    lignes = np.lib.stride_tricks.as_strided(brut, shape=(n, k * dtype.itemsize), strides=(pas, 1))
    valeurs = np.ascontiguousarray(lignes).view(dtype).reshape(n, k).astype(np.float64)
    if acc.get("normalized"):
        valeurs /= float(np.iinfo(dtype).max)
    return valeurs


def _trs(noeud: dict) -> np.ndarray:
    if "matrix" in noeud:
        return np.asarray(noeud["matrix"], dtype=np.float64).reshape(4, 4).T
    t = np.asarray(noeud.get("translation", [0, 0, 0]), dtype=np.float64)
    x, y, z, w = noeud.get("rotation", [0, 0, 0, 1])
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    s = np.asarray(noeud.get("scale", [1, 1, 1]), dtype=np.float64)
    m = np.eye(4)
    m[:3, :3] = r * s
    m[:3, 3] = t
    return m


def matrices_monde(gltf: dict) -> dict[int, np.ndarray]:
    """Repère monde de chaque nœud de la scène affichée (parents d'abord)."""
    sortie: dict[int, np.ndarray] = {}
    noeuds = gltf.get("nodes", [])
    scene = gltf.get("scenes", [{}])[int(gltf.get("scene", 0))]
    pile = [(int(i), np.eye(4)) for i in scene.get("nodes", [])]
    while pile:
        i, parent = pile.pop()
        m = parent @ _trs(noeuds[i])
        sortie[i] = m
        pile.extend((int(c), m) for c in noeuds[i].get("children", []))
    return sortie


def primitives(gltf: dict) -> list[dict[str, Any]]:
    """Primitives affichées : nœud, maillage, indice de primitive et repère monde."""
    sortie = []
    for i_n, m in matrices_monde(gltf).items():
        i_m = gltf["nodes"][i_n].get("mesh")
        if i_m is None:
            continue
        for i_p, prim in enumerate(gltf["meshes"][i_m]["primitives"]):
            sortie.append({"noeud": i_n, "maillage": i_m, "nom_maillage": gltf["meshes"][i_m].get("name"),
                           "primitive": i_p, "matrice": m, "attributs": prim.get("attributes", {}),
                           "materiau": prim.get("material")})
    return sortie


def positions_monde(gltf: dict, binaire: bytes, prim: dict[str, Any]) -> np.ndarray:
    p = accesseur(gltf, binaire, prim["attributs"]["POSITION"])
    return p @ prim["matrice"][:3, :3].T + prim["matrice"][:3, 3]


def image(gltf: dict, binaire: bytes, index_texture: int):
    """Image (PIL) d'une texture rangée dans le tampon du GLB."""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    source = gltf["textures"][index_texture]["source"]
    vue = gltf["bufferViews"][gltf["images"][source]["bufferView"]]
    debut = vue.get("byteOffset", 0)
    return Image.open(io.BytesIO(bytes(binaire[debut:debut + vue["byteLength"]]))).convert("RGB")


def couleurs_sommets(gltf: dict, binaire: bytes, prim: dict[str, Any]) -> np.ndarray | None:
    """Couleur de base de chaque sommet (texture lue à ses coordonnées, convention glTF : v vers le bas), × facteur."""
    if prim.get("materiau") is None:
        return None
    pbr = gltf["materials"][prim["materiau"]].get("pbrMetallicRoughness", {})
    facteur = np.asarray(pbr.get("baseColorFactor", [1, 1, 1, 1])[:3], dtype=np.float64)
    tex = pbr.get("baseColorTexture")
    if tex is None:
        n = gltf["accessors"][prim["attributs"]["POSITION"]]["count"]
        return np.tile(facteur, (n, 1))
    cle = f"TEXCOORD_{tex.get('texCoord', 0)}"
    if cle not in prim["attributs"]:
        return None
    uv = accesseur(gltf, binaire, prim["attributs"][cle])
    im = np.asarray(image(gltf, binaire, tex["index"]))          # uint8 : une texture 8192² reste à 200 Mo
    h, w = im.shape[:2]
    x = np.clip((np.mod(uv[:, 0], 1.0) * w).astype(int), 0, w - 1)
    y = np.clip((np.mod(uv[:, 1], 1.0) * h).astype(int), 0, h - 1)
    return im[y, x].astype(np.float64) / 255.0 * facteur


def extensions(gltf: dict) -> list[str]:
    return sorted(gltf.get("extensionsUsed", []))


def annexer_scene_generee(gltf: dict, binaire: bytearray, scene: dict, geometrie: bytearray) -> int:
    """Ajoute au document une scène statique texturée du compositeur. Rend l'indice du premier nœud ajouté.

    Les deux GLB ont un seul tampon. Seuls les indices du contenu généré sont décalés, de sorte que les
    animations, les peaux et les extensions du fichier de départ gardent leurs références intactes.
    """
    if scene.get("animations") or scene.get("skins") or scene.get("cameras") or scene.get("extensions"):
        raise ValueError("La scène à ajouter doit être une scène statique générée sans extension de scène")
    cles = ("bufferViews", "accessors", "images", "samplers", "textures", "materials", "meshes", "nodes")
    d = {cle: len(gltf.get(cle, [])) for cle in cles}
    while len(binaire) % 4:
        binaire.append(0)
    debut = len(binaire)
    binaire.extend(geometrie)

    def decaler(objet: dict, *champs: tuple[str, str]) -> None:
        for champ, espace in champs:
            if champ in objet:
                objet[champ] += d[espace]

    def decaler_textures(objet: dict) -> None:
        for nom, valeur in objet.items():
            if isinstance(valeur, dict):
                if nom.endswith("Texture"):
                    decaler(valeur, ("index", "textures"))
                decaler_textures(valeur)

    for vue in scene.get("bufferViews", []):
        vue["byteOffset"] = vue.get("byteOffset", 0) + debut
    for cle in ("accessors", "images"):
        for objet in scene.get(cle, []):
            decaler(objet, ("bufferView", "bufferViews"))
    for texture in scene.get("textures", []):
        decaler(texture, ("source", "images"), ("sampler", "samplers"))
    for materiau in scene.get("materials", []):
        decaler_textures(materiau)
    for maillage in scene.get("meshes", []):
        for prim in maillage["primitives"]:
            decaler(prim, ("indices", "accessors"), ("material", "materials"))
            prim["attributes"] = {cle: i + d["accessors"] for cle, i in prim["attributes"].items()}
    for noeud in scene.get("nodes", []):
        decaler(noeud, ("mesh", "meshes"))
        if noeud.get("children"):
            noeud["children"] = [i + d["nodes"] for i in noeud["children"]]
    for cle in cles:
        if scene.get(cle):
            gltf.setdefault(cle, []).extend(scene[cle])
    for cle in ("extensionsUsed", "extensionsRequired"):
        if scene.get(cle):
            gltf[cle] = list(dict.fromkeys([*gltf.get(cle, []), *scene[cle]]))
    racines = scene["scenes"][scene.get("scene", 0)].get("nodes", [])
    gltf["scenes"][gltf.get("scene", 0)].setdefault("nodes", []).extend(i + d["nodes"] for i in racines)
    return d["nodes"]
