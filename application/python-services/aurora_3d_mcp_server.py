#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Aurora 3D Studio MCP Server (stdio JSON-RPC 2.0 + in-process HTTP bridge).

Expose 9 outils MCP unifiés pour la chaîne 3D complète d'AuroraIA :
  1. plan_3d_strategy               — Planification stratégique 3D (procédural/CAD/TRELLIS)
  2. generate_procedural_or_cad_3d  — Génération procédurale / CAO paramétrique
  3. compose_multi_entity_scene     — Résolution spatiale & composition scène glTF multi-entités
  4. rig_glb_universal              — Rigging squelettique universel glTF 2.0
  5. animate_glb_multiphysics       — Animation multiphysique sur maillage / rig glTF
  6. render_f3d_multiview           — Rendu OpenGL PBR f3d 4 vues + contrôle anti-blowout #FFFFFF
  7. inspect_3d_quality_full        — Audit qualité 3D complet (`aurora_3d_mcp`)
  8. dcc_discover_and_manage        — Découverte, ponts, install/uninstall & traçabilité DCC
  9. dcc_execute_bridge             — Exécution unifiée CLI / HTTP / éphémère via DCCBridgeManager
"""
from __future__ import annotations

import contextlib
import importlib
import importlib.util
import inspect
import io
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Callable

SERVER_NAME = "aurora-3d-studio"
SERVER_VERSION = "1.0.0"
SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")
DEFAULT_PROTOCOL_VERSION = "2025-06-18"

_SERVICES_DIR = Path(__file__).resolve().parent
_APP_DIR = _SERVICES_DIR.parent
_REPO_ROOT = _APP_DIR.parent

for _p in (str(_SERVICES_DIR), str(_REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


# ---------------------------------------------------------------------------
#  JSON & Lazy Import Utilities
# ---------------------------------------------------------------------------

def _json_safe(value: Any) -> Any:
    """Recursively convert arbitrary objects (Path, numpy scalars, arrays) to strict JSON."""
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_safe(v) for v in value]
    item_fn = getattr(value, "item", None)
    if callable(item_fn):
        try:
            return _json_safe(item_fn())
        except Exception:
            pass
    tolist_fn = getattr(value, "tolist", None)
    if callable(tolist_fn):
        try:
            return _json_safe(tolist_fn())
        except Exception:
            pass
    return str(value)


def _ensure_sys_paths() -> None:
    for p in (str(_SERVICES_DIR), str(_REPO_ROOT)):
        if p not in sys.path:
            sys.path.insert(0, p)


def _import_service(module_name: str, *, attr: str | None = None) -> tuple[Any | None, str | None]:
    """Tolerant lazy import so the MCP server stays healthy while neighbor modules evolve."""
    _ensure_sys_paths()
    try:
        mod = importlib.import_module(module_name)
    except (ImportError, ModuleNotFoundError, SyntaxError, OSError) as exc:
        return None, f"Module '{module_name}' indisponible : {exc}"
    if attr is not None:
        fn = getattr(mod, attr, None)
        if fn is None:
            return None, f"Symbole '{module_name}.{attr}' indisponible"
        return fn, None
    return mod, None


def _call_with_signature(fn: Callable[..., Any], candidate_kwargs: dict[str, Any], *positional_args: Any) -> Any:
    """Bind arguments safely against any neighbor module function signature."""
    sig = inspect.signature(fn)
    params = sig.parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    pos_only_or_norm = [
        name
        for name, p in params.items()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]

    args: list[Any] = []
    bound_names: set[str] = set()
    for idx, val in enumerate(positional_args):
        if idx < len(pos_only_or_norm):
            args.append(val)
            bound_names.add(pos_only_or_norm[idx])

    kwargs: dict[str, Any] = {}
    for k, v in candidate_kwargs.items():
        if v is None or k in bound_names:
            continue
        if has_var_kw or (k in params and params[k].kind != inspect.Parameter.POSITIONAL_ONLY):
            kwargs[k] = v
    return fn(*args, **kwargs)


def _resolve_workspace(workspace: str | Path | None = None) -> Path:
    if workspace:
        p = Path(workspace).expanduser().resolve()
        if p.is_dir():
            return p
    env_ws = os.environ.get("AURORA_WORKSPACE")
    if env_ws:
        p = Path(env_ws).expanduser().resolve()
        if p.is_dir():
            return p
    return _REPO_ROOT


def _default_output_path(filename: str, *, project_name: str = "studio_mcp") -> Path:
    try:
        from aurora_output_paths import get_module_output_dir
        out_dir = Path(get_module_output_dir("3d", project_name=project_name, create=True))
    except Exception:
        out_dir = (_APP_DIR / "output" / "3d" / project_name).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir / filename


def _find_f3d_binary() -> Path | None:
    candidates: list[Path] = []
    env_bin = os.environ.get("AURORA_F3D_BIN")
    if env_bin:
        candidates.append(Path(env_bin).expanduser())
    candidates.append(Path("/home/juan/.local/bin/f3d"))
    candidates.append(Path.home() / ".local" / "bin" / "f3d")
    which_bin = shutil.which("f3d")
    if which_bin:
        candidates.append(Path(which_bin))
    for cand in candidates:
        try:
            if cand.is_file() and os.access(cand, os.X_OK):
                return cand
        except OSError:
            continue
    return None


def _normalize_tool_dict(raw: Any, *, tool: str) -> dict[str, Any]:
    if isinstance(raw, dict):
        out = dict(raw)
        out.setdefault("ok", not bool(out.get("error")))
        return _json_safe(out)
    return {"ok": True, "tool": tool, "result": _json_safe(raw)}


# ---------------------------------------------------------------------------
#  Tool 1..3 — Strategy Planner, Procedural/CAD & Multi-Entity Composition
# ---------------------------------------------------------------------------

def _tool_plan_3d_strategy(
    *,
    prompt: str = "",
    contrat: dict[str, Any] | None = None,
    animation_mode: str | None = None,
    reference_images: list[str] | None = None,
    style_profile: dict[str, Any] | None = None,
    available_engines: dict[str, bool] | None = None,
    style: str | None = None,
    target_engine: str | None = None,
    mode: str | None = None,
    constraints: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
    workspace: str | None = None,
) -> dict[str, Any]:
    clean_prompt = str(prompt or "").strip()
    if not clean_prompt:
        return {"ok": False, "error": "Le paramètre 'prompt' est requis."}
    fn, err = _import_service("three_d_strategy_planner", attr="plan_3d_strategy")
    if err or fn is None:
        return {"ok": False, "error": err or "three_d_strategy_planner.plan_3d_strategy indisponible", "dependency_missing": "three_d_strategy_planner"}
    try:
        opts = dict(options) if isinstance(options, dict) else {}
        eff_anim_mode = str(animation_mode or mode or opts.get("animation_mode") or "auto")
        eff_style_prof = (
            style_profile
            or ({"style_id": style.strip()} if isinstance(style, str) and style.strip() else None)
            or opts.get("style_profile")
        )
        eff_contrat = contrat if contrat is not None else opts.get("contrat")
        eff_refs = reference_images if reference_images is not None else opts.get("reference_images")
        eff_engines = available_engines if available_engines is not None else opts.get("available_engines")

        res = fn(
            clean_prompt,
            eff_contrat,
            animation_mode=eff_anim_mode,
            reference_images=eff_refs,
            style_profile=eff_style_prof,
            available_engines=eff_engines,
        )
        return _normalize_tool_dict(res, tool="plan_3d_strategy")
    except Exception as exc:
        return {"ok": False, "error": f"plan_3d_strategy a échoué : {exc}"}


def _tool_generate_procedural_or_cad_3d(
    *,
    prompt: str = "",
    entity_spec: dict[str, Any] | None = None,
    output_path: str | None = None,
    engine: str | None = None,
    format: str | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    clean_prompt = str(prompt or "").strip()
    if not clean_prompt and not (isinstance(entity_spec, dict) and entity_spec):
        return {"ok": False, "error": "Le paramètre 'prompt' ou 'entity_spec' est requis."}
    mod, err = _import_service("three_d_strategy_planner")
    if err or mod is None:
        return {
            "ok": False,
            "error": err or "Module three_d_strategy_planner indisponible",
            "dependency_missing": "three_d_strategy_planner",
        }
    gen_fn = getattr(mod, "generate_procedural_or_cad_entity", None)
    plan_fn = getattr(mod, "plan_3d_strategy", None)
    if gen_fn is None:
        return {
            "ok": False,
            "error": "three_d_strategy_planner.generate_procedural_or_cad_entity indisponible",
            "dependency_missing": "three_d_strategy_planner",
        }
    ext = f".{str(format).lstrip('.').lower()}" if format else ".glb"
    resolved_out = str(Path(output_path).expanduser().resolve()) if output_path else str(_default_output_path(f"procedural_entity{ext}"))
    Path(resolved_out).parent.mkdir(parents=True, exist_ok=True)
    try:
        if isinstance(entity_spec, dict):
            spec_dict: dict[str, Any] = dict(entity_spec)
        elif clean_prompt:
            spec_dict = {"prompt": clean_prompt}
            if plan_fn is not None:
                plan_res = plan_fn(clean_prompt)
                plan_entities = plan_res.get("entities") if isinstance(plan_res, dict) else None
                if isinstance(plan_entities, list) and plan_entities and isinstance(plan_entities[0], dict):
                    spec_dict = dict(plan_entities[0])
        else:
            spec_dict = {}

        if clean_prompt:
            spec_dict["prompt"] = clean_prompt
            spec_dict.setdefault("label", clean_prompt)
        if engine:
            spec_dict["engine"] = engine
        if isinstance(params, dict) and params:
            spec_dict.update(params)

        res = gen_fn(spec_dict, resolved_out)
        out = _normalize_tool_dict(res, tool="generate_procedural_or_cad_3d")
        out.setdefault("output_path", out.get("glb_path") or resolved_out)
        return out
    except Exception as exc:
        return {"ok": False, "error": f"generate_procedural_or_cad_3d a échoué : {exc}"}


def _tool_compose_multi_entity_scene(
    *,
    prompt: str = "",
    entities: list[dict[str, Any]] | None = None,
    layout: str | dict[str, Any] | list[dict[str, Any]] | None = None,
    relation_hint: str | None = None,
    output_glb: str | None = None,
    scene_bounds: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not entities and not layout and not str(prompt or "").strip():
        return {"ok": False, "error": "Fournissez au moins 'entities', 'layout' ou 'prompt'."}
    mod, err = _import_service("three_d_strategy_planner")
    if err or mod is None:
        return {"ok": False, "error": err or "Module three_d_strategy_planner indisponible", "dependency_missing": "three_d_strategy_planner"}

    solve_fn = getattr(mod, "solve_scene_layout", None)
    compose_fn = getattr(mod, "compose_multi_entity_gltf_scene", None)
    if compose_fn is None:
        return {"ok": False, "error": "three_d_strategy_planner.compose_multi_entity_gltf_scene indisponible", "dependency_missing": "three_d_strategy_planner"}

    resolved_out = str(Path(output_glb).expanduser().resolve()) if output_glb else str(_default_output_path("multi_entity_scene.glb"))
    Path(resolved_out).parent.mkdir(parents=True, exist_ok=True)
    opts = dict(options) if isinstance(options, dict) else {}

    try:
        raw_entities: list[dict[str, Any]] = []
        if isinstance(entities, list) and entities:
            raw_entities = [e for e in entities if isinstance(e, dict)]
        elif isinstance(layout, list) and layout:
            raw_entities = [e for e in layout if isinstance(e, dict)]
        elif isinstance(layout, dict):
            if isinstance(layout.get("entities"), list):
                raw_entities = [e for e in layout["entities"] if isinstance(e, dict)]
            elif isinstance(layout.get("placements"), list):
                raw_entities = [e for e in layout["placements"] if isinstance(e, dict)]

        if not raw_entities:
            return {"ok": False, "error": "Aucune entité avec fichier GLB fournie dans 'entities' ou 'layout'."}

        norm_entities: list[dict[str, Any]] = []
        for idx, raw_item in enumerate(raw_entities):
            norm_item = dict(raw_item)
            glb_val = norm_item.get("glb_path") or norm_item.get("path") or norm_item.get("glb")
            if not glb_val:
                return {"ok": False, "error": f"Entité #{idx} sans 'glb_path', 'path' ou 'glb'."}
            norm_item["glb_path"] = str(Path(str(glb_val)).expanduser().resolve())
            norm_entities.append(norm_item)

        layout_rel = (
            layout.strip()
            if isinstance(layout, str) and layout.strip()
            else (str(layout.get("relation_hint") or "auto") if isinstance(layout, dict) else "auto")
        )
        eff_relation = str(relation_hint or opts.get("relation_hint") or layout_rel or "auto").strip() or "auto"

        if isinstance(layout, list) and not entities and all("translation" in it and "scale" in it for it in norm_entities):
            placed = norm_entities
        elif solve_fn is not None:
            placed = solve_fn(norm_entities, relation_hint=eff_relation)
        else:
            placed = norm_entities

        res = compose_fn(placed, resolved_out)
        out = _normalize_tool_dict(res, tool="compose_multi_entity_scene")
        out.setdefault("output_glb", out.get("glb_path") or resolved_out)
        out["relation_hint"] = eff_relation
        out["placed_entities"] = _json_safe(placed)
        return out
    except Exception as exc:
        return {"ok": False, "error": f"compose_multi_entity_scene a échoué : {exc}"}


# ---------------------------------------------------------------------------
#  Tool 4 & 5 — Universal Rigging & Multiphysics Animation
# ---------------------------------------------------------------------------

def _tool_rig_glb_universal(
    *,
    input_glb: str = "",
    output_glb: str | None = None,
    prompt: str = "",
    subject_kind: str = "auto",
    rig_only: bool = True,
    prefer_blender: bool = True,
    reference_static_glb: str | None = None,
) -> dict[str, Any]:
    raw_in = str(input_glb or "").strip()
    if not raw_in:
        return {"ok": False, "error": "Le paramètre 'input_glb' est requis."}
    in_path = Path(raw_in).expanduser().resolve()
    if not in_path.is_file():
        return {"ok": False, "error": f"Fichier GLB introuvable : {in_path}"}

    if output_glb:
        out_path = Path(output_glb).expanduser().resolve()
    else:
        out_path = in_path.with_name(f"{in_path.stem}_rigged{in_path.suffix or '.glb'}")

    fn, err = _import_service("universal_gltf_rigger", attr="rig_glb_universally")
    if err or fn is None:
        return {"ok": False, "error": err or "universal_gltf_rigger.rig_glb_universally indisponible", "dependency_missing": "universal_gltf_rigger"}

    try:
        ref_path = Path(reference_static_glb).expanduser().resolve() if reference_static_glb else in_path
        res = fn(
            in_path,
            out_path,
            prompt=str(prompt or ""),
            subject_kind=str(subject_kind or "auto"),
            rig_only=bool(rig_only),
            prefer_blender=bool(prefer_blender),
            reference_static_glb=ref_path,
        )
        return _normalize_tool_dict(res, tool="rig_glb_universal")
    except Exception as exc:
        return {"ok": False, "error": f"rig_glb_universal a échoué : {exc}"}


def _tool_animate_glb_multiphysics(
    *,
    input_glb: str = "",
    output_glb: str | None = None,
    prompt: str = "",
    solvers: list[str] | None = None,
    duration: float | None = None,
    duration_seconds: float | None = None,
    motion_kind: str | None = None,
    subject_kind: str | None = None,
    fps: int | None = None,
    interpolation: str | None = None,
    choreography: str | None = None,
    loop: bool | None = None,
    physics_params: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    raw_in = str(input_glb or "").strip()
    if not raw_in:
        return {"ok": False, "error": "Le paramètre 'input_glb' est requis."}
    in_path = Path(raw_in).expanduser().resolve()
    if not in_path.is_file():
        return {"ok": False, "error": f"Fichier GLB introuvable : {in_path}"}

    out_path = (
        Path(output_glb).expanduser().resolve()
        if output_glb
        else in_path.with_name(f"{in_path.stem}_animated{in_path.suffix or '.glb'}")
    )

    fn, err = _import_service("aurora_gltf_animator", attr="animate_glb_multiphysics")
    if err or fn is None:
        return {
            "ok": False,
            "error": err or "aurora_gltf_animator.animate_glb_multiphysics indisponible",
            "dependency_missing": "aurora_gltf_animator",
        }
    try:
        opts = dict(options) if isinstance(options, dict) else {}
        eff_duration = float(duration or duration_seconds or opts.get("duration") or opts.get("duration_seconds") or 2.8)
        eff_solvers = solvers or ([motion_kind] if motion_kind else None) or opts.get("solvers")
        if isinstance(eff_solvers, str):
            eff_solvers = [eff_solvers]
        eff_fps = int(fps or opts.get("fps") or 24)
        eff_interp = str(interpolation or opts.get("interpolation") or "CUBICSPLINE")
        eff_choreo = str(choreography or opts.get("choreography") or "auto")

        res = fn(
            in_path,
            out_path,
            prompt=str(prompt or ""),
            solvers=eff_solvers,
            duration=eff_duration,
            fps=eff_fps,
            interpolation=eff_interp,
            choreography=eff_choreo,
        )
        out = _normalize_tool_dict(res, tool="animate_glb_multiphysics")
        out.setdefault("input_glb", str(in_path))
        out.setdefault("output_glb", out.get("glb_path") or str(out_path))
        return out
    except Exception as exc:
        return {"ok": False, "error": f"animate_glb_multiphysics a échoué : {exc}"}


# ---------------------------------------------------------------------------
#  Tool 6 — Deterministic f3d 4-View OpenGL PBR Render + Anti-Blowout Metric
# ---------------------------------------------------------------------------

def _analyze_f3d_png(
    png_path: Path,
    *,
    max_white_blowout_ratio: float,
    min_silhouette_coverage: float,
) -> dict[str, Any]:
    import numpy as np
    from PIL import Image

    if not png_path.is_file():
        return {
            "exists": False,
            "path": str(png_path),
            "fg_pixels": 0,
            "silhouette_coverage_ratio": 0.0,
            "white_blowout_ratio": 1.0,
            "relief_gradient": 0.0,
            "chromatic_std": 0.0,
            "horiz_to_vert_grad_isotropy": 0.0,
            "anti_blowout_passed": False,
            "silhouette_passed": False,
        }

    with Image.open(png_path) as im:
        arr = np.asarray(im.convert("RGB"), dtype=np.float64)
    h, w = arr.shape[:2]
    total_pixels = max(1, h * w)

    # Corner background median matches f3d solid bg-color=(0.11, 0.12, 0.16)
    corner_patch = np.concatenate(
        [
            arr[:16, :16, :].reshape(-1, 3),
            arr[-16:, -16:, :].reshape(-1, 3),
            arr[:16, -16:, :].reshape(-1, 3),
            arr[-16:, :16, :].reshape(-1, 3),
        ],
        axis=0,
    )
    bg_rgb = np.median(corner_patch, axis=0)
    dist_bg = np.linalg.norm(arr - bg_rgb[None, None, :], axis=2)
    fg_mask = dist_bg > 14.0
    fg_count = int(np.sum(fg_mask))
    silhouette_coverage = float(fg_count) / float(total_pixels)

    if fg_count < 100:
        return {
            "exists": True,
            "path": str(png_path),
            "resolution": [w, h],
            "fg_pixels": fg_count,
            "silhouette_coverage_ratio": round(silhouette_coverage, 6),
            "white_blowout_ratio": 1.0,
            "relief_gradient": 0.0,
            "chromatic_std": 0.0,
            "horiz_to_vert_grad_isotropy": 0.0,
            "anti_blowout_passed": False,
            "silhouette_passed": False,
        }

    fg_pixels = arr[fg_mask]
    pure_white = (fg_pixels[:, 0] >= 253.0) & (fg_pixels[:, 1] >= 253.0) & (fg_pixels[:, 2] >= 253.0)
    white_blowout_ratio = float(np.mean(pure_white))

    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    gx = np.abs(lum[:, 2:] - lum[:, :-2])[1:-1, :]
    gy = np.abs(lum[2:, :] - lum[:-2, :])[:, 1:-1]
    grad_mag = np.hypot(gx, gy)
    fg_inner = fg_mask[1:-1, 1:-1]
    relief_gradient = float(np.sqrt(np.mean(grad_mag[fg_inner] ** 2))) if np.any(fg_inner) else 0.0

    eroded = (
        fg_mask[3:-3, 3:-3]
        & fg_mask[:-6, 3:-3]
        & fg_mask[6:, 3:-3]
        & fg_mask[3:-3, :-6]
        & fg_mask[3:-3, 6:]
    )
    if int(np.sum(eroded)) >= 100:
        gx_in = gx[2:-2, 2:-2][eroded]
        gy_in = gy[2:-2, 2:-2][eroded]
        rms_gx = float(np.sqrt(np.mean(gx_in ** 2)))
        rms_gy = float(np.sqrt(np.mean(gy_in ** 2)))
        grad_isotropy = min(rms_gx, rms_gy) / max(rms_gx, rms_gy, 1e-6)
    else:
        grad_isotropy = 0.0

    chromatic_std = float(np.mean(np.std(fg_pixels, axis=0)))
    anti_blowout_ok = white_blowout_ratio <= max_white_blowout_ratio
    silhouette_ok = (fg_count >= 100) and (silhouette_coverage >= min_silhouette_coverage)

    return {
        "exists": True,
        "path": str(png_path),
        "resolution": [w, h],
        "fg_pixels": fg_count,
        "silhouette_coverage_ratio": round(silhouette_coverage, 6),
        "white_blowout_ratio": round(white_blowout_ratio, 6),
        "relief_gradient": round(relief_gradient, 4),
        "chromatic_std": round(chromatic_std, 3),
        "horiz_to_vert_grad_isotropy": round(grad_isotropy, 4),
        "anti_blowout_passed": bool(anti_blowout_ok),
        "silhouette_passed": bool(silhouette_ok),
    }


def _tool_render_f3d_multiview(
    *,
    glb_path: str = "",
    path: str | None = None,
    output_dir: str | None = None,
    resolution: list[int] | str | None = None,
    max_white_blowout_ratio: float = 0.02,
    min_silhouette_coverage: float = 0.005,
    camera_elevation: float = -0.24,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    raw_glb = str(glb_path or path or "").strip()
    if not raw_glb:
        return {"ok": False, "error": "Le paramètre 'glb_path' est requis."}
    model_path = Path(raw_glb).expanduser().resolve()
    if not model_path.is_file():
        return {"ok": False, "error": f"Fichier GLB introuvable : {model_path}"}

    f3d_bin = _find_f3d_binary()
    if f3d_bin is None:
        return {"ok": False, "error": "Binaire 'f3d' introuvable (/home/juan/.local/bin/f3d ou PATH)."}

    if isinstance(resolution, (list, tuple)) and len(resolution) == 2:
        res_w = max(128, min(4096, int(resolution[0])))
        res_h = max(128, min(4096, int(resolution[1])))
    elif isinstance(resolution, str) and "," in resolution:
        parts = resolution.split(",", 1)
        res_w = max(128, min(4096, int(parts[0].strip())))
        res_h = max(128, min(4096, int(parts[1].strip())))
    else:
        res_w, res_h = 900, 900
    res_flag = f"--resolution={res_w},{res_h}"

    if output_dir:
        views_dir = Path(output_dir).expanduser().resolve()
    else:
        parent_candidate = model_path.parent / f"{model_path.stem}_f3d_views"
        try:
            parent_candidate.mkdir(parents=True, exist_ok=True)
            views_dir = parent_candidate
        except OSError:
            views_dir = _default_output_path(f"{model_path.stem}_f3d_views", project_name="f3d_multiview")
    views_dir.mkdir(parents=True, exist_ok=True)

    elev = float(camera_elevation)
    cardinal_views = (
        ("face", f"0,{elev},-1"),
        ("dos", f"0,{elev},1"),
        ("gauche", f"1,{elev},0"),
        ("droite", f"-1,{elev},0"),
    )

    views_out: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for view_name, cam_dir in cardinal_views:
        out_png = views_dir / f"{view_name}.png"
        proc = subprocess.run(
            [
                str(f3d_bin),
                str(model_path),
                f"--output={out_png}",
                res_flag,
                f"--camera-direction={cam_dir}",
                "--up=+Y",
                "--ambient-occlusion=true",
                "--anti-aliasing=true",
                "--tone-mapping=true",
                "--bg-color=0.11,0.12,0.16",
                "--filename=false",
                "--axis=false",
                "--grid=false",
            ],
            capture_output=True,
            text=True,
            timeout=max(5.0, min(120.0, float(timeout_seconds))),
            check=False,
        )
        if proc.returncode != 0 and not out_png.is_file():
            err_msg = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[:300]
            errors.append(f"{view_name}: {err_msg}")
        metrics = _analyze_f3d_png(
            out_png,
            max_white_blowout_ratio=float(max_white_blowout_ratio),
            min_silhouette_coverage=float(min_silhouette_coverage),
        )
        metrics["camera_direction"] = cam_dir
        metrics["returncode"] = proc.returncode
        views_out[view_name] = metrics

    all_exist = all(v["exists"] for v in views_out.values())
    max_blowout = max((float(v["white_blowout_ratio"]) for v in views_out.values()), default=1.0)
    min_cov = min((float(v["silhouette_coverage_ratio"]) for v in views_out.values()), default=0.0)
    min_fg = min((int(v["fg_pixels"]) for v in views_out.values()), default=0)
    anti_blowout_passed = all(v["anti_blowout_passed"] for v in views_out.values())
    silhouette_passed = all(v["silhouette_passed"] for v in views_out.values())
    overall_ok = bool(all_exist and anti_blowout_passed and silhouette_passed)

    return _json_safe({
        "ok": overall_ok,
        "glb_path": str(model_path),
        "f3d_binary": str(f3d_bin),
        "output_dir": str(views_dir),
        "resolution": [res_w, res_h],
        "all_views_exist": all_exist,
        "anti_blowout_passed": anti_blowout_passed,
        "silhouette_passed": silhouette_passed,
        "max_white_blowout_ratio": round(max_blowout, 6),
        "min_silhouette_coverage_ratio": round(min_cov, 6),
        "min_fg_pixels": min_fg,
        "views": views_out,
        "errors": errors,
    })


# ---------------------------------------------------------------------------
#  Tool 7 — Full 3D Quality Inspection (aurora_3d_mcp)
# ---------------------------------------------------------------------------

def _tool_inspect_3d_quality_full(
    *,
    path: str = "",
    glb_path: str | None = None,
    expected_kind: str = "generic",
    checks: list[str] | None = None,
) -> dict[str, Any]:
    raw_path = str(path or glb_path or "").strip()
    if not raw_path:
        return {"ok": False, "error": "Le paramètre 'path' est requis."}
    target = Path(raw_path).expanduser().resolve()
    if not target.is_file():
        return {"ok": False, "error": f"Fichier 3D introuvable : {target}"}

    mod, err = _import_service("aurora_3d_mcp")
    if err or mod is None:
        return {"ok": False, "error": err or "Module aurora_3d_mcp indisponible", "dependency_missing": "aurora_3d_mcp"}

    t_summarize = getattr(mod, "t_summarize_quality", None)
    t_geom = getattr(mod, "t_inspect_geometry", None)
    t_motion = getattr(mod, "t_inspect_motion", None)
    t_comp = getattr(mod, "t_inspect_components", None)
    if t_summarize is None:
        return {"ok": False, "error": "aurora_3d_mcp.t_summarize_quality indisponible"}

    kind = str(expected_kind or "generic").strip() or "generic"
    requested = {str(c).strip().lower() for c in (checks or []) if str(c).strip()}

    try:
        if not requested or "summary" in requested or len(requested) > 1:
            summary = t_summarize(str(target), kind)
            out = dict(summary) if isinstance(summary, dict) else {"ok": True, "summary": summary}
            if t_geom is not None and not isinstance(out.get("geometry"), dict):
                out["geometry"] = t_geom(str(target))
            if t_motion is not None and not isinstance(out.get("motion"), dict):
                out["motion"] = t_motion(str(target))
            if t_comp is not None and not isinstance(out.get("components"), dict):
                out["components"] = t_comp(str(target))
            sub_oks = [
                out[k].get("ok", True)
                for k in ("geometry", "motion", "components")
                if isinstance(out.get(k), dict)
            ]
            if sub_oks and not all(sub_oks):
                out["ok"] = False
            return _json_safe(out)

        single = next(iter(requested))
        if single == "geometry" and t_geom is not None:
            return _json_safe(t_geom(str(target)))
        if single == "motion" and t_motion is not None:
            return _json_safe(t_motion(str(target)))
        if single == "components" and t_comp is not None:
            return _json_safe(t_comp(str(target)))
        return _json_safe(t_summarize(str(target), kind))
    except Exception as exc:
        return {"ok": False, "error": f"inspect_3d_quality_full a échoué : {exc}"}


# ---------------------------------------------------------------------------
#  Tool 8 & 9 — DCC Bridge Discovery, Lifecycle & Unified Execution
# ---------------------------------------------------------------------------

def _build_dcc_manager(
    *,
    workspace: str | Path | None = None,
    apps_root: str | Path | None = None,
    bin_dir: str | Path | None = None,
    audit_log_path: str | Path | None = None,
) -> tuple[Any | None, str | None]:
    cls, err = _import_service("dcc_bridge_manager", attr="DCCBridgeManager")
    if err or cls is None:
        return None, err or "dcc_bridge_manager.DCCBridgeManager indisponible"
    ws = _resolve_workspace(workspace)
    return cls(workspace=ws, apps_root=apps_root, bin_dir=bin_dir, audit_log_path=audit_log_path), None


def _tool_dcc_discover_and_manage(
    *,
    action: str = "discover_all",
    app_id: str | None = None,
    app_ids: list[str] | None = None,
    fast: bool = True,
    record_audit: bool = False,
    mission_id: str | None = None,
    project_path: str | None = None,
    port: int | None = None,
    connector_only: bool = False,
    purge_connector: bool = True,
    archive_url: str | None = None,
    archive_path: str | None = None,
    expected_sha256: str | None = None,
    version: str | None = None,
    force: bool = False,
    since_ts: float | None = None,
    launch_live: bool = False,
    workspace: str | None = None,
    apps_root: str | None = None,
    bin_dir: str | None = None,
    audit_log_path: str | None = None,
) -> dict[str, Any]:
    mgr, err = _build_dcc_manager(
        workspace=workspace,
        apps_root=apps_root,
        bin_dir=bin_dir,
        audit_log_path=audit_log_path,
    )
    if err or mgr is None:
        return {"ok": False, "error": err or "DCCBridgeManager indisponible", "dependency_missing": "dcc_bridge_manager"}

    act = str(action or "discover_all").strip().lower()
    try:
        if act in {"discover_all", "discover", "status"}:
            apps = mgr.discover_all(
                app_ids=app_ids,
                fast=bool(fast),
                record_audit=bool(record_audit),
                mission_id=mission_id,
            )
            summary = mgr.runtime_summary(fast=True)
            return _json_safe({
                "ok": True,
                "action": "discover_all",
                "apps": apps,
                "discovered_count": sum(1 for a in apps if a.get("installed")),
                "summary": summary,
            })

        if act in {"inspect", "inspect_app"}:
            if not app_id:
                return {"ok": False, "error": "Le paramètre 'app_id' est requis pour inspect_app."}
            return _json_safe({"ok": True, "action": "inspect_app", "app": mgr.inspect_app(app_id, fast=bool(fast))})

        if act in {"install", "install_app"}:
            if not app_id:
                return {"ok": False, "error": "Le paramètre 'app_id' est requis pour install_app."}
            res = mgr.install_app(
                app_id,
                connector_only=bool(connector_only),
                project_path=project_path,
                archive_url=archive_url,
                archive_path=archive_path,
                expected_sha256=expected_sha256,
                version=version,
                force=bool(force),
                mission_id=mission_id,
            )
            return _normalize_tool_dict(res, tool="dcc_discover_and_manage")

        if act in {"uninstall", "uninstall_app"}:
            if not app_id:
                return {"ok": False, "error": "Le paramètre 'app_id' est requis pour uninstall_app."}
            res = mgr.uninstall_app(app_id, purge_connector=bool(purge_connector), mission_id=mission_id)
            return _normalize_tool_dict(res, tool="dcc_discover_and_manage")

        if act in {"deploy_bridge", "deploy_connector"}:
            if not app_id:
                return {"ok": False, "error": "Le paramètre 'app_id' est requis pour deploy_bridge."}
            deploy_fn = getattr(mgr, "deploy_bridge", None) or mgr.deploy_connector
            res = deploy_fn(app_id, project_path=project_path, port=port, mission_id=mission_id)
            return _normalize_tool_dict(res, tool="dcc_discover_and_manage")

        if act in {"connect", "connect_app"}:
            if not app_id:
                return {"ok": False, "error": "Le paramètre 'app_id' est requis pour connect_app."}
            res = mgr.connect_app(
                app_id,
                project_path=project_path,
                port=port,
                launch_live=bool(launch_live),
                mission_id=mission_id,
            )
            return _normalize_tool_dict(res, tool="dcc_discover_and_manage")

        if act in {"verify_audit_chain", "verify_audit", "audit"}:
            chain = mgr.verify_audit_chain()
            return _json_safe({"ok": bool(chain.get("valid", True)), "action": "verify_audit_chain", **chain})

        if act in {"format_user_traceability_summary", "traceability", "traceability_summary", "summary"}:
            summary = mgr.format_user_traceability_summary(mission_id=mission_id, since_ts=since_ts)
            return _json_safe({"ok": True, "action": "format_user_traceability_summary", **summary})

        return {"ok": False, "error": f"Action DCC inconnue : {action}"}
    except Exception as exc:
        return {"ok": False, "error": f"dcc_discover_and_manage ({act}) a échoué : {exc}"}


def _tool_dcc_execute_bridge(
    *,
    app_id: str = "",
    task: str = "health",
    payload: dict[str, Any] | None = None,
    project_path: str | None = None,
    input_path: str | None = None,
    output_path: str | None = None,
    ephemeral: bool = False,
    keep_installed: bool = False,
    install_kwargs: dict[str, Any] | None = None,
    timeout_seconds: float = 300.0,
    mission_id: str | None = None,
    workspace: str | None = None,
    apps_root: str | None = None,
    bin_dir: str | None = None,
    audit_log_path: str | None = None,
) -> dict[str, Any]:
    clean_app = str(app_id or "").strip()
    if not clean_app:
        return {"ok": False, "error": "Le paramètre 'app_id' est requis."}
    mgr, err = _build_dcc_manager(
        workspace=workspace,
        apps_root=apps_root,
        bin_dir=bin_dir,
        audit_log_path=audit_log_path,
    )
    if err or mgr is None:
        return {"ok": False, "error": err or "DCCBridgeManager indisponible", "dependency_missing": "dcc_bridge_manager"}
    try:
        res = mgr.execute_task(
            clean_app,
            str(task or "health"),
            payload=payload,
            project_path=project_path,
            input_path=input_path,
            output_path=output_path,
            ephemeral=bool(ephemeral),
            keep_installed=bool(keep_installed),
            install_kwargs=install_kwargs,
            timeout_seconds=float(timeout_seconds),
            mission_id=mission_id,
        )
        return _normalize_tool_dict(res, tool="dcc_execute_bridge")
    except Exception as exc:
        return {"ok": False, "error": f"dcc_execute_bridge a échoué : {exc}"}


# ---------------------------------------------------------------------------
#  MCP Catalog: 9 Strict Tools, 3 Resources, 1 Workflow Prompt
# ---------------------------------------------------------------------------

TOOLS_CATALOG: list[dict[str, Any]] = [
    {
        "name": "plan_3d_strategy",
        "description": "Planifie la stratégie de génération 3D optimale (procédural, CAO paramétrique, TRELLIS.2 ou scène multi-entités) à partir du prompt.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "prompt": {"type": "string", "description": "Description complète de l'objet ou scène 3D à générer."},
                "contrat": {"type": "object", "description": "Contrat structuré optionnel aurora.lecture-demande.v2."},
                "animation_mode": {"type": "string", "description": "Mode d'animation (auto, on, off)."},
                "reference_images": {"type": "array", "items": {"type": "string"}, "description": "Chemins d'images de référence optionnelles."},
                "style_profile": {"type": "object", "description": "Profil stylistique structuré issu de universal_style_engine."},
                "available_engines": {"type": "object", "description": "Carte des moteurs disponibles ({moteur: bool})."},
                "style": {"type": "string", "description": "Famille stylistique souhaitée (realiste, cartoon_2d_flat, anime_cel, voxel, cad, etc.)."},
                "target_engine": {"type": "string", "description": "Moteur cible optionnel (aurora, blender, unity, unreal, godot, fusion360)."},
                "mode": {"type": "string", "description": "Alias d'animation_mode (auto, on, off, cad, procedural, trellis, multi_entity)."},
                "constraints": {"type": "object", "description": "Contraintes dimensionnelles, polybudget, articulation ou matériaux."},
                "options": {"type": "object", "description": "Options additionnelles passées au planificateur."},
                "workspace": {"type": "string", "description": "Racine de workspace optionnelle."},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "generate_procedural_or_cad_3d",
        "description": "Génère une entité 3D procédurale ou CAO paramétrique exacte (.glb, .step, .stl) via `three_d_strategy_planner.generate_procedural_or_cad_entity`.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "prompt": {"type": "string", "description": "Description de la pièce mécanique, architecture ou entité procédurale (optionnel si entity_spec est fourni)."},
                "entity_spec": {"type": "object", "description": "Spécification structurée (ex: procedural_kind, label, params) issue de `plan_3d_strategy`."},
                "output_path": {"type": "string", "description": "Chemin de sortie cible (.glb, .step, .stl)."},
                "engine": {"type": "string", "description": "Solveur cible (auto, cad, procedural, freecad, openscad, blender)."},
                "format": {"type": "string", "description": "Format de sortie souhaité (glb, step, stl, obj)."},
                "params": {"type": "object", "description": "Paramètres géométriques explicites (cotes, rayons, épaisseurs)."},
            },
        },
    },
    {
        "name": "compose_multi_entity_scene",
        "description": "Résout le placement spatial sans collision (`solve_scene_layout`) et compose une scène glTF 2.0 multi-entités (`compose_multi_entity_gltf_scene`).",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "prompt": {"type": "string", "description": "Description globale de la scène multi-personnages ou multi-objets."},
                "entities": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "Liste des entités (glb_path/path/glb, rôles, dimensions, ancrages).",
                },
                "layout": {
                    "type": ["string", "object", "array"],
                    "description": "Relation spatiale (string) ou plan/placements optionnels (object ou array).",
                },
                "relation_hint": {"type": "string", "description": "Contrainte spatiale explicite (auto, side_by_side, face_to_face, stacked, etc.)."},
                "output_glb": {"type": "string", "description": "Chemin cible du fichier .glb composé."},
                "scene_bounds": {"type": "object", "description": "Bornes de la scène [x, y, z] optionnelles."},
                "options": {"type": "object", "description": "Options additionnelles pour le solveur et le compositeur glTF."},
            },
        },
    },
    {
        "name": "rig_glb_universal",
        "description": "Injecte un squelette glTF 2.0 complet (skins, joints, JOINTS_0, WEIGHTS_0 normalisés) adapté à toute famille morphologique via `universal_gltf_rigger.rig_glb_universally`.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "input_glb": {"type": "string", "description": "Chemin du fichier .glb d'entrée à rigger."},
                "output_glb": {"type": "string", "description": "Chemin du fichier .glb riggé de sortie (défaut: *_rigged.glb)."},
                "prompt": {"type": "string", "description": "Contexte sémantique du sujet pour affiner l'anatomie du squelette."},
                "subject_kind": {"type": "string", "description": "Type de sujet (auto, humanoid, creature, quadruped, vehicle, mechanical, tree, generic)."},
                "rig_only": {"type": "boolean", "description": "Ne produire que le squelette sans animation si true (défaut: true)."},
                "prefer_blender": {"type": "boolean", "description": "Autoriser Blender pour le binding squelettique si disponible (défaut: true)."},
                "reference_static_glb": {"type": "string", "description": "GLB statique de référence pour vérifier l'intégrité de la pose de repos."},
            },
            "required": ["input_glb"],
        },
    },
    {
        "name": "animate_glb_multiphysics",
        "description": "Génère une animation glTF 2.0 multiphysique et cinématique via `aurora_gltf_animator.animate_glb_multiphysics`.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "input_glb": {"type": "string", "description": "Chemin du fichier .glb d'entrée (riggé ou multi-pièces)."},
                "output_glb": {"type": "string", "description": "Chemin du fichier .glb animé de sortie (défaut: *_animated.glb)."},
                "prompt": {"type": "string", "description": "Description de l'action ou physique attendue."},
                "solvers": {"type": "array", "items": {"type": "string"}, "description": "Solveurs multiphysiques explicites (skeletal, morph, particles, mechanics, choreography)."},
                "duration": {"type": "number", "minimum": 0.1, "description": "Durée du clip en secondes (défaut: 2.8)."},
                "duration_seconds": {"type": "number", "minimum": 0.1, "description": "Alias de duration en secondes."},
                "motion_kind": {"type": "string", "description": "Alias optionnel mappé vers solvers si fourni."},
                "subject_kind": {"type": "string", "description": "Famille du sujet (auto, humanoid, quadruped, vehicle, generic)."},
                "fps": {"type": "integer", "minimum": 1, "description": "Fréquence d'échantillonnage (défaut: 24)."},
                "interpolation": {"type": "string", "description": "Mode d'interpolation glTF (CUBICSPLINE, LINEAR, STEP)."},
                "choreography": {"type": "string", "description": "Mode de chorégraphie multi-entités (défaut: auto)."},
                "loop": {"type": "boolean", "description": "Bouclage continu de l'animation."},
                "physics_params": {"type": "object", "description": "Paramètres physiques (gravité, raideur, amortissement, vent)."},
                "options": {"type": "object", "description": "Options additionnelles passées à l'animateur."},
            },
            "required": ["input_glb"],
        },
    },
    {
        "name": "render_f3d_multiview",
        "description": "Rend un .glb en 4 vues cardinales (face, dos, gauche, droite) via OpenGL PBR `f3d` avec métriques déterministes anti-blowout #FFFFFF et couverture de silhouette.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "glb_path": {"type": "string", "description": "Chemin du fichier .glb à rendre sous f3d."},
                "path": {"type": "string", "description": "Alias optionnel de glb_path."},
                "output_dir": {"type": "string", "description": "Dossier de destination pour face.png, dos.png, gauche.png et droite.png."},
                "resolution": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "minItems": 2,
                    "maxItems": 2,
                    "description": "Résolution [largeur, hauteur] en pixels (défaut: [900, 900]).",
                },
                "max_white_blowout_ratio": {"type": "number", "minimum": 0.0, "maximum": 1.0, "description": "Seuil max de pixels saturés #FFFFFF (>=253) dans la silhouette (défaut: 0.02)."},
                "min_silhouette_coverage": {"type": "number", "minimum": 0.0, "maximum": 1.0, "description": "Couverture minimale de la silhouette sur chaque vue (défaut: 0.005)."},
                "camera_elevation": {"type": "number", "description": "Composante Y de direction caméra f3d (défaut: -0.24)."},
                "timeout_seconds": {"type": "number", "minimum": 1.0, "description": "Timeout par vue en secondes (défaut: 30)."},
            },
            "required": ["glb_path"],
        },
    },
    {
        "name": "inspect_3d_quality_full",
        "description": "Exécute l'audit 3D complet (`aurora_3d_mcp`: `t_summarize_quality`, `t_inspect_geometry`, `t_inspect_motion`, `t_inspect_components`) sur un maillage .glb.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "path": {"type": "string", "description": "Chemin du fichier .glb à inspecter."},
                "glb_path": {"type": "string", "description": "Alias optionnel de path."},
                "expected_kind": {"type": "string", "description": "Famille attendue (generic, character, humanoid, creature, quadruped, pc_tower, case, vehicle, sphere)."},
                "checks": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Sous-ensemble optionnel (summary, geometry, motion, components).",
                },
            },
            "required": ["path"],
        },
    },
    {
        "name": "dcc_discover_and_manage",
        "description": "Pilote la découverte multi-OS, l'installation/désinstallation en espace utilisateur, le déploiement de ponts DCC, la vérification SHA-256 et la traçabilité utilisateur via `DCCBridgeManager`.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "discover_all",
                        "inspect_app",
                        "install_app",
                        "uninstall_app",
                        "deploy_bridge",
                        "deploy_connector",
                        "connect_app",
                        "verify_audit_chain",
                        "format_user_traceability_summary",
                    ],
                    "description": "Opération DCC à exécuter.",
                },
                "app_id": {"type": "string", "description": "Identifiant DCC (blender, unity, unreal, fusion360, freecad, openscad, godot, houdini, maya, cinema4d, krita, ...)."},
                "app_ids": {"type": "array", "items": {"type": "string"}, "description": "Liste filtrée d'identifiants DCC pour discover_all."},
                "fast": {"type": "boolean", "description": "Mode rapide sans sondage réseau complet."},
                "record_audit": {"type": "boolean", "description": "Journaliser la découverte dans dcc_audit.jsonl."},
                "mission_id": {"type": "string", "description": "Identifiant de mission pour filtrer/tracer l'audit."},
                "project_path": {"type": "string", "description": "Chemin du projet cible (Unity/Unreal/Godot/Fusion)."},
                "port": {"type": "integer", "description": "Port TCP/HTTP explicite pour le pont live."},
                "connector_only": {"type": "boolean", "description": "Ne déployer que le connecteur lors d'install_app."},
                "purge_connector": {"type": "boolean", "description": "Supprimer aussi les connecteurs lors d'uninstall_app (défaut: true)."},
                "archive_url": {"type": "string", "description": "URL d'archive portable à installer."},
                "archive_path": {"type": "string", "description": "Chemin d'archive locale à installer."},
                "expected_sha256": {"type": "string", "description": "Empreinte SHA-256 attendue de l'archive."},
                "version": {"type": "string", "description": "Version attendue."},
                "force": {"type": "boolean", "description": "Forcer la réinstallation."},
                "since_ts": {"type": "number", "description": "Horodatage Unix minimal pour format_user_traceability_summary."},
                "launch_live": {"type": "boolean", "description": "Lancer le serveur live Blender lors de connect_app."},
                "workspace": {"type": "string", "description": "Workspace cible optionnel."},
                "apps_root": {"type": "string", "description": "Répertoire racine d'installation isolée user-space optionnel."},
                "bin_dir": {"type": "string", "description": "Répertoire de liens symboliques binaires optionnel."},
                "audit_log_path": {"type": "string", "description": "Chemin explicite du journal d'audit SHA-256 optionnel."},
            },
            "required": ["action"],
        },
    },
    {
        "name": "dcc_execute_bridge",
        "description": "Exécute une tâche sur une application DCC / moteur 3D via `DCCBridgeManager.execute_task` (pont live HTTP, CLI headless, connecteur ou cycle éphémère).",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "app_id": {"type": "string", "description": "Identifiant de l'application DCC cible."},
                "task": {"type": "string", "description": "Nom de la tâche ou action à exécuter (défaut: health)."},
                "payload": {"type": "object", "description": "Paramètres JSON de la tâche."},
                "project_path": {"type": "string", "description": "Dossier projet cible optionnel."},
                "input_path": {"type": "string", "description": "Fichier 3D d'entrée."},
                "output_path": {"type": "string", "description": "Fichier 3D de sortie."},
                "ephemeral": {"type": "boolean", "description": "Installer à la volée si absent puis désinstaller ensuite."},
                "keep_installed": {"type": "boolean", "description": "Conserver l'application installée après exécution éphémère."},
                "install_kwargs": {"type": "object", "description": "Arguments d'installation si ephemeral=true."},
                "timeout_seconds": {"type": "number", "minimum": 1.0, "description": "Timeout d'exécution en secondes."},
                "mission_id": {"type": "string", "description": "Identifiant de mission pour la traçabilité."},
                "workspace": {"type": "string", "description": "Workspace cible optionnel."},
                "apps_root": {"type": "string", "description": "Répertoire racine d'installation isolée user-space optionnel."},
                "bin_dir": {"type": "string", "description": "Répertoire de liens symboliques binaires optionnel."},
                "audit_log_path": {"type": "string", "description": "Chemin explicite du journal d'audit SHA-256 optionnel."},
            },
            "required": ["app_id"],
        },
    },
]

_TOOL_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    "plan_3d_strategy": _tool_plan_3d_strategy,
    "generate_procedural_or_cad_3d": _tool_generate_procedural_or_cad_3d,
    "compose_multi_entity_scene": _tool_compose_multi_entity_scene,
    "rig_glb_universal": _tool_rig_glb_universal,
    "animate_glb_multiphysics": _tool_animate_glb_multiphysics,
    "render_f3d_multiview": _tool_render_f3d_multiview,
    "inspect_3d_quality_full": _tool_inspect_3d_quality_full,
    "dcc_discover_and_manage": _tool_dcc_discover_and_manage,
    "dcc_execute_bridge": _tool_dcc_execute_bridge,
}

RESOURCES_CATALOG: list[dict[str, Any]] = [
    {
        "uri": "aurora://3d/capabilities",
        "name": "studio_3d_capabilities",
        "description": "Inventaire live des outils MCP 3D Studio, modules python-services disponibles et binaires f3d/Blender détectés.",
        "mimeType": "application/json",
    },
    {
        "uri": "aurora://3d/dcc-apps",
        "name": "dcc_bridge_apps_catalog",
        "description": "État temps réel du catalogue DCC/Moteurs 3D (Blender, Unity, Unreal, Fusion 360, FreeCAD, OpenSCAD, Godot, etc.).",
        "mimeType": "application/json",
    },
    {
        "uri": "aurora://3d/animation-solvers",
        "name": "animation_and_rigging_solvers",
        "description": "Découverte dynamique des solveurs de rigging, cinématique articulée et animation multiphysique disponibles.",
        "mimeType": "application/json",
    },
]

PROMPTS_CATALOG: list[dict[str, Any]] = [
    {
        "name": "3d-complex-scene-workflow",
        "description": "Workflow structuré Aurora 3D Studio pour planifier, générer/composer, rigger, animer, rendre sous f3d et auditer une scène 3D complexe.",
        "arguments": [
            {"name": "prompt", "description": "Demande utilisateur de création/modification 3D.", "required": True},
            {"name": "target_engine", "description": "Moteur cible optionnel (aurora, blender, unity, unreal, godot).", "required": False},
            {"name": "style", "description": "Style visuel souhaité.", "required": False},
            {"name": "output_format", "description": "Format final (glb, fbx, usd, step).", "required": False},
        ],
    }
]


def _read_resource(uri: str, *, workspace: str | Path | None = None) -> dict[str, Any]:
    _ensure_sys_paths()
    if uri == "aurora://3d/capabilities":
        module_names = (
            "three_d_strategy_planner",
            "universal_gltf_rigger",
            "aurora_gltf_animator",
            "aurora_3d_mcp",
            "dcc_bridge_manager",
            "blender_locator",
        )
        modules_status = {
            name: (importlib.util.find_spec(name) is not None)
            for name in module_names
        }
        f3d_bin = _find_f3d_binary()
        blender_bin: str | None = None
        bl_mod, _ = _import_service("blender_locator")
        if bl_mod is not None and hasattr(bl_mod, "find_blender"):
            try:
                blender_bin = bl_mod.find_blender()
            except Exception:
                blender_bin = None
        return _json_safe({
            "server": {"name": SERVER_NAME, "version": SERVER_VERSION, "protocols": list(SUPPORTED_PROTOCOL_VERSIONS)},
            "tools": [t["name"] for t in TOOLS_CATALOG],
            "modules_available": modules_status,
            "f3d_binary": str(f3d_bin) if f3d_bin else None,
            "blender_binary": blender_bin,
        })

    if uri == "aurora://3d/dcc-apps":
        mgr, err = _build_dcc_manager(workspace=workspace)
        if err or mgr is None:
            return {"ok": False, "error": err or "DCCBridgeManager indisponible"}
        apps = mgr.discover_all(fast=True, record_audit=False)
        return _json_safe({
            "ok": True,
            "summary": mgr.runtime_summary(fast=True),
            "apps": apps,
        })

    if uri == "aurora://3d/animation-solvers":
        solver_candidates = (
            "universal_gltf_rigger",
            "aurora_gltf_animator",
            "articulated_motion",
            "semantic_animation",
            "motion_intent_classifier",
            "motion_intent_baker",
            "rigify_autorig",
            "mia_mocap_retarget",
            "sculpted_water_animator",
        )
        solvers: dict[str, Any] = {}
        for name in solver_candidates:
            spec = importlib.util.find_spec(name)
            entry: dict[str, Any] = {"present_on_disk": spec is not None, "importable": False, "entrypoints": []}
            if spec is not None:
                mod, imp_err = _import_service(name)
                if mod is not None:
                    entry["importable"] = True
                    entry["entrypoints"] = sorted(
                        fn_name
                        for fn_name, obj in inspect.getmembers(mod, inspect.isfunction)
                        if not fn_name.startswith("_") and getattr(obj, "__module__", "") == mod.__name__
                    )[:20]
                elif imp_err:
                    entry["error"] = imp_err
            solvers[name] = entry
        return _json_safe({"ok": True, "solvers": solvers})

    raise ValueError(f"Unknown resource URI: {uri}")


def _get_prompt(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    if name != "3d-complex-scene-workflow":
        raise ValueError(f"Unknown prompt: {name}")
    args = arguments or {}
    user_prompt = str(args.get("prompt") or "").strip()
    if not user_prompt:
        raise ValueError("Prompt argument 'prompt' is required and must be non-empty")
    target_engine = str(args.get("target_engine") or "aurora").strip()
    style = str(args.get("style") or "auto").strip()
    output_format = str(args.get("output_format") or "glb").strip()

    workflow_text = (
        "Exécute le workflow Aurora 3D Studio en respectant cet ordre vérifiable :\n"
        f"1. `plan_3d_strategy(prompt={json.dumps(user_prompt, ensure_ascii=False)}, style={json.dumps(style)}, target_engine={json.dumps(target_engine)})`.\n"
        "2. Selon le plan : `generate_procedural_or_cad_3d` (CAO/procédural) et/ou `compose_multi_entity_scene` (multi-entités sans collision).\n"
        "3. `rig_glb_universal` pour injecter un squelette glTF 2.0 complet si le modèle doit s'articuler.\n"
        "4. `animate_glb_multiphysics` si une cinématique ou dynamique physique est demandée.\n"
        "5. `render_f3d_multiview` (4 vues OpenGL PBR face/dos/gauche/droite, contrôle blowout #FFFFFF et silhouette).\n"
        "6. `inspect_3d_quality_full` pour vérifier maillage, UV, anatomie, mouvement et sous-pièces.\n"
        f"7. Si intégration moteur requise (`{target_engine}`, format `{output_format}`), utiliser `dcc_discover_and_manage` et `dcc_execute_bridge`."
    )
    return {
        "description": "Workflow structuré Aurora 3D Studio",
        "messages": [
            {
                "role": "user",
                "content": {
                    "type": "text",
                    "text": workflow_text,
                },
            }
        ],
    }


def _rpc_error(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err_obj: dict[str, Any] = {"code": code, "message": str(message)}
    if data is not None:
        err_obj["data"] = _json_safe(data)
    return {"jsonrpc": "2.0", "id": req_id, "error": err_obj}


def handle_jsonrpc_message(
    msg: dict[str, Any],
    *,
    workspace: str | Path | None = None,
) -> dict[str, Any] | None:
    """Process one MCP JSON-RPC 2.0 message in-process (for HTTP /api/mcp or stdio)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        req_id = msg.get("id") if isinstance(msg, dict) else None
        return _rpc_error(req_id, -32600, "Invalid JSON-RPC 2.0 Request")

    method = msg.get("method")
    if not isinstance(method, str) or not method.strip():
        return _rpc_error(msg.get("id"), -32600, "Missing JSON-RPC method")

    has_id = "id" in msg and msg.get("id") is not None
    req_id = msg.get("id")
    params = msg.get("params")
    if params is None:
        params = {}
    elif not isinstance(params, dict):
        return _rpc_error(req_id, -32602, "params must be a JSON object") if has_id else None

    if method == "notifications/initialized" or (method.startswith("notifications/") and not has_id):
        if has_id:
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}
        return None

    if not has_id:
        return None

    if method == "initialize":
        requested_ver = params.get("protocolVersion")
        negotiated_ver = (
            requested_ver
            if isinstance(requested_ver, str) and requested_ver in SUPPORTED_PROTOCOL_VERSIONS
            else DEFAULT_PROTOCOL_VERSION
        )
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": negotiated_ver,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                    "prompts": {"listChanged": False},
                },
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": (
                    "Aurora 3D Studio MCP Server: planning, procedural/CAD, scene composition, "
                    "universal glTF rigging, multiphysics animation, f3d multiview rendering, "
                    "quality audit and universal DCC bridges."
                ),
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_CATALOG}}

    if method == "tools/call":
        t_name = str(params.get("name") or "").strip()
        t_args = params.get("arguments")
        if t_args is None:
            t_args = {}
        if not isinstance(t_args, dict):
            return _rpc_error(req_id, -32602, "tools/call arguments must be a JSON object")
        handler = _TOOL_HANDLERS.get(t_name)
        if handler is None:
            err_payload = {"ok": False, "error": f"Unknown tool: {t_name}"}
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "isError": True,
                    "content": [{"type": "text", "text": json.dumps(err_payload, ensure_ascii=False)}],
                    "structuredContent": err_payload,
                },
            }

        call_args = dict(t_args)
        if workspace is not None and "workspace" in inspect.signature(handler).parameters and "workspace" not in call_args:
            call_args["workspace"] = str(workspace)

        try:
            # Capture noisy third-party prints so stdio framing stays strictly valid JSON-RPC
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                raw_out = handler(**call_args)
        except TypeError as exc:
            raw_out = {"ok": False, "error": f"Invalid arguments for '{t_name}': {exc}"}
        except Exception as exc:
            raw_out = {"ok": False, "error": f"Unhandled exception in '{t_name}': {exc}"}

        safe_out = _json_safe(raw_out if isinstance(raw_out, dict) else {"ok": True, "result": raw_out})
        is_err = not bool(safe_out.get("ok", True))
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "isError": is_err,
                "content": [{"type": "text", "text": json.dumps(safe_out, ensure_ascii=False, allow_nan=False)}],
                "structuredContent": safe_out,
            },
        }

    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": RESOURCES_CATALOG}}

    if method == "resources/templates/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resourceTemplates": []}}

    if method == "resources/read":
        uri = str(params.get("uri") or "").strip()
        if not uri:
            return _rpc_error(req_id, -32602, "Resource 'uri' is required")
        try:
            observed = _read_resource(uri, workspace=workspace)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": "application/json",
                            "text": json.dumps(observed, ensure_ascii=False, allow_nan=False),
                        }
                    ]
                },
            }
        except ValueError as exc:
            return _rpc_error(req_id, -32602, str(exc))
        except Exception as exc:
            return _rpc_error(req_id, -32603, f"Failed to read resource: {exc}")

    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": PROMPTS_CATALOG}}

    if method == "prompts/get":
        p_name = str(params.get("name") or "").strip()
        p_args = params.get("arguments")
        if p_args is not None and not isinstance(p_args, dict):
            return _rpc_error(req_id, -32602, "Prompt arguments must be an object")
        try:
            res = _get_prompt(p_name, p_args)
            return {"jsonrpc": "2.0", "id": req_id, "result": res}
        except ValueError as exc:
            return _rpc_error(req_id, -32602, str(exc))

    return _rpc_error(req_id, -32601, f"Method not found: {method}")


def run_stdio_server(*, workspace: str | Path | None = None) -> None:
    """Line-delimited JSON-RPC 2.0 server loop over stdio."""
    raw_stdout = sys.stdout
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError as exc:
            err = _rpc_error(None, -32700, f"Parse error: {exc}")
            raw_stdout.write(json.dumps(err, ensure_ascii=False, allow_nan=False) + "\n")
            raw_stdout.flush()
            continue

        resp = handle_jsonrpc_message(msg, workspace=workspace)
        if resp is not None:
            raw_stdout.write(json.dumps(resp, ensure_ascii=False, allow_nan=False) + "\n")
            raw_stdout.flush()


if __name__ == "__main__":
    run_stdio_server()
