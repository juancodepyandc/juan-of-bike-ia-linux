"""Tests unitaires et d'intégration pour anatomie_vues_3d, aurora_trellis_wrapper et aurora_3d_pipeline."""
from __future__ import annotations

import io
import json
import sys
import types
from pathlib import Path

import numpy as np
import pytest
import trimesh
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[1]
PY_SERVICES = REPO_ROOT / "application" / "python-services"
TRELLIS_DIR = PY_SERVICES / "aurora_hunyuan"
for p in (str(PY_SERVICES), str(TRELLIS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import anatomie_vues_3d as av3d  # noqa: E402
import aurora_3d_pipeline as pipe  # noqa: E402


def _make_2d_cartoon_profile_anchor(path: Path, *, bg_alpha: int = 0) -> Path:
    im = Image.new("RGBA", (320, 320), (0, 0, 0, bg_alpha))
    d = ImageDraw.Draw(im)
    # Corps aplat brun avec contours noirs nets (aplat 2D détectable)
    d.ellipse([70, 50, 210, 270], fill=(150, 88, 34, 255), outline=(12, 12, 14, 255), width=5)
    d.ellipse([190, 95, 290, 155], fill=(28, 22, 24, 255), outline=(12, 12, 14, 255), width=4)
    d.ellipse([135, 80, 175, 118], fill=(248, 248, 248, 255), outline=(12, 12, 14, 255), width=4)
    d.ellipse([150, 94, 162, 106], fill=(15, 12, 16, 255))
    d.ellipse([110, 185, 175, 255], fill=(205, 168, 120, 255), outline=(12, 12, 14, 255), width=4)
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, format="PNG")
    return path


def _make_3d_shaded_character_png(path: Path, *, size: tuple[int, int] = (512, 640), with_alpha: bool = False) -> Path:
    w, h = size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx = w * 0.50
    head = np.hypot((xx - cx) / (w * 0.16), (yy - h * 0.24) / (h * 0.14)) <= 1.0
    torso = np.hypot((xx - cx) / (w * 0.22), (yy - h * 0.55) / (h * 0.22)) <= 1.0
    arm_l = np.hypot((xx - (cx - w * 0.26)) / (w * 0.06), (yy - h * 0.56) / (h * 0.16)) <= 1.0
    arm_r = np.hypot((xx - (cx + w * 0.26)) / (w * 0.06), (yy - h * 0.56) / (h * 0.16)) <= 1.0
    leg_l = np.hypot((xx - (cx - w * 0.10)) / (w * 0.07), (yy - h * 0.80) / (h * 0.12)) <= 1.0
    leg_r = np.hypot((xx - (cx + w * 0.10)) / (w * 0.07), (yy - h * 0.80) / (h * 0.12)) <= 1.0
    fg = head | torso | arm_l | arm_r | leg_l | leg_r

    nx = np.clip((xx - cx) / (w * 0.25), -1.0, 1.0)
    ny = np.clip((yy - h * 0.50) / (h * 0.38), -1.0, 1.0)
    nz = np.sqrt(np.maximum(0.05, 1.0 - np.clip(nx * nx + ny * ny, 0.0, 0.94)))
    dot = np.clip(-0.45 * nx - 0.50 * ny + 0.72 * nz, 0.18, 1.0)
    spec = (dot ** 7) * 55.0

    rgb = np.full((h, w, 3), 255, dtype=np.uint8)
    fg_rgb = np.zeros((h, w, 3), dtype=np.uint8)
    fg_rgb[..., 0] = np.clip(dot * 85.0 + spec, 0, 255).astype(np.uint8)
    fg_rgb[..., 1] = np.clip(dot * 120.0 + spec, 0, 255).astype(np.uint8)
    fg_rgb[..., 2] = np.clip(dot * 195.0 + spec, 0, 255).astype(np.uint8)
    rgb[fg] = fg_rgb[fg]

    # Yeux blancs fermés à l'intérieur du crâne (ne doivent pas devenir transparents)
    eye_l = np.hypot(xx - (cx - w * 0.05), yy - h * 0.22) <= w * 0.028
    eye_r = np.hypot(xx - (cx + w * 0.05), yy - h * 0.22) <= w * 0.028
    rgb[eye_l | eye_r] = [250, 250, 252]

    path.parent.mkdir(parents=True, exist_ok=True)
    if with_alpha:
        rgba = np.zeros((h, w, 4), dtype=np.uint8)
        rgba[fg, :3] = rgb[fg]
        rgba[fg, 3] = 255
        Image.fromarray(rgba, mode="RGBA").save(path, format="PNG")
    else:
        Image.fromarray(rgb, mode="RGB").save(path, format="PNG")
    return path


def test_analyser_anatomie_normalizes_and_unloads_ollama(tmp_path: Path, monkeypatch):
    import vlm_judge

    a1 = _make_2d_cartoon_profile_anchor(tmp_path / "a1.png", bg_alpha=0)
    a2 = _make_2d_cartoon_profile_anchor(tmp_path / "a2.png", bg_alpha=0)

    seen_imgs: list[str] = []
    unload_calls: list[dict] = []

    def fake_ask_vlm(images, question, schema_hint="", model=None, timeout=120):
        seen_imgs.extend(images)
        # Vérifier que chaque image envoyée au VLM a été aplatie sur fond blanc RGB
        for p in images:
            im = Image.open(p)
            assert im.mode == "RGB"
            assert im.getpixel((0, 0)) == (255, 255, 255)
        return {
            "est_cartoon_2d_plat": "true",
            "angle_vue_ancre": "side profile",
            "pose_non_canonique_ou_triche_2d": True,
            "vetements_presents": False,
            "symetrie_bilaterale": True,
            "morphologie_espece_en": "slim cartoon canine with reddish-brown fur, beige belly, no clothing",
            "tete_face_canonique_en": "large black nose pointing straight forward (+Z), closed smile, 2 white eyes",
            "torse_3d_en": "rounded 3D cylindrical torso with depth >= 0.65x width",
            "appendices_medians_dos_en": "dark brown dorsal mane along spine (-Z) and centered tail, hidden behind torso in front 0 deg",
            "bras_gauche_droite_apose_en": "two thin arms lowered at 38 degrees A-pose",
            "jambes_gauche_droite_en": "two short legs pointing forward (+Z)",
        }

    class FakeResp:
        def __init__(self, payload: bytes):
            self._payload = payload

        def read(self):
            return self._payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=10):
        url = req if isinstance(req, str) else req.full_url
        if url.endswith("/api/ps"):
            models = [] if unload_calls else [{"name": "qwen3-vl:8b"}]
            return FakeResp(json.dumps({"models": models}).encode("utf-8"))
        if url.endswith("/api/generate"):
            body = json.loads(req.data.decode("utf-8"))
            unload_calls.append(body)
            return FakeResp(b'{"done": true}')
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(vlm_judge, "ask_vlm", fake_ask_vlm)
    monkeypatch.setattr(av3d.urllib.request, "urlopen", fake_urlopen)

    anat = av3d.analyser_anatomie_et_vue_sujet(
        [str(a1), str(a2)], nom="TestBeast", nature="character", work_dir=tmp_path / "vlm_cache"
    )
    assert len(seen_imgs) == 2
    assert anat["est_cartoon_2d_plat"] is True
    assert anat["angle_vue_ancre"] == "profil"
    assert anat["pose_non_canonique_ou_triche_2d"] is True
    assert anat["vetements_presents"] is False
    assert anat["a_appendice_dorsal_saillant"] is True
    assert anat["necessite_normalisation_3d"] is True
    assert unload_calls == [{"model": "qwen3-vl:8b", "keep_alive": 0}]


def test_synthetiser_face_3d_canonique_5_criteria_retry_and_cutout(tmp_path: Path, monkeypatch):
    import flux_reference_synth
    import vlm_judge

    a1 = _make_2d_cartoon_profile_anchor(tmp_path / "a1.png")
    a2 = _make_2d_cartoon_profile_anchor(tmp_path / "a2.png")

    monkeypatch.setattr(av3d, "assurer_comfyui", lambda **k: True)
    monkeypatch.setattr(av3d, "decharger_ollama_vram", lambda **k: 1)
    monkeypatch.setattr(av3d, "liberer_comfyui_vram", lambda **k: True)

    # Évite d'invoquer un modèle rembg ONNX complet dans le test unitaire
    monkeypatch.setattr(
        av3d,
        "_extract_rgba_cutout",
        lambda im: np.asarray(
            Image.open(_make_3d_shaded_character_png(tmp_path / "_tmp_cut.png", with_alpha=True)).convert("RGBA"),
            dtype=np.uint8,
        ),
    )

    synth_calls: list[dict] = []

    def fake_synth(prompt, run_id, *, output_dir, **kwargs):
        synth_calls.append({"prompt": prompt, "run_id": run_id, **kwargs})
        out = Path(output_dir) / f"{run_id}_reference.png"
        _make_3d_shaded_character_png(out, size=(1024, 1280), with_alpha=False)
        return {"ok": True, "reference_path": str(out)}

    monkeypatch.setattr(flux_reference_synth, "synth", fake_synth)

    vlm_attempts: list[int] = []

    def fake_vlm(images, question, schema_hint="", model=None, timeout=120):
        idx = len(vlm_attempts)
        vlm_attempts.append(idx)
        if idx == 0:
            return {
                "meme_personnage": False,
                "vraie_vue_de_face_0_deg": False,
                "deux_bras_apose_separes": False,
                "pas_appendice_dorsal_sur_flanc": True,
                "volume_3d_plein_corps_entier": True,
                "corrections_en": [
                    "Turn muzzle forward toward camera",
                    "Lower arms to A-pose",
                    "Left arm should be raised overhead in V-shape",
                    "Dorsal fin absent (correct)",
                ],
            }
        return {
            "meme_personnage": True,
            "vraie_vue_de_face_0_deg": True,
            "deux_bras_apose_separes": True,
            "pas_appendice_dorsal_sur_flanc": True,
            "volume_3d_plein_corps_entier": True,
            "corrections_en": [],
        }

    monkeypatch.setattr(vlm_judge, "ask_vlm", fake_vlm)

    anatomie = {
        "est_cartoon_2d_plat": True,
        "angle_vue_ancre": "profil",
        "pose_non_canonique_ou_triche_2d": True,
        "morphologie_espece_en": "blue shark with pale belly, no clothing",
        "tete_face_canonique_en": "rounded shark snout pointing straight forward (+Z), 2 yellow eyes, closed smile",
        "torse_3d_en": "thick rounded volumetric torso",
        "appendices_medians_dos_en": "shark dorsal fin centered on spine (X=0, -Z), hidden behind torso in front 0 deg",
        "bras_gauche_droite_apose_en": "two arms lowered at 38 degrees A-pose",
        "jambes_gauche_droite_en": "two legs standing flat",
        "vetements_presents": False,
        "a_appendice_dorsal_saillant": True,
        "symetrie_bilaterale": True,
    }

    res = av3d.synthetiser_face_3d_canonique([str(a1), str(a2)], anatomie, tmp_path / "out", "subj0")
    assert res["ok"] is True
    assert len(synth_calls) == 2
    assert synth_calls[0]["seed"] == 137
    assert synth_calls[1]["seed"] == 137 + 7919
    assert synth_calls[0]["width"] == 896 and synth_calls[0]["height"] == 1024
    assert synth_calls[0]["steps"] == 16
    assert synth_calls[0]["reference_megapixels"] == 0.75
    assert synth_calls[0]["reference_images"] == [str(a1), str(a2)]
    assert "no clothing" not in synth_calls[0]["prompt"].lower()
    assert "shorts" in synth_calls[0]["negative_prompt"].lower()
    assert "fuzzy plush teddy bear texture" in synth_calls[0]["negative_prompt"].lower()
    assert "Turn muzzle forward toward camera" in synth_calls[1]["prompt"]
    # Anti-contradiction : ne réinjecte ni "raised overhead in V-shape" ni "(correct)" mais préserve TOUJOURS les couleurs/morphologie d'anatomie
    assert "raised overhead in v-shape" not in synth_calls[1]["prompt"].lower()
    assert "(correct)" not in synth_calls[1]["prompt"].lower()
    assert "blue shark with pale belly" in synth_calls[1]["prompt"].lower()

    face_im = Image.open(res["face_3d_png"])
    assert face_im.mode == "RGBA"
    assert face_im.size == (1024, 1024)
    # Vérifier la marge ~8 % (bbox contenu dans [72..952])
    assert res["bbox"][0] >= 70 and res["bbox"][1] >= 70
    assert res["bbox"][2] <= 954 and res["bbox"][3] <= 954


def test_generer_multivues_anatomiques_rejects_back_eyes_and_enriches_dorsal_fin(tmp_path: Path, monkeypatch):
    import flux_reference_synth
    import mvadapter_multiview
    import vlm_judge

    a1 = _make_2d_cartoon_profile_anchor(tmp_path / "a1.png")
    face_png = _make_3d_shaded_character_png(tmp_path / "subj_face_3d.png", size=(1024, 1024), with_alpha=True)
    y_range_face = av3d._measure_alpha_y_range(face_png)

    monkeypatch.setattr(av3d, "decharger_ollama_vram", lambda **k: 0)
    monkeypatch.setattr(av3d, "liberer_comfyui_vram", lambda **k: True)
    monkeypatch.setattr(av3d, "assurer_comfyui", lambda **k: True)
    monkeypatch.setattr(av3d, "attendre_vram_libre", lambda **k: 1200)
    monkeypatch.setattr(
        av3d,
        "_extract_rgba_cutout",
        lambda im: np.asarray(
            Image.open(_make_3d_shaded_character_png(tmp_path / "_cut_mv.png", size=(768, 768), with_alpha=True)).convert("RGBA"),
            dtype=np.uint8,
        ),
    )

    def fake_mv_generate(front_png, out_dir, stem, text="", pose_desc="", pick=None, **kwargs):
        assert pick == [2, 3, 4]
        assert "A-pose" in pose_desc
        outs = []
        for slot in (2, 3, 4):
            p = Path(out_dir) / f"{stem}_v{slot}.png"
            _make_3d_shaded_character_png(p, size=(768, 768), with_alpha=True)
            outs.append(str(p))
        return {"ok": True, "views": outs, "azimuths": [90, 180, 270]}

    monkeypatch.setattr(mvadapter_multiview, "generate", fake_mv_generate)

    flux_calls: list[dict] = []

    def fake_flux_synth(prompt, run_id, *, output_dir, **kwargs):
        flux_calls.append({"run_id": run_id, "prompt": prompt, **kwargs})
        out = Path(output_dir) / f"{run_id}_reference.png"
        _make_3d_shaded_character_png(out, size=(1024, 1024), with_alpha=False)
        return {"ok": True, "reference_path": str(out)}

    monkeypatch.setattr(flux_reference_synth, "synth", fake_flux_synth)

    def fake_ask_vlm(images, question, schema_hint="", model=None, timeout=120):
        img0 = Path(images[0]).name
        # Les vues MV-Adapter initiales ont un aileron manquant sur profil et des yeux dans le dos
        if "_flux_" not in img0:
            if "dos_180" in img0:
                return {
                    "est_vue_dos_180": True,
                    "pas_de_visage_ou_yeux_dans_le_dos": False,
                    "meme_personnage_et_pose": True,
                    "appendice_dorsal_conforme": False,
                    "raison": "eyes hallucinated on back of head",
                }
            return {
                "est_vue_profil": True,
                "volume_torse_museau_epais": False,
                "meme_personnage_et_pose": True,
                "appendice_dorsal_present": False,
                "raison": "missing dorsal fin on profile",
            }
        # Les vues enrichies par FLUX réussissent
        if "dos_180" in img0:
            return {
                "est_vue_dos_180": True,
                "pas_de_visage_ou_yeux_dans_le_dos": True,
                "meme_personnage_et_pose": True,
                "appendice_dorsal_conforme": True,
                "raison": "clean back with centered dorsal fin",
            }
        return {
            "est_vue_profil": True,
            "volume_torse_museau_epais": True,
            "meme_personnage_et_pose": True,
            "appendice_dorsal_present": True,
            "raison": "thick 3D profile with protruding dorsal fin",
        }

    monkeypatch.setattr(vlm_judge, "ask_vlm", fake_ask_vlm)

    anatomie = {
        "est_cartoon_2d_plat": True,
        "angle_vue_ancre": "trois_quarts",
        "pose_non_canonique_ou_triche_2d": True,
        "morphologie_espece_en": "blue shark with pale grey belly",
        "appendices_medians_dos_en": "sharp blue dorsal fin centered along spine (-Z)",
        "torse_3d_en": "deep rounded torso",
        "bras_gauche_droite_apose_en": "two arms in A-pose",
        "jambes_gauche_droite_en": "two legs",
        "vetements_presents": False,
        "a_appendice_dorsal_saillant": True,
        "symetrie_bilaterale": True,
    }

    res = av3d.generer_multivues_anatomiques_3d(
        str(face_png), [str(a1)], anatomie, tmp_path / "mv_out", "shark", face_y_range=y_range_face
    )
    assert res["ok"] is True
    assert len(res["extra_views"]) == 3
    # FLUX doit avoir enrichi profil_90 et dos_180 (profil_270 déduit par symétrie miroir)
    assert any("profil_90" in c["run_id"] for c in flux_calls)
    assert any("dos_180" in c["run_id"] for c in flux_calls)
    assert all(c["reference_images"] == [str(face_png), str(a1)] for c in flux_calls)
    assert all(
        c["width"] == 896 and c["height"] == 896 and c["steps"] == 16 and c["reference_megapixels"] == 0.75
        for c in flux_calls
    )

    # Alignement vertical exact sur face_3d_png
    for vp in res["extra_views"]:
        yr = av3d._measure_alpha_y_range(vp)
        assert yr is not None and y_range_face is not None
        assert abs((yr[1] - yr[0]) - (y_range_face[1] - y_range_face[0])) <= 4


def test_trellis_wrapper_disables_lumo_and_galbe_when_3d_or_multiview(tmp_path: Path, monkeypatch):
    import aurora_trellis_wrapper as atw
    import cartoon_2d_volumizer as c2v

    face_p = _make_3d_shaded_character_png(tmp_path / "face_3d.png", size=(256, 256), with_alpha=True)
    side_p = _make_3d_shaded_character_png(tmp_path / "side_v2.png", size=(256, 256), with_alpha=True)

    # Même si AURORA_GALBE_2D=1 est dans l'env, Lumo 2D et _appliquer_galbe_z_doux_glb ne doivent pas s'appliquer
    monkeypatch.setenv("AURORA_GALBE_2D", "1")
    monkeypatch.setenv("AURORA_PBR_CARTOGRAPHY", "0")
    monkeypatch.setenv("AURORA_TEXTURE_AUTOEXPOSE", "0")

    def fail_if_called(*args, **kwargs):
        raise AssertionError("Lumo 2D / galbe Z / front UV projection ne doivent pas être appelés !")

    monkeypatch.setattr(c2v, "gonfler_ombrage_lumo_3d", fail_if_called)
    monkeypatch.setattr(c2v, "construire_shape_image_lumo_3d", fail_if_called)
    monkeypatch.setattr(c2v, "_align_and_project_cartoon_front_uv", fail_if_called)
    monkeypatch.setattr(atw, "_appliquer_galbe_z_doux_glb", fail_if_called)
    monkeypatch.setattr(atw, "is_available", lambda: True)

    seen_run_calls: list[dict] = []

    class FakePipe:
        low_vram = False
        rembg_model = None
        models = {}

        def run(self, run_input, **kwargs):
            seen_run_calls.append({"run_input": run_input, "shape_image": kwargs.get("shape_image")})
            m = types.SimpleNamespace(
                vertices=np.array([[-0.3, -0.4, -0.25], [0.3, 0.4, 0.25]] * 4, dtype=np.float32),
                faces=np.zeros((10, 3), dtype=np.int32),
                attrs=np.zeros((10, 6), dtype=np.float32),
                coords=np.zeros((10, 3), dtype=np.int32),
                layout={},
                voxel_size=0.01,
                simplify=lambda *a, **k: None,
            )
            return [m]

    monkeypatch.setattr(atw, "_load_pipe", lambda **k: FakePipe())

    box = trimesh.creation.box(extents=[0.5, 0.8, 0.4])
    tex_im = Image.new("RGB", (64, 64), (70, 125, 200))
    box.visual = trimesh.visual.TextureVisuals(
        uv=np.zeros((len(box.vertices), 2), dtype=np.float32),
        material=trimesh.visual.material.PBRMaterial(baseColorTexture=tex_im),
    )
    fake_ovoxel = types.SimpleNamespace(
        postprocess=types.SimpleNamespace(to_glb=lambda **k: box)
    )
    monkeypatch.setitem(sys.modules, "o_voxel", fake_ovoxel)

    out_glb = tmp_path / "out_mv.glb"
    res = atw.generate_glb(str(face_p), str(out_glb), extra_views=[str(side_p)], texture_size=1024)
    assert res["ok"] is True, res
    assert len(seen_run_calls) == 1
    assert isinstance(seen_run_calls[0]["run_input"], list)
    assert len(seen_run_calls[0]["run_input"]) == 2
    assert seen_run_calls[0]["shape_image"] is not None


def test_trellis_wrapper_cli_parses_extra_views_flag(tmp_path: Path, monkeypatch):
    import aurora_trellis_wrapper as atw

    img0 = _make_3d_shaded_character_png(tmp_path / "f.png", size=(64, 64), with_alpha=True)
    v2 = _make_3d_shaded_character_png(tmp_path / "v2.png", size=(64, 64), with_alpha=True)
    v3 = _make_3d_shaded_character_png(tmp_path / "v3.png", size=(64, 64), with_alpha=True)
    out = tmp_path / "o.glb"

    captured: dict = {}

    def fake_gen(image, out_glb, *, extra_views=None, seed=1, **kwargs):
        captured["image"] = image
        captured["out_glb"] = out_glb
        captured["extra_views"] = extra_views
        captured["seed"] = seed
        return {"ok": True, "out_glb": str(out_glb)}

    monkeypatch.setattr(atw, "generate_glb", fake_gen)
    rc = atw.main(["aurora_trellis_wrapper.py", str(img0), str(out), "--seed", "77", "--extra-views", str(v2), str(v3)])
    assert rc == 0
    assert captured["extra_views"] == [str(v2), str(v3)]
    assert captured["seed"] == 77


def test_pipeline_multi_character_routes_anatomie_and_passes_extra_views(tmp_path: Path, monkeypatch):
    import identite_visuelle
    import anatomie_vues_3d

    a0 = _make_2d_cartoon_profile_anchor(tmp_path / "c0.png", bg_alpha=0)
    a1 = _make_2d_cartoon_profile_anchor(tmp_path / "c1.png", bg_alpha=0)

    dossier_fake = {
        "schema": "aurora.identite-visuelle.v1",
        "etabli": True,
        "sujets": [
            {"index": 0, "nom": "PersoUn", "etabli": True, "ancres": [str(a0)], "retenues": []},
            {"index": 1, "nom": "PersoDeux", "etabli": True, "ancres": [str(a1)], "retenues": []},
        ],
    }
    monkeypatch.setattr(identite_visuelle, "etablir", lambda *a, **k: dossier_fake)
    monkeypatch.setattr(pipe, "_assurer_comfyui", lambda **k: True)
    monkeypatch.setattr(pipe, "_free_gpu_before_shape", lambda *a, **k: None)
    monkeypatch.setattr(pipe, "trellis_is_available", lambda: True)
    # Sonde de disponibilité du moteur (torch, CUDA dans son interpréteur) simulée comme le moteur lui-même.
    monkeypatch.setattr(pipe, "neural_engine_readiness", lambda engine: {"available": True, "engine": engine, "error": None})
    monkeypatch.setattr(pipe, "route_pipeline", lambda *a, **k: {"pipeline": "ai_generation"})
    monkeypatch.setattr(pipe, "_record_pipeline_dispatch", lambda *a, **k: None)
    monkeypatch.setenv("AURORA_LOG_DISQUE", "0")
    monkeypatch.setenv("AURORA_ATTENTE_MEMOIRE_S", "0")
    monkeypatch.setenv("AURORA_MESHY", "0")
    monkeypatch.setenv("AURORA_SCENE_ORCH", "0")
    monkeypatch.setenv("AURORA_ANATOMIE_3D", "1")
    monkeypatch.delenv("AURORA_IDENTITE_MULTI_TOILE", raising=False)

    def fake_analyser(ancres, nom="", nature="", **kwargs):
        return {
            "est_cartoon_2d_plat": True,
            "angle_vue_ancre": "profil",
            "pose_non_canonique_ou_triche_2d": True,
            "morphologie_espece_en": f"stylized creature {nom}",
            "tete_face_canonique_en": "front muzzle",
            "torse_3d_en": "round torso",
            "appendices_medians_dos_en": "dorsal fin (-Z)",
            "bras_gauche_droite_apose_en": "A-pose arms",
            "jambes_gauche_droite_en": "two legs",
            "vetements_presents": False,
            "a_appendice_dorsal_saillant": True,
            "symetrie_bilaterale": True,
            "necessite_normalisation_3d": True,
        }

    def fake_synth_face(ancres, anat, out_dir, stem, **kwargs):
        fp = _make_3d_shaded_character_png(Path(out_dir) / f"{stem}_face_3d.png", size=(512, 512), with_alpha=True)
        return {"ok": True, "face_3d_png": str(fp), "y_range": [40, 470], "verdict": {"ok": True}}

    def fake_gen_mv(face_png, ancres, anat, out_dir, stem, **kwargs):
        evs = []
        for s in (2, 3, 4):
            vp = _make_3d_shaded_character_png(Path(out_dir) / f"{stem}_v{s}.png", size=(512, 512), with_alpha=True)
            evs.append(str(vp))
        return {"ok": True, "face_3d_png": str(face_png), "extra_views": evs, "verdicts": {}}

    monkeypatch.setattr(anatomie_vues_3d, "analyser_anatomie_et_vue_sujet", fake_analyser)
    monkeypatch.setattr(anatomie_vues_3d, "synthetiser_face_3d_canonique", fake_synth_face)
    monkeypatch.setattr(anatomie_vues_3d, "generer_multivues_anatomiques_3d", fake_gen_mv)

    # Mock de la suite du pipeline après l'invocation TRELLIS pour vérifier exactement les args multi-entités
    trellis_cmds: list[list[str]] = []

    def fake_run_neural(cmd, **kwargs):
        trellis_cmds.append(list(cmd))
        out_glb = Path(cmd[3])
        out_glb.parent.mkdir(parents=True, exist_ok=True)
        m = trimesh.creation.box(extents=[0.4, 0.8, 0.35])
        # UV projetées, non dégénérées : des UV toutes nulles font rendre les vues de contrôle de texture à 8192 px.
        xy = m.vertices[:, :2]
        m.visual = trimesh.visual.TextureVisuals(
            uv=((xy - xy.min(axis=0)) / np.ptp(xy, axis=0)).astype(np.float32),
            material=trimesh.visual.material.PBRMaterial(baseColorTexture=Image.new("RGB", (64, 64), (80, 130, 200))),
        )
        m.export(str(out_glb))
        res = {"ok": True, "out_glb": str(out_glb), "faces": len(m.faces), "verts": len(m.vertices), "peak_vram_gb": 2.0, "quality": "1024_cascade"}
        return types.SimpleNamespace(returncode=0, stdout="AURORA_TRELLIS_RESULT:" + json.dumps(res) + "\n", stderr="")

    monkeypatch.setattr(pipe, "run_neural_process", fake_run_neural)
    monkeypatch.setattr(pipe, "auto_rescue", lambda mp, fr, pr, rd: {
        "ok": True, "initial_score": 90, "final_score": 92, "score_delta": 2,
        "final_mesh": str(mp), "audit_trail": [],
    })
    monkeypatch.setattr(pipe, "run_final_acceptance", lambda *a, **k: {
        "ok": True, "acceptance_ok": True, "engineer_grade": 94, "threshold": 80,
        "hard_failures": [], "suggested_fixes": [],
    })
    import perfection_gate
    monkeypatch.setattr(perfection_gate, "porte", lambda *a, **k: {"parfait": True, "score": 96, "defauts": []})
    monkeypatch.setattr(pipe, "_a_de_la_couleur", lambda *a, **k: True)
    monkeypatch.setattr(pipe, "_a_une_texture_image", lambda *a, **k: True)
    monkeypatch.setenv("AURORA_GEOMETRIE", "0")
    monkeypatch.setenv("AURORA_MATERIAL_INTEL", "0")
    monkeypatch.setenv("AURORA_ORGANISER", "1")
    # Ce test porte sur le routage (deux sujets nommés → anatomie → trois vues chacun). Son faux
    # générateur livre une boîte unie au dépliage nul, que le juge mesuré refuse à juste titre
    # (dépliage écrasé, aucune ressemblance avec la référence) : comme les autres portes simulées
    # ci-dessus, le juge est coupé ici ; il a ses propres tests (test_pipeline_juge_mesure.py).
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")

    contrat = {
        "schema": "aurora.lecture-demande.v2",
        "source": "llm",
        "demande": "PersoUn et PersoDeux en entier",
        "sujets": [
            {"nom": "PersoUn", "nomme": True, "nature": "personnage", "nature_en": "character"},
            {"nom": "PersoDeux", "nomme": True, "nature": "personnage", "nature_en": "character"},
        ],
    }

    monkeypatch.setattr(pipe, "refine_subject_kind", lambda prompt, kind, motion=None: {"kind": kind, "changed": False})
    work_dir = tmp_path / "run_mc" / "work"
    res = pipe._run_pipeline_core(
        "PersoUn et PersoDeux en entier",
        "run_mc",
        output_dir=work_dir,
        contrat=contrat,
        subject_kind_hint="character",
        force=True,
        animation="off",
    )
    assert res["ok"] is True, res
    assert len(trellis_cmds) == 2
    for idx, cmd in enumerate(trellis_cmds):
        assert "--extra-views" in cmd
        ev_idx = cmd.index("--extra-views")
        extras = cmd[ev_idx + 1:]
        assert len(extras) == 3
        assert all(f"sujet_{idx}_v" in p for p in extras)


def test_cutout_preserves_white_grey_feet_and_removes_mvadapter_grey_box(tmp_path: Path, monkeypatch):
    import rembg

    # 1. Personnage avec pieds blancs/gris clairs en bas de cadre : aucun pied ne doit être amputé
    w, h = 256, 256
    arr = np.full((h, w, 3), 255, dtype=np.uint8)
    # Torse brun
    arr[40:190, 95:161] = (140, 75, 35)
    # Jambes fines
    arr[190:230, 105:117] = (110, 55, 25)
    arr[190:230, 139:151] = (110, 55, 25)
    # Pieds gris clair / blancs (sat < 10, luma ~225) dans yy > 0.87*h
    arr[228:246, 98:124] = (224, 224, 226)
    arr[228:246, 132:158] = (224, 224, 226)

    fake_alpha = np.where((arr.min(axis=2) < 250), 255, 0).astype(np.uint8)
    fake_rgba_pil = Image.fromarray(np.dstack([arr, fake_alpha]), mode="RGBA")
    monkeypatch.setattr(av3d, "_get_rembg_session", lambda *a, **k: (object(), "mock"))
    monkeypatch.setattr(rembg, "remove", lambda im, session=None: fake_rgba_pil)

    rgba_out = av3d._extract_rgba_cutout(Image.fromarray(arr, mode="RGB"))
    # Les deux pieds blancs/gris doivent être intacts (> 90 % des pixels de pieds gardent alpha > 128)
    assert float((rgba_out[230:244, 100:122, 3] > 128).mean()) > 0.90
    assert float((rgba_out[230:244, 134:156, 3] > 128).mean()) > 0.90

    # 2. Fond gris MV-Adapter #858585 que rembg laisserait à 100 % opaque, ET reflets blancs percés par rembg
    mv_arr = np.full((256, 256, 3), 133, dtype=np.uint8)
    mv_arr[40:220, 90:166] = (18, 34, 72)
    mv_arr[70:110, 120:155] = (236, 236, 238)  # reflet clair/blanc en bordure interne
    opaque_fail_pil = Image.fromarray(np.dstack([mv_arr, np.full((256, 256), 255, dtype=np.uint8)]), mode="RGBA")
    monkeypatch.setattr(rembg, "remove", lambda im, session=None: opaque_fail_pil)

    mv_p = tmp_path / "mv_grey.png"
    mv_out = tmp_path / "mv_cutout.png"
    Image.fromarray(mv_arr, mode="RGB").save(mv_p)
    av3d.detourer_et_centrer_rgba(mv_p, mv_out, canvas_size=512, marge_ratio=0.08)
    assert av3d._a_bords_transparents_et_sans_boite(mv_out) is True
    cut_arr = np.asarray(Image.open(mv_out).convert("RGBA"))
    assert int(cut_arr[0, 0, 3]) == 0 and int(cut_arr[60, 60, 3]) == 0
    assert float((cut_arr[..., 3] > 128).mean()) < 0.45

    # Simuler rembg qui perce la zone blanche (236,236,238) sur fond #858585 : elle doit être restaurée
    punched_a = np.where((mv_arr[..., 0] < 100), 255, 0).astype(np.uint8)
    punched_pil = Image.fromarray(np.dstack([mv_arr, punched_a]), mode="RGBA")
    monkeypatch.setattr(rembg, "remove", lambda im, session=None: punched_pil)
    rgba_restored = av3d._extract_rgba_cutout(Image.fromarray(mv_arr, mode="RGB"))
    assert float((rgba_restored[72:108, 122:153, 3] > 240).mean()) > 0.95


def test_chroma_fidelity_prefers_matching_candidate_over_drifted_retry(tmp_path: Path, monkeypatch):
    import flux_reference_synth
    import vlm_judge

    # Ancre : brun + museau noir
    anc = tmp_path / "anc.png"
    a_arr = np.full((256, 256, 4), 0, dtype=np.uint8)
    a_arr[40:220, 80:176] = (128, 66, 28, 255)
    a_arr[70:115, 100:156] = (12, 12, 14, 255)
    Image.fromarray(a_arr, mode="RGBA").save(anc)

    # try0 fidèle (brun + museau noir) vs try1 dérivé (orange vif + nez gris clair)
    cand0 = tmp_path / "try0.png"
    c0 = np.full((256, 256, 3), 255, dtype=np.uint8)
    c0[40:220, 80:176] = (126, 64, 26)
    c0[70:115, 100:156] = (10, 10, 12)
    Image.fromarray(c0, mode="RGB").save(cand0)

    cand1 = tmp_path / "try1.png"
    c1 = np.full((256, 256, 3), 255, dtype=np.uint8)
    c1[40:220, 80:176] = (242, 128, 22)
    c1[70:115, 100:156] = (165, 168, 172)
    Image.fromarray(c1, mode="RGB").save(cand1)

    s0 = av3d._score_fidelite_chromatique_et_forme(cand0, [str(anc)])
    s1 = av3d._score_fidelite_chromatique_et_forme(cand1, [str(anc)])
    assert s0["score"] > s1["score"] + 0.25

    monkeypatch.setattr(av3d, "assurer_comfyui", lambda **k: True)
    monkeypatch.setattr(av3d, "decharger_ollama_vram", lambda **k: 0)
    monkeypatch.setattr(av3d, "liberer_comfyui_vram", lambda **k: True)
    monkeypatch.setattr(
        av3d,
        "_extract_rgba_cutout",
        lambda im: np.dstack([np.asarray(im.convert("RGB")), np.where(np.asarray(im.convert("RGB")).min(axis=2) < 250, 255, 0).astype(np.uint8)]),
    )

    def fake_synth(prompt, run_id, *, output_dir, **kwargs):
        out = Path(output_dir) / f"{run_id}_reference.png"
        src = cand0 if "try0" in run_id else cand1
        Image.open(src).save(out)
        return {"ok": True, "reference_path": str(out)}

    monkeypatch.setattr(flux_reference_synth, "synth", fake_synth)

    def noisy_vlm(images, question, schema_hint="", model=None, timeout=120):
        # Simule un VLM 8B bruité qui met 3/5 à try0 et 4/5 à try1 dérivé
        p0 = str(images[0])
        if "try0" in p0:
            return {
                "meme_personnage": False,
                "vraie_vue_de_face_0_deg": True,
                "deux_bras_apose_separes": True,
                "pas_appendice_dorsal_sur_flanc": True,
                "volume_3d_plein_corps_entier": False,
                "corrections_en": [],
            }
        return {
            "meme_personnage": False,
            "vraie_vue_de_face_0_deg": True,
            "deux_bras_apose_separes": True,
            "pas_appendice_dorsal_sur_flanc": True,
            "volume_3d_plein_corps_entier": True,
            "corrections_en": [],
        }

    monkeypatch.setattr(vlm_judge, "ask_vlm", noisy_vlm)
    anat = {
        "est_cartoon_2d_plat": True,
        "morphologie_espece_en": "brown dog with black snout",
        "tete_face_canonique_en": "black nose",
        "torse_3d_en": "slender torso",
        "bras_gauche_droite_apose_en": "thin arms",
        "jambes_gauche_droite_en": "thin legs",
        "vetements_presents": False,
    }
    res = av3d.synthetiser_face_3d_canonique([str(anc)], anat, tmp_path / "sel", "z", max_essais=2)
    assert res["seed_retenu"] == 137  # try0 fidèle chromatiquement bat try1 orange dérivé


def test_wrapper_smooth_remesh_and_pbr_orm_calibration():
    import trimesh
    from PIL import Image
    from aurora_hunyuan import aurora_trellis_wrapper as atw

    # 1. Maillage à facettes discrètes avec coutures UV (sommets dupliqués)
    m = trimesh.creation.icosphere(subdivisions=3)
    # Dupliquer quelques sommets via décomposition face-soup partielle pour tester le soudage de normales
    v = np.asarray(m.vertices, dtype=np.float64).copy()
    v[::7] *= 1.015  # bruit géométrique haute fréquence simulé
    m.vertices = v
    mr_bogus = np.zeros((32, 32, 3), dtype=np.uint8)
    mr_bogus[..., 0] = 255  # AO
    mr_bogus[..., 1] = 124  # Roughness ~0.49
    mr_bogus[..., 2] = 254  # Metallic ~0.996 (hallucination métal sur cartoon!)
    m.visual = trimesh.visual.TextureVisuals(
        uv=np.zeros((len(m.vertices), 2)),
        material=trimesh.visual.material.PBRMaterial(
            baseColorTexture=Image.new("RGB", (32, 32), (30, 80, 170)),
            metallicRoughnessTexture=Image.fromarray(mr_bogus, mode="RGB"),
            metallicFactor=1.0,
            roughnessFactor=1.0,
        ),
    )
    ext_before = float((m.vertices.max(axis=0) - m.vertices.min(axis=0)).min())
    assert atw._lisser_geometrie_post_remesh(m, smooth_iters=15, max_delta=0.005) is True
    ext_after = float((m.vertices.max(axis=0) - m.vertices.min(axis=0)).min())
    assert ext_after >= 0.96 * ext_before  # volume préservé par Taubin + plafond max_delta
    norms = np.linalg.norm(m.vertex_normals, axis=1)
    assert np.allclose(norms, 1.0, atol=1e-3)

    # 2. Calibration cartoon matte annule le canal métallique B=254 et relève la rugosité >= 0.74
    atw._calibrer_orm_et_pbr_glb(m, prompt="personnage cartoon", image_path="hero_face_3d.png", is_cartoon_2d=True)
    mr_cal = np.asarray(m.visual.material.metallicRoughnessTexture)
    assert int(mr_cal[..., 2].max()) == 0
    assert int(mr_cal[..., 1].min()) >= int(0.73 * 255)
    assert float(m.visual.material.metallicFactor) == 0.0

    # 3. Un sujet explicitement métallique conserve sa métallicité
    m_metal = m.copy()
    m_metal.visual = m.visual.copy()
    m_metal.visual.material = trimesh.visual.material.PBRMaterial(
        baseColorTexture=Image.new("RGB", (32, 32), (200, 200, 210)),
        metallicRoughnessTexture=Image.fromarray(mr_bogus, mode="RGB"),
        metallicFactor=1.0,
        roughnessFactor=1.0,
    )
    atw._calibrer_orm_et_pbr_glb(m_metal, prompt="silver chrome robot", is_cartoon_2d=False)
    mr_m = np.asarray(m_metal.visual.material.metallicRoughnessTexture)
    assert int(np.median(mr_m[..., 2])) >= 250


def test_multiview_drops_contradictory_profile_spikes_and_keeps_clean_back(tmp_path: Path, monkeypatch):
    import flux_reference_synth
    import mvadapter_multiview
    import vlm_judge

    a1 = _make_2d_cartoon_profile_anchor(tmp_path / "a1.png")
    face_png = _make_3d_shaded_character_png(tmp_path / "subj_face_3d.png", size=(1024, 1024), with_alpha=True)
    y_range_face = av3d._measure_alpha_y_range(face_png)

    monkeypatch.setattr(av3d, "decharger_ollama_vram", lambda **k: 0)
    monkeypatch.setattr(av3d, "liberer_comfyui_vram", lambda **k: True)
    monkeypatch.setattr(av3d, "assurer_comfyui", lambda **k: True)
    monkeypatch.setattr(av3d, "attendre_vram_libre", lambda **k: 1200)
    monkeypatch.setattr(
        av3d,
        "_extract_rgba_cutout",
        lambda im: np.asarray(
            Image.open(_make_3d_shaded_character_png(tmp_path / "_cut_mv.png", size=(768, 768), with_alpha=True)).convert("RGBA"),
            dtype=np.uint8,
        ),
    )

    def fake_mv(front_png, out_dir, stem, text="", pose_desc="", pick=None, **kwargs):
        outs = []
        for slot in (2, 3, 4):
            p = Path(out_dir) / f"{stem}_v{slot}.png"
            _make_3d_shaded_character_png(p, size=(768, 768), with_alpha=True)
            outs.append(str(p))
        return {"ok": True, "views": outs, "azimuths": [90, 180, 270]}

    monkeypatch.setattr(mvadapter_multiview, "generate", fake_mv)

    def fake_flux(prompt, run_id, *, output_dir, **kwargs):
        out = Path(output_dir) / f"{run_id}_reference.png"
        _make_3d_shaded_character_png(out, size=(896, 896), with_alpha=False)
        return {"ok": True, "reference_path": str(out)}

    monkeypatch.setattr(flux_reference_synth, "synth", fake_flux)

    def fake_vlm(images, question, schema_hint="", model=None, timeout=120):
        img0 = Path(images[0]).name
        if "dos_180" in img0:
            return {
                "est_vue_dos_180": True,
                "pas_de_visage_ou_yeux_dans_le_dos": True,
                "meme_personnage_et_pose": True,
                "appendice_dorsal_conforme": True,
            }
        # Simuler des profils 90°/270° avec touffes/piques hallucinées ou bras collés
        return {
            "est_vue_profil": True,
            "volume_torse_museau_epais": True,
            "meme_personnage_et_pose": True,
            "appendice_dorsal_present": True,
            "silhouette_coherente_sans_artefact": False,
        }

    monkeypatch.setattr(vlm_judge, "ask_vlm", fake_vlm)
    anatomie = {
        "est_cartoon_2d_plat": True,
        "morphologie_espece_en": "brown dog with tan belly",
        "appendices_medians_dos_en": "dark brown spine crest",
        "vetements_presents": False,
        "a_appendice_dorsal_saillant": True,
        "symetrie_bilaterale": True,
    }
    res = av3d.generer_multivues_anatomiques_3d(
        str(face_png), [str(a1)], anatomie, tmp_path / "mv_spiky", "dog", face_y_range=y_range_face
    )
    assert res["ok"] is True
    # Seul le dos propre doit rester si les profils échouent silhouette_coherente_sans_artefact
    assert len(res["extra_views"]) == 1
    assert res["extra_views"][0].endswith("_v3.png")


def test_loi_a_silhouette_frontale_detecte_debordement_et_valide_silhouette_propre():
    from aurora_hunyuan import aurora_trellis_wrapper as atw

    arr = np.zeros((256, 256, 4), dtype=np.uint8)
    # Sujet étroit centré horizontalement [102..154] (largeur 52 px) sur hauteur [26..230] (hauteur 204 px)
    arr[26:231, 102:155, :3] = [175, 110, 65]
    arr[26:231, 102:155, 3] = 255
    face_rgba = Image.fromarray(arr, mode="RGBA")

    # 1. Maillage TRELLIS conforme à la silhouette frontale étroite (X, Y, Z_trellis)
    gx_ok = np.linspace(-0.11, 0.11, 40)
    gz_ok = np.linspace(-0.44, 0.44, 80)
    xx, zz = np.meshgrid(gx_ok, gz_ok)
    verts_ok = np.column_stack([xx.ravel(), np.zeros(xx.size, dtype=np.float32), zz.ravel()])
    overflow_ok, ratio_ok = atw._verifier_debordement_silhouette_frontale(verts_ok, face_rgba)
    assert overflow_ok is False
    assert ratio_ok < 0.05

    # 2. Maillage mutant avec gros museaux/membres fantômes sortant sur les joues (+X / -X)
    gx_bad = np.linspace(-0.46, 0.46, 36)
    gz_bad = np.linspace(0.05, 0.25, 24)
    bx, bz = np.meshgrid(gx_bad, gz_bad)
    verts_bad = np.vstack([
        verts_ok,
        np.column_stack([bx.ravel(), np.zeros(bx.size, dtype=np.float32), bz.ravel()]),
    ])
    overflow_bad, ratio_bad = atw._verifier_debordement_silhouette_frontale(verts_bad, face_rgba)
    assert overflow_bad is True
    assert ratio_bad > 0.075


def test_loi_b_hygiene_topologique_supprime_doublons_et_micro_debris():
    import trimesh
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components
    from aurora_hunyuan import aurora_trellis_wrapper as atw

    main_mesh = trimesh.creation.icosphere(subdivisions=5, radius=0.35)
    assert len(main_mesh.faces) == 20480
    debris_1 = trimesh.creation.icosphere(subdivisions=1, radius=0.03)
    debris_1.apply_translation([0.6, 0.4, 0.0])
    debris_2 = trimesh.creation.box(extents=[0.02, 0.02, 0.02])
    debris_2.apply_translation([-0.6, -0.4, 0.0])

    v_comb = np.vstack([main_mesh.vertices, debris_1.vertices, debris_2.vertices])
    n0 = len(main_mesh.vertices)
    n1 = n0 + len(debris_1.vertices)
    # Ajouter doublons même enroulement + doublons inversés + triangle dégénéré
    f_dup_same = main_mesh.faces[:40].copy()
    f_dup_flip = main_mesh.faces[40:80, [0, 2, 1]].copy()
    f_degen = np.array([[0, 0, 1], [2, 2, 2]], dtype=np.int64)
    f_comb = np.vstack([
        main_mesh.faces,
        f_dup_same,
        f_dup_flip,
        f_degen,
        debris_1.faces + n0,
        debris_2.faces + n1,
    ])
    uv_comb = np.linspace(0.05, 0.95, len(v_comb) * 2, dtype=np.float32).reshape(-1, 2)
    mat = trimesh.visual.material.PBRMaterial(baseColorTexture=Image.new("RGB", (32, 32), (160, 110, 70)))
    mesh = trimesh.Trimesh(vertices=v_comb, faces=f_comb, visual=trimesh.visual.TextureVisuals(uv=uv_comb, material=mat), process=False)

    res = atw.hygiene_topologique_glb_mesh(mesh)
    assert res["removed_dup"] >= 82
    assert res["removed_debris"] == len(debris_1.faces) + len(debris_2.faces)
    assert res["faces_after"] == 20480
    assert len(mesh.visual.uv) == len(mesh.vertices)

    # Vérifier zéro doublon non ordonné et zéro composante < 300 faces
    vk = np.round(np.asarray(mesh.vertices) * 1e5).astype(np.int64)
    _, inv = np.unique(vk, axis=0, return_inverse=True)
    f_out = np.asarray(mesh.faces)
    _, u_sort = np.unique(np.sort(inv[f_out], axis=1), axis=0, return_index=True)
    assert len(u_sort) == len(f_out)
    edges = np.vstack([inv[f_out][:, [0, 1]], inv[f_out][:, [1, 2]], inv[f_out][:, [2, 0]]])
    n_u = int(inv.max()) + 1
    nc, lbl = connected_components(csr_matrix((np.ones(len(edges), dtype=np.int8), (edges[:, 0], edges[:, 1])), shape=(n_u, n_u)), directed=False)
    fc = np.bincount(lbl[inv[f_out[:, 0]]], minlength=nc)
    assert int(np.sum((fc < 300) & (fc < 0.005 * len(f_out)))) == 0


def test_loi_c_calibrer_albedo_cartoon_eclaircit_sans_ecreter():
    import trimesh
    from aurora_hunyuan import aurora_trellis_wrapper as atw

    ref = np.zeros((128, 128, 4), dtype=np.uint8)
    ref[16:112, 16:112, :3] = [170, 115, 70]
    ref[24:48, 24:48, :3] = [235, 235, 235]
    ref[30:40, 30:40, :3] = [6, 6, 6]
    ref[16:112, 16:112, 3] = 255
    face_rgba = Image.fromarray(ref, mode="RGBA")

    tex_arr = np.zeros((128, 128, 3), dtype=np.uint8)
    tex_arr[:, :] = [52, 22, 8]          # corps assombri > 20%
    tex_arr[16:48, 16:48] = [135, 135, 135]  # zone claire assombrie
    tex_arr[80:96, 80:96] = [5, 5, 5]    # pupille/museau noir pur

    box = trimesh.creation.box()
    uv = np.zeros((len(box.vertices), 2), dtype=np.float32)
    mat = trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(tex_arr, mode="RGB"))
    mesh = trimesh.Trimesh(vertices=box.vertices, faces=box.faces, visual=trimesh.visual.TextureVisuals(uv=uv, material=mat), process=False)

    # Sans is_cartoon_2d -> ne modifie pas
    assert atw.calibrer_albedo_cartoon_glb_mesh(mesh, face_rgba, is_cartoon_2d=False)["applied"] is False

    # Avec is_cartoon_2d=True -> éclaircit les midtones en espace linéaire sans brûler ni lever les noirs
    res = atw.calibrer_albedo_cartoon_glb_mesh(mesh, face_rgba, is_cartoon_2d=True)
    assert res["applied"] is True
    assert 0.58 <= res["gamma"] <= 0.95
    out_arr = np.asarray(mesh.visual.material.baseColorTexture)
    assert out_arr[64, 64].mean() > 70.0
    assert out_arr[64, 64, 0] > 95
    assert out_arr[24, 24].min() <= 250
    assert out_arr[88, 88].max() <= 10


def test_prompt_hero_22_deg_et_ancre_arriere_vlm(tmp_path: Path, monkeypatch):
    import vlm_judge

    a1 = _make_2d_cartoon_profile_anchor(tmp_path / "a1.png")
    face_png = _make_3d_shaded_character_png(tmp_path / "h.png", size=(512, 512), with_alpha=True)
    back_png = _make_3d_shaded_character_png(tmp_path / "b.png", size=(512, 512), with_alpha=True)

    anat = {
        "est_cartoon_2d_plat": True,
        "proportions_corps_en": "wide muscular V-shaped torso tapering to narrow waist",
        "palette_zones_en": "uniform slate blue upper body and pale ice-grey belly",
        "morphologie_espece_en": "blue cartoon shark with broad V shoulders and pale grey belly",
        "tete_face_canonique_en": "conical protruding shark snout with calm toothy grin",
        "torse_3d_en": "deep muscular V-shaped torso",
        "appendices_medians_dos_en": "ONE SINGLE smooth curved triangular dorsal fin centered on mid-back — NO multiple spikes",
        "bras_gauche_droite_apose_en": "two bicolor fin arms in A-pose",
        "jambes_gauche_droite_en": "two sturdy blue legs",
        "vetements_presents": False,
        "a_appendice_dorsal_saillant": True,
        "symetrie_bilaterale": True,
    }
    pos, neg = av3d._construire_prompt_face_canonique(anat, 2)
    assert "22-degree front three-quarter" in pos
    assert "ONE SINGLE smooth curved triangular dorsal fin" in pos
    assert "wide muscular V-shaped torso" in pos
    assert "squashed flattened frog-like face" in neg

    calls: list[list[str]] = []

    def fake_vlm(images, question, schema_hint="", model=None, timeout=120):
        calls.append(list(images))
        return {
            "est_vue_dos_180": True,
            "pas_de_visage_ou_yeux_dans_le_dos": True,
            "appendice_dorsal_conforme": True,
            "meme_personnage_et_pose": True,
        }

    monkeypatch.setattr(vlm_judge, "ask_vlm", fake_vlm)
    v_back = av3d._verifier_vue_derivee_vlm(
        back_png, face_png, [str(a1)], "dos_180", anat, work_dir=tmp_path / "vlm"
    )
    assert v_back["ok"] is True
    assert len(calls) == 2
    assert len(calls[0]) == 1  # solo check anti-yeux sans fuite
    assert len(calls[1]) == 3  # [vue_dos, hero_34, ancre_1]


def test_wrapper_aligner_face_plus_z_et_taubin_arretes_vives():
    import trimesh
    from aurora_hunyuan import aurora_trellis_wrapper as atw

    # Maillage bilatéral en X avec museau (+Z) et arête dorsale vive à 90°, tourné de +24° autour de Y
    box = trimesh.creation.box(extents=[0.28, 0.55, 0.42])
    snout = trimesh.creation.box(extents=[0.12, 0.12, 0.30])
    snout.apply_translation([0.0, 0.12, 0.30])
    mesh = trimesh.util.concatenate([box, snout])

    rad = np.radians(24.0)
    c, s = np.cos(rad), np.sin(rad)
    rot_m = np.eye(4)
    rot_m[0, 0], rot_m[0, 2] = c, s
    rot_m[2, 0], rot_m[2, 2] = -s, c
    mesh.apply_transform(rot_m)

    res = atw.aligner_maillage_face_plus_z(mesh)
    assert res["applied"] is True
    assert abs(abs(res["angle_deg"]) - 24.0) <= 1.2

    # Vérifier que la symétrie X -> -X est restaurée après alignement
    verts_after = np.asarray(mesh.vertices)
    assert abs(verts_after[:, 0].min() + verts_after[:, 0].max()) < 0.015

    # Vérifier que _lisser_geometrie_post_remesh déplace nettement moins les arêtes vives (90°) que les zones douces
    sph = trimesh.creation.icosphere(subdivisions=2, radius=0.4)
    assert atw._lisser_geometrie_post_remesh(sph, smooth_iters=10) is True
    box2 = trimesh.creation.box(extents=[0.4, 0.4, 0.4]).subdivide()
    v_box_before = np.asarray(box2.vertices).copy()
    assert atw._lisser_geometrie_post_remesh(box2, smooth_iters=10) is True
    # Coins à 90° de la boîte ont theta_max=90° => poids w_sharp ~ 0 -> quasi immobiles
    corner_mask = np.all(np.isclose(np.abs(v_box_before), 0.2, atol=1e-4), axis=1)
    assert float(np.max(np.linalg.norm(np.asarray(box2.vertices)[corner_mask] - v_box_before[corner_mask], axis=1))) < 1e-4


RAYON_OCCLUSION_6D = 0.42   # sphère du cas « occlusion 6D » (définition du cas, pas un réglage du moteur)


def _uv_occlusion_6d(p: np.ndarray, haut: np.ndarray) -> np.ndarray:
    """UV du cas : projection plane (x, z) de chaque hémisphère, le haut dans la moitié gauche de l'atlas
    [0,05..0,45], le bas dans la moitié droite [0,55..0,95]. Même loi pour le maillage et pour la référence."""
    u_n = (p[..., 0] + RAYON_OCCLUSION_6D) / (2.0 * RAYON_OCCLUSION_6D)
    v_n = (p[..., 2] + RAYON_OCCLUSION_6D) / (2.0 * RAYON_OCCLUSION_6D)
    u = np.where(haut, 0.05 + 0.40 * u_n, 0.55 + 0.40 * u_n)
    return np.stack([u, 0.10 + 0.80 * v_n], axis=-1).astype(np.float32)


def _atlas_occlusion_6d(avec_defauts: bool) -> np.ndarray:
    """La matière du sujet dans l'atlas ; `avec_defauts` y ajoute ce que le générateur a cuit de faux (îlot gris
    décoloré et trou noir au milieu du pelage), qui n'existe que sur le modèle."""
    tex = np.zeros((256, 256, 3), dtype=np.uint8)
    tex[:, :128] = [165, 90, 32]       # moitié haute : pelage brun chaud (chroma=133)
    if avec_defauts:
        tex[100:124, 52:76] = [92, 90, 88]  # îlot gris décoloré d'occlusion au milieu du pelage brun !
        tex[40:56, 40:56] = [0, 0, 0]       # petit trou noir [0,0,0]
    tex[:, 128:] = [125, 125, 128]     # moitié basse opposée : pattes grises légitimes
    tex[110:150, 175:215] = [240, 240, 242]  # sclère blanche légitime (>= 195)
    return tex


def _reference_occlusion_6d(n: int = 512) -> np.ndarray:
    """Vue de face (orthographique, +Z vers la caméra, alpha net) du sujet réel : chaque pixel montre la matière
    de l'atlas sans défaut au point de la sphère qu'il voit, en aplats (style dessiné, sans ombrage)."""
    rayon_px = 0.45 * n
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    x = (xx - n / 2) / rayon_px * RAYON_OCCLUSION_6D
    y = -(yy - n / 2) / rayon_px * RAYON_OCCLUSION_6D
    r2 = x * x + y * y
    dedans = r2 <= RAYON_OCCLUSION_6D ** 2
    z = np.sqrt(np.maximum(RAYON_OCCLUSION_6D ** 2 - r2, 0.0))
    uv = _uv_occlusion_6d(np.stack([x, y, z], axis=-1), y >= 0.0)
    vrai = _atlas_occlusion_6d(avec_defauts=False)
    lig = np.clip((uv[..., 1] * vrai.shape[0]).astype(np.int64), 0, vrai.shape[0] - 1)
    col = np.clip((uv[..., 0] * vrai.shape[1]).astype(np.int64), 0, vrai.shape[1] - 1)
    ref = np.zeros((n, n, 4), dtype=np.uint8)
    ref[dedans, :3] = vrai[lig[dedans], col[dedans]]
    ref[dedans, 3] = 255
    return ref


def _glb_occlusion_6d(tmp_path: Path) -> tuple[Path, np.ndarray]:
    """GLB du cas (sphère, deux îlots UV hémisphériques, atlas avec défauts) → (chemin, atlas écrit)."""
    import glb_io
    import io
    import trimesh

    sph = trimesh.creation.icosphere(subdivisions=3, radius=RAYON_OCCLUSION_6D)
    f_cent = sph.vertices[sph.faces].mean(axis=1)
    top_mask = f_cent[:, 1] >= 0.0
    pos = sph.vertices[sph.faces.reshape(-1)].astype(np.float32)
    faces = np.arange(len(sph.faces) * 3, dtype=np.uint16).reshape(-1, 3)
    v0, v1, v2 = pos[faces[:, 0]], pos[faces[:, 1]], pos[faces[:, 2]]
    fn = np.repeat(np.cross(v1 - v0, v2 - v0), 3, axis=0)
    nrm = (fn / np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-8)).astype(np.float32)
    uv = _uv_occlusion_6d(pos, np.repeat(top_mask, 3))
    tex = _atlas_occlusion_6d(avec_defauts=True)

    b_png = io.BytesIO()
    Image.fromarray(tex, mode="RGB").save(b_png, format="PNG")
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
    bv_n = _add(nrm.tobytes())
    bv_u = _add(uv.tobytes())
    bv_i = _add(faces.tobytes())
    bv_b = _add(b_png.getvalue())
    doc = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}, "indices": 3, "material": 0}]}],
        "accessors": [
            {"bufferView": bv_p, "componentType": 5126, "count": len(pos), "type": "VEC3", "min": pos.min(0).tolist(), "max": pos.max(0).tolist()},
            {"bufferView": bv_n, "componentType": 5126, "count": len(pos), "type": "VEC3"},
            {"bufferView": bv_u, "componentType": 5126, "count": len(pos), "type": "VEC2"},
            {"bufferView": bv_i, "componentType": 5123, "count": faces.size, "type": "SCALAR"},
        ],
        "images": [{"bufferView": bv_b, "mimeType": "image/png"}],
        "textures": [{"source": 0}],
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "bufferViews": bvs,
        "buffers": [{"byteLength": len(blob)}],
    }
    glb_p = tmp_path / "occ6d.glb"
    glb_io.save(str(glb_p), doc, bytes(blob))
    return glb_p, tex


def _atlas_du_glb(glb_p: Path) -> np.ndarray:
    import glb_io
    import io

    j2, b2 = glb_io.load(str(glb_p))
    return np.asarray(Image.open(io.BytesIO(glb_io.image_bytes(j2, b2, 0))).convert("RGB"))


def _assert_yeux_et_pattes_preserves(out: np.ndarray) -> None:
    # Pattes grises légitimes sur l'autre hémisphère & sclère blanche préservées intactes
    paw = out[70:90, 185:205].astype(np.float32)
    assert float((paw.max(axis=2) - paw.min(axis=2)).mean()) < 10.0
    assert float(out[125:135, 190:200].mean()) > 225.0


def test_reparer_texels_6d_guerit_occlusion_grise_et_preserve_yeux_et_pattes(tmp_path: Path):
    """Loi en vigueur : un suspect n'est repeint que si la référence le prouve faux. Ici la référence montre le
    sujet réel (pelage brun en haut, pattes grises en bas) : le gris décoloré et le noir cuits au milieu du pelage
    sont des couleurs que le sujet ne montre pas, ils sont repeints ; les pattes et la sclère restent intactes."""
    import cartoon_2d_volumizer as c2v

    glb_p, avant = _glb_occlusion_6d(tmp_path)
    ref = _reference_occlusion_6d()
    rep = c2v.reparer_texels_noirs_hors_grille_glb(glb_p, ref_rgba=ref, cartoon_mode=True, allow_front_projection=False)
    assert rep["ok"] is True
    r = rep["repeint"]
    assert r["texels"] > 0, r
    assert r["preuve"] in ("projection_de_la_reference", "palette_de_la_reference",
                           "projection_et_palette_de_la_reference"), r
    out = _atlas_du_glb(glb_p)
    # Îlot gris d'occlusion au centre du brun -> guéri en brun chaud (R >> B)
    healed = out[108:116, 60:68].astype(np.float32)
    assert float((healed[..., 0] - healed[..., 2]).mean()) > 60.0, r
    # Trou noir -> guéri
    assert float(out[44:52, 44:52].max()) > 40.0, r
    _assert_yeux_et_pattes_preserves(out)
    # Ce qui n'est pas un défaut n'a pas bougé : la moitié basse (pattes, sclère) est identique texel pour texel.
    assert int((out[:, 128:] != avant[:, 128:]).any(axis=2).sum()) == 0


def test_reparer_texels_6d_sans_reference_ne_repeint_rien_et_preserve_yeux_et_pattes(tmp_path: Path):
    """Sans référence, aucun repeint inventé dans les îlots : un gris ou un noir peut être une matière réelle.
    Mesure exacte : zéro texel changé, alors que l'îlot gris et le trou noir sont bien dans les îlots UV."""
    import glb_io
    import cartoon_2d_volumizer as c2v

    glb_p, avant = _glb_occlusion_6d(tmp_path)
    j, blob = glb_io.load(str(glb_p))
    ilots, _ = c2v._rasterize_uv_islands_and_pos(j, blob, avant.shape[0], avant.shape[1], 0)
    assert bool(ilots[100:124, 52:76].all()) and bool(ilots[40:56, 40:56].all())
    rep = c2v.reparer_texels_noirs_hors_grille_glb(glb_p, ref_rgba=None, cartoon_mode=True, allow_front_projection=False)
    assert rep["ok"] is True
    out = _atlas_du_glb(glb_p)
    assert int((out != avant).any(axis=2).sum()) == 0, rep.get("repeint")
    r = rep["repeint"]
    assert r["texels"] == 0 and r["preuve"] is None, r
    assert "aucune référence" in (r["motif"] or ""), r
    _assert_yeux_et_pattes_preserves(out)


def test_cutout_punches_concave_mvadapter_leg_pocket_and_preserves_eyes(monkeypatch):
    import rembg

    h, w = 256, 256
    arr = np.full((h, w, 3), 128, dtype=np.uint8)  # fond gris uniforme #808080 MV-Adapter
    # Torse brun
    arr[45:155, 92:164] = (180, 105, 38)
    # Deux jambes brunes + pieds gris se touchant en bas pour former une poche fermée #808080 entre les cuisses !
    arr[155:225, 98:116] = (175, 100, 35)
    arr[155:225, 140:158] = (175, 100, 35)
    arr[218:236, 94:162] = (195, 195, 200)  # pieds gris clairs ombrés reliés (ferment la boucle!)
    # Yeux blancs spéculaires encloses dans la tête
    arr[65:88, 105:122] = (250, 250, 252)
    arr[65:88, 134:151] = (250, 250, 252)

    # Simuler un rembg défaillant qui laisse opaque la poche fermée [155:218, 116:140] à (128,128,128)
    fake_alpha = np.where((arr[..., 0] != 128) | ((np.arange(h)[:, None] >= 155) & (np.arange(h)[:, None] < 218) & (np.arange(w)[None, :] >= 116) & (np.arange(w)[None, :] < 140)), 255, 0).astype(np.uint8)
    monkeypatch.setattr(av3d, "_get_rembg_session", lambda *a, **k: (object(), "mock"))
    monkeypatch.setattr(rembg, "remove", lambda im, session=None: Image.fromarray(np.dstack([arr, fake_alpha]), mode="RGBA"))

    rgba = av3d._extract_rgba_cutout(Image.fromarray(arr, mode="RGB"))
    # La poche fermée #808080 entre les jambes doit être perforée (alpha == 0)
    assert float((rgba[165:208, 120:136, 3] == 0).mean()) > 0.90
    # Les yeux blancs et les pieds gris doivent rester intacts (alpha == 255)
    assert float((rgba[70:84, 108:120, 3] == 255).mean()) > 0.90
    assert float((rgba[222:232, 115:142, 3] == 255).mean()) > 0.90


def test_flags_anatomiques_neckless_and_single_fin():
    anat = {
        "jonction_tete_torse_en": "neckless continuous inverted-teardrop torpedo body with short stubby legs",
        "contre_ombrage_et_zones_ventrales_en": "slate-blue top vs ice-grey continuous snout underside and belly",
        "exact_nombre_forme_appendices_dorsaux_en": "EXACTLY ONE single smooth curved triangular shark dorsal fin on mid-back",
        "est_cartoon_2d_plat": True,
    }
    pos, neg = av3d._construire_prompt_face_canonique(anat, 2)
    assert "neckless continuous body silhouette" in pos
    assert "EXACTLY ONE single smooth dorsal fin" in pos
    assert "separate thin human neck" in neg
    assert "Sonic hedgehog spines" in neg




