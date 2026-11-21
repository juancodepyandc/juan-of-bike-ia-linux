"""Les matières écrites par zone survivent aux étapes suivantes du pipeline.

Banc du 21/11/2026 : un verre, son liquide et son contenu sortaient en UNE matière transmissive. La découpe par
zone (`zones_en_primitives`) corrige l'écriture ; ces tests gardent les deux étapes qui l'auraient annulée ou
effacée : la garde d'intégrité géométrique (qui comptait les sommets) et le profil optique global.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pbr_cartography  # noqa: E402
from juge_3d import maillage  # noqa: E402
from monde import animation_gltf, glb_lecture  # noqa: E402
from test_fragments_flottants import _ecrire, _sphere  # noqa: E402

S, F = _sphere(1.0, (0, 0, 0), 12, 24)


def test_une_decoupe_en_primitives_garde_les_memes_triangles(tmp_path):
    entier = maillage.lire(_ecrire(tmp_path / "entier.glb", [[(S, F)]]))
    haut, bas = F[: len(F) // 2], F[len(F) // 2:]
    # deux primitives qui recopient chacune tous les sommets, faces dans un autre ordre
    decoupe = maillage.lire(_ecrire(tmp_path / "decoupe.glb", [[(S, bas[::-1]), (S, haut)]]))
    assert len(decoupe.sommets) == 2 * len(entier.sommets)          # ce que comptait l'ancienne garde
    assert maillage.memes_triangles(entier, decoupe) == (True, "")
    assert maillage.memes_triangles(entier, maillage.lire(_ecrire(tmp_path / "soupe.glb", [[(S, F)]], indexe=False)))[0]


def test_un_sommet_deplace_ou_un_triangle_retire_est_vu(tmp_path):
    entier = maillage.lire(_ecrire(tmp_path / "entier.glb", [[(S, F)]]))
    deplace = S.copy()
    deplace[40] += (0.0, 0.01, 0.0)
    memes, motif = maillage.memes_triangles(entier, maillage.lire(_ecrire(tmp_path / "deplace.glb", [[(deplace, F)]])))
    assert memes is False and "déplacés" in motif
    memes, motif = maillage.memes_triangles(entier, maillage.lire(_ecrire(tmp_path / "moins.glb", [[(S, F[:-1])]])))
    assert memes is False and "nombre de triangles" in motif


def _avec_zone(chemin: Path) -> Path:
    gltf, binaire = glb_lecture.lire(chemin)
    gltf["materials"][0].setdefault("extras", {})["aurora_zone"] = "zone_a"
    animation_gltf._ecrire(chemin, gltf, binaire)
    return chemin


def test_un_fichier_aux_matieres_par_zone_ne_recoit_pas_de_profil_global(tmp_path):
    profil = {"ior": 1.5, "transmission": 0.88, "thickness": 0.2, "is_optical_crystal_glass": True}
    par_zone = _avec_zone(_ecrire(tmp_path / "zones.glb", [[(S, F)]]))
    octets = par_zone.read_bytes()
    assert pbr_cartography.inject_gltf_optical_extensions(par_zone, profil) is False
    assert par_zone.read_bytes() == octets
    source = _ecrire(tmp_path / "source.glb", [[(S, F)]])
    assert pbr_cartography.transfer_pbr_from_source_glb(source, par_zone) is False
    assert par_zone.read_bytes() == octets
    assert pbr_cartography.matieres_portees_par_zone(json.loads(json.dumps(glb_lecture.lire(par_zone)[0]["materials"])))
    # un fichier ordinaire, lui, reçoit toujours son profil
    ordinaire = _ecrire(tmp_path / "ordinaire.glb", [[(S, F)]])
    assert pbr_cartography.matieres_portees_par_zone(glb_lecture.lire(ordinaire)[0]["materials"]) is False
    assert pbr_cartography.inject_gltf_optical_extensions(ordinaire, profil) is True
    assert "KHR_materials_ior" in (glb_lecture.lire(ordinaire)[0].get("extensionsUsed") or [])
