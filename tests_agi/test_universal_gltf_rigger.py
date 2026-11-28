"""Comprehensive unit and integration tests for Workstream B (universal glTF 2.0 rigger)."""
from __future__ import annotations

import io
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image
import pytest
import trimesh

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVICES_DIR = REPO_ROOT / "application" / "python-services"
if str(SERVICES_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICES_DIR))

import glb_io  # noqa: E402
import mesh_acceptance_gate  # noqa: E402
import semantic_animation  # noqa: E402
import universal_gltf_rigger as ugr  # noqa: E402


def _make_uv_textured_mesh(mesh: trimesh.Trimesh, color_rgb=(80, 170, 95), with_color0: bool = False) -> trimesh.Trimesh:
    verts = np.asarray(mesh.vertices, dtype=np.float64)
    span = np.maximum(verts.max(axis=0) - verts.min(axis=0), 1e-6)
    u = np.clip((verts[:, 0] - verts[:, 0].min()) / span[0], 0.02, 0.98)
    v = np.clip((verts[:, 1] - verts[:, 1].min()) / span[1], 0.02, 0.98)
    uv = np.column_stack([u, v])
    img = Image.new("RGB", (64, 64), color_rgb)
    mat = trimesh.visual.material.PBRMaterial(
        name="TestPBR",
        baseColorTexture=img,
        baseColorFactor=[1.0, 1.0, 1.0, 1.0],
        metallicFactor=0.1,
        roughnessFactor=0.55,
    )
    mesh.visual = trimesh.visual.TextureVisuals(uv=uv, material=mat)
    if with_color0:
        # Store vertex colors on metadata; exported manually if needed
        mesh.metadata["with_color0"] = True
    return mesh


def _export_trimesh_with_extras(parts: list[tuple[str, trimesh.Trimesh]], out_path: Path, add_color0: bool = False) -> Path:
    scene = trimesh.Scene()
    for name, m in parts:
        scene.add_geometry(m, node_name=name, geom_name=f"{name}_geom")
    scene.export(str(out_path), file_type="glb")
    if add_color0:
        doc, blob = glb_io.load(out_path)
        ba = bytearray(blob)
        for m in doc.get("meshes") or []:
            for prim in m.get("primitives") or []:
                attrs = prim.get("attributes") or {}
                n_v = doc["accessors"][attrs["POSITION"]]["count"]
                cols = np.tile(np.array([[0.3, 0.7, 0.9, 1.0]], dtype="<f4"), (n_v, 1))
                pad = (-len(ba)) % 4
                if pad:
                    ba.extend(b"\x00" * pad)
                off = len(ba)
                ba.extend(cols.tobytes())
                bv_idx = len(doc["bufferViews"])
                doc["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": cols.nbytes})
                acc_idx = len(doc["accessors"])
                doc["accessors"].append({"bufferView": bv_idx, "componentType": 5126, "count": n_v, "type": "VEC4"})
                attrs["COLOR_0"] = acc_idx
        doc["buffers"][0]["byteLength"] = len(ba)
        glb_io.save(out_path, doc, bytes(ba))
    return out_path


def _build_biped_glb(path: Path, with_tail: bool = True) -> Path:
    parts: list[trimesh.Trimesh] = []
    # Torso
    torso = trimesh.creation.box(extents=[0.36, 0.56, 0.22])
    torso.apply_translation([0.0, 1.12, 0.0])
    parts.append(torso)
    # Head
    head = trimesh.creation.icosphere(subdivisions=2, radius=0.14)
    head.apply_translation([0.0, 1.58, 0.0])
    parts.append(head)
    # Two separated legs
    for sx in (-0.11, 0.11):
        leg = trimesh.creation.cylinder(radius=0.065, height=0.84, sections=16)
        leg.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2.0, [1, 0, 0]))
        leg.apply_translation([sx, 0.42, 0.0])
        parts.append(leg)
    # Two lateral arms (A-pose/T-pose)
    for sx in (-1.0, 1.0):
        arm = trimesh.creation.cylinder(radius=0.048, height=0.52, sections=16)
        arm.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2.0, [0, 1, 0]))
        arm.apply_translation([sx * 0.44, 1.30, 0.0])
        parts.append(arm)
    if with_tail:
        tail = trimesh.creation.cone(radius=0.07, height=0.58, sections=14)
        tail.apply_transform(trimesh.transformations.rotation_matrix(-math.pi / 2.0, [1, 0, 0]))
        tail.apply_translation([0.0, 0.88, -0.35])
        parts.append(tail)

    merged = trimesh.util.concatenate(parts)
    _make_uv_textured_mesh(merged, color_rgb=(60, 145, 70))
    return _export_trimesh_with_extras([("Character", merged)], path)


def _build_tree_glb(path: Path) -> Path:
    trunk = trimesh.creation.cylinder(radius=0.09, height=1.2, sections=20)
    trunk.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2.0, [1, 0, 0]))
    trunk.apply_translation([0.0, 0.60, 0.0])

    # Multi-lobed foliage crown (R_haut >> R_bas)
    lobes = []
    for ox, oy, oz, r in [
        (0.0, 1.60, 0.0, 0.55),
        (0.45, 1.48, 0.0, 0.38),
        (-0.45, 1.48, 0.0, 0.38),
        (0.0, 1.48, 0.45, 0.38),
        (0.0, 1.48, -0.45, 0.38),
    ]:
        s = trimesh.creation.icosphere(subdivisions=2, radius=r)
        s.apply_translation([ox, oy, oz])
        lobes.append(s)

    tree = trimesh.util.concatenate([trunk, *lobes])
    _make_uv_textured_mesh(tree, color_rgb=(45, 130, 50))
    return _export_trimesh_with_extras([("Tree", tree)], path)


def _build_chest_glb(path: Path) -> Path:
    body = trimesh.creation.box(extents=[0.90, 0.48, 0.56])
    body.apply_translation([0.0, 0.24, 0.0])
    _make_uv_textured_mesh(body, color_rgb=(135, 85, 45))

    lid = trimesh.creation.box(extents=[0.92, 0.14, 0.58])
    lid.apply_translation([0.0, 0.55, 0.0])
    _make_uv_textured_mesh(lid, color_rgb=(160, 105, 55))

    return _export_trimesh_with_extras([("ChestBody", body), ("ChestLid", lid)], path)


def _build_vehicle_glb(path: Path) -> Path:
    chassis = trimesh.creation.box(extents=[0.90, 0.36, 1.80])
    chassis.apply_translation([0.0, 0.38, 0.0])
    _make_uv_textured_mesh(chassis, color_rgb=(190, 45, 45))

    parts: list[tuple[str, trimesh.Trimesh]] = [("Chassis", chassis)]
    for idx, (wx, wz) in enumerate([(-0.54, 0.58), (0.54, 0.58), (-0.54, -0.58), (0.54, -0.58)], start=1):
        wheel = trimesh.creation.cylinder(radius=0.22, height=0.14, sections=24)
        wheel.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2.0, [0, 1, 0]))
        wheel.apply_translation([wx, 0.22, wz])
        _make_uv_textured_mesh(wheel, color_rgb=(35, 35, 40))
        parts.append((f"WheelMesh_{idx}", wheel))
    return _export_trimesh_with_extras(parts, path)


def _build_sword_glb(path: Path) -> Path:
    blade = trimesh.creation.box(extents=[0.08, 1.20, 0.03])
    blade.apply_translation([0.0, 0.90, 0.0])
    guard = trimesh.creation.box(extents=[0.46, 0.06, 0.06])
    guard.apply_translation([0.0, 0.30, 0.0])
    grip = trimesh.creation.cylinder(radius=0.03, height=0.30, sections=14)
    grip.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2.0, [1, 0, 0]))
    grip.apply_translation([0.0, 0.15, 0.0])

    sword = trimesh.util.concatenate([grip, guard, blade])
    _make_uv_textured_mesh(sword, color_rgb=(180, 190, 205), with_color0=True)
    return _export_trimesh_with_extras([("Sword", sword)], path, add_color0=True)


def _build_winged_quadruped_glb(path: Path) -> Path:
    parts: list[trimesh.Trimesh] = []
    # Horizontal elongated body along Z
    body = trimesh.creation.box(extents=[0.34, 0.28, 0.92])
    body.apply_translation([0.0, 0.56, 0.0])
    parts.append(body)
    # Elevated head/neck at +Z
    head = trimesh.creation.icosphere(subdivisions=2, radius=0.14)
    head.apply_translation([0.0, 0.84, 0.52])
    parts.append(head)
    # 4 legs
    for lx in (-0.12, 0.12):
        for lz in (-0.32, 0.32):
            leg = trimesh.creation.cylinder(radius=0.048, height=0.46, sections=14)
            leg.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2.0, [1, 0, 0]))
            leg.apply_translation([lx, 0.23, lz])
            parts.append(leg)
    # Posterior tail at -Z
    tail = trimesh.creation.cone(radius=0.05, height=0.45, sections=12)
    tail.apply_transform(trimesh.transformations.rotation_matrix(-math.pi / 2.0, [1, 0, 0]))
    tail.apply_translation([0.0, 0.58, -0.66])
    parts.append(tail)
    # Dorsal bilateral wings
    for sx in (-1.0, 1.0):
        wing = trimesh.creation.box(extents=[0.65, 0.04, 0.28])
        wing.apply_translation([sx * 0.50, 0.72, -0.02])
        parts.append(wing)

    creature = trimesh.util.concatenate(parts)
    _make_uv_textured_mesh(creature, color_rgb=(90, 120, 185))
    return _export_trimesh_with_extras([("WingedCreature", creature)], path)


def _rotate_bone_and_measure_displacement(glb_path: Path, bone_substring: str, angle_rad: float = 0.55) -> tuple[float, float]:
    """Rotate the first matching child joint node using semantic_animation and measure vertex displacement."""
    doc, blob = glb_io.load(glb_path)
    doc = semantic_animation.canonical_trs(doc)
    skin_joints = set(doc["skins"][0]["joints"])
    target_node = None
    for j in doc["skins"][0]["joints"]:
        nm = str(doc["nodes"][j].get("name") or "").lower()
        if bone_substring.lower() in nm:
            target_node = j
            break
    if target_node is None:
        # Pick first child joint node
        for j in doc["skins"][0]["joints"]:
            if any(j in (doc["nodes"][p].get("children") or []) for p in skin_joints):
                target_node = j
                break
    assert target_node is not None, "No rotatable child joint found"

    plan = {
        "schema": "aurora.joint-plan.v1",
        "duration_seconds": 1.0,
        "loop": False,
        "requirements": ["test rotation"],
        "tracks": [
            {
                "node": int(target_node),
                "path": "rotation",
                "samples": [[0.0, [0.0, 0.0, 0.0]], [1.0, [angle_rad, 0.25 * angle_rad, 0.0]]],
            }
        ],
    }
    p_rest = semantic_animation.skin_samples(doc, blob, doc["nodes"])
    p_posed = semantic_animation.skin_samples(doc, blob, semantic_animation.posed_nodes(doc, plan, 1.0))
    assert np.isfinite(p_posed).all(), "Skinned vertices contain NaN/Inf after bone rotation"
    disp = np.linalg.norm(p_posed - p_rest, axis=1)
    return float(disp.max()), float(disp.min())


# ---------------------------------------------------------------------------
#  1. Intent Detection Tests
# ---------------------------------------------------------------------------

def test_detect_rig_only_request_cases():
    # Animation ON without movement -> rig_only=True
    for p in (
        "Bowser en entier",
        "un arbre",
        "une épée",
        "un personnage debout pour blender",
        "statique en entier animation on",
        "un loup quadrupède",
        "style dessin animé personnage",
        "rigging pour unity",
    ):
        res = ugr.detect_rig_only_request(p, animation_flag="on")
        assert res["animation_enabled"] is True, p
        assert res["has_explicit_motion"] is False, (p, res)
        assert res["rig_only"] is True, (p, res)

    # Placeholder motion prompts must be ignored
    for ph in ("animation demandee", "animation", "on", "rigging"):
        res = ugr.detect_rig_only_request("Bowser en entier", animation_flag="on", motion_prompt=ph)
        assert res["rig_only"] is True, (ph, res)

    # Explicit movement verbs -> rig_only=False
    for p in (
        "Zig qui court",
        "un arbre qui oscille au vent",
        "un coffre qui s'ouvre",
        "a knight walking forward",
        "drone hovering",
    ):
        res = ugr.detect_rig_only_request(p, animation_flag="on")
        assert res["animation_enabled"] is True, p
        assert res["has_explicit_motion"] is True, (p, res)
        assert res["rig_only"] is False, (p, res)

    # Animation OFF -> rig_only=False even without motion
    res_off = ugr.detect_rig_only_request("un arbre", animation_flag="off")
    assert res_off["animation_enabled"] is False
    assert res_off["rig_only"] is False

    res_run_off = ugr.detect_rig_only_request("Zig qui court", animation_flag="off")
    assert res_run_off["animation_enabled"] is False
    assert res_run_off["has_explicit_motion"] is True
    assert res_run_off["rig_only"] is False

    # Structured LLM demand reading aurora.lecture-demande.v2
    reading_static = {
        "schema": "aurora.lecture-demande.v2",
        "source": "llm",
        "sujet": "Bowser en entier",
        "mouvement": "",
        "sujets": [{"nom": "Bowser", "mouvement": ""}],
    }
    res_llm_static = ugr.detect_rig_only_request("Bowser en entier", animation_flag="on", request_reading=reading_static)
    assert res_llm_static["rig_only"] is True
    assert res_llm_static["detection_basis"] == "request_reading_llm_no_motion"

    reading_moving = {
        "schema": "aurora.lecture-demande.v2",
        "source": "llm",
        "sujet": "Zig",
        "mouvement": "",
        "sujets": [{"nom": "Zig", "mouvement": "courir"}],
    }
    res_llm_mov = ugr.detect_rig_only_request("Zig", animation_flag="on", request_reading=reading_moving)
    assert res_llm_mov["rig_only"] is False
    assert res_llm_mov["has_explicit_motion"] is True
    assert res_llm_mov["motion_phrase"] == "courir"


# ---------------------------------------------------------------------------
#  2. Universal 4-Family Rigging + Invariant Verification + Deformation
# ---------------------------------------------------------------------------

def test_rig_universal_4_families_strict_invariants(tmp_path):
    cases = [
        ("biped", _build_biped_glb(tmp_path / "biped.glb", with_tail=True), "un personnage avec queue", "biped_humanoid", "UpperArm"),
        ("quadruped", _build_winged_quadruped_glb(tmp_path / "quad.glb"), "un dragon quadrupède ailé", "quadruped_creature", "Wing_01"),
        ("tree", _build_tree_glb(tmp_path / "tree.glb"), "un arbre", "botanical_branching", "Branch_"),
        ("chest", _build_chest_glb(tmp_path / "chest.glb"), "un coffre", "articulated_multiparts", "Lid_"),
        ("vehicle", _build_vehicle_glb(tmp_path / "vehicle.glb"), "un véhicule", "articulated_multiparts", "Wheel_"),
        ("sword", _build_sword_glb(tmp_path / "sword.glb"), "une épée", "axial_deformable", "Segment_03"),
    ]

    for tag, in_glb, prompt, expected_family, child_bone_token in cases:
        out_glb = tmp_path / f"{tag}_rigged.glb"
        res = ugr.rig_glb_universally(
            in_glb,
            out_glb,
            prompt=prompt,
            rig_only=True,
            prefer_blender=False,
        )
        assert res["ok"] is True, (tag, res)
        assert res["family"] == expected_family, (tag, res)
        assert res["skin_count"] >= 1
        assert res["bone_count"] >= 4 if tag != "chest" else res["bone_count"] >= 2
        assert res["vertex_coverage_pct"] == 100.0
        assert res["max_weight_sum_error"] < 1e-5
        assert res["min_weight_value"] >= 0.0
        assert res["max_rest_displacement_ratio"] < 1e-5
        assert res["animations_count"] == 0
        assert res["materials_preserved"] is True
        assert res["uvs_preserved"] is True
        assert res["textures_preserved"] is True
        assert 5123 in res["joints_component_types"]
        assert 5126 in res["weights_component_types"]
        assert isinstance(res.get("user_message_fr"), str) and "Modèle bien riggé" in res["user_message_fr"]

        if tag == "sword":
            assert res["vertex_colors_preserved"] is True

        # Verify actual child bone pose deformation produces finite non-zero motion
        max_disp, min_disp = _rotate_bone_and_measure_displacement(out_glb, child_bone_token)
        assert max_disp > 0.03, (tag, max_disp)
        if tag in ("chest", "vehicle", "tree"):
            # Anchored root body/foot stays fixed when child lid/wheel/branch rotates
            assert min_disp < 1e-4, (tag, min_disp)

    # Extra check: quadruped wings & tail detected
    quad_doc, _ = glb_io.load(tmp_path / "quadruped_rigged.glb")
    quad_names = {n.get("name") for n in quad_doc["nodes"]}
    assert {"L_Wing_01", "R_Wing_01", "Tail_01", "L_FrontLeg_Upper", "R_HindLeg_Upper"}.issubset(quad_names)

    # Extra check: lid hinge pivot sits near contact rim (not top center), wheels sit at wheel centroids
    chest_doc, _ = glb_io.load(tmp_path / "chest_rigged.glb")
    lid_node = next(n for n in chest_doc["nodes"] if str(n.get("name", "")).startswith("Lid_"))
    root_main = next(n for n in chest_doc["nodes"] if n.get("name") == "Root_Main")
    lid_world_z = root_main["translation"][2] + lid_node["translation"][2]
    assert lid_world_z < -0.15, f"Expected chest lid hinge pivot at posterior rim (-Z), got z={lid_world_z}"


def test_reuses_existing_valid_skin_and_strips_animations(tmp_path):
    tree_in = _build_tree_glb(tmp_path / "tree_raw.glb")
    rigged_first = tmp_path / "tree_rig1.glb"
    ugr.rig_glb_universally(tree_in, rigged_first, prompt="un arbre", rig_only=True, prefer_blender=False)

    # Inject a fake temporal animation clip onto the valid rigged GLB
    doc, blob = glb_io.load(rigged_first)
    doc["animations"] = [{"name": "parasitic_clip", "channels": [], "samplers": []}]
    with_anim = tmp_path / "tree_with_anim.glb"
    glb_io.save(with_anim, doc, blob)

    rigged_second = tmp_path / "tree_rig2.glb"
    res = ugr.rig_glb_universally(with_anim, rigged_second, prompt="un arbre", rig_only=True, prefer_blender=False)
    assert res["ok"] is True
    assert res["engine"] == "existing_skin_preserved"
    assert res["animations_count"] == 0


# ---------------------------------------------------------------------------
#  3. Integration: semantic_animation + mesh_acceptance_gate + CLI
# ---------------------------------------------------------------------------

def test_semantic_animation_rig_only_and_non_humanoid_motion(tmp_path, monkeypatch):
    tree_in = _build_tree_glb(tmp_path / "tree_src.glb")
    out_rig_only = tmp_path / "tree_rig_only.glb"

    # 1) Explicit --mode rig_only
    rep = semantic_animation.animate_existing(
        tree_in,
        out_rig_only,
        prompt="un arbre",
        model="offline",
        mode="rig_only",
        subject="auto",
    )
    assert rep["ok"] is True
    assert rep["rig_only"] is True
    assert rep["measurements"]["channels"] == 0
    assert rep["measurements"]["skins"] >= 1
    assert rep["measurements"]["joints"] >= 6
    assert "Modèle bien riggé" in rep["user_message_fr"]
    assert out_rig_only.with_suffix(".motion.json").is_file()

    # 2) mode="animation" with NO movement verb auto-routes to rig_only
    out_auto_rig = tmp_path / "tree_auto_rig.glb"
    rep2 = semantic_animation.animate_existing(
        tree_in,
        out_auto_rig,
        prompt="un arbre en entier",
        model="offline",
        mode="animation",
        subject="auto",
    )
    assert rep2["ok"] is True
    assert rep2["rig_only"] is True
    assert rep2["measurements"]["channels"] == 0

    # 3) mode="animation" WITH real movement on non-humanoid rigs tree first + animates it
    # Mock model_json to simulate offline LLM so deduce_freeform_physical_plan runs deterministically
    monkeypatch.setattr(semantic_animation, "model_json", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("offline")))
    out_wind = tmp_path / "tree_wind.glb"
    rep3 = semantic_animation.animate_existing(
        tree_in,
        out_wind,
        prompt="un arbre qui oscille au vent",
        model="offline",
        mode="animation",
        subject="auto",
    )
    assert rep3["ok"] is True
    assert rep3.get("rig_only") is not True
    assert rep3["measurements"]["temporal_displacement"] > 0.01
    doc_w, _ = glb_io.load(out_wind)
    assert len(doc_w.get("skins") or []) >= 1
    assert len(doc_w.get("animations") or []) >= 1

    # 4) deliver_existing packages rig_only cleanly without touching source
    monkeypatch.setenv("AURORA_LIVRAISON_PREVIEWS", "0")
    deliv = semantic_animation.deliver_existing(
        tree_in,
        tmp_path / "run_rig_only",
        "run_rig_only",
        "un arbre",
        "offline",
        mode="rig_only",
        subject="auto",
    )
    assert deliv["ok"] is True
    assert Path(deliv["final_mesh"]).is_file()


def test_mesh_acceptance_gate_rig_only_modes(tmp_path):
    tree_raw = _build_tree_glb(tmp_path / "tree_raw.glb")
    tree_rigged = tmp_path / "tree_rigged.glb"
    ugr.rig_glb_universally(tree_raw, tree_rigged, prompt="un arbre", rig_only=True, prefer_blender=False)

    # Static unrigged mesh must fail --rig-only
    rep_fail = mesh_acceptance_gate.evaluate_acceptance(tree_raw, "un arbre", expected_kind="generic", rig_only=True)
    assert rep_fail["acceptance_ok"] is False
    assert any("rig-only" in f.lower() for f in rep_fail["hard_failures"])

    # Rigged mesh with 0 animations passes when rig_only=True
    rep_ok_flag = mesh_acceptance_gate.evaluate_acceptance(tree_rigged, "un arbre", expected_kind="generic", rig_only=True)
    assert rep_ok_flag["rig_audit"]["has_valid_rig"] is True
    assert not any("rig-only" in f.lower() or "motion required" in f.lower() for f in rep_ok_flag["hard_failures"])

    # Auto-detects extras.aurora_rig.rig_only == True when prompt has no kinetic verb
    rep_ok_auto = mesh_acceptance_gate.evaluate_acceptance(tree_rigged, "un arbre", expected_kind="generic")
    assert rep_ok_auto["expectations"].get("wants_rig_only") is True
    assert not any("motion required" in f.lower() for f in rep_ok_auto["hard_failures"])

    # If prompt explicitly requests motion ("qui oscille"), auto rig_only MUST NOT waive animation!
    rep_reject_motion = mesh_acceptance_gate.evaluate_acceptance(tree_rigged, "un arbre qui oscille", expected_kind="generic")
    assert rep_reject_motion["acceptance_ok"] is False
    assert any("motion required" in f.lower() for f in rep_reject_motion["hard_failures"])

    # CLI --rig-only flag check
    cli_proc = subprocess.run(
        [sys.executable, str(SERVICES_DIR / "mesh_acceptance_gate.py"), "--mesh", str(tree_rigged), "--prompt", "un arbre", "--rig-only"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cli_proc.returncode == 0
    cli_json = json.loads(cli_proc.stdout)
    assert cli_json["rig_audit"]["has_valid_rig"] is True


# ---------------------------------------------------------------------------
#  4. Real Blender 5.1.1 Integration Tests (when Blender is installed)
# ---------------------------------------------------------------------------

def _find_blender_bin() -> str | None:
    cand = Path("/home/juan/.local/bin/blender")
    if cand.is_file():
        return str(cand)
    return shutil.which("blender")


def test_blender_real_import_armature_and_vertex_groups(tmp_path):
    blender = _find_blender_bin()
    if not blender:
        pytest.skip("Blender binary not available on machine")

    # Test Blender 5.1.1 import across all 4 families produced by universal_gltf_rigger
    models = {
        "biped": (_build_biped_glb(tmp_path / "bl_biped.glb"), "un personnage", "biped_humanoid"),
        "tree": (_build_tree_glb(tmp_path / "bl_tree.glb"), "un arbre", "botanical_branching"),
        "chest": (_build_chest_glb(tmp_path / "bl_chest.glb"), "un coffre", "articulated_multiparts"),
        "sword": (_build_sword_glb(tmp_path / "bl_sword.glb"), "une épée", "axial_deformable"),
    }

    rigged_paths: dict[str, tuple[Path, list[str]]] = {}
    for name, (src, prompt, expected_fam) in models.items():
        dst = tmp_path / f"bl_{name}_rigged.glb"
        res = ugr.rig_glb_universally(src, dst, prompt=prompt, rig_only=True, prefer_blender=False)
        assert res["family"] == expected_fam
        rigged_paths[name] = (dst, res["joint_names"])

    verify_script = tmp_path / "blender_verify_import.py"
    verify_script.write_text(
        "import bpy, json, sys\n"
        "args = sys.argv[sys.argv.index('--') + 1:]\n"
        "results = {}\n"
        "for item in args:\n"
        "    name, path = item.split('=', 1)\n"
        "    bpy.ops.wm.read_factory_settings(use_empty=True)\n"
        "    bpy.ops.import_scene.gltf(filepath=path)\n"
        "    arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']\n"
        "    meshes = [o for o in bpy.data.objects if o.type == 'MESH' and o.name != 'Icosphere']\n"
        "    bones = sorted([b.name for a in arms for b in a.data.bones])\n"
        "    vgroups = sorted({vg.name for m in meshes for vg in m.vertex_groups})\n"
        "    arm_mods = sum(1 for m in meshes for mod in m.modifiers if mod.type == 'ARMATURE')\n"
        "    actions = len(bpy.data.actions)\n"
        "    results[name] = {'armatures': len(arms), 'bones': bones, 'vgroups': vgroups, 'arm_mods': arm_mods, 'actions': actions}\n"
        "print('BLENDER_IMPORT_CHECK ' + json.dumps(results))\n",
        encoding="utf-8",
    )

    cli_args = [f"{k}={p}" for k, (p, _) in rigged_paths.items()]
    proc = subprocess.run(
        [blender, "--background", "--factory-startup", "--python", str(verify_script), "--", *cli_args],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    marker = next((line for line in proc.stdout.splitlines() if line.startswith("BLENDER_IMPORT_CHECK ")), None)
    assert marker is not None, proc.stdout
    parsed = json.loads(marker.split(" ", 1)[1])

    for name, (_, expected_bones) in rigged_paths.items():
        info = parsed[name]
        assert info["armatures"] >= 1, (name, info)
        assert info["arm_mods"] >= 1, (name, info)
        assert info["actions"] == 0, (name, info)
        for bone_name in expected_bones:
            assert bone_name in info["bones"], (name, bone_name, info["bones"])
            assert bone_name in info["vgroups"], (name, bone_name, info["vgroups"])


def test_blender_rigify_autorig_rig_only_and_draco_roundtrip(tmp_path):
    blender = _find_blender_bin()
    if not blender:
        pytest.skip("Blender binary not available on machine")

    # 1. Real rigify_autorig.py --rig-only check via universal_gltf_rigger (prefer_blender=True)
    biped = _build_biped_glb(tmp_path / "biped_bl.glb", with_tail=False)
    rigged_bl = tmp_path / "biped_bl_rigged.glb"
    res = ugr.rig_glb_universally(biped, rigged_bl, prompt="un personnage humanoïde", subject_kind="humanoid", rig_only=True, prefer_blender=True)
    assert res["ok"] is True
    assert res["animations_count"] == 0
    assert res["vertex_coverage_pct"] == 100.0
    assert res["max_rest_displacement_ratio"] < 1e-5
    assert res["materials_preserved"] is True
    assert res["uvs_preserved"] is True

    # 2. Draco decompression test via Blender export -> universal_gltf_rigger
    sword = _build_sword_glb(tmp_path / "sword_raw.glb")
    sword_draco = tmp_path / "sword_draco.glb"
    draco_script = tmp_path / "make_draco.py"
    draco_script.write_text(
        "import bpy, sys\n"
        "src, dst = sys.argv[sys.argv.index('--') + 1:][:2]\n"
        "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
        "bpy.ops.import_scene.gltf(filepath=src)\n"
        "bpy.ops.export_scene.gltf(filepath=dst, export_format='GLB', export_draco_mesh_compression_enable=True)\n",
        encoding="utf-8",
    )
    d_proc = subprocess.run(
        [blender, "--background", "--factory-startup", "--python", str(draco_script), "--", str(sword), str(sword_draco)],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    if d_proc.returncode == 0 and sword_draco.is_file():
        draco_json = ugr._read_glb_json_loose(sword_draco)
        assert "KHR_draco_mesh_compression" in (draco_json.get("extensionsUsed") or [])
        sword_rigged = tmp_path / "sword_draco_rigged.glb"
        d_res = ugr.rig_glb_universally(sword_draco, sword_rigged, prompt="une épée", rig_only=True, prefer_blender=False)
        assert d_res["ok"] is True
        assert d_res["decompressed"] is True
        assert d_res["uvs_preserved"] is True
        assert d_res["materials_preserved"] is True
        assert d_res["vertex_coverage_pct"] == 100.0
        assert d_res["animations_count"] == 0

    # 3. Direct CLI tests for rigify_autorig --rig-only, universal_gltf_rigger, semantic_animation --mode rig_only
    cli_rigify_out = tmp_path / "cli_rigify.glb"
    r_proc = subprocess.run(
        [sys.executable, str(SERVICES_DIR / "rigify_autorig.py"), "--input", str(biped), "--output", str(cli_rigify_out), "--rig-only"],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert r_proc.returncode == 0, r_proc.stderr + r_proc.stdout
    r_json = json.loads(r_proc.stdout.strip().splitlines()[-1])
    assert r_json["ok"] is True and r_json["rig_only"] is True and r_json["animated"] is False
    r_doc, _ = glb_io.load(cli_rigify_out)
    assert len(r_doc.get("skins") or []) >= 1 and len(r_doc.get("animations") or []) == 0


def test_cli_universal_rigger_and_semantic_rig_only(tmp_path):
    tree = _build_tree_glb(tmp_path / "cli_tree.glb")
    out_ugr = tmp_path / "cli_tree_ugr.glb"
    u_proc = subprocess.run(
        [
            sys.executable,
            str(SERVICES_DIR / "universal_gltf_rigger.py"),
            "--input", str(tree),
            "--output", str(out_ugr),
            "--prompt", "un arbre",
            "--rig-only",
            "--no-blender",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert u_proc.returncode == 0, u_proc.stderr + u_proc.stdout
    u_json = json.loads(u_proc.stdout.strip().splitlines()[-1])
    assert u_json["ok"] is True and u_json["family"] == "botanical_branching" and u_json["animations_count"] == 0

    out_sem = tmp_path / "cli_tree_sem.glb"
    s_proc = subprocess.run(
        [
            sys.executable,
            str(SERVICES_DIR / "semantic_animation.py"),
            "--input", str(tree),
            "--output", str(out_sem),
            "--prompt", "un arbre",
            "--model", "offline",
            "--mode", "rig_only",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert s_proc.returncode == 0, s_proc.stderr + s_proc.stdout
    s_json = json.loads(s_proc.stdout.strip().splitlines()[-1])
    assert s_json["ok"] is True and s_json["rig_only"] is True and s_json["measurements"]["channels"] == 0


def test_multi_character_independent_armatures_rig_and_merge(tmp_path):
    char1 = _build_biped_glb(tmp_path / "char1.glb", with_tail=True)
    char2 = _build_biped_glb(tmp_path / "char2.glb", with_tail=False)
    # Offset char1 to x = -0.6 and char2 to x = +0.6 via root placement nodes (exact trellis_multi_character pattern)
    from trellis_multi_character import exporter_personnage_place

    p1 = tmp_path / "placed_1.glb"
    p2 = tmp_path / "placed_2.glb"
    exporter_personnage_place(char1, p1, 0.85, [-0.60, 0.0, 0.0])
    exporter_personnage_place(char2, p2, 0.90, [0.60, 0.0, 0.0])

    merged_out = tmp_path / "duo_rigged.glb"
    rep = ugr.rig_multi_character_glbs(
        [{"index": 0, "glb": str(p1)}, {"index": 1, "glb": str(p2)}],
        merged_out,
        sujets_contrat=[{"nom": "Zig", "nature_en": "character"}, {"nom": "Sharko", "nature_en": "character"}],
        attribution=[0, 1],
        rig_only=True,
        prefer_blender=False,
    )
    assert rep["ok"] is True, rep
    assert rep["multi_character"] is True
    assert rep["character_count"] == 2
    assert rep["skin_count"] == 2
    assert rep["bone_count"] >= 32
    assert rep["vertex_coverage_pct"] == 100.0
    assert rep["max_rest_displacement_ratio"] < 1e-5
    assert rep["animations_count"] == 0
    assert "2 squelettes indépendants" in rep["user_message_fr"]

    doc_m, _ = glb_io.load(merged_out)
    skin_names = [s.get("name", "") for s in doc_m.get("skins") or []]
    assert len(skin_names) == 2
    assert skin_names[0].startswith("Char01_") and skin_names[1].startswith("Char02_")


def _build_clothed_longhair_eared_biped_glb(out_path: Path, *, with_cape: bool = False) -> Path:
    parts = []
    rot_vert = trimesh.transformations.rotation_matrix(math.pi * 0.5, [1, 0, 0])
    rot_horiz_x = trimesh.transformations.rotation_matrix(math.pi * 0.5, [0, 1, 0])
    # Torso, neck, skull (note: trimesh capsules are Z-aligned, so rot_vert places them upright along +Y!)
    torso = trimesh.creation.capsule(radius=0.17, height=0.52, count=[14, 14])
    torso.apply_transform(rot_vert)
    torso.apply_translation([0.0, 1.08, 0.0])
    parts.append(torso)
    neck = trimesh.creation.cylinder(radius=0.055, height=0.14, sections=16)
    neck.apply_transform(rot_vert)
    neck.apply_translation([0.0, 1.44, 0.0])
    parts.append(neck)
    head = trimesh.creation.icosphere(subdivisions=3, radius=0.13)
    head.apply_translation([0.0, 1.62, 0.0])
    parts.append(head)
    # Bilateral arms along +-X & vertical legs along +Y
    for sx in (-1.0, 1.0):
        arm = trimesh.creation.capsule(radius=0.052, height=0.46, count=[10, 10])
        arm.apply_transform(rot_horiz_x)
        arm.apply_translation([sx * 0.44, 1.28, 0.0])
        parts.append(arm)
        leg = trimesh.creation.capsule(radius=0.072, height=0.68, count=[10, 10])
        leg.apply_transform(rot_vert)
        leg.apply_translation([sx * 0.13, 0.42, 0.0])
        parts.append(leg)

    # Tall bilateral floppy/rabbit ears above skull crown (2 distinct X clusters)
    for sx in (-1.0, 1.0):
        ear = trimesh.creation.capsule(radius=0.040, height=0.32, count=[10, 10])
        ear.apply_transform(rot_vert)
        ear.apply_translation([sx * 0.09, 1.88, -0.01])
        parts.append(ear)

    # Long posterior ponytail / hair hanging down behind neck & upper back
    hair = trimesh.creation.capsule(radius=0.062, height=0.34, count=[12, 12])
    hair.apply_transform(rot_vert)
    hair.apply_transform(trimesh.transformations.rotation_matrix(0.18, [1, 0, 0]))
    hair.apply_translation([0.0, 1.38, -0.22])
    parts.append(hair)

    # Ventral dangling scarf flap over upper chest
    scarf = trimesh.creation.box(extents=[0.10, 0.24, 0.05]).subdivide()
    scarf.apply_translation([0.0, 1.28, 0.22])
    parts.append(scarf)

    # Flared skirt / t-shirt hem bell (wide circular rim down at y=0.60, narrow waist up inside torso)
    hem_ring = trimesh.creation.cone(radius=0.30, height=0.28, sections=28)
    hem_ring.apply_transform(trimesh.transformations.rotation_matrix(-math.pi * 0.5, [1, 0, 0]))
    hem_ring.apply_translation([0.0, 0.60, 0.0])
    parts.append(hem_ring)

    if with_cape:
        # Subdivided wide cloth cape sheet behind torso/pelvis (above ankles)
        cape = trimesh.creation.box(extents=[0.52, 0.84, 0.035]).subdivide().subdivide()
        cape.apply_translation([0.0, 0.82, -0.26])
        parts.append(cape)

    combined = trimesh.util.concatenate(parts)
    scene = trimesh.Scene()
    scene.add_geometry(combined, node_name="StyledCharacter", geom_name="StyledCharacter")
    out_path.write_bytes(trimesh.exchange.gltf.export_glb(scene))
    return out_path


def test_biped_soft_secondary_chains_detection_and_weights(tmp_path):
    glb_path = _build_clothed_longhair_eared_biped_glb(tmp_path / "styled_biped.glb", with_cape=False)
    out_rig = tmp_path / "styled_biped_rig.glb"
    res = ugr.rig_glb_universally(
        glb_path,
        out_rig,
        prompt="personnage avec cheveux longs, oreilles, echarpe et t-shirt ample",
        rig_only=True,
        prefer_blender=False,
    )
    assert res["ok"] is True, res
    assert res["vertex_coverage_pct"] == 100.0
    assert res["max_weight_sum_error"] < 1e-5
    assert res["max_rest_displacement_ratio"] < 1e-5

    doc, blob = glb_io.load(out_rig)
    nodes = doc["nodes"]
    bone_names = {str(n.get("name") or "") for n in nodes}
    for required in ("Hair_01", "Hair_02", "L_Ear_01", "L_Ear_02", "R_Ear_01", "R_Ear_02", "Scarf_01", "Scarf_02", "Cloth_Hem_B", "Cloth_Hem_L", "Cloth_Hem_R"):
        assert required in bone_names, f"Missing expected secondary bone {required} in {sorted(bone_names)}"

    # Verify each secondary category actively weights surface vertices while sum(WEIGHTS_0)==1.0
    prim = doc["meshes"][0]["primitives"][0]
    j_arr = glb_io.accessor(doc, blob, prim["attributes"]["JOINTS_0"]).astype(int)
    w_arr = ugr._read_accessor_decoded(doc, blob, prim["attributes"]["WEIGHTS_0"])
    assert np.all(np.abs(w_arr.sum(axis=1) - 1.0) < 1e-5)
    skin_joints = doc["skins"][0]["joints"]
    j_name_by_slot = [str(nodes[j].get("name") or "") for j in skin_joints]
    for prefix in ("Hair_", "L_Ear_", "R_Ear_", "Scarf_", "Cloth_Hem_"):
        slots = [idx for idx, nm in enumerate(j_name_by_slot) if nm.startswith(prefix)]
        active = np.any(np.isin(j_arr, slots) & (w_arr > 0.05), axis=1).sum()
        assert int(active) >= 4, f"Secondary chain {prefix} holds too few active vertices ({active})"

    # Also verify pure-geometry cape detection (separate from hair!)
    cape_glb = _build_clothed_longhair_eared_biped_glb(tmp_path / "caped_biped.glb", with_cape=True)
    cape_rig = tmp_path / "caped_biped_rig.glb"
    res_c = ugr.rig_glb_universally(cape_glb, cape_rig, prompt="", rig_only=True, prefer_blender=False)
    assert res_c["ok"] is True
    c_doc, _ = glb_io.load(cape_rig)
    c_bones = {str(n.get("name") or "") for n in c_doc["nodes"]}
    assert {"Cape_01", "Cape_02"}.issubset(c_bones)


def test_no_false_positive_cape_on_tailless_or_round_back_biped(tmp_path: Path) -> None:
    """A round-back tall-eared biped with scarf must NOT trigger false Cape_01/02, and Head must own face/eyes."""
    rot_vert = trimesh.transformations.rotation_matrix(math.pi * 0.5, [1, 0, 0])
    rot_horiz_x = trimesh.transformations.rotation_matrix(math.pi * 0.5, [0, 1, 0])
    parts = []
    # Chubby/round back torso & buttocks WITHOUT cape or tail
    torso = trimesh.creation.icosphere(subdivisions=3, radius=0.26)
    torso.apply_scale([1.0, 1.35, 0.92])
    torso.apply_translation([0.0, 0.95, 0.0])
    parts.append(torso)
    # Round skull centered ~1.46
    head = trimesh.creation.icosphere(subdivisions=3, radius=0.16)
    head.apply_translation([0.0, 1.46, 0.0])
    parts.append(head)
    # Two very tall ears spanning ~36% of total height (above skull crown y=1.62 up to y=2.24)
    for sx in (-1.0, 1.0):
        ear = trimesh.creation.capsule(radius=0.045, height=0.52, count=[12, 12])
        ear.apply_transform(rot_vert)
        ear.apply_translation([sx * 0.095, 1.92, -0.01])
        parts.append(ear)
        arm = trimesh.creation.capsule(radius=0.055, height=0.38, count=[10, 10])
        arm.apply_transform(rot_horiz_x)
        arm.apply_translation([sx * 0.40, 1.15, 0.0])
        parts.append(arm)
        leg = trimesh.creation.capsule(radius=0.075, height=0.54, count=[10, 10])
        leg.apply_transform(rot_vert)
        leg.apply_translation([sx * 0.13, 0.34, 0.0])
        parts.append(leg)
    # Anterior scarf collar flap (+Z)
    scarf = trimesh.creation.box(extents=[0.11, 0.22, 0.055]).subdivide()
    scarf.apply_translation([0.0, 1.16, 0.27])
    parts.append(scarf)

    combined = trimesh.util.concatenate(parts)
    scene = trimesh.Scene()
    scene.add_geometry(combined, node_name="TallEarRoundBackBiped", geom_name="TallEarRoundBackBiped")
    in_glb = tmp_path / "round_back_tall_ears.glb"
    in_glb.write_bytes(trimesh.exchange.gltf.export_glb(scene))

    out_rig = tmp_path / "round_back_tall_ears_rig.glb"
    res = ugr.rig_glb_universally(
        in_glb,
        out_rig,
        prompt="personnage lapin avec longues oreilles et foulard rouge qui flotte",
        rig_only=True,
        prefer_blender=False,
    )
    assert res["ok"] is True, res
    assert res["vertex_coverage_pct"] == 100.0
    assert res["max_weight_sum_error"] < 1e-5

    doc, blob = glb_io.load(out_rig)
    nodes = doc["nodes"]
    bone_names = {str(n.get("name") or "") for n in nodes}
    assert "Cape_01" not in bone_names and "Cape_02" not in bone_names, f"False cape bones detected: {sorted(bone_names)}"
    assert {"L_Ear_01", "R_Ear_01"}.issubset(bone_names), f"Missing bilateral ear bones: {sorted(bone_names)}"

    # Head joint must stay centered on the skull/eyes (~1.40..1.58), NOT pushed up onto ear tips,
    # and must strongly own upper-front skull eye vertices (not stolen by Spine_02).
    name_to_idx = {str(n.get("name") or ""): i for i, n in enumerate(nodes)}
    worlds, _ = ugr._node_world_matrices(doc)
    head_y = float(worlds[name_to_idx["Head"]][1, 3])
    assert 1.32 <= head_y <= 1.62, f"Head drifted off skull onto tall ears: head_y={head_y:.3f}"

    prim = doc["meshes"][0]["primitives"][0]
    pos = glb_io.accessor(doc, blob, prim["attributes"]["POSITION"])
    j_arr = glb_io.accessor(doc, blob, prim["attributes"]["JOINTS_0"]).astype(int)
    w_arr = ugr._read_accessor_decoded(doc, blob, prim["attributes"]["WEIGHTS_0"])
    skin_joints = doc["skins"][0]["joints"]
    head_slots = [idx for idx, jn in enumerate(skin_joints) if str(nodes[jn].get("name") or "").startswith("Head")]
    eye_zone = (pos[:, 1] >= 1.42) & (pos[:, 1] <= 1.54) & (pos[:, 2] >= 0.08)
    assert int(eye_zone.sum()) >= 6
    head_w_eye = np.where(np.isin(j_arr[eye_zone], head_slots), w_arr[eye_zone], 0.0).sum(axis=1)
    assert float(head_w_eye.mean()) >= 0.65, f"Eyes not predominantly weighted by Head: mean={head_w_eye.mean():.3f}"




def test_la_raison_de_chaque_tentative_blender_est_gardee(tmp_path, monkeypatch):
    """Banc de nuit du 28/11/2026 (`personnage_invente_rig`) : MIA puis Rigify échouent, et seule la raison du
    DERNIER échec (Rigify) restait dans le rapport ; celle de MIA, le moteur qui donne clavicules et doigts, était
    perdue. Chaque tentative doit laisser son moteur et sa raison, dans l'ordre, jusque dans le rapport du rigger.
    Aucun Blender ni réseau n'est lancé : le sous-processus est simulé en échec, avec une sortie propre à chacun."""
    import rigify_autorig

    monkeypatch.setenv("AURORA_DISABLE_MIA_RIG", "0")
    monkeypatch.setattr(rigify_autorig, "find_blender", lambda: "/simule/blender")
    lances: list[list[str]] = []

    def echec(cmd, **_kw):
        lances.append(list(cmd))
        moteur = "MIA_SORTIE_SIMULEE" if "--use-mia" in cmd else "RIGIFY_SORTIE_SIMULEE"
        return subprocess.CompletedProcess(cmd, 3, stdout="", stderr=moteur)

    monkeypatch.setattr(ugr.subprocess, "run", echec)
    biped = _build_biped_glb(tmp_path / "biped.glb", with_tail=False)

    tentatives: list[dict] = []
    ok, verif, note = ugr._try_blender_rigify_rig_only(biped, tmp_path / "sortie.glb", "human", biped,
                                                       tentatives=tentatives)
    assert ok is False and verif is None
    assert [t["moteur"] for t in tentatives] == ["mia_mixamo_blender", "blender_rigify"]
    assert "MIA_SORTIE_SIMULEE" in tentatives[0]["raison"] and "RIGIFY_SORTIE_SIMULEE" in tentatives[1]["raison"]
    assert "MIA_SORTIE_SIMULEE" in note and "RIGIFY_SORTIE_SIMULEE" in note
    assert sum("--use-mia" in c for c in lances) == 1

    res = ugr.rig_glb_universally(biped, tmp_path / "rig.glb", prompt="un personnage", subject_kind="humanoid",
                                  rig_only=True, prefer_blender=True)
    assert res["engine"] == "pure_geometric_universal"
    assert [t["moteur"] for t in res["blender_attempts"]] == ["mia_mixamo_blender", "blender_rigify"]
    assert "MIA_SORTIE_SIMULEE" in res["blender_fallback_note"]
    assert "RIGIFY_SORTIE_SIMULEE" in res["blender_fallback_note"]
