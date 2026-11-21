"""Géométrie d'un fichier 3D, dans le repère monde, telle qu'un viewer l'affiche.

Lecture directe du GLB (JSON + tampon) : aucune texture n'est décodée ni recopiée, la transformation de chaque
nœud est appliquée, un nœud en miroir voit son enroulement rétabli. Les autres formats (STL, OBJ, PLY) passent
par trimesh, sans matériaux.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


@dataclass
class Maillage:
    """Triangles en repère monde. `piece` rend à chaque face l'indice de sa primitive d'origine. Après une
    soudure : `origine` est le rang de chaque face restante dans le maillage lu, et `soudure` le sommet soudé de
    chaque sommet lu."""

    sommets: np.ndarray
    faces: np.ndarray
    piece: np.ndarray
    limites: list[str] = field(default_factory=list)
    origine: np.ndarray | None = None
    soudure: np.ndarray | None = None

    @property
    def triangles(self) -> np.ndarray:
        return self.sommets[self.faces]


def _lire_glb(chemin: Path) -> Maillage:
    from monde import glb_lecture

    gltf, binaire = glb_lecture.lire(chemin)
    sommets, faces, pieces, limites, decalage = [], [], [], [], 0
    for rang, prim in enumerate(glb_lecture.primitives(gltf)):
        brut = gltf["meshes"][prim["maillage"]]["primitives"][prim["primitive"]]
        if "POSITION" not in prim["attributs"]:
            continue
        if int(brut.get("mode", 4)) != 4:
            limites.append("primitive %d ignorée : mode de tracé %s (seuls les triangles sont mesurés)"
                           % (rang, brut.get("mode")))
            continue
        p = glb_lecture.positions_monde(gltf, binaire, prim)
        if "indices" in brut:
            f = glb_lecture.accesseur(gltf, binaire, brut["indices"]).astype(np.int64).reshape(-1)
        else:
            f = np.arange(len(p), dtype=np.int64)
        f = f[: len(f) - len(f) % 3].reshape(-1, 3)
        if np.linalg.det(prim["matrice"][:3, :3]) < 0:
            f = f[:, ::-1]
        sommets.append(p)
        faces.append(f + decalage)
        pieces.append(np.full(len(f), rang, dtype=np.int64))
        decalage += len(p)
    if not sommets:
        return Maillage(np.zeros((0, 3)), np.zeros((0, 3), np.int64), np.zeros(0, np.int64),
                        limites + ["aucun triangle dans le fichier"])
    return Maillage(np.concatenate(sommets), np.concatenate(faces), np.concatenate(pieces), limites)


def lire(chemin: str | Path) -> Maillage:
    chemin = Path(chemin)
    if chemin.suffix.lower() == ".glb":
        return _lire_glb(chemin)
    import trimesh

    charge = trimesh.load(str(chemin), force="mesh", process=False, skip_materials=True)
    sommets = np.asarray(charge.vertices, dtype=np.float64)
    faces = np.asarray(charge.faces, dtype=np.int64)
    return Maillage(sommets, faces, np.zeros(len(faces), np.int64))


def souder(maillage: Maillage, tolerance_relative: float = 1e-6) -> Maillage:
    """Réunit les sommets de même position.

    Un maillage texturé dédouble ses sommets le long de chaque couture UV : sans soudure, chaque couture compte
    comme un bord ouvert et chaque îlot comme un morceau séparé. La tolérance est relative à la diagonale de
    l'objet, donc indépendante de l'unité du fichier. Les faces devenues dégénérées sont retirées.
    """
    if len(maillage.faces) == 0:
        return maillage
    origine = maillage.sommets.min(axis=0)
    diagonale = float(np.linalg.norm(np.ptp(maillage.sommets, axis=0))) or 1.0
    cle = np.round((maillage.sommets - origine) / (diagonale * tolerance_relative)).astype(np.int64)
    _, premier, inverse = np.unique(cle, axis=0, return_index=True, return_inverse=True)
    faces = inverse.reshape(-1)[maillage.faces]
    garde = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])
    avant = np.arange(len(faces)) if maillage.origine is None else maillage.origine
    vers_soude = inverse.reshape(-1) if maillage.soudure is None else inverse.reshape(-1)[maillage.soudure]
    return Maillage(maillage.sommets[premier], faces[garde], maillage.piece[garde], list(maillage.limites),
                    avant[garde], vers_soude)


def aires(maillage: Maillage) -> np.ndarray:
    t = maillage.triangles
    return 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)


def normales(maillage: Maillage) -> np.ndarray:
    t = maillage.triangles
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)


def memes_triangles(a: Maillage, b: Maillage, tolerance_relative: float = 1e-7) -> tuple[bool, str]:
    """Les deux maillages portent-ils exactement les mêmes triangles, quel que soit leur découpage en
    primitives, leur indexation ou l'ordre de leurs faces ? Rend (vrai, "") ou (faux, ce qui diffère).

    C'est l'invariant d'une étape qui ne doit pas toucher à la géométrie (écriture de matières, découpe par
    zone) : comparer un nombre de sommets ne le dit pas, un lecteur qui recopie les sommets de chaque
    primitive en compte trois fois plus après une découpe en trois.
    """
    if len(a.faces) != len(b.faces):
        return False, "nombre de triangles %d -> %d" % (len(a.faces), len(b.faces))
    if len(a.faces) == 0:
        return True, ""

    def canonique(m: Maillage) -> np.ndarray:
        t = m.sommets[m.faces]                                        # (F, 3, 3)
        ordre = np.lexsort((t[:, :, 2], t[:, :, 1], t[:, :, 0]), axis=1)   # sommets de chaque triangle triés
        t = np.take_along_axis(t, ordre[:, :, None], axis=1).reshape(len(t), 9)
        return t[np.lexsort(t.T[::-1])]                               # triangles triés

    ta, tb = canonique(a), canonique(b)
    diagonale = float(np.linalg.norm(np.ptp(a.sommets, axis=0))) or 1.0
    ecart = float(np.abs(ta - tb).max()) / diagonale
    if ecart > tolerance_relative:
        return False, "triangles déplacés (écart %.3g de la diagonale)" % ecart
    return True, ""
