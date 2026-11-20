"""Tests unitaires et d'intégration pour cartoon_2d_volumizer, universal_style_engine et aurora_trellis_wrapper."""
from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
import trimesh

ROOT = Path(__file__).resolve().parents[1]
SERVICES_DIR = ROOT / "application" / "python-services"
if str(SERVICES_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICES_DIR))
if str(SERVICES_DIR / "aurora_hunyuan") not in sys.path:
    sys.path.insert(0, str(SERVICES_DIR / "aurora_hunyuan"))

import cartoon_2d_volumizer as c2v  # noqa: E402
import glb_io  # noqa: E402
import universal_style_engine as use  # noqa: E402


def _make_synthetic_cartoon_rgba(size: int = 256) -> np.ndarray:
    """Construit un personnage 2D plat synthétique avec contour noir, ligne interne,
    oeil blanc avec pupille ronde sombre et grosse truffe sombre légitime."""
    rgba = np.zeros((size, size, 4), dtype=np.uint8)
    cy, cx = size // 2, size // 2
    yy, xx = np.mgrid[0:size, 0:size]
    dist_c = np.hypot(xx - cx, yy - cy)

    # Corps plat bleu/brun + contour noir externe 4 px
    body = dist_c <= 88.0
    outer_ink = (dist_c > 84.0) & body
    rgba[body, :3] = [65, 110, 185]
    rgba[body, 3] = 255
    rgba[outer_ink, :3] = [10, 10, 12]

    # Plage ventre clair séparée par un trait d'encre interne fin de 3 px
    belly = ((xx - cx) ** 2) / (46.0 ** 2) + ((yy - (cy + 20)) ** 2) / (52.0 ** 2) <= 1.0
    belly_edge = belly & (
        ((xx - cx) ** 2) / (42.5 ** 2) + ((yy - (cy + 20)) ** 2) / (48.5 ** 2) >= 1.0
    )
    rgba[belly, :3] = [215, 220, 232]
    rgba[belly_edge, :3] = [14, 14, 18]

    # Oeil blanc avec pupille ronde compacte sombre (rayon 6 px)
    eye = np.hypot(xx - (cx - 18), yy - (cy - 34)) <= 18.0
    pupil = np.hypot(xx - (cx - 18), yy - (cy - 34)) <= 6.0
    rgba[eye, :3] = [248, 248, 248]
    rgba[pupil, :3] = [15, 12, 16]

    # Grosse truffe sombre légitime épaisse (rayon 22 px)
    nose = np.hypot(xx - (cx + 28), yy - (cy - 22)) <= 22.0
    rgba[nose, :3] = [26, 20, 24]
    return rgba


def _make_shaded_3d_sphere_rgba(size: int = 256) -> np.ndarray:
    """Construit un rendu 3D ombré continu (aucun aplat, aucun encrage)."""
    rgba = np.zeros((size, size, 4), dtype=np.uint8)
    cy, cx, rad = size // 2, size // 2, 92.0
    yy, xx = np.mgrid[0:size, 0:size]
    dx = (xx - cx) / rad
    dy = -(yy - cy) / rad
    r2 = dx * dx + dy * dy
    inside = r2 <= 1.0
    nz = np.sqrt(np.maximum(0.0, 1.0 - r2))
    l_dir = np.array([-0.45, 0.55, 0.70], dtype=np.float32)
    l_dir /= float(np.linalg.norm(l_dir))
    ndotl = np.clip(dx * l_dir[0] + dy * l_dir[1] + nz * l_dir[2], 0.0, 1.0)
    spec = np.power(np.clip(nz, 0.0, 1.0), 18.0) * 0.35
    shade = 0.22 + 0.78 * ndotl + spec
    base = np.array([210.0, 145.0, 75.0], dtype=np.float32)
    rgb = np.clip(base[None, None, :] * shade[..., None], 0, 255).astype(np.uint8)
    rgba[inside, :3] = rgb[inside]
    rgba[inside, 3] = 255
    return rgba


def _build_test_glb(
    path: Path,
    *,
    tex_rgb: np.ndarray,
    invert_winding: bool = False,
    thin_z: float = 0.05,
    occ_strength: float = 0.75,
) -> Path:
    """Construit un GLB minimal conforme glTF 2.0 avec une boîte mince UV-mappée."""
    # Prisme fermé (8 sommets, 12 triangles)
    half_z = float(thin_z) * 0.5
    pos = np.array(
        [
            [-0.5, -0.5, -half_z],
            [0.5, -0.5, -half_z],
            [0.5, 0.5, -half_z],
            [-0.5, 0.5, -half_z],
            [-0.5, -0.5, half_z],
            [0.5, -0.5, half_z],
            [0.5, 0.5, half_z],
            [-0.5, 0.5, half_z],
        ],
        dtype=np.float32,
    )
    uv = np.array(
        [
            [0.15, 0.85],
            [0.85, 0.85],
            [0.85, 0.15],
            [0.15, 0.15],
            [0.15, 0.85],
            [0.85, 0.85],
            [0.85, 0.15],
            [0.15, 0.15],
        ],
        dtype=np.float32,
    )
    faces = np.array(
        [
            [4, 5, 6], [4, 6, 7],  # +Z front
            [0, 2, 1], [0, 3, 2],  # -Z back
            [0, 1, 5], [0, 5, 4],  # -Y bottom
            [2, 3, 7], [2, 7, 6],  # +Y top
            [1, 2, 6], [1, 6, 5],  # +X right
            [3, 0, 4], [3, 4, 7],  # -X left
        ],
        dtype=np.uint16,
    )
    if invert_winding:
        faces = faces[:, [0, 2, 1]]

    v0, v1, v2 = pos[faces[:, 0]], pos[faces[:, 1]], pos[faces[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    nrm = np.zeros_like(pos)
    for k in range(3):
        np.add.at(nrm, faces[:, k], fn)
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-8)

    buf_png = io.BytesIO()
    Image.fromarray(tex_rgb, mode="RGB").save(buf_png, format="PNG")
    png_bytes = buf_png.getvalue()

    orm_img = np.full_like(tex_rgb, 255)
    orm_img[..., 1] = 200
    orm_img[..., 2] = 0
    buf_orm = io.BytesIO()
    Image.fromarray(orm_img, mode="RGB").save(buf_orm, format="PNG")
    orm_bytes = buf_orm.getvalue()

    blob = bytearray()
    bvs = []

    def _add_bv(raw: bytes) -> int:
        while len(blob) % 4:
            blob.append(0)
        off = len(blob)
        blob.extend(raw)
        bvs.append({"buffer": 0, "byteOffset": off, "byteLength": len(raw)})
        return len(bvs) - 1

    bv_pos = _add_bv(pos.tobytes())
    bv_nrm = _add_bv(nrm.astype(np.float32).tobytes())
    bv_uv = _add_bv(uv.tobytes())
    bv_idx = _add_bv(faces.tobytes())
    bv_bct = _add_bv(png_bytes)
    bv_orm = _add_bv(orm_bytes)

    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [
            {
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2},
                        "indices": 3,
                        "material": 0,
                    }
                ]
            }
        ],
        "accessors": [
            {
                "bufferView": bv_pos,
                "componentType": 5126,
                "count": len(pos),
                "type": "VEC3",
                "min": pos.min(0).tolist(),
                "max": pos.max(0).tolist(),
            },
            {"bufferView": bv_nrm, "componentType": 5126, "count": len(nrm), "type": "VEC3"},
            {"bufferView": bv_uv, "componentType": 5126, "count": len(uv), "type": "VEC2"},
            {"bufferView": bv_idx, "componentType": 5123, "count": faces.size, "type": "SCALAR"},
        ],
        "images": [
            {"bufferView": bv_bct, "mimeType": "image/png"},
            {"bufferView": bv_orm, "mimeType": "image/png"},
        ],
        "textures": [{"source": 0}, {"source": 1}],
        "materials": [
            {
                "pbrMetallicRoughness": {
                    "baseColorTexture": {"index": 0},
                    "baseColorFactor": [1.0, 1.0, 1.0, 1.0],
                    "metallicRoughnessTexture": {"index": 1},
                    "metallicFactor": 1.0,
                    "roughnessFactor": 1.0,
                },
                "occlusionTexture": {"index": 1, "strength": float(occ_strength)},
                "doubleSided": False,
            }
        ],
        "bufferViews": bvs,
        "buffers": [{"byteLength": len(blob)}],
    }
    glb_io.save(str(path), doc, bytes(blob))
    return path


class TestCartoon2DVolumizer(unittest.TestCase):
    def test_detecter_aplat_cartoon_2d_distinguishes_cartoon_from_3d(self) -> None:
        cartoon = _make_synthetic_cartoon_rgba(256)
        res_c = c2v.detecter_aplat_cartoon_2d(cartoon)
        self.assertTrue(res_c["is_cartoon_2d"], msg=f"Cartoon non détecté: {res_c}")
        self.assertGreaterEqual(res_c["flat_fraction"], 0.48)

        sphere = _make_shaded_3d_sphere_rgba(256)
        res_s = c2v.detecter_aplat_cartoon_2d(sphere)
        self.assertFalse(res_s["is_cartoon_2d"], msg=f"Faux positif sur sphère 3D: {res_s}")

        blank = np.zeros((128, 128, 4), dtype=np.uint8)
        blank[24:104, 24:104] = [120, 160, 200, 255]
        res_b = c2v.detecter_aplat_cartoon_2d(blank)
        self.assertFalse(res_b["is_cartoon_2d"])

    def test_detecter_aplat_on_real_identity_anchors_if_present(self) -> None:
        zig_p = ROOT / ".aurora" / "identite" / "zig" / "ancre_1_d701fb2258.png"
        sharko_p = ROOT / ".aurora" / "identite" / "sharko" / "ancre_1_fb6db48c90.png"
        bowser_p = ROOT / ".aurora" / "identite" / "bowser" / "ancre_1_240600d9e7.png"
        if zig_p.is_file():
            self.assertTrue(
                c2v.detecter_aplat_cartoon_2d(Image.open(zig_p))["is_cartoon_2d"]
            )
        if sharko_p.is_file():
            self.assertTrue(
                c2v.detecter_aplat_cartoon_2d(Image.open(sharko_p))["is_cartoon_2d"]
            )
        if bowser_p.is_file():
            self.assertFalse(
                c2v.detecter_aplat_cartoon_2d(Image.open(bowser_p))["is_cartoon_2d"]
            )

    def test_supprimer_contours_encre_preserves_nose_and_pupil_removes_strokes(self) -> None:
        cartoon = _make_synthetic_cartoon_rgba(256)
        deink, creux = c2v.supprimer_contours_encre_2d(cartoon)
        self.assertEqual(deink.shape, cartoon.shape)
        self.assertEqual(creux.dtype, bool)
        self.assertTrue(creux.any())

        # Bordure externe (dist <= 3) ne doit plus être noire [10,10,12] mais bleue
        cx, cy = 128, 128
        outer_sample = deink[cy, cx + 86, :3]
        self.assertGreater(
            int(outer_sample[2]), 120, msg=f"Bordure externe restée sombre: {outer_sample}"
        )

        # Pupille sombre au centre de l'oeil préservée
        pupil_center = deink[cy - 34, cx - 18, :3]
        self.assertLess(
            int(pupil_center.max()), 45, msg=f"Pupille effacée à tort: {pupil_center}"
        )

        # Grosse truffe sombre préservée
        nose_center = deink[cy - 22, cx + 28, :3]
        self.assertLess(
            int(nose_center.max()), 45, msg=f"Grosse truffe effacée à tort: {nose_center}"
        )

    def test_gonfler_ombrage_lumo_3d_creates_smooth_relief_without_darkening(self) -> None:
        cartoon = _make_synthetic_cartoon_rgba(256)
        lumo = c2v.gonfler_ombrage_lumo_3d(cartoon, intensite_relief=0.42)
        self.assertIsInstance(lumo, Image.Image)
        self.assertEqual(lumo.mode, "RGBA")
        arr = np.asarray(lumo, dtype=np.uint8)

        # Le ventre plat uniforme [215, 220, 232] doit acquérir un gradient d'ombrage 3D continu
        yy, xx = np.mgrid[0:256, 0:256]
        belly_in = (((xx - 128) ** 2) / (34.0 ** 2) + ((yy - 148) ** 2) / (38.0 ** 2)) <= 1.0
        belly_vals = arr[belly_in, :3].astype(np.float32)
        self.assertGreater(float(belly_vals.std()), 3.0)
        # Plancher clarté : le bleu/ventre ne doit jamais devenir noir
        self.assertGreater(float(np.percentile(belly_vals.mean(axis=1), 5)), 150.0)

        # Le bord externe de 2 px doit avoir une transition alpha douce et RGB coloré (pas noir)
        fg = arr[..., 3] > 0
        dist = cv2.distanceTransform(fg.astype(np.uint8), cv2.DIST_L2, 5)
        rim = fg & (dist <= 1.5)
        self.assertGreater(float(arr[rim, :3].max(axis=1).mean()), 80.0)

    def test_reparer_texels_noirs_hors_grille_glb(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            tex = np.full((128, 128, 3), [60, 125, 215], dtype=np.uint8)
            # Creuser des trous noirs [0,0,0] au coeur et au bord des îlots UV [0.15..0.85]
            tex[28:54, 28:54] = [0, 0, 0]
            tex[80:96, 80:96] = [4, 3, 5]
            glb_p = _build_test_glb(
                td_p / "test_cartoon.glb",
                tex_rgb=tex,
                invert_winding=True,
                thin_z=0.04,
                occ_strength=0.75,
            )

            ref_bright = np.full((64, 64, 4), [60, 125, 215, 255], dtype=np.uint8)
            prev_galbe = os.environ.get("AURORA_GALBE_2D")
            os.environ["AURORA_GALBE_2D"] = "1"
            try:
                rep = c2v.reparer_texels_noirs_hors_grille_glb(glb_p, ref_rgba=ref_bright)
            finally:
                if prev_galbe is None:
                    os.environ.pop("AURORA_GALBE_2D", None)
                else:
                    os.environ["AURORA_GALBE_2D"] = prev_galbe

            self.assertTrue(rep["ok"])
            self.assertGreater(rep["repaired_black_texels"], 500)
            self.assertEqual(rep["black_texel_ratio_after"], 0.0)
            self.assertTrue(rep["flipped_winding"])
            self.assertTrue(rep["double_sided_set"])
            self.assertTrue(rep["occlusion_capped"])

            j, blob = glb_io.load(str(glb_p))
            mat = j["materials"][0]
            self.assertTrue(mat["doubleSided"])
            self.assertLessEqual(mat["occlusionTexture"]["strength"], 0.35)

            # Si l'image de référence est légitimement majoritairement noire (>= 25%), ne pas effacer le noir
            glb_dark_p = _build_test_glb(td_p / "test_dark.glb", tex_rgb=tex, thin_z=0.5)
            ref_dark = np.full((64, 64, 4), [5, 5, 5, 255], dtype=np.uint8)
            rep_dark = c2v.reparer_texels_noirs_hors_grille_glb(glb_dark_p, ref_rgba=ref_dark)
            self.assertTrue(rep_dark["ref_mostly_black"])
            self.assertEqual(rep_dark["repaired_black_texels"], 0)

    def test_universal_style_engine_disables_remesh_for_2d_styles(self) -> None:
        for style_id in ("cartoon_2d_flat", "anime_cel", "comic_manga_ink"):
            env = use.STYLE_PROFILES[style_id]["3d_env"]
            self.assertEqual(env["AURORA_TRELLIS2_REMESH"], "0", msg=style_id)
            self.assertEqual(env["AURORA_TRELLIS2_REMESH_PROJECT"], "1.0", msg=style_id)

    def test_trellis_wrapper_galbe_z_fallback_thickens_flat_card(self) -> None:
        import aurora_trellis_wrapper as atw

        # Construire une carte plate 2 mm [1.0, 1.0, 0.002] (comme l'ancien bug de Zig)
        box = trimesh.creation.box(extents=[1.0, 1.0, 0.002])
        box = box.subdivide().subdivide()
        min_e, mid_e, ratio_before = atw._mesh_min_mid_extents(box)
        self.assertLess(ratio_before, 0.01)

        applied = atw._appliquer_galbe_z_doux_glb(box)
        self.assertTrue(applied)
        _, _, ratio_after = atw._mesh_min_mid_extents(box)
        self.assertGreaterEqual(ratio_after, 0.22)

    def test_reparer_cartoon_mode_exposure_alignment_and_front_projection(self) -> None:
        # Sphère discrète (>= 120 sommets) avec UV frontales/dorsales séparées
        sph = trimesh.creation.icosphere(subdivisions=3, radius=0.45)
        f_centers_z = sph.vertices[sph.faces].mean(axis=1)[:, 2]
        front_mask = f_centers_z >= 0.0
        n_f = len(sph.faces)
        pos = sph.vertices[sph.faces.reshape(-1)].astype(np.float32)
        faces = np.arange(n_f * 3, dtype=np.uint16).reshape(-1, 3)

        # Normales sortantes
        v0, v1, v2 = pos[faces[:, 0]], pos[faces[:, 1]], pos[faces[:, 2]]
        fn = np.repeat(np.cross(v1 - v0, v2 - v0), 3, axis=0)
        nrm = fn / np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-8)

        # UV disjointes pour face ([0.10..0.42]) et dos ([0.58..0.90])
        u_norm = (pos[:, 0] + 0.45) / 0.90
        v_norm = 1.0 - (pos[:, 1] + 0.45) / 0.90  # glTF top-down
        is_front_v = np.repeat(front_mask, 3)
        uv = np.empty((len(pos), 2), dtype=np.float32)
        uv[is_front_v, 0] = 0.10 + 0.32 * u_norm[is_front_v]
        uv[~is_front_v, 0] = 0.58 + 0.32 * u_norm[~is_front_v]
        uv[:, 1] = 0.18 + 0.64 * v_norm

        # Texture volontairement sous-exposée (bleu très sombre comme en sortie brute TRELLIS)
        tex_dark_blue = np.full((256, 256, 3), [18, 42, 92], dtype=np.uint8)
        orm_img = np.full((256, 256, 3), [255, 200, 0], dtype=np.uint8)
        buf_png = io.BytesIO()
        Image.fromarray(tex_dark_blue, mode="RGB").save(buf_png, format="PNG")
        buf_orm = io.BytesIO()
        Image.fromarray(orm_img, mode="RGB").save(buf_orm, format="PNG")

        blob = bytearray()
        bvs = []

        def _add(raw: bytes) -> int:
            while len(blob) % 4:
                blob.append(0)
            off = len(blob)
            blob.extend(raw)
            bvs.append({"buffer": 0, "byteOffset": off, "byteLength": len(raw)})
            return len(bvs) - 1

        bv_p = _add(pos.tobytes())
        bv_n = _add(nrm.astype(np.float32).tobytes())
        bv_u = _add(uv.tobytes())
        bv_i = _add(faces.tobytes())
        bv_b = _add(buf_png.getvalue())
        bv_o = _add(buf_orm.getvalue())
        doc = {
            "asset": {"version": "2.0"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0}],
            "meshes": [{
                "primitives": [{
                    "attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2},
                    "indices": 3,
                    "material": 0,
                }]
            }],
            "accessors": [
                {"bufferView": bv_p, "componentType": 5126, "count": len(pos), "type": "VEC3",
                 "min": pos.min(0).tolist(), "max": pos.max(0).tolist()},
                {"bufferView": bv_n, "componentType": 5126, "count": len(pos), "type": "VEC3"},
                {"bufferView": bv_u, "componentType": 5126, "count": len(pos), "type": "VEC2"},
                {"bufferView": bv_i, "componentType": 5123, "count": faces.size, "type": "SCALAR"},
            ],
            "images": [
                {"bufferView": bv_b, "mimeType": "image/png"},
                {"bufferView": bv_o, "mimeType": "image/png"},
            ],
            "textures": [{"source": 0}, {"source": 1}],
            "materials": [{
                "pbrMetallicRoughness": {
                    "baseColorTexture": {"index": 0},
                    "metallicRoughnessTexture": {"index": 1},
                },
                "occlusionTexture": {"index": 1, "strength": 0.65},
                "doubleSided": False,
            }],
            "bufferViews": bvs,
            "buffers": [{"byteLength": len(blob)}],
        }

        with tempfile.TemporaryDirectory() as td:
            glb_p = Path(td) / "sph_underexposed.glb"
            glb_io.save(str(glb_p), doc, bytes(blob))
            ref_cartoon = _make_synthetic_cartoon_rgba(256)
            rep = c2v.reparer_texels_noirs_hors_grille_glb(
                glb_p, ref_rgba=ref_cartoon, cartoon_mode=True
            )
            self.assertTrue(rep["ok"])
            self.assertTrue(rep["exposure_aligned"], msg=f"Exposition non alignée: {rep}")
            self.assertGreaterEqual(rep["sil_iou"], 0.85, msg=f"IoU silhouette insuffisant: {rep}")
            self.assertTrue(rep["front_projected"], msg=f"Projection frontale absente: {rep}")

            j2, b2 = glb_io.load(str(glb_p))
            out_tex = np.asarray(
                Image.open(io.BytesIO(glb_io.image_bytes(j2, b2, 0))).convert("RGB")
            )
            # Dos (x ~ [165..215]) éclairci en bleu (pas de ventre blanc projeté derrière)
            back_patch = out_tex[110:150, 170:210].astype(np.float32)
            self.assertGreater(float(back_patch[..., 2].mean()), 135.0)
            self.assertLess(float(back_patch[..., 0].mean()), 90.0)
            # Face (x ~ [40..90], bas = ventre clair) contient les détails lumineux projetés
            front_patch = out_tex[100:180, 40:95].astype(np.float32)
            self.assertGreater(float(front_patch.mean(axis=2).max()), 190.0)

    def test_reparer_3d_kdtree_strips_phantom_alpha_orm_and_profile_yaw(self) -> None:
        # Ellipsoïde allongé en Z (profil vu selon ±X, largeur X étroite) avec deux îlots UV proches en 2D mais distants en 3D
        sph = trimesh.creation.icosphere(subdivisions=3, radius=0.42)
        verts = sph.vertices.copy()
        verts[:, 0] *= 0.35  # profil fin en X, rond en Y-Z
        f_cx = verts[sph.faces].mean(axis=1)[:, 0]
        left_mask = f_cx < 0.0
        pos = verts[sph.faces.reshape(-1)].astype(np.float32)
        faces = np.arange(len(sph.faces) * 3, dtype=np.uint16).reshape(-1, 3)

        v0, v1, v2 = pos[faces[:, 0]], pos[faces[:, 1]], pos[faces[:, 2]]
        fn = np.repeat(np.cross(v1 - v0, v2 - v0), 3, axis=0)
        nrm = fn / np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-8)

        # En 2D UV, on place l'îlot gauche ([0.10..0.44]) tout près de l'îlot droit ([0.47..0.81])
        u_norm = (pos[:, 2] + 0.42) / 0.84
        v_norm = 1.0 - (pos[:, 1] + 0.42) / 0.84
        is_left = np.repeat(left_mask, 3)
        uv = np.empty((len(pos), 2), dtype=np.float32)
        uv[is_left, 0] = 0.08 + 0.34 * u_norm[is_left]
        uv[~is_left, 0] = 0.56 + 0.34 * u_norm[~is_left]
        uv[:, 1] = 0.16 + 0.68 * v_norm

        # Texture RGBA avec alpha fantôme = 0 sur 40%, trous noirs sur l'îlot droit (x > 0), et îlot gauche bleu
        tex_rgba = np.zeros((256, 256, 4), dtype=np.uint8)
        tex_rgba[:, :120, :3] = [40, 120, 220]   # flanc gauche bleu
        tex_rgba[:, 120:, :3] = [210, 125, 30]   # flanc droit orange
        # Trou noir au bord gauche de l'îlot droit (juste à droite de la zone bleue en UV 2D !)
        tex_rgba[80:160, 130:175, :3] = [0, 0, 0]
        tex_rgba[..., 3] = 255
        tex_rgba[40:180, 40:180, 3] = 0  # alpha=0 illégitime malgré alphaMode=OPAQUE

        orm_bad = np.full((256, 256, 3), [255, 80, 240], dtype=np.uint8)  # métallique 240!
        buf_png = io.BytesIO()
        Image.fromarray(tex_rgba, mode="RGBA").save(buf_png, format="PNG")
        buf_orm = io.BytesIO()
        Image.fromarray(orm_bad, mode="RGB").save(buf_orm, format="PNG")

        blob = bytearray()
        bvs = []

        def _add(raw: bytes) -> int:
            while len(blob) % 4:
                blob.append(0)
            off = len(blob)
            blob.extend(raw)
            bvs.append({"buffer": 0, "byteOffset": off, "byteLength": len(raw)})
            return len(bvs) - 1

        bv_p = _add(pos.tobytes())
        bv_n = _add(nrm.astype(np.float32).tobytes())
        bv_u = _add(uv.tobytes())
        bv_i = _add(faces.tobytes())
        bv_b = _add(buf_png.getvalue())
        bv_o = _add(buf_orm.getvalue())
        doc = {
            "asset": {"version": "2.0"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0}],
            "meshes": [{
                "primitives": [{
                    "attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2},
                    "indices": 3,
                    "material": 0,
                }]
            }],
            "accessors": [
                {"bufferView": bv_p, "componentType": 5126, "count": len(pos), "type": "VEC3",
                 "min": pos.min(0).tolist(), "max": pos.max(0).tolist()},
                {"bufferView": bv_n, "componentType": 5126, "count": len(pos), "type": "VEC3"},
                {"bufferView": bv_u, "componentType": 5126, "count": len(pos), "type": "VEC2"},
                {"bufferView": bv_i, "componentType": 5123, "count": faces.size, "type": "SCALAR"},
            ],
            "images": [
                {"bufferView": bv_b, "mimeType": "image/png"},
                {"bufferView": bv_o, "mimeType": "image/png"},
            ],
            "textures": [{"source": 0}, {"source": 1}],
            "materials": [{
                "pbrMetallicRoughness": {
                    "baseColorTexture": {"index": 0},
                    "metallicRoughnessTexture": {"index": 1},
                },
                "alphaMode": "OPAQUE",
                "doubleSided": True,
            }],
            "bufferViews": bvs,
            "buffers": [{"byteLength": len(blob)}],
        }

        with tempfile.TemporaryDirectory() as td:
            glb_p = Path(td) / "profile_yaw.glb"
            glb_io.save(str(glb_p), doc, bytes(blob))
            ref_cartoon = _make_synthetic_cartoon_rgba(256)
            rep = c2v.reparer_texels_noirs_hors_grille_glb(
                glb_p, ref_rgba=ref_cartoon, cartoon_mode=True
            )
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["black_texel_ratio_after"], 0.0)
            self.assertTrue(rep["orm_cartoon_sanitized"])
            self.assertTrue(rep["front_projected"])
            self.assertGreaterEqual(rep["sil_iou"], 0.80)

            j2, b2 = glb_io.load(str(glb_p))
            img_bct = Image.open(io.BytesIO(glb_io.image_bytes(j2, b2, 0)))
            self.assertEqual(img_bct.mode, "RGB", msg="Alpha fantôme OPAQUE non supprimé")
            img_orm = np.asarray(Image.open(io.BytesIO(glb_io.image_bytes(j2, b2, 1))).convert("RGB"))
            self.assertEqual(int(img_orm[..., 2].max()), 0)
            self.assertGreaterEqual(int(img_orm[..., 1].min()), 175)


if __name__ == "__main__":
    unittest.main()
