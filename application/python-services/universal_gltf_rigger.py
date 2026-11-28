#!/usr/bin/env python3
"""Universal glTF 2.0 Morphological Rigging Engine (`universal_gltf_rigger.py`).

Autonomously rigs ANY 3D glTF 2.0 `.glb` asset when Animation = "ON" without a
temporal movement description (`rig_only=True`), or prepares a clean skeleton for
downstream animation across 4 universal morpho-topological families with ZERO
hardcoded character names, colors, or fixed coordinates:

  1. `biped_humanoid` / `quadruped_creature`:
     - Uses Blender + `rigify_autorig.py --rig-only` when available and valid
       (`prefer_blender=True`), with automatic fallback to pure geometric
       skeleton extraction + region-gated anatomical skinning.
  2. `botanical_branching`:
     - Detects vertical botanical proportions (`R_haut / R_bas`, crown lobes,
       plant ontology) and builds `Root_Base -> Trunk_01 -> Trunk_02 ->
       Trunk_Apex -> Branch_* + Canopy_Top` with C1-smooth cylindrical/radial
       weights anchored at the base.
  3. `articulated_multiparts`:
     - Separates significant topological/node components (`<= 32` bones), sets
       `Root_Main` on the primary chassis/supporting body, and places child
       bones (`Wheel_*`, `Lid_*`, `Part_*`) at the optimal kinematic pivot
       (centroid for rotative/cylindrical parts, contact hinge edge for lids/doors)
       with 1.0 rigid weights and zero cross-part bleed.
  4. `axial_deformable`:
     - PCA eigen-decomposition `(e1, e2, e3)` building `Root_Base -> Segment_01
       .. Segment_K` (`K in [4, 7]`) along the principal axis plus transverse
       lateral bones when significant protrusions exist, with smooth C1/Hermite
       weights summing to 1.0.

Enforces strict glTF 2.0 invariants (`JOINTS_0` VEC4 UNSIGNED_SHORT 5123,
`WEIGHTS_0` VEC4 FLOAT 5126 normalized to 1.0 on 100.0% of vertices, exact
column-major `inverseBindMatrices = inv(W_joint) @ W_mesh` yielding < 1e-5
rest displacement ratio, acyclic TRS hierarchy, and full PBR/UV/color preservation).
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parents[1]
for _p in (str(_HERE), str(_REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import glb_io  # noqa: E402


# ---------------------------------------------------------------------------
#  1. Intent & Rig-Only Detection (no hardcoded characters)
# ---------------------------------------------------------------------------

_PLACEHOLDER_MOTIONS = frozenset({
    "",
    "animation demandee",
    "animation",
    "animation on",
    "on",
    "off",
    "auto",
    "none",
    "null",
    "rig",
    "rigging",
    "rig only",
    "rig_only",
    "rigge",
    "riggee",
    "en entier",
    "debout",
    "statique",
    "static",
    "immobile",
    "sans animation",
    "sans mouvement",
    "no animation",
    "no motion",
    "pour blender",
    "pour unity",
    "pour unreal",
    "pour unreal engine",
    "pour godot",
})

_VISUAL_STYLE_RE = re.compile(
    r"\b(?:style\s+(?:(?:dessin|film)\s+)?anim[ée]e?|(?:en\s+)?dessin\s+anim[ée]e?|"
    r"(?:animated|animation|anime|cartoon)\s+(?:art\s+)?style|style\s+(?:anime|cartoon|animation)|"
    r"film\s+d['’]animation)\b",
    re.IGNORECASE,
)

_NON_MOTION_META_RE = re.compile(
    r"\b(?:animation\s+on|animation\s+demand[eé]e?|en\s+entier|debout|statique|static|"
    r"immobile|rig(?:ging|g[ée]e?|\s+only)?|pour\s+(?:blender|unity|unreal(?:\s+engine)?|godot|maya|c4d))\b",
    re.IGNORECASE,
)

_NO_MOTION_NEGATION_RE = re.compile(
    r"\b(?:sans\s+animation|sans\s+mouvement|no\s+animation|no\s+motion|immobile|statique)\b",
    re.IGNORECASE,
)

# Comprehensive bilingual temporal kinetic action verb regex (excludes static poses like "debout", "en entier", "statique")
_KINETIC_ACTION_RE = re.compile(
    r"\b(?:"
    # French kinetic verbs & conjugated forms
    r"cour(?:ir|t|ent|s|ant)|march(?:er|e|ent|ant)|d[ée]ambul(?:er|e|ent)|fl[âa]n(?:er|e|ent)|prom[èe]n(?:er|e|ent)|"
    r"saut(?:er|e|ent|ant)|bond(?:ir|it|issent)|dans(?:er|e|ent|ant)|macarena|floss(?:er|e|ing)?|"
    r"vol(?:er|e|ent|ant)|plan(?:er|e)|battement[s]?\s+d['’]?ailes?|nag(?:er|e|ent|eant)|"
    r"tourn(?:er|e|ent|ant|oie|oient)|pivot(?:er|e|ent|ant)|pirouette[s]?|"
    r"(?:s['’]?\s*)?ouvr(?:ir|e|ent|ant)|(?:se\s+)?ferm(?:er|e|ent|ant)|"
    r"explos(?:er|e|ent|ant)|[ée]clat(?:er|e|ent)|"
    r"oscill(?:er|e|ent|ant)|balanc(?:er|e|ent)|ondul(?:er|e|ent|ant)|flott(?:er|e|ent)|"
    r"boug(?:er|e|ent|eant)|(?:s['’]?\s*)?anim(?:er|e|ent)|"
    r"ramp(?:er|e|ent)|serpent(?:er|e|ent)|trott(?:er|e|ent)|galop(?:er|e|ent)|"
    r"frapp(?:er|e|ent)|attaqu(?:er|e|ent)|combatt(?:re|ent)|combat[s]?\b|"
    r"salu(?:er|e|ent)|fait\s+coucou|grimp(?:er|e|ent)|escalad(?:er|e|ent)|"
    r"pouss(?:er|e|ent)|tir(?:er|e|ent)|soulev(?:er|e)|lanc(?:er|e|ent)|"
    r"tomb(?:er|e|ent)|s['’]effondr(?:er|e)|applaud(?:ir|it|issent)|"
    r"s['’]inclin(?:er|e)|s['’]ass(?:eoir|oit)|s['’]agenouill(?:er|e)|s['’]accroup(?:ir|it)|"
    r"roul(?:er|e|ent)|vibr(?:er|e|ent)|rug(?:ir|it|issent)|clignot(?:er|e|ent)|"
    r"coul(?:er|e|ent)|jaill(?:ir|it|issent)|pulv[ée]ris(?:er|e)|vaporis(?:er|e)|fum(?:er|e)|br[ûu]l(?:er|e)|"
    # English kinetic verbs & inflections
    r"run(?:s|ning)?|jog(?:s|ging)?|sprint(?:s|ing)?|"
    r"walk(?:s|ing)?|stroll(?:s|ing)?|stride|striding|"
    r"jump(?:s|ing)?|leap(?:s|ing)?|hop(?:s|ping)?|"
    r"danc(?:e|es|ing)|groove|grooving|"
    r"fl(?:y|ies|ying)|flap(?:s|ping)?|hover(?:s|ing)?|soar(?:s|ing)?|"
    r"swim(?:s|ming)?|"
    r"turn(?:s|ing)?|spin(?:s|ning)?|rotat(?:e|es|ing)|pivot(?:s|ing)?|gyrat(?:e|es|ing)|"
    r"open(?:s|ing)?|clos(?:e|es|ing)|"
    r"explod(?:e|es|ing)|burst(?:s|ing)?|"
    r"oscillat(?:e|es|ing)|swing(?:s|ing)?|sway(?:s|ing)?|wav(?:e|es|ing)|undulat(?:e|es|ing)|float(?:s|ing)?|"
    r"mov(?:e|es|ing)|animat(?:e|es)\s+(?:this|the|it)|"
    r"crawl(?:s|ing)?|slither(?:s|ing)?|trot(?:s|ting)?|gallop(?:s|ing)?|"
    r"punch(?:es|ing)?|kick(?:s|ing)?|strik(?:e|es|ing)|attack(?:s|ing)?|fight(?:s|ing)?|"
    r"climb(?:s|ing)?|push(?:es|ing)?|pull(?:s|ing)?|lift(?:s|ing)?|throw(?:s|ing)?|"
    r"fall(?:s|ing)?|clap(?:s|ping)?|bow(?:s|ing)?|roar(?:s|ing)?|vibrat(?:e|es|ing)|"
    r"roll(?:s|ing)?|blink(?:s|ing)?|puls(?:e|es|ing)|flow(?:s|ing)?|spray(?:s|ing)?|pour(?:s|ing)?"
    r")\b",
    re.IGNORECASE,
)


def _norm_ascii(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.casefold().replace("’", "'").split())


def _is_placeholder_motion(text: str | None) -> bool:
    if not text or not isinstance(text, str):
        return True
    norm = _norm_ascii(text)
    if norm in _PLACEHOLDER_MOTIONS:
        return True
    cleaned = _NON_MOTION_META_RE.sub(" ", text)
    cleaned = _VISUAL_STYLE_RE.sub(" ", cleaned)
    cleaned = re.sub(r"[\W_]+", " ", cleaned).strip()
    return not cleaned


def detect_rig_only_request(
    prompt: str,
    animation_flag: str = "auto",
    motion_prompt: str | None = None,
    request_reading: dict[str, Any] | None = None,
    custom_motion_text: str | None = None,
    mouvement_en: str | None = None,
) -> dict[str, Any]:
    """Determine whether Animation='ON' requests a rig-only deliverable (no temporal motion)."""
    animation_enabled = str(animation_flag or "").strip().lower() == "on"

    # 1. Explicit motion text arguments take precedence if non-placeholder
    for field_name, candidate in (
        ("motion_prompt", motion_prompt),
        ("custom_motion_text", custom_motion_text),
        ("mouvement_en", mouvement_en),
    ):
        if candidate and isinstance(candidate, str) and candidate.strip():
            if not _is_placeholder_motion(candidate) and not _NO_MOTION_NEGATION_RE.search(candidate):
                phrase = " ".join(candidate.strip().split())
                return {
                    "animation_enabled": animation_enabled,
                    "has_explicit_motion": True,
                    "rig_only": False,
                    "motion_phrase": phrase,
                    "detection_basis": f"explicit_{field_name}",
                }

    # 2. Authoritative structured LLM demand reading (aurora.lecture-demande.v2)
    if (
        isinstance(request_reading, dict)
        and request_reading.get("source") == "llm"
        and request_reading.get("schema", "aurora.lecture-demande.v2") == "aurora.lecture-demande.v2"
    ):
        candidates: list[str] = []
        top_mov = str(request_reading.get("mouvement") or "").strip()
        if top_mov:
            candidates.append(top_mov)
        for subj in request_reading.get("sujets") or []:
            if isinstance(subj, dict):
                sm = str(subj.get("mouvement") or "").strip()
                if sm:
                    candidates.append(sm)
        real_movs = [m for m in candidates if not _is_placeholder_motion(m)]
        if real_movs:
            return {
                "animation_enabled": animation_enabled,
                "has_explicit_motion": True,
                "rig_only": False,
                "motion_phrase": real_movs[0],
                "detection_basis": "request_reading_llm",
            }
        return {
            "animation_enabled": animation_enabled,
            "has_explicit_motion": False,
            "rig_only": animation_enabled,
            "motion_phrase": "",
            "detection_basis": "request_reading_llm_no_motion",
        }

    # 3. Lexical / motion_parser fallback when request_reading is unavailable
    raw = str(prompt or "").strip()
    cleaned = _VISUAL_STYLE_RE.sub(" ", raw)
    cleaned = _NON_MOTION_META_RE.sub(" ", cleaned)
    # Strip standalone "anime" as an art genre (keep French imperative "anime ce/le/la...")
    cleaned = re.sub(
        r"\banime\b(?!\s+(?:ce|cet|cette|ces|le|la|les|un|une)\b)",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = " ".join(cleaned.split())

    if _NO_MOTION_NEGATION_RE.search(raw) and not _KINETIC_ACTION_RE.search(cleaned):
        return {
            "animation_enabled": animation_enabled,
            "has_explicit_motion": False,
            "rig_only": animation_enabled,
            "motion_phrase": "",
            "detection_basis": "lexical_static_negation",
        }

    kinetic_match = _KINETIC_ACTION_RE.search(cleaned)
    if kinetic_match:
        return {
            "animation_enabled": animation_enabled,
            "has_explicit_motion": True,
            "rig_only": False,
            "motion_phrase": cleaned,
            "detection_basis": f"lexical_kinetic_verb:{kinetic_match.group(0).lower()}",
        }

    # Corroborate with motion_parser only for genuine open action clauses (avoiding static noun false positives)
    try:
        import motion_parser  # type: ignore

        if cleaned and motion_parser.OPEN_ACTION_CLAUSE_RX.search(cleaned):
            parsed = motion_parser.parse_custom_motion_prompt(cleaned)
            if parsed and parsed.get("primitives"):
                return {
                    "animation_enabled": animation_enabled,
                    "has_explicit_motion": True,
                    "rig_only": False,
                    "motion_phrase": cleaned,
                    "detection_basis": "motion_parser_open_clause",
                }
    except Exception:
        pass

    return {
        "animation_enabled": animation_enabled,
        "has_explicit_motion": False,
        "rig_only": animation_enabled,
        "motion_phrase": "",
        "detection_basis": "lexical_no_kinetic_motion",
    }


# ---------------------------------------------------------------------------
#  2. glTF Math, World Transforms & Geometry Extraction
# ---------------------------------------------------------------------------

def _node_local_matrix(node: dict[str, Any]) -> np.ndarray:
    if "matrix" in node:
        return np.asarray(node["matrix"], dtype=np.float64).reshape(4, 4).T
    t = np.asarray(node.get("translation", [0.0, 0.0, 0.0]), dtype=np.float64)
    x, y, z, w = node.get("rotation", [0.0, 0.0, 0.0, 1.0])
    norm = math.sqrt(x * x + y * y + z * z + w * w)
    if norm < 1e-12:
        x, y, z, w = 0.0, 0.0, 0.0, 1.0
    else:
        x, y, z, w = x / norm, y / norm, z / norm, w / norm
    r = np.array([
        [1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w)],
        [2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w)],
        [2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y)],
    ], dtype=np.float64)
    s = np.asarray(node.get("scale", [1.0, 1.0, 1.0]), dtype=np.float64)
    m = np.eye(4, dtype=np.float64)
    m[:3, :3] = r * s[None, :]
    m[:3, 3] = t
    return m


def _node_world_matrices(doc: dict[str, Any]) -> tuple[list[np.ndarray], dict[int, int]]:
    nodes = doc.get("nodes") or []
    parents: dict[int, int] = {}
    for p_idx, node in enumerate(nodes):
        for c_idx in node.get("children") or []:
            c_int = int(c_idx)
            if c_int in parents:
                raise ValueError(f"Node {c_int} has multiple parents in glTF hierarchy")
            parents[c_int] = p_idx

    cache: dict[int, np.ndarray] = {}

    def _world(idx: int, visiting: set[int]) -> np.ndarray:
        if idx in visiting:
            raise ValueError("Cyclic node hierarchy detected in glTF")
        if idx not in cache:
            nxt = visiting | {idx}
            parent_m = _world(parents[idx], nxt) if idx in parents else np.eye(4, dtype=np.float64)
            cache[idx] = parent_m @ _node_local_matrix(nodes[idx])
        return cache[idx]

    worlds = [_world(i, set()) for i in range(len(nodes))]
    return worlds, parents


def _read_accessor_decoded(doc: dict[str, Any], blob: bytes, acc_idx: int) -> np.ndarray:
    acc = doc["accessors"][acc_idx]
    arr = glb_io.accessor(doc, blob, acc_idx).astype(np.float64)
    if acc.get("normalized"):
        ct = int(acc["componentType"])
        if ct == 5120:
            arr = np.maximum(arr / 127.0, -1.0)
        elif ct == 5121:
            arr = arr / 255.0
        elif ct == 5122:
            arr = np.maximum(arr / 32767.0, -1.0)
        elif ct == 5123:
            arr = arr / 65535.0
    return arr


def _read_glb_json_loose(glb_path: Path) -> dict[str, Any]:
    raw = glb_path.read_bytes()
    if len(raw) < 20 or raw[:4] != b"glTF":
        raise ValueError(f"Invalid GLB header: {glb_path}")
    json_len, json_type = struct.unpack_from("<II", raw, 12)
    if json_type != 0x4E4F534A:
        raise ValueError(f"Missing GLB JSON chunk: {glb_path}")
    return json.loads(raw[20:20 + json_len].rstrip(b"\x00 "))


def _ensure_uncompressed_glb(input_glb: Path, work_dir: Path) -> tuple[Path, bool]:
    """Decode KHR_draco_mesh_compression or EXT_meshopt_compression cleanly."""
    doc_peek = _read_glb_json_loose(input_glb)
    exts = set(doc_peek.get("extensionsUsed") or []) | set(doc_peek.get("extensionsRequired") or [])
    needs_decode = bool(exts & {"KHR_draco_mesh_compression", "EXT_meshopt_compression"})
    if not needs_decode:
        return input_glb, False

    decoded = work_dir / f"{input_glb.stem}_decoded.glb"
    blender = None
    try:
        import rigify_autorig  # type: ignore

        blender = rigify_autorig.find_blender()
    except Exception:
        blender = None

    if blender:
        script = (
            "import bpy, sys\n"
            "argv = sys.argv[sys.argv.index('--') + 1:]\n"
            "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
            "bpy.ops.import_scene.gltf(filepath=argv[0])\n"
            "bpy.ops.export_scene.gltf(filepath=argv[1], export_format='GLB', "
            "export_skins=True, export_animations=True, "
            "export_draco_mesh_compression_enable=False)\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as fp:
            fp.write(script)
            sp = fp.name
        try:
            proc = subprocess.run(
                [blender, "--background", "--factory-startup", "--python", sp, "--", str(input_glb), str(decoded)],
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )
            if proc.returncode == 0 and decoded.is_file():
                try:
                    from pbr_cartography import transfer_pbr_from_source_glb  # type: ignore

                    transfer_pbr_from_source_glb(input_glb, decoded)
                except Exception:
                    pass
                glb_io.load(decoded)
                return decoded, True
        except Exception:
            pass
        finally:
            try:
                os.unlink(sp)
            except OSError:
                pass

    # Pure-Python trimesh fallback if DracoPy / meshopt decoder is available in site-packages
    try:
        import trimesh

        loaded = trimesh.load(str(input_glb), force="scene")
        if hasattr(loaded, "geometry") and loaded.geometry:
            loaded.export(str(decoded), file_type="glb")
            if decoded.is_file():
                d_check, _ = glb_io.load(decoded)
                rem_exts = set(d_check.get("extensionsUsed") or []) | set(d_check.get("extensionsRequired") or [])
                if not (rem_exts & {"KHR_draco_mesh_compression", "EXT_meshopt_compression"}):
                    return decoded, True
    except Exception:
        pass

    raise RuntimeError(
        f"Input GLB uses compressed geometry ({sorted(exts)}) and neither Blender nor Python decoder could decompress it."
    )


def _extract_geometry_context(doc: dict[str, Any], blob: bytes) -> dict[str, Any]:
    nodes = doc.get("nodes") or []
    meshes = doc.get("meshes") or []
    worlds, _ = _node_world_matrices(doc)

    # Identify active scene nodes (or all mesh nodes if no scenes array)
    scene_idx = int(doc.get("scene", 0) or 0)
    scenes = doc.get("scenes") or []
    reachable_nodes: set[int] = set()
    if scenes and 0 <= scene_idx < len(scenes):
        stack = [int(i) for i in (scenes[scene_idx].get("nodes") or [])]
        while stack:
            cur = stack.pop()
            if cur in reachable_nodes or not (0 <= cur < len(nodes)):
                continue
            reachable_nodes.add(cur)
            stack.extend(int(c) for c in (nodes[cur].get("children") or []))
    else:
        reachable_nodes = set(range(len(nodes)))

    mesh_nodes = [
        i for i in sorted(reachable_nodes)
        if isinstance(nodes[i].get("mesh"), int) and 0 <= int(nodes[i]["mesh"]) < len(meshes)
    ]
    if not mesh_nodes:
        mesh_nodes = [
            i for i in range(len(nodes))
            if isinstance(nodes[i].get("mesh"), int) and 0 <= int(nodes[i]["mesh"]) < len(meshes)
        ]
    if not mesh_nodes:
        raise ValueError("No mesh nodes found in glTF document")

    prim_records: list[dict[str, Any]] = []
    vert_chunks: list[np.ndarray] = []
    face_chunks: list[np.ndarray] = []
    prim_id_chunks: list[np.ndarray] = []
    v_offset = 0

    for node_idx in mesh_nodes:
        mesh_idx = int(nodes[node_idx]["mesh"])
        world_m = worlds[node_idx]
        rot_scale = world_m[:3, :3]
        trans = world_m[:3, 3]
        for prim_idx, prim in enumerate(meshes[mesh_idx].get("primitives") or []):
            attrs = prim.get("attributes") or {}
            if "POSITION" not in attrs:
                continue
            pos_local = glb_io.accessor(doc, blob, int(attrs["POSITION"])).astype(np.float64)
            if len(pos_local) == 0:
                continue
            pos_world = pos_local @ rot_scale.T + trans
            mode = int(prim.get("mode", 4))
            faces_local = np.zeros((0, 3), dtype=np.int64)
            if mode == 4:
                if "indices" in prim and prim["indices"] is not None:
                    idx_raw = glb_io.accessor(doc, blob, int(prim["indices"])).reshape(-1).astype(np.int64)
                    n_tri = len(idx_raw) // 3
                    if n_tri > 0:
                        faces_local = idx_raw[: n_tri * 3].reshape(n_tri, 3)
                else:
                    n_tri = len(pos_world) // 3
                    if n_tri > 0:
                        faces_local = np.arange(n_tri * 3, dtype=np.int64).reshape(n_tri, 3)

            pid = len(prim_records)
            prim_records.append({
                "pid": pid,
                "node_idx": node_idx,
                "mesh_idx": mesh_idx,
                "prim_idx": prim_idx,
                "world_matrix": world_m,
                "v_start": v_offset,
                "v_count": len(pos_world),
                "has_uv": "TEXCOORD_0" in attrs,
                "has_color0": "COLOR_0" in attrs,
                "has_normal": "NORMAL" in attrs,
                "material": prim.get("material"),
            })
            vert_chunks.append(pos_world)
            prim_id_chunks.append(np.full(len(pos_world), pid, dtype=np.int64))
            if len(faces_local):
                valid_mask = (faces_local >= 0).all(axis=1) & (faces_local < len(pos_world)).all(axis=1)
                if valid_mask.any():
                    face_chunks.append(faces_local[valid_mask] + v_offset)
            v_offset += len(pos_world)

    if not vert_chunks:
        raise ValueError("All mesh primitives are empty (0 vertices)")

    all_verts = np.concatenate(vert_chunks, axis=0)
    all_faces = np.concatenate(face_chunks, axis=0) if face_chunks else np.zeros((0, 3), dtype=np.int64)
    vert_prim_ids = np.concatenate(prim_id_chunks, axis=0)

    bmin = all_verts.min(axis=0)
    bmax = all_verts.max(axis=0)
    extents = np.maximum(bmax - bmin, 1e-6)
    diag = float(np.linalg.norm(extents))

    # Connected components per-primitive welded by tight spatial eps (preserves separate glTF nodes/primitives)
    n_verts = len(all_verts)
    eps = max(diag * 3e-4, 1e-6)
    quant = np.round((all_verts - bmin) / eps).astype(np.int64)
    weld_keys = np.column_stack([vert_prim_ids, quant])
    _, inv_weld = np.unique(weld_keys, axis=0, return_inverse=True)
    n_weld = int(inv_weld.max()) + 1

    if len(all_faces) > 0:
        wf = inv_weld[all_faces]
        rows = np.concatenate([wf[:, 0], wf[:, 1], wf[:, 2], wf[:, 1], wf[:, 2], wf[:, 0]])
        cols = np.concatenate([wf[:, 1], wf[:, 2], wf[:, 0], wf[:, 0], wf[:, 1], wf[:, 2]])
        adj = csr_matrix((np.ones(len(rows), dtype=np.int8), (rows, cols)), shape=(n_weld, n_weld))
        n_raw_cc, w_labels = connected_components(adj, directed=False)
        raw_labels = w_labels[inv_weld]
    else:
        raw_labels = vert_prim_ids.copy()
        n_raw_cc = int(raw_labels.max()) + 1

    # Filter out micro-crumbs (< 0.5% vertices AND < 0.5% bbox volume) and assign them to nearest major component
    total_vol = float(extents[0] * extents[1] * extents[2])
    counts = np.bincount(raw_labels, minlength=n_raw_cc)
    major_ids: list[int] = []
    for cid in range(n_raw_cc):
        if counts[cid] == 0:
            continue
        mask = raw_labels == cid
        c_pts = all_verts[mask]
        c_ext = np.maximum(c_pts.max(axis=0) - c_pts.min(axis=0), 1e-6)
        c_vol = float(c_ext[0] * c_ext[1] * c_ext[2])
        if counts[cid] >= max(8, int(0.005 * n_verts)) or c_vol >= 0.005 * total_vol or n_raw_cc == 1:
            major_ids.append(cid)
    if not major_ids:
        major_ids = [int(np.argmax(counts))]

    major_set = set(major_ids)
    remap = {cid: idx for idx, cid in enumerate(sorted(major_ids, key=lambda c: counts[c], reverse=True))}
    comp_labels = np.full(n_verts, -1, dtype=np.int64)
    for cid, new_idx in remap.items():
        comp_labels[raw_labels == cid] = new_idx

    orphan_mask = comp_labels < 0
    if orphan_mask.any():
        major_mask = ~orphan_mask
        tree = cKDTree(all_verts[major_mask])
        _, nn = tree.query(all_verts[orphan_mask], k=1)
        comp_labels[orphan_mask] = comp_labels[major_mask][nn]

    n_components = len(remap)
    return {
        "verts": all_verts,
        "faces": all_faces,
        "vert_prim_ids": vert_prim_ids,
        "comp_labels": comp_labels,
        "n_components": n_components,
        "prim_records": prim_records,
        "mesh_nodes": mesh_nodes,
        "bbox_min": bmin,
        "bbox_max": bmax,
        "extents": extents,
        "diagonal": diag,
    }


# ---------------------------------------------------------------------------
#  3. Universal Morphological Blueprint Analysis (4 Families, ZERO hardcoding)
# ---------------------------------------------------------------------------

_BOTANICAL_ONTOLOGY_RE = re.compile(
    r"\b(arbre|arbres|tree|trees|plante|plantes|plant|plants|palmier|palm|"
    r"buisson|shrub|bush|corail|coral|fleur|flower|cactus|bonsai|sapin|pine|"
    r"ch[êe]ne|oak|saule|willow|foug[èe]re|fern|v[ée]g[ée]tal|botanical|foliage|"
    r"houppier|canopy|tronc|trunk|bamboo|bambou)\b",
    re.IGNORECASE,
)

_MULTIPART_ONTOLOGY_RE = re.compile(
    r"\b(coffre|chest|bo[îi]te|box|v[ée]hicule|vehicle|voiture|car|camion|truck|"
    r"moto|motorcycle|v[ée]lo|bicycle|bike|drone|avion|airplane|plane|h[ée]licopt[èe]re|"
    r"m[ée]canisme|mechanism|engrenage|gear|meuble|armoire|cabinet|placard|"
    r"porte|door|tiroir|drawer|horloge|clock|paire|pair|chariot|cart|wagon)\b",
    re.IGNORECASE,
)

_AXIAL_ONTOLOGY_RE = re.compile(
    r"\b([ée]p[ée]e|sword|sabre|katana|dague|dagger|arc\b|bow\b|b[âa]ton|staff|wand|"
    r"baguette|lance|spear|lampe|lamp|bouteille|bottle|flacon|vase|chaise|chair|"
    r"rocher|rock|boulder|pierre|stone|marteau|hammer|hache|axe|guitar|guitare|"
    r"violon|violin|parapluie|umbrella|clé|key)\b",
    re.IGNORECASE,
)


def _count_xz_clusters(pts_xz: np.ndarray, tol: float) -> tuple[int, list[np.ndarray]]:
    """Cluster 2D XZ slice points via spatial proximity to count limbs/trunks."""
    if len(pts_xz) < 4:
        return (1 if len(pts_xz) > 0 else 0), ([pts_xz] if len(pts_xz) > 0 else [])
    # Subsample uniformly for speed on very dense meshes
    if len(pts_xz) > 1500:
        step = max(1, len(pts_xz) // 1500)
        sample = pts_xz[::step]
    else:
        sample = pts_xz
    tree = cKDTree(sample)
    pairs = tree.query_pairs(r=max(tol, 1e-4))
    n = len(sample)
    if pairs:
        p_arr = np.array(list(pairs), dtype=np.int64)
        rows = np.concatenate([p_arr[:, 0], p_arr[:, 1]])
        cols = np.concatenate([p_arr[:, 1], p_arr[:, 0]])
        adj = csr_matrix((np.ones(len(rows), dtype=np.int8), (rows, cols)), shape=(n, n))
        n_cc, labels = connected_components(adj, directed=False)
    else:
        n_cc = n
        labels = np.arange(n, dtype=np.int64)

    counts = np.bincount(labels, minlength=n_cc)
    min_sz = max(3, int(0.06 * n))
    clusters = [sample[labels == cid] for cid in range(n_cc) if counts[cid] >= min_sz]
    if not clusters:
        clusters = [sample]
    return len(clusters), clusters


def _measure_geometric_metrics(ctx: dict[str, Any]) -> dict[str, Any]:
    verts = ctx["verts"]
    bmin = ctx["bbox_min"]
    bmax = ctx["bbox_max"]
    extents = ctx["extents"]
    diag = ctx["diagonal"]

    # Subsample up to 16k points for fast invariant geometric measurements
    sample = verts[:: max(1, len(verts) // 16000)]
    center = sample.mean(axis=0)
    cov = np.cov((sample - center).T)
    evals, evecs = np.linalg.eigh(cov)
    order = np.argsort(evals)[::-1]
    evals = np.maximum(evals[order], 1e-12)
    evecs = evecs[:, order]

    w, h, d = float(extents[0]), float(extents[1]), float(extents[2])
    y0 = float(bmin[1])

    # Vertical slab profile along Y
    slab_radii: list[float] = []
    for k in range(20):
        lo = y0 + (k / 20.0) * h
        hi = y0 + ((k + 1) / 20.0) * h
        mask = (sample[:, 1] >= lo) & (sample[:, 1] <= hi)
        if mask.sum() < 4:
            slab_radii.append(0.0)
            continue
        pts_xz = sample[mask][:, [0, 2]]
        c_xz = np.median(pts_xz, axis=0)
        rad = float(np.percentile(np.linalg.norm(pts_xz - c_xz, axis=1), 90))
        slab_radii.append(rad)

    r_bas = float(np.median([r for r in slab_radii[1:7] if r > 0] or [1e-4]))
    r_haut = float(np.percentile([r for r in slab_radii[11:19] if r > 0] or [r_bas], 90))
    canopy_expansion = r_haut / max(r_bas, 1e-4 * diag)

    # Lower band cluster count (distinguishes 1 trunk vs 2 legs vs 2 legs + central tail vs 4 legs)
    lower_mask = (sample[:, 1] >= y0 + 0.10 * h) & (sample[:, 1] <= y0 + 0.30 * h)
    lower_pts_xz = sample[lower_mask][:, [0, 2]]
    cluster_tol = max(0.045 * max(w, d), 0.03 * diag)
    lower_clusters, lower_cluster_pts = _count_xz_clusters(lower_pts_xz, tol=cluster_tol)
    cx_med = float(np.median(sample[:, 0]))
    cz_med = float(np.median(sample[:, 2]))
    tailed_biped_lower = False
    if lower_clusters == 3 and len(lower_cluster_pts) == 3:
        c_means = [cl.mean(axis=0) for cl in lower_cluster_pts]
        x_offsets = [abs(float(m[0]) - cx_med) for m in c_means]
        central_idx = int(np.argmin(x_offsets))
        lat_indices = [idx for idx in range(3) if idx != central_idx]
        if (
            x_offsets[central_idx] <= 0.16 * max(w, 1e-6)
            and (float(c_means[lat_indices[0]][0]) - cx_med) * (float(c_means[lat_indices[1]][0]) - cx_med) < 0.0
        ):
            tailed_biped_lower = True

    # Ground-contact foot/ankle band [0.02*h, 0.15*h]: catches wide-stanced / thick-thighed bipeds
    # whose thighs/tail merge higher up at 0.20*h while still having 2 bilateral feet (+ optional tail tip)
    foot_mask = (sample[:, 1] >= y0 + 0.02 * h) & (sample[:, 1] <= y0 + 0.15 * h)
    foot_pts_xz = sample[foot_mask][:, [0, 2]]
    foot_tol = max(0.038 * max(w, d), 0.025 * diag)
    foot_clusters, foot_cluster_pts = _count_xz_clusters(foot_pts_xz, tol=foot_tol)
    if not tailed_biped_lower and foot_clusters in {2, 3} and w >= 0.85 * d:
        f_means = [cl.mean(axis=0) for cl in foot_cluster_pts]
        has_left = any(float(m[0]) - cx_med < -0.06 * w for m in f_means)
        has_right = any(float(m[0]) - cx_med > 0.06 * w for m in f_means)
        if has_left and has_right:
            if foot_clusters == 2:
                tailed_biped_lower = True
            else:
                # 3 clusters at ground: 2 bilateral feet + 1 posterior tail tip (more -Z than feet)
                z_vals = sorted(float(m[1]) for m in f_means)
                if z_vals[0] < cz_med - 0.08 * d:
                    tailed_biped_lower = True

    # Mid-upper band lateral structure
    mid_mask = (sample[:, 1] >= y0 + 0.52 * h) & (sample[:, 1] <= y0 + 0.78 * h)
    mid_pts_xz = sample[mid_mask][:, [0, 2]]
    mid_clusters, _ = _count_xz_clusters(mid_pts_xz, tol=cluster_tol)

    # Bilateral X-symmetry around median X
    cx = float(np.median(sample[:, 0]))
    sym_pts = sample[: min(2500, len(sample))]
    mirrored = sym_pts.copy()
    mirrored[:, 0] = 2.0 * cx - mirrored[:, 0]
    tree = cKDTree(sample)
    dists, _ = tree.query(mirrored, k=1)
    sym_x = float((dists <= 0.08 * diag).mean())

    # Upper-half longitudinal asymmetry (separates 4-legged animals with head/neck from symmetric tables/stools)
    top_mask = sample[:, 1] >= y0 + 0.68 * h
    top_pts = sample[top_mask]
    fwd_idx = 2 if d >= w else 0
    if len(top_pts) > 10:
        top_span = float(top_pts[:, fwd_idx].max() - top_pts[:, fwd_idx].min())
        body_span = float(extents[fwd_idx])
        top_offset = abs(float(top_pts[:, fwd_idx].mean() - center[fwd_idx])) / max(body_span, 1e-6)
        top_concentrated = (top_span / max(body_span, 1e-6)) < 0.65 or top_offset > 0.14
    else:
        top_concentrated = False

    return {
        "evals": evals,
        "evecs": evecs,
        "center": center,
        "slab_radii": slab_radii,
        "r_bas": round(r_bas, 5),
        "r_haut": round(r_haut, 5),
        "canopy_expansion": round(canopy_expansion, 4),
        "lower_clusters": int(lower_clusters),
        "tailed_biped_lower": bool(tailed_biped_lower),
        "mid_clusters": int(mid_clusters),
        "symmetry_x": round(sym_x, 4),
        "horiz_over_vert": round(max(w, d) / max(h, 1e-6), 4),
        "elongation": round(math.sqrt(evals[0]) / max(math.sqrt(evals[1]), 1e-6), 4),
        "top_concentrated": bool(top_concentrated),
    }


_HAIR_ONTOLOGY_RE = re.compile(
    r"\b(?:cheveux|chevelure|hair|ponytail|queue\s+de\s+cheval|m[èe]che|tresse|braid|crini[èe]re|mane)\b",
    re.IGNORECASE,
)
_EAR_ONTOLOGY_RE = re.compile(
    r"\b(?:oreilles?|ears?|bunny|lapin|renard|fox|chien|dog|hound|elfe|elf|loup|wolf)\b",
    re.IGNORECASE,
)
_SCARF_ONTOLOGY_RE = re.compile(
    r"\b(?:[ée]charpe|foulard|scarf|shawl|cravate|tie|ruban|ribbon)\b",
    re.IGNORECASE,
)
_CLOTH_HEM_ONTOLOGY_RE = re.compile(
    r"\b(?:t-?shirt|tee-?shirt|chemise|shirt|robe|dress|jupe|skirt|manteau|coat|drap|sheet|"
    r"tunique|tunic|poncho|tablier|apron|kilt|kimono|veste|jacket|hoodie|pull|sweater|v[êe]tement|garment)\b",
    re.IGNORECASE,
)


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    """C1/C2 cubic Hermite smoothstep from 0 at edge0 to 1 at edge1 (supports decreasing edges)."""
    span = float(edge1 - edge0)
    if abs(span) < 1e-12:
        return (x >= edge1).astype(np.float64) if span >= 0 else (x <= edge1).astype(np.float64)
    t = np.clip((x - edge0) / span, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _weld_mesh_topology(verts: np.ndarray, faces: np.ndarray, diag: float) -> dict[str, Any]:
    """Weld UV-split coincident vertices and build a welded-edge row-normalized adjacency graph."""
    n_verts = len(verts)
    if n_verts == 0:
        return {
            "u_pos": verts.copy(),
            "inv": np.zeros(0, dtype=np.int64),
            "row_adj": None,
            "l_edge_med": max(diag * 0.05, 1e-4),
        }

    # Exact float32 duplicate merge first (fast on 300k+ TRELLIS/xatlas vertices), then <= eps_seam spatial weld
    v32 = np.ascontiguousarray(verts, dtype=np.float32)
    u0, inv0 = np.unique(v32, axis=0, return_inverse=True)
    u0_64 = u0.astype(np.float64)
    eps_seam = max(float(diag) * 1.2e-4, 6e-5)

    n_u0 = len(u0_64)
    if n_u0 > 1 and eps_seam > 0.0:
        tree_w = cKDTree(u0_64)
        pairs = tree_w.query_pairs(r=eps_seam)
        if pairs:
            p_arr = np.array(list(pairs), dtype=np.int64)
            rows = np.concatenate([p_arr[:, 0], p_arr[:, 1]])
            cols = np.concatenate([p_arr[:, 1], p_arr[:, 0]])
            adj_p = csr_matrix((np.ones(len(rows), dtype=np.int8), (rows, cols)), shape=(n_u0, n_u0))
            n_w, w_lbl = connected_components(adj_p, directed=False)
            inv = w_lbl[inv0].astype(np.int64)
            u_pos = np.zeros((n_w, 3), dtype=np.float64)
            counts = np.bincount(inv, minlength=n_w).astype(np.float64)
            np.add.at(u_pos, inv, verts)
            u_pos /= np.maximum(counts[:, None], 1.0)
        else:
            inv = inv0.astype(np.int64)
            u_pos = u0_64
    else:
        inv = inv0.astype(np.int64)
        u_pos = u0_64

    n_weld = len(u_pos)
    row_adj: csr_matrix | None = None
    l_edge_med = max(diag * 0.05, 1e-4)
    if len(faces) > 0 and n_weld > 1:
        wf = inv[faces]
        e_a = np.concatenate([wf[:, 0], wf[:, 1], wf[:, 2]])
        e_b = np.concatenate([wf[:, 1], wf[:, 2], wf[:, 0]])
        valid = e_a != e_b
        e_a, e_b = e_a[valid], e_b[valid]
        if len(e_a) > 0:
            rows = np.concatenate([e_a, e_b])
            cols = np.concatenate([e_b, e_a])
            adj = csr_matrix((np.ones(len(rows), dtype=np.float64), (rows, cols)), shape=(n_weld, n_weld))
            adj.sum_duplicates()
            adj.data[:] = 1.0
            deg = np.asarray(adj.sum(axis=1)).ravel()
            inv_deg = np.where(deg > 0.0, 1.0 / np.maximum(deg, 1.0), 0.0)
            from scipy.sparse import diags

            row_adj = diags(inv_deg) @ adj
            step_e = max(1, len(e_a) // 8000)
            edge_lens = np.linalg.norm(u_pos[e_a[::step_e]] - u_pos[e_b[::step_e]], axis=1)
            pos_lens = edge_lens[edge_lens > 1e-8]
            if len(pos_lens) > 0:
                l_edge_med = float(np.median(pos_lens))

    return {
        "u_pos": u_pos,
        "inv": inv,
        "row_adj": row_adj,
        "l_edge_med": l_edge_med,
    }


def _build_biped_joints(ctx: dict[str, Any], prompt: str = "") -> list[dict[str, Any]]:
    verts = ctx["verts"]
    bmin, bmax, extents = ctx["bbox_min"], ctx["bbox_max"], ctx["extents"]
    w, h, d = float(extents[0]), float(extents[1]), float(extents[2])
    y0, y1 = float(bmin[1]), float(bmax[1])
    low_prompt = str(prompt or "").lower()

    # Central sagittal torso axis from central band (excludes far lateral arms)
    torso_band = verts[(verts[:, 1] >= y0 + 0.42 * h) & (verts[:, 1] <= y0 + 0.78 * h)]
    if len(torso_band) < 12:
        torso_band = verts
    x_med = float(np.median(torso_band[:, 0]))
    core_mask = np.abs(torso_band[:, 0] - x_med) <= 0.25 * w
    core_pts = torso_band[core_mask] if core_mask.sum() >= 8 else torso_band
    cx = float(np.median(core_pts[:, 0]))
    cz = float(np.median(core_pts[:, 2]))

    # Detect true skull top (y_body_top) below tall bilateral ear lobes (if any), so body proportions
    # (shoulders, neck, head, face) stay anchored on the actual skull even when ears take 25-40% of total height!
    y_body_top = y1
    ear_sep_tol = max(0.03 * w, 0.02 * ctx["diagonal"])
    saw_ear_split = False
    for k_top in range(23, 10, -1):
        yk0 = y0 + (k_top / 24.0) * h
        yk1 = y0 + ((k_top + 1) / 24.0) * h
        sl_t = verts[(verts[:, 1] >= yk0) & (verts[:, 1] <= yk1)]
        if len(sl_t) < 6:
            continue
        n_cl_t, _ = _count_xz_clusters(sl_t[:, [0, 2]], tol=ear_sep_tol)
        center_occ = int((np.abs(sl_t[:, 0] - cx) <= 0.035 * w).sum())
        if n_cl_t >= 2 and center_occ <= max(2, int(0.06 * len(sl_t))):
            saw_ear_split = True
            continue
        if saw_ear_split and n_cl_t == 1 and center_occ >= max(3, int(0.08 * len(sl_t))):
            y_body_top = yk1
            break
    if not saw_ear_split:
        y_body_top = y1
    h_body = max(float(y_body_top - y0), 0.45 * h)

    # Detect pelvis split height where two legs merge into one torso
    y_pelvis = y0 + 0.46 * h_body
    tol = max(0.04 * w, 0.025 * ctx["diagonal"])
    for k in range(3, 14):
        yk0 = y0 + (k / 20.0) * h_body
        yk1 = y0 + ((k + 1) / 20.0) * h_body
        sl = verts[(verts[:, 1] >= yk0) & (verts[:, 1] <= yk1)]
        if len(sl) < 6:
            continue
        n_cl, _ = _count_xz_clusters(sl[:, [0, 2]], tol=tol)
        if n_cl == 1:
            y_pelvis = 0.5 * (yk0 + yk1)
            break
    y_pelvis = float(np.clip(y_pelvis, y0 + 0.30 * h_body, y0 + 0.58 * h_body))

    # Shoulder and neck heights relative to true skull-to-floor h_body (unaffected by tall ears)
    y_shoulder = y0 + 0.74 * h_body
    y_neck = y0 + 0.84 * h_body
    max_lat_span = -1.0
    for k in range(11, 17):
        yk0 = y0 + (k / 20.0) * h_body
        yk1 = y0 + ((k + 1) / 20.0) * h_body
        sl = verts[(verts[:, 1] >= yk0) & (verts[:, 1] <= yk1)]
        if len(sl) < 4:
            continue
        span_x = float(np.percentile(sl[:, 0], 96) - np.percentile(sl[:, 0], 4))
        if span_x > max_lat_span:
            max_lat_span = span_x
            y_shoulder = 0.5 * (yk0 + yk1)
    y_shoulder = float(np.clip(y_shoulder, y_pelvis + 0.16 * h_body, y_body_top - 0.14 * h_body))

    min_neck_rad = 1e18
    for k in range(13, 19):
        yk0 = y0 + (k / 20.0) * h_body
        yk1 = y0 + ((k + 1) / 20.0) * h_body
        yk_mid = 0.5 * (yk0 + yk1)
        if yk_mid <= y_shoulder + 0.02 * h_body or yk_mid > min(y_body_top - 0.08 * h_body, y_shoulder + 0.20 * h_body):
            continue
        sl = verts[(verts[:, 1] >= yk0) & (verts[:, 1] <= yk1)]
        if len(sl) < 4:
            continue
        n_cl_n, _ = _count_xz_clusters(sl[:, [0, 2]], tol=max(0.03 * w, 0.02 * ctx["diagonal"]))
        if n_cl_n > 1:
            continue
        rad = float(np.percentile(np.linalg.norm(sl[:, [0, 2]] - np.array([cx, cz]), axis=1), 85))
        if rad < min_neck_rad:
            min_neck_rad = rad
            y_neck = yk_mid
    y_neck = float(np.clip(y_neck, y_shoulder + 0.04 * h_body, min(y_body_top - 0.06 * h_body, y_shoulder + 0.18 * h_body)))

    # Torso core half-width in X (isolate central cluster so hanging A-pose forearms don't inflate torso width)
    waist = verts[(verts[:, 1] >= y_pelvis) & (verts[:, 1] <= y_pelvis + 0.22 * h_body)]
    if len(waist) >= 8:
        _, w_clusters = _count_xz_clusters(waist[:, [0, 2]], tol=max(0.04 * w, 0.025 * ctx["diagonal"]))
        central_cl = min(w_clusters, key=lambda pts: float(np.linalg.norm(pts.mean(axis=0) - np.array([cx, cz]))))
        torso_half_x = float(np.percentile(np.abs(central_cl[:, 0] - cx), 88))
        torso_half_x = float(np.clip(torso_half_x, 0.08 * w, 0.28 * w))
    else:
        torso_half_x = 0.16 * w

    y_s1 = y_pelvis + 0.25 * (y_shoulder - y_pelvis)
    y_s2 = y_pelvis + 0.55 * (y_shoulder - y_pelvis)
    y_s3 = y_pelvis + 0.82 * (y_shoulder - y_pelvis)

    head_base_y = min(y_body_top - 0.03 * h_body, y_neck + 0.04 * h_body)
    joints: list[dict[str, Any]] = [
        {"name": "Root_Pelvis", "parent": None, "head": [cx, y_pelvis, cz], "tail": [cx, y_s1, cz], "role": "root", "component_id": None, "rigid": False},
        {"name": "Spine_01", "parent": "Root_Pelvis", "head": [cx, y_s1, cz], "tail": [cx, y_s2, cz], "role": "spine", "component_id": None, "rigid": False},
        {"name": "Spine_02", "parent": "Spine_01", "head": [cx, y_s2, cz], "tail": [cx, y_s3, cz], "role": "spine", "component_id": None, "rigid": False},
        {"name": "Spine_03", "parent": "Spine_02", "head": [cx, y_s3, cz], "tail": [cx, y_shoulder, cz], "role": "spine", "component_id": None, "rigid": False},
        {"name": "Neck", "parent": "Spine_03", "head": [cx, y_neck, cz], "tail": [cx, min(y_body_top, y_neck + 0.05 * h_body), cz], "role": "neck", "component_id": None, "rigid": False},
        {"name": "Head", "parent": "Neck", "head": [cx, head_base_y, cz], "tail": [cx, y_body_top, cz], "role": "head", "component_id": None, "rigid": False},
    ]

    # Measure true leg-column outer X span near the floor (excludes hanging A-pose forearms/hands)
    floor_band = verts[verts[:, 1] <= y0 + 0.12 * h]
    if len(floor_band) >= 6:
        leg_outer_x = float(np.percentile(np.abs(floor_band[:, 0] - cx), 94)) * 1.15
        leg_outer_x = float(np.clip(leg_outer_x, torso_half_x * 1.08, 0.36 * w))
    else:
        leg_outer_x = max(torso_half_x * 1.15, 0.24 * w)

    # Coronal torso back-plane quantile (separates anterior/coronal arms from posterior capes & dorsal wings)
    z_coronal_cut = float(np.percentile(core_pts[:, 2], 30)) if len(core_pts) >= 8 else (cz - 0.12 * d)

    # Arms (Left = +X, Right = -X in glTF Y-up facing +Z; extend down to y0 + 0.14*h for long A-pose cartoon arms,
    # filtered to coronal/anterior vertices Z >= z_coronal_cut so back capes/wings are never mistaken for hands)
    arm_band_all = verts[(verts[:, 1] >= y0 + 0.14 * h) & (verts[:, 1] <= y_neck)]
    arm_coronal = arm_band_all[arm_band_all[:, 2] >= z_coronal_cut]
    arm_band = arm_coronal if len(arm_coronal) >= 24 else arm_band_all
    arm_inner_x = torso_half_x * 1.08
    for side_prefix, sgn in (("L", 1.0), ("R", -1.0)):
        sh_anchor = np.array([cx + sgn * torso_half_x, y_shoulder - 0.02 * h, cz], dtype=np.float64)
        side_pts = arm_band[
            ((arm_band[:, 0] - cx) * sgn > arm_inner_x)
            & ((arm_band[:, 1] >= y_pelvis - 0.16 * h) | ((arm_band[:, 0] - cx) * sgn > leg_outer_x * 1.02))
        ]
        if len(side_pts) >= 6:
            d_sh = np.linalg.norm(side_pts - sh_anchor, axis=1)
            hand_tip = np.percentile(side_pts[d_sh >= np.percentile(d_sh, 92)], 50, axis=0) if len(side_pts) >= 20 else side_pts[int(np.argmax(d_sh))]
            axis_v = hand_tip - sh_anchor
            alen = float(np.linalg.norm(axis_v))
            if alen > 0.08 * h:
                u = ((side_pts - sh_anchor) @ axis_v) / (alen * alen)
                elbow_pts = side_pts[(u >= 0.34) & (u <= 0.58)]
                wrist_pts = side_pts[(u >= 0.66) & (u <= 0.84)]
                elbow = np.median(elbow_pts, axis=0) if len(elbow_pts) >= 3 else sh_anchor + 0.46 * axis_v
                wrist = np.median(wrist_pts, axis=0) if len(wrist_pts) >= 3 else sh_anchor + 0.76 * axis_v
            else:
                elbow = sh_anchor + np.array([sgn * 0.14 * w, -0.16 * h, 0.0])
                wrist = sh_anchor + np.array([sgn * 0.22 * w, -0.32 * h, 0.0])
                hand_tip = wrist + np.array([sgn * 0.05 * w, -0.06 * h, 0.0])
        else:
            elbow = sh_anchor + np.array([sgn * 0.14 * w, -0.16 * h, 0.0])
            wrist = sh_anchor + np.array([sgn * 0.22 * w, -0.32 * h, 0.0])
            hand_tip = wrist + np.array([sgn * 0.05 * w, -0.06 * h, 0.0])

        joints.extend([
            {"name": f"{side_prefix}_UpperArm", "parent": "Spine_03", "head": sh_anchor.tolist(), "tail": elbow.tolist(), "role": "arm", "component_id": None, "rigid": False},
            {"name": f"{side_prefix}_ForeArm", "parent": f"{side_prefix}_UpperArm", "head": elbow.tolist(), "tail": wrist.tolist(), "role": "arm", "component_id": None, "rigid": False},
            {"name": f"{side_prefix}_Hand", "parent": f"{side_prefix}_ForeArm", "head": wrist.tolist(), "tail": hand_tip.tolist(), "role": "hand", "component_id": None, "rigid": False},
        ])

    # Legs (confined to leg_outer_x column above ankles so wide A-pose hands never pull knees outward)
    leg_band = verts[verts[:, 1] <= y_pelvis + 0.02 * h]
    for side_prefix, sgn in (("L", 1.0), ("R", -1.0)):
        side_leg = leg_band[
            ((leg_band[:, 0] - cx) * sgn > 0.015 * w)
            & ((np.abs(leg_band[:, 0] - cx) <= leg_outer_x) | (leg_band[:, 1] <= y0 + 0.12 * h))
        ]
        if len(side_leg) >= 8:
            top_l = side_leg[side_leg[:, 1] >= y_pelvis - 0.12 * h]
            hip_x = float(np.median(top_l[:, 0])) if len(top_l) >= 3 else cx + sgn * 0.12 * w
            hip_z = float(np.median(top_l[:, 2])) if len(top_l) >= 3 else cz
            hip = np.array([hip_x, y_pelvis - 0.03 * h, hip_z], dtype=np.float64)

            y_k_mid = 0.5 * (y0 + y_pelvis)
            mid_l = side_leg[(side_leg[:, 1] >= y_k_mid - 0.08 * h) & (side_leg[:, 1] <= y_k_mid + 0.08 * h)]
            knee = np.median(mid_l, axis=0) if len(mid_l) >= 3 else np.array([hip_x, y_k_mid, hip_z])

            low_l = side_leg[side_leg[:, 1] <= y0 + 0.10 * h]
            if len(low_l) >= 3:
                ankle = np.array([float(np.median(low_l[:, 0])), y0 + 0.06 * h, float(np.percentile(low_l[:, 2], 35))])
                foot_tip = np.array([float(np.median(low_l[:, 0])), y0 + 0.015 * h, float(np.percentile(low_l[:, 2], 92))])
            else:
                ankle = np.array([hip_x, y0 + 0.06 * h, hip_z])
                foot_tip = np.array([hip_x, y0 + 0.015 * h, hip_z + 0.08 * h])
        else:
            hip = np.array([cx + sgn * 0.12 * w, y_pelvis - 0.03 * h, cz])
            knee = np.array([cx + sgn * 0.12 * w, 0.5 * (y0 + y_pelvis), cz])
            ankle = np.array([cx + sgn * 0.12 * w, y0 + 0.06 * h, cz])
            foot_tip = np.array([cx + sgn * 0.12 * w, y0 + 0.015 * h, cz + 0.08 * h])

        joints.extend([
            {"name": f"{side_prefix}_Thigh", "parent": "Root_Pelvis", "head": hip.tolist(), "tail": knee.tolist(), "role": "leg", "component_id": None, "rigid": False},
            {"name": f"{side_prefix}_Shin", "parent": f"{side_prefix}_Thigh", "head": knee.tolist(), "tail": ankle.tolist(), "role": "leg", "component_id": None, "rigid": False},
            {"name": f"{side_prefix}_Foot", "parent": f"{side_prefix}_Shin", "head": ankle.tolist(), "tail": foot_tip.tolist(), "role": "foot", "component_id": None, "rigid": False},
        ])

    # Optional posterior tail detection (purely geometric sagittal protrusion)
    pelvis_band = verts[(verts[:, 1] >= y0 + 0.12 * h) & (verts[:, 1] <= y_pelvis + 0.12 * h)]
    if len(pelvis_band) >= 12:
        # Check posterior (-Z) vs anterior (+Z) depth around central X
        central_pelvis = pelvis_band[np.abs(pelvis_band[:, 0] - cx) <= torso_half_x * 1.1]
        if len(central_pelvis) >= 10:
            z_front = float(np.percentile(central_pelvis[:, 2], 90)) - cz
            z_back = cz - float(np.percentile(central_pelvis[:, 2], 10))
            tail_pts = central_pelvis[central_pelvis[:, 2] < cz - max(0.24 * h, 1.45 * max(z_front, 1e-4))]
            if z_back > 1.45 * max(z_front, 0.08 * h) and len(tail_pts) >= max(8, int(0.025 * len(verts))):
                tail_base = np.array([cx, y_pelvis - 0.02 * h, cz - 0.10 * d])
                tail_tip = tail_pts[int(np.argmin(tail_pts[:, 2]))]
                tail_mid = 0.5 * (tail_base + tail_tip)
                joints.extend([
                    {"name": "Tail_01", "parent": "Root_Pelvis", "head": tail_base.tolist(), "tail": tail_mid.tolist(), "role": "tail", "component_id": None, "rigid": False},
                    {"name": "Tail_02", "parent": "Tail_01", "head": tail_mid.tolist(), "tail": tail_tip.tolist(), "role": "tail", "component_id": None, "rigid": False},
                ])

    # Optional bilateral dorsal wing detection (upper-back posterior lateral appendages; ignore narrow cape edges)
    z_dorsal_cut = z_coronal_cut - 0.015 * d
    wing_l = verts[(verts[:, 1] >= y_s1) & (verts[:, 1] <= y_neck + 0.04 * h) & (verts[:, 2] < z_dorsal_cut) & ((verts[:, 0] - cx) > torso_half_x * 1.35)]
    wing_r = verts[(verts[:, 1] >= y_s1) & (verts[:, 1] <= y_neck + 0.04 * h) & (verts[:, 2] < z_dorsal_cut) & ((verts[:, 0] - cx) < -torso_half_x * 1.35)]
    dorsal_center = verts[(verts[:, 1] >= y_s1) & (verts[:, 1] <= y_s3) & (verts[:, 2] < z_dorsal_cut - 0.02 * d) & (np.abs(verts[:, 0] - cx) <= torso_half_x * 0.75)]
    min_wing_verts = max(12, int(0.005 * len(verts)))
    wings_reach_far = (
        len(wing_l) >= min_wing_verts
        and len(wing_r) >= min_wing_verts
        and (
            len(dorsal_center) < min_wing_verts
            or max(float((wing_l[:, 0] - cx).max()), float((cx - wing_r[:, 0]).max())) > torso_half_x * 2.10
        )
    )
    if wings_reach_far:
        for side_prefix, sgn, w_pts in (("L", 1.0, wing_l), ("R", -1.0, wing_r)):
            w_root = np.array([cx + sgn * 0.75 * torso_half_x, y_s3, z_coronal_cut - 0.03 * d], dtype=np.float64)
            d_w = np.linalg.norm(w_pts - w_root, axis=1)
            if float(d_w.max()) > 0.14 * h:
                w_tip = w_pts[int(np.argmax(d_w))]
                w_mid = 0.5 * (w_root + w_tip)
                joints.extend([
                    {"name": f"{side_prefix}_Wing_01", "parent": "Spine_03", "head": w_root.tolist(), "tail": w_mid.tolist(), "role": "wing", "component_id": None, "rigid": False},
                    {"name": f"{side_prefix}_Wing_02", "parent": f"{side_prefix}_Wing_01", "head": w_mid.tolist(), "tail": w_tip.tolist(), "role": "wing", "component_id": None, "rigid": False},
                ])

    # Optional posterior cape/cloak sheet detection: NEVER invent on round chubby torso/buttocks!
    # Require explicit cape/cloak/manteau/poncho prompt OR an actual thin detached sheet behind body.
    has_tail = any(j["name"].startswith("Tail_") for j in joints)
    has_cape_prompt = bool(re.search(r"\b(cape|cloak|mantel|manteau|poncho)\b", low_prompt))
    cape_pts = verts[
        (verts[:, 1] >= y0 + 0.08 * h_body)
        & (verts[:, 1] <= y_s2)
        & (verts[:, 2] < z_coronal_cut - 0.02 * d)
    ]
    has_cape = False
    if not has_tail and len(cape_pts) >= max(24, int(0.015 * len(verts))):
        cape_span_x = float(np.percentile(cape_pts[:, 0], 92) - np.percentile(cape_pts[:, 0], 8))
        if cape_span_x > torso_half_x * 1.65:
            cape_is_valid = has_cape_prompt
            if not cape_is_valid:
                z_thick = float(np.percentile(cape_pts[:, 2], 95) - np.percentile(cape_pts[:, 2], 5))
                is_thin_sheet = (
                    (z_thick / max(cape_span_x, 1e-6)) < 0.31
                    and (z_thick / max(d, 1e-6)) < 0.27
                )
                # Mid-torso posterior sheet flatness (rejects chubby curved buttocks/torsos)
                mid_c = verts[
                    (verts[:, 1] >= y_pelvis + 0.05 * h_body)
                    & (verts[:, 1] <= y_s3)
                    & (verts[:, 2] < z_coronal_cut - 0.02 * d)
                ]
                is_mid_thin = False
                if len(mid_c) >= max(16, int(0.008 * len(verts))):
                    mid_tx = float(np.percentile(mid_c[:, 0], 92) - np.percentile(mid_c[:, 0], 8))
                    mid_zt = float(np.percentile(mid_c[:, 2], 95) - np.percentile(mid_c[:, 2], 5))
                    is_mid_thin = (
                        (mid_zt / max(mid_tx, 1e-6)) < 0.26
                        and (mid_zt / max(d, 1e-6)) < 0.24
                    )
                # Check detached Z-gap in lower pelvis/legs band or real Z offset behind coronal torso plane
                pelv_sl = verts[(verts[:, 1] >= y_pelvis - 0.10 * h_body) & (verts[:, 1] <= y_pelvis + 0.06 * h_body)]
                n_pelv_cl, pelv_cls = _count_xz_clusters(pelv_sl[:, [0, 2]], tol=max(0.035 * w, 0.02 * ctx["diagonal"])) if len(pelv_sl) >= 8 else (1, [])
                has_rear_detached_cl = n_pelv_cl >= 3 and any(float(cl[:, 1].mean()) < cz - 0.14 * d for cl in pelv_cls)
                has_rear_offset = len(mid_c) >= 16 and float(np.percentile(mid_c[:, 2], 50)) < (z_coronal_cut - 0.12 * d)
                cape_is_valid = is_thin_sheet and is_mid_thin and (has_rear_detached_cl or has_rear_offset)
            if cape_is_valid:
                y_c_mid = float(np.median(cape_pts[:, 1]))
                y_c_low = float(np.percentile(cape_pts[:, 1], 6))
                z_c_top = float(np.median(cape_pts[cape_pts[:, 1] >= y_c_mid, 2])) if (cape_pts[:, 1] >= y_c_mid).any() else (z_coronal_cut - 0.06 * d)
                z_c_low = float(np.median(cape_pts[cape_pts[:, 1] <= y_c_mid, 2])) if (cape_pts[:, 1] <= y_c_mid).any() else z_c_top
                joints.extend([
                    {"name": "Cape_01", "parent": "Spine_03", "head": [cx, y_s3, z_c_top], "tail": [cx, y_c_mid, 0.5 * (z_c_top + z_c_low)], "role": "cape", "component_id": None, "rigid": False},
                    {"name": "Cape_02", "parent": "Cape_01", "head": [cx, y_c_mid, 0.5 * (z_c_top + z_c_low)], "tail": [cx, y_c_low, z_c_low], "role": "cape", "component_id": None, "rigid": False},
                ])
                has_cape = True

    # 1. Long hair / ponytail / back lock detection (`Hair_01` -> `Hair_02`, parent Head or Neck)
    hair_band = verts[
        (verts[:, 1] >= y_shoulder - 0.05 * h)
        & (verts[:, 1] <= y_neck + 0.08 * h)
        & (verts[:, 2] < cz - 0.08 * d)
    ]
    has_hair_prompt = bool(_HAIR_ONTOLOGY_RE.search(low_prompt))
    neck_slice = verts[(verts[:, 1] >= y_neck - 0.04 * h) & (verts[:, 1] <= y_neck + 0.08 * h)]
    z_back_neck = (cz - float(np.percentile(neck_slice[:, 2], 5))) if len(neck_slice) >= 6 else 0.0
    z_front_neck = max((float(np.percentile(neck_slice[:, 2], 95)) - cz), 0.05 * h) if len(neck_slice) >= 6 else 0.08 * h
    n_cl_neck, _ = _count_xz_clusters(neck_slice[:, [0, 2]], tol=max(0.03 * w, 0.02 * ctx["diagonal"])) if len(neck_slice) >= 6 else (1, [])
    torso_mid_back = verts[(verts[:, 1] >= y_pelvis + 0.06 * h) & (verts[:, 1] <= y_s2) & (np.abs(verts[:, 0] - cx) <= torso_half_x)]
    z_mid_torso_back = float(np.percentile(torso_mid_back[:, 2], 8)) if len(torso_mid_back) >= 8 else z_coronal_cut
    hair_behind_torso = hair_band[hair_band[:, 2] < min(z_mid_torso_back - 0.015 * d, cz - 0.14 * d)] if len(hair_band) else hair_band
    hair_geom_ok = (
        len(hair_band) >= max(10, int(0.008 * len(verts)))
        and (
            (z_back_neck > 1.32 * z_front_neck and float(np.ptp(hair_band[:, 1])) >= 0.05 * h)
            or n_cl_neck >= 2
            or len(hair_behind_torso) >= max(10, int(0.008 * len(verts)))
        )
    )
    if (hair_geom_ok or (has_hair_prompt and len(hair_band) >= 6)) and (not has_cape or has_hair_prompt or len(hair_behind_torso) >= 10):
        h_pts = hair_behind_torso if (len(hair_behind_torso) >= 8 and not has_hair_prompt) else hair_band
        if len(h_pts) >= 6:
            h_top = h_pts[h_pts[:, 1] >= np.percentile(h_pts[:, 1], 75)]
            h_bot = h_pts[h_pts[:, 1] <= np.percentile(h_pts[:, 1], 25)]
            h_root = np.array([
                float(np.median(h_top[:, 0])),
                float(np.clip(np.median(h_top[:, 1]), y_shoulder + 0.01 * h, y_neck + 0.08 * h)),
                float(np.median(h_top[:, 2])),
            ], dtype=np.float64)
            h_tip = np.array([
                float(np.median(h_bot[:, 0])),
                float(np.clip(np.median(h_bot[:, 1]), y_shoulder - 0.05 * h, h_root[1] - 0.02 * h)),
                float(np.percentile(h_pts[:, 2], 10)),
            ], dtype=np.float64)
            if float(np.linalg.norm(h_tip - h_root)) > 0.03 * h:
                h_mid = 0.5 * (h_root + h_tip)
                hair_parent = "Head" if h_root[1] >= y_neck + 0.02 * h else "Neck"
                joints.extend([
                    {"name": "Hair_01", "parent": hair_parent, "head": h_root.tolist(), "tail": h_mid.tolist(), "role": "hair", "component_id": None, "rigid": False},
                    {"name": "Hair_02", "parent": "Hair_01", "head": h_mid.tolist(), "tail": h_tip.tolist(), "role": "hair", "component_id": None, "rigid": False},
                ])

    # 2. Long floppy or upright bilateral ears (`L_Ear_01/02`, `R_Ear_01/02`, parent Head)
    # Use a wider upper crown window (top 28% of bbox above neck+0.04h) so tall rabbit/fox/animal
    # ears (which shift total bbox height upward) are cleanly detected geometrically even without prompt cues.
    ear_floor_y = max(y1 - 0.28 * h, y_neck + 0.04 * h)
    crown_slice = verts[verts[:, 1] >= ear_floor_y]
    top_extreme = verts[verts[:, 1] >= max(y1 - 0.16 * h, ear_floor_y)]
    has_ear_prompt = bool(_EAR_ONTOLOGY_RE.search(low_prompt))
    if len(crown_slice) >= 10:
        n_top_cl, _ = _count_xz_clusters(top_extreme[:, [0, 2]], tol=max(0.025 * w, 0.018 * ctx["diagonal"])) if len(top_extreme) >= 6 else (1, [])
        ear_l_cand = crown_slice[crown_slice[:, 0] > cx + 0.025 * w]
        ear_r_cand = crown_slice[crown_slice[:, 0] < cx - 0.025 * w]
        center_gap = top_extreme[np.abs(top_extreme[:, 0] - cx) <= 0.025 * w] if len(top_extreme) >= 6 else np.zeros((0, 3))
        has_bilateral_lobes = (
            (n_top_cl >= 2 or (len(top_extreme) >= 10 and len(center_gap) <= max(2, int(0.06 * len(top_extreme)))))
            and len(ear_l_cand) >= 5
            and len(ear_r_cand) >= 5
            and (len(center_gap) <= max(2, int(0.10 * len(top_extreme))) or has_ear_prompt)
        )
        # Also detect drooping side ears around upper head when ear prompt is explicit
        if not has_bilateral_lobes and has_ear_prompt:
            head_band = verts[verts[:, 1] >= y_neck + 0.03 * h_body]
            if len(head_band) >= 12:
                head_r_med = float(np.percentile(np.abs(head_band[:, 0] - cx), 55))
                ear_l_cand = head_band[(head_band[:, 0] - cx) > max(head_r_med * 0.92, 0.04 * w)]
                ear_r_cand = head_band[(cx - head_band[:, 0]) > max(head_r_med * 0.92, 0.04 * w)]
                has_bilateral_lobes = len(ear_l_cand) >= 5 and len(ear_r_cand) >= 5
        if has_bilateral_lobes:
            # Anchor ear root cleanly at actual skull-to-ear junction (y_body_top) so L_Ear_01/02 span the full ear evenly
            for side_prefix, sgn, e_pts in (("L", 1.0, ear_l_cand), ("R", -1.0, ear_r_cand)):
                y_ear_root = float(min(np.percentile(e_pts[:, 1], 10), y_body_top - 0.02 * h_body)) if y_body_top < y1 - 0.06 * h else float(np.percentile(e_pts[:, 1], 12))
                e_base = np.array([
                    float(cx + sgn * max(0.04 * w, np.percentile(np.abs(e_pts[:, 0] - cx), 22))),
                    float(np.clip(y_ear_root, y_neck + 0.04 * h_body, y1 - 0.06 * h)),
                    float(np.median(e_pts[:, 2])),
                ], dtype=np.float64)
                d_e = np.linalg.norm(e_pts - e_base, axis=1)
                e_tip = e_pts[int(np.argmax(d_e))]
                if float(np.linalg.norm(e_tip - e_base)) < 0.03 * h:
                    e_tip = e_base + np.array([sgn * 0.03 * w, 0.06 * h, -0.02 * d])
                e_mid = 0.5 * (e_base + e_tip)
                joints.extend([
                    {"name": f"{side_prefix}_Ear_01", "parent": "Head", "head": e_base.tolist(), "tail": e_mid.tolist(), "role": "ear", "component_id": None, "rigid": False},
                    {"name": f"{side_prefix}_Ear_02", "parent": f"{side_prefix}_Ear_01", "head": e_mid.tolist(), "tail": e_tip.tolist(), "role": "ear", "component_id": None, "rigid": False},
                ])

    # 3. Scarf / foulard hanging tail (`Scarf_01` -> `Scarf_02`, parent Spine_03):
    # Focus on upper-chest / collarbone salient hanging ribbon above lower belly sphere (never swallow belly dome!)
    has_scarf_prompt = bool(_SCARF_ONTOLOGY_RE.search(low_prompt))
    chest_col = verts[
        (verts[:, 1] >= y_s1)
        & (verts[:, 1] <= y_neck + 0.02 * h_body)
        & (np.abs(verts[:, 0] - cx) <= 0.55 * torso_half_x)
    ]
    scarf_pts = np.zeros((0, 3), dtype=np.float64)
    if len(chest_col) >= 12:
        front_col = chest_col[chest_col[:, 2] > cz]
        back_col = chest_col[chest_col[:, 2] < cz]
        if len(front_col) >= 10:
            z_med_f = float(np.median(front_col[:, 2])) - cz
            scarf_front = front_col[front_col[:, 2] > cz + max(1.42 * max(z_med_f, 0.04 * h_body), 0.14 * d)]
            if len(scarf_front) >= 8 and float(np.ptp(scarf_front[:, 1])) >= 0.05 * h_body:
                span_sf_x = float(np.percentile(scarf_front[:, 0], 90) - np.percentile(scarf_front[:, 0], 10))
                if span_sf_x <= 0.85 * torso_half_x or float(np.median(scarf_front[:, 1])) >= y_s2:
                    scarf_pts = scarf_front
        if len(scarf_pts) < 8 and not has_cape and len(back_col) >= 10:
            z_med_b = cz - float(np.median(back_col[:, 2]))
            scarf_back = back_col[back_col[:, 2] < cz - max(1.48 * max(z_med_b, 0.04 * h_body), 0.18 * d)]
            if len(scarf_back) >= 8 and float(np.ptp(scarf_back[:, 1])) >= 0.06 * h_body:
                span_sb_x = float(np.percentile(scarf_back[:, 0], 90) - np.percentile(scarf_back[:, 0], 10))
                if span_sb_x <= 0.9 * torso_half_x:
                    scarf_pts = scarf_back
    if len(scarf_pts) >= 8 or has_scarf_prompt:
        if len(scarf_pts) >= 6:
            s_top = scarf_pts[scarf_pts[:, 1] >= np.percentile(scarf_pts[:, 1], 75)]
            s_bot = scarf_pts[scarf_pts[:, 1] <= np.percentile(scarf_pts[:, 1], 25)]
            sc_head = np.array([float(np.median(s_top[:, 0])), float(np.clip(np.median(s_top[:, 1]), y_s2, y_shoulder)), float(np.median(s_top[:, 2]))])
            sc_tip = np.array([float(np.median(s_bot[:, 0])), max(y_s1 - 0.04 * h_body, float(np.median(s_bot[:, 1]))), float(np.median(s_bot[:, 2]))])
        else:
            # Locate collarbone salient front face from actual chest geometry
            collar_front = verts[(verts[:, 1] >= y_s3 - 0.05 * h_body) & (verts[:, 1] <= y_shoulder + 0.04 * h_body) & (np.abs(verts[:, 0] - cx) <= 0.45 * torso_half_x) & (verts[:, 2] > cz)]
            z_collar_f = float(np.percentile(collar_front[:, 2], 92)) if len(collar_front) >= 6 else (cz + 0.35 * d)
            sc_head = np.array([cx, y_shoulder - 0.02 * h_body, z_collar_f])
            sc_tip = np.array([cx, max(y_s1 + 0.02 * h_body, y_shoulder - 0.16 * h_body), z_collar_f + 0.03 * d])
        if float(np.linalg.norm(sc_tip - sc_head)) < 0.03 * h_body:
            sc_tip = sc_head + np.array([0.0, -0.10 * h_body, 0.03 * d])
        sc_mid = 0.5 * (sc_head + sc_tip)
        joints.extend([
            {"name": "Scarf_01", "parent": "Spine_03", "head": sc_head.tolist(), "tail": sc_mid.tolist(), "role": "scarf", "component_id": None, "rigid": False},
            {"name": "Scarf_02", "parent": "Scarf_01", "head": sc_mid.tolist(), "tail": sc_tip.tolist(), "role": "scarf", "component_id": None, "rigid": False},
        ])

    # 4. Loose garment / skirt / shirt hem perimeter bones (`Cloth_Hem_B`, `Cloth_Hem_L`, `Cloth_Hem_R`)
    has_cloth_hem_prompt = bool(_CLOTH_HEM_ONTOLOGY_RE.search(low_prompt))
    hem_band = verts[(verts[:, 1] >= y_pelvis - 0.12 * h) & (verts[:, 1] <= y_pelvis + 0.06 * h)]
    waist_core = verts[(verts[:, 1] >= y_s1 + 0.02 * h) & (verts[:, 1] <= y_s2)]
    flared_garment = False
    if len(hem_band) >= 12 and len(waist_core) >= 8:
        _, h_cls = _count_xz_clusters(hem_band[:, [0, 2]], tol=max(0.035 * w, 0.02 * ctx["diagonal"]))
        _, w_cls = _count_xz_clusters(waist_core[:, [0, 2]], tol=max(0.035 * w, 0.02 * ctx["diagonal"]))
        hem_c = min(h_cls, key=lambda pts: float(np.linalg.norm(pts.mean(axis=0) - np.array([cx, cz]))))
        w_c = min(w_cls, key=lambda pts: float(np.linalg.norm(pts.mean(axis=0) - np.array([cx, cz]))))
        r_hem = float(np.percentile(np.linalg.norm(hem_c - np.array([cx, cz]), axis=1), 90))
        r_waist = max(float(np.percentile(np.linalg.norm(w_c - np.array([cx, cz]), axis=1), 88)), 0.05 * w)
        if r_hem >= 1.38 * r_waist:
            flared_garment = True
    if flared_garment or has_cloth_hem_prompt:
        y_hem_top = float(y_pelvis + 0.06 * h)
        y_hem_bot = float(max(y0 + 0.18 * h, y_pelvis - 0.10 * h))
        lat_r = float(np.clip(torso_half_x * 1.05, 0.10 * w, leg_outer_x * 0.98))
        back_z = float(cz - max(0.14 * d, 0.06 * h))
        if len(hem_band) >= 12:
            back_hem_pts = hem_band[hem_band[:, 2] < cz - 0.05 * d]
            if len(back_hem_pts) >= 4:
                back_z = float(np.percentile(back_hem_pts[:, 2], 18))
        joints.extend([
            {"name": "Cloth_Hem_B", "parent": "Spine_01", "head": [cx, y_hem_top, cz - 0.05 * d], "tail": [cx, y_hem_bot, back_z], "role": "cloth_hem", "component_id": None, "rigid": False},
            {"name": "Cloth_Hem_L", "parent": "Root_Pelvis", "head": [cx + 0.72 * lat_r, y_hem_top, cz], "tail": [cx + lat_r, y_hem_bot, cz], "role": "cloth_hem", "component_id": None, "rigid": False},
            {"name": "Cloth_Hem_R", "parent": "Root_Pelvis", "head": [cx - 0.72 * lat_r, y_hem_top, cz], "tail": [cx - lat_r, y_hem_bot, cz], "role": "cloth_hem", "component_id": None, "rigid": False},
        ])

    return joints


def _build_quadruped_joints(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    verts = ctx["verts"]
    bmin, bmax, extents = ctx["bbox_min"], ctx["bbox_max"], ctx["extents"]
    w, h, d = float(extents[0]), float(extents[1]), float(extents[2])
    y0, y1 = float(bmin[1]), float(bmax[1])

    # Longitudinal vs lateral axis via bilateral symmetry + lower-stance span
    # (prevents wide wingspan on dragons/griffins from swapping forward/lateral axes)
    sample_q = verts[:: max(1, len(verts) // 2500)]
    tree_q = cKDTree(sample_q)
    tol_q = max(0.07 * ctx["diagonal"], 1e-4)
    mx_q = sample_q.copy()
    mx_q[:, 0] = 2.0 * float(np.median(sample_q[:, 0])) - mx_q[:, 0]
    mz_q = sample_q.copy()
    mz_q[:, 2] = 2.0 * float(np.median(sample_q[:, 2])) - mz_q[:, 2]
    sym_qx = float((tree_q.query(mx_q, k=1)[0] <= tol_q).mean())
    sym_qz = float((tree_q.query(mz_q, k=1)[0] <= tol_q).mean())

    low_stance = verts[verts[:, 1] <= y0 + 0.45 * h]
    if len(low_stance) >= 8:
        w_low = float(low_stance[:, 0].max() - low_stance[:, 0].min())
        d_low = float(low_stance[:, 2].max() - low_stance[:, 2].min())
    else:
        w_low, d_low = w, d

    if sym_qx > sym_qz + 0.08:
        lat_ax, fwd_ax = 0, 2
    elif sym_qz > sym_qx + 0.08:
        lat_ax, fwd_ax = 2, 0
    else:
        fwd_ax = 2 if d_low >= w_low else 0
        lat_ax = 0 if fwd_ax == 2 else 2

    upper_body = verts[verts[:, 1] >= y0 + 0.42 * h]
    if len(upper_body) < 12:
        upper_body = verts
    f_min = float(upper_body[:, fwd_ax].min())
    f_max = float(upper_body[:, fwd_ax].max())
    f_mid = 0.5 * (f_min + f_max)
    lat_mid = float(np.median(upper_body[:, lat_ax]))

    # Determine which end along fwd_ax is head (higher elevation)
    pos_end = upper_body[upper_body[:, fwd_ax] >= f_mid + 0.22 * (f_max - f_min)]
    neg_end = upper_body[upper_body[:, fwd_ax] <= f_mid - 0.22 * (f_max - f_min)]
    pos_y90 = float(np.percentile(pos_end[:, 1], 90)) if len(pos_end) >= 4 else y0 + 0.5 * h
    neg_y90 = float(np.percentile(neg_end[:, 1], 90)) if len(neg_end) >= 4 else y0 + 0.5 * h
    fwd_sign = 1.0 if pos_y90 >= neg_y90 else -1.0

    def _pt(fwd_val: float, y_val: float, lat_val: float) -> list[float]:
        out = [0.0, float(y_val), 0.0]
        out[fwd_ax] = float(fwd_val)
        out[lat_ax] = float(lat_val)
        return out

    f_span = max(f_max - f_min, 1e-4)
    f_rear = f_mid - fwd_sign * 0.28 * f_span
    f_front = f_mid + fwd_sign * 0.28 * f_span
    y_spine = y0 + 0.56 * h

    p_pelvis = _pt(f_rear, y_spine, lat_mid)
    p_s1 = _pt(f_rear + fwd_sign * 0.18 * f_span, y_spine, lat_mid)
    p_s2 = _pt(f_mid, y_spine + 0.02 * h, lat_mid)
    p_s3 = _pt(f_front, y_spine + 0.03 * h, lat_mid)

    head_pts = upper_body[(upper_body[:, fwd_ax] - f_mid) * fwd_sign >= 0.30 * f_span]
    if len(head_pts) >= 4:
        p_neck = _pt(f_front + fwd_sign * 0.10 * f_span, float(np.percentile(head_pts[:, 1], 60)), lat_mid)
        p_head = _pt(f_mid + fwd_sign * 0.44 * f_span, float(np.percentile(head_pts[:, 1], 88)), lat_mid)
        p_head_tip = _pt(f_mid + fwd_sign * 0.50 * f_span, float(np.percentile(head_pts[:, 1], 95)), lat_mid)
    else:
        p_neck = _pt(f_front + fwd_sign * 0.08 * f_span, y_spine + 0.18 * h, lat_mid)
        p_head = _pt(f_mid + fwd_sign * 0.42 * f_span, y1 - 0.10 * h, lat_mid)
        p_head_tip = _pt(f_mid + fwd_sign * 0.48 * f_span, y1, lat_mid)

    joints: list[dict[str, Any]] = [
        {"name": "Root_Pelvis", "parent": None, "head": p_pelvis, "tail": p_s1, "role": "root", "component_id": None, "rigid": False},
        {"name": "Spine_01", "parent": "Root_Pelvis", "head": p_s1, "tail": p_s2, "role": "spine", "component_id": None, "rigid": False},
        {"name": "Spine_02", "parent": "Spine_01", "head": p_s2, "tail": p_s3, "role": "spine", "component_id": None, "rigid": False},
        {"name": "Spine_03", "parent": "Spine_02", "head": p_s3, "tail": p_neck, "role": "spine", "component_id": None, "rigid": False},
        {"name": "Neck", "parent": "Spine_03", "head": p_neck, "tail": p_head, "role": "neck", "component_id": None, "rigid": False},
        {"name": "Head", "parent": "Neck", "head": p_head, "tail": p_head_tip, "role": "head", "component_id": None, "rigid": False},
    ]

    # 4 legs (Left/Right x Fore/Hind)
    leg_verts = verts[verts[:, 1] <= y_spine]
    lat_span = max(float(extents[lat_ax]), 1e-4)
    for end_name, parent_bone, f_sgn, f_default in (
        ("Front", "Spine_03", fwd_sign, f_front),
        ("Hind", "Root_Pelvis", -fwd_sign, f_rear),
    ):
        for side_name, l_sgn in (("L", 1.0), ("R", -1.0)):
            quad_mask = ((leg_verts[:, fwd_ax] - f_mid) * f_sgn >= 0.0) & ((leg_verts[:, lat_ax] - lat_mid) * l_sgn > 0.01 * lat_span)
            q_pts = leg_verts[quad_mask]
            if len(q_pts) >= 6:
                top_q = q_pts[q_pts[:, 1] >= y0 + 0.36 * h]
                mid_q = q_pts[(q_pts[:, 1] >= y0 + 0.16 * h) & (q_pts[:, 1] <= y0 + 0.34 * h)]
                bot_q = q_pts[q_pts[:, 1] <= y0 + 0.12 * h]
                hip = np.median(top_q, axis=0).tolist() if len(top_q) >= 3 else _pt(f_default, y_spine - 0.05 * h, lat_mid + l_sgn * 0.22 * lat_span)
                knee = np.median(mid_q, axis=0).tolist() if len(mid_q) >= 3 else _pt(f_default, y0 + 0.25 * h, lat_mid + l_sgn * 0.22 * lat_span)
                foot = np.median(bot_q, axis=0).tolist() if len(bot_q) >= 3 else _pt(f_default, y0 + 0.04 * h, lat_mid + l_sgn * 0.22 * lat_span)
                foot_end = [foot[0], y0, foot[2]]
            else:
                hip = _pt(f_default, y_spine - 0.05 * h, lat_mid + l_sgn * 0.22 * lat_span)
                knee = _pt(f_default, y0 + 0.25 * h, lat_mid + l_sgn * 0.22 * lat_span)
                foot = _pt(f_default, y0 + 0.05 * h, lat_mid + l_sgn * 0.22 * lat_span)
                foot_end = _pt(f_default, y0, lat_mid + l_sgn * 0.22 * lat_span)

            joints.extend([
                {"name": f"{side_name}_{end_name}Leg_Upper", "parent": parent_bone, "head": hip, "tail": knee, "role": "leg", "component_id": None, "rigid": False},
                {"name": f"{side_name}_{end_name}Leg_Lower", "parent": f"{side_name}_{end_name}Leg_Upper", "head": knee, "tail": foot, "role": "leg", "component_id": None, "rigid": False},
                {"name": f"{side_name}_{end_name}Foot", "parent": f"{side_name}_{end_name}Leg_Lower", "head": foot, "tail": foot_end, "role": "foot", "component_id": None, "rigid": False},
            ])

    # Tail if posterior extension exists
    rear_pts = verts[(verts[:, fwd_ax] - f_mid) * fwd_sign <= -0.35 * f_span]
    if len(rear_pts) >= 6:
        tail_tip = rear_pts[int(np.argmin((rear_pts[:, fwd_ax] - f_mid) * fwd_sign))].tolist()
        tail_mid = (0.5 * (np.array(p_pelvis) + np.array(tail_tip))).tolist()
        joints.extend([
            {"name": "Tail_01", "parent": "Root_Pelvis", "head": p_pelvis, "tail": tail_mid, "role": "tail", "component_id": None, "rigid": False},
            {"name": "Tail_02", "parent": "Tail_01", "head": tail_mid, "tail": tail_tip, "role": "tail", "component_id": None, "rigid": False},
        ])

    # Optional dorsal wings on winged quadrupeds/creatures
    dorsal_mask = (verts[:, 1] >= y_spine + 0.03 * h) & (np.abs(verts[:, fwd_ax] - f_mid) <= 0.34 * f_span)
    wing_l = verts[dorsal_mask & ((verts[:, lat_ax] - lat_mid) > 0.20 * lat_span)]
    wing_r = verts[dorsal_mask & ((verts[:, lat_ax] - lat_mid) < -0.20 * lat_span)]
    min_wing_verts = max(4, int(0.015 * len(verts)))
    if len(wing_l) >= min_wing_verts and len(wing_r) >= min_wing_verts:
        for side_prefix, l_sgn, w_pts in (("L", 1.0, wing_l), ("R", -1.0, wing_r)):
            w_root = np.array(_pt(f_mid, y_spine + 0.05 * h, lat_mid + l_sgn * 0.14 * lat_span), dtype=np.float64)
            w_tip = w_pts[int(np.argmax(np.linalg.norm(w_pts - w_root, axis=1)))]
            w_mid = 0.5 * (w_root + w_tip)
            joints.extend([
                {"name": f"{side_prefix}_Wing_01", "parent": "Spine_02", "head": w_root.tolist(), "tail": w_mid.tolist(), "role": "wing", "component_id": None, "rigid": False},
                {"name": f"{side_prefix}_Wing_02", "parent": f"{side_prefix}_Wing_01", "head": w_mid.tolist(), "tail": w_tip.tolist(), "role": "wing", "component_id": None, "rigid": False},
            ])

    return joints


def _build_botanical_joints(ctx: dict[str, Any], metrics: dict[str, Any]) -> list[dict[str, Any]]:
    verts = ctx["verts"]
    bmin, bmax, extents = ctx["bbox_min"], ctx["bbox_max"], ctx["extents"]
    h = float(extents[1])
    y0, y1 = float(bmin[1]), float(bmax[1])

    # Detect fork height where canopy abruptly widens above trunk base
    slab_radii = metrics["slab_radii"]
    r_bas = max(float(metrics["r_bas"]), 1e-4)
    fork_slab = 8
    for k in range(4, 16):
        if slab_radii[k] >= 1.60 * r_bas:
            fork_slab = k
            break
    y_fork = float(np.clip(y0 + (fork_slab / 20.0) * h, y0 + 0.25 * h, y0 + 0.72 * h))

    def _slab_center(ya: float, yb: float, fallback_xz: tuple[float, float]) -> tuple[float, float]:
        sl = verts[(verts[:, 1] >= ya) & (verts[:, 1] <= yb)]
        if len(sl) < 4:
            return fallback_xz
        return float(np.median(sl[:, 0])), float(np.median(sl[:, 2]))

    cx_root, cz_root = _slab_center(y0, y0 + 0.12 * h, (float(verts[:, 0].mean()), float(verts[:, 2].mean())))
    y_t1 = y0 + 0.34 * (y_fork - y0)
    y_t2 = y0 + 0.68 * (y_fork - y0)
    cx_t1, cz_t1 = _slab_center(y_t1 - 0.05 * h, y_t1 + 0.05 * h, (cx_root, cz_root))
    cx_t2, cz_t2 = _slab_center(y_t2 - 0.05 * h, y_t2 + 0.05 * h, (cx_t1, cz_t1))
    cx_fk, cz_fk = _slab_center(y_fork - 0.05 * h, y_fork + 0.06 * h, (cx_t2, cz_t2))

    canopy = verts[verts[:, 1] >= y_fork]
    if len(canopy) < 12:
        canopy = verts[verts[:, 1] >= y0 + 0.5 * h]
    cx_can = float(np.median(canopy[:, 0])) if len(canopy) else cx_fk
    cz_can = float(np.median(canopy[:, 2])) if len(canopy) else cz_fk
    y_apex = y_fork + 0.35 * (y1 - y_fork)

    joints: list[dict[str, Any]] = [
        {"name": "Root_Base", "parent": None, "head": [cx_root, y0, cz_root], "tail": [cx_t1, y_t1, cz_t1], "role": "root", "component_id": None, "rigid": False},
        {"name": "Trunk_01", "parent": "Root_Base", "head": [cx_t1, y_t1, cz_t1], "tail": [cx_t2, y_t2, cz_t2], "role": "trunk", "component_id": None, "rigid": False},
        {"name": "Trunk_02", "parent": "Trunk_01", "head": [cx_t2, y_t2, cz_t2], "tail": [cx_fk, y_fork, cz_fk], "role": "trunk", "component_id": None, "rigid": False},
        {"name": "Trunk_Apex", "parent": "Trunk_02", "head": [cx_fk, y_fork, cz_fk], "tail": [cx_can, y_apex, cz_can], "role": "trunk_apex", "component_id": None, "rigid": False},
    ]

    # Subdivide canopy into 4 to 8 radial/azimuthal sector branches + Canopy_Top
    dir_names_8 = ["Branch_E", "Branch_NE", "Branch_N", "Branch_NW", "Branch_W", "Branch_SW", "Branch_S", "Branch_SE"]
    dir_names_4 = ["Branch_E", "Branch_N", "Branch_W", "Branch_S"]

    dx = canopy[:, 0] - cx_can
    dz = canopy[:, 2] - cz_can
    angles = np.mod(np.arctan2(dz, dx), 2.0 * math.pi)
    radii = np.sqrt(dx * dx + dz * dz)

    # Check how many sectors among 8 have sufficient foliage mass
    pop_8: list[tuple[int, np.ndarray]] = []
    for s_idx in range(8):
        a0 = s_idx * (math.pi / 4.0) - (math.pi / 8.0)
        diff = np.abs(np.arctan2(np.sin(angles - s_idx * (math.pi / 4.0)), np.cos(angles - s_idx * (math.pi / 4.0))))
        sec_mask = (diff <= math.pi / 8.0) & (radii > 0.15 * float(np.max(radii) if len(radii) else 1.0))
        if sec_mask.sum() >= max(4, int(0.03 * len(canopy))):
            pop_8.append((s_idx, canopy[sec_mask]))

    if len(pop_8) >= 5:
        sectors = [(dir_names_8[i], pts) for i, pts in pop_8]
    else:
        sectors = []
        for s_idx in range(4):
            center_ang = s_idx * (math.pi / 2.0)
            diff = np.abs(np.arctan2(np.sin(angles - center_ang), np.cos(angles - center_ang)))
            sec_pts = canopy[diff <= math.pi / 4.0]
            if len(sec_pts) >= 3:
                sectors.append((dir_names_4[s_idx], sec_pts))
        if len(sectors) < 4:
            # Guarantee at least 4 radial branches even on sparse crowns
            r_mean = max(float(np.percentile(radii, 75)) if len(radii) else 0.25 * h, 0.15 * h)
            y_br = y_fork + 0.55 * (y1 - y_fork)
            sectors = []
            for s_idx, name in enumerate(dir_names_4):
                ang = s_idx * (math.pi / 2.0)
                tip = np.array([[cx_can + r_mean * math.cos(ang), y_br, cz_can + r_mean * math.sin(ang)]])
                sectors.append((name, tip))

    branch_origin = [cx_can, y_apex, cz_can]
    for bname, s_pts in sectors:
        c_sec = np.median(s_pts, axis=0)
        # Push pivot halfway out toward branch center and tail to 88th percentile rim
        v_rad = s_pts - np.array([cx_can, y_apex, cz_can])
        norms = np.linalg.norm(v_rad, axis=1)
        tip = s_pts[int(np.argmax(norms))] if len(s_pts) > 1 else s_pts[0]
        head_pt = (0.65 * np.array(branch_origin) + 0.35 * c_sec).tolist()
        joints.append({
            "name": bname,
            "parent": "Trunk_Apex",
            "head": head_pt,
            "tail": tip.tolist(),
            "role": "branch",
            "component_id": None,
            "rigid": False,
        })

    top_pts = canopy[canopy[:, 1] >= y_fork + 0.72 * (y1 - y_fork)]
    cx_top = float(np.median(top_pts[:, 0])) if len(top_pts) >= 3 else cx_can
    cz_top = float(np.median(top_pts[:, 2])) if len(top_pts) >= 3 else cz_can
    joints.append({
        "name": "Canopy_Top",
        "parent": "Trunk_Apex",
        "head": [cx_top, y_fork + 0.65 * (y1 - y_fork), cz_top],
        "tail": [cx_top, y1, cz_top],
        "role": "canopy_top",
        "component_id": None,
        "rigid": False,
    })

    return joints


def _build_multipart_joints(ctx: dict[str, Any]) -> tuple[list[dict[str, Any]], np.ndarray]:
    verts = ctx["verts"]
    comp_labels = ctx["comp_labels"].copy()
    n_comp = ctx["n_components"]
    bmin = ctx["bbox_min"]
    diag = ctx["diagonal"]
    h = float(ctx["extents"][1])

    # Cap to at most 32 components (1 root + 31 children) by merging smallest excess components into nearest major
    counts = np.bincount(comp_labels, minlength=n_comp)
    order = sorted(range(n_comp), key=lambda c: int(counts[c]), reverse=True)
    if len(order) > 32:
        kept = order[:32]
        kept_mask = np.isin(comp_labels, kept)
        tree_kept = cKDTree(verts[kept_mask])
        drop_mask = ~kept_mask
        _, nn = tree_kept.query(verts[drop_mask], k=1)
        comp_labels[drop_mask] = comp_labels[kept_mask][nn]
        order = kept

    # Score each component for Root_Main (largest volume + horizontal footprint + lowest ground contact)
    max_cnt = max(int(counts[c]) for c in order)
    vols = {}
    areas_xz = {}
    exts_map = {}
    centroids = {}
    ymins = {}
    for c in order:
        pts = verts[comp_labels == c]
        c_ext = np.maximum(pts.max(axis=0) - pts.min(axis=0), 1e-6)
        exts_map[c] = c_ext
        vols[c] = float(c_ext[0] * c_ext[1] * c_ext[2])
        areas_xz[c] = float(c_ext[0] * c_ext[2])
        centroids[c] = pts.mean(axis=0)
        ymins[c] = float(pts[:, 1].min())
    max_vol = max(vols.values()) or 1e-9
    max_area = max(areas_xz.values()) or 1e-9

    root_cid = max(
        order,
        key=lambda c: (
            1.00 * (vols[c] / max_vol)
            + 0.65 * (areas_xz[c] / max_area)
            + 0.65 * (1.0 - (ymins[c] - float(bmin[1])) / max(h, 1e-6))
            + 0.15 * (counts[c] / max_cnt)
        ),
    )

    root_pts = verts[comp_labels == root_cid]
    root_cent = centroids[root_cid]
    root_ext = exts_map[root_cid]
    root_tree = cKDTree(root_pts)

    joints: list[dict[str, Any]] = [
        {
            "name": "Root_Main",
            "parent": None,
            "head": root_cent.tolist(),
            "tail": [float(root_cent[0]), float(root_cent[1] + 0.15 * h), float(root_cent[2])],
            "role": "root",
            "component_id": int(root_cid),
            "rigid": True,
        }
    ]

    wheel_i = 0
    lid_i = 0
    part_i = 0
    secondary = [c for c in order if c != root_cid]
    # Sort deterministically by spatial position (Y desc, X asc, Z asc)
    secondary.sort(key=lambda c: (-round(float(centroids[c][1]), 4), round(float(centroids[c][0]), 4), round(float(centroids[c][2]), 4)))

    for cid in secondary:
        pts = verts[comp_labels == cid]
        cent = centroids[cid]
        c_diag = float(np.linalg.norm(np.maximum(pts.max(axis=0) - pts.min(axis=0), 1e-6)))

        # PCA on component to test rotative/cylindrical wheel vs hinged lid/door vs general part
        sample = pts[:: max(1, len(pts) // 2000)]
        cov = np.cov((sample - cent).T) if len(sample) >= 4 else np.eye(3)
        evals, evecs = np.linalg.eigh(cov)
        e_ord = np.argsort(evals)[::-1]
        evals = np.maximum(evals[e_ord], 1e-12)
        evecs = evecs[:, e_ord]

        # Test cylindrical / circular wheel/gear outer-rim symmetry around minor axis evecs[:, 2]
        # (excludes square/rectangular flat plates whose corner-to-edge radius varies by sqrt(2) ~ 1.414)
        is_rotative = False
        if evals[1] / evals[0] >= 0.72 and evals[2] / evals[1] <= 0.55 and len(sample) >= 24:
            u_coord = (sample - cent) @ evecs[:, 0]
            v_coord = (sample - cent) @ evecs[:, 1]
            rad_12 = np.hypot(u_coord, v_coord)
            ang_12 = np.arctan2(v_coord, u_coord)
            n_sectors = 12
            bins = np.clip(((ang_12 + math.pi) / (2.0 * math.pi) * n_sectors).astype(np.int32), 0, n_sectors - 1)
            sec_max = [float(rad_12[bins == b].max()) for b in range(n_sectors) if np.any(bins == b)]
            if len(sec_max) == n_sectors:
                r_rim_mean = float(np.mean(sec_max))
                r_rim_cv = float(np.std(sec_max)) / max(r_rim_mean, 1e-6)
                if r_rim_cv < 0.065 and (2.0 * r_rim_mean) >= 0.14 * diag:
                    is_rotative = True

        dists, _ = root_tree.query(pts, k=1)
        d_min = float(dists.min())
        c_ext_cur = exts_map[cid]
        footprint_ratio = (c_ext_cur[0] * c_ext_cur[2]) / max(root_ext[0] * root_ext[2], 1e-9)
        is_top_lid = (
            d_min < 0.08 * diag
            and float(cent[1]) > float(root_cent[1]) + 0.05 * h
            and footprint_ratio >= 0.30
            and ((evals[2] / evals[0] <= 0.65 and abs(float(evecs[1, 2])) >= 0.55) or footprint_ratio >= 0.55)
        )

        if is_rotative and not is_top_lid:
            wheel_i += 1
            bname = f"Wheel_{wheel_i:02d}"
            head = cent
            tail = cent + max(0.08 * diag, 0.25 * c_diag) * evecs[:, 2]
            role = "wheel"
        elif is_top_lid:
            # Hinged lid sitting atop main body: compute optimal contact hinge edge
            lid_i += 1
            bname = f"Lid_{lid_i:02d}"
            near_mask = dists <= d_min + 0.04 * c_diag
            near_pts = pts[near_mask]
            c_span_x = float(pts[:, 0].max() - pts[:, 0].min())
            c_span_z = float(pts[:, 2].max() - pts[:, 2].min())
            n_span_z = float(near_pts[:, 2].max() - near_pts[:, 2].min()) if len(near_pts) else c_span_z
            n_span_x = float(near_pts[:, 0].max() - near_pts[:, 0].min()) if len(near_pts) else c_span_x
            if len(near_pts) >= 2 and (n_span_z < 0.45 * max(c_span_z, 1e-6) or n_span_x < 0.45 * max(c_span_x, 1e-6)):
                # Localized contact edge (already angled or hinged along one side)
                head = near_pts.mean(axis=0)
            else:
                # Full-footprint lid resting flat: choose posterior (-Z) contact rim as hinge
                z_rim = float(near_pts[:, 2].min()) if len(near_pts) else float(pts[:, 2].min())
                rim_pts = near_pts[near_pts[:, 2] <= z_rim + 0.06 * max(c_span_z, 1e-6)] if len(near_pts) else pts
                head = rim_pts.mean(axis=0) if len(rim_pts) else np.array([float(cent[0]), float(pts[:, 1].min()), z_rim])
            tail = cent + np.array([0.0, 0.05 * c_diag, 0.25 * c_span_z])
            role = "lid"
        else:
            part_i += 1
            bname = f"Part_{part_i:02d}"
            if d_min < 0.06 * diag:
                near_pts = pts[dists <= d_min + 0.04 * c_diag]
                head = near_pts.mean(axis=0) if len(near_pts) else cent
            else:
                head = cent
            tail = cent + max(0.06 * diag, 0.25 * c_diag) * evecs[:, 0]
            role = "part"

        joints.append({
            "name": bname,
            "parent": "Root_Main",
            "head": head.tolist(),
            "tail": tail.tolist(),
            "role": role,
            "component_id": int(cid),
            "rigid": True,
        })

    return joints, comp_labels


def _build_axial_joints(ctx: dict[str, Any], metrics: dict[str, Any]) -> dict[str, Any]:
    verts = ctx["verts"]
    evals = metrics["evals"]
    evecs = metrics["evecs"]
    center = metrics["center"]

    e1 = evecs[:, 0].copy()
    e2 = evecs[:, 1].copy()
    e3 = evecs[:, 2].copy()

    # Orient e1 consistently: bottom -> top when vertically dominated, else heavier/lower end -> tip
    if abs(e1[1]) > 0.45:
        if e1[1] < 0:
            e1 = -e1
    else:
        proj_tmp = (verts - center) @ e1
        lo = verts[proj_tmp <= float(np.percentile(proj_tmp, 22))]
        hi = verts[proj_tmp >= float(np.percentile(proj_tmp, 78))]
        lo_y = float(lo[:, 1].mean()) if len(lo) else 0.0
        hi_y = float(hi[:, 1].mean()) if len(hi) else 0.0
        if hi_y < lo_y - 0.03 * ctx["diagonal"]:
            e1 = -e1
        elif abs(hi_y - lo_y) <= 0.03 * ctx["diagonal"]:
            # Put Root_Base at heavier/wider handle/guard end
            r_lo = float(np.linalg.norm((lo - lo.mean(axis=0)), axis=1).mean()) if len(lo) > 2 else 0.0
            r_hi = float(np.linalg.norm((hi - hi.mean(axis=0)), axis=1).mean()) if len(hi) > 2 else 0.0
            if r_hi > r_lo * 1.15:
                e1 = -e1

    proj1 = (verts - center) @ e1
    s_min, s_max = float(proj1.min()), float(proj1.max())
    L1 = max(s_max - s_min, 1e-4)

    elong = float(metrics["elongation"])
    if elong < 1.8:
        k_segs = 4
    elif elong < 3.5:
        k_segs = 5
    elif elong < 6.0:
        k_segs = 6
    else:
        k_segs = 7

    # Sample k_segs + 1 local centerline nodes along e1 (Root_Base + Segment_01..Segment_K)
    n_bones = k_segs + 1
    s_nodes = np.linspace(s_min, s_min + L1 * (k_segs / (k_segs + 0.6)), n_bones)
    half_bin = 0.55 * (L1 / max(k_segs, 1))
    node_centers: list[np.ndarray] = []
    for s_val in s_nodes:
        sl = verts[(proj1 >= s_val - half_bin) & (proj1 <= s_val + half_bin)]
        if len(sl) >= 3:
            node_centers.append(sl.mean(axis=0))
        else:
            node_centers.append(center + s_val * e1)

    joints: list[dict[str, Any]] = []
    for idx in range(n_bones):
        name = "Root_Base" if idx == 0 else f"Segment_{idx:02d}"
        parent = None if idx == 0 else ("Root_Base" if idx == 1 else f"Segment_{idx - 1:02d}")
        head = node_centers[idx]
        tail = node_centers[idx + 1] if idx + 1 < n_bones else (center + s_max * e1)
        joints.append({
            "name": name,
            "parent": parent,
            "head": head.tolist(),
            "tail": tail.tolist(),
            "role": "root" if idx == 0 else "axial_segment",
            "component_id": None,
            "rigid": False,
        })

    # Transverse lateral appendages detection (e.g. sword crossguard, chair armrests)
    proj2 = (verts - center) @ e2
    core_r2 = max(float(np.percentile(np.abs(proj2), 68)), 0.05 * L1)
    lateral_bones: list[dict[str, Any]] = []
    for sgn, lname in ((1.0, "Lateral_Pos_01"), (-1.0, "Lateral_Neg_01")):
        lat_pts = verts[proj2 * sgn > max(1.95 * core_r2, 0.14 * L1)]
        if len(lat_pts) >= max(8, int(0.025 * len(verts))):
            s_lat = float(np.median((lat_pts - center) @ e1))
            parent_idx = int(np.argmin(np.abs(s_nodes - s_lat)))
            parent_name = joints[parent_idx]["name"]
            tip = lat_pts[int(np.argmax(((lat_pts - center) @ e2) * sgn))]
            base = np.asarray(joints[parent_idx]["head"], dtype=np.float64) + sgn * 0.55 * core_r2 * e2
            lat_info = {
                "name": lname,
                "parent": parent_name,
                "head": base.tolist(),
                "tail": tip.tolist(),
                "role": "lateral_appendage",
                "component_id": None,
                "rigid": False,
                "s_center": s_lat,
                "sign": sgn,
                "core_r2": core_r2,
            }
            joints.append({k: v for k, v in lat_info.items() if k not in ("s_center", "sign", "core_r2")})
            lateral_bones.append(lat_info)

    return {
        "joints": joints,
        "e1": e1,
        "e2": e2,
        "center": center,
        "s_min": s_min,
        "s_max": s_max,
        "s_nodes": s_nodes,
        "lateral_bones": lateral_bones,
    }


def infer_morphological_blueprint(
    doc: dict[str, Any],
    blob: bytes,
    *,
    prompt: str = "",
    subject_kind: str = "auto",
) -> dict[str, Any]:
    """Classify a glTF mesh into 1 of 4 universal morpho-topological families and build `joints_spec`."""
    ctx = _extract_geometry_context(doc, blob)
    metrics = _measure_geometric_metrics(ctx)

    sk = str(subject_kind or "auto").strip().lower()
    prompt_str = str(prompt or "").strip()

    has_humanoid_grammar = False
    has_creature_grammar = False
    try:
        from agi_core.prompt_intelligence import infer_universal_morphology  # type: ignore

        um = infer_universal_morphology(prompt_str)
        has_humanoid_grammar = bool(um.get("has_bipedal_or_humanoid_grammar"))
        has_creature_grammar = bool(um.get("has_non_humanoid_creature_grammar"))
    except Exception:
        pass

    has_botanical_grammar = bool(_BOTANICAL_ONTOLOGY_RE.search(prompt_str))
    has_multipart_grammar = bool(_MULTIPART_ONTOLOGY_RE.search(prompt_str))
    has_axial_grammar = bool(_AXIAL_ONTOLOGY_RE.search(prompt_str))

    n_comp = int(ctx["n_components"])
    comp_counts = np.bincount(ctx["comp_labels"], minlength=max(n_comp, 1))
    dominant_comp_share = float(comp_counts.max() / max(len(ctx["verts"]), 1)) if len(comp_counts) else 1.0
    lower_cl = int(metrics["lower_clusters"])
    tailed_biped_lower = bool(metrics.get("tailed_biped_lower"))
    canopy_exp = float(metrics["canopy_expansion"])
    sym_x = float(metrics["symmetry_x"])
    horiz_over_vert = float(metrics["horiz_over_vert"])
    top_conc = bool(metrics["top_concentrated"])
    biped_stance = (lower_cl == 2 or tailed_biped_lower) and horiz_over_vert <= 1.65 and sym_x >= 0.42

    family = "axial_deformable"
    basis = "single_body_pca"

    # Explicit non-auto subject_kind
    if sk in {"quadruped", "animal"}:
        family = "quadruped_creature"
        basis = f"subject_kind:{sk}"
    elif sk == "creature":
        if biped_stance:
            family = "biped_humanoid"
        else:
            family = "quadruped_creature"
        basis = f"subject_kind:{sk}"
    elif sk in {"humanoid", "human", "character", "biped"}:
        family = "biped_humanoid"
        basis = f"subject_kind:{sk}"
    elif sk in {"botanical", "tree", "plant", "flora"}:
        family = "botanical_branching"
        basis = f"subject_kind:{sk}"
    elif sk in {"multiparts", "mechanical", "vehicle", "chest", "furniture", "articulated"}:
        family = "articulated_multiparts" if n_comp >= 2 else "axial_deformable"
        basis = f"subject_kind:{sk}"
    elif sk in {"axial", "prop", "weapon", "object", "rigid"}:
        family = "articulated_multiparts" if (n_comp >= 2 and dominant_comp_share < 0.85 and not has_axial_grammar) else "axial_deformable"
        basis = f"subject_kind:{sk}"
    else:
        # Pure autonomous multi-criteria classification (geometry + general ontologies)
        is_biped_geometry = biped_stance
        if has_botanical_grammar or (
            lower_cl == 1
            and not tailed_biped_lower
            and canopy_exp >= 1.95
            and horiz_over_vert <= 1.35
            and not has_humanoid_grammar
            and not has_creature_grammar
            and not has_multipart_grammar
        ):
            family = "botanical_branching"
            basis = "botanical_ontology_or_canopy_expansion"
        elif (has_humanoid_grammar and (lower_cl <= 2 or tailed_biped_lower or not has_creature_grammar)) or (
            is_biped_geometry and not has_multipart_grammar and not has_axial_grammar
        ):
            family = "biped_humanoid"
            basis = "humanoid_ontology_or_biped_topology"
        elif has_creature_grammar or (
            lower_cl in {3, 4}
            and not tailed_biped_lower
            and horiz_over_vert >= 0.90
            and sym_x >= 0.52
            and top_conc
            and not has_multipart_grammar
            and not has_axial_grammar
        ):
            family = "quadruped_creature"
            basis = "creature_ontology_or_quadruped_topology"
        elif n_comp >= 2 and (has_multipart_grammar or (dominant_comp_share < 0.82 and not has_axial_grammar)):
            family = "articulated_multiparts"
            basis = f"multipart_connected_components:{n_comp}"
        else:
            family = "axial_deformable"
            basis = "single_body_pca"

    label_map = {
        "biped_humanoid": "humanoïde bipède",
        "quadruped_creature": "quadrupède / créature",
        "botanical_branching": "ramification botanique",
        "articulated_multiparts": "multi-composantes articulées",
        "axial_deformable": "chaîne axiale déformable",
    }

    extra_data: dict[str, Any] = {}
    if family == "biped_humanoid":
        joints_spec = _build_biped_joints(ctx, prompt=prompt_str)
    elif family == "quadruped_creature":
        joints_spec = _build_quadruped_joints(ctx)
    elif family == "botanical_branching":
        joints_spec = _build_botanical_joints(ctx, metrics)
    elif family == "articulated_multiparts":
        joints_spec, updated_comp = _build_multipart_joints(ctx)
        extra_data["comp_labels"] = updated_comp
    else:
        axial_res = _build_axial_joints(ctx, metrics)
        joints_spec = axial_res["joints"]
        extra_data["axial"] = axial_res

    return {
        "family": family,
        "label_fr": label_map[family],
        "joints_spec": joints_spec,
        "bone_count": len(joints_spec),
        "component_count": n_comp,
        "bbox_min": ctx["bbox_min"].tolist(),
        "bbox_max": ctx["bbox_max"].tolist(),
        "bbox_extents": ctx["extents"].tolist(),
        "bbox_diagonal": float(ctx["diagonal"]),
        "pca_axes": metrics["evecs"].tolist(),
        "pca_eigenvalues": metrics["evals"].tolist(),
        "metrics": {
            "r_bas": metrics["r_bas"],
            "r_haut": metrics["r_haut"],
            "canopy_expansion": canopy_exp,
            "lower_clusters": lower_cl,
            "mid_clusters": int(metrics["mid_clusters"]),
            "symmetry_x": sym_x,
            "horiz_over_vert": horiz_over_vert,
            "elongation": float(metrics["elongation"]),
        },
        "detection_basis": basis,
        "_ctx": ctx,
        "_extra": extra_data,
    }


# ---------------------------------------------------------------------------
#  4. Skinning Weight Solvers (Sum = 1.0, C1 Smooth / Zero-Bleed Rigid)
# ---------------------------------------------------------------------------

def _point_to_segment_distances(pts: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ab = b - a
    len2 = float(ab @ ab)
    if len2 < 1e-12:
        return np.linalg.norm(pts - a, axis=1)
    t = np.clip(((pts - a) @ ab) / len2, 0.0, 1.0)
    proj = a + t[:, None] * ab
    return np.linalg.norm(pts - proj, axis=1)


def _finalize_top4_weights(raw_w: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Select top-4 positive influences per vertex and enforce exact float32 unit sum."""
    n_verts, n_bones = raw_w.shape
    k = min(4, n_bones)
    top_idx = np.argpartition(-raw_w, kth=k - 1, axis=1)[:, :k]
    top_w = np.take_along_axis(raw_w, top_idx, axis=1)
    # Sort descending within top-4 for deterministic layout
    ord4 = np.argsort(-top_w, axis=1)
    top_idx = np.take_along_axis(top_idx, ord4, axis=1)
    top_w = np.maximum(np.take_along_axis(top_w, ord4, axis=1), 0.0)

    w_sum = top_w.sum(axis=1)
    zero_rows = w_sum <= 1e-12
    if zero_rows.any():
        top_w[zero_rows, 0] = 1.0
        w_sum[zero_rows] = 1.0
    top_w = top_w / w_sum[:, None]

    joints_out = np.zeros((n_verts, 4), dtype="<u2")
    weights_out = np.zeros((n_verts, 4), dtype="<f4")
    joints_out[:, :k] = top_idx.astype("<u2")
    weights_out[:, :k] = top_w.astype("<f4")

    # Zero out negligible weights below 1e-6 and enforce exact float32 row sum = 1.0
    weights_out[weights_out < 1e-6] = 0.0
    s32 = weights_out.sum(axis=1)
    bad = s32 <= 0.0
    if bad.any():
        weights_out[bad, 0] = 1.0
        s32[bad] = 1.0
    weights_out /= s32[:, None]
    # Compensate IEEE-754 float32 rounding on the dominant bone slot
    diff32 = np.float32(1.0) - weights_out.sum(axis=1)
    weights_out[:, 0] = np.maximum(weights_out[:, 0] + diff32, np.float32(0.0))
    return joints_out, weights_out


def _compute_skin_weights(blueprint: dict[str, Any]) -> tuple[np.ndarray, np.ndarray]:
    family = blueprint["family"]
    joints_spec = blueprint["joints_spec"]
    ctx = blueprint["_ctx"]
    verts = ctx["verts"]
    n_verts = len(verts)
    n_bones = len(joints_spec)
    diag = max(float(ctx["diagonal"]), 1e-6)

    if family == "articulated_multiparts":
        comp_labels = blueprint["_extra"]["comp_labels"]
        comp_to_bone = {int(j["component_id"]): idx for idx, j in enumerate(joints_spec) if j.get("component_id") is not None}
        joints_out = np.zeros((n_verts, 4), dtype="<u2")
        weights_out = np.zeros((n_verts, 4), dtype="<f4")
        bone_ids = np.array([comp_to_bone.get(int(c), 0) for c in comp_labels], dtype="<u2")
        joints_out[:, 0] = bone_ids
        weights_out[:, 0] = 1.0
        return joints_out, weights_out

    if family == "axial_deformable":
        ax = blueprint["_extra"]["axial"]
        e1, e2, center = ax["e1"], ax["e2"], ax["center"]
        s_nodes = ax["s_nodes"]
        k_bones = len(s_nodes)
        proj1 = (verts - center) @ e1
        step = max(float(s_nodes[1] - s_nodes[0]) if k_bones > 1 else diag, 1e-5)
        sigma = 1.15 * step

        raw_w = np.zeros((n_verts, n_bones), dtype=np.float64)
        for idx in range(k_bones):
            d_s = np.abs(proj1 - s_nodes[idx])
            # Wendland C2 compactly supported radial kernel (or smooth Gaussian tail)
            q = d_s / (1.85 * sigma)
            wend = np.where(q < 1.0, ((1.0 - q) ** 4) * (4.0 * q + 1.0), 0.0)
            raw_w[:, idx] = wend + 1e-8 * np.exp(-0.5 * (d_s / sigma) ** 2)

        # Anchor root strongly at base tip
        base_mask = proj1 <= s_nodes[0] + 0.12 * step
        raw_w[base_mask, 0] += 4.0

        # Smooth Hermite blending onto transverse lateral appendages if present
        name_to_idx = {j["name"]: idx for idx, j in enumerate(joints_spec)}
        for lat in ax["lateral_bones"]:
            l_idx = name_to_idx[lat["name"]]
            proj2 = ((verts - center) @ e2) * lat["sign"]
            s_ok = np.abs(proj1 - lat["s_center"]) <= 1.2 * step
            t_lat = np.clip((proj2 - lat["core_r2"]) / max(0.75 * lat["core_r2"], 1e-5), 0.0, 1.0)
            alpha = (3.0 * t_lat ** 2 - 2.0 * t_lat ** 3) * s_ok.astype(np.float64)
            spine_norm = np.maximum(raw_w.sum(axis=1, keepdims=True), 1e-12)
            raw_w = (1.0 - alpha[:, None]) * (raw_w / spine_norm)
            raw_w[:, l_idx] += alpha

        return _finalize_top4_weights(raw_w)

    if family == "botanical_branching":
        y0 = float(ctx["bbox_min"][1])
        h = max(float(ctx["extents"][1]), 1e-6)
        raw_w = np.zeros((n_verts, n_bones), dtype=np.float64)
        # Identify trunk vs branch indices
        trunk_indices = [i for i, j in enumerate(joints_spec) if j["role"] in ("root", "trunk", "trunk_apex")]
        crown_indices = [i for i, j in enumerate(joints_spec) if j["role"] in ("branch", "canopy_top", "trunk_apex")]
        y_fork = float(joints_spec[trunk_indices[-1]]["head"][1]) if trunk_indices else y0 + 0.45 * h

        for i in range(n_bones):
            a = np.asarray(joints_spec[i]["head"], dtype=np.float64)
            b = np.asarray(joints_spec[i]["tail"], dtype=np.float64)
            d_seg = _point_to_segment_distances(verts, a, b)
            w_b = 1.0 / ((d_seg + 0.035 * diag) ** 2.6)
            if joints_spec[i]["role"] == "branch":
                b_vec = b[[0, 2]] - a[[0, 2]]
                b_norm = float(np.linalg.norm(b_vec))
                if b_norm > 1e-6:
                    b_dir = b_vec / b_norm
                    v_vec = verts[:, [0, 2]] - a[[0, 2]]
                    v_norm = np.maximum(np.linalg.norm(v_vec, axis=1), 1e-6)
                    cos_ang = np.sum(v_vec * b_dir[None, :], axis=1) / v_norm
                    w_b *= 0.35 + 0.65 * np.maximum(0.0, cos_ang)
            raw_w[:, i] = w_b

        # Gate trunk bones below fork and anchor foot to Root_Base
        foot_anchor = verts[:, 1] <= y0 + 0.08 * h
        raw_w[foot_anchor, :] *= 0.05
        raw_w[foot_anchor, 0] += 10.0

        below_fork = verts[:, 1] < y_fork - 0.02 * h
        for i, j in enumerate(joints_spec):
            if j["role"] in ("branch", "canopy_top"):
                raw_w[below_fork, i] = 0.0
        # Above fork, emphasize branches + Trunk_Apex over lower trunk
        above_fork = verts[:, 1] >= y_fork + 0.05 * h
        for i, j in enumerate(joints_spec):
            if j["role"] in ("root", "trunk"):
                fade = np.clip((verts[:, 1] - y_fork) / max(0.18 * h, 1e-5), 0.0, 1.0)
                raw_w[above_fork, i] *= (1.0 - fade[above_fork]) * 0.15

        return _finalize_top4_weights(raw_w)

    # biped_humanoid / quadruped_creature: weld UV-seam duplicates first + C2 smoothstep + Laplacian diffusion
    raw_verts = verts
    weld = _weld_mesh_topology(raw_verts, ctx.get("faces", np.zeros((0, 3), dtype=np.int64)), diag)
    u_verts = weld["u_pos"]
    inv_weld = weld["inv"]
    row_adj = weld["row_adj"]
    l_edge_med = float(weld["l_edge_med"])
    n_weld = len(u_verts)

    y0 = float(ctx["bbox_min"][1])
    h = max(float(ctx["extents"][1]), 1e-6)
    w = max(float(ctx["extents"][0]), 1e-6)
    cx = float(joints_spec[0]["head"][0])
    y_pelvis = float(joints_spec[0]["head"][1])

    lat_ax = 0
    l_ref = next((j for j in joints_spec if j["name"].startswith("L_")), None)
    r_ref = next((j for j in joints_spec if j["name"].startswith("R_")), None)
    if l_ref is not None and r_ref is not None:
        dx_lr = abs(float(l_ref["head"][0]) - float(r_ref["head"][0]))
        dz_lr = abs(float(l_ref["head"][2]) - float(r_ref["head"][2]))
        lat_ax = 0 if dx_lr >= dz_lr else 2
    lat_mid = float(joints_spec[0]["head"][lat_ax])
    lat_span = max(float(ctx["extents"][lat_ax]), 1e-6)

    shoulder_y = y0 + 0.74 * h
    for j in joints_spec:
        if "UpperArm" in j["name"] or "FrontLeg" in j["name"]:
            shoulder_y = float(j["head"][1])
            break

    d_ext = max(float(ctx["extents"][2]), 1e-6)
    cz = float(joints_spec[0]["head"][2])
    is_monobloc = int(ctx.get("n_components", 1)) <= 1
    has_cape_bone = any("Cape" in j["name"] for j in joints_spec)
    has_wing_bone = any("Wing" in j["name"] for j in joints_spec)
    has_hair_bone = any("Hair" in j["name"] for j in joints_spec)
    has_ear_bone = any("Ear" in j["name"] for j in joints_spec)
    has_scarf_bone = any("Scarf" in j["name"] for j in joints_spec)
    has_cloth_hem_bone = any("Cloth_Hem" in j["name"] for j in joints_spec)
    tb_w = u_verts[(u_verts[:, 1] >= y0 + 0.42 * h) & (u_verts[:, 1] <= y0 + 0.78 * h)]
    cp_w = tb_w[np.abs(tb_w[:, 0] - cx) <= 0.25 * w] if len(tb_w) >= 8 else u_verts
    z_cor_w = float(np.percentile(cp_w[:, 2], 30)) if len(cp_w) >= 8 else (cz - 0.12 * d_ext)

    neck_j = next((j for j in joints_spec if j["name"] == "Neck"), None)
    head_j = next((j for j in joints_spec if j["name"] == "Head"), None)
    neck_y = float(neck_j["head"][1]) if neck_j is not None else (shoulder_y + 0.08 * h)
    head_base_y = float(head_j["head"][1]) if head_j is not None else (neck_y + 0.03 * h)
    head_top_y = float(head_j["tail"][1]) if head_j is not None else (y0 + h)
    ear_roots = [float(j["head"][1]) for j in joints_spec if "Ear_01" in j["name"]]
    ear_base_y = float(np.median(ear_roots)) if ear_roots else (head_top_y - 0.04 * h)

    raw_w = np.zeros((n_weld, n_bones), dtype=np.float64)
    for i, j in enumerate(joints_spec):
        a = np.asarray(j["head"], dtype=np.float64)
        b = np.asarray(j["tail"], dtype=np.float64)
        d_seg = _point_to_segment_distances(u_verts, a, b)
        nm = j["name"]

        # Keep Head sigma equal to Neck/Spine so Neck cannot out-vote Head on skull/eyes!
        sigma_base = (0.044 if ("Ear" in nm or "Hair" in nm) else 0.032) * diag
        w_bone = 1.0 / ((d_seg + sigma_base) ** 3.0)

        # C2 smooth lateral side-gate (identical on coincident UV vertices via u_verts)
        if nm.startswith("L_") or nm.endswith("_L"):
            w_bone *= 0.01 + 0.99 * _smoothstep(lat_mid - 0.06 * lat_span, lat_mid + 0.01 * lat_span, u_verts[:, lat_ax])
        elif nm.startswith("R_") or nm.endswith("_R"):
            w_bone *= 0.01 + 0.99 * _smoothstep(lat_mid + 0.06 * lat_span, lat_mid - 0.01 * lat_span, u_verts[:, lat_ax])

        if "Thigh" in nm or "Shin" in nm or "Foot" in nm or "HindLeg" in nm:
            if family == "biped_humanoid":
                w_bone *= 0.01 + 0.99 * _smoothstep(y_pelvis + 0.12 * h, y_pelvis - 0.02 * h, u_verts[:, 1])
                leg_col_max_x = max(abs(float(a[0]) - cx), abs(float(b[0]) - cx)) + 0.11 * w
                far_arm_fade = _smoothstep(leg_col_max_x + 0.04 * w, leg_col_max_x - 0.03 * w, np.abs(u_verts[:, 0] - cx))
                hi_y_fade = _smoothstep(y0 + 0.18 * h, y0 + 0.10 * h, u_verts[:, 1])
                w_bone *= 0.01 + 0.99 * np.maximum(far_arm_fade, hi_y_fade)
                if has_cape_bone and lat_ax == 0:
                    w_bone[(u_verts[:, 1] > y0 + 0.08 * h) & (u_verts[:, 2] < z_cor_w - 0.02 * d_ext)] *= 0.02
        if "UpperArm" in nm or "ForeArm" in nm or "Hand" in nm:
            dist_spine_x = np.abs(u_verts[:, 0] - cx)
            arm_x_start = abs(float(joints_spec[next(k for k, jj in enumerate(joints_spec) if "UpperArm" in jj["name"] and jj["name"][:2] == nm[:2])]["head"][0]) - cx)
            w_bone *= 0.02 + 0.98 * _smoothstep(0.68 * arm_x_start, 0.92 * arm_x_start, dist_spine_x)
            w_bone *= 0.01 + 0.99 * _smoothstep(y0 + 0.08 * h, y0 + 0.16 * h, u_verts[:, 1])
            if (has_cape_bone or has_wing_bone or has_hair_bone) and lat_ax == 0:
                w_bone *= 0.005 + 0.995 * _smoothstep(z_cor_w - 0.03 * d_ext, z_cor_w + 0.02 * d_ext, u_verts[:, 2])
        if "Wing" in nm:
            if family == "quadruped_creature":
                w_bone *= 0.01 + 0.99 * _smoothstep(y_pelvis - 0.05 * h, y_pelvis + 0.02 * h, u_verts[:, 1])
            else:
                w_bone *= 0.005 + 0.995 * _smoothstep(z_cor_w + 0.03 * d_ext, z_cor_w - 0.03 * d_ext, u_verts[:, 2])
                w_bone *= 0.01 + 0.99 * _smoothstep(y_pelvis - 0.04 * h, y_pelvis + 0.04 * h, u_verts[:, 1])
        if "Cape" in nm:
            w_bone *= 0.005 + 0.995 * _smoothstep(z_cor_w + 0.03 * d_ext, z_cor_w - 0.04 * d_ext, u_verts[:, 2])
            w_bone *= 0.01 + 0.99 * _smoothstep(shoulder_y + 0.06 * h, shoulder_y - 0.04 * h, u_verts[:, 1])
            w_bone *= 0.02 + 0.98 * _smoothstep(y0 + 0.04 * h, y0 + 0.10 * h, u_verts[:, 1])
        if "Hair" in nm:
            w_bone *= 0.005 + 0.995 * _smoothstep(cz + 0.02 * d_ext, cz - 0.05 * d_ext, u_verts[:, 2])
            w_bone *= 0.008 + 0.992 * _smoothstep(shoulder_y - 0.12 * h, shoulder_y - 0.02 * h, u_verts[:, 1])
            w_bone *= 0.08 + 0.92 * _smoothstep(neck_y + 0.16 * h, neck_y + 0.04 * h, u_verts[:, 1])
        if "Ear" in nm:
            # Smooth C2 rise from skull crease up into ear lobes (zero discrete mid-ear stair step)
            w_bone *= _smoothstep(ear_base_y - 0.06 * h, ear_base_y + 0.04 * h, u_verts[:, 1])
            if "L_" in nm:
                w_bone *= 0.002 + 0.998 * _smoothstep(lat_mid - 0.02 * lat_span, lat_mid + 0.04 * lat_span, u_verts[:, lat_ax])
            elif "R_" in nm:
                w_bone *= 0.002 + 0.998 * _smoothstep(lat_mid + 0.02 * lat_span, lat_mid - 0.04 * lat_span, u_verts[:, lat_ax])
        if "Scarf" in nm:
            # Constrain scarf smoothly to salient chest flap; protect face & rounded lower belly dome on monobloc shells
            y_sc_lo = min(float(a[1]), float(b[1])) - 0.08 * h
            w_bone *= _smoothstep(y_sc_lo - 0.06 * h, y_sc_lo + 0.04 * h, u_verts[:, 1])
            w_bone *= _smoothstep(neck_y + 0.02 * h, neck_y - 0.06 * h, u_verts[:, 1])
            w_bone *= 0.02 + 0.98 * _smoothstep(0.38 * w, 0.22 * w, np.abs(u_verts[:, 0] - cx))
            if is_monobloc:
                # On a fused single shell, Scarf bone only gently pulls the salient outer scarf tip, fading to 0 on core torso
                rad_s = 0.09 * diag
                w_bone *= _smoothstep(rad_s, 0.02 * diag, d_seg) * 0.65
        if "Cloth_Hem" in nm:
            w_bone *= 0.01 + 0.99 * _smoothstep(shoulder_y - 0.04 * h, shoulder_y - 0.14 * h, u_verts[:, 1])
            w_bone *= 0.01 + 0.99 * _smoothstep(y0 + 0.08 * h, y0 + 0.18 * h, u_verts[:, 1])
            r_xz = np.hypot(u_verts[:, 0] - cx, u_verts[:, 2] - cz)
            r_hem_cut = max(float(np.linalg.norm(b[[0, 2]] - np.array([cx, cz]))), 0.04 * diag) * 0.55
            w_bone *= 0.05 + 0.95 * _smoothstep(r_hem_cut * 0.75, r_hem_cut * 1.15, r_xz)
            if nm.endswith("_L"):
                w_bone *= 0.005 + 0.995 * _smoothstep(lat_mid - 0.03 * lat_span, lat_mid + 0.03 * lat_span, u_verts[:, lat_ax])
            elif nm.endswith("_R"):
                w_bone *= 0.005 + 0.995 * _smoothstep(lat_mid + 0.03 * lat_span, lat_mid - 0.03 * lat_span, u_verts[:, lat_ax])
            elif nm.endswith("_B"):
                w_bone *= 0.01 + 0.99 * _smoothstep(cz + 0.04 * d_ext, cz - 0.04 * d_ext, u_verts[:, 2])
            if is_monobloc:
                w_bone *= 0.55
        if nm in ("Neck", "Head"):
            w_bone *= 0.01 + 0.99 * _smoothstep(shoulder_y - 0.06 * h, shoulder_y + 0.02 * h, u_verts[:, 1])
            if nm == "Neck":
                # Neck fades smoothly into Head above head_base_y so skull, cheeks & eyes belong cleanly to Head
                w_bone *= 0.04 + 0.96 * _smoothstep(head_base_y + 0.07 * h, head_base_y - 0.01 * h, u_verts[:, 1])
            if nm == "Head":
                # Boost Head anatomical dominance on skull band [neck_y .. ear_base_y]
                w_bone *= 1.0 + 0.75 * _smoothstep(neck_y - 0.02 * h, neck_y + 0.05 * h, u_verts[:, 1])
                if has_hair_bone:
                    hair_back = _smoothstep(z_cor_w + 0.02 * d_ext, z_cor_w - 0.04 * d_ext, u_verts[:, 2]) * _smoothstep(neck_y + 0.06 * h, neck_y - 0.02 * h, u_verts[:, 1])
                    w_bone *= 1.0 - 0.85 * hair_back
                if has_ear_bone:
                    # Smooth C2 handoff from Head onto Ears above ear_base_y (eliminates mid-ear step notch!)
                    w_bone *= 1.0 - 0.85 * _smoothstep(ear_base_y, ear_base_y + 0.14 * h, u_verts[:, 1])
        if nm.startswith("Spine_") or nm == "Root_Pelvis":
            # Prevent Spine bones from bleeding upward across the neck onto face/eyes/skull
            w_bone *= 0.02 + 0.98 * _smoothstep(neck_y + 0.06 * h, neck_y - 0.02 * h, u_verts[:, 1])
            if has_cloth_hem_bone:
                r_xz = np.hypot(u_verts[:, 0] - cx, u_verts[:, 2] - cz)
                hem_band_m = (u_verts[:, 1] >= y0 + 0.16 * h) & (u_verts[:, 1] <= y_pelvis + 0.04 * h) & (r_xz >= 0.10 * w)
                w_bone[hem_band_m] *= 0.55
            if has_scarf_bone and not is_monobloc:
                scarf_front_m = (u_verts[:, 1] >= y_pelvis + 0.05 * h) & (u_verts[:, 1] <= neck_y) & (u_verts[:, 2] > cz + 0.12 * d_ext)
                w_bone[scarf_front_m] *= 0.25
        if "Tail" in nm:
            z_pelvis = float(joints_spec[0]["head"][2])
            if lat_ax == 0:
                w_bone *= 0.01 + 0.99 * _smoothstep(z_pelvis + 0.03 * d_ext, z_pelvis - 0.04 * d_ext, u_verts[:, 2])
            tail_y_top = max(float(a[1]), float(b[1])) + 0.10 * h
            w_bone *= 0.02 + 0.98 * _smoothstep(tail_y_top + 0.04 * h, tail_y_top - 0.04 * h, u_verts[:, 1])

        raw_w[:, i] = w_bone

    # Normalize before scale-invariant welded-edge Graph Laplacian diffusion (prevents sharp creases everywhere!)
    w_sum = np.maximum(raw_w.sum(axis=1, keepdims=True), 1e-12)
    raw_w /= w_sum
    if row_adj is not None and l_edge_med < 0.04 * diag:
        # Target geodesic diffusion radius ~ 2.4% of bbox diagonal; scale passes by edge resolution
        n_diff = int(np.clip(round(((0.024 * diag) / max(l_edge_med, 1e-5)) ** 2 * 0.55), 2, 14))
        alpha_d = 0.55
        for _it in range(n_diff):
            raw_w = (1.0 - alpha_d) * raw_w + alpha_d * (row_adj @ raw_w)

    j_weld, w_weld = _finalize_top4_weights(raw_w)
    # Broadcast bit-for-bit identical (JOINTS_0, WEIGHTS_0) across ALL UV-seam duplicates!
    return j_weld[inv_weld], w_weld[inv_weld]


# ---------------------------------------------------------------------------
#  5. glTF 2.0 Skin / Node / Buffer Injection & Strict Verification
# ---------------------------------------------------------------------------

def _inject_skin_into_glb(
    doc: dict[str, Any],
    blob: bytes,
    blueprint: dict[str, Any],
    rig_only: bool = True,
) -> tuple[dict[str, Any], bytes]:
    out = copy.deepcopy(doc)
    binary = bytearray(blob)
    ctx = blueprint["_ctx"]
    joints_spec = blueprint["joints_spec"]

    all_joints_u16, all_weights_f32 = _compute_skin_weights(blueprint)

    # Clear existing skins or animations if rig_only
    out["skins"] = []
    if rig_only:
        out.pop("animations", None)

    nodes = out.setdefault("nodes", [])
    meshes = out.setdefault("meshes", [])
    buffer_views = out.setdefault("bufferViews", [])
    accessors = out.setdefault("accessors", [])

    def _append_buffer(arr: np.ndarray, acc_type: str, component_type: int) -> int:
        pad = (-len(binary)) % 4
        if pad:
            binary.extend(b"\x00" * pad)
        offset = len(binary)
        raw_bytes = np.ascontiguousarray(arr).tobytes()
        binary.extend(raw_bytes)
        bv_idx = len(buffer_views)
        buffer_views.append({
            "buffer": 0,
            "byteOffset": offset,
            "byteLength": len(raw_bytes),
        })
        acc_idx = len(accessors)
        accessors.append({
            "bufferView": bv_idx,
            "componentType": component_type,
            "count": int(len(arr)),
            "type": acc_type,
        })
        return acc_idx

    # Ensure each mesh node has its own mesh entry if a mesh index was instanced across multiple nodes
    used_mesh_by_node: dict[int, int] = {}
    for rec in ctx["prim_records"]:
        n_idx = rec["node_idx"]
        m_idx = rec["mesh_idx"]
        if m_idx in used_mesh_by_node and used_mesh_by_node[m_idx] != n_idx:
            new_m_idx = len(meshes)
            meshes.append(copy.deepcopy(meshes[m_idx]))
            nodes[n_idx]["mesh"] = new_m_idx
            rec["mesh_idx"] = new_m_idx
            used_mesh_by_node[new_m_idx] = n_idx
        else:
            used_mesh_by_node[m_idx] = n_idx

    # Write JOINTS_0 (VEC4 UNSIGNED_SHORT 5123) and WEIGHTS_0 (VEC4 FLOAT 5126) for 100% of primitives
    for rec in ctx["prim_records"]:
        s, c = rec["v_start"], rec["v_count"]
        prim = meshes[rec["mesh_idx"]]["primitives"][rec["prim_idx"]]
        attrs = prim.setdefault("attributes", {})
        j_acc = _append_buffer(all_joints_u16[s : s + c], "VEC4", 5123)
        w_acc = _append_buffer(all_weights_f32[s : s + c], "VEC4", 5126)
        attrs["JOINTS_0"] = j_acc
        attrs["WEIGHTS_0"] = w_acc

    # Build joint nodes with valid TRS (world orientation = I3, translation = head - parent_head)
    joint_name_to_node: dict[str, int] = {}
    joint_node_indices: list[int] = []
    head_by_name = {j["name"]: np.asarray(j["head"], dtype=np.float64) for j in joints_spec}

    for j in joints_spec:
        n_idx = len(nodes)
        head = head_by_name[j["name"]]
        p_name = j.get("parent")
        local_t = head - head_by_name[p_name] if p_name in head_by_name else head
        node_dict: dict[str, Any] = {
            "name": j["name"],
            "translation": [float(x) for x in local_t],
            "rotation": [0.0, 0.0, 0.0, 1.0],
            "scale": [1.0, 1.0, 1.0],
        }
        nodes.append(node_dict)
        joint_name_to_node[j["name"]] = n_idx
        joint_node_indices.append(n_idx)

    root_joint_nodes: list[int] = []
    for j in joints_spec:
        c_idx = joint_name_to_node[j["name"]]
        p_name = j.get("parent")
        if p_name and p_name in joint_name_to_node:
            p_idx = joint_name_to_node[p_name]
            nodes[p_idx].setdefault("children", []).append(c_idx)
        else:
            root_joint_nodes.append(c_idx)

    # Attach root joint node(s) to the active scene
    scene_idx = int(out.get("scene", 0) or 0)
    scenes = out.setdefault("scenes", [{"nodes": []}])
    if scene_idx >= len(scenes):
        scene_idx = 0
        out["scene"] = 0
    scene_nodes = scenes[scene_idx].setdefault("nodes", [])
    for r_idx in root_joint_nodes:
        if r_idx not in scene_nodes:
            scene_nodes.append(r_idx)

    # Compute exact joint world matrices W_j and generate skin(s) with IBM_j = inv(W_j) @ W_mesh
    worlds_all, _ = _node_world_matrices(out)
    joint_world_invs = np.stack([np.linalg.inv(worlds_all[j_idx]) for j_idx in joint_node_indices], axis=0)

    skin_cache: dict[tuple[float, ...], int] = {}
    for n_idx in ctx["mesh_nodes"]:
        w_mesh = worlds_all[n_idx]
        sig = tuple(np.round(w_mesh, 6).ravel().tolist())
        if sig not in skin_cache:
            ibms = np.einsum("jik,kl->jil", joint_world_invs, w_mesh)  # inv(W_j) @ W_mesh
            ibm_col_major = np.ascontiguousarray(ibms.transpose(0, 2, 1).astype("<f4"))
            ibm_acc = _append_buffer(ibm_col_major, "MAT4", 5126)
            skin_idx = len(out["skins"])
            skin_entry: dict[str, Any] = {
                "name": f"AuroraUniversalSkin_{skin_idx}",
                "joints": list(joint_node_indices),
                "inverseBindMatrices": ibm_acc,
            }
            if root_joint_nodes:
                skin_entry["skeleton"] = int(root_joint_nodes[0])
            out["skins"].append(skin_entry)
            skin_cache[sig] = skin_idx
        nodes[n_idx]["skin"] = skin_cache[sig]

    if not out.get("buffers"):
        out["buffers"] = [{}]
    out["buffers"][0]["byteLength"] = len(binary)
    extras = out.setdefault("extras", {})
    extras["aurora_rig"] = {
        "schema": "aurora.universal_rig.v1",
        "rig_only": bool(rig_only),
        "family": blueprint["family"],
        "label_fr": blueprint["label_fr"],
        "bone_count": len(joint_node_indices),
        "detection_basis": blueprint["detection_basis"],
    }
    return out, bytes(binary)


_MOTS_D_UN_NOM = re.compile(r"[A-Z]+(?![a-z])[0-9]*|[A-Z]?[a-z]+[0-9]*|[0-9]+")
_COTE_GAUCHE = frozenset({"l", "left", "gauche"})
_COTE_DROIT = frozenset({"r", "right", "droite", "droit"})


def cote_d_un_os(nom: str) -> int:
    """Côté annoncé par le nom d'un os : -1 gauche, +1 droit, 0 sans côté ou contradictoire.

    Le nom est découpé en mots (séparateurs, changements de casse, chiffres) et le côté n'est lu que sur un
    mot entier. Chercher une sous-chaîne lisait « _l » dans « R_FrontLeg_Lower » et ne voyait aucun côté dans
    « L_UpperArm » : la garde anatomique qui s'appuie sur ce côté ne s'exécutait sur aucun squelette du
    riggeur (audit du 20/11/2026). Toutes les conventions courantes sont ainsi lues de la même façon :
    L_UpperArm, upperarm.L, Hand_R, LeftArm, mixamorig:RightUpLeg, thigh_l. Une lettre collée à un chiffre
    reste un seul mot : « L2 » d'une colonne vertébrale est une vertèbre lombaire, pas un côté.
    """
    mots = {mot.lower() for mot in _MOTS_D_UN_NOM.findall(str(nom or ""))}
    gauche, droit = bool(mots & _COTE_GAUCHE), bool(mots & _COTE_DROIT)
    if gauche == droit:
        return 0
    return -1 if gauche else 1


def verify_gltf_rig(
    glb_path: str | Path,
    *,
    reference_static_glb: str | Path | None = None,
) -> dict[str, Any]:
    """Verify every mathematical and glTF 2.0 invariant of a rigged GLB."""
    path = Path(glb_path)
    errors: list[str] = []
    if not path.is_file():
        return {"ok": False, "errors": [f"file not found: {path}"]}

    try:
        doc, blob = glb_io.load(path)
    except Exception as exc:
        return {"ok": False, "errors": [f"invalid GLB: {exc}"]}

    nodes = doc.get("nodes") or []
    meshes = doc.get("meshes") or []
    skins = doc.get("skins") or []
    accessors = doc.get("accessors") or []

    if not skins:
        errors.append("no skins present in glTF")

    try:
        worlds, parents = _node_world_matrices(doc)
    except Exception as exc:
        return {"ok": False, "errors": [f"node hierarchy error: {exc}"]}

    # Validate TRS quaternions on joint nodes
    all_joint_nodes: set[int] = set()
    for s_idx, skin in enumerate(skins):
        joints = skin.get("joints") or []
        if len(joints) < 2:
            errors.append(f"skin[{s_idx}] has fewer than 2 joints ({len(joints)})")
        for j in joints:
            if not isinstance(j, int) or not (0 <= j < len(nodes)):
                errors.append(f"skin[{s_idx}] invalid joint node index {j}")
                continue
            all_joint_nodes.add(j)
            rot = nodes[j].get("rotation")
            if rot is not None:
                qnorm = float(np.linalg.norm(np.asarray(rot, dtype=np.float64)))
                if not math.isfinite(qnorm) or abs(qnorm - 1.0) > 1e-3:
                    errors.append(f"joint node {j} has non-unit quaternion (norm={qnorm})")

    # Inspect every skinned mesh primitive
    total_verts = 0
    weighted_verts = 0
    max_weight_sum_err = 0.0
    min_weight_val = 1.0
    joints_cts: set[int] = set()
    weights_cts: set[int] = set()
    all_rest_world: list[np.ndarray] = []
    all_skinned_world: list[np.ndarray] = []
    has_uv = False
    has_color0 = False

    mesh_nodes = [
        i for i, n in enumerate(nodes)
        if isinstance(n.get("mesh"), int) and 0 <= int(n["mesh"]) < len(meshes)
    ]
    if not mesh_nodes:
        errors.append("no mesh nodes in GLB")

    for n_idx in mesh_nodes:
        node = nodes[n_idx]
        m_idx = int(node["mesh"])
        skin_idx = node.get("skin")
        if skin_idx is None or not (0 <= int(skin_idx) < len(skins)):
            errors.append(f"mesh node {n_idx} has missing/invalid skin reference")
            continue
        skin = skins[int(skin_idx)]
        skin_joints = skin.get("joints") or []
        ibm_acc_idx = skin.get("inverseBindMatrices")
        if ibm_acc_idx is None or not (0 <= int(ibm_acc_idx) < len(accessors)):
            errors.append(f"skin[{skin_idx}] missing inverseBindMatrices accessor")
            continue
        ibm_acc = accessors[int(ibm_acc_idx)]
        if ibm_acc.get("type") != "MAT4" or int(ibm_acc.get("componentType", 0)) != 5126:
            errors.append(f"skin[{skin_idx}] inverseBindMatrices must be MAT4 FLOAT (5126)")
        ibms = glb_io.accessor(doc, blob, int(ibm_acc_idx)).reshape(-1, 4, 4).transpose(0, 2, 1).astype(np.float64)
        if len(ibms) != len(skin_joints) or not np.isfinite(ibms).all():
            errors.append(f"skin[{skin_idx}] IBM length/finiteness mismatch")
            continue

        joint_mats = np.array([worlds[j] @ ibms[k] for k, j in enumerate(skin_joints)], dtype=np.float64)
        w_mesh = worlds[n_idx]

        for p_idx, prim in enumerate(meshes[m_idx].get("primitives") or []):
            attrs = prim.get("attributes") or {}
            if "POSITION" not in attrs:
                continue
            if "TEXCOORD_0" in attrs:
                has_uv = True
            if "COLOR_0" in attrs:
                has_color0 = True

            pos = glb_io.accessor(doc, blob, int(attrs["POSITION"])).astype(np.float64)
            nv = len(pos)
            total_verts += nv
            if nv == 0:
                continue

            if "JOINTS_0" not in attrs or "WEIGHTS_0" not in attrs:
                errors.append(f"mesh[{m_idx}].prim[{p_idx}] missing JOINTS_0 or WEIGHTS_0")
                continue

            j_acc = accessors[int(attrs["JOINTS_0"])]
            w_acc = accessors[int(attrs["WEIGHTS_0"])]
            j_ct = int(j_acc.get("componentType", 0))
            w_ct = int(w_acc.get("componentType", 0))
            joints_cts.add(j_ct)
            weights_cts.add(w_ct)
            if j_acc.get("type") != "VEC4" or j_ct not in (5121, 5123):
                errors.append(f"mesh[{m_idx}].prim[{p_idx}] invalid JOINTS_0 format ({j_acc.get('type')}, {j_ct})")
            if w_acc.get("type") != "VEC4":
                errors.append(f"mesh[{m_idx}].prim[{p_idx}] invalid WEIGHTS_0 type ({w_acc.get('type')})")

            j_arr = glb_io.accessor(doc, blob, int(attrs["JOINTS_0"])).astype(np.int64)
            w_arr = _read_accessor_decoded(doc, blob, int(attrs["WEIGHTS_0"]))

            if j_arr.min() < 0 or j_arr.max() >= len(skin_joints):
                errors.append(f"mesh[{m_idx}].prim[{p_idx}] JOINTS_0 index out of bounds [0, {len(skin_joints) - 1}]")
                continue
            if not np.isfinite(w_arr).all():
                errors.append(f"mesh[{m_idx}].prim[{p_idx}] WEIGHTS_0 contains non-finite values")
                continue

            min_w_prim = float(w_arr.min())
            min_weight_val = min(min_weight_val, min_w_prim)
            if min_w_prim < -1e-6:
                errors.append(f"mesh[{m_idx}].prim[{p_idx}] negative skin weights ({min_w_prim})")

            w_sums = w_arr.sum(axis=1)
            sum_errs = np.abs(w_sums - 1.0)
            max_weight_sum_err = max(max_weight_sum_err, float(sum_errs.max()))
            valid_verts = int((sum_errs < 1e-5).sum())
            weighted_verts += valid_verts
            if valid_verts != nv:
                errors.append(
                    f"mesh[{m_idx}].prim[{p_idx}] weight sum != 1.0 on {nv - valid_verts}/{nv} vertices (max_err={sum_errs.max():.2e})"
                )

            pos_h = np.c_[pos, np.ones(nv, dtype=np.float64)]
            rest_w = (w_mesh @ pos_h.T).T[:, :3]
            skinned_w = (np.einsum("nvij,nj->nvi", joint_mats[j_arr], pos_h) * w_arr[:, :, None]).sum(axis=1)[:, :3]
            all_rest_world.append(rest_w)
            all_skinned_world.append(skinned_w)

            # Anatomical weight partitioning gate for articulated bilateral characters
            if len(skin_joints) >= 12 and nv >= 500:
                j_names_bruts = [str((nodes[j] or {}).get("name") or "") for j in skin_joints]
                j_names = [bn.lower() for bn in j_names_bruts]

                b_sides = np.array([cote_d_un_os(bn) for bn in j_names_bruts], dtype=np.int8)
                has_arm_bones = any(
                    any(k in bn for k in ("arm", "forearm", "hand", "upperarm", "lowerarm"))
                    for bn in j_names
                )
                if int((b_sides == -1).sum()) >= 2 and int((b_sides == 1).sum()) >= 2 and has_arm_bones:
                    prim_slot = np.argmax(w_arr, axis=1)
                    prim_joint = j_arr[np.arange(nv), prim_slot]
                    counts = np.bincount(prim_joint, minlength=len(skin_joints))
                    min_sig = max(10, int(0.001 * nv))
                    active_primary = int((counts >= min_sig).sum())
                    sorted_shares = np.sort(counts)[::-1] / float(nv)
                    top2_share = float(sorted_shares[:2].sum()) if len(sorted_shares) >= 2 else float(sorted_shares[0])
                    if active_primary < 6:
                        errors.append(
                            f"mesh[{m_idx}].prim[{p_idx}] degenerate skinning: only {active_primary} active primary bones"
                        )
                    if top2_share > 0.72:
                        errors.append(
                            f"mesh[{m_idx}].prim[{p_idx}] degenerate torso/breast monopoly: top-2 bones hold {top2_share:.1%} of vertices"
                        )

                    # Infer world-X sign convention for Left (-1) vs Right (+1) from joint rest positions
                    j_pos_x = np.array([float(worlds[j][0, 3]) for j in skin_joints], dtype=np.float64)
                    mean_x_l = float(j_pos_x[b_sides == -1].mean())
                    mean_x_r = float(j_pos_x[b_sides == 1].mean())
                    r_min = rest_w.min(axis=0)
                    r_max = rest_w.max(axis=0)
                    wx = float(r_max[0] - r_min[0])
                    hy = float(r_max[1] - r_min[1])
                    x_mid = 0.5 * float(r_min[0] + r_max[0])
                    if wx > 1e-4 and abs(mean_x_l - mean_x_r) > 1e-4 * wx:
                        left_is_pos_x = mean_x_l > mean_x_r
                        outer_mask = np.abs(rest_w[:, 0] - x_mid) > 0.18 * wx
                        if int(outer_mask.sum()) >= 50:
                            v_is_left_geom = (rest_w[outer_mask, 0] > x_mid) if left_is_pos_x else (rest_w[outer_mask, 0] < x_mid)
                            v_bone_side = b_sides[prim_joint[outer_mask]]
                            contra = ((v_is_left_geom & (v_bone_side == 1)) | ((~v_is_left_geom) & (v_bone_side == -1)))
                            contra_ratio = float(contra.mean())
                            if contra_ratio > 0.05:
                                errors.append(
                                    f"mesh[{m_idx}].prim[{p_idx}] contralateral L/R weight bleed {contra_ratio:.1%} > 5.0% on outer limbs"
                                )
                            limb_kw = ("arm", "forearm", "hand", "upperarm", "lowerarm", "thigh", "upleg", "shin", "calf", "leg", "foot", "pelvis")
                            for b_i in range(len(skin_joints)):
                                if b_sides[b_i] == 0 or counts[b_i] < max(50, int(0.002 * nv)):
                                    continue
                                if not any(k in j_names[b_i] for k in limb_kw):
                                    continue
                                bx = rest_w[prim_joint == b_i, 0]
                                if b_sides[b_i] == -1:
                                    wrong_b = (bx < x_mid - 0.04 * wx) if left_is_pos_x else (bx > x_mid + 0.04 * wx)
                                else:
                                    wrong_b = (bx > x_mid + 0.04 * wx) if left_is_pos_x else (bx < x_mid - 0.04 * wx)
                                wb_ratio = float(wrong_b.mean())
                                if wb_ratio > 0.08:
                                    errors.append(
                                        f"mesh[{m_idx}].prim[{p_idx}] bone '{j_names[b_i]}' bleeds {wb_ratio:.1%} across sagittal midline"
                                    )
                                    break
                            is_pelvis_or_breast = np.array(
                                [any(k in bn for k in ("pelvis", "hips", "breast")) for bn in j_names],
                                dtype=bool,
                            )
                            arm_band = outer_mask & (rest_w[:, 1] >= r_min[1] + 0.28 * hy) & (rest_w[:, 1] <= r_min[1] + 0.85 * hy)
                            if int(arm_band.sum()) >= 40:
                                pb_ratio = float(is_pelvis_or_breast[prim_joint[arm_band]].mean())
                                if pb_ratio > 0.20:
                                    errors.append(
                                        f"mesh[{m_idx}].prim[{p_idx}] outer arms captured by pelvis/breast ({pb_ratio:.1%} > 20.0%)"
                                    )

    coverage_pct = round(100.0 * weighted_verts / max(total_verts, 1), 4) if total_verts > 0 else 0.0
    if coverage_pct < 100.0:
        errors.append(f"vertex weight coverage {coverage_pct}% < 100.0%")

    max_rest_disp_ratio = 0.0
    if all_rest_world and all_skinned_world:
        rw = np.concatenate(all_rest_world, axis=0)
        sw = np.concatenate(all_skinned_world, axis=0)
        diag = max(float(np.linalg.norm(rw.max(axis=0) - rw.min(axis=0))), 1e-6)
        max_rest_disp_ratio = float(np.linalg.norm(sw - rw, axis=1).max() / diag)
        if max_rest_disp_ratio >= 1e-5:
            errors.append(f"rest displacement ratio {max_rest_disp_ratio:.3e} >= 1e-5")
    else:
        errors.append("no skinned geometry evaluated")

    # Compare against static reference GLB if provided
    ref_dev_ratio = 0.0
    materials_preserved = True
    uvs_preserved = True
    textures_preserved = True
    vertex_colors_preserved = True

    if reference_static_glb and Path(reference_static_glb).is_file():
        try:
            with tempfile.TemporaryDirectory(prefix="aurora_vref_") as ref_td:
                ref_src, _ = _ensure_uncompressed_glb(Path(reference_static_glb), Path(ref_td))
                ref_doc, ref_blob = glb_io.load(ref_src)
                ref_ctx = _extract_geometry_context(ref_doc, ref_blob)
                ref_verts = ref_ctx["verts"]
                ref_diag = max(float(ref_ctx["diagonal"]), 1e-6)
                if all_skinned_world:
                    sw_all = np.concatenate(all_skinned_world, axis=0)
                    if len(sw_all) == len(ref_verts):
                        direct_ratio = float(np.linalg.norm(sw_all - ref_verts, axis=1).max() / ref_diag)
                        if direct_ratio < 1e-4:
                            ref_dev_ratio = direct_ratio
                        else:
                            step_s = max(1, len(sw_all) // 12000)
                            t_ref = cKDTree(ref_verts)
                            d_sr, _ = t_ref.query(sw_all[::step_s], k=1)
                            ref_dev_ratio = float(np.percentile(d_sr, 99) / ref_diag)
                    else:
                        # Surface distance if Blender welded seam vertices (full ref_verts KD-tree avoids grid floor)
                        step_s = max(1, len(sw_all) // 12000)
                        t_ref = cKDTree(ref_verts)
                        d_sr, _ = t_ref.query(sw_all[::step_s], k=1)
                        ref_dev_ratio = float(np.percentile(d_sr, 99) / ref_diag)
                    if ref_dev_ratio >= 5e-3:
                        errors.append(f"reference geometry deviation ratio {ref_dev_ratio:.4e} >= 5e-3")

                if ref_doc.get("materials"):
                    materials_preserved = len(doc.get("materials") or []) >= len(ref_doc["materials"])
                    if not materials_preserved:
                        errors.append("materials were lost during rigging")
                if ref_doc.get("textures"):
                    textures_preserved = len(doc.get("textures") or []) >= len(ref_doc["textures"])
                    if not textures_preserved:
                        errors.append("textures were lost during rigging")
                if ref_doc.get("images"):
                    if len(doc.get("images") or []) < len(ref_doc["images"]):
                        textures_preserved = False
                        errors.append("embedded images were lost during rigging")
                if any(p["has_uv"] for p in ref_ctx["prim_records"]):
                    uvs_preserved = has_uv
                    if not uvs_preserved:
                        errors.append("TEXCOORD_0 UV coordinates were lost during rigging")
                if any(p["has_color0"] for p in ref_ctx["prim_records"]):
                    vertex_colors_preserved = has_color0
                    if not vertex_colors_preserved:
                        errors.append("COLOR_0 vertex colors were lost during rigging")
        except Exception as exc:
            errors.append(f"reference static comparison failed: {exc}")

    bone_count = sum(len(s.get("joints") or []) for s in skins)
    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "skin_count": len(skins),
        "bone_count": bone_count,
        "vertex_count": total_verts,
        "weighted_vertex_count": weighted_verts,
        "vertex_coverage_pct": coverage_pct,
        "max_weight_sum_error": float(max_weight_sum_err),
        "min_weight_value": float(min_weight_val),
        "joints_component_types": sorted(joints_cts),
        "weights_component_types": sorted(weights_cts),
        "max_rest_displacement_ratio": float(max_rest_disp_ratio),
        "reference_deviation_ratio": float(ref_dev_ratio),
        "animations_count": len(doc.get("animations") or []),
        "materials_preserved": bool(materials_preserved),
        "uvs_preserved": bool(uvs_preserved),
        "textures_preserved": bool(textures_preserved),
        "vertex_colors_preserved": bool(vertex_colors_preserved),
    }


def _log_dcc_usage_best_effort(app_id: str, action: str, *, details: dict[str, Any] | None = None, binary_path: str | None = None) -> None:
    try:
        import dcc_bridge_manager  # type: ignore

        fn = getattr(dcc_bridge_manager, "record_dcc_usage", None)
        if callable(fn):
            fn(app_id, action, details=details, binary_path=binary_path)
            return
        for fn_name in ("log_dcc_usage", "record_dcc_event", "record_usage"):
            alt = getattr(dcc_bridge_manager, fn_name, None)
            if callable(alt):
                alt(app_id, action)
                return
    except Exception:
        pass


def _try_blender_rigify_rig_only(
    source_glb: Path,
    target_glb: Path,
    metarig: str,
    reference_static_glb: Path,
    tentatives: list[dict[str, Any]] | None = None,
) -> tuple[bool, dict[str, Any] | None, str]:
    """Essaie MIA (Mixamo, famille humaine) puis Rigify. Chaque tentative laisse son moteur et sa raison dans
    `tentatives` (si fourni), dans l'ordre ; en cas d'échec, la note rendue les donne TOUTES (« moteur : raison »
    séparés par « | »), et non la seule dernière : la raison de MIA était perdue derrière celle de Rigify."""
    if tentatives is None:
        tentatives = []
    try:
        import rigify_autorig  # type: ignore

        blender_bin = rigify_autorig.find_blender()
    except Exception:
        blender_bin = None
    if not blender_bin:
        tentatives.append({"moteur": "blender", "raison": "blender unavailable"})
        return False, None, "blender unavailable"

    _log_dcc_usage_best_effort("blender", "rig_only", details={"metarig": metarig, "source": str(source_glb)}, binary_path=str(blender_bin))
    rigify_script = _HERE / "rigify_autorig.py"
    if not rigify_script.is_file():
        tentatives.append({"moteur": "blender", "raison": "rigify_autorig.py missing"})
        return False, None, "rigify_autorig.py missing"

    base_cmd = [
        sys.executable,
        str(rigify_script),
        "--input",
        str(source_glb),
        "--output",
        str(target_glb),
        "--metarig",
        metarig,
        "--rig-only",
    ]
    attempts: list[tuple[str, list[str]]] = []
    if metarig == "human" and os.environ.get("AURORA_DISABLE_MIA_RIG", "0") != "1":
        attempts.append(("mia_mixamo_blender", base_cmd + ["--use-mia", "--mia-rest-pose", "No"]))
    attempts.append(("blender_rigify", base_cmd))

    def _echec(engine_tag: str, raison: str) -> None:
        tentatives.append({"moteur": engine_tag, "raison": raison})

    run_env = os.environ.copy()
    run_env["MIA_KEEP_ORIGIN"] = "1"

    for engine_tag, cmd in attempts:
        if target_glb.exists():
            try:
                target_glb.unlink()
            except Exception:
                pass
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False, env=run_env)
        except Exception as exc:
            _echec(engine_tag, f"{engine_tag} exception: {exc}")
            continue

        if proc.returncode != 0 or not target_glb.is_file():
            _echec(engine_tag, f"{engine_tag} failed (rc={proc.returncode}): {(proc.stderr or proc.stdout)[-300:]}")
            continue

        if engine_tag == "mia_mixamo_blender":
            try:
                from pbr_cartography import transfer_pbr_from_source_glb  # type: ignore

                transfer_pbr_from_source_glb(str(source_glb), str(target_glb))
            except Exception:
                pass

        # Ensure animations are stripped, material doubleSided/alphaMode flags from source_glb
        # are preserved (Blender's glTF exporter resets doubleSided=True -> False), and extras.aurora_rig is attached
        try:
            src_doc, src_blob = glb_io.load(source_glb)
            src_mats = src_doc.get("materials") or []
            d, b = glb_io.load(target_glb)
            if engine_tag == "mia_mixamo_blender":
                src_ctx = _extract_geometry_context(src_doc, src_blob)
                dst_ctx = _extract_geometry_context(d, b)
                s_diag = float(src_ctx["diagonal"])
                d_diag = float(dst_ctx["diagonal"])
                if s_diag > 1e-6 and d_diag > 1e-6 and len(src_ctx["verts"]) > 0 and len(dst_ctx["verts"]) > 0:
                    s_v = src_ctx["verts"]
                    d_v = dst_ctx["verts"]
                    s_fac = s_diag / d_diag
                    src_mid = 0.5 * (s_v.min(axis=0) + s_v.max(axis=0))
                    s2 = math.sqrt(0.5)
                    cand_quats = [
                        ([0.0, 0.0, 0.0, 1.0], np.eye(3, dtype=np.float64)),
                        ([s2, 0.0, 0.0, s2], np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]], dtype=np.float64)),
                        ([-s2, 0.0, 0.0, s2], np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, -1.0, 0.0]], dtype=np.float64)),
                        ([0.0, 1.0, 0.0, 0.0], np.array([[-1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, -1.0]], dtype=np.float64)),
                    ]
                    t_kdt = cKDTree(s_v[:: max(1, len(s_v) // 8000)])
                    d_sub = d_v[:: max(1, len(d_v) // 4000)]
                    best_q = [0.0, 0.0, 0.0, 1.0]
                    best_t = np.zeros(3, dtype=np.float64)
                    best_err = float("inf")
                    for q_xyzw, r_mat in cand_quats:
                        rv_full = (r_mat @ d_v.T).T
                        rmid = 0.5 * (rv_full.min(axis=0) + rv_full.max(axis=0))
                        t_cand = src_mid - s_fac * rmid
                        rv_sub = s_fac * (r_mat @ d_sub.T).T + t_cand
                        dists, _ = t_kdt.query(rv_sub, k=1)
                        p99 = float(np.percentile(dists, 99))
                        if p99 < best_err:
                            best_err = p99
                            best_q = q_xyzw
                            best_t = t_cand
                    if (
                        best_q != [0.0, 0.0, 0.0, 1.0]
                        or abs(s_fac - 1.0) > 1e-4
                        or float(np.linalg.norm(best_t)) > 1e-4 * s_diag
                    ):
                        nodes_list = d.setdefault("nodes", [])
                        for sc in d.get("scenes") or []:
                            old_roots = list(sc.get("nodes") or [])
                            if old_roots:
                                align_idx = len(nodes_list)
                                nodes_list.append(
                                    {
                                        "name": "AuroraRigOriginAlign",
                                        "rotation": [float(c) for c in best_q],
                                        "scale": [float(s_fac), float(s_fac), float(s_fac)],
                                        "translation": [float(best_t[0]), float(best_t[1]), float(best_t[2])],
                                        "children": old_roots,
                                    }
                                )
                                sc["nodes"] = [align_idx]
            dst_mats = d.get("materials") or []
            for idx_m, dm in enumerate(dst_mats):
                sm = src_mats[idx_m] if idx_m < len(src_mats) else (src_mats[0] if len(src_mats) == 1 else None)
                if isinstance(sm, dict) and isinstance(dm, dict):
                    if "doubleSided" in sm:
                        dm["doubleSided"] = bool(sm["doubleSided"])
                    if "alphaMode" in sm:
                        dm["alphaMode"] = sm["alphaMode"]
                    if "alphaCutoff" in sm:
                        dm["alphaCutoff"] = sm["alphaCutoff"]
                    spbr = sm.get("pbrMetallicRoughness") or {}
                    if isinstance(spbr, dict):
                        dpbr = dm.setdefault("pbrMetallicRoughness", {})
                        for pbr_k in ("metallicFactor", "roughnessFactor", "baseColorFactor"):
                            if pbr_k in spbr:
                                dpbr[pbr_k] = spbr[pbr_k]
            d.pop("animations", None)
            d.setdefault("extras", {})["aurora_rig"] = {
                "schema": "aurora.universal_rig.v1",
                "rig_only": True,
                "family": "quadruped_creature" if metarig == "quadruped" else "biped_humanoid",
                "engine": engine_tag,
            }
            glb_io.save(target_glb, d, b)
        except Exception as exc:
            _echec(engine_tag, f"post-{engine_tag} GLB sanitize failed: {exc}")
            continue

        v_rep = verify_gltf_rig(target_glb, reference_static_glb=reference_static_glb)
        if v_rep.get("ok") and int(v_rep.get("animations_count", 0)) == 0:
            tentatives.append({"moteur": engine_tag, "raison": None})
            return True, v_rep, engine_tag
        _echec(engine_tag, f"{engine_tag} anatomical verification failed: {v_rep.get('errors')}")

    echecs = [t for t in tentatives if t.get("raison")]
    if not echecs:
        return False, None, "rigify_autorig not attempted"
    return False, None, " | ".join(str(t["raison"]) for t in echecs)


def rig_glb_universally(
    input_glb: str | Path,
    output_glb: str | Path,
    *,
    prompt: str = "",
    subject_kind: str = "auto",
    rig_only: bool = True,
    prefer_blender: bool = True,
    reference_static_glb: str | Path | None = None,
) -> dict[str, Any]:
    """Rig any GLB universally across all 4 morpho-topological families with strict glTF 2.0 invariants."""
    in_path = Path(input_glb).resolve()
    out_path = Path(output_glb).resolve()
    ref_path = Path(reference_static_glb).resolve() if reference_static_glb else in_path

    if not in_path.is_file():
        raise FileNotFoundError(f"Input GLB not found: {in_path}")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="aurora_urigger_") as td_str:
        td = Path(td_str)
        work_src, was_decompressed = _ensure_uncompressed_glb(in_path, td)
        if reference_static_glb is None and was_decompressed:
            ref_path = work_src
        doc, blob = glb_io.load(work_src)

        # 1. Reuse existing valid skin if present and passes 100% verification
        if doc.get("skins"):
            probe_existing = td / "probe_existing.glb"
            probe_doc = copy.deepcopy(doc)
            if rig_only:
                probe_doc.pop("animations", None)
            glb_io.save(probe_existing, probe_doc, blob)
            existing_verif = verify_gltf_rig(probe_existing, reference_static_glb=ref_path)
            if existing_verif.get("ok") and (not rig_only or existing_verif.get("animations_count", 0) == 0):
                probe_doc.setdefault("extras", {})["aurora_rig"] = {
                    "schema": "aurora.universal_rig.v1",
                    "rig_only": bool(rig_only),
                    "family": "existing_valid_skin",
                    "label_fr": "existant",
                    "bone_count": int(existing_verif["bone_count"]),
                }
                glb_io.save(out_path, probe_doc, blob)
                final_verif = verify_gltf_rig(out_path, reference_static_glb=ref_path)
                msg = (
                    f"Modèle bien riggé (squelette existant à {final_verif['bone_count']} os, "
                    f"100% des {final_verif['vertex_count']} sommets pondérés, pose de repos intacte) "
                    f"— prêt à être animé dans Blender, Unity, Unreal Engine, Godot ou toute application 3D."
                )
                return {
                    "ok": bool(final_verif["ok"]),
                    "path": str(out_path),
                    "rig_only": bool(rig_only),
                    "family": "existing_valid_skin",
                    "label_fr": "existant",
                    "engine": "existing_skin_preserved",
                    "decompressed": was_decompressed,
                    "user_message_fr": msg,
                    **final_verif,
                }

        # 2. Universal morphological blueprint analysis
        blueprint = infer_morphological_blueprint(doc, blob, prompt=prompt, subject_kind=subject_kind)
        family = blueprint["family"]
        label_fr = blueprint["label_fr"]

        # 3. Blender Rigify attempt for humanoid/quadruped when requested and available
        blender_fallback_note = ""
        blender_attempts: list[dict[str, Any]] = []
        if prefer_blender and family in {"biped_humanoid", "quadruped_creature"}:
            metarig_arg = "quadruped" if family == "quadruped_creature" else "human"
            blender_out = td / "blender_rigged.glb"
            ok_bl, bl_verif, bl_note = _try_blender_rigify_rig_only(work_src, blender_out, metarig_arg, ref_path,
                                                                    tentatives=blender_attempts)
            if ok_bl and bl_verif is not None:
                shutil.copy2(blender_out, out_path)
                final_verif = verify_gltf_rig(out_path, reference_static_glb=ref_path)
                if final_verif.get("ok"):
                    eng_used = bl_note if bl_note in {"mia_mixamo_blender", "blender_rigify"} else "blender_rigify"
                    eng_label = "Mixamo/Blender" if eng_used == "mia_mixamo_blender" else "Blender/Rigify"
                    msg = (
                        f"Modèle bien riggé (squelette {label_fr} {eng_label} à {final_verif['bone_count']} os, "
                        f"100% des {final_verif['vertex_count']} sommets pondérés, pose de repos intacte) "
                        f"— prêt à être animé dans Blender, Unity, Unreal Engine, Godot ou toute application 3D."
                    )
                    return {
                        "ok": True,
                        "path": str(out_path),
                        "rig_only": bool(rig_only),
                        "family": family,
                        "label_fr": label_fr,
                        "engine": eng_used,
                        "decompressed": was_decompressed,
                        "detection_basis": blueprint["detection_basis"],
                        "blender_attempts": blender_attempts,
                        "user_message_fr": msg,
                        **final_verif,
                    }
            blender_fallback_note = bl_note

        # 4. Pure geometric universal skinning injection (100% deterministic & Blender-free)
        out_doc, out_blob = _inject_skin_into_glb(doc, blob, blueprint, rig_only=rig_only)
        glb_io.save(out_path, out_doc, out_blob)
        final_verif = verify_gltf_rig(out_path, reference_static_glb=ref_path)
        if not final_verif.get("ok"):
            raise RuntimeError(f"Universal GLTF rig verification failed: {final_verif.get('errors')}")

        msg = (
            f"Modèle bien riggé (squelette {label_fr} à {final_verif['bone_count']} os, "
            f"100% des {final_verif['vertex_count']} sommets pondérés, pose de repos intacte) "
            f"— prêt à être animé dans Blender, Unity, Unreal Engine, Godot ou toute application 3D."
        )
        return {
            "ok": True,
            "path": str(out_path),
            "rig_only": bool(rig_only),
            "family": family,
            "label_fr": label_fr,
            "engine": "pure_geometric_universal",
            "blender_fallback_note": blender_fallback_note or None,
            "blender_attempts": blender_attempts,
            "decompressed": was_decompressed,
            "detection_basis": blueprint["detection_basis"],
            "joint_names": [j["name"] for j in blueprint["joints_spec"]],
            "user_message_fr": msg,
            **final_verif,
        }


def _offset_material_textures(obj: Any, tex_off: int) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "index" and isinstance(v, int):
                obj[k] = v + tex_off
            else:
                _offset_material_textures(v, tex_off)
    elif isinstance(obj, list):
        for item in obj:
            _offset_material_textures(item, tex_off)


def merge_rigged_glbs(
    rigged_paths: list[str | Path],
    output_glb: str | Path,
    *,
    reference_static_glb: str | Path | None = None,
    rig_only: bool = True,
) -> dict[str, Any]:
    """Assemble N rigged single-character GLBs into one multi-skin glTF 2.0 scene with independent armatures."""
    if not rigged_paths:
        raise ValueError("merge_rigged_glbs requires at least one rigged GLB")
    out_path = Path(output_glb).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if len(rigged_paths) == 1:
        shutil.copy2(rigged_paths[0], out_path)
        return verify_gltf_rig(out_path, reference_static_glb=reference_static_glb)

    merged_bvs: list[dict[str, Any]] = []
    merged_accs: list[dict[str, Any]] = []
    merged_imgs: list[dict[str, Any]] = []
    merged_smps: list[dict[str, Any]] = []
    merged_texs: list[dict[str, Any]] = []
    merged_mats: list[dict[str, Any]] = []
    merged_meshes: list[dict[str, Any]] = []
    merged_skins: list[dict[str, Any]] = []
    merged_nodes: list[dict[str, Any]] = []
    merged_roots: list[int] = []
    ext_used: list[str] = []
    merged_blob = bytearray()

    with tempfile.TemporaryDirectory(prefix="aurora_mrig_") as td_str:
        td = Path(td_str)
        for char_idx, p_raw in enumerate(rigged_paths):
            src_p = Path(p_raw).resolve()
            uncomp_p, _ = _ensure_uncompressed_glb(src_p, td / f"c{char_idx}")
            doc_k, blob_k = glb_io.load(uncomp_p)

            bv_off = len(merged_bvs)
            acc_off = len(merged_accs)
            img_off = len(merged_imgs)
            smp_off = len(merged_smps)
            tex_off = len(merged_texs)
            mat_off = len(merged_mats)
            mesh_off = len(merged_meshes)
            skin_off = len(merged_skins)
            node_off = len(merged_nodes)
            prefix = f"Char{char_idx + 1:02d}_"

            for ext in doc_k.get("extensionsUsed") or []:
                if ext not in ext_used and ext != "EXT_meshopt_compression":
                    ext_used.append(ext)

            for bv in doc_k.get("bufferViews") or []:
                nbv = copy.deepcopy(bv)
                old_off = int(nbv.get("byteOffset", 0) or 0)
                blen = int(nbv.get("byteLength", 0) or 0)
                while len(merged_blob) % 4 != 0:
                    merged_blob.append(0)
                nbv["buffer"] = 0
                nbv["byteOffset"] = len(merged_blob)
                merged_blob.extend(memoryview(blob_k)[old_off:old_off + blen])
                merged_bvs.append(nbv)

            for acc in doc_k.get("accessors") or []:
                nacc = copy.deepcopy(acc)
                if "bufferView" in nacc and nacc["bufferView"] is not None:
                    nacc["bufferView"] = int(nacc["bufferView"]) + bv_off
                if isinstance(nacc.get("sparse"), dict):
                    sp = nacc["sparse"]
                    if isinstance(sp.get("indices"), dict) and "bufferView" in sp["indices"]:
                        sp["indices"]["bufferView"] = int(sp["indices"]["bufferView"]) + bv_off
                    if isinstance(sp.get("values"), dict) and "bufferView" in sp["values"]:
                        sp["values"]["bufferView"] = int(sp["values"]["bufferView"]) + bv_off
                merged_accs.append(nacc)

            for img in doc_k.get("images") or []:
                nimg = copy.deepcopy(img)
                if "bufferView" in nimg and nimg["bufferView"] is not None:
                    nimg["bufferView"] = int(nimg["bufferView"]) + bv_off
                merged_imgs.append(nimg)

            for smp in doc_k.get("samplers") or []:
                merged_smps.append(copy.deepcopy(smp))

            for tex in doc_k.get("textures") or []:
                ntex = copy.deepcopy(tex)
                if "source" in ntex and ntex["source"] is not None:
                    ntex["source"] = int(ntex["source"]) + img_off
                if "sampler" in ntex and ntex["sampler"] is not None:
                    ntex["sampler"] = int(ntex["sampler"]) + smp_off
                merged_texs.append(ntex)

            for mat in doc_k.get("materials") or []:
                nmat = copy.deepcopy(mat)
                _offset_material_textures(nmat, tex_off)
                if "name" in nmat:
                    nmat["name"] = prefix + str(nmat["name"])
                merged_mats.append(nmat)

            for m in doc_k.get("meshes") or []:
                nm = copy.deepcopy(m)
                nm["name"] = prefix + str(nm.get("name") or "mesh")
                for prim in nm.get("primitives") or []:
                    attrs = prim.get("attributes") or {}
                    for ak, av in list(attrs.items()):
                        attrs[ak] = int(av) + acc_off
                    if "indices" in prim and prim["indices"] is not None:
                        prim["indices"] = int(prim["indices"]) + acc_off
                    if "material" in prim and prim["material"] is not None:
                        prim["material"] = int(prim["material"]) + mat_off
                merged_meshes.append(nm)

            for sk in doc_k.get("skins") or []:
                nsk = copy.deepcopy(sk)
                nsk["name"] = prefix + str(nsk.get("name") or "skin")
                if "inverseBindMatrices" in nsk and nsk["inverseBindMatrices"] is not None:
                    nsk["inverseBindMatrices"] = int(nsk["inverseBindMatrices"]) + acc_off
                if "skeleton" in nsk and nsk["skeleton"] is not None:
                    nsk["skeleton"] = int(nsk["skeleton"]) + node_off
                nsk["joints"] = [int(j) + node_off for j in (nsk.get("joints") or [])]
                merged_skins.append(nsk)

            for j_idx, nd in enumerate(doc_k.get("nodes") or []):
                nnd = copy.deepcopy(nd)
                nnd["name"] = prefix + str(nnd.get("name") or f"node_{j_idx}")
                if "children" in nnd and nnd["children"] is not None:
                    nnd["children"] = [int(c) + node_off for c in nnd["children"]]
                if "mesh" in nnd and nnd["mesh"] is not None:
                    nnd["mesh"] = int(nnd["mesh"]) + mesh_off
                if "skin" in nnd and nnd["skin"] is not None:
                    nnd["skin"] = int(nnd["skin"]) + skin_off
                merged_nodes.append(nnd)

            scenes_k = doc_k.get("scenes") or []
            sc_idx_k = int(doc_k.get("scene", 0) or 0)
            if scenes_k and 0 <= sc_idx_k < len(scenes_k):
                roots_k = scenes_k[sc_idx_k].get("nodes") or []
            else:
                all_ch = {c for nd in (doc_k.get("nodes") or []) for c in (nd.get("children") or [])}
                roots_k = [idx_n for idx_n in range(len(doc_k.get("nodes") or [])) if idx_n not in all_ch]
            merged_roots.extend(int(r) + node_off for r in roots_k)

    while len(merged_blob) % 4 != 0:
        merged_blob.append(0)

    merged_doc: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "AuroraIA Universal Multi-Skin Rigger"},
        "scene": 0,
        "scenes": [{"name": "Scene", "nodes": merged_roots}],
        "nodes": merged_nodes,
        "meshes": merged_meshes,
        "skins": merged_skins,
        "accessors": merged_accs,
        "bufferViews": merged_bvs,
        "buffers": [{"byteLength": len(merged_blob)}],
        "extras": {
            "aurora_rig": {
                "schema": "aurora.universal_rig.v1",
                "rig_only": bool(rig_only),
                "multi_character": True,
                "character_count": len(rigged_paths),
            }
        },
    }
    if merged_mats:
        merged_doc["materials"] = merged_mats
    if merged_texs:
        merged_doc["textures"] = merged_texs
    if merged_imgs:
        merged_doc["images"] = merged_imgs
    if merged_smps:
        merged_doc["samplers"] = merged_smps
    if ext_used:
        merged_doc["extensionsUsed"] = ext_used

    glb_io.save(out_path, merged_doc, bytes(merged_blob))
    return verify_gltf_rig(out_path, reference_static_glb=reference_static_glb)


def rig_multi_character_glbs(
    placed_characters: list[dict[str, Any]],
    output_glb: str | Path,
    *,
    sujets_contrat: list[dict[str, Any]] | None = None,
    attribution: list[int] | None = None,
    prompt_fallback: str = "",
    subject_kind: str = "auto",
    rig_only: bool = True,
    prefer_blender: bool = True,
    reference_static_glb: str | Path | None = None,
) -> dict[str, Any]:
    """Rig each placed character GLB independently on its own anatomy, then merge into a multi-skin GLB."""
    out_path = Path(output_glb).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    per_char_reports: list[dict[str, Any]] = []
    rigged_char_paths: list[str] = []
    sujets = list(sujets_contrat or [])
    attr = list(attribution or [])

    for idx_c, item in enumerate(placed_characters):
        src_c = Path(str(item.get("glb") or ""))
        if not src_c.is_file():
            return {"ok": False, "error": f"placed character GLB missing: {src_c}"}
        sujet_idx = attr[idx_c] if idx_c < len(attr) else idx_c
        sujet_info = sujets[sujet_idx] if 0 <= sujet_idx < len(sujets) and isinstance(sujets[sujet_idx], dict) else {}
        nom_s = str(sujet_info.get("nom") or f"personnage_{idx_c + 1}").strip()
        nat_s = str(sujet_info.get("nature_en") or sujet_info.get("nature") or "").strip()
        char_prompt = f"{nom_s} ({nat_s})" if nat_s else (nom_s or prompt_fallback)

        char_rig_out = out_path.parent / f"{out_path.stem}_personnage_{idx_c + 1}.glb"
        rep_c = rig_glb_universally(
            src_c,
            char_rig_out,
            prompt=char_prompt,
            subject_kind=subject_kind,
            rig_only=rig_only,
            prefer_blender=prefer_blender,
            reference_static_glb=src_c,
        )
        if not rep_c.get("ok") or not char_rig_out.is_file():
            return {"ok": False, "error": f"individual character rig {idx_c + 1} failed: {rep_c.get('errors') or rep_c}"}
        rigged_char_paths.append(str(char_rig_out))
        per_char_reports.append({
            "index": idx_c,
            "sujet": sujet_idx,
            "nom": nom_s,
            "rigged_glb": str(char_rig_out),
            "family": rep_c.get("family"),
            "engine": rep_c.get("engine"),
            "bone_count": rep_c.get("bone_count"),
            "vertex_count": rep_c.get("vertex_count"),
        })

    merged_verif = merge_rigged_glbs(
        rigged_char_paths,
        out_path,
        reference_static_glb=reference_static_glb,
        rig_only=rig_only,
    )
    if not merged_verif.get("ok"):
        return {"ok": False, "error": f"merged multi-character rig verification failed: {merged_verif.get('errors')}"}

    families = sorted({str(r.get("family") or "") for r in per_char_reports if r.get("family")})
    engines = sorted({str(r.get("engine") or "") for r in per_char_reports if r.get("engine")})
    msg = (
        f"Modèle multi-personnages bien riggé ({len(rigged_char_paths)} squelettes indépendants "
        f"cumulant {merged_verif['bone_count']} os, 100% des {merged_verif['vertex_count']} sommets pondérés, "
        f"pose de repos intacte) — prêt à être animé dans Blender, Unity, Unreal Engine, Godot ou toute application 3D."
    )
    return {
        "ok": True,
        "path": str(out_path),
        "rig_only": bool(rig_only),
        "multi_character": True,
        "character_count": len(rigged_char_paths),
        "personnages_rigges": per_char_reports,
        "family": families[0] if len(families) == 1 else "multi_character",
        "label_fr": f"{len(rigged_char_paths)} squelettes indépendants",
        "engine": "+".join(engines) if engines else "multi_character",
        "user_message_fr": msg,
        **merged_verif,
    }


# ---------------------------------------------------------------------------
#  6. CLI Entrypoint
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="AuroraIA Universal glTF 2.0 Rigger")
    parser.add_argument("--input", required=True, help="Input static/existing GLB path")
    parser.add_argument("--output", required=True, help="Output rigged GLB path")
    parser.add_argument("--prompt", default="", help="Optional user prompt or subject description")
    parser.add_argument("--subject-kind", default="auto", dest="subject_kind", help="Optional subject kind hint")
    parser.add_argument(
        "--rig-only",
        action=argparse.BooleanOptionalAction,
        default=True,
        dest="rig_only",
        help="Strip temporal animations and export pure rest-pose skin (default: True)",
    )
    parser.add_argument("--no-blender", action="store_true", dest="no_blender", help="Disable Blender Rigify path and use pure geometric rigger")
    args = parser.parse_args()

    try:
        res = rig_glb_universally(
            args.input,
            args.output,
            prompt=args.prompt,
            subject_kind=args.subject_kind,
            rig_only=bool(args.rig_only),
            prefer_blender=not bool(args.no_blender),
        )
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
