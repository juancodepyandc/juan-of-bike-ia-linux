#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""profil_qualite_3d — le profil « précision maximale », en un seul endroit.

L'interface native, la ligne de commande et la route du tunnel doivent produire le même modèle pour la même
demande. Jusqu'au 20/11/2026 la ligne de commande posait 1536_cascade, 20 pas et une projection de 0,94, tandis
que la route `/api/3d/run-pipeline` posait de son côté 1024_cascade, 16 pas et 0,5 : par le tunnel, « précision
maximale » désignait un modèle plus pauvre. Les deux lisent désormais ce profil.

Ce module n'importe rien de lourd : la route du pont peut le lire sans charger le pipeline.
"""
from __future__ import annotations

from typing import MutableMapping

PRECISION_MAXIMALE: dict[str, str] = {
    "AURORA_TRELLIS2_MANAGED": "0",
    "AURORA_TRELLIS2_QUALITY": "1536_cascade",
    "AURORA_TRELLIS2_STEPS": "20",
    "AURORA_TRELLIS2_REMESH": "1",
    "AURORA_TRELLIS2_REMESH_RES": "768",
    "AURORA_TRELLIS2_REMESH_PROJECT": "0.94",
    "AURORA_TRELLIS2_UV_CONE_DEG": "90.0",
    "AURORA_TRELLIS2_DECIMATION": "650000",
    "AURORA_VLM_MATERIALS": "1",
    "AURORA_NORMAL_RES": "4096",
    "AURORA_NATIVE_PRECISION": "1",
    "AURORA_MVADAPTER_MV": "0",
    "AURORA_TRELLIS2_TEXTURE": "4096",
    "AURORA_TRELLIS2_16K": "0",
}


def appliquer(environnement: MutableMapping[str, str]) -> MutableMapping[str, str]:
    """Pose chaque réglage du profil qui n'est pas déjà fixé : une valeur choisie par l'utilisateur l'emporte."""
    for nom, valeur in PRECISION_MAXIMALE.items():
        environnement.setdefault(nom, valeur)
    return environnement
