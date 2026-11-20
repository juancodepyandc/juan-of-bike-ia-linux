"""Tests unitaires et mocks VRAM du Pilier 3 :
- 1536_cascade / STEPS=20 / decimation_target=650_000 / UV_CONE_DEG=72.0
- _decode_latent_lowmem (offload CPU avant decode_tex_slat & fill_holes)
- remesh=False par défaut + repli remesh=True (project>=0.92) sur maillage dégénéré (<1000 faces)
- verrou de haute courbure w_i = exp(-(H_i / H_p75)^2) dans _lisser_geometrie_post_remesh
- propagation framing_type (bust_portrait/head_closeup) & is_real_human dans aurora_3d_pipeline
"""
from __future__ import annotations

import inspect
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import torch
import trimesh
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVICES_DIR = REPO_ROOT / "application" / "python-services"
HUNYUAN_DIR = SERVICES_DIR / "aurora_hunyuan"
for _p in (str(REPO_ROOT), str(SERVICES_DIR), str(HUNYUAN_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import aurora_3d_pipeline as a3p  # noqa: E402
import aurora_trellis_wrapper as atw  # noqa: E402


class _FakeDeviceTensor:
    """Tenseur léger simulant device='cuda' -> .to('cpu') sans allocateur CUDA requis."""

    def __init__(self, arr: np.ndarray, device_type: str = "cuda") -> None:
        self._arr = np.array(arr, copy=True)
        self.device = types.SimpleNamespace(type=device_type)
        self.dtype = self._arr.dtype

    @property
    def shape(self):
        return self._arr.shape

    def detach(self) -> "_FakeDeviceTensor":
        return self

    def to(self, dev, non_blocking: bool = False) -> "_FakeDeviceTensor":
        dt = getattr(dev, "type", str(dev)).split(":")[0]
        return _FakeDeviceTensor(self._arr, device_type=dt)

    def cpu(self) -> "_FakeDeviceTensor":
        return self.to("cpu")

    def cuda(self, non_blocking: bool = False) -> "_FakeDeviceTensor":
        return self.to("cuda")

    def __getitem__(self, item):
        sub = self._arr[item]
        if isinstance(sub, np.ndarray):
            return _FakeDeviceTensor(sub, device_type=self.device.type)
        return sub


def _make_dense_plane_with_finger_tip() -> tuple[trimesh.Trimesh, np.ndarray, np.ndarray]:
    """Maillage test continu : plan bruité en marches d'escalier + doigt mince haute courbure en Z+."""
    n = 25
    xs = np.linspace(-0.35, 0.35, n)
    ys = np.linspace(-0.35, 0.35, n)
    gx, gy = np.meshgrid(xs, ys)
    r = np.hypot(gx, gy)
    # Bout de doigt mince (gaussienne très étroite R~0.025) vs ondulation escalier douce partout ailleurs
    staircase = 0.0055 * np.sin(36.0 * gx) * np.cos(36.0 * gy) * (r > 0.08)
    finger = 0.095 * np.exp(-(r ** 2) / (2.0 * (0.022 ** 2)))
    gz = staircase + finger
    verts = np.stack([gx.ravel(), gy.ravel(), gz.ravel()], axis=-1).astype(np.float64)
    faces = []
    for i in range(n - 1):
        for j in range(n - 1):
            v00 = i * n + j
            v10 = (i + 1) * n + j
            v01 = i * n + (j + 1)
            v11 = (i + 1) * n + (j + 1)
            faces.append([v00, v10, v11])
            faces.append([v00, v11, v01])
    faces_np = np.asarray(faces, dtype=np.int64)
    r_flat = r.ravel()
    tip_mask = r_flat <= 0.024
    plane_mask = r_flat >= 0.14
    return trimesh.Trimesh(vertices=verts, faces=faces_np, process=False), tip_mask, plane_mask


class TestPillar3HighResAndFraming(unittest.TestCase):
    """Vérifie les lois Pilier 3 sans lancer d'inférence TRELLIS.2 complète."""

    def test_trellis_wrapper_defaults_1536_cascade_steps20_decimation650k(self) -> None:
        self.assertEqual(os.environ.get("AURORA_TRELLIS2_QUALITY", "1536_cascade"), "1536_cascade")
        self.assertEqual(atw.QUALITY, "1536_cascade")
        self.assertEqual(atw.STEPS, 20)
        sig = inspect.signature(atw.generate_glb)
        self.assertEqual(sig.parameters["decimation_target"].default, 650_000)

    def test_decode_latent_lowmem_offloads_cpu_before_tex_decode_and_fill_holes(self) -> None:
        events: list[tuple[str, str]] = []

        class _FakeSparse:
            def __init__(self, n: int = 8) -> None:
                self.feats = _FakeDeviceTensor(np.ones((n, 4), dtype=np.float32), "cuda")
                self.coords = _FakeDeviceTensor(np.zeros((n, 4), dtype=np.int32), "cuda")
                self.shape = (1, 8)
                self.spatial_shape = (64, 64, 64)
                self.cleared = False

            def clear_spatial_cache(self) -> None:
                self.cleared = True

            def __iter__(self):
                yield self

        class _FakeMesh:
            def __init__(self) -> None:
                self.vertices = _FakeDeviceTensor(np.zeros((6, 3), dtype=np.float32), "cuda")
                self.faces = _FakeDeviceTensor(np.zeros((4, 3), dtype=np.int32), "cuda")

            def fill_holes(self) -> None:
                events.append(("fill_holes_tex_feats_dev", tex_vox.feats.device.type))
                events.append(("fill_holes_tex_lat_dev", tex_slat.feats.device.type))

        class _FakeDec:
            def __init__(self) -> None:
                self.low_vram = False
                self.cpu_called = False

            def cpu(self) -> None:
                self.cpu_called = True

        shape_slat = _FakeSparse()
        tex_slat = _FakeSparse()
        mesh_obj = _FakeMesh()
        tex_vox = _FakeSparse()
        shape_dec = _FakeDec()
        tex_dec = _FakeDec()

        class _FakeBasePipe:
            def __init__(self) -> None:
                self.low_vram = False
                self.models = {
                    "shape_slat_decoder": shape_dec,
                    "tex_slat_decoder": tex_dec,
                }
                self.pbr_attr_layout = {"base_color": slice(0, 3)}

            def to(self, *_a, **_k) -> None:
                pass

            def decode_shape_slat(self, s, res):
                return [mesh_obj], [s]

            def decode_tex_slat(self, t, subs):
                events.append(("tex_decode_shape_slat_dev", shape_slat.feats.device.type))
                events.append(("tex_decode_mesh_verts_dev", mesh_obj.vertices.device.type))
                events.append(("tex_decode_low_vram", str(tex_dec.low_vram)))
                return tex_vox

        fake_trellis_mod = types.ModuleType("trellis2")
        fake_pipelines = types.ModuleType("trellis2.pipelines")
        fake_pipelines.Trellis2ImageTo3DPipeline = types.SimpleNamespace(
            from_pretrained=lambda *_a, **_k: _FakeBasePipe()
        )
        fake_repr = types.ModuleType("trellis2.representations")

        class _FakeMWV:
            def __init__(self, vertices, faces, **kwargs) -> None:
                self.vertices = vertices
                self.faces = faces
                self.coords = kwargs["coords"]
                self.attrs = kwargs["attrs"]

        fake_repr.MeshWithVoxel = _FakeMWV

        orig_cache = atw._PIPE_CACHE
        try:
            atw._PIPE_CACHE = None
            with mock.patch.dict(
                sys.modules,
                {
                    "trellis2": fake_trellis_mod,
                    "trellis2.pipelines": fake_pipelines,
                    "trellis2.representations": fake_repr,
                },
            ), mock.patch.object(atw, "_sync_trellis_adapter"):
                pipe = atw._load_pipe()
                out = pipe.decode_latent(shape_slat, tex_slat, 1536)
        finally:
            atw._PIPE_CACHE = orig_cache

        ev_map = dict(events)
        self.assertEqual(ev_map["tex_decode_shape_slat_dev"], "cpu")
        self.assertEqual(ev_map["tex_decode_mesh_verts_dev"], "cpu")
        self.assertEqual(ev_map["tex_decode_low_vram"], "True")
        self.assertEqual(ev_map["fill_holes_tex_feats_dev"], "cpu")
        self.assertEqual(ev_map["fill_holes_tex_lat_dev"], "cpu")
        self.assertTrue(shape_dec.cpu_called)
        self.assertTrue(tex_dec.cpu_called)
        self.assertEqual(out[0].vertices.device.type, "cpu")
        self.assertEqual(out[0].attrs.device.type, "cpu")
        self.assertEqual(out[0].coords.device.type, "cpu")

    def test_generate_glb_unloads_all_models_then_remeshes_at_high_projection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            img_p = td_p / "hero.png"
            rgba = np.zeros((128, 128, 4), dtype=np.uint8)
            rgba[20:108, 28:100, :3] = (140, 120, 100)
            rgba[20:108, 28:100, 3] = 255
            Image.fromarray(rgba, mode="RGBA").save(img_p)

            call_order: list[str] = []

            class _TrackedMod:
                def __init__(self, name: str) -> None:
                    self.name = name

                def cpu(self) -> None:
                    call_order.append(f"cpu:{self.name}")

            class _FakePipe:
                low_vram = False

                def __init__(self) -> None:
                    self.models = {"m0": _TrackedMod("m0")}
                    self.image_cond_model = _TrackedMod("image_cond_model")
                    self.rembg_model = _TrackedMod("rembg_model")

                def run(self, *_a, **_k):
                    return [
                        types.SimpleNamespace(
                            vertices=np.array([[-0.3, -0.4, -0.25], [0.3, 0.4, 0.25]] * 400, dtype=np.float32),
                            faces=np.zeros((1400, 3), dtype=np.int32),
                            attrs=np.zeros((1400, 6), dtype=np.float32),
                            coords=np.zeros((1400, 3), dtype=np.int32),
                            layout={},
                            voxel_size=1.0 / 1536.0,
                            simplify=lambda *_a2, **_k2: None,
                        )
                    ]

            healthy_mesh = trimesh.creation.icosphere(subdivisions=3, radius=0.45)  # 1280 faces >= 1000
            healthy_mesh.visual = trimesh.visual.TextureVisuals(
                uv=np.zeros((len(healthy_mesh.vertices), 2), dtype=np.float32),
                material=trimesh.visual.material.PBRMaterial(
                    baseColorTexture=Image.new("RGB", (64, 64), (120, 120, 120))
                ),
            )
            degenerate_mesh = trimesh.creation.box(extents=[0.4, 0.4, 0.4])  # 12 faces < 1000

            to_glb_calls: list[dict] = []

            def fake_to_glb(**kwargs):
                call_order.append(f"to_glb:remesh={kwargs['remesh']}")
                to_glb_calls.append(kwargs)
                return healthy_mesh if kwargs["remesh"] else degenerate_mesh

            fake_ovoxel = types.SimpleNamespace(postprocess=types.SimpleNamespace(to_glb=fake_to_glb))
            env_patch = {
                "AURORA_PBR_CARTOGRAPHY": "0",
                "AURORA_TEXTURE_AUTOEXPOSE": "0",
                "AURORA_TRELLIS2_QUALITY": "1536_cascade",
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                os.environ.pop("AURORA_TRELLIS2_REMESH", None)
                os.environ.pop("AURORA_TRELLIS2_REMESH_PROJECT", None)
                os.environ.pop("AURORA_TRELLIS2_UV_CONE_DEG", None)
                with mock.patch.object(atw, "is_available", return_value=True), \
                     mock.patch.object(atw, "_load_pipe", return_value=_FakePipe()), \
                     mock.patch.dict(sys.modules, {"o_voxel": fake_ovoxel}):
                    out_glb = td_p / "out.glb"
                    res = atw.generate_glb(str(img_p), str(out_glb), texture_size=1024)

            self.assertTrue(res.get("ok"), res)
            # Tous les modèles déchargés AVANT le premier appel à to_glb
            first_glb_idx = call_order.index("to_glb:remesh=True")
            self.assertLess(call_order.index("cpu:m0"), first_glb_idx)
            self.assertLess(call_order.index("cpu:image_cond_model"), first_glb_idx)
            self.assertLess(call_order.index("cpu:rembg_model"), first_glb_idx)

            # Défaut actuel du wrapper pour un sujet non dessiné : remaillage d'emblée, projection 0,94,
            # cône UV de 90°, 650 000 faces. Le remaillage coupé laissait des milliers de bords ouverts et
            # des fissures noires aux coutures (§ 1.47 du document maître) ; il n'est plus que le repli.
            self.assertGreaterEqual(len(to_glb_calls), 1)
            self.assertIs(to_glb_calls[0]["remesh"], True)
            self.assertEqual(to_glb_calls[0]["decimation_target"], 650_000)
            self.assertAlmostEqual(to_glb_calls[0]["mesh_cluster_threshold_cone_half_angle_rad"], np.radians(90.0), places=5)
            self.assertGreaterEqual(float(to_glb_calls[0]["remesh_project"]), 0.92)

    def test_high_curvature_lock_protects_finger_tip_while_smoothing_staircase(self) -> None:
        mesh, tip_mask, plane_mask = _make_dense_plane_with_finger_tip()
        v_before = mesh.vertices.copy()
        plane_z_std_before = float(v_before[plane_mask, 2].std())

        applied = atw._lisser_geometrie_post_remesh(mesh, smooth_iters=55, max_delta=0.012, crease_deg=45.0)
        self.assertTrue(applied)

        v_after = np.asarray(mesh.vertices)
        disp = np.linalg.norm(v_after - v_before, axis=1)
        tip_disp_max = float(disp[tip_mask].max())
        plane_disp_mean = float(disp[plane_mask].mean())
        plane_z_std_after = float(v_after[plane_mask, 2].std())

        # Le sommet à haute courbure (doigt fin) reste verrouillé quasi exactement
        self.assertLess(tip_disp_max, 0.0022, f"tip_disp_max={tip_disp_max:.5f}")
        # La surface plane/escalier se lisse doucement et bouge nettement plus que la pointe
        self.assertLess(plane_z_std_after, plane_z_std_before * 0.75)
        self.assertGreater(plane_disp_mean, tip_disp_max * 1.5)

    def test_pipeline_framing_and_is_real_human_propagation(self) -> None:
        f_bust, h_bust = a3p.resolve_photo_framing_and_identity(
            {"framing_type": "bust_portrait", "visage_detecte": True},
            {"nature_sujet": "personne_reelle", "medium_origine": "photo_reelle"},
            "portrait de femme avec masque",
        )
        self.assertEqual(f_bust, "bust_portrait")
        self.assertTrue(h_bust)

        f_head, h_head = a3p.resolve_photo_framing_and_identity(
            {"plan_cadrage": "head_closeup", "is_real_human": True},
            {},
            "",
        )
        self.assertEqual(f_head, "head_closeup")
        self.assertTrue(h_head)

        f_cart, h_cart = a3p.resolve_photo_framing_and_identity(
            {"framing_type": "full_body"},
            {"nature_sujet": "personnage_cartoon_2d", "medium_origine": "dessin_2d_plat"},
            "personnage cartoon 2D",
        )
        self.assertEqual(f_cart, "full_body")
        self.assertFalse(h_cart)

        p_bust = a3p.enhance_flux_prompt(
            "portrait réaliste en buste", subject_kind="character", framing_type="bust_portrait"
        )
        self.assertIn("bust portrait framing", p_bust)
        self.assertNotIn("full body entirely visible", p_bust)

        p_head = a3p.enhance_flux_prompt(
            "gros plan tête et épaules", subject_kind="character", framing_type="head_closeup"
        )
        self.assertIn("close-up head and shoulders portrait framing", p_head)
        self.assertNotIn("full body entirely visible", p_head)

        # Le profil « précision maximale » est lu là où il est défini, pas recopié du texte source : ce test
        # comparait quatre lignes du pipeline à des valeurs périmées (remaillage coupé, projection 0,92).
        import profil_qualite_3d
        profil = profil_qualite_3d.PRECISION_MAXIMALE
        self.assertEqual(profil["AURORA_TRELLIS2_QUALITY"], "1536_cascade")
        self.assertEqual(profil["AURORA_TRELLIS2_STEPS"], "20")
        self.assertEqual(profil["AURORA_TRELLIS2_REMESH"], "1")
        self.assertEqual(profil["AURORA_TRELLIS2_REMESH_RES"], "768")
        self.assertGreaterEqual(float(profil["AURORA_TRELLIS2_REMESH_PROJECT"]), 0.92)


if __name__ == "__main__":
    unittest.main()
