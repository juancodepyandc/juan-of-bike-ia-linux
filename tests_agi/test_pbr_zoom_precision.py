#!/usr/bin/env python3
"""Unit & optical regression tests for zero-hardcoding PBR zoom precision, normalTexture, and 360° Lab sharpening."""

from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np
from PIL import Image
import trimesh

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVICES_DIR = REPO_ROOT / "application" / "python-services"
if str(SERVICES_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICES_DIR))

import pbr_cartography  # noqa: E402
import pbr_highres_refiner  # noqa: E402


def _tenengrad_and_laplacian(img_rgb: np.ndarray, mask: np.ndarray | None = None) -> tuple[float, float]:
    gray = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3) / 4.0
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3) / 4.0
    lap = cv2.Laplacian(gray, cv2.CV_32F, ksize=3)
    if mask is None:
        m = np.ones(gray.shape, dtype=bool)
    else:
        m = np.asarray(mask, dtype=bool)
    return float(np.mean(gx[m] ** 2 + gy[m] ** 2)), float(np.var(lap[m]))


def _build_front_back_grid_mesh(tex_rgb: np.ndarray) -> trimesh.Trimesh:
    """Create a closed double-sided UV-mapped shield mesh (> 300 faces) facing +Z and -Z."""
    nx, ny = 14, 14
    xs = np.linspace(-0.4, 0.4, nx)
    ys = np.linspace(-0.5, 0.5, ny)
    gx, gy = np.meshgrid(xs, ys)
    gz_f = 0.08 * np.cos(gx * 2.5) * np.cos(gy * 2.0) + 0.02
    gz_b = -0.08 * np.cos(gx * 2.5) * np.cos(gy * 2.0) - 0.02

    verts_f = np.column_stack([gx.ravel(), gy.ravel(), gz_f.ravel()])
    verts_b = np.column_stack([gx.ravel(), gy.ravel(), gz_b.ravel()])
    verts = np.vstack([verts_f, verts_b]).astype(np.float32)

    # UV atlas: front occupies u in [0.05..0.45], back occupies u in [0.55..0.95]
    u_n, v_n = np.meshgrid(np.linspace(0.0, 1.0, nx), np.linspace(0.0, 1.0, ny))
    uv_f = np.column_stack([0.05 + 0.40 * u_n.ravel(), 0.05 + 0.90 * v_n.ravel()])
    uv_b = np.column_stack([0.55 + 0.40 * u_n.ravel(), 0.05 + 0.90 * v_n.ravel()])
    uvs = np.vstack([uv_f, uv_b]).astype(np.float32)

    faces = []
    n_f = nx * ny
    for j in range(ny - 1):
        for i in range(nx - 1):
            a = j * nx + i
            b = a + 1
            c = a + nx
            d = c + 1
            faces.append([a, b, d])
            faces.append([a, d, c])
            # Back hemisphere reversed winding
            faces.append([n_f + a, n_f + d, n_f + b])
            faces.append([n_f + a, n_f + c, n_f + d])

    orm = np.zeros((tex_rgb.shape[0], tex_rgb.shape[1], 3), dtype=np.uint8)
    orm[..., 0] = 255
    orm[..., 1] = 150
    orm[..., 2] = 0

    mat = trimesh.visual.material.PBRMaterial(
        baseColorTexture=Image.fromarray(tex_rgb, mode="RGB"),
        metallicRoughnessTexture=Image.fromarray(orm, mode="RGB"),
    )
    mesh = trimesh.Trimesh(vertices=verts, faces=np.asarray(faces, dtype=np.int32), process=False)
    mesh.visual = trimesh.visual.TextureVisuals(uv=uvs, material=mat)
    return mesh


def _read_glb_doc(glb_path: Path) -> dict:
    raw = glb_path.read_bytes()
    jlen = struct.unpack_from("<I", raw, 12)[0]
    return json.loads(raw[20 : 20 + jlen].decode("utf-8"))


class TestPbrZoomPrecision(unittest.TestCase):
    """Verify universal (zero-hardcoding) PBR refinement, normalTexture export, and UV-safe sharpening."""

    def test_sharpen_atlas_360_uv_safe_boosts_detail_zero_chroma_drift_zero_seam_halo(self) -> None:
        h, w = 256, 256
        rng = np.random.default_rng(42)

        # Deux îlots séparés (avant + dos) sur fond gouttière noir
        valid_uv = np.zeros((h, w), dtype=bool)
        valid_uv[20:115, 20:115] = True
        valid_uv[140:235, 140:235] = True

        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        base_tex = np.zeros((h, w, 3), dtype=np.float32)
        # Texture tissage + motifs doux sur îlot 1 (face) et îlot 2 (dos)
        weave = 18.0 * np.sin(xx * 0.8) * np.sin(yy * 0.8) + 12.0 * np.cos(xx * 0.35 + yy * 0.25)
        base_tex[valid_uv, 0] = np.clip(145.0 + weave[valid_uv] + rng.normal(0, 1.0, int(valid_uv.sum())), 20, 235)
        base_tex[valid_uv, 1] = np.clip(115.0 + weave[valid_uv] * 0.9, 20, 235)
        base_tex[valid_uv, 2] = np.clip(85.0 + weave[valid_uv] * 0.8, 20, 235)
        rgb_before = np.round(base_tex).astype(np.uint8)
        # Simuler un léger flou (comme décodage basse résolution)
        rgb_blur = cv2.GaussianBlur(rgb_before, (0, 0), 1.35)
        rgb_blur[~valid_uv] = 0

        dist_uv = cv2.distanceTransform(valid_uv.astype(np.uint8), cv2.DIST_L2, 3)
        seam_fade = np.clip((dist_uv - 2.0) / 5.0, 0.0, 1.0).astype(np.float32)
        curv_uv = np.zeros((h, w), dtype=np.float32)
        curv_uv[valid_uv] = 0.25 * np.sin(xx[valid_uv] * 0.15)

        rgb_after, info = pbr_highres_refiner.sharpen_atlas_360_uv_safe(
            rgb_blur, valid_uv, seam_fade, curv_uv=curv_uv, strength=0.84, curv_weight=4.0
        )
        self.assertTrue(info["sharpen_360_applied"])

        # Mesurer gain sur îlot avant ET sur îlot dos (360°)
        inner_back = valid_uv.copy()
        inner_back[:128, :] = False
        inner_back &= dist_uv >= 4.0
        t0, l0 = _tenengrad_and_laplacian(rgb_blur, inner_back)
        t1, l1 = _tenengrad_and_laplacian(rgb_after, inner_back)
        self.assertGreater(t1, t0 * 1.25)
        self.assertGreater(l1, l0 * 1.25)

        # Zéro dérive chroma (delta_ab < 0.8 en moyenne sur îlots)
        lab_0 = cv2.cvtColor(rgb_blur, cv2.COLOR_RGB2Lab).astype(np.float32)
        lab_1 = cv2.cvtColor(rgb_after, cv2.COLOR_RGB2Lab).astype(np.float32)
        delta_ab = np.hypot(lab_1[..., 1] - lab_0[..., 1], lab_1[..., 2] - lab_0[..., 2])[valid_uv]
        self.assertLess(float(np.mean(delta_ab)), 0.8)

        # Strictement 0 altération sur les 2 px de bordure d'îlot (zéro halo de couture UV)
        border_2px = valid_uv & (dist_uv <= 2.0)
        self.assertTrue(np.array_equal(rgb_after[border_2px], rgb_blur[border_2px]))

    def test_normal_texture_present_and_scaled_by_profile_in_exported_glb(self) -> None:
        h, w = 256, 256
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        tex = np.zeros((h, w, 3), dtype=np.uint8)
        pat = 135.0 + 30.0 * np.sin(xx * 0.45) * np.cos(yy * 0.45)
        tex[..., 0] = np.clip(pat, 20, 240).astype(np.uint8)
        tex[..., 1] = np.clip(pat * 0.82, 20, 240).astype(np.uint8)
        tex[..., 2] = np.clip(pat * 0.65, 20, 240).astype(np.uint8)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)

            # 1. Profil réaliste PBR -> normalScale dans [0.75..1.0]
            mesh_real = _build_front_back_grid_mesh(tex)
            faces_before = len(mesh_real.faces)
            with mock.patch.dict(os.environ, {"AURORA_PBR_CARTOGRAPHIE": "fidele"}):
                meta_real = pbr_cartography.enhance_mesh_and_pbr_cartography(
                    mesh_real, None, prompt_context="veste en laine tissée boutonnée photoréaliste"
                )
            self.assertEqual(len(mesh_real.faces), faces_before)
            self.assertTrue(meta_real.get("has_normalTexture"))
            self.assertGreaterEqual(float(meta_real["normalScale"]), 0.75)
            self.assertLessEqual(float(meta_real["normalScale"]), 1.0)
            glb_real = tmp / "real.glb"
            mesh_real.export(str(glb_real))
            pbr_cartography.inject_gltf_optical_extensions(glb_real, meta_real)
            doc_real = _read_glb_doc(glb_real)
            nrm_real = doc_real["materials"][0].get("normalTexture")
            self.assertIsInstance(nrm_real, dict)
            self.assertIn("index", nrm_real)
            self.assertAlmostEqual(float(nrm_real.get("scale", 0.0)), float(meta_real["normalScale"]), places=2)

            # 2. Profil animatique/cartoon -> normalScale dans [0.30..0.45]
            mesh_anim = _build_front_back_grid_mesh(tex)
            with mock.patch.dict(os.environ, {"AURORA_PBR_CARTOGRAPHIE": "fidele"}):
                meta_anim = pbr_cartography.enhance_mesh_and_pbr_cartography(
                    mesh_anim, None, prompt_context="personnage cartoon animatique lisse"
                )
            self.assertTrue(meta_anim.get("has_normalTexture"))
            self.assertGreaterEqual(float(meta_anim["normalScale"]), 0.30)
            self.assertLessEqual(float(meta_anim["normalScale"]), 0.45)
            glb_anim = tmp / "anim.glb"
            mesh_anim.export(str(glb_anim))
            pbr_cartography.inject_gltf_optical_extensions(glb_anim, meta_anim)
            doc_anim = _read_glb_doc(glb_anim)
            nrm_anim = doc_anim["materials"][0].get("normalTexture")
            self.assertIsInstance(nrm_anim, dict)
            self.assertAlmostEqual(float(nrm_anim.get("scale", 0.0)), float(meta_anim["normalScale"]), places=2)

    def test_zero_hardcoding_triggers_case_a_and_case_b_without_samurai_or_owl_keywords(self) -> None:
        # Construire un maillage réaliste (variation macro conservée au flou + micro-détails nets sur la réf)
        h, w = 256, 256
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        u_rel = np.clip((xx - 0.05 * w) / (0.40 * w), 0.0, 1.0)
        v_rel = np.clip((yy - 0.05 * h) / (0.90 * h), 0.0, 1.0)
        macro_luma = 135.0 + 48.0 * np.cos((u_rel - 0.5) * 3.1) * np.sin((v_rel - 0.35) * 3.1)
        sharp_pattern = np.zeros((h, w, 3), dtype=np.uint8)
        sharp_pattern[..., 0] = np.clip(macro_luma + 34 * np.sin(xx * 0.55) * np.sin(yy * 0.55), 25, 245).astype(np.uint8)
        sharp_pattern[..., 1] = np.clip(macro_luma * 0.85 + 26 * np.cos(xx * 0.35 + yy * 0.45), 25, 245).astype(np.uint8)
        sharp_pattern[..., 2] = np.clip(macro_luma * 0.70 + 20 * np.sin(yy * 0.5), 25, 245).astype(np.uint8)

        blurry_tex = cv2.GaussianBlur(sharp_pattern, (0, 0), 3.0)
        mesh = _build_front_back_grid_mesh(blurry_tex)

        # Référence alignée sur la vue frontale (fond blanc uniforme + îlot frontal extrait exactement selon u in [0.05, 0.45])
        R = 512
        ref_canvas = np.full((R, R, 3), 255, dtype=np.uint8)
        margin_x, margin_y = 64, 48
        u0, u1 = int(round(0.05 * w)), int(round(0.45 * w))
        v0, v1 = int(round(0.05 * h)), int(round(0.95 * h))
        front_crop = sharp_pattern[h - v1 : h - v0, u0:u1]
        crop_sharp = cv2.resize(front_crop, (R - 2 * margin_x, R - 2 * margin_y), interpolation=cv2.INTER_LANCZOS4)
        ref_canvas[margin_y : R - margin_y, margin_x : R - margin_x] = crop_sharp
        ref_img = Image.fromarray(ref_canvas, mode="RGB")

        # Cas A déclenché sur un prompt totalement générique (aucun mot "samourai"/"chitine")
        fake_hit = SimpleNamespace(
            bbox=[170.0, 120.0, 172.0, 210.0],
            score=0.92,
            landmarks=[[220.0, 190.0], [292.0, 190.0], [256.0, 232.0], [226.0, 268.0], [286.0, 268.0]],
        )
        fake_hit_1024 = SimpleNamespace(
            bbox=[340.0, 240.0, 344.0, 420.0],
            score=0.92,
            landmarks=[[440.0, 380.0], [584.0, 380.0], [512.0, 464.0], [452.0, 536.0], [572.0, 536.0]],
        )

        # Sans mot-clé "samourai"/"hibou", Case A (détection visage) ET Case B (alignement frontal) doivent s'exécuter
        with mock.patch("face_restore.detect_face_bbox", side_effect=[fake_hit, fake_hit_1024, fake_hit_1024]), \
             mock.patch.object(pbr_highres_refiner, "propagate_clean_component_colors_3d") as prop_mock:
            meta = pbr_cartography.enhance_mesh_and_pbr_cartography(
                mesh,
                ref_img,
                prompt_context="portrait réaliste d'un pompier en veste de protection",
                flat_cartoon_single_hue=False,
            )

        prop_mock.assert_not_called()
        self.assertTrue(meta.get("character_face_projected"), meta)
        self.assertTrue(meta.get("high_iou_front_projected"), meta)
        self.assertGreaterEqual(float(meta.get("front_silhouette_iou", 0.0)), 0.80)
        self.assertTrue(meta.get("has_normalTexture"))

        out_rgb = np.asarray(mesh.visual.material.baseColorTexture.convert("RGB"), dtype=np.uint8)
        front_uv = np.zeros((h, w), dtype=bool)
        front_uv[20 : h - 20, int(0.08 * w) : int(0.42 * w)] = True
        t0, _ = _tenengrad_and_laplacian(blurry_tex, front_uv)
        t1, _ = _tenengrad_and_laplacian(out_rgb, front_uv)
        self.assertGreater(t1, t0 * 1.4)

    def test_adaptive_skin_hf_normal_mask_dampens_smooth_skin_preserves_hf_details(self) -> None:
        h, w = 256, 256
        rng = np.random.default_rng(7)
        rgb = np.zeros((h, w, 3), dtype=np.uint8)
        # 3 carnations humaines lisses avec léger grain capteur
        skin_tones = [(232, 184, 158), (195, 148, 118), (124, 82, 58)]
        w_third = w // 3
        for idx, (r0, g0, b0) in enumerate(skin_tones):
            x0, x1 = idx * w_third, (w if idx == 2 else (idx + 1) * w_third)
            noise = rng.normal(0.0, 1.2, (128, x1 - x0, 1))
            patch = np.clip(np.array([r0, g0, b0], dtype=np.float32) + noise, 0, 255).astype(np.uint8)
            rgb[0:128, x0:x1] = patch

        # Bas-gauche : tissage textile contrasté + mèches capillaires fines
        yy, xx = np.mgrid[128:256, 0:128]
        weave = 36.0 * np.sin(0.55 * xx) * np.cos(0.55 * yy)
        cloth = np.stack([125.0 + weave, 138.0 + weave, 165.0 + weave], axis=-1)
        rgb[128:256, 0:128] = np.clip(cloth, 0, 255).astype(np.uint8)

        # Bas-droite : bijoux dorés & gravure haute fréquence de masque (même gamme chroma chaude mais haut gradient!)
        yy2, xx2 = np.mgrid[128:256, 128:256]
        ridge = ((xx2 % 12) < 5).astype(np.float32)
        gold = np.stack([208.0 - 115.0 * ridge, 162.0 - 95.0 * ridge, 78.0 - 45.0 * ridge], axis=-1)
        rgb[128:256, 128:256] = np.clip(gold, 0, 255).astype(np.uint8)

        damp, stats = pbr_highres_refiner.compute_adaptive_skin_hf_normal_mask(rgb)
        skin_mean = float(damp[12:116, 12:w - 12].mean())
        cloth_mean = float(damp[140:244, 12:116].mean())
        gold_mean = float(damp[140:244, 140:244].mean())

        self.assertLess(skin_mean, 0.48, stats)
        self.assertGreater(cloth_mean, 0.85, stats)
        self.assertGreater(gold_mean, 0.68, stats)
        self.assertGreater(cloth_mean, skin_mean * 1.75)

        curv_uv = np.zeros((h, w), dtype=np.float32)
        seam_fade = np.ones((h, w), dtype=np.float32)
        valid_uv = np.ones((h, w), dtype=np.uint8)
        nrm_img, _, _ = pbr_cartography._synthesize_tangent_normal_texture(
            rgb, curv_uv, seam_fade, valid_uv > 0, normal_strength=0.025, soften_skin_relief=True
        )
        nrm_arr = np.asarray(nrm_img, dtype=np.float32)
        skin_dev = float(np.abs(nrm_arr[16:112, 16:w - 16, :2] - 128.0).mean())
        cloth_dev = float(np.abs(nrm_arr[140:244, 12:116, :2] - 128.0).mean())
        self.assertLess(skin_dev, 2.5)
        self.assertGreater(cloth_dev, skin_dev * 2.5)

    def test_case_b_partially_masked_bust_passes_and_3quarter_mismatch_skips(self) -> None:
        h, w = 512, 512
        uv_px_y, uv_px_x = np.mgrid[0:h, 0:w].astype(np.float32)
        # Buste + masque partiel (bandeau haut sombre, joues/lèvres/yeux & grille textile nets)
        front_clean = np.full((h, w, 3), 178, dtype=np.uint8)
        # Bandeau/masque supérieur avec gravure fine
        front_clean[80:200, 140:372] = (72, 78, 92)
        for xg in range(150, 365, 18):
            front_clean[90:190, xg : xg + 4] = (205, 195, 150)
        # Yeux & bouche réels nets visibles sous le bord du masque
        cv2.circle(front_clean, (205, 215), 14, (35, 30, 28), -1)
        cv2.circle(front_clean, (307, 215), 14, (35, 30, 28), -1)
        front_clean[265:288, 220:292] = (175, 78, 82)
        # Motif textile droit sur le buste (doit rester sans distorsion ni warping!)
        for yg in range(320, 460, 24):
            front_clean[yg : yg + 4, 110:402] = (48, 92, 148)

        # Modèle 3D carré simple couvrant UV [0.05..0.45, 0.05..0.95] sur face avant +Z
        verts = np.array(
            [
                [-0.5, -0.5, 0.0], [0.5, -0.5, 0.0], [0.5, 0.5, 0.0], [-0.5, 0.5, 0.0],
                [-0.5, -0.5, -0.1], [0.5, -0.5, -0.1], [0.5, 0.5, -0.1], [-0.5, 0.5, -0.1],
            ],
            dtype=np.float32,
        )
        faces = np.array([[0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6]], dtype=np.int32)
        uvs = np.array(
            [
                [0.05, 0.05], [0.45, 0.05], [0.45, 0.95], [0.05, 0.95],
                [0.55, 0.05], [0.95, 0.05], [0.95, 0.95], [0.55, 0.95],
            ],
            dtype=np.float32,
        )
        tex_blur = cv2.GaussianBlur(front_clean, (0, 0), 4.0)
        u0, u1 = int(0.05 * w), int(0.45 * w)
        v0, v1 = int(0.05 * h), int(0.95 * h)
        atlas = np.full((h, w, 3), 160, dtype=np.uint8)
        atlas[h - v1 : h - v0, u0:u1] = cv2.resize(tex_blur, (u1 - u0, v1 - v0), interpolation=cv2.INTER_AREA)

        # Eclairage directionnel réaliste sur la photo de référence (dégrade l_corr brut, pas struct_corr!)
        shade = np.linspace(0.62, 1.25, w, dtype=np.float32)[None, :, None]
        ref_lit = np.clip(front_clean.astype(np.float32) * shade, 0, 255).astype(np.uint8)
        R = 768
        ref_canvas = np.full((R, R, 3), 255, dtype=np.uint8)
        ref_canvas[64 : R - 64, 64 : R - 64] = cv2.resize(ref_lit, (R - 128, R - 128), interpolation=cv2.INTER_LANCZOS4)

        mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
        mesh.visual = trimesh.visual.TextureVisuals(uv=uvs, image=Image.fromarray(atlas, mode="RGB"))
        valid_uv = np.ones((h, w), dtype=bool)
        seam_fade = np.ones((h, w), dtype=np.float32)
        uv_px = np.stack([uv_px_x, uv_px_y], axis=-1)

        with mock.patch("face_restore.detect_face_bbox", return_value=None):
            out_tex, info = pbr_highres_refiner.apply_reference_guided_uv_refinement(
                mesh, atlas.copy(), valid_uv, seam_fade, uv_px, Image.fromarray(ref_canvas, mode="RGB"),
                prompt_context="bust portrait of a person wearing a half face mask",
            )
        self.assertTrue(info.get("high_iou_front_projected"), info)
        self.assertGreaterEqual(float(info.get("front_struct_corr", 0.0)), 0.30, info)
        front_mask = np.zeros((h, w), dtype=bool)
        front_mask[h - v1 + 20 : h - v0 - 20, u0 + 16 : u1 - 16] = True
        t_before, _ = _tenengrad_and_laplacian(atlas, front_mask)
        t_after, _ = _tenengrad_and_laplacian(out_tex, front_mask)
        self.assertGreater(t_after, t_before * 1.25)

        # Garde pose 3/4 tournée : motif interne complètement décalé horizontalement doit être rejeté
        wrong_pose = np.roll(front_clean, 140, axis=1)
        wrong_pose = cv2.GaussianBlur(255 - wrong_pose, (0, 0), 3.0)
        ref_wrong = np.full((R, R, 3), 255, dtype=np.uint8)
        ref_wrong[64 : R - 64, 64 : R - 64] = cv2.resize(wrong_pose, (R - 128, R - 128))
        with mock.patch("face_restore.detect_face_bbox", return_value=None):
            _, info_bad = pbr_highres_refiner.apply_reference_guided_uv_refinement(
                mesh, atlas.copy(), valid_uv, seam_fade, uv_px, Image.fromarray(ref_wrong, mode="RGB"),
            )
        self.assertTrue(info_bad.get("front_projection_skipped_pose_mismatch"), info_bad)

    def test_prompt_code_contains_no_hardcoded_species_locks(self) -> None:
        src = (SERVICES_DIR / "pbr_highres_refiner.py").read_text(encoding="utf-8")
        self.assertNotIn("is_samurai_a", src)
        self.assertNotIn("is_owl_b", src)


if __name__ == "__main__":
    unittest.main()
