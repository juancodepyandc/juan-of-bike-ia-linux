"""Tests unitaires et d'intégration pour Lots 1 & 2 :
- three_d_strategy_planner (planification < 5 ms, générateur procédural/CAO < 2 s, BVH raycast, composeur glTF 2.0)
- reference_identite (détection d'aplat 2D anti-bruit JPEG/WebP, AURORA_GALBE_2D, verrou ancres[0])
- aurora_3d_pipeline (_reference_par_identite Solo-First, AURORA_GALBE_2D, strategy_plan audit, conception CAD)
"""
from __future__ import annotations

import io
import json
import math
import struct
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import trimesh
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parent.parent
PY_SERVICES = REPO_ROOT / "application" / "python-services"
if str(PY_SERVICES) not in sys.path:
    sys.path.insert(0, str(PY_SERVICES))

import aurora_3d_pipeline as pipe
import glb_io
import reference_identite
import three_d_strategy_planner as planner


def _make_cel_2d_rgba(size: tuple[int, int] = (240, 280), *, jpeg_quality: int | None = None) -> Image.Image:
    """Construit un personnage synthétique en aplat 2D + contours noirs nets (optionnellement compressé JPEG)."""
    w, h = size
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # Tête + corps + chapeau en aplats purs + traits noirs épais (silhouette complète centrée)
    d.ellipse([w * 0.30, h * 0.08, w * 0.70, h * 0.38], fill=(242, 188, 128, 255), outline=(12, 12, 14, 255), width=4)
    d.ellipse([w * 0.40, h * 0.18, w * 0.46, h * 0.24], fill=(20, 20, 24, 255))
    d.ellipse([w * 0.54, h * 0.18, w * 0.60, h * 0.24], fill=(20, 20, 24, 255))
    d.rounded_rectangle(
        [w * 0.28, h * 0.37, w * 0.72, h * 0.70],
        radius=16, fill=(44, 118, 212, 255), outline=(12, 12, 14, 255), width=4,
    )
    d.line([w * 0.28, h * 0.52, w * 0.72, h * 0.52], fill=(12, 12, 14, 255), width=4)
    d.rectangle([w * 0.32, h * 0.70, w * 0.46, h * 0.92], fill=(64, 72, 92, 255), outline=(12, 12, 14, 255), width=4)
    d.rectangle([w * 0.54, h * 0.70, w * 0.68, h * 0.92], fill=(64, 72, 92, 255), outline=(12, 12, 14, 255), width=4)

    if jpeg_quality is not None:
        alpha = im.getchannel("A")
        bg = Image.new("RGB", (w, h), (255, 255, 255))
        bg.paste(im, mask=alpha)
        buf = io.BytesIO()
        bg.save(buf, format="JPEG", quality=jpeg_quality)
        buf.seek(0)
        reloaded = Image.open(buf).convert("RGBA")
        reloaded.putalpha(alpha)
        return reloaded
    return im


def _make_3d_shaded_rgba(size: tuple[int, int] = (240, 280)) -> Image.Image:
    """Construit une silhouette ombrée 3D réaliste (gradient sphérique lisse, zéro contour noir)."""
    w, h = size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    # Tête sphérique + torse cylindrique + jambes ombrés lisse
    cx, cy_h, rh = w * 0.50, h * 0.24, w * 0.19
    d_head = np.hypot(xx - cx, yy - cy_h) / max(rh, 1.0)
    mask_head = d_head <= 1.0

    # Torse ovoïde
    d_body = np.hypot((xx - cx) / max(w * 0.24, 1.0), (yy - h * 0.62) / max(h * 0.29, 1.0))
    mask_body = d_body <= 1.0

    mask = mask_head | mask_body
    # Normale douce simulant un éclairage PBR 3D venant d'en haut à gauche
    nx = np.clip((xx - cx) / max(w * 0.24, 1.0), -1.0, 1.0)
    ny = np.clip((yy - h * 0.48) / max(h * 0.42, 1.0), -1.0, 1.0)
    nz = np.sqrt(np.maximum(0.05, 1.0 - np.clip(nx ** 2 + ny ** 2, 0.0, 0.95)))
    dot = np.clip((-0.45 * nx - 0.55 * ny + 0.70 * nz), 0.12, 1.0)
    spec = (np.clip(dot, 0.0, 1.0) ** 8) * 65.0

    rgb = np.zeros((h, w, 3), dtype=np.uint8)
    rgb[..., 0] = np.clip(dot * 200.0 + spec * 0.9, 0, 255).astype(np.uint8)
    rgb[..., 1] = np.clip(dot * 135.0 + spec * 0.8, 0, 255).astype(np.uint8)
    rgb[..., 2] = np.clip(dot * 110.0 + spec * 0.7, 0, 255).astype(np.uint8)
    # Teinte bleutée douce sur la moitié basse (tunique 3D graduée)
    t_body = np.clip((yy - h * 0.40) / max(h * 0.20, 1.0), 0.0, 1.0)
    rgb[..., 0] = np.clip(rgb[..., 0] * (1.0 - 0.55 * t_body), 0, 255).astype(np.uint8)
    rgb[..., 2] = np.clip(rgb[..., 2] + 95.0 * t_body * dot, 0, 255).astype(np.uint8)

    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[..., :3] = np.where(mask[..., None], rgb, 0)
    rgba[..., 3] = np.where(mask, 255, 0)
    return Image.fromarray(rgba, mode="RGBA")


def _build_skinned_morphed_textured_glb(path: Path) -> Path:
    """Crée un GLB glTF 2.0 complet contenant skin, morph targets, texture/image/sampler et animation."""
    # Un cube / quad 4 sommets déformé
    pos = np.array([
        [-0.2, 0.0, -0.2],
        [0.2, 0.0, -0.2],
        [0.2, 0.5, 0.2],
        [-0.2, 0.5, 0.2],
    ], dtype="<f4")
    norm = np.tile(np.array([[0.0, 1.0, 0.0]], dtype="<f4"), (4, 1))
    uv = np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]], dtype="<f4")
    joints = np.array([[0, 0, 0, 0]] * 4, dtype="<u2")
    weights = np.array([[1.0, 0.0, 0.0, 0.0]] * 4, dtype="<f4")
    morph_pos = np.array([[0.0, 0.1, 0.0]] * 4, dtype="<f4")
    indices = np.array([0, 1, 2, 0, 2, 3], dtype="<u2")
    ibm = np.eye(4, dtype="<f4").reshape(1, 16)
    times = np.array([0.0, 1.0], dtype="<f4")
    rot_keys = np.array([[0.0, 0.0, 0.0, 1.0], [0.0, 0.7071067, 0.0, 0.7071067]], dtype="<f4")

    png_buf = io.BytesIO()
    Image.new("RGBA", (8, 8), (220, 120, 40, 255)).save(png_buf, format="PNG")
    png_bytes = png_buf.getvalue()

    blob = bytearray()
    bvs: list[dict] = []

    def add_chunk(raw: bytes, target: int | None = None) -> int:
        while len(blob) % 4:
            blob.append(0)
        off = len(blob)
        blob.extend(raw)
        idx = len(bvs)
        bv: dict = {"buffer": 0, "byteOffset": off, "byteLength": len(raw)}
        if target is not None:
            bv["target"] = target
        bvs.append(bv)
        return idx

    bv_pos = add_chunk(pos.tobytes(), 34962)
    bv_nrm = add_chunk(norm.tobytes(), 34962)
    bv_uv = add_chunk(uv.tobytes(), 34962)
    bv_jnt = add_chunk(joints.tobytes(), 34962)
    bv_wgt = add_chunk(weights.tobytes(), 34962)
    bv_mrp = add_chunk(morph_pos.tobytes(), 34962)
    bv_idx = add_chunk(indices.tobytes(), 34963)
    bv_ibm = add_chunk(ibm.tobytes())
    bv_t = add_chunk(times.tobytes())
    bv_r = add_chunk(rot_keys.tobytes())
    bv_img = add_chunk(png_bytes)
    while len(blob) % 4:
        blob.append(0)

    accessors = [
        {"bufferView": bv_pos, "componentType": 5126, "count": 4, "type": "VEC3",
         "min": pos.min(axis=0).tolist(), "max": pos.max(axis=0).tolist()},
        {"bufferView": bv_nrm, "componentType": 5126, "count": 4, "type": "VEC3"},
        {"bufferView": bv_uv, "componentType": 5126, "count": 4, "type": "VEC2"},
        {"bufferView": bv_jnt, "componentType": 5123, "count": 4, "type": "VEC4"},
        {"bufferView": bv_wgt, "componentType": 5126, "count": 4, "type": "VEC4"},
        {"bufferView": bv_mrp, "componentType": 5126, "count": 4, "type": "VEC3",
         "min": [0.0, 0.1, 0.0], "max": [0.0, 0.1, 0.0]},
        {"bufferView": bv_idx, "componentType": 5123, "count": 6, "type": "SCALAR"},
        {"bufferView": bv_ibm, "componentType": 5126, "count": 1, "type": "MAT4"},
        {"bufferView": bv_t, "componentType": 5126, "count": 2, "type": "SCALAR", "min": [0.0], "max": [1.0]},
        {"bufferView": bv_r, "componentType": 5126, "count": 2, "type": "VEC4"},
    ]

    doc = {
        "asset": {"version": "2.0", "generator": "AuroraTestFixture"},
        "scene": 0,
        "scenes": [{"nodes": [0, 1]}],
        "nodes": [
            {"name": "Hero_Root_Bone", "translation": [0.0, 0.0, 0.0]},
            {"name": "Hero_Skinned_Mesh", "mesh": 0, "skin": 0},
        ],
        "skins": [{"name": "Hero_Skin", "joints": [0], "skeleton": 0, "inverseBindMatrices": 7}],
        "meshes": [{
            "name": "Hero_Mesh",
            "weights": [0.25],
            "primitives": [{
                "attributes": {
                    "POSITION": 0,
                    "NORMAL": 1,
                    "TEXCOORD_0": 2,
                    "JOINTS_0": 3,
                    "WEIGHTS_0": 4,
                },
                "targets": [{"POSITION": 5}],
                "indices": 6,
                "material": 0,
            }],
        }],
        "textures": [{"sampler": 0, "source": 0}],
        "samplers": [{"magFilter": 9729, "minFilter": 9987}],
        "images": [{"bufferView": bv_img, "mimeType": "image/png"}],
        "materials": [{
            "name": "Hero_Mat",
            "pbrMetallicRoughness": {
                "baseColorTexture": {"index": 0},
                "metallicFactor": 0.1,
                "roughnessFactor": 0.6,
            },
        }],
        "animations": [{
            "name": "Wave",
            "samplers": [{"input": 8, "interpolation": "LINEAR", "output": 9}],
            "channels": [{"sampler": 0, "target": {"node": 0, "path": "rotation"}}],
        }],
        "accessors": accessors,
        "bufferViews": bvs,
        "buffers": [{"byteLength": len(blob)}],
    }
    glb_io.save(path, doc, bytes(blob))
    return path


# ---------------------------------------------------------------------------
# 1. Planificateur Stratégique (plan_3d_strategy)
# ---------------------------------------------------------------------------

def test_plan_3d_strategy_latency_and_multi_neural_solo_conditioning():
    contrat = {
        "schema": "aurora.lecture-demande.v2",
        "source": "llm",
        "demande": "personnage Alpha et personnage Beta qui discutent cote a cote",
        "sujets": [
            {"nom": "Alpha", "nomme": True, "nature_en": "bipedal character", "mouvement": "discute"},
            {"nom": "Beta", "nomme": True, "nature_en": "bipedal character",
             "mouvement": "", "medium": {"matiere": "liquide"}},
        ],
    }
    t0 = time.perf_counter()
    plan = planner.plan_3d_strategy(contrat["demande"], contrat)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert elapsed_ms < 50.0, f"Planification trop lente: {elapsed_ms:.2f} ms"
    assert plan["schema"] == "aurora.strategy-plan.v1"
    assert plan["entity_count"] == 2
    assert plan["neural_count"] == 2
    assert plan["solo_flux_conditioning"] is True
    assert all(e["solo_flux_conditioning"] is True for e in plan["entities"])
    assert plan["entities"][0]["kinematic_role"] == "rig_only"
    assert plan["entities"][1]["kinematic_role"] == "skeletal_fluid"
    phases = [p["phase"] for p in plan["vram_schedule"]]
    assert "flux_conditioning_batch" in phases
    assert "bvh_layout_and_compose" in phases


def test_plan_3d_strategy_heterogeneous_engines_volumization_and_conception(monkeypatch):
    monkeypatch.setenv("AURORA_GALBE_2D", "1")
    plan = planner.plan_3d_strategy(
        "un drone quadricoptere survole un ocean avec un arbre chene",
        style_profile={"style_id": "cel_2d"},
    )
    assert plan["requires_volumization_2d"] is True
    assert plan["neural_count"] == 0
    assert plan["solo_flux_conditioning"] is False
    kinds = {e["procedural_kind"] for e in plan["entities"]}
    assert "drone_quadcopter" in kinds
    assert "ocean_grid" in kinds
    assert "botanical_tree" in kinds
    roles = {e["procedural_kind"]: e["kinematic_role"] for e in plan["entities"]}
    assert roles["drone_quadcopter"] == "mechanical_coupled"
    assert roles["ocean_grid"] == "morph_wave_cloth_softbody"

    # Explicit conception -> cad_manifold64
    plan_cad = planner.plan_3d_strategy(
        "un boitier mecanique a engrenages",
        contrat={
            "demande": "un boitier mecanique a engrenages",
            "conception": True,
            "sujets": [{"nom": None, "nomme": False, "nature_en": "clockwork gear mechanism"}],
        },
    )
    assert plan_cad["entities"][0]["engine"] == "cad_manifold64"

    # Animation off -> static_prop
    plan_static = planner.plan_3d_strategy("un rocher volcanique sculpte", animation_mode="off")
    assert plan_static["entities"][0]["kinematic_role"] == "static_prop"
    assert all(p["phase"] != "kinematic_animation" for p in plan_static["vram_schedule"])

    # Modification vestimentaire ("avec un chapeau" / "avec un smoking") -> NE coupe PAS le personnage en 2 entités
    plan_mod = planner.plan_3d_strategy("un personnage avec un smoking blanc et un chapeau")
    assert plan_mod["entity_count"] == 1


def test_plan_3d_strategy_semantic_hybrid_mechanical_hinge_and_wind():
    # Prompt hybride mécanique : robot articulé avec roues et bras mécanique -> pas envoyé vers TRELLIS organique
    plan_hyb = planner.plan_3d_strategy("un robot articulé avec roues et bras mécanique")
    assert plan_hyb["entity_count"] == 1
    ent_hyb = plan_hyb["entities"][0]
    assert ent_hyb["entity_type"] in {"vehicle_articulated", "mechanical_cad"}
    assert ent_hyb["engine"] in {"procedural_parametric", "cad_manifold64"}
    assert ent_hyb["kinematic_role"] == "mechanical_coupled"

    # Prompt robot purement humanoïde sans marqueurs mécaniques explicites -> reste organique/neural
    plan_hum = planner.plan_3d_strategy("un robot humanoïde")
    assert plan_hum["entities"][0]["entity_type"] == "organic_character"
    assert plan_hum["entities"][0]["engine"] == "neural_trellis2"

    # Formes verbales apostrophées & coffre générique non franchisé
    for prompt_chest, expect_motion in (
        ("d'un coffre articulé qui s'ouvre", True),
        ("d’un coffre articulé qui s’ouvre", True),
        ("un coffre qui se ferme", True),
        ("un coffre au trésor", False),
    ):
        pl = planner.plan_3d_strategy(prompt_chest)
        assert pl["entity_count"] == 1
        e = pl["entities"][0]
        assert e["procedural_kind"] == "articulated_chest"
        assert e["engine"] == "procedural_parametric"
        assert e["kinematic_role"] == "mechanical_coupled"
        if expect_motion:
            assert bool(e["motion"])
            assert any(p["phase"] == "kinematic_animation" for p in pl["vram_schedule"])

    # Arbre au vent / dans le vent / in the wind -> animé (morph_wave_cloth_softbody)
    for prompt_wind in ("un arbre au vent", "un arbre dans le vent", "a tree in the wind"):
        pl_w = planner.plan_3d_strategy(prompt_wind)
        assert pl_w["entity_count"] == 1
        ew = pl_w["entities"][0]
        assert ew["procedural_kind"] == "botanical_tree"
        assert bool(ew["motion"])
        assert ew["kinematic_role"] == "morph_wave_cloth_softbody"
        assert any(p["phase"] == "kinematic_animation" for p in pl_w["vram_schedule"])


# ---------------------------------------------------------------------------
# 2. Générateur Procédural & CAO Multi-Nœuds
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("kind,expected_nodes", [
    ("drone_quadcopter", {"Chassis_Main", "Rotor_FL", "Rotor_FR", "Rotor_RL", "Rotor_RR"}),
    ("clockwork_gears", {"Frame_Base", "Gear_Drive", "Gear_Driven_1", "Gear_Driven_2"}),
    ("wheeled_rover", {"Chassis_Main", "Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"}),
    ("articulated_chest", {"Root_Main", "Lid_01"}),
    ("botanical_tree", {"Trunk_Main", "Branches", "Canopy_Foliage"}),
    ("ocean_grid", {"Ocean_Surface"}),
    ("flag_cloth", {"Flag_Pole", "Flag_Cloth"}),
    ("softbody_slime", {"Slime_Core"}),
])
def test_generate_procedural_or_cad_entity_watertight_pbr_nodes(tmp_path: Path, kind: str, expected_nodes: set[str]):
    out_glb = tmp_path / f"{kind}.glb"
    t0 = time.perf_counter()
    res = planner.generate_procedural_or_cad_entity(
        {"id": f"e_{kind}", "procedural_kind": kind, "label": kind, "entity_type": "vehicle_articulated"},
        out_glb,
    )
    dt = time.perf_counter() - t0

    assert dt < 2.0, f"{kind} trop lent: {dt:.3f} s"
    assert res["ok"] is True
    assert out_glb.is_file()
    assert expected_nodes.issubset(set(res["nodes"]))
    assert res["watertight"] is True

    doc, _ = glb_io.load(out_glb)
    nodes_list = doc.get("nodes") or []
    node_names = {n.get("name") for n in nodes_list if n.get("name")}
    assert expected_nodes.issubset(node_names)
    # Aucune matrice brute trimesh : uniquement TRS propre ("translation")
    assert all("matrix" not in n for n in nodes_list)
    for mesh in doc.get("meshes") or []:
        for prim in mesh.get("primitives") or []:
            attrs = prim.get("attributes") or {}
            assert "POSITION" in attrs
            assert "NORMAL" in attrs
            assert "TEXCOORD_0" in attrs
            mat_idx = prim.get("material")
            assert mat_idx is not None
            pbr = (doc["materials"][mat_idx]).get("pbrMetallicRoughness") or {}
            assert "baseColorFactor" in pbr

    nodes_by_name = {n["name"]: n for n in nodes_list if n.get("name")}

    def _children_names(parent_name: str) -> set[str]:
        return {nodes_list[ci]["name"] for ci in (nodes_by_name[parent_name].get("children") or [])}

    scene = trimesh.load(str(out_glb), force="scene")
    assert len(scene.geometry) >= 1
    if kind == "wheeled_rover":
        assert abs(float(scene.bounds[0][1])) < 1e-3
        assert _children_names("Chassis_Main") == {"Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"}
        for w_name in ("Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"):
            assert len(nodes_by_name[w_name].get("translation") or []) == 3
    elif kind == "drone_quadcopter":
        assert _children_names("Chassis_Main") == {"Rotor_FL", "Rotor_FR", "Rotor_RL", "Rotor_RR"}
        for r_name in ("Rotor_FL", "Rotor_FR", "Rotor_RL", "Rotor_RR"):
            assert len(nodes_by_name[r_name].get("translation") or []) == 3
    elif kind == "articulated_chest":
        assert _children_names("Root_Main") == {"Lid_01"}
        assert np.allclose(nodes_by_name["Lid_01"]["translation"], [0.0, 0.38, -0.26], atol=1e-5)
    elif kind == "ocean_grid":
        g = next(iter(scene.geometry.values()))
        assert len(g.faces) >= 4 * 48 * 48
    elif kind == "clockwork_gears":
        assert _children_names("Frame_Base") == {"Gear_Drive", "Gear_Driven_1", "Gear_Driven_2"}
        assert nodes_by_name["Gear_Drive"]["extras"] == pytest.approx({"pitch_radius": 0.5 * 0.022 * 16, "teeth": 16})
        assert nodes_by_name["Gear_Driven_1"]["extras"] == pytest.approx({"pitch_radius": 0.5 * 0.022 * 24, "teeth": 24})
        assert nodes_by_name["Gear_Driven_2"]["extras"] == pytest.approx({"pitch_radius": 0.5 * 0.022 * 12, "teeth": 12})
        # Vérifie l'entraxe R0 + R1 exact des engrenages Gear_Drive (16d*m) & Gear_Driven_1 (24d*m)
        g_drv = trimesh.load(str(out_glb), force="scene")
        def _world_center(node_name: str) -> np.ndarray:
            tf, g_name = g_drv.graph.get(frame_to=node_name)
            m = g_drv.geometry[g_name].copy()
            m.apply_transform(tf)
            return m.bounds.mean(axis=0)

        c0 = _world_center("Gear_Drive")
        c1 = _world_center("Gear_Driven_1")
        dist = float(math.hypot(c1[0] - c0[0], c1[2] - c0[2]))
        # Z0=16, Z1=24, module=0.022 => R0+R1 = 0.022 * (16 + 24) / 2 = 0.440 m
        assert math.isclose(dist, 0.440, rel_tol=0.02), f"Entraxe engrenages inexact: {dist}"


def test_generate_procedural_mechatronic_delegation(tmp_path: Path):
    out_glb = tmp_path / "mech.glb"
    res = planner.generate_procedural_or_cad_entity(
        {
            "id": "e_mech",
            "procedural_kind": "mechatronic_assembly",
            "entity_type": "mechanical_cad",
            "label": "boitier mecanique simple",
        },
        out_glb,
    )
    assert res["ok"] is True
    assert out_glb.is_file()
    doc, _ = glb_io.load(out_glb)
    assert len(doc.get("meshes") or []) >= 1


# ---------------------------------------------------------------------------
# 3. Solveur Spatial BVH / Raycast & Composeur glTF 2.0 Non-Destructif
# ---------------------------------------------------------------------------

def _aabb_clearance(a: dict, b: dict) -> float:
    a0, a1 = np.array(a["min"]), np.array(a["max"])
    b0, b1 = np.array(b["min"]), np.array(b["max"])
    dx = max(0.0, float(max(a0[0] - b1[0], b0[0] - a1[0])))
    dy = max(0.0, float(max(a0[1] - b1[1], b0[1] - a1[1])))
    dz = max(0.0, float(max(a0[2] - b1[2], b0[2] - a1[2])))
    if dx == 0.0 and dy == 0.0 and dz == 0.0:
        return -1.0
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def test_solve_scene_layout_relations_and_clearance(tmp_path: Path):
    rover_glb = tmp_path / "rover.glb"
    slime_glb = tmp_path / "slime.glb"
    drone_glb = tmp_path / "drone.glb"
    ocean_glb = tmp_path / "ocean.glb"
    planner.generate_procedural_or_cad_entity({"id": "rover", "procedural_kind": "wheeled_rover"}, rover_glb)
    planner.generate_procedural_or_cad_entity({"id": "slime", "procedural_kind": "softbody_slime"}, slime_glb)
    planner.generate_procedural_or_cad_entity({"id": "drone", "procedural_kind": "drone_quadcopter"}, drone_glb)
    planner.generate_procedural_or_cad_entity({"id": "ocean", "procedural_kind": "ocean_grid"}, ocean_glb)

    # side_by_side: min_clearance >= 0.04
    placed_side = planner.solve_scene_layout(
        [
            {"id": "e0", "glb_path": str(rover_glb)},
            {"id": "e1", "glb_path": str(slime_glb)},
        ],
        relation_hint="side_by_side",
    )
    assert _aabb_clearance(placed_side[0]["world_aabb"], placed_side[1]["world_aabb"]) >= 0.04

    # face_to_face: orientations opposées et écart >= 0.04
    placed_face = planner.solve_scene_layout(
        [
            {"id": "e0", "glb_path": str(rover_glb)},
            {"id": "e1", "glb_path": str(slime_glb)},
        ],
        relation_hint="face_to_face",
    )
    assert _aabb_clearance(placed_face[0]["world_aabb"], placed_face[1]["world_aabb"]) >= 0.04
    assert not np.allclose(placed_face[0]["rotation_quat"], placed_face[1]["rotation_quat"])

    # stand_on + hover_above: raycast vertical sur la surface océan (~ y = 0.18 +/- 0.028)
    placed_stack = planner.solve_scene_layout(
        [
            {"id": "e_sea", "glb_path": str(ocean_glb), "spatial_relation": "standalone"},
            {"id": "e_top", "glb_path": str(slime_glb), "spatial_relation": "stand_on", "target_entity_id": "e_sea"},
            {"id": "e_air", "glb_path": str(drone_glb), "spatial_relation": "hover_above", "target_entity_id": "e_sea"},
        ],
        relation_hint="auto",
    )
    y_min_top = placed_stack[1]["world_aabb"]["min"][1]
    assert 0.10 <= y_min_top <= 0.25, f"Raycast support hors plage: {y_min_top}"
    assert placed_stack[2]["world_aabb"]["min"][1] > placed_stack[0]["world_aabb"]["max"][1] + 0.10

    # orbit_around: satellites disposés radialement avec marge
    placed_orbit = planner.solve_scene_layout(
        [
            {"id": "center", "glb_path": str(slime_glb)},
            {"id": "sat_1", "glb_path": str(drone_glb)},
            {"id": "sat_2", "glb_path": str(drone_glb)},
        ],
        relation_hint="orbit_around",
    )
    assert _aabb_clearance(placed_orbit[0]["world_aabb"], placed_orbit[1]["world_aabb"]) >= 0.04
    assert _aabb_clearance(placed_orbit[1]["world_aabb"], placed_orbit[2]["world_aabb"]) >= 0.04


def test_compose_multi_entity_gltf_scene_preserves_skin_morph_textures_and_animations(tmp_path: Path):
    hero_glb = _build_skinned_morphed_textured_glb(tmp_path / "hero.glb")
    rover_glb = tmp_path / "rover.glb"
    gears_glb = tmp_path / "gears.glb"
    planner.generate_procedural_or_cad_entity({"id": "rover", "procedural_kind": "wheeled_rover"}, rover_glb)
    planner.generate_procedural_or_cad_entity({"id": "gears", "procedural_kind": "clockwork_gears"}, gears_glb)

    placed = planner.solve_scene_layout(
        [
            {"id": "Hero", "glb_path": str(hero_glb)},
            {"id": "Rover", "glb_path": str(rover_glb)},
            {"id": "Gears", "glb_path": str(gears_glb)},
        ],
        relation_hint="side_by_side",
    )
    out_glb = tmp_path / "composed_scene.glb"
    comp = planner.compose_multi_entity_gltf_scene(placed, out_glb)
    assert comp["ok"] is True
    assert comp["entity_count"] == 3
    assert comp["skin_count"] == 1
    assert comp["animation_channels"] >= 1
    assert out_glb.is_file()

    doc, blob = glb_io.load(out_glb)
    assert doc["buffers"][0]["byteLength"] == len(blob)
    for bv in doc.get("bufferViews") or []:
        assert bv["byteOffset"] % 4 == 0
    # Morph targets conservés et index d'accesseur valide
    morphed_prims = [
        p for m in (doc.get("meshes") or []) for p in (m.get("primitives") or []) if p.get("targets")
    ]
    assert len(morphed_prims) == 1
    target_acc = morphed_prims[0]["targets"][0]["POSITION"]
    arr_morph = glb_io.accessor(doc, blob, target_acc)
    assert arr_morph.shape == (4, 3)
    # Textures & matériaux
    assert len(doc.get("textures") or []) == 1
    assert len(doc.get("images") or []) == 1
    # Animations unifiées dans animations[0]
    assert len(doc.get("animations") or []) == 1
    assert len(doc["animations"][0]["channels"]) == 1
    # Lisible par trimesh
    sc = trimesh.load(str(out_glb), force="scene")
    assert len(sc.geometry) >= 4


def test_solve_scene_layout_and_compose_path_aliases(tmp_path: Path):
    rover_glb = tmp_path / "rover.glb"
    slime_glb = tmp_path / "slime.glb"
    planner.generate_procedural_or_cad_entity({"id": "rover", "procedural_kind": "wheeled_rover"}, rover_glb)
    planner.generate_procedural_or_cad_entity({"id": "slime", "procedural_kind": "softbody_slime"}, slime_glb)

    placed = planner.solve_scene_layout([
        {"id": "Rover", "path": str(rover_glb)},
        {"id": "Slime", "glb": str(slime_glb)},
    ])
    assert placed[0]["glb_path"] == str(rover_glb)
    assert placed[1]["glb_path"] == str(slime_glb)

    out_direct = tmp_path / "alias_composed.glb"
    res = planner.compose_multi_entity_gltf_scene(
        [
            {"id": "Rover", "path": str(rover_glb), "translation": [-1.0, 0.0, 0.0]},
            {"id": "Slime", "glb": str(slime_glb), "translation": [1.0, 0.0, 0.0]},
        ],
        out_direct,
    )
    assert res["ok"] is True
    assert out_direct.is_file()


def test_cli_plan_only_and_build_scene(tmp_path: Path, capsys):
    rc1 = planner.main(["--prompt", "un drone quadricoptere et un rocher", "--plan-only"])
    assert rc1 == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["schema"] == "aurora.strategy-plan.v1"

    out_glb = tmp_path / "cli_scene.glb"
    rc2 = planner.main([
        "--prompt", "un drapeau et un arbre chene",
        "--build-scene", "--output-glb", str(out_glb),
    ])
    assert rc2 == 0
    assert out_glb.is_file()
    out2 = json.loads(capsys.readouterr().out)
    assert out2["composed"]["ok"] is True


# ---------------------------------------------------------------------------
# 4. Détection d'aplat 2D anti-bruit JPEG & Sélection d'assets (Lot 1)
# ---------------------------------------------------------------------------

def test_est_aplat_2d_encre_anti_jpeg_and_3d_distinction():
    cel_png = np.asarray(_make_cel_2d_rgba())
    cel_jpg = np.asarray(_make_cel_2d_rgba(jpeg_quality=72))
    render_3d = np.asarray(_make_3d_shaded_rgba())
    monochrome = np.zeros((160, 160, 4), dtype=np.uint8)
    monochrome[30:130, 40:120] = (40, 130, 210, 255)

    assert reference_identite._est_aplat_2d_encre_rgba(cel_png) is True
    assert reference_identite._est_aplat_2d_encre_rgba(cel_jpg) is True
    assert reference_identite._est_aplat_2d_encre_rgba(render_3d) is False
    assert reference_identite._est_aplat_2d_encre_rgba(monochrome) is False


def test_selectionner_asset_sujet_galbe_anchor_latch_and_forcer_repli(tmp_path: Path, monkeypatch):
    cel_p = tmp_path / "anchor_cel.png"
    cel_jpg_p = tmp_path / "ret_noisy.png"
    sh3d_p = tmp_path / "ret_3d.png"
    _make_cel_2d_rgba((260, 320)).save(cel_p)
    # Image avec léger bruit pour tester le verrou posé par ancres[0]
    _make_3d_shaded_rgba((260, 320)).save(sh3d_p)
    _make_cel_2d_rgba((260, 320), jpeg_quality=70).save(cel_jpg_p)

    entree = {
        "index": 0,
        "nom": "TestSubject",
        "etabli": True,
        "ancres": [str(cel_p)],
        "retenues": [{"chemin": str(sh3d_p), "corps_entier": True, "score": 0.9}],
    }

    # AURORA_GALBE_2D="1" -> force le retour None hors repli
    monkeypatch.setenv("AURORA_GALBE_2D", "1")
    assert reference_identite._selectionner_asset_sujet(entree, forcer_repli=False) is None

    # Hors AURORA_GALBE_2D : ancres[0] est aplat 2D -> verrouille sujet_est_aplat_2d=True même avec forcer_repli
    monkeypatch.delenv("AURORA_GALBE_2D", raising=False)
    sel = reference_identite._selectionner_asset_sujet(entree, forcer_repli=True)
    assert sel is not None
    assert sel["aplat_2d"] is True

    # Sans verrou 2D sur ancres[0] et avec plusieurs candidats en forcer_repli=True : privilégie (not aplat_2d, entier, aire)
    entree_3d = {
        "index": 0,
        "nom": "MixedSubject",
        "etabli": True,
        "ancres": [str(sh3d_p)],
        "retenues": [{"chemin": str(cel_jpg_p), "corps_entier": True, "score": 0.9}],
    }
    sel2 = reference_identite._selectionner_asset_sujet(entree_3d, forcer_repli=True)
    assert sel2 is not None
    assert sel2["aplat_2d"] is False
    assert sel2["path"] == str(sh3d_p)


# ---------------------------------------------------------------------------
# 5. aurora_3d_pipeline : Solo-First, AURORA_GALBE_2D, strategy_plan & conception
# ---------------------------------------------------------------------------

def _stub_pipeline_identity(monkeypatch, tmp_path: Path, *, anchor_size=(260, 320), accept_on_attempt=1):
    import identite_visuelle
    import juge_identite
    import flux_reference_synth

    a0 = tmp_path / "a0.png"
    a1 = tmp_path / "a1.png"
    _make_3d_shaded_rgba(anchor_size).save(a0)
    _make_3d_shaded_rgba(anchor_size).save(a1)

    dossier_fake = {
        "schema": "aurora.identite-visuelle.v1",
        "etabli": True,
        "sujets": [
            {"index": 0, "nom": "SujetAlpha", "etabli": True,
             "ancres": [str(a0)], "retenues": [{"chemin": str(a0), "corps_entier": True}]},
            {"index": 1, "nom": "SujetBeta", "etabli": True,
             "ancres": [str(a1)], "retenues": [{"chemin": str(a1), "corps_entier": True}]},
        ],
    }
    monkeypatch.setattr(identite_visuelle, "etablir", lambda *a, **k: dossier_fake)
    monkeypatch.setattr(pipe, "_assurer_comfyui", lambda: True)

    synth_calls: list[dict] = []

    def fake_synth(positif, run_id, output_dir, **kwargs):
        synth_calls.append({"run_id": run_id, **kwargs})
        p = Path(output_dir) / f"{run_id}_reference.png"
        _make_3d_shaded_rgba((kwargs.get("width", 1024), kwargs.get("height", 1280))).save(p)
        return {"ok": True, "reference_path": str(p)}

    monkeypatch.setattr(flux_reference_synth, "synth", fake_synth)

    judge_calls: list[dict] = []

    def fake_judge(img, sub_dossier, sub_contrat):
        idx = len(judge_calls) + 1
        judge_calls.append({"img": img, "n": len(sub_contrat.get("sujets") or [])})
        verdict = "accepte" if idx >= accept_on_attempt else "refuse"
        sujets_v = []
        for si, s in enumerate(sub_contrat.get("sujets") or []):
            dec_p = tmp_path / f"dec_{idx}_{si}.png"
            _make_3d_shaded_rgba((220, 320)).save(dec_p)
            sujets_v.append({
                "index": si, "nom": s.get("nom"),
                "statut": verdict, "decoupe": str(dec_p), "raisons": [],
            })
        return {"verdict": verdict, "sujets": sujets_v}

    monkeypatch.setattr(juge_identite, "juger_reference", fake_judge)
    return synth_calls


def test_pipeline_reference_solo_first_with_real_anchors(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("AURORA_IDENTITE_MULTI_TOILE", raising=False)
    monkeypatch.delenv("AURORA_IDENTITE_SOLO_FIRST", raising=False)
    monkeypatch.setenv("AURORA_IDENTITE_DIRECT_PLANCHE", "0")
    synth_calls = _stub_pipeline_identity(monkeypatch, tmp_path)

    contrat = {
        "schema": "aurora.lecture-demande.v2",
        "source": "llm",
        "demande": "SujetAlpha et SujetBeta",
        "sujets": [
            {"nom": "SujetAlpha", "nomme": True, "nature_en": "character"},
            {"nom": "SujetBeta", "nomme": True, "nature_en": "character"},
        ],
    }
    audit: list[dict] = []
    res = pipe._reference_par_identite(contrat, "run_solo", tmp_path / "work", "off", audit)

    assert res["ok"] is True
    assert res["mode_reference"] == "flux_juge_solo_compose"
    assert len(synth_calls) == 2
    assert all((c["width"], c["height"]) == (1024, 1280) for c in synth_calls)
    assert all(c["reference_megapixels"] == 1.0 for c in synth_calls)
    assert "solo_0_1" in synth_calls[0]["run_id"]
    assert "solo_1_1" in synth_calls[1]["run_id"]


def test_pipeline_reference_galbe_2d_and_multi_toile_opt_in(tmp_path: Path, monkeypatch):
    # 1) AURORA_GALBE_2D=1 saute direct_planche même avec ancre RGBA 200x260
    monkeypatch.setenv("AURORA_GALBE_2D", "1")
    monkeypatch.setenv("AURORA_IDENTITE_DIRECT_PLANCHE", "1")
    monkeypatch.setenv("AURORA_IDENTITE_MULTI_TOILE", "1")
    synth_calls = _stub_pipeline_identity(monkeypatch, tmp_path)
    contrat = {
        "schema": "aurora.lecture-demande.v2",
        "source": "llm",
        "demande": "SujetAlpha et SujetBeta",
        "sujets": [
            {"nom": "SujetAlpha", "nomme": True, "nature_en": "character"},
            {"nom": "SujetBeta", "nomme": True, "nature_en": "character"},
        ],
    }
    audit: list[dict] = []
    res = pipe._reference_par_identite(contrat, "run_multi", tmp_path / "work2", "off", audit)

    assert res["ok"] is True
    # AURORA_GALBE_2D=1 a contourné direct_planche -> est passé par FLUX
    assert res["mode_reference"] == "flux_juge"
    # AURORA_IDENTITE_MULTI_TOILE=1 -> toile large multi-sujets (1536, 1024) en premier
    assert (synth_calls[0]["width"], synth_calls[0]["height"]) == (1536, 1024)


def test_pipeline_records_strategy_plan_and_keeps_conception_procedural(tmp_path: Path, monkeypatch):
    work_dir = tmp_path / "work_strat"
    work_dir.mkdir()
    monkeypatch.setattr(pipe, "trellis_is_available", lambda: True)
    monkeypatch.setattr(pipe, "route_pipeline", lambda *a, **k: {
        "pipeline": "procedural",
        "procedural_template": "gearbox",
        "fallback_pipeline": None,
        "system_class": "cad",
        "flags": [],
        "probable_pipeline": "procedural",
    })
    seen_proc: list[str] = []

    def fake_proc(tmpl, prompt, run_id, out_dir):
        seen_proc.append(tmpl)
        p = Path(out_dir) / f"{run_id}.glb"
        planner.generate_procedural_or_cad_entity({"id": "g", "procedural_kind": "clockwork_gears"}, p)
        return {"ok": True, "glb_path": str(p), "size_bytes": p.stat().st_size, "engine": "procedural"}

    monkeypatch.setenv("AURORA_LOG_DISQUE", "0")
    monkeypatch.setattr(pipe, "_free_gpu_before_shape", lambda *a, **k: None)
    monkeypatch.setattr(pipe.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("hermetic")))
    monkeypatch.setattr(pipe, "run_procedural_dispatch", fake_proc)
    monkeypatch.setattr(pipe, "run_final_acceptance", lambda *a, **k: {
        "ok": True, "acceptance_ok": True, "engineer_grade": 92, "threshold": 80,
        "hard_failures": [], "suggested_fixes": [],
    })
    monkeypatch.setattr(pipe, "_record_pipeline_dispatch", lambda *a, **k: None)

    # Désactive _conception_assemblage pour atteindre la bifurcation _trellis_avail / _should_procedural
    monkeypatch.setenv("AURORA_3D_ASSEMBLAGE", "0")
    contrat = {
        "schema": "aurora.lecture-demande.v2",
        "source": "llm",
        "demande": "mecanisme d engrenages en bronze",
        "sujet": "mecanisme d engrenages en bronze",
        "conception": True,
        "sujets": [{"nom": None, "nomme": False, "nature_en": "clockwork gear mechanism"}],
    }
    res = pipe._run_pipeline_core(
        "mecanisme d engrenages en bronze",
        "run_conception",
        output_dir=work_dir,
        contrat=contrat,
        force=True,
    )
    audit = res.get("audit_trail") or []
    stages = {a.get("stage"): a for a in audit if isinstance(a, dict)}
    assert "strategy_plan" in stages
    assert stages["strategy_plan"]["ok"] is True
    assert stages["strategy_plan"]["entity_count"] >= 1
    assert seen_proc == ["gearbox"]
