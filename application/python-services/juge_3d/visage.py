"""Visage d'un GLB rigué : présent ET fonctionnel, mesuré en le faisant bouger.

(module en cours d'écriture : lecteur d'accesseurs d'abord)
"""
from __future__ import annotations

from typing import Any

import numpy as np

SCHEMA = "aurora.juge-3d.visage.v1"

_TYPES = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
_COMPOSANTES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}


def _vue_brute(gltf: dict, binaire: bytes, i_vue: int, decalage: int, n: int, k: int, dtype: np.dtype) -> np.ndarray:
    vue = gltf["bufferViews"][i_vue]
    debut = int(vue.get("byteOffset", 0)) + decalage
    pas = int(vue.get("byteStride") or k * dtype.itemsize)
    if n == 0:
        return np.zeros((0, k), dtype)
    fin = debut + pas * (n - 1) + k * dtype.itemsize
    if fin > len(binaire):
        raise ValueError("accesseur hors du tampon")
    brut = np.frombuffer(bytes(binaire[debut:fin]), dtype=np.uint8)
    lignes = np.lib.stride_tricks.as_strided(brut, shape=(n, k * dtype.itemsize), strides=(pas, 1))
    return np.ascontiguousarray(lignes).view(dtype).reshape(n, k)


def lire_accesseur(gltf: dict, binaire: bytes, index: int) -> np.ndarray:
    """Valeurs d'un accesseur glTF 2.0 en float64 (ou entiers pour les indices et articulations), entrelacement,
    normalisation et accesseurs creux (`sparse`) compris. Sans vue ni `sparse` : des zéros (spécification)."""
    acc = gltf["accessors"][index]
    n, k = int(acc["count"]), _COMPOSANTES[acc["type"]]
    dtype = np.dtype(_TYPES[int(acc["componentType"])])
    if "bufferView" in acc:
        valeurs = _vue_brute(gltf, binaire, int(acc["bufferView"]), int(acc.get("byteOffset", 0)), n, k, dtype)
    else:
        valeurs = np.zeros((n, k), dtype)
    valeurs = valeurs.astype(np.float64) if (dtype.kind == "f" or acc.get("normalized")) else valeurs.astype(np.int64)
    if acc.get("normalized") and dtype.kind in "iu":
        valeurs = np.maximum(valeurs / float(np.iinfo(dtype).max), -1.0)
    creux = acc.get("sparse")
    if creux:
        m = int(creux["count"])
        ii = creux["indices"]
        idx = _vue_brute(gltf, binaire, int(ii["bufferView"]), int(ii.get("byteOffset", 0)), m, 1,
                         np.dtype(_TYPES[int(ii["componentType"])])).reshape(-1).astype(np.int64)
        vv = creux["values"]
        val = _vue_brute(gltf, binaire, int(vv["bufferView"]), int(vv.get("byteOffset", 0)), m, k, dtype)
        val = val.astype(np.float64) if (dtype.kind == "f" or acc.get("normalized")) else val.astype(np.int64)
        if acc.get("normalized") and dtype.kind in "iu":
            val = np.maximum(val / float(np.iinfo(dtype).max), -1.0)
        if valeurs.dtype != val.dtype:
            valeurs = valeurs.astype(np.float64)
        valeurs[idx] = val
    return valeurs


def mesurer(source: Any) -> dict[str, Any]:
    raise NotImplementedError
