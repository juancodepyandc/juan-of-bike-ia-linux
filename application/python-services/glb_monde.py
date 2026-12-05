"""Lecture d'un GLB dans ses vraies coordonnées monde, sans le chargeur de trimesh.

Deux défauts du chargeur de trimesh, mesurés le 05/12/2026 :
1. un nœud nommé « world » devient son repère de base et tout ce qui est AU-DESSUS est ignoré : le livrable du
   buste de lion porte son échelle réelle (× 0,15, 15 cm) sur un nœud parent de « world » ; lu par trimesh, il
   mesure 1 m, et un raffineur qui le lit ainsi rend un objet 6,6 fois trop grand (écart d'échelle 0 → 5,6) ;
2. plusieurs copies intermédiaires : un raffiné de 28 M de faces dépassait 10 Go à la seule lecture.

Ici les nœuds de la scène sont parcourus depuis la racine, chaque matrice composée (matrice, ou TRS), et les
sommets (float64) et faces (int64) de toutes les primitives triangulées lus directement dans le tampon binaire."""
from __future__ import annotations

from pathlib import Path

_TYPES_GLTF = {5120: "int8", 5121: "uint8", 5122: "int16", 5123: "uint16", 5125: "uint32", 5126: "float32"}
_COMPOSANTES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def lire_sommets_faces(chemin: str | Path):
    """Sommets (float64) et faces (int64) de toutes les primitives triangulées d'un GLB, en coordonnées monde de
    la scène, lus directement dans le tampon binaire : le chargeur de trimesh fait plusieurs copies intermédiaires
    (un raffiné de 28 M de faces dépassait 10 Go avant même la décimation, 05/12/2026)."""
    import numpy as np
    import pygltflib
    import trimesh

    g = pygltflib.GLTF2().load(str(chemin))
    blob = g.binary_blob()

    def accesseur(i):
        a = g.accessors[i]
        vue = g.bufferViews[a.bufferView]
        n = _COMPOSANTES[a.type]
        dt = np.dtype(_TYPES_GLTF[a.componentType])
        debut = (vue.byteOffset or 0) + (a.byteOffset or 0)
        pas = vue.byteStride or n * dt.itemsize
        if pas == n * dt.itemsize:
            return np.frombuffer(blob, dtype=dt, count=a.count * n, offset=debut).reshape(a.count, n)
        brut = np.frombuffer(blob, dtype=np.uint8, count=pas * (a.count - 1) + n * dt.itemsize, offset=debut)
        return np.lib.stride_tricks.as_strided(brut, (a.count, n * dt.itemsize), (pas, 1)).copy().view(dt)

    def matrice(noeud):
        if noeud.matrix:
            return np.asarray(noeud.matrix, dtype=np.float64).reshape(4, 4).T
        t = trimesh.transformations
        m = np.eye(4)
        if noeud.scale:
            m = np.diag(list(noeud.scale) + [1.0]) @ m
        if noeud.rotation:
            x, y, z, w = noeud.rotation
            m = t.quaternion_matrix([w, x, y, z]) @ m
        if noeud.translation:
            m = t.translation_matrix(noeud.translation) @ m
        return m

    sommets, faces, decalage = [], [], 0

    def parcourir(i, parent):
        noeud = g.nodes[i]
        monde = parent @ matrice(noeud)
        nonlocal decalage
        if noeud.mesh is not None:
            for prim in g.meshes[noeud.mesh].primitives:
                if prim.mode not in (None, 4):
                    continue
                v = accesseur(prim.attributes.POSITION).astype(np.float64)
                f = (accesseur(prim.indices).reshape(-1, 3).astype(np.int64) if prim.indices is not None
                     else np.arange(len(v), dtype=np.int64).reshape(-1, 3))
                if not np.allclose(monde, np.eye(4)):
                    v = v @ monde[:3, :3].T + monde[:3, 3]
                sommets.append(v)
                faces.append(f + decalage)
                decalage += len(v)
        for enfant in noeud.children or []:
            parcourir(enfant, monde)

    scene = g.scenes[g.scene or 0]
    for i in scene.nodes:
        parcourir(i, np.eye(4))
    del blob, g
    if len(sommets) == 1:
        return sommets[0], faces[0]
    return np.concatenate(sommets), np.concatenate(faces)


def maillage_monde(chemin: str | Path):
    """Le maillage d'un GLB en coordonnées monde, comme un `trimesh.Trimesh` (sans traitement)."""
    import trimesh

    v, f = lire_sommets_faces(chemin)
    return trimesh.Trimesh(v, f, process=False)
