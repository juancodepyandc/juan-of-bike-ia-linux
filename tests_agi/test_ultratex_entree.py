"""ultratex_entree : lois du G-buffer canonique de G-buffer TexVerse, sur des maillages synthétiques (sans carte)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

import ultratex_entree as ue

EXEMPLES = Path(__file__).resolve().parents[3] / "AuroraIA" / "modele" / "external" / "UltraTex" / "data"

# Poses de l'objet d'exemple 0000304b… du dépôt UltraTex (distance 1,67), relues le 05/12/2026.
POSES_EXEMPLE_167 = [
    [[1, 0, 0, 0], [0, 0, -1, -1.67], [0, 1, 0, 0]],
    [[0, 0, -1, -1.67], [-1, 0, 0, 0], [0, 1, 0, 0]],
    [[-1, 0, 0, 0], [0, 0, 1, 1.67], [0, 1, 0, 0]],
    [[0, 0, 1, 1.67], [1, 0, 0, 0], [0, 1, 0, 0]],
    [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 1.67]],
    [[-1, 0, 0, 0], [0, 1, 0, 0], [0, 0, -1, -1.67]],
]


def _glb(chemin: Path, maillage) -> Path:
    maillage.export(chemin)
    return chemin


def _reference(chemin: Path, largeur: int = 90, hauteur: int = 150) -> Path:
    image = np.zeros((hauteur, largeur, 4), np.uint8)
    image[20:130, 15:75] = (200, 60, 40, 255)
    Image.fromarray(image, "RGBA").save(chemin)
    return chemin


def test_poses_identiques_au_jeu():
    for pose, attendue in zip(ue.poses_canoniques(1.67), POSES_EXEMPLE_167):
        assert np.allclose(pose, np.array(attendue, dtype=float), atol=1e-9)


def test_intrinseques_format_du_jeu():
    assert np.array_equal(ue.intrinseques(4096), [[6400, 6400], [2048, 2048], [4096, 4096]])


def test_distance_de_cadrage():
    petit = np.random.default_rng(0).uniform(-0.2, 0.2, (500, 3))
    assert ue.distance_de_cadrage(petit) == ue.DISTANCE_MIN
    long = np.array([[0, 0, -0.5], [0, 0, 0.5], [0.05, 0.05, 0], [-0.05, -0.05, 0]], float)
    d = ue.distance_de_cadrage(long)
    assert d > ue.DISTANCE_MIN
    assert abs(ue.remplissage(long, d) - ue.REMPLISSAGE_MAX) < 1e-6


def test_g_buffer_d_une_sphere(tmp_path):
    trimesh = pytest.importorskip("trimesh")
    glb = _glb(tmp_path / "sphere.glb", trimesh.creation.icosphere(subdivisions=4, radius=0.3))
    r = ue.preparer(glb, _reference(tmp_path / "ref.png"), tmp_path / "entree", resolution=256,
                    avec_pose_reference=False)
    dossier = Path(r["dossier"])
    assert json.loads((tmp_path / "entree" / "eval.json").read_text(encoding="utf-8"))[0]["image_dir"] == str(dossier)
    distance = r["normalisation"]["distance_camera"]
    for v, pose in enumerate(ue.poses_canoniques(distance)):
        nom = "%03d.webp" % v
        p = np.asarray(Image.open(dossier / "position" / nom))
        nw = np.asarray(Image.open(dossier / "bump_normal_world" / nom))
        nc = np.asarray(Image.open(dossier / "bump_normal_camera" / nom))
        masque = p[..., 3] == 255
        assert set(np.unique(p[..., 3])) <= {0, 255} and masque.mean() > 0.05
        assert np.array_equal(masque, nw[..., 3] == 255)
        pos = p[masque][:, :3] / 255.0 * 2.0 - 1.0
        # Sphère centrée : diagonale de boîte 1, rayon 1 / (2√3).
        assert np.allclose(np.linalg.norm(pos, axis=1), 0.5 / np.sqrt(3.0), atol=0.02)
        vraie = pos / np.linalg.norm(pos, axis=1, keepdims=True)
        monde = nw[masque][:, :3] / 255.0 * 2.0 - 1.0
        assert np.median(np.einsum("ij,ij->i", monde * [1, 1, -1], vraie)) > 0.99
        camera = nc[masque][:, :3] / 255.0 * 2.0 - 1.0
        assert np.percentile(camera[:, 2], 1) > -0.05
        lignes, colonnes = np.nonzero(masque)
        x, y, _ = ue.projeter(pos @ ue.BLENDER_DEPUIS_GLTF.T, pose, 256)
        assert abs(float(np.mean(x - colonnes))) < 0.5 and abs(float(np.mean(y - lignes))) < 0.5
        assert np.allclose(np.load(dossier / "pose" / ("%03d.npy" % v)), pose)
    for groupe in range(3):
        for i in range(ue.NOMBRE_REFERENCES):
            ref = Image.open(dossier / ("render_ref_%d" % groupe) / ("%03d.webp" % i))
            assert ref.size == (256, 256) and ref.mode == "RGBA"
        assert (dossier / ("render_%d" % groupe) / "000.webp").exists()
    assert (dossier / "albedo" / "005.webp").exists() and (dossier / "roughness_metallic" / "005.webp").exists()


def test_envers_retourne_vers_la_camera(tmp_path):
    trimesh = pytest.importorskip("trimesh")
    sphere = trimesh.creation.icosphere(subdivisions=3, radius=0.3)
    sphere.invert()
    r = ue.preparer(_glb(tmp_path / "inverse.glb", sphere), _reference(tmp_path / "ref.png"),
                    tmp_path / "entree", resolution=128, avec_pose_reference=False)
    assert all(v["part_envers"] > 0.9 for v in r["vues"])
    nc = np.asarray(Image.open(Path(r["dossier"]) / "bump_normal_camera" / "000.webp"))
    masque = nc[..., 3] == 255
    assert np.percentile(nc[masque][:, 2] / 255.0 * 2.0 - 1.0, 1) > -0.05


def test_reference_cadree_en_carre():
    image = np.zeros((300, 100, 4), np.uint8)
    image[50:250, 20:80] = 255
    toile = np.asarray(ue.cadrer_reference(image, (100.0, 50.0, 200.0, 450.0), 512))
    lignes, colonnes = np.nonzero(toile[..., 3] > 127)
    assert toile.shape == (512, 512, 4)
    # 60 × 200 dans une boîte de 100 × 400, proportions gardées : la largeur touche, 100 × 333.
    assert abs((colonnes.max() + 1 - colonnes.min()) - 100) <= 2
    assert abs((lignes.max() + 1 - lignes.min()) - 333) <= 2
    assert abs(0.5 * (colonnes.min() + colonnes.max() + 1) - 150) <= 2
    assert abs(0.5 * (lignes.min() + lignes.max() + 1) - 250) <= 2


@pytest.mark.skipif(not (EXEMPLES / "0000304b89ca43ea9d63a7c32f0398bc_2048").exists(),
                    reason="exemples du dépôt UltraTex absents")
def test_conventions_contre_les_exemples_du_depot():
    for dossier in sorted(EXEMPLES.glob("*_2048")):
        r = ue.verifier_conventions(dossier)
        assert r["ecart_intrinseques"] == 0.0 and r["ecart_poses_max"] < 1e-5
        for v in r["vues"]:
            # Biais signé sous le tiers du pas de quantification des positions (8 bits).
            assert abs(v["biais_px"][0]) < v["pas_de_quantification_px"] / 3
            assert abs(v["biais_px"][1]) < v["pas_de_quantification_px"] / 3
