# Archivé le 21/11/2026 depuis application/python-services/mocap_bake_bpy.py (commit 6a7d93d) : lignes 148-283
# (amplify_bvh_arm_swing), 437-475 (_amplify_arm_swing), 494-576 (_apply_neck_limit, _apply_foot_ground_clamp,
# _bake_finger_curl), 610-669 (_root_bounce, _clamp_mixamo_spine) et 686-704 (l'appel d'amplification de run_mocap_bake).
# Retirés du chemin par défaut du transfert : ce sont des retouches de MARCHE appliquées à tout mouvement. Banc du
# 21/11/2026 (« une escrimeuse ... qui salue puis se met en garde ») : le salut était amplifié ×1,6 autour de sa
# médiane comme un balancement de bras trop faible ; le serrage de la colonne (12°, 12°, 10°, cou 22°, tête 18°)
# corrigeait une sur-rotation qui venait de la pose en T du transfert (cause corrigée à la source :
# transfert_mouvement.py, pose de correspondance par arc minimal), et aurait encore tronqué une flexion du buste
# réelle ; les limites de cou (−14..22°, ±20°) sont plus étroites que l'amplitude cervicale ordinaire ; la
# courbure des doigts, le facteur ×1,35 des bras FK et la borne locale du pied IK ne viennent d'aucune mesure.
# Aucune ne mesurait si le mouvement livré restait le mouvement source. _root_bounce était déjà du code mort.
# Code mort : jamais importé. Mesures : application/output/3d/juge/mouvement_transfert/20261121/.
from __future__ import annotations

import math
import os
import sys
import types

# bpy is only importable inside a running Blender. Import lazily so the file
# still passes `python -m py_compile`.
if "bpy" in sys.modules or os.environ.get("AURORA_INSIDE_BLENDER"):
    import bpy  # type: ignore
    import mathutils  # type: ignore
else:  # pragma: no cover - typechecking convenience
    bpy = None  # type: ignore
    mathutils = None  # type: ignore


def amplify_bvh_arm_swing(src: str, dst: str, factor: float = 1.6) -> dict:
    """Amplify arm swing DIRECTLY at the BVH source (before retarget).

    Why this matters: retarget_bvh transfers Euler rotations from BVH joints
    to Rigify pose bones; Rigify FK controls then feed the DEF-arm bones that
    deform the mesh. On the way, Rigify's IK auto-solver + FK->DEF chain
    dampens the signal, and MoMask/HumanML3D-trained MoMask itself often
    outputs walks with 5-6 cm wrist swing (below what reads as "swinging").
    Amplifying at the pose fcurve level is fragile (rotation_mode differs
    between rigs, quaternion component scaling is not a valid rotation
    amplification). Amplifying at the BVH source is unambiguous: every
    rotation is an explicit Euler angle in the joint's local frame; scaling
    each rotation channel away from its median value stretches the pose
    without changing its axes.

    ``factor > 1.0`` broadens the swing; ``factor = 1.0`` is a no-op.

    Returns a report dict with the delta amp per joint.
    """
    if factor <= 1.001:
        # no-op: copy the file so the caller can pass ``dst`` uniformly
        with open(src, "r", encoding="utf-8", errors="replace") as _in:
            data = _in.read()
        with open(dst, "w", encoding="utf-8") as _out:
            _out.write(data)
        return {"factor": factor, "amplified_joints": [], "noop": True}

    import numpy as _np

    # target joints — HumanML3D/MoMask BVH names. LeftShoulder is the
    # collar bone (small motion). LeftArm is the upper arm bone (the main
    # swing carrier — 90% of visible arm motion comes from here).
    targets = {
        "LeftArm": 1.0,
        "RightArm": 1.0,
        "LeftShoulder": 0.6,   # dampen collar since Shoulder+Arm compound
        "RightShoulder": 0.6,
        "LeftForeArm": 0.7,    # elbow follows shoulder swing partially
        "RightForeArm": 0.7,
    }

    lines = open(src, "r", encoding="utf-8", errors="replace").read().splitlines()

    # Parse hierarchy: build joint_name -> (start_col, n_channels).
    # BVH order: root has 6 channels, each JOINT has 3 (or 6). We scan and
    # accumulate channel counts in the order joints appear in the header.
    joint_stack = []
    joint_start = {}   # name -> starting column in the motion frame
    joint_nch = {}     # name -> number of channels
    joint_chan_order = {}  # name -> list of channel names (in order)
    col = 0
    header_end_idx = None
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s == "MOTION":
            header_end_idx = i
            break
        if s.startswith("ROOT ") or s.startswith("JOINT "):
            name = s.split(None, 1)[1].strip()
            joint_stack.append(name)
        elif s.startswith("CHANNELS "):
            parts = s.split()
            nch = int(parts[1])
            chans = parts[2:2 + nch]
            name = joint_stack[-1] if joint_stack else "ROOT"
            joint_start[name] = col
            joint_nch[name] = nch
            joint_chan_order[name] = chans
            col += nch
        elif s == "}":
            if joint_stack:
                joint_stack.pop()

    if header_end_idx is None:
        raise RuntimeError("BVH: no MOTION section found")

    # Read motion rows into a numpy matrix
    motion_lines = []
    header_lines = lines[:header_end_idx + 1]
    for ln in lines[header_end_idx + 1:]:
        if ln.strip().startswith("Frames:") or ln.strip().startswith("Frame Time:") or ln.strip() == "":
            header_lines.append(ln)
            continue
        motion_lines.append(ln)
    if not motion_lines:
        raise RuntimeError("BVH: empty MOTION block")

    # Build matrix, tolerate ragged rows by truncating to shortest length
    rows = []
    ncols_all = col
    for ln in motion_lines:
        toks = ln.split()
        if len(toks) < ncols_all:
            # bad line — skip; we'll pad-drop the trailing rows later
            continue
        rows.append([float(t) for t in toks[:ncols_all]])
    if not rows:
        raise RuntimeError("BVH: no parseable motion rows")
    M = _np.array(rows, dtype=_np.float64)  # (T, ncols_all)

    report_amp = []
    for jname, mult in targets.items():
        if jname not in joint_start:
            continue
        start = joint_start[jname]
        nch = joint_nch[jname]
        chans = joint_chan_order[jname]
        # only amplify rotation channels (not position)
        for ci, chan in enumerate(chans):
            if "rotation" not in chan.lower() and not chan.lower().endswith("rot"):
                continue
            column = start + ci
            values = M[:, column]
            # centre around median (robust) then scale
            med = float(_np.median(values))
            local_factor = 1.0 + (factor - 1.0) * mult
            new_vals = med + (values - med) * local_factor
            # clip to sane rotation range (BVH is degrees, walks stay within
            # +/- 60 deg per axis; clamping avoids the amplified pose from
            # gimbal-flipping the arm through the torso).
            new_vals = _np.clip(new_vals, med - 55.0, med + 55.0)
            M[:, column] = new_vals
        report_amp.append((jname, local_factor))

    # Write back
    out_lines = list(header_lines)
    for r in M:
        out_lines.append("\t".join("%.6f" % v for v in r))
    with open(dst, "w", encoding="utf-8") as _out:
        _out.write("\n".join(out_lines))
    return {
        "factor": factor,
        "amplified_joints": report_amp,
        "T": int(M.shape[0]),
        "cols": int(M.shape[1]),
    }


def _amplify_arm_swing(rig, factor: float = 1.4) -> int:
    """Multiply the DEF-upper_arm.L/R rotation deltas by ``factor``.

    Retargeted BVHs from MoMask sometimes come out with a subtle arm swing
    because the source SMPL rest arms hang slightly forward. We scan the
    fcurves and scale keyframe values away from their frame-1 baseline.
    """
    if factor <= 1.001:
        return 0
    if not rig.animation_data or not rig.animation_data.action:
        return 0
    act = rig.animation_data.action
    fcurves = _iter_action_fcurves(act)
    targets = {"upper_arm_fk.L", "upper_arm_fk.R", "upper_arm.L", "upper_arm.R"}
    modified = 0
    for fc in fcurves:
        dp = fc.data_path
        if "rotation" not in dp:
            continue
        # find the bone name inside pose.bones["..."].rotation_...
        bone = None
        try:
            l = dp.index('"')
            r = dp.index('"', l + 1)
            bone = dp[l + 1 : r]
        except ValueError:
            continue
        if bone not in targets:
            continue
        if len(fc.keyframe_points) < 2:
            continue
        baseline = fc.keyframe_points[0].co.y
        for kp in fc.keyframe_points:
            kp.co.y = baseline + (kp.co.y - baseline) * factor
            kp.handle_left.y = baseline + (kp.handle_left.y - baseline) * factor
            kp.handle_right.y = baseline + (kp.handle_right.y - baseline) * factor
        fc.update()
        modified += 1
    return modified


def _apply_neck_limit(rig) -> bool:
    _to_pose_mode(rig)
    neck = (
        rig.pose.bones.get("neck")
        or rig.pose.bones.get("neck_fk")
        or rig.pose.bones.get("neck.001")
    )
    if neck is None:
        return False
    if any(c.type == "LIMIT_ROTATION" for c in neck.constraints):
        return True
    lr = neck.constraints.new(type="LIMIT_ROTATION")
    lr.owner_space = "LOCAL"
    lr.use_limit_x = True
    lr.min_x = math.radians(-14.0)
    lr.max_x = math.radians(22.0)
    lr.use_limit_z = True
    lr.min_z = math.radians(-20.0)
    lr.max_z = math.radians(20.0)
    return True


def _apply_foot_ground_clamp(rig) -> int:
    """Prevent foot_ik from dipping below the mesh ground by pinning min z.

    Real ground is the ``ground_z`` argv (world Z of the mesh minimum), but
    the foot_ik target is in the rig LOCAL frame. Setting min_y = 0 in LOCAL
    keeps the foot from sliding backwards under the rest pose. For genuine
    floor-lock we lean on the ROOT VERTICAL BOUNCE below plus foot_ik
    LIMIT_LOCATION.
    """
    _to_pose_mode(rig)
    added = 0
    for side in ("L", "R"):
        foot = rig.pose.bones.get(f"foot_ik.{side}") or rig.pose.bones.get(f"foot.{side}")
        if foot is None:
            continue
        if any(c.type == "LIMIT_LOCATION" for c in foot.constraints):
            continue
        ll = foot.constraints.new(type="LIMIT_LOCATION")
        ll.owner_space = "LOCAL"
        ll.use_min_y = True
        ll.min_y = 0.0
        added += 1
    return added


def _bake_finger_curl(rig) -> int:
    """Curl fingers so open-hand MoMask output doesn't read as starfish.

    We keyframe DEF- finger bones at frame 1 with a mild curl. When the
    retarget action doesn't touch these bones (it doesn't), the value holds
    for the whole clip.
    """
    _to_pose_mode(rig)
    stems = ("def-f_index", "def-f_middle", "def-f_ring", "def-f_pinky", "def-thumb")
    curl_by_seg = {"01": 0.22, "02": 0.55, "03": 0.60}
    thumb_by_seg = {"01": 0.08, "02": 0.30, "03": 0.35}
    curled = 0
    for pb in rig.pose.bones:
        n = pb.name.lower()
        if not any(n.startswith(s) for s in stems):
            continue
        seg = None
        for s in (".01.", ".02.", ".03."):
            if s in n:
                seg = s[1:3]
                break
        if seg is None:
            continue
        c = (thumb_by_seg if "thumb" in n else curl_by_seg).get(seg, 0.0)
        if c == 0.0:
            continue
        for _c in pb.constraints:
            _c.mute = True
        pb.rotation_mode = "XYZ"
        pb.rotation_euler.x = c
        try:
            pb.keyframe_insert(data_path="rotation_euler", index=0, frame=1)
            curled += 1
        except Exception:
            pass
    return curled


def _root_bounce(rig, frame_count: int, fps: int) -> int:
    """Add a subtle sinusoidal head bob if the retarget didn't already."""
    torso = rig.pose.bones.get("torso") or rig.pose.bones.get("spine_fk")
    if torso is None:
        return 0
    # Skip if any keyframe on torso.location[2] already exists
    if rig.animation_data and rig.animation_data.action:
        for fc in _iter_action_fcurves(rig.animation_data.action):
            if torso.name in fc.data_path and "location" in fc.data_path and fc.array_index == 2:
                return 0
    torso.rotation_mode = "XYZ"
    torso.location.z = 0.0
    for f in range(1, frame_count + 1):
        t = (f - 1) / max(1, fps)
        torso.location.z = 0.010 * math.sin(2 * math.pi * 2.0 * t)
        torso.keyframe_insert(data_path="location", index=2, frame=f)
    return frame_count


def _clamp_mixamo_spine(rig) -> int:
    """Bake-clamp the Mixamo spine/neck rotation keyframes to a physiological
    range. Retargeting a HumanML3D/MoMask BVH onto a Mixamo skeleton over-rotates
    the spine chain (Spine1/Spine2 up to 100+deg vs ~10deg natural) because the
    source and Mixamo spine rest orientations differ, folding the waist and
    shattering the torso mesh. We slerp each over-limit keyframe quaternion back
    toward identity, capping the angle, and bake it into the keys so it survives
    glTF export (constraints are not evaluated by three.js). No-op on non-Mixamo
    rigs (bones absent) and on already-natural motion."""
    import mathutils
    act = rig.animation_data.action if rig.animation_data else None
    if not act:
        return 0
    limits = {
        "mixamorig:Spine": 12.0, "mixamorig:Spine1": 12.0, "mixamorig:Spine2": 10.0,
        "mixamorig:Neck": 22.0, "mixamorig:Head": 18.0,
    }
    total = 0
    for name, max_deg in limits.items():
        pb = rig.pose.bones.get(name)
        if not pb:
            continue
        dp = pb.path_from_id("rotation_quaternion")
        fcs = {fc.array_index: fc for fc in act.fcurves if fc.data_path == dp}
        if len(fcs) < 4:
            continue
        maxr = math.radians(max_deg)
        kmap = {i: {int(round(kp.co.x)): kp for kp in fcs[i].keyframe_points} for i in range(4)}
        for f in sorted(kmap[0].keys()):
            q = mathutils.Quaternion((fcs[0].evaluate(f), fcs[1].evaluate(f),
                                      fcs[2].evaluate(f), fcs[3].evaluate(f)))
            q.normalize()
            if q.angle > maxr and q.angle > 1e-4:
                qc = mathutils.Quaternion().slerp(q, maxr / q.angle)
                for i, val in enumerate((qc.w, qc.x, qc.y, qc.z)):
                    if f in kmap[i]:
                        kmap[i][f].co.y = val
                total += 1
        for fc in fcs.values():
            fc.update()
    return total


# --- extrait de run_mocap_bake (étape 1, amplification à la source) ---
#     # STEP 1: BVH-source arm swing amplification. MoMask walks often produce
#     # 5-6 cm wrist swing; on a mesh with damped skinning that reads as "no
#     # swing at all". Amplifying the source Euler angles at the arm/shoulder
#     # joints stretches the swing WITHOUT changing rotation axes, which is
#     # unambiguous (unlike quaternion component scaling at the pose level).
#     # See ``amplify_bvh_arm_swing`` docstring.
#     _tmp_bvh_files: list[str] = []
#     _arm_amp = float(os.environ.get("AURORA_MOCAP_BVH_ARM_AMP", "1.6"))
#     if _arm_amp > 1.001:
#         try:
#             import tempfile as _tf
#             with _tf.NamedTemporaryFile(suffix="_armswing.bvh", delete=False) as _tfh:
#                 amplified = _tfh.name
#             _tmp_bvh_files.append(amplified)
#             _rep = amplify_bvh_arm_swing(bvh_path, amplified, factor=_arm_amp)
#             bvh_path = amplified
#             report["steps"]["bvh_arm_swing_amp"] = _rep
#         except Exception as exc:
#             report["steps"]["bvh_arm_swing_amp_error"] = str(exc)
