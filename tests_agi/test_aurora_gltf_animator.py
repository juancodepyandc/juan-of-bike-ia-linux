"""Tests unitaires et d'intégration E2E pour AuroraIA Lot 3 (`aurora_gltf_animator.py` & `semantic_animation.py`).

Couvre :
- Interpolation CUBICSPLINE glTF 2.0 (continuité hémisphère quaternions, norme unitaire, zéro overshoot)
- Solver 1 : SkeletalFluidSolver (bipède + chaîne secondaire RK4 + Foot-Lock IK)
- Solver 2 : MorphDeformationSolver (Gerstner fluid_waves, cloth_wind, softbody_squash det(F)~1, organic_breathing, <=4 targets f3d)
- Solver 3 : CurlParticleFluidSolver (divergence analytique nulle < 1e-8, vortex_curl, fountain_jet [0,0,0] recyclage)
- Solver 4 : CoupledMechanicsSolver (roues sans glissement, engrenages -R_i/R_j, rotors drone anti-stroboscopiques, charnière)
- Solver 5 : MultiEntityChoreographer (non-collision XZ + scène hybride complexe)
- Intégration `semantic_animation` (`weights`, `CUBICSPLINE`, `--mode multiphysics`, délégation auto) + rendu réel `f3d 2.5.0` & import `blender 5.1.1`.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
import trimesh

ROOT = Path(__file__).resolve().parents[1]
PY_SERVICES = ROOT / "application" / "python-services"
if str(PY_SERVICES) not in sys.path:
    sys.path.insert(0, str(PY_SERVICES))

import aurora_gltf_animator as aga
import glb_io
import semantic_animation
import universal_gltf_rigger as ugr

F3D_BIN = Path("/home/juan/.local/bin/f3d")
BLENDER_BIN = Path("/home/juan/.local/bin/blender")


# ---------------------------------------------------------------------------
#  Constructeurs de maillages procéduraux glTF 2.0 pour tests reproductibles
# ---------------------------------------------------------------------------

def _export_trimesh_scene(geom_map: dict[str, trimesh.Trimesh], out_path: Path) -> Path:
    scene = trimesh.Scene()
    for name, mesh in geom_map.items():
        scene.add_geometry(mesh, node_name=name, geom_name=name)
    data = trimesh.exchange.gltf.export_glb(scene)
    out_path.write_bytes(data)
    return out_path


def _make_grid_mesh(width: float = 4.0, depth: float = 4.0, nx: int = 28, nz: int = 28, y0: float = 0.0, vertical_sheet: bool = False) -> trimesh.Trimesh:
    xs = np.linspace(-0.5 * width, 0.5 * width, nx)
    zs = np.linspace(-0.5 * depth, 0.5 * depth, nz)
    gx, gz = np.meshgrid(xs, zs, indexing="ij")
    if vertical_sheet:
        # Flag sheet vertical along X (anchor at -width/2) and Y, thickness ~ 0 in Z
        verts = np.column_stack([gx.ravel(), gz.ravel() + 0.5 * depth + y0, np.zeros_like(gx.ravel())])
    else:
        verts = np.column_stack([gx.ravel(), np.full_like(gx.ravel(), y0), gz.ravel()])
    faces = []
    for i in range(nx - 1):
        for j in range(nz - 1):
            a = i * nz + j
            b = (i + 1) * nz + j
            c = (i + 1) * nz + (j + 1)
            d = i * nz + (j + 1)
            faces.append([a, b, d])
            faces.append([b, c, d])
    return trimesh.Trimesh(vertices=verts, faces=np.array(faces, dtype=np.int64), process=False)


def _make_biped_with_tail_glb(out_path: Path) -> Path:
    parts = []
    # Pelvis + torso + head
    torso = trimesh.creation.capsule(radius=0.18, height=0.55, count=[10, 10])
    torso.apply_translation([0.0, 1.05, 0.0])
    parts.append(torso)
    head = trimesh.creation.icosphere(subdivisions=2, radius=0.14)
    head.apply_translation([0.0, 1.56, 0.0])
    parts.append(head)
    # Arms (bilateral X)
    for sx in (-1.0, 1.0):
        arm = trimesh.creation.capsule(radius=0.06, height=0.52, count=[8, 8])
        arm.apply_transform(trimesh.transformations.rotation_matrix(math.pi * 0.5 * sx, [0, 0, 1]))
        arm.apply_translation([sx * 0.45, 1.25, 0.0])
        parts.append(arm)
    # Legs (vertical down to y=0)
    for sx in (-1.0, 1.0):
        leg = trimesh.creation.capsule(radius=0.08, height=0.68, count=[8, 8])
        leg.apply_translation([sx * 0.14, 0.42, 0.0])
        parts.append(leg)
    # Sagittal rear tail (-Z)
    tail = trimesh.creation.capsule(radius=0.045, height=0.55, count=[8, 8])
    tail.apply_transform(trimesh.transformations.rotation_matrix(math.pi * 0.5, [1, 0, 0]))
    tail.apply_translation([0.0, 0.85, -0.45])
    parts.append(tail)

    combined = trimesh.util.concatenate(parts)
    return _export_trimesh_scene({"CharacterBody": combined}, out_path)


def _make_wheeled_vehicle_glb(out_path: Path, radius: float = 0.25) -> Path:
    chassis = trimesh.creation.box(extents=[0.9, 0.35, 1.6])
    chassis.apply_translation([0.0, 0.50, 0.0])

    geoms: dict[str, trimesh.Trimesh] = {"Chassis": chassis}
    positions = {
        "Wheel_FL": (-0.55, radius, 0.55),
        "Wheel_FR": (0.55, radius, 0.55),
        "Wheel_RL": (-0.55, radius, -0.55),
        "Wheel_RR": (0.55, radius, -0.55),
    }
    rot_x_axis = trimesh.transformations.rotation_matrix(math.pi * 0.5, [0, 1, 0])
    for name, (px, py, pz) in positions.items():
        # Cylinder axis along local X
        w = trimesh.creation.cylinder(radius=radius, height=0.14, sections=24)
        w.apply_transform(rot_x_axis)
        w.apply_translation([px, py, pz])
        geoms[name] = w
    return _export_trimesh_scene(geoms, out_path)


def _make_gear_train_glb(out_path: Path) -> Path:
    r1, r2, r3 = 0.40, 0.20, 0.30
    g1 = trimesh.creation.cylinder(radius=r1, height=0.08, sections=36)
    g1.apply_transform(trimesh.transformations.rotation_matrix(math.pi * 0.5, [1, 0, 0]))
    g1.apply_translation([0.0, 0.5, 0.0])

    g2 = trimesh.creation.cylinder(radius=r2, height=0.08, sections=36)
    g2.apply_transform(trimesh.transformations.rotation_matrix(math.pi * 0.5, [1, 0, 0]))
    g2.apply_translation([r1 + r2, 0.5, 0.0])

    g3 = trimesh.creation.cylinder(radius=r3, height=0.08, sections=36)
    g3.apply_transform(trimesh.transformations.rotation_matrix(math.pi * 0.5, [1, 0, 0]))
    g3.apply_translation([r1 + 2.0 * r2 + r3, 0.5, 0.0])

    return _export_trimesh_scene({"Gear_01": g1, "Gear_02": g2, "Gear_03": g3}, out_path)


def _make_drone_glb(out_path: Path) -> Path:
    body = trimesh.creation.box(extents=[0.42, 0.14, 0.42])
    body.apply_translation([0.0, 1.0, 0.0])
    geoms = {"Drone_Body": body}
    for i, (rx, rz) in enumerate([(-0.35, -0.35), (0.35, -0.35), (-0.35, 0.35), (0.35, 0.35)]):
        blade = trimesh.creation.box(extents=[0.36, 0.02, 0.05])
        blade.apply_translation([rx, 1.10, rz])
        geoms[f"Rotor_{i+1:02d}"] = blade
    return _export_trimesh_scene(geoms, out_path)


def _make_chest_glb(out_path: Path) -> Path:
    base = trimesh.creation.box(extents=[0.7, 0.4, 0.5])
    base.apply_translation([0.0, 0.2, 0.0])
    lid = trimesh.creation.box(extents=[0.72, 0.10, 0.52])
    lid.apply_translation([0.0, 0.45, 0.0])
    return _export_trimesh_scene({"Chest_Base": base, "Lid_Top": lid}, out_path)


# ---------------------------------------------------------------------------
#  1. Interpolation CUBICSPLINE & Quaternions
# ---------------------------------------------------------------------------

def test_cubicspline_exact_packing_and_quaternion_continuity() -> None:
    times = np.array([0.0, 0.5, 1.0, 1.5, 2.0], dtype=np.float64)

    # VEC3 monotonic peak -> extrema overshoot check
    pts = np.array([
        [0.0, 0.0, 0.0],
        [0.5, 0.8, -0.2],
        [1.0, 1.2, -0.4],  # extremum on Y
        [0.5, 0.7, -0.1],
        [0.0, 0.0, 0.0],
    ], dtype=np.float64)
    packed_v = aga.pack_cubicspline(times, pts, is_rotation=False, periodic=True)
    assert packed_v.shape == (3 * len(times), 3)

    # Zero tangent expected at Y local maximum k=2
    assert abs(float(packed_v[3 * 2 + 0, 1])) < 1e-6
    assert abs(float(packed_v[3 * 2 + 2, 1])) < 1e-6

    # Evaluate densely and verify exact knot hit + zero overshoot above max
    for k, tk in enumerate(times):
        assert np.allclose(aga.eval_cubicspline(times, packed_v, float(tk)), pts[k], atol=1e-5)
    dense_t = np.linspace(0.0, 2.0, 41)
    dense_v = np.array([aga.eval_cubicspline(times, packed_v, float(t)) for t in dense_t])
    assert float(dense_v[:, 1].max()) <= 1.2 + 1e-5
    assert float(dense_v[:, 1].min()) >= 0.0 - 1e-5

    # Quaternions with intentional antipodal sign flips between keyframes
    raw_q = []
    for k, th in enumerate([0.0, 0.6, 1.2, 0.6, 0.0]):
        q = np.array([math.sin(0.5 * th), 0.0, 0.0, math.cos(0.5 * th)], dtype=np.float64)
        if k == 2:
            q = -q  # deliberate antipodal flip
        raw_q.append(q)
    quats = np.array(raw_q, dtype=np.float64)

    hemi = aga.normalize_quats_hemisphere(quats)
    for k in range(len(hemi) - 1):
        assert float(np.dot(hemi[k], hemi[k + 1])) >= 0.0

    packed_q = aga.pack_cubicspline(times, quats, is_rotation=True, periodic=True)
    assert packed_q.shape == (3 * len(times), 4)
    for t in np.linspace(0.0, 2.0, 33):
        qe = aga.eval_cubicspline(times, packed_q, float(t), is_rotation=True)
        assert abs(float(np.linalg.norm(qe)) - 1.0) < 1e-5


# ---------------------------------------------------------------------------
#  2. Solver 1 — SkeletalFluidSolver
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("action", ["walk", "run", "jump", "dance", "idle_breathing"])
def test_skeletal_fluid_solver_presets_and_secondary_rk4(tmp_path: Path, action: str) -> None:
    src = _make_biped_with_tail_glb(tmp_path / f"biped_{action}.glb")
    rigged = tmp_path / f"biped_{action}_rigged.glb"
    rig_rep = ugr.rig_glb_universally(src, rigged, prompt="creature bipede avec queue", rig_only=True, prefer_blender=False)
    assert rig_rep["ok"]

    # Best of three solves: a shared machine (CI, other xdist workers) adds waits that are not the solver's
    # cost; the minimum drops them without loosening the 500 ms budget.
    elapsed_ms = float("inf")
    for _ in range(3):
        doc, blob = glb_io.load(rigged)
        t0 = time.perf_counter()
        out_doc, out_blob, rep = aga.SkeletalFluidSolver().solve(doc, blob, action=action, duration=2.4, fps=24, interpolation="CUBICSPLINE")
        elapsed_ms = min(elapsed_ms, (time.perf_counter() - t0) * 1000.0)
    assert rep["solver"] == "SkeletalFluidSolver"
    assert rep["channels"] >= 6
    assert elapsed_ms < 500.0

    out_glb = tmp_path / f"biped_{action}_anim.glb"
    glb_io.save(out_glb, out_doc, out_blob)
    verif = aga.verify_gltf_animation_physics(out_glb)
    assert verif["ok"], verif["errors"]
    assert verif["cubicspline_channels"] > 0
    assert verif["max_loop_closure_error"] < 1e-2

    # Check non-zero secondary RK4 chain activity if Tail node present
    nodes = out_doc.get("nodes") or []
    tail_nodes = {i for i, n in enumerate(nodes) if "tail" in str(n.get("name") or "").lower()}
    anim_nodes = {ch["target"]["node"] for ch in out_doc["animations"][0]["channels"]}
    if tail_nodes:
        assert tail_nodes & anim_nodes


# ---------------------------------------------------------------------------
#  3. Solver 2 — MorphDeformationSolver (4 modes + Gerstner + det(F)~1 + f3d)
# ---------------------------------------------------------------------------

def test_morph_gerstner_waves_and_volume_preserving_softbody(tmp_path: Path) -> None:
    # A. Ocean Gerstner Waves
    ocean = _make_grid_mesh(width=6.0, depth=6.0, nx=28, nz=28)
    ocean_glb = _export_trimesh_scene({"OceanPlane": ocean}, tmp_path / "ocean.glb")
    doc, blob = glb_io.load(ocean_glb)
    out_doc, out_blob, rep = aga.MorphDeformationSolver().solve(doc, blob, mode="fluid_waves", duration=2.8, fps=24)
    assert rep["max_targets_per_primitive"] == 4
    out_ocean = tmp_path / "ocean_waves.glb"
    glb_io.save(out_ocean, out_doc, out_blob)

    verif = aga.verify_gltf_animation_physics(out_ocean)
    assert verif["ok"], verif["errors"]
    assert verif["max_morph_targets"] <= 4
    assert verif["max_weight_delta"] > 0.4

    # Verify orbital Gerstner X/Z + Y displacement components exist inside targets
    prim = out_doc["meshes"][0]["primitives"][0]
    t0_disp = glb_io.accessor(out_doc, out_blob, prim["targets"][0]["POSITION"])
    assert float(np.ptp(t0_disp[:, 1])) > 0.05
    assert float(np.ptp(t0_disp[:, 0]) + np.ptp(t0_disp[:, 2])) > 1e-3

    # Verify mesh.weights == t0 weights in [0, 1]
    mw = np.array(out_doc["meshes"][0]["weights"], dtype=float)
    assert np.all((mw >= -1e-6) & (mw <= 1.0 + 1e-6))

    # B. Flag / Cloth Wind
    flag = _make_grid_mesh(width=3.0, depth=1.8, nx=24, nz=16, y0=0.2, vertical_sheet=True)
    flag_glb = _export_trimesh_scene({"FlagCloth": flag}, tmp_path / "flag.glb")
    f_doc, f_blob = glb_io.load(flag_glb)
    f_out, f_ob, f_rep = aga.MorphDeformationSolver().solve(f_doc, f_blob, mode="cloth_wind", duration=2.4, fps=24)
    assert f_rep["max_targets_per_primitive"] <= 4
    # Anchor edge at X = min_x must remain virtually fixed across targets
    base_v = glb_io.accessor(f_doc, f_blob, f_doc["meshes"][0]["primitives"][0]["attributes"]["POSITION"])
    tgt0 = glb_io.accessor(f_out, f_ob, f_out["meshes"][0]["primitives"][0]["targets"][0]["POSITION"])
    anchor_mask = base_v[:, 0] <= base_v[:, 0].min() + 1e-3
    free_mask = base_v[:, 0] >= base_v[:, 0].max() - 1e-3
    assert float(np.linalg.norm(tgt0[anchor_mask], axis=1).max()) < 1e-4
    assert float(np.linalg.norm(tgt0[free_mask], axis=1).max()) > 0.05

    # C. Softbody Squash — verify det(F) ~ 1 volume conservation
    jelly = trimesh.creation.icosphere(subdivisions=3, radius=0.6)
    jelly.apply_translation([0.0, 0.6, 0.0])
    jelly_glb = _export_trimesh_scene({"SlimeJelly": jelly}, tmp_path / "jelly.glb")
    j_doc, j_blob = glb_io.load(jelly_glb)
    j_out, j_ob, _ = aga.MorphDeformationSolver().solve(j_doc, j_blob, mode="softbody_squash", duration=2.4, fps=24)
    out_j_glb = tmp_path / "jelly_anim.glb"
    glb_io.save(out_j_glb, j_out, j_ob)
    jv = aga.verify_gltf_animation_physics(out_j_glb)
    assert jv["ok"], jv["errors"]

    j_prim = j_out["meshes"][0]["primitives"][0]
    p_shift = glb_io.accessor(j_out, j_ob, j_prim["attributes"]["POSITION"]).astype(np.float64)
    faces = glb_io.accessor(j_out, j_ob, j_prim["indices"]).astype(np.int64).reshape(-1, 3)
    targets = [glb_io.accessor(j_out, j_ob, t["POSITION"]).astype(np.float64) for t in j_prim["targets"]]
    sm_w = next(ch for ch in j_out["animations"][0]["channels"] if ch["target"]["path"] == "weights")
    w_flat = glb_io.accessor(j_out, j_ob, j_out["animations"][0]["samplers"][sm_w["sampler"]]["output"])
    n_t = len(targets)
    w_seq = w_flat.reshape(-1, n_t)

    def _signed_vol(pts: np.ndarray) -> float:
        c = pts.mean(axis=0)
        q = pts - c
        v0, v1, v2 = q[faces[:, 0]], q[faces[:, 1]], q[faces[:, 2]]
        return float(abs(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))) / 6.0))

    v_orig = _signed_vol(jelly.vertices)
    vols = []
    for wk in w_seq[::4]:
        p_t = p_shift.copy()
        for m_i, wm in enumerate(wk):
            p_t += float(wm) * targets[m_i]
        vols.append(_signed_vol(p_t))
    ratios = np.array(vols) / v_orig
    assert float(ratios.min()) >= 0.90 and float(ratios.max()) <= 1.12, f"Volume drifted: {ratios}"

    # D. Organic Breathing
    b_out, b_ob, _ = aga.MorphDeformationSolver().solve(j_doc, j_blob, mode="organic_breathing", duration=2.4, fps=24)
    out_b = tmp_path / "breath.glb"
    glb_io.save(out_b, b_out, b_ob)
    assert aga.verify_gltf_animation_physics(out_b)["ok"]


# ---------------------------------------------------------------------------
#  4. Solver 3 — CurlParticleFluidSolver (Div == 0 + Fountain Recycle)
# ---------------------------------------------------------------------------

def test_curl_particle_solver_zero_divergence_and_fountain(tmp_path: Path) -> None:
    solver = aga.CurlParticleFluidSolver()
    rng = np.random.default_rng(7)
    pts = rng.uniform(-2.0, 2.0, size=(32, 3))
    eps = 1e-5
    max_div = 0.0
    for t_val in (0.0, 0.7, 1.9):
        vx_p = solver.evaluate_curl_velocity(pts + [eps, 0, 0], t_val)[:, 0]
        vx_m = solver.evaluate_curl_velocity(pts - [eps, 0, 0], t_val)[:, 0]
        vy_p = solver.evaluate_curl_velocity(pts + [0, eps, 0], t_val)[:, 1]
        vy_m = solver.evaluate_curl_velocity(pts - [0, eps, 0], t_val)[:, 1]
        vz_p = solver.evaluate_curl_velocity(pts + [0, 0, eps], t_val)[:, 2]
        vz_m = solver.evaluate_curl_velocity(pts - [0, 0, eps], t_val)[:, 2]
        div = (vx_p - vx_m + vy_p - vy_m + vz_p - vz_m) / (2.0 * eps)
        max_div = max(max_div, float(np.abs(div).max()))
    assert max_div < 1e-8, f"Curl field divergence too high: {max_div}"

    base_box = _export_trimesh_scene({"Basin": trimesh.creation.cylinder(radius=0.8, height=0.3)}, tmp_path / "basin.glb")
    doc, blob = glb_io.load(base_box)

    v_doc, v_blob, v_rep = solver.solve(doc, blob, mode="vortex_curl", particle_count=60, duration=2.8, fps=24)
    assert 36 <= v_rep["particle_count"] <= 96
    assert len(v_doc["meshes"]) == len(doc["meshes"]) + 1  # single shared instanced mesh!
    v_glb = tmp_path / "vortex.glb"
    glb_io.save(v_glb, v_doc, v_blob)
    v_verif = aga.verify_gltf_animation_physics(v_glb)
    assert v_verif["ok"], v_verif["errors"]
    assert v_verif["max_loop_closure_error"] < 1e-4

    f_doc, f_blob, f_rep = solver.solve(doc, blob, mode="fountain_jet", particle_count=48, duration=2.8, fps=24)
    f_glb = tmp_path / "fountain.glb"
    glb_io.save(f_glb, f_doc, f_blob)
    assert aga.verify_gltf_animation_physics(f_glb)["ok"]
    # Verify exact [0,0,0] scale exists in droplet scale keyframes at recycle step
    scale_accs = [
        sm["output"]
        for ch in f_doc["animations"][0]["channels"]
        for sm in [f_doc["animations"][0]["samplers"][ch["sampler"]]]
        if ch["target"]["path"] == "scale"
    ]
    zero_hits = sum(
        1
        for acc_idx in scale_accs
        if np.any(np.linalg.norm(glb_io.accessor(f_doc, f_blob, acc_idx)[1::3], axis=1) < 1e-6)
    )
    assert zero_hits >= f_rep["particle_count"] // 2

    # C. mist_fog: 8 concentric convex subdiv-2 ellipsoidal shells with uniform N=(0,1,0), doubleSided=False, specular=0
    m_doc, m_blob, m_rep = solver.solve(doc, blob, mode="mist_fog", particle_count=48, duration=2.4, fps=24)
    assert m_rep["mode"] == "mist_fog"
    m_mat = m_doc["materials"][-1]
    assert m_mat["name"] == "AuroraVolumetricMistMat"
    assert m_mat["doubleSided"] is False
    assert "emissiveFactor" in m_mat and len(m_mat["emissiveFactor"]) == 3
    assert m_mat.get("extensions", {}).get("KHR_materials_specular", {}).get("specularFactor") == 0.0
    m_mesh = m_doc["meshes"][m_rep["shared_mesh_index"]]
    m_prim = m_mesh["primitives"][0]
    m_nrms = glb_io.accessor(m_doc, m_blob, m_prim["attributes"]["NORMAL"])
    assert np.allclose(m_nrms, [0.0, 1.0, 0.0], atol=1e-5)
    assert len(m_nrms) == 1296  # 8 concentric convex shells * 162 subdiv-2 icosphere verts
    m_glb = tmp_path / "mist_fog.glb"
    glb_io.save(m_glb, m_doc, m_blob)
    assert aga.verify_gltf_animation_physics(m_glb)["ok"]


# ---------------------------------------------------------------------------
#  5. Solver 4 — CoupledMechanicsSolver (Wheels, Gears, Rotors, Hinges)
# ---------------------------------------------------------------------------

def test_coupled_mechanics_no_slip_wheels_gears_rotors_hinges(tmp_path: Path) -> None:
    # A. No-slip wheels
    car_glb = _make_wheeled_vehicle_glb(tmp_path / "car.glb", radius=0.25)
    c_doc, c_blob = glb_io.load(car_glb)
    co_doc, co_blob, co_rep = aga.CoupledMechanicsSolver().solve(c_doc, c_blob, prompt="voiture roule", duration=2.4, fps=24)
    assert co_rep["constraints"]["wheel_no_slip_error"] < 1e-5
    car_anim = tmp_path / "car_anim.glb"
    glb_io.save(car_anim, co_doc, co_blob)
    assert aga.verify_gltf_animation_physics(car_anim)["ok"]

    # B. Coupled gear train: -(R_i / R_j)
    gears_glb = _make_gear_train_glb(tmp_path / "gears.glb")
    g_doc, g_blob = glb_io.load(gears_glb)
    go_doc, go_blob, go_rep = aga.CoupledMechanicsSolver().solve(g_doc, g_blob, prompt="engrenages mécaniques", duration=2.4, fps=24)
    ratios = go_rep["constraints"]["gear_ratios"]
    assert ratios["Gear_01"] == pytest.approx(1.0, abs=1e-4)
    assert ratios["Gear_02"] == pytest.approx(-2.0, rel=0.03)
    assert ratios["Gear_03"] == pytest.approx(+0.40 / 0.30, rel=0.03)
    gears_anim = tmp_path / "gears_anim.glb"
    glb_io.save(gears_anim, go_doc, go_blob)
    assert aga.verify_gltf_animation_physics(gears_anim)["ok"]

    # C. Drone rotors (anti-stroboscopic dense frames) + sinusoidal hover tilt
    drone_glb = _make_drone_glb(tmp_path / "drone.glb")
    d_doc, d_blob = glb_io.load(drone_glb)
    do_doc, do_blob, do_rep = aga.CoupledMechanicsSolver().solve(d_doc, d_blob, prompt="drone vol stationnaire", duration=2.8, fps=24)
    assert "drone_rotors_hover" in do_rep["modes"]
    assert do_rep["frames"] >= 49
    drone_anim = tmp_path / "drone_anim.glb"
    glb_io.save(drone_anim, do_doc, do_blob)
    assert aga.verify_gltf_animation_physics(drone_anim)["ok"]

    # D. Hinged chest lid
    chest_glb = _make_chest_glb(tmp_path / "chest.glb")
    h_doc, h_blob = glb_io.load(chest_glb)
    ho_doc, ho_blob, ho_rep = aga.CoupledMechanicsSolver().solve(h_doc, h_blob, prompt="coffre qui s'ouvre", duration=2.4, fps=24)
    assert "hinges" in ho_rep["modes"]
    chest_anim = tmp_path / "chest_anim.glb"
    glb_io.save(chest_anim, ho_doc, ho_blob)
    assert aga.verify_gltf_animation_physics(chest_anim)["ok"]


# ---------------------------------------------------------------------------
#  6. Solver 5 — MultiEntityChoreographer & Scene Hybride Complexe (f3d + Blender)
# ---------------------------------------------------------------------------

def test_choreography_collision_avoidance_and_complex_hybrid_f3d_blender(tmp_path: Path) -> None:
    # A. Two actors starting close together in face_to_face -> min_entity_clearance_m >= 0
    a_glb = _make_biped_with_tail_glb(tmp_path / "actor_a.glb")
    b_glb = _make_biped_with_tail_glb(tmp_path / "actor_b.glb")
    ch_out = tmp_path / "choreo_face.glb"
    ch_res = aga.MultiEntityChoreographer().choreograph(
        [
            {"glb": a_glb, "name": "Actor_A", "position": [0.0, 0.0, -0.05]},
            {"glb": b_glb, "name": "Actor_B", "position": [0.0, 0.0, 0.05]},
        ],
        ch_out,
        choreography="face_to_face",
        duration=2.6,
        fps=24,
    )
    assert ch_res["ok"]
    assert ch_res["min_entity_clearance_m"] >= 0.0
    assert ch_res["elapsed_ms"] < 500.0

    # B. Complex Hybrid: Ocean Gerstner + Drone + Chest + Flag/Tree wind
    ocean_glb = _export_trimesh_scene({"Ocean": _make_grid_mesh(8.0, 8.0, 24, 24, y0=0.0)}, tmp_path / "h_ocean.glb")
    drone_glb = _make_drone_glb(tmp_path / "h_drone.glb")
    chest_glb = _make_chest_glb(tmp_path / "h_chest.glb")
    flag_glb = _export_trimesh_scene({"FlagTree": _make_grid_mesh(1.5, 2.0, 14, 14, y0=0.0, vertical_sheet=True)}, tmp_path / "h_flag.glb")

    hybrid_glb = tmp_path / "complex_hybrid.glb"
    hy_res = aga.MultiEntityChoreographer().choreograph(
        [
            {"glb": ocean_glb, "name": "OceanSurface", "position": [0.0, 0.0, 0.0]},
            {"glb": drone_glb, "name": "PatrolDrone", "position": [-1.2, 1.8, 0.0]},
            {"glb": chest_glb, "name": "TreasureChest", "position": [2.2, 0.1, 1.5]},
            {"glb": flag_glb, "name": "TreeBanner", "position": [-2.2, 0.1, -1.5]},
        ],
        hybrid_glb,
        choreography="complex_hybrid",
        prompt="océan avec vagues, drone en vol, coffre qui s'ouvre et drapeau au vent",
        duration=2.4,
        fps=24,
    )
    assert hy_res["ok"]
    assert hy_res["physics_report"]["animation_count"] == 1
    assert hy_res["physics_report"]["max_morph_targets"] <= 4
    assert len(hy_res["hybrid_solvers"]) >= 3

    # Real f3d 2.5.0 multi-timestamp visual diff check (if f3d is installed)
    if F3D_BIN.is_file() and os.environ.get("DISPLAY"):
        img0 = tmp_path / "frame_0.png"
        img1 = tmp_path / "frame_mid.png"
        r0 = subprocess.run([str(F3D_BIN), str(hybrid_glb), "--animation-time=0.0", f"--output={img0}", "--verbose=quiet"], capture_output=True, text=True)
        r1 = subprocess.run([str(F3D_BIN), str(hybrid_glb), "--animation-time=1.2", f"--output={img1}", "--verbose=quiet"], capture_output=True, text=True)
        assert r0.returncode == 0 and img0.is_file(), r0.stderr
        assert r1.returncode == 0 and img1.is_file(), r1.stderr
        from PIL import Image
        arr0 = np.asarray(Image.open(img0), dtype=np.float32)
        arr1 = np.asarray(Image.open(img1), dtype=np.float32)
        assert float(np.abs(arr0 - arr1).mean()) > 0.25

    # Real Blender 5.1.1 headless glTF import verification
    if BLENDER_BIN.is_file():
        expr = (
            "import bpy, json; "
            f"bpy.ops.wm.read_factory_settings(use_empty=True); "
            f"bpy.ops.import_scene.gltf(filepath={str(hybrid_glb)!r}); "
            "print('BLENDER_CHECK:' + json.dumps({'actions': len(bpy.data.actions), 'meshes': len(bpy.data.meshes)}))"
        )
        rb = subprocess.run([str(BLENDER_BIN), "-b", "--factory-startup", "--python-expr", expr], capture_output=True, text=True, timeout=60)
        assert rb.returncode == 0, rb.stderr
        line = next(ln for ln in rb.stdout.splitlines() if ln.startswith("BLENDER_CHECK:"))
        info = json.loads(line.split("BLENDER_CHECK:", 1)[1])
        assert info["actions"] >= 1 and info["meshes"] >= 4


# ---------------------------------------------------------------------------
#  7. Intégration semantic_animation (`weights`, `CUBICSPLINE`, `multiphysics`, CLI)
# ---------------------------------------------------------------------------

def test_semantic_animation_weights_cubicspline_and_multiphysics_cli(tmp_path: Path) -> None:
    ocean_glb = _export_trimesh_scene({"Ocean": _make_grid_mesh(4.0, 4.0, 16, 16)}, tmp_path / "sea.glb")
    doc, blob = glb_io.load(ocean_glb)
    m_doc, m_blob, _ = aga.MorphDeformationSolver().solve(doc, blob, mode="fluid_waves", duration=2.0, fps=12)
    morphed_glb = tmp_path / "sea_targets.glb"
    glb_io.save(morphed_glb, m_doc, m_blob)

    # Plan with BOTH morph `weights` and node `translation` compiled via CUBICSPLINE
    c_doc = semantic_animation.canonical_trs(m_doc)
    ocean_node = next(i for i, n in enumerate(c_doc["nodes"]) if "mesh" in n)
    mesh_idx = int(c_doc["nodes"][ocean_node]["mesh"])
    plan = {
        "schema": "aurora.joint-plan.v1",
        "duration_seconds": 2.0,
        "loop": True,
        "requirements": ["ocean wave weights + gentle swell translation"],
        "tracks": [
            {
                "node": ocean_node,
                "path": "weights",
                "samples": [
                    [0.0, [0.5, 1.0, 0.5, 1.0]],
                    [1.0, [1.0, 0.2, 0.9, 0.1]],
                    [2.0, [0.5, 1.0, 0.5, 1.0]],
                ],
            },
            {
                "node": ocean_node,
                "path": "translation",
                "samples": [
                    [0.0, [0.0, 0.0, 0.0]],
                    [1.0, [0.0, 0.12, 0.0]],
                    [2.0, [0.0, 0.0, 0.0]],
                ],
            },
        ],
    }
    assert semantic_animation.validate_plan(plan, c_doc, m_blob) == 2.0
    out_doc, out_blob, proof = semantic_animation.compile_plan(c_doc, m_blob, plan, mode="animation", interpolation="CUBICSPLINE")
    assert proof["interpolation"] == "CUBICSPLINE"
    assert proof["temporal_displacement"] > 0.05
    assert out_doc["meshes"][mesh_idx]["weights"] == pytest.approx([0.5, 1.0, 0.5, 1.0], abs=1e-4)
    samplers = out_doc["animations"][0]["samplers"]
    channels = out_doc["animations"][0]["channels"]
    t_ch = next(c for c in channels if c["target"]["path"] == "translation")
    w_ch = next(c for c in channels if c["target"]["path"] == "weights")
    assert samplers[t_ch["sampler"]]["interpolation"] == "CUBICSPLINE"
    assert samplers[w_ch["sampler"]]["interpolation"] == "LINEAR"

    # Automatic multiphysics delegation via `semantic_animation.animate_existing(..., mode="animation")`
    auto_out = tmp_path / "auto_waves.glb"
    rep_auto = semantic_animation.animate_existing(
        ocean_glb,
        auto_out,
        prompt="ocean de vagues fluides Gerstner",
        model="unused-in-multiphysics",
        mode="animation",
        subject="auto",
    )
    assert rep_auto["ok"] and rep_auto.get("multiphysics") is True
    assert rep_auto["measurements"]["morph_targets_max_per_primitive"] <= 4
    assert rep_auto["measurements"]["temporal_displacement"] > 0.0

    # Ensure source integrity preserved
    orig_hash = semantic_animation.file_hash(ocean_glb)
    assert rep_auto["source_sha256"] == orig_hash

    # Explicit CLI `--mode multiphysics --run-root ...` packaging via livraison_organisee
    run_root = tmp_path / "run_pkg"
    run_id = "multi_test_01"
    cli = subprocess.run(
        [
            sys.executable,
            str(PY_SERVICES / "semantic_animation.py"),
            "--input",
            str(ocean_glb),
            "--run-root",
            str(run_root),
            "--run-id",
            run_id,
            "--prompt",
            "ocean de vagues fluides Gerstner",
            "--model",
            "unused",
            "--mode",
            "multiphysics",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cli.returncode == 0, cli.stderr + "\n" + cli.stdout
    cli_res = json.loads(cli.stdout.strip().splitlines()[-1])
    assert cli_res["ok"] and cli_res["multiphysics"] is True
    assert Path(cli_res["livraison"]["mouvement_couleurs"]).is_file()

    # Standalone `aurora_gltf_animator.py` CLI
    aga_out = tmp_path / "cli_vortex.glb"
    cli_aga = subprocess.run(
        [
            sys.executable,
            str(PY_SERVICES / "aurora_gltf_animator.py"),
            "--input",
            str(ocean_glb),
            "--output",
            str(aga_out),
            "--prompt",
            "tourbillon vortex de particules",
            "--solvers",
            "particles",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cli_aga.returncode == 0, cli_aga.stderr + "\n" + cli_aga.stdout
    aga_res = json.loads(cli_aga.stdout.strip().splitlines()[-1])
    assert aga_res["ok"] and aga_res["physics_report"]["ok"]


# ---------------------------------------------------------------------------
#  8. Correctifs chirurgicaux audit f3d t=1.20s (Wheels, Gears, Choreo, Wave Disambig)
# ---------------------------------------------------------------------------

def _make_toothed_gear_mesh(pitch_radius: float, teeth: int, thickness: float = 0.08) -> trimesh.Trimesh:
    """Create a realistic toothed spur gear annulus with hub bore & extruded teeth."""
    n_pts = max(teeth * 6, 72)
    ang = np.linspace(0.0, 2.0 * math.pi, n_pts, endpoint=False)
    # Tooth addendum (+7% outer tip) and dedendum (-7% root) + inner axle bore (0.35 * pitch)
    outer_r = pitch_radius * (1.0 + 0.07 * np.cos(teeth * ang))
    inner_r = np.full(n_pts, pitch_radius * 0.35)
    verts = []
    for y_val in (-0.5 * thickness, 0.5 * thickness):
        for r_arr in (inner_r, outer_r):
            xs = r_arr * np.cos(ang)
            zs = r_arr * np.sin(ang)
            for xv, zv in zip(xs, zs):
                verts.append([float(xv), float(y_val), float(zv)])
    faces = []
    # Top/bottom ring faces & outer perimeter triangulation
    ring_sz = n_pts
    for ring_base in (0, 2 * ring_sz):
        for i in range(n_pts):
            j = (i + 1) % n_pts
            a, b = ring_base + i, ring_base + j
            c, d = ring_base + ring_sz + i, ring_base + ring_sz + j
            faces.append([a, c, b])
            faces.append([b, c, d])
    for i in range(n_pts):
        j = (i + 1) % n_pts
        b_i, b_j = ring_sz + i, ring_sz + j
        t_i, t_j = 3 * ring_sz + i, 3 * ring_sz + j
        faces.append([b_i, t_i, b_j])
        faces.append([b_j, t_i, t_j])
    return trimesh.Trimesh(vertices=np.array(verts, dtype=np.float64), faces=np.array(faces, dtype=np.int64), process=False)


def test_coupled_mechanics_sibling_wheels_stay_attached_and_parent_child_no_double_move(tmp_path: Path) -> None:
    # A. Sibling root hierarchy (trimesh default 'world' -> [Chassis, Wheel_*]): wheels MUST advance +s(t) with chassis!
    car_glb = _make_wheeled_vehicle_glb(tmp_path / "sibling_rover.glb", radius=0.25)
    c_doc, c_blob = glb_io.load(car_glb)
    co_doc, co_blob, co_rep = aga.CoupledMechanicsSolver().solve(c_doc, c_blob, prompt="rover roule", duration=2.4, fps=24)
    assert co_rep["constraints"]["sibling_wheels_synced"] == 4

    nodes = co_doc["nodes"]
    chassis_idx = next(i for i, n in enumerate(nodes) if "chassis" in str(n.get("name") or "").lower())
    wheel_idxs = [i for i, n in enumerate(nodes) if "wheel" in str(n.get("name") or "").lower()]
    ch_map = {(c["target"]["node"], c["target"]["path"]): co_doc["animations"][0]["samplers"][c["sampler"]] for c in co_doc["animations"][0]["channels"]}

    ch_t_vals = glb_io.accessor(co_doc, co_blob, ch_map[(chassis_idx, "translation")]["output"])[1::3]
    chassis_dz = float(ch_t_vals[len(ch_t_vals) // 2, 2] - ch_t_vals[0, 2])
    assert chassis_dz > 0.5
    for wi in wheel_idxs:
        assert (wi, "translation") in ch_map
        w_t_vals = glb_io.accessor(co_doc, co_blob, ch_map[(wi, "translation")]["output"])[1::3]
        wheel_dz = float(w_t_vals[len(w_t_vals) // 2, 2] - w_t_vals[0, 2])
        assert abs(wheel_dz - chassis_dz) < 1e-4

    # B. Parent -> Child hierarchy: Chassis has Wheel_* in children -> NO translation added on wheels!
    pc_doc = json.loads(json.dumps(c_doc))
    pc_doc = aga._canonicalize_trs(pc_doc)
    pc_nodes = pc_doc["nodes"]
    c_i = next(i for i, n in enumerate(pc_nodes) if "chassis" in str(n.get("name") or "").lower())
    w_is = [i for i, n in enumerate(pc_nodes) if "wheel" in str(n.get("name") or "").lower()]
    # Center wheel geometry around origin & move offset to node translation under Chassis
    pc_nodes[c_i]["children"] = list(pc_nodes[c_i].get("children") or []) + w_is
    for wi in w_is:
        # Une roue n'a qu'un parent : la retirer de tout autre nœud et des racines de scène. trimesh < 5 posait
        # un nœud racine « world » en 0 ; trimesh 5 met les pièces directement à la racine de la scène.
        for k, n in enumerate(pc_nodes):
            if k != c_i and n.get("children"):
                n["children"] = [c for c in n["children"] if c != wi]
        for scene in pc_doc.get("scenes", []):
            scene["nodes"] = [c for c in scene.get("nodes", []) if c != wi]
        # Zero local mesh vertices to centroid and store offset in node.translation so piv ~ 0
        m_i = pc_nodes[wi]["mesh"]
        p_attr = pc_doc["meshes"][m_i]["primitives"][0]["attributes"]["POSITION"]
        pts = glb_io.accessor(pc_doc, c_blob, p_attr).copy()
        cent = pts.mean(axis=0)
        pts_centered = (pts - cent).astype(np.float32)
        b_arr = bytearray(c_blob)
        new_p = aga._append_accessor(pc_doc, b_arr, pts_centered, "VEC3", 5126, include_minmax=True)
        pc_doc["meshes"][m_i]["primitives"][0]["attributes"]["POSITION"] = new_p
        pc_nodes[wi]["translation"] = (np.asarray(pc_nodes[c_i].get("translation", [0, 0, 0])) + cent).tolist()
        c_blob = bytes(b_arr)

    pco_doc, _, pco_rep = aga.CoupledMechanicsSolver().solve(pc_doc, c_blob, prompt="rover roule", duration=2.4, fps=24)
    assert pco_rep["constraints"]["sibling_wheels_synced"] == 0
    pco_ch = {(c["target"]["node"], c["target"]["path"]) for c in pco_doc["animations"][0]["channels"]}
    for wi in w_is:
        assert (wi, "rotation") in pco_ch
        assert (wi, "translation") not in pco_ch


def test_coupled_mechanics_toothed_gears_exact_pitch_and_extras_teeth(tmp_path: Path) -> None:
    # A. Toothed external gear meshes (no extras) -> outer-rim (p25+p98)*0.5 eliminates addendum bias
    g1_m = _make_toothed_gear_mesh(pitch_radius=0.45, teeth=24)
    g1_m.apply_translation([0.0, 0.5, 0.0])
    g2_m = _make_toothed_gear_mesh(pitch_radius=0.225, teeth=12)
    g2_m.apply_translation([0.675, 0.5, 0.0])
    glb_p = _export_trimesh_scene({"Gear_Big": g1_m, "Gear_Small": g2_m}, tmp_path / "toothed_gears.glb")
    doc, blob = glb_io.load(glb_p)
    _, _, rep = aga.CoupledMechanicsSolver().solve(doc, blob, prompt="clockwork gears", duration=2.4, fps=24)
    ratios = rep["constraints"]["gear_ratios"]
    assert ratios["Gear_Big"] == pytest.approx(1.0, abs=1e-4)
    assert ratios["Gear_Small"] == pytest.approx(-2.0, abs=0.02)

    # B. Annotated extras `teeth` / `pitch_radius` -> mathematically exact -teeth_i / teeth_j
    ex_doc = json.loads(json.dumps(doc))
    for nd in ex_doc["nodes"]:
        nm = str(nd.get("name") or "")
        if "Big" in nm:
            nd["extras"] = {"teeth": 30, "pitch_radius": 0.45}
        elif "Small" in nm:
            nd["extras"] = {"teeth": 12, "pitch_radius": 0.18}
    _, _, rep_ex = aga.CoupledMechanicsSolver().solve(ex_doc, blob, prompt="clockwork gears", duration=2.4, fps=24)
    assert rep_ex["constraints"]["gear_ratios"]["Gear_Small"] == pytest.approx(-30.0 / 12.0, abs=1e-5)


def test_choreograph_rig_only_bipeds_auto_internal_animation_and_preserved_clips(tmp_path: Path) -> None:
    raw_a = _make_biped_with_tail_glb(tmp_path / "raw_a.glb")
    raw_b = _make_biped_with_tail_glb(tmp_path / "raw_b.glb")
    rig_a = tmp_path / "rig_only_a.glb"
    rig_b = tmp_path / "rig_only_b.glb"
    assert ugr.rig_glb_universally(raw_a, rig_a, prompt="personnage bipede avec queue", rig_only=True, prefer_blender=False)["ok"]
    assert ugr.rig_glb_universally(raw_b, rig_b, prompt="personnage bipede avec queue", rig_only=True, prefer_blender=False)["ok"]

    out_choreo = tmp_path / "duo_walk.glb"
    res = aga.MultiEntityChoreographer().choreograph(
        [
            {"glb": rig_a, "name": "Hero_A", "position": [-0.8, 0.0, 0.0]},
            {"glb": rig_b, "name": "Hero_B", "position": [0.8, 0.0, 0.0]},
        ],
        out_choreo,
        choreography="synchronized_walk",
        duration=2.4,
        fps=24,
    )
    assert res["ok"]
    assert res["min_entity_clearance_m"] >= 0.0

    m_doc, m_blob = glb_io.load(out_choreo)
    anim = m_doc["animations"][0]
    channels = anim["channels"]
    nodes = m_doc["nodes"]

    # Both wrapper nodes AND shifted internal joint channels must be animated simultaneously!
    wrapper_idxs = {i for i, n in enumerate(nodes) if str(n.get("name") or "").startswith("Entity_")}
    animated_rot_nodes = {ch["target"]["node"] for ch in channels if ch["target"]["path"] == "rotation"}
    assert len(wrapper_idxs) == 2
    assert wrapper_idxs.issubset(animated_rot_nodes)
    joint_nodes = {j for sk in m_doc["skins"] for j in sk["joints"]}
    animated_joints = joint_nodes & animated_rot_nodes
    assert len(animated_joints) >= 8

    # Verify NO redundant horizontal XZ root translation on internal Pelvis joints
    pelvis_nodes = {i for i in joint_nodes if "pelvis" in str(nodes[i].get("name") or "").lower()}
    assert pelvis_nodes
    for pn in pelvis_nodes:
        t_ch = next((c for c in channels if c["target"]["node"] == pn and c["target"]["path"] == "translation"), None)
        if t_ch is not None:
            pts = glb_io.accessor(m_doc, m_blob, anim["samplers"][t_ch["sampler"]]["output"])[1::3]
            assert float(np.ptp(pts[:, 0])) < 1e-5
            assert float(np.ptp(pts[:, 2])) < 1e-5


def test_resolve_animation_solvers_wave_arm_disambiguation(tmp_path: Path) -> None:
    raw = _make_biped_with_tail_glb(tmp_path / "waver.glb")
    rig = tmp_path / "waver_rig.glb"
    assert ugr.rig_glb_universally(raw, rig, prompt="personnage humain", rig_only=True, prefer_blender=False)["ok"]
    s_doc, s_blob = glb_io.load(rig)

    r1 = aga.resolve_animation_solvers("wave arm and walk", s_doc, s_blob)
    assert r1["solvers"] == ["skeletal"]
    assert r1["skeletal_action"] == "walk"
    assert aga.should_delegate_multiphysics("wave arm and walk", s_doc) is False

    r2 = aga.resolve_animation_solvers("character wave hand cheerfully", s_doc, s_blob)
    assert r2["solvers"] == ["skeletal"]
    assert r2["skeletal_action"] == "dance"
    assert aga.should_delegate_multiphysics("character wave hand cheerfully", s_doc) is False

    # Genuine water waves must still resolve to MorphDeformationSolver(fluid_waves)
    ocean_glb = _export_trimesh_scene({"Ocean": _make_grid_mesh(4.0, 4.0, 12, 12)}, tmp_path / "sea_check.glb")
    o_doc, o_blob = glb_io.load(ocean_glb)
    r3 = aga.resolve_animation_solvers("ocean waves with Gerstner swell", o_doc, o_blob)
    assert r3["solvers"] == ["morph"]
    assert r3["morph_mode"] == "fluid_waves"
    assert aga.should_delegate_multiphysics("ocean waves with Gerstner swell", o_doc) is True


# ---------------------------------------------------------------------------
#  9. Physique Secondaire Inertielle RK4 & Couche Morph Plis Anti-Pénétration
# ---------------------------------------------------------------------------

def _make_clothed_character_glb(out_path: Path, *, with_cape: bool = True) -> Path:
    parts = []
    rot_vert = trimesh.transformations.rotation_matrix(math.pi * 0.5, [1, 0, 0])
    rot_horiz_x = trimesh.transformations.rotation_matrix(math.pi * 0.5, [0, 1, 0])
    torso = trimesh.creation.capsule(radius=0.17, height=0.52, count=[16, 16])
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
    for sx in (-1.0, 1.0):
        arm = trimesh.creation.capsule(radius=0.052, height=0.46, count=[10, 10])
        arm.apply_transform(rot_horiz_x)
        arm.apply_translation([sx * 0.44, 1.28, 0.0])
        parts.append(arm)
        leg = trimesh.creation.capsule(radius=0.072, height=0.68, count=[10, 10])
        leg.apply_transform(rot_vert)
        leg.apply_translation([sx * 0.13, 0.42, 0.0])
        parts.append(leg)
        ear = trimesh.creation.capsule(radius=0.040, height=0.32, count=[10, 10])
        ear.apply_transform(rot_vert)
        ear.apply_translation([sx * 0.09, 1.88, -0.01])
        parts.append(ear)

    hair = trimesh.creation.capsule(radius=0.062, height=0.34, count=[12, 12])
    hair.apply_transform(rot_vert)
    hair.apply_transform(trimesh.transformations.rotation_matrix(0.18, [1, 0, 0]))
    hair.apply_translation([0.0, 1.38, -0.22])
    parts.append(hair)

    scarf = trimesh.creation.box(extents=[0.10, 0.24, 0.05]).subdivide()
    scarf.apply_translation([0.0, 1.28, 0.22])
    parts.append(scarf)

    skirt = trimesh.creation.cone(radius=0.30, height=0.28, sections=28)
    skirt.apply_transform(trimesh.transformations.rotation_matrix(-math.pi * 0.5, [1, 0, 0]))
    skirt.apply_translation([0.0, 0.60, 0.0])
    parts.append(skirt)

    if with_cape:
        cape = _make_grid_mesh(width=0.52, depth=0.84, nx=12, nz=16, y0=0.40, vertical_sheet=True)
        cape.apply_translation([0.0, 0.0, -0.26])
        parts.append(cape)

    return _export_trimesh_scene({"ClothedRunner": trimesh.util.concatenate(parts)}, out_path)


def test_rk4_inertial_secondary_phase_lag_on_run_and_material_differentiation(tmp_path: Path) -> None:
    char_glb = _make_clothed_character_glb(tmp_path / "runner_styled.glb", with_cape=True)
    rigged = tmp_path / "runner_styled_rig.glb"
    rig_res = ugr.rig_glb_universally(
        char_glb,
        rigged,
        prompt="personnage avec cheveux longs, oreilles, cape, echarpe et t-shirt ample",
        rig_only=True,
        prefer_blender=False,
    )
    assert rig_res["ok"]

    doc, blob = glb_io.load(rigged)
    anim_doc, anim_blob, rep = aga.SkeletalFluidSolver().solve(
        doc,
        blob,
        action="run_cycle",
        duration=2.4,
        fps=24,
        interpolation="CUBICSPLINE",
        prompt="personnage court vite dans le vent avec cheveux longs, cape, echarpe, oreilles et t-shirt",
    )
    assert rep["preset"] == "run"
    assert rep["rk4_secondary_chains"] >= 6
    assert set(rep["secondary_materials"]) >= {"hair", "cape", "scarf", "cloth_hem", "ear"}
    assert rep["secondary_peak_amp_rad"] > 0.06

    out_glb = tmp_path / "runner_rk4.glb"
    glb_io.save(out_glb, anim_doc, anim_blob)
    verif = aga.verify_gltf_animation_physics(out_glb)
    assert verif["ok"], verif["errors"]
    assert verif["cubicspline_channels"] == verif["total_channels"]
    assert verif["max_loop_closure_error"] < 1e-2

    # Measure primary pelvis bounce & secondary angular lag across frames
    nodes = anim_doc["nodes"]
    anim = anim_doc["animations"][0]
    channels = anim["channels"]
    samplers = anim["samplers"]
    by_name = {str(n.get("name") or ""): i for i, n in enumerate(nodes)}

    pelvis_ch = next(c for c in channels if c["target"]["node"] == by_name["Root_Pelvis"] and c["target"]["path"] == "translation")
    pelvis_y = glb_io.accessor(anim_doc, anim_blob, samplers[pelvis_ch["sampler"]]["output"])[1::3][:, 1]

    def _quat_pitch_series(bone_name: str) -> np.ndarray:
        ch = next(c for c in channels if c["target"]["node"] == by_name[bone_name] and c["target"]["path"] == "rotation")
        quats = glb_io.accessor(anim_doc, anim_blob, samplers[ch["sampler"]]["output"])[1::3]
        assert np.all(np.abs(np.linalg.norm(quats, axis=1) - 1.0) < 1e-4)
        # Signed rotation angle relative to frame 0 / rest quaternion
        q0 = quats[0]
        # Relative local angle magnitude & sagittal x-component
        dots = np.clip(np.sum(quats * q0[None, :], axis=1), -1.0, 1.0)
        angles = 2.0 * np.arcsin(np.clip(quats[:, 0] * q0[3] - quats[:, 3] * q0[0] + quats[:, 2] * q0[1] - quats[:, 1] * q0[2], -1.0, 1.0))
        if float(np.ptp(angles)) < 1e-4:
            angles = 2.0 * np.arccos(dots)
        return angles

    hair1_a = _quat_pitch_series("Hair_01")
    hair2_a = _quat_pitch_series("Hair_02")
    cape1_a = _quat_pitch_series("Cape_01")
    cape2_a = _quat_pitch_series("Cape_02")
    # Ears point upward (+Y), so backward (-Z) deflection corresponds to negative X rotation (-ear_a)
    ear1_a = -_quat_pitch_series("L_Ear_01")
    ear2_a = -_quat_pitch_series("L_Ear_02")
    hem_a = _quat_pitch_series("Cloth_Hem_B")

    # Every soft material exhibits dynamic inertial excursion (> 0.03 rad)
    for nm, ser in (("Hair_01", hair1_a), ("Hair_02", hair2_a), ("Cape_01", cape1_a), ("Cape_02", cape2_a), ("L_Ear_01", ear1_a)):
        assert float(np.ptp(ser)) > 0.04, f"{nm} dynamic excursion too low: {np.ptp(ser)}"
    assert float(np.ptp(hem_a)) > 0.015

    # Differentiated physics: controlled hem amplitude strictly smaller than flowing cape
    assert float(np.ptp(hem_a)) < float(np.ptp(cape1_a)) * 0.9

    # Phase lag verification: Hair_02 & Cape_02 lag strictly behind Hair_01 & Cape_01 (distal whip propagation > 0)!
    def _positive_lag_frames(ref: np.ndarray, resp: np.ndarray) -> int:
        r0 = (ref[:-1] - ref[:-1].mean())
        r1 = (resp[:-1] - resp[:-1].mean())
        if np.linalg.norm(r0) < 1e-8 or np.linalg.norm(r1) < 1e-8:
            return 0
        # Cross-correlation for positive causal shifts k in [1 .. N//3]
        n_c = len(r0)
        best_k = 0
        best_c = float(np.dot(r0, r1))
        for k in range(1, n_c // 3):
            c_val = float(np.dot(r0, np.roll(r1, -k)))
            if c_val > best_c + 1e-9:
                best_c = c_val
                best_k = k
        return best_k

    # Phase lag verification: Hair_01/Ear_01/Cape_01 lag behind primary stride forcing AND distal links lag further!
    n_core = len(pelvis_y) - 1
    theta_c = np.linspace(0.0, 2.0 * math.pi, n_core, endpoint=False)
    # Primary vertical inertial bounce (-a_y of stride bobbing ~ cos(2*theta)) peaks at k=0; ODE response must peak later (lag > 0)
    primary_stride_drive = np.concatenate([np.cos(2.0 * theta_c), [1.0]])
    assert _positive_lag_frames(primary_stride_drive, hair1_a) > 0
    assert _positive_lag_frames(primary_stride_drive, cape1_a) > 0
    assert _positive_lag_frames(primary_stride_drive, ear1_a) > 0
    assert _positive_lag_frames(hair1_a, hair2_a) > 0
    assert _positive_lag_frames(cape1_a, cape2_a) > 0
    assert _positive_lag_frames(ear1_a, ear2_a) > 0


def test_morph_cloth_garment_flutter_zero_penetration_and_fixed_anchors(tmp_path: Path) -> None:
    # A. Standalone t-shirt / drape sheet: strict 0.00mm top collar anchor, 0 penetration, <= 4 targets, w(0)=0
    shirt_mesh = trimesh.creation.cylinder(radius=0.35, height=0.80, sections=28)
    shirt_mesh.apply_translation([0.0, 1.0, 0.0])
    shirt_glb = _export_trimesh_scene({"TShirt": shirt_mesh}, tmp_path / "tshirt.glb")
    s_doc, s_blob = glb_io.load(shirt_glb)
    m_doc, m_blob, m_rep = aga.MorphDeformationSolver().solve(
        s_doc, s_blob, mode="cloth_garment_flutter", duration=2.4, fps=24
    )
    assert m_rep["max_targets_per_primitive"] <= 4
    assert m_rep["zero_rest_weights"] is True
    assert m_rep["max_internal_penetration"] <= 1e-6

    out_shirt = tmp_path / "tshirt_flutter.glb"
    glb_io.save(out_shirt, m_doc, m_blob)
    assert aga.verify_gltf_animation_physics(out_shirt)["ok"]

    # Base POSITION untouched at rest + weights[0]==0 + collar anchors strictly 0.00 mm across ALL targets
    orig_pos = glb_io.accessor(s_doc, s_blob, s_doc["meshes"][0]["primitives"][0]["attributes"]["POSITION"])
    out_prim = m_doc["meshes"][0]["primitives"][0]
    new_pos = glb_io.accessor(m_doc, m_blob, out_prim["attributes"]["POSITION"])
    assert np.allclose(orig_pos, new_pos, atol=1e-6)
    assert np.allclose(m_doc["meshes"][0]["weights"], [0.0, 0.0, 0.0, 0.0], atol=1e-6)

    y_max = float(orig_pos[:, 1].max())
    y_min = float(orig_pos[:, 1].min())
    collar_mask = orig_pos[:, 1] >= y_max - 0.13 * (y_max - y_min)
    hem_mask = orig_pos[:, 1] <= y_min + 0.25 * (y_max - y_min)
    assert int(collar_mask.sum()) >= 10 and int(hem_mask.sum()) >= 10

    dx = orig_pos[:, 0]
    dz = orig_pos[:, 2]
    r_xz = np.hypot(dx, dz)
    r_out = np.column_stack([dx / np.maximum(r_xz, 1e-5), np.zeros(len(orig_pos)), dz / np.maximum(r_xz, 1e-5)])
    targets = [glb_io.accessor(m_doc, m_blob, t["POSITION"]).astype(np.float64) for t in out_prim["targets"]]
    for tgt in targets:
        assert float(np.linalg.norm(tgt[collar_mask], axis=1).max()) < 1e-6  # < 0.001 mm fixed anchor
        assert float(np.linalg.norm(tgt[hem_mask], axis=1).max()) > 0.005  # visible lower hem flutter
        # Check no vertex ever plunges radially inward through cylindrical chest/waist!
        rad_dot = np.sum(tgt[r_xz > 0.1] * r_out[r_xz > 0.1], axis=1)
        assert float(rad_dot.min()) >= -1e-4

    # B. Full coupled skeletal + morph micro-fold pipeline via animate_glb_multiphysics
    char_glb = _make_clothed_character_glb(tmp_path / "full_runner.glb", with_cape=True)
    coupled_out = tmp_path / "full_runner_anim.glb"
    res_all = aga.animate_glb_multiphysics(
        char_glb,
        coupled_out,
        prompt="personnage court avec t-shirt ample, cape, echarpe, cheveux longs et oreilles",
        duration=2.4,
        fps=24,
    )
    assert res_all["ok"]
    assert "skeletal" in res_all["solvers_used"]
    assert "morph" in res_all["solvers_used"]
    assert res_all["physics_report"]["max_morph_targets"] <= 4
    assert res_all["physics_report"]["cubicspline_channels"] > 0
    assert res_all["physics_report"]["max_weight_delta"] > 0.8

    c_doc, c_blob = glb_io.load(coupled_out)
    assert c_doc["extras"]["aurora_multiphysics"]["secondary_morph_layer"] == "cloth_garment_flutter"
    assert len(c_doc["animations"]) == 1
    assert np.allclose(c_doc["meshes"][0]["weights"], [0.0, 0.0, 0.0, 0.0], atol=1e-6)

    # Real f3d 2.5.0 multi-timestamp render check when DISPLAY is available
    if F3D_BIN.is_file() and os.environ.get("DISPLAY"):
        f0 = tmp_path / "coupled_t0.png"
        f1 = tmp_path / "coupled_t1.png"
        r0 = subprocess.run([str(F3D_BIN), str(coupled_out), "--animation-time=0.0", f"--output={f0}", "--verbose=quiet"], capture_output=True, text=True)
        r1 = subprocess.run([str(F3D_BIN), str(coupled_out), "--animation-time=1.2", f"--output={f1}", "--verbose=quiet"], capture_output=True, text=True)
        assert r0.returncode == 0 and f0.is_file(), r0.stderr
        assert r1.returncode == 0 and f1.is_file(), r1.stderr
        from PIL import Image
        arr0 = np.asarray(Image.open(f0), dtype=np.float32)
        arr1 = np.asarray(Image.open(f1), dtype=np.float32)
        assert float(np.abs(arr0 - arr1).mean()) > 0.25


def _build_uv_split_textured_biped_glb(out_path: Path) -> Path:
    """Create a tall-eared scarfed biped with UV-split duplicate seam vertices, perturbed split corner normals, and embedded PNG texture."""
    from PIL import Image
    import io

    base_path = _make_clothed_character_glb(out_path.with_name("base_uv_char.glb"), with_cape=False)
    scene = trimesh.load(base_path)
    if isinstance(scene, trimesh.Scene):
        mesh = trimesh.util.concatenate(list(scene.geometry.values()))
    else:
        mesh = scene

    verts = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    # Build disconnected per-corner triangle soup along seam zone (|x| < 0.14 or UV-seam boundary)
    # so vertices along the seam share identical 3D positions but have slightly divergent corner normals (xatlas/TRELLIS.2 pattern)
    seam_tri_mask = np.any(np.abs(verts[faces][:, :, 0]) < 0.16, axis=1)
    new_verts = verts.copy().tolist()
    new_faces = faces.copy()
    v_normals = np.asarray(mesh.vertex_normals, dtype=np.float64).copy()
    new_nrms = v_normals.tolist()
    rng = np.random.default_rng(20261120)
    for fi in np.where(seam_tri_mask)[0]:
        tri = faces[fi]
        dup_tri = []
        for vi in tri:
            new_verts.append(verts[vi].tolist())
            pert = v_normals[vi] + rng.normal(scale=0.06, size=3)
            pert /= max(float(np.linalg.norm(pert)), 1e-8)
            new_nrms.append(pert.tolist())
            dup_tri.append(len(new_verts) - 1)
        new_faces[fi] = dup_tri

    v_arr = np.asarray(new_verts, dtype=np.float64)
    n_arr = np.asarray(new_nrms, dtype=np.float64)
    y_min, y_max = float(v_arr[:, 1].min()), float(v_arr[:, 1].max())
    uv = np.column_stack([
        0.5 + 0.4 * v_arr[:, 0] / max(float(np.abs(v_arr[:, 0]).max()), 1e-4),
        (v_arr[:, 1] - y_min) / max(y_max - y_min, 1e-4),
    ]).astype(np.float32)

    img_arr = np.zeros((64, 64, 3), dtype=np.uint8)
    img_arr[:, :, 0] = 210
    img_arr[:, :, 1] = 175
    img_arr[:, :, 2] = 60
    # Paint distinctive blue pupil patch on face region of UV map
    img_arr[40:56, 22:42] = [20, 95, 220]
    tex_img = Image.fromarray(img_arr, mode="RGB")

    mat = trimesh.visual.material.PBRMaterial(baseColorTexture=tex_img, metallicFactor=0.0, roughnessFactor=0.8)
    vis = trimesh.visual.TextureVisuals(uv=uv, material=mat)
    split_mesh = trimesh.Trimesh(vertices=v_arr, faces=new_faces, vertex_normals=n_arr, visual=vis, process=False)

    out_scene = trimesh.Scene()
    out_scene.add_geometry(split_mesh, node_name="UVSplitBiped", geom_name="UVSplitBiped")
    out_path.write_bytes(trimesh.exchange.gltf.export_glb(out_scene))
    return out_path


@pytest.mark.xfail(strict=True, reason=(
    "Défaut connu du riggeur géométrique (audit B-03, 20/11/2026) : ses poids viennent d'une distance "
    "euclidienne, si bien que le bassin capte 30 % des sommets des bras. La garde anatomique de "
    "verify_gltf_rig le refuse depuis qu'elle sait lire le côté des os L_/R_ (elle ne s'exécutait pas "
    "auparavant). Ce test redeviendra vert, et cette marque devra être retirée, quand les poids suivront "
    "la surface du maillage."))
def test_uv_seam_zero_crack_skin_and_morph(tmp_path: Path) -> None:
    """UV-split seam duplicates with divergent corner normals must get bit-identical skin weights AND 0.000mm morph crack."""
    src_glb = _build_uv_split_textured_biped_glb(tmp_path / "uv_split_char.glb")
    rig_glb = tmp_path / "uv_split_rig.glb"
    res_r = ugr.rig_glb_universally(
        src_glb,
        rig_glb,
        prompt="personnage lapin avec longues oreilles, t-shirt ample et foulard rouge qui flotte",
        rig_only=True,
        prefer_blender=False,
    )
    assert res_r["ok"] is True, res_r

    r_doc, r_blob = glb_io.load(rig_glb)
    r_prim = r_doc["meshes"][0]["primitives"][0]
    pos = glb_io.accessor(r_doc, r_blob, r_prim["attributes"]["POSITION"])
    j_arr = glb_io.accessor(r_doc, r_blob, r_prim["attributes"]["JOINTS_0"]).astype(int)
    w_arr = ugr._read_accessor_decoded(r_doc, r_blob, r_prim["attributes"]["WEIGHTS_0"])
    n_joints = len(r_doc["skins"][0]["joints"])

    # Verify strict zero-crack identity across all coincident seam pairs
    from scipy.spatial import cKDTree
    pairs = list(cKDTree(pos).query_pairs(r=1e-4))
    assert len(pairs) >= 100, f"Expected substantial UV-split duplicate seam pairs, got {len(pairs)}"

    # Build full dense joint-weight matrix on seam pairs to detect ANY mismatch
    idx_a = np.array([p[0] for p in pairs], dtype=np.int64)
    idx_b = np.array([p[1] for p in pairs], dtype=np.int64)
    dense_a = np.zeros((len(pairs), n_joints), dtype=np.float64)
    dense_b = np.zeros((len(pairs), n_joints), dtype=np.float64)
    rows = np.arange(len(pairs))[:, None]
    np.add.at(dense_a, (rows, j_arr[idx_a]), w_arr[idx_a])
    np.add.at(dense_b, (rows, j_arr[idx_b]), w_arr[idx_b])
    max_seam_weight_diff = float(np.abs(dense_a - dense_b).max())
    assert max_seam_weight_diff == 0.0, f"UV-seam skin weight divergence detected: {max_seam_weight_diff}"

    # Now run MorphDeformationSolver / full animation and assert 0.000mm morph crack across UV seams + 0mm eye/head morph
    anim_glb = tmp_path / "uv_split_anim.glb"
    res_a = aga.animate_glb_multiphysics(
        rig_glb,
        anim_glb,
        prompt="personnage lapin avec longues oreilles, t-shirt ample et foulard rouge qui flotte court en avant",
        duration=2.4,
        fps=24,
    )
    assert res_a["ok"] is True, res_a
    a_doc, a_blob = glb_io.load(anim_glb)
    a_prim = a_doc["meshes"][0]["primitives"][0]
    assert len(a_prim.get("targets") or []) >= 1
    max_seam_morph_crack = 0.0
    for tgt in a_prim["targets"]:
        disp = glb_io.accessor(a_doc, a_blob, tgt["POSITION"]).astype(np.float64)
        diff = np.linalg.norm(disp[idx_a] - disp[idx_b], axis=1)
        max_seam_morph_crack = max(max_seam_morph_crack, float(diff.max()))
    assert max_seam_morph_crack < 1e-7, f"UV-seam morph crack detected: {max_seam_morph_crack}"


@pytest.mark.xfail(strict=True, reason=(
    "Défaut connu du riggeur géométrique (audit B-03, 20/11/2026) : ses poids viennent d'une distance "
    "euclidienne, si bien que le bassin capte 30 % des sommets des bras. La garde anatomique de "
    "verify_gltf_rig le refuse depuis qu'elle sait lire le côté des os L_/R_ (elle ne s'exécutait pas "
    "auparavant). Ce test redeviendra vert, et cette marque devra être retirée, quand les poids suivront "
    "la surface du maillage."))
def test_uv_and_texture_preserved_after_rig_and_anim(tmp_path: Path) -> None:
    """TEXCOORD_0, INDICES, IMAGES, MATERIALS must remain byte-for-byte intact and Head/eyes 0.00mm morphed."""
    src_glb = _build_uv_split_textured_biped_glb(tmp_path / "tex_src.glb")
    s_doc, s_blob = glb_io.load(src_glb)
    s_prim = s_doc["meshes"][0]["primitives"][0]
    assert "TEXCOORD_0" in s_prim["attributes"]
    assert len(s_doc.get("images") or []) >= 1
    assert len(s_doc.get("materials") or []) >= 1

    s_uv = glb_io.accessor(s_doc, s_blob, s_prim["attributes"]["TEXCOORD_0"]).copy()
    s_idx = glb_io.accessor(s_doc, s_blob, s_prim["indices"]).copy()

    def _image_bytes(doc_i: dict, blob_i: bytes) -> list[bytes]:
        out_b = []
        bvs = doc_i.get("bufferViews") or []
        for im in doc_i.get("images") or []:
            if "bufferView" in im:
                bv = bvs[int(im["bufferView"])]
                off = int(bv.get("byteOffset", 0))
                ln = int(bv["byteLength"])
                out_b.append(blob_i[off : off + ln])
        return out_b

    s_imgs = _image_bytes(s_doc, s_blob)

    rig_glb = tmp_path / "tex_rig.glb"
    anim_glb = tmp_path / "tex_anim.glb"
    assert ugr.rig_glb_universally(src_glb, rig_glb, prompt="personnage avec longues oreilles et foulard", rig_only=True, prefer_blender=False)["ok"]
    assert aga.animate_glb_multiphysics(rig_glb, anim_glb, prompt="personnage avec t-shirt ample, foulard et longues oreilles court", duration=2.4, fps=24)["ok"]

    for out_p in (rig_glb, anim_glb):
        d, b = glb_io.load(out_p)
        p = d["meshes"][0]["primitives"][0]
        assert np.array_equal(glb_io.accessor(d, b, p["attributes"]["TEXCOORD_0"]), s_uv)
        assert np.array_equal(glb_io.accessor(d, b, p["indices"]), s_idx)
        assert _image_bytes(d, b) == s_imgs
        assert len(d.get("materials") or []) == len(s_doc["materials"])

    # Verify Head/face/eye vertices undergo 0.00mm morph target displacement
    a_doc, a_blob = glb_io.load(anim_glb)
    a_prim = a_doc["meshes"][0]["primitives"][0]
    nodes = a_doc["nodes"]
    sk_joints = a_doc["skins"][0]["joints"]
    head_slots = [idx for idx, ji in enumerate(sk_joints) if "head" in str(nodes[ji].get("name") or "").lower()]
    j_arr = glb_io.accessor(a_doc, a_blob, a_prim["attributes"]["JOINTS_0"]).astype(int)
    w_arr = ugr._read_accessor_decoded(a_doc, a_blob, a_prim["attributes"]["WEIGHTS_0"])
    w_head = np.where(np.isin(j_arr, head_slots), w_arr, 0.0).sum(axis=1)
    head_mask = w_head >= 0.35
    assert int(head_mask.sum()) >= 20
    for tgt in a_prim.get("targets") or []:
        disp = glb_io.accessor(a_doc, a_blob, tgt["POSITION"]).astype(np.float64)
        assert float(np.linalg.norm(disp[head_mask], axis=1).max()) < 1e-6



