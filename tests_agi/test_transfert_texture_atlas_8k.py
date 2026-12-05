"""Transfert de texture sur une surface raffinée : dépliage par atlas_8k, cuisson de bout en bout dans Blender.

Une sphère texturée (moitié rouge pour y < 0, moitié bleue pour y > 0) est portée sur une autre surface de la même
sphère (icosphère, autres sommets, autres faces). Réponse connue : chaque sommet de la sortie doit lire la couleur
de son côté. Le journal doit dire que le dépliage vient d'atlas_8k et en donner le rapport."""
from __future__ import annotations

import io
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
import trimesh
from PIL import Image

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import transfert_texture as tt  # noqa: E402
from blender_locator import find_blender  # noqa: E402

pytestmark = pytest.mark.skipif(not find_blender() and not shutil.which("blender"), reason="Blender absent")

ROUGE, BLEU = (220, 30, 30), (30, 30, 220)


def _sphere_texturee(chemin: Path, n_lat: int = 48, n_lon: int = 96) -> None:
    """Sphère UV : u = longitude, la moitié u < 0,5 (y < 0) rouge, l'autre bleue."""
    sommets, uv, faces = [], [], []
    for i in range(n_lat + 1):
        theta = np.pi * i / n_lat
        for j in range(n_lon + 1):
            phi = 2 * np.pi * j / n_lon - np.pi
            sommets.append((np.sin(theta) * np.cos(phi), np.sin(theta) * np.sin(phi), np.cos(theta)))
            uv.append((j / n_lon, 1.0 - i / n_lat))
    for i in range(n_lat):
        for j in range(n_lon):
            a, b = i * (n_lon + 1) + j, (i + 1) * (n_lon + 1) + j
            faces += [(a, b, a + 1), (a + 1, b, b + 1)]
    image = np.zeros((64, 64, 3), np.uint8)
    image[:, :32] = ROUGE
    image[:, 32:] = BLEU
    materiau = trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(image), metallicFactor=0.0,
                                                   roughnessFactor=0.8)
    m = trimesh.Trimesh(np.array(sommets), np.array(faces), process=False,
                        visual=trimesh.visual.TextureVisuals(uv=np.array(uv), material=materiau))
    m.export(chemin)


def _couleurs_aux_sommets(chemin: Path) -> tuple[np.ndarray, np.ndarray]:
    scene = trimesh.load(chemin, force="scene", process=False)
    m = next(iter(scene.geometry.values()))
    image = m.visual.material.baseColorTexture
    image = np.asarray(image.convert("RGB") if not isinstance(image, np.ndarray) else image)
    h, w = image.shape[:2]
    uv = np.asarray(m.visual.uv, np.float64)
    # trimesh rend les UV avec v vers le haut (il retourne celles du glTF)
    x = np.clip((uv[:, 0] * w).astype(int), 0, w - 1)
    y = np.clip(((1.0 - uv[:, 1]) * h).astype(int), 0, h - 1)
    return np.asarray(m.vertices), image[y, x].astype(np.float64)


def test_la_surface_raffinee_garde_la_couleur_de_chaque_cote(tmp_path, monkeypatch):
    monkeypatch.setenv("AURORA_TRANSFERT_APPAREIL", "CPU")
    source, cible, sortie = tmp_path / "source.glb", tmp_path / "cible.glb", tmp_path / "sortie.glb"
    _sphere_texturee(source)
    trimesh.creation.icosphere(subdivisions=4, radius=1.0).export(cible)
    r = tt.transferer(source, cible, sortie, resolution=512, delai_s=900)
    assert r["ok"], r.get("motif")
    etapes = {k: v for e in r.get("etapes", []) for k, v in e.items()}
    assert etapes.get("depliage") == "atlas_8k"
    assert etapes["atlas"]["cote_occupe_px"] <= 512 and etapes["atlas"]["iles"] >= 1
    sommets, couleurs = _couleurs_aux_sommets(sortie)
    nets = np.abs(sommets[:, 1]) > 0.15                 # loin de la couture entre les deux moitiés
    attendu = np.where(sommets[nets, 1:2] < 0, ROUGE, BLEU)
    juste = np.linalg.norm(couleurs[nets] - attendu, axis=1) < 60
    assert juste.mean() > 0.97, juste.mean()


def test_la_resolution_par_defaut_est_celle_d_atlas_8k():
    import atlas_8k

    assert tt.RESOLUTION == atlas_8k.RESOLUTION == 8192
