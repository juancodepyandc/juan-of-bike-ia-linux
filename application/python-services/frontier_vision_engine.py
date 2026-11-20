#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AuroraIA Frontier Vision Engine — Piliers 1 & 2.

Capacités natives autonomes (zéro hardcoding, 100 % général) :
  1. Ancrage sémantique VLM multi-personnes (ground_primary_subject_vlm)
  2. Segmentation d'instance guidée SAM 2.1 Hiera Large avec exclusion active
     des passants/accessoires étrangers (segment_target_instance_sam2)
  3. Matting alpha haute résolution BiRefNet_HR-matting jusqu'à 1536/2048 px
     (compute_birefnet_hr_matte)
  4. Fusion mathématique SAM2Matting + décontamination Voronoï du halo coloré
     (fuse_instance_sam2_and_hr_matting)
  5. Débruitage basse lumière (NAFNet-SIDD-width32) & défloutage de mouvement
     aveugle (NAFNet-REDS-width64) par tuilage à fenêtre de Hann
     (deblur_and_denoise_nafnet)
  6. Restauration faciale haute fidélité GFPGANv1.4 verrouillée en identité et
     chrominance CIE Lab (restore_face_identity_locked)

Gestion stricte de la VRAM GPU : chaque appel lourd décharge immédiatement les
poids du GPU vers CPU + ``torch.cuda.empty_cache()``, et ``release_frontier_vision_vram()``
libère l'intégralité des caches CPU/GPU résiduels.
"""
from __future__ import annotations

import gc
import json
import math
import os
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

FRONTIER_VISION_DIR = Path(
    os.environ.get(
        "AURORA_FRONTIER_VISION_DIR",
        str(Path(__file__).resolve().parents[2] / "modele" / "frontier_vision"),
    )
)

_SAM2_DIR = FRONTIER_VISION_DIR / "sam2.1-hiera-large"
_BIREFNET_HR_DIR = FRONTIER_VISION_DIR / "BiRefNet_HR-matting"
_NAFNET_REDS_PATH = FRONTIER_VISION_DIR / "nafnet" / "NAFNet-REDS-width64.pth"
_NAFNET_SIDD_PATH = FRONTIER_VISION_DIR / "nafnet" / "NAFNet-SIDD-width32.pth"
_GFPGAN_PATH = FRONTIER_VISION_DIR / "face_restore" / "GFPGANv1.4.pth"

# Gabarit FFHQ 5 points (espace 512x512) attendu par GFPGANv1.4
_FFHQ_TEMPLATE_512 = np.array(
    [
        [192.98138, 239.94708],
        [318.90277, 240.19366],
        [256.63416, 314.01935],
        [201.26117, 371.41043],
        [313.08905, 371.15118],
    ],
    dtype=np.float32,
)

_VALID_FRAMING_TYPES = {
    "full_body",
    "three_quarter",
    "bust_portrait",
    "head_closeup",
    "object",
}
_VALID_CLIPPED_EDGES = ("top", "bottom", "left", "right")

_MODEL_CACHE: dict[str, Any] = {}


def frontier_models_available() -> dict[str, bool]:
    """Indique quels modèles frontières sont présents localement sur disque."""
    disabled = os.environ.get("AURORA_FRONTIER_VISION", "1").strip() == "0"
    if disabled:
        return {
            "sam2": False,
            "birefnet_hr": False,
            "nafnet_reds": False,
            "nafnet_sidd": False,
            "gfpgan": False,
        }
    return {
        "sam2": (_SAM2_DIR / "model.safetensors").is_file() and (_SAM2_DIR / "config.json").is_file(),
        "birefnet_hr": (_BIREFNET_HR_DIR / "model.safetensors").is_file()
        and (_BIREFNET_HR_DIR / "config.json").is_file(),
        "nafnet_reds": _NAFNET_REDS_PATH.is_file(),
        "nafnet_sidd": _NAFNET_SIDD_PATH.is_file(),
        "gfpgan": _GFPGAN_PATH.is_file(),
    }


def _select_torch_device() -> str:
    """Sélectionne cuda ou cpu en respectant ``AURORA_RECTIFIER_DEVICE``."""
    pref = os.environ.get("AURORA_RECTIFIER_DEVICE", "auto").strip().lower()
    if pref == "cpu":
        return "cpu"
    try:
        import torch

        if torch.cuda.is_available():
            if pref == "cuda":
                return "cuda"
            try:
                free_b, _ = torch.cuda.mem_get_info()
                if free_b >= 2 * 1024 ** 3:
                    return "cuda"
            except Exception:
                return "cuda"
    except Exception:
        pass
    return "cpu"


def _clear_cuda_cache() -> None:
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            if hasattr(torch.cuda, "ipc_collect"):
                torch.cuda.ipc_collect()
    except Exception:
        pass


def _offload_model(model: Any) -> None:
    if model is None:
        return
    try:
        if hasattr(model, "to"):
            model.to("cpu")
    except Exception:
        pass
    _clear_cuda_cache()


def release_frontier_vision_vram() -> dict[str, Any]:
    """Libère explicitement tous les modèles frontières du GPU et du cache RAM."""
    freed: list[str] = []
    for key in list(_MODEL_CACHE.keys()):
        obj = _MODEL_CACHE.pop(key, None)
        if obj is not None:
            if isinstance(obj, tuple):
                for sub in obj:
                    _offload_model(sub)
            else:
                _offload_model(obj)
            freed.append(f"frontier:{key}")
    gc.collect()
    _clear_cuda_cache()
    return {"ok": True, "freed": freed}


def _unload_ollama_model(ollama_url: str, model_name: str) -> None:
    try:
        req = urllib.request.Request(
            f"{ollama_url.rstrip('/')}/api/generate",
            data=json.dumps({"model": model_name, "keep_alive": 0}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            resp.read()
    except Exception:
        pass


def _detect_ollama_vlm(ollama_url: str) -> str | None:
    """Détecte dynamiquement un modèle ``qwen3-vl`` installé sur Ollama."""
    if os.environ.get("AURORA_VLM_MOCK"):
        return os.environ.get("AURORA_VISION_MODEL") or "qwen3-vl:8b-instruct"
    base = ollama_url.rstrip("/")
    try:
        with urllib.request.urlopen(f"{base}/api/tags", timeout=2.5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        tags = [str(m.get("name") or "") for m in (payload.get("models") or []) if m.get("name")]
    except Exception:
        return None
    if not tags:
        return None
    pref = os.environ.get("AURORA_VISION_MODEL", "").strip()
    if pref and pref in tags:
        return pref
    for candidate in ("qwen3-vl:8b-instruct", "qwen3-vl:8b", "qwen3-vl:30b"):
        if candidate in tags:
            return candidate
    for t in tags:
        if "qwen3-vl" in t.lower() or "vl" in t.lower():
            return t
    return None


def _clamp_box_1000(box: Any) -> list[float] | None:
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    try:
        x1, y1, x2, y2 = [float(v) for v in box]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (x1, y1, x2, y2)):
        return None
    x1, x2 = min(x1, x2), max(x1, x2)
    y1, y2 = min(y1, y2), max(y1, y2)
    x1 = float(np.clip(x1, 0.0, 1000.0))
    y1 = float(np.clip(y1, 0.0, 1000.0))
    x2 = float(np.clip(x2, 0.0, 1000.0))
    y2 = float(np.clip(y2, 0.0, 1000.0))
    if (x2 - x1) < 12.0 or (y2 - y1) < 12.0:
        return None
    return [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)]


def _clamp_point_1000(pt: Any) -> list[float] | None:
    if not isinstance(pt, (list, tuple)) or len(pt) != 2:
        return None
    try:
        px, py = float(pt[0]), float(pt[1])
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(px) and math.isfinite(py)):
        return None
    return [round(float(np.clip(px, 0.0, 1000.0)), 1), round(float(np.clip(py, 0.0, 1000.0)), 1)]


def _box_intersection_area(a: list[float], b: list[float]) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    return max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)


def _point_in_box(pt: list[float], box: list[float], margin: float = 0.0) -> bool:
    return (
        (box[0] - margin) <= pt[0] <= (box[2] + margin)
        and (box[1] - margin) <= pt[1] <= (box[3] + margin)
    )


def _make_lowlight_seg_proxy(
    rgb_np: np.ndarray,
    *,
    gamma_floor: float = 0.50,
    clahe_clip: float = 1.4,
) -> tuple[np.ndarray, bool]:
    """Crée un proxy d'illumination pour la segmentation seule sur images sombres (jamais pour les couleurs finales)."""
    arr = np.asarray(rgb_np, dtype=np.uint8)
    if arr.ndim == 2:
        arr = np.stack([arr, arr, arr], axis=-1)
    elif arr.shape[2] == 4:
        arr = arr[..., :3]
    h, w = arr.shape[:2]
    if h < 16 or w < 16:
        return arr, False

    lum = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY).astype(np.float32)
    p25 = float(np.percentile(lum, 25))
    b = max(4, min(h, w) // 20)
    border_lum = float(
        np.concatenate(
            [lum[:b, :].ravel(), lum[-b:, :].ravel(), lum[:, :b].ravel(), lum[:, -b:].ravel()]
        ).mean()
    )
    if p25 >= 42.0 and border_lum >= 55.0:
        return arr, False

    # Lissage doux uniquement dans les ombres profondes pour éviter d'amplifier le grain de fond
    smooth = cv2.bilateralFilter(arr, d=7, sigmaColor=24, sigmaSpace=24)
    w_sh = np.clip((45.0 - lum) / 35.0, 0.0, 1.0)[..., None]
    denoised = np.clip(w_sh * smooth.astype(np.float32) + (1.0 - w_sh) * arr.astype(np.float32), 0.0, 255.0)

    gamma = float(np.clip(gamma_floor + 0.05 * (p25 / 42.0), gamma_floor, gamma_floor + 0.05))
    lifted = np.clip(np.power(denoised / 255.0, gamma) * 255.0, 0.0, 255.0).astype(np.uint8)
    if clahe_clip > 0.0:
        lab = cv2.cvtColor(lifted, cv2.COLOR_RGB2LAB)
        lab[..., 0] = cv2.createCLAHE(clipLimit=float(clahe_clip), tileGridSize=(8, 8)).apply(lab[..., 0])
        lifted = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
    return lifted, True


def _default_grounding_fallback(summary: str = "") -> dict[str, Any]:
    return {
        "ok": False,
        "source": "fallback",
        "target_bbox": [0.0, 0.0, 1000.0, 1000.0],
        "target_pos_points": [[500.0, 420.0], [500.0, 580.0], [500.0, 720.0]],
        "exclude_bboxes": [],
        "exclude_neg_points": [],
        "has_multiple_people": False,
        "framing_type": "bust_portrait",
        "clipped_edges": [],
        "is_real_human": True,
        "has_partial_mask_or_occlusion": False,
        "subject_summary_en": summary,
    }


def ground_primary_subject_vlm(
    img_path: str | Path,
    user_prompt: str = "",
    ollama_url: str = "http://127.0.0.1:11434",
) -> dict[str, Any]:
    """Localise le sujet principal et les passants/éléments à exclure via VLM local [0..1000]."""
    src_p = Path(img_path)
    if not src_p.is_file():
        return _default_grounding_fallback()

    eff_url = (
        os.environ.get("AURORA_OLLAMA_URL", ollama_url)
        if ollama_url == "http://127.0.0.1:11434"
        else ollama_url
    ).rstrip("/")
    model_name = _detect_ollama_vlm(eff_url)
    if not model_name:
        return _default_grounding_fallback()

    tmp_norm_ctx: tempfile.TemporaryDirectory[str] | None = None
    query_img_path = str(src_p)
    try:
        with Image.open(src_p) as raw_im:
            norm_im = ImageOps.exif_transpose(raw_im).convert("RGB")
            rgb_for_proxy = np.asarray(norm_im, dtype=np.uint8)
            proxy_rgb, used_proxy = _make_lowlight_seg_proxy(rgb_for_proxy)
            exif = raw_im.getexif()
            orient = int(exif.get(274, 1)) if exif else 1
            if used_proxy or orient != 1:
                tmp_norm_ctx = tempfile.TemporaryDirectory()
                norm_p = Path(tmp_norm_ctx.name) / "ground_query.png"
                Image.fromarray(proxy_rgb if used_proxy else rgb_for_proxy, mode="RGB").save(
                    norm_p, format="PNG"
                )
                query_img_path = str(norm_p)
    except Exception:
        pass

    prompt_clause = (
        f"The user specifically asks for: {user_prompt.strip()!r}.\n"
        if str(user_prompt or "").strip()
        else "No specific target text given: select the single primary foreground focal subject.\n"
    )
    question = (
        "Inspect this image carefully across ALL regions (left edge, center, right edge, background).\n"
        f"{prompt_clause}"
        "Use normalized integer coordinates 0..1000 (x: 0=left..1000=right, y: 0=top..1000=bottom).\n"
        "Every other person, partial bystander (arms, legs, torso, costume, backpack, thigh holster), "
        "or background object belonging to another person visible on the LEFT side, RIGHT side, or behind MUST each get "
        "its own box in exclude_bboxes and negative point(s) in exclude_neg_points (for example, if something appears on the left edge AND another on the right edge, include BOTH in exclude_bboxes!).\n"
        "Respond strictly in JSON with keys in this exact order:\n"
        "1. scene_inventory_en: concise factual inventory of what appears at left edge, center, and right edge.\n"
        "2. subject_summary_en: 15-30 word factual description ONLY of the primary target subject.\n"
        "3. is_real_human: boolean.\n"
        "4. has_partial_mask_or_occlusion: boolean (true if a mask, visor, hood, or dark glasses covers part of the face).\n"
        "5. framing_type: one of 'full_body', 'three_quarter', 'bust_portrait', 'head_closeup', 'object'.\n"
        "6. clipped_edges: list from ['top', 'bottom', 'left', 'right'] if the primary subject touches or is cut off by any image border (top of head/ears/mask/hat, bottom of torso/clothes, etc.).\n"
        "7. has_multiple_people: boolean (true if any other person or partial body/costume/leg/arm is visible anywhere).\n"
        "8. target_bbox: [x1, y1, x2, y2] tightly enclosing ONLY the primary subject (include full hair/crown/hat/clothes without clipping dark hair against dark backgrounds).\n"
        "9. target_pos_points: 3 to 5 [x, y] points strictly inside the primary subject (face/mask, hair, torso/clothes).\n"
        "10. exclude_bboxes: list of [x1, y1, x2, y2] boxes covering EACH bystander, leg/arm/costume, or foreign gear on the left, right, or background noted in scene_inventory_en (empty [] if truly alone).\n"
        "11. exclude_neg_points: 2 to 8 [x, y] points strictly on EACH of those other people/bystanders/foreign items (empty [] if none)."
    )
    schema_hint = (
        '{"scene_inventory_en": "string", "subject_summary_en": "string", "is_real_human": "boolean", '
        '"has_partial_mask_or_occlusion": "boolean", "framing_type": "string", "clipped_edges": ["string"], '
        '"has_multiple_people": "boolean", "target_bbox": ["x1","y1","x2","y2"], '
        '"target_pos_points": [["x","y"]], "exclude_bboxes": [["x1","y1","x2","y2"]], "exclude_neg_points": [["x","y"]]}'
    )

    try:
        import vlm_judge

        prev_url = getattr(vlm_judge, "OLLAMA_URL", None)
        vlm_judge.OLLAMA_URL = eff_url
        try:
            raw = vlm_judge.ask_vlm(
                [query_img_path],
                question,
                schema_hint=schema_hint,
                model=model_name,
                timeout=90,
            )
        finally:
            if prev_url is not None:
                vlm_judge.OLLAMA_URL = prev_url
    except Exception:
        return _default_grounding_fallback()
    finally:
        if tmp_norm_ctx is not None:
            tmp_norm_ctx.cleanup()
        if not os.environ.get("AURORA_VLM_MOCK"):
            _unload_ollama_model(eff_url, model_name)

    if not isinstance(raw, dict):
        return _default_grounding_fallback()

    target_bbox = _clamp_box_1000(raw.get("target_bbox"))
    if target_bbox is None or (target_bbox[2] - target_bbox[0]) < 40.0 or (target_bbox[3] - target_bbox[1]) < 40.0:
        target_bbox = [0.0, 0.0, 1000.0, 1000.0]

    tx1, ty1, tx2, ty2 = target_bbox
    tw = tx2 - tx1
    th = ty2 - ty1
    target_area = max(1.0, tw * th)
    target_core = [
        tx1 + 0.22 * tw,
        ty1 + 0.22 * th,
        tx2 - 0.22 * tw,
        ty2 - 0.22 * th,
    ]
    target_center = [0.5 * (tx1 + tx2), 0.5 * (ty1 + ty2)]

    raw_pos = raw.get("target_pos_points")
    pos_points: list[list[float]] = []
    if isinstance(raw_pos, list):
        for item in raw_pos:
            pt = _clamp_point_1000(item)
            if pt is not None and _point_in_box(pt, target_bbox, margin=15.0):
                pos_points.append(pt)
    if not pos_points:
        pos_points = [
            [round(target_center[0], 1), round(ty1 + 0.30 * th, 1)],
            [round(target_center[0], 1), round(target_center[1], 1)],
            [round(target_center[0], 1), round(ty1 + 0.72 * th, 1)],
        ]
    pos_points = pos_points[:5]

    raw_excl_boxes = raw.get("exclude_bboxes")
    exclude_bboxes: list[list[float]] = []
    if isinstance(raw_excl_boxes, list):
        for item in raw_excl_boxes:
            eb = _clamp_box_1000(item)
            if eb is None:
                continue
            inter = _box_intersection_area(eb, target_bbox)
            pos_inside_eb = sum(1 for p in pos_points if _point_in_box(p, eb, margin=0.0))
            if (inter / target_area) > 0.72 and (
                _point_in_box(target_center, eb) or pos_inside_eb >= max(2, len(pos_points) - 1)
            ):
                continue
            exclude_bboxes.append(eb)

    raw_neg = raw.get("exclude_neg_points")
    exclude_neg_points: list[list[float]] = []
    if isinstance(raw_neg, list):
        for item in raw_neg:
            pt = _clamp_point_1000(item)
            if pt is None:
                continue
            # Jamais placer un point négatif trop près d'un point positif du sujet cible
            if any(math.hypot(pt[0] - pp[0], pt[1] - pp[1]) < 35.0 for pp in pos_points):
                continue
            if _point_in_box(pt, target_core, margin=0.0):
                # Autorisé uniquement s'il appartient clairement à une boîte d'exclusion distincte
                belongs_to_distinct_excl = False
                for eb in exclude_bboxes:
                    if not _point_in_box(pt, eb, margin=0.0):
                        continue
                    eb_cx = 0.5 * (eb[0] + eb[2])
                    eb_cy = 0.5 * (eb[1] + eb[3])
                    core_inter = _box_intersection_area(eb, target_core)
                    core_area = max(1.0, (target_core[2] - target_core[0]) * (target_core[3] - target_core[1]))
                    d_eb = math.hypot(pt[0] - eb_cx, pt[1] - eb_cy)
                    d_tc = math.hypot(pt[0] - target_center[0], pt[1] - target_center[1])
                    if (core_inter / core_area) < 0.45 and d_eb < d_tc:
                        belongs_to_distinct_excl = True
                        break
                if not belongs_to_distinct_excl:
                    continue
            exclude_neg_points.append(pt)

    # Compléter un point négatif au centre sûr d'une boîte d'exclusion orpheline
    for eb in exclude_bboxes:
        if any(_point_in_box(np_pt, eb, margin=5.0) for np_pt in exclude_neg_points):
            continue
        ecx = 0.5 * (eb[0] + eb[2])
        ecy = 0.5 * (eb[1] + eb[3])
        cand = [round(ecx, 1), round(ecy, 1)]
        if not _point_in_box(cand, target_core, margin=0.0) and all(
            math.hypot(cand[0] - pp[0], cand[1] - pp[1]) >= 35.0 for pp in pos_points
        ):
            exclude_neg_points.append(cand)
    exclude_neg_points = exclude_neg_points[:8]

    framing = str(raw.get("framing_type") or "").strip().lower()
    if framing not in _VALID_FRAMING_TYPES:
        framing = "bust_portrait"

    raw_clipped = raw.get("clipped_edges")
    clipped_edges: list[str] = []
    if isinstance(raw_clipped, list):
        for edge in raw_clipped:
            e = str(edge).strip().lower()
            if e in _VALID_CLIPPED_EDGES and e not in clipped_edges:
                clipped_edges.append(e)

    has_multiple = bool(raw.get("has_multiple_people")) or bool(exclude_bboxes)

    return {
        "ok": True,
        "source": f"vlm:{model_name}",
        "scene_inventory_en": str(raw.get("scene_inventory_en") or "").strip(),
        "target_bbox": target_bbox,
        "target_pos_points": pos_points,
        "exclude_bboxes": exclude_bboxes,
        "exclude_neg_points": exclude_neg_points,
        "has_multiple_people": has_multiple,
        "framing_type": framing,
        "clipped_edges": clipped_edges,
        "is_real_human": bool(raw.get("is_real_human", True)),
        "has_partial_mask_or_occlusion": bool(raw.get("has_partial_mask_or_occlusion", False)),
        "subject_summary_en": str(raw.get("subject_summary_en") or "").strip(),
    }


def _load_sam2(device: str):
    key = "sam2"
    if key in _MODEL_CACHE:
        model, proc = _MODEL_CACHE[key]
        dtype = next(model.parameters()).dtype
        model.to(device)
        return model, proc, dtype
    import torch
    from transformers import Sam2Model, Sam2Processor

    dtype = torch.bfloat16 if device == "cuda" else torch.float32
    proc = Sam2Processor.from_pretrained(str(_SAM2_DIR), local_files_only=True)
    model = Sam2Model.from_pretrained(
        str(_SAM2_DIR),
        local_files_only=True,
        dtype=dtype,
    ).to(device).eval()
    _MODEL_CACHE[key] = (model, proc)
    return model, proc, dtype


def _to_pixel_box(box: list[float] | tuple[float, ...], w: int, h: int, normalized: bool) -> list[float]:
    x1, y1, x2, y2 = [float(v) for v in box]
    if normalized:
        x1 = x1 * (w / 1000.0)
        x2 = x2 * (w / 1000.0)
        y1 = y1 * (h / 1000.0)
        y2 = y2 * (h / 1000.0)
    x1, x2 = min(x1, x2), max(x1, x2)
    y1, y2 = min(y1, y2), max(y1, y2)
    return [
        float(np.clip(x1, 0.0, max(1.0, float(w - 1)))),
        float(np.clip(y1, 0.0, max(1.0, float(h - 1)))),
        float(np.clip(x2, 1.0, float(w))),
        float(np.clip(y2, 1.0, float(h))),
    ]


def _to_pixel_points(pts: list[Any] | None, w: int, h: int, normalized: bool) -> list[list[float]]:
    out: list[list[float]] = []
    if not pts:
        return out
    for p in pts:
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            continue
        px, py = float(p[0]), float(p[1])
        if normalized:
            px *= w / 1000.0
            py *= h / 1000.0
        out.append([
            float(np.clip(px, 0.0, float(max(0, w - 1)))),
            float(np.clip(py, 0.0, float(max(0, h - 1)))),
        ])
    return out


def _decode_sam2_candidates(
    model: Any,
    proc: Any,
    pil_rgb: Image.Image,
    box_px: list[float],
    pos_pts_px: list[list[float]],
    neg_pts_px: list[list[float]],
    device: str,
    dtype: Any,
) -> tuple[np.ndarray, np.ndarray]:
    """Décode les 3 masques candidats SAM 2.1 et leurs scores IoU."""
    import torch

    pts = pos_pts_px + neg_pts_px
    lbls = [1] * len(pos_pts_px) + [0] * len(neg_pts_px)
    kwargs: dict[str, Any] = {
        "images": pil_rgb,
        "input_boxes": [[box_px]],
        "return_tensors": "pt",
    }
    if pts:
        kwargs["input_points"] = [[pts]]
        kwargs["input_labels"] = [[lbls]]
    inputs = proc(**kwargs)
    moved: dict[str, Any] = {}
    for k, v in inputs.items():
        if torch.is_tensor(v):
            moved[k] = v.to(device=device, dtype=dtype) if torch.is_floating_point(v) else v.to(device=device)
        else:
            moved[k] = v
    with torch.inference_mode():
        outputs = model(**moved)
    masks_pp = proc.post_process_masks(
        outputs.pred_masks.float().cpu(),
        inputs["original_sizes"].cpu(),
        binarize=False,
    )
    probs = torch.sigmoid(masks_pp[0][0]).numpy().astype(np.float32)  # (3, H, W)
    ious = outputs.iou_scores.float().cpu().numpy().reshape(-1)
    return probs, ious


def _pick_best_sam2_mask(
    probs: np.ndarray,
    ious: np.ndarray,
    box_px: list[float],
    pos_pts_px: list[list[float]],
    neg_pts_px: list[list[float]],
) -> tuple[np.ndarray, int, float]:
    h, w = probs.shape[1:]
    x1, y1, x2, y2 = [int(round(v)) for v in box_px]
    pad_x = max(4, int(round(0.05 * (x2 - x1))))
    pad_y = max(4, int(round(0.05 * (y2 - y1))))
    bx1 = max(0, x1 - pad_x)
    by1 = max(0, y1 - pad_y)
    bx2 = min(w, x2 + pad_x)
    by2 = min(h, y2 + pad_y)
    box_mask = np.zeros((h, w), dtype=bool)
    box_mask[by1:by2, bx1:bx2] = True

    best_idx = 0
    best_score = -1e9
    for k in range(probs.shape[0]):
        pr = probs[k]
        bk = pr > 0.5
        area_k = int(bk.sum())
        if area_k == 0:
            score = -10.0
        else:
            inter = int((bk & box_mask).sum())
            union = int((bk | box_mask).sum())
            inside_frac = float(inter) / float(area_k)
            bbox_iou = float(inter) / float(max(1, union))
            pos_hit = (
                float(np.mean([pr[int(round(py)), int(round(px))] for px, py in pos_pts_px]))
                if pos_pts_px
                else 0.5
            )
            neg_leak = (
                float(np.mean([pr[int(round(py)), int(round(px))] for px, py in neg_pts_px]))
                if neg_pts_px
                else 0.0
            )
            iou_s = float(ious[k]) if k < len(ious) else 0.5
            score = iou_s * (0.45 + 0.35 * inside_frac + 0.20 * bbox_iou) + 0.20 * pos_hit - 0.35 * neg_leak
        if score > best_score:
            best_score = score
            best_idx = k
    best_iou = float(ious[best_idx]) if best_idx < len(ious) else 0.0
    return probs[best_idx], best_idx, best_iou


def segment_target_instance_sam2(
    rgb_np: np.ndarray,
    target_bbox: list[float] | tuple[float, ...],
    pos_points: list[Any] | None = None,
    neg_points: list[Any] | None = None,
    exclude_bboxes: list[Any] | None = None,
    *,
    normalized: bool | None = None,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Segmente l'instance cible avec SAM 2.1 Hiera Large et soustrait les passants."""
    arr = np.asarray(rgb_np, dtype=np.uint8)
    if arr.ndim == 2:
        arr = np.stack([arr, arr, arr], axis=-1)
    elif arr.shape[2] == 4:
        arr = arr[..., :3]
    h, w = arr.shape[:2]

    if not frontier_models_available()["sam2"]:
        m_empty = np.zeros((h, w), dtype=np.float32)
        return np.ones((h, w), dtype=np.float32), m_empty, {"ok": False, "reason": "sam2_unavailable"}

    if normalized is None:
        max_coord = max([float(v) for v in target_bbox] + [0.0])
        normalized = max_coord <= 1000.5

    tbox_px = _to_pixel_box(target_bbox, w, h, normalized)
    pos_px = _to_pixel_points(pos_points, w, h, normalized)
    neg_px = _to_pixel_points(neg_points, w, h, normalized)
    excl_px = [
        _to_pixel_box(eb, w, h, normalized)
        for eb in (exclude_bboxes or [])
        if isinstance(eb, (list, tuple)) and len(eb) == 4
    ]

    if not pos_px:
        pos_px = [[0.5 * (tbox_px[0] + tbox_px[2]), 0.5 * (tbox_px[1] + tbox_px[3])]]

    seg_arr, used_lowlight_proxy = _make_lowlight_seg_proxy(arr)
    pil_rgb = Image.fromarray(seg_arr, mode="RGB")
    device = _select_torch_device()
    model = None
    try:
        model, proc, dtype = _load_sam2(device)
        probs, ious = _decode_sam2_candidates(model, proc, pil_rgb, tbox_px, pos_px, neg_px, device, dtype)
        m_sam, best_k, best_iou = _pick_best_sam2_mask(probs, ious, tbox_px, pos_px, neg_px)

        m_excl = np.zeros((h, w), dtype=np.float32)
        excl_decoded = 0
        if excl_px:
            t_cx = 0.5 * (tbox_px[0] + tbox_px[2])
            t_cy = 0.5 * (tbox_px[1] + tbox_px[3])
            for eb in excl_px:
                eb_neg_for_excl = [
                    p for p in pos_px if not (eb[0] <= p[0] <= eb[2] and eb[1] <= p[1] <= eb[3])
                ]
                if not eb_neg_for_excl and not (eb[0] <= t_cx <= eb[2] and eb[1] <= t_cy <= eb[3]):
                    eb_neg_for_excl = [[t_cx, t_cy]]
                elif not (eb[0] <= t_cx <= eb[2] and eb[1] <= t_cy <= eb[3]):
                    eb_neg_for_excl.append([t_cx, t_cy])

                eb_pos = [p for p in neg_px if eb[0] <= p[0] <= eb[2] and eb[1] <= p[1] <= eb[3]]
                if not eb_pos:
                    ecx, ecy = 0.5 * (eb[0] + eb[2]), 0.5 * (eb[1] + eb[3])
                    if all(math.hypot(ecx - pp[0], ecy - pp[1]) >= 20.0 for pp in pos_px):
                        eb_pos = [[ecx, ecy]]

                e_probs, e_ious = _decode_sam2_candidates(
                    model, proc, pil_rgb, eb, eb_pos, eb_neg_for_excl, device, dtype
                )
                m_eb, _, _ = _pick_best_sam2_mask(e_probs, e_ious, eb, eb_pos, eb_neg_for_excl)
                m_excl = np.maximum(m_excl, m_eb)
                excl_decoded += 1

            # Soustraction active de m_excl du masque cible
            excl_soft = np.clip((m_excl - 0.30) / 0.45, 0.0, 1.0)
            m_sam = np.clip(m_sam * (1.0 - excl_soft), 0.0, 1.0)

        # Conserver la composante connexe principale contenant les points positifs du sujet
        sam_bin = (m_sam > 0.45).astype(np.uint8)
        num_cc, labels, stats, _ = cv2.connectedComponentsWithStats(sam_bin, connectivity=8)
        if num_cc > 2:
            comp_scores: dict[int, float] = {}
            for c_idx in range(1, num_cc):
                hits = sum(
                    1
                    for px, py in pos_px
                    if labels[int(np.clip(round(py), 0, h - 1)), int(np.clip(round(px), 0, w - 1))] == c_idx
                )
                comp_scores[c_idx] = hits * 1e7 + float(stats[c_idx, cv2.CC_STAT_AREA])
            main_cc = max(comp_scores, key=comp_scores.get)  # type: ignore[arg-type]
            main_mask = labels == main_cc
            dist_to_main = cv2.distanceTransform((~main_mask).astype(np.uint8), cv2.DIST_L2, 5)
            prox_lim = max(8.0, 0.025 * float(min(h, w)))
            keep = main_mask.copy()
            for c_idx in range(1, num_cc):
                if c_idx == main_cc:
                    continue
                comp_m = labels == c_idx
                c_area = float(stats[c_idx, cv2.CC_STAT_AREA])
                if c_area >= 0.015 * float(stats[main_cc, cv2.CC_STAT_AREA]) and float(dist_to_main[comp_m].min()) <= prox_lim:
                    if not (m_excl[comp_m].mean() > 0.35):
                        keep |= comp_m
            keep_dil = cv2.dilate(keep.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
            m_sam = np.where(keep_dil, m_sam, 0.0).astype(np.float32)

        return m_sam.astype(np.float32), m_excl.astype(np.float32), {
            "ok": True,
            "device": device,
            "used_lowlight_proxy": bool(used_lowlight_proxy),
            "best_candidate": int(best_k),
            "iou_score": round(best_iou, 4),
            "exclude_boxes_decoded": excl_decoded,
            "fg_fraction": round(float((m_sam > 0.5).mean()), 4),
            "excl_fraction": round(float((m_excl > 0.5).mean()), 4),
        }
    finally:
        _offload_model(model)


def _load_birefnet_hr(device: str):
    key = "birefnet_hr"
    if key in _MODEL_CACHE:
        model = _MODEL_CACHE[key]
        model.to(device)
        return model
    from transformers import AutoModelForImageSegmentation

    model = AutoModelForImageSegmentation.from_pretrained(
        str(_BIREFNET_HR_DIR),
        trust_remote_code=True,
        local_files_only=True,
    ).to(device).eval()
    _MODEL_CACHE[key] = model
    return model


def compute_birefnet_hr_matte(
    rgb_np: np.ndarray,
    max_res: int = 1536,
) -> tuple[np.ndarray | None, dict[str, Any]]:
    """Calcule un matte alpha continu haute résolution via ``BiRefNet_HR-matting``."""
    arr = np.asarray(rgb_np, dtype=np.uint8)
    if arr.ndim == 2:
        arr = np.stack([arr, arr, arr], axis=-1)
    elif arr.shape[2] == 4:
        arr = arr[..., :3]
    h, w = arr.shape[:2]

    if not frontier_models_available()["birefnet_hr"]:
        return None, {"ok": False, "reason": "birefnet_hr_unavailable"}

    import torch
    from torchvision import transforms

    seg_arr, used_lowlight_proxy = _make_lowlight_seg_proxy(arr, gamma_floor=0.60, clahe_clip=0.0)
    pil_rgb = Image.fromarray(seg_arr, mode="RGB")
    device = _select_torch_device()
    base_res = max(512, min(2048, (int(max_res) // 32) * 32))
    attempts: list[tuple[str, int]] = [(device, base_res)]
    if base_res > 1024:
        attempts.append((device, 1024))
    if device == "cuda":
        attempts.append(("cpu", 1024))

    model = None
    last_err = ""
    for dev, res in attempts:
        try:
            model = _load_birefnet_hr(dev)
            tfm = transforms.Compose([
                transforms.Resize((res, res)),
                transforms.ToTensor(),
                transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
            ])
            inp = tfm(pil_rgb).unsqueeze(0).to(dev)
            with torch.inference_mode():
                if dev == "cuda":
                    with torch.autocast("cuda", dtype=torch.float16):
                        pred = model(inp)[-1].sigmoid()
                else:
                    pred = model(inp)[-1].sigmoid()
            matte_small = pred[0, 0].float().cpu().numpy()
            interp = cv2.INTER_AREA if (res > h and res > w) else cv2.INTER_LINEAR
            matte = np.clip(cv2.resize(matte_small, (w, h), interpolation=interp), 0.0, 1.0).astype(np.float32)
            return matte, {
                "ok": True,
                "device": dev,
                "resolution": [res, res],
                "used_lowlight_proxy": bool(used_lowlight_proxy),
            }
        except RuntimeError as exc:
            last_err = str(exc)
            _offload_model(model)
            if "out of memory" in last_err.lower():
                continue
            break
        except Exception as exc:
            last_err = str(exc)
            _offload_model(model)
            break
        finally:
            _offload_model(model)
    return None, {"ok": False, "reason": last_err or "birefnet_hr_failed"}


def _decontaminate_foreground_voronoi(
    rgb_u8: np.ndarray,
    alpha_f: np.ndarray,
) -> tuple[np.ndarray, int]:
    """Propage la couleur avant-plan opaque la plus proche sur les franges semi-transparentes."""
    out = rgb_u8.copy()
    opaque = alpha_f >= 0.97
    if int(opaque.sum()) >= 128:
        r_seed = max(2, min(5, min(rgb_u8.shape[:2]) // 350))
        k_seed = np.ones((2 * r_seed + 1, 2 * r_seed + 1), np.uint8)
        eroded = cv2.erode(opaque.astype(np.uint8), k_seed) > 0
        if int(eroded.sum()) >= 64:
            opaque = eroded
    if int(opaque.sum()) < 64:
        opaque = alpha_f >= 0.85
    if int(opaque.sum()) < 32:
        out[alpha_f <= 0.02] = 0
        return out, 0

    dist_op, lbl_vor = cv2.distanceTransformWithLabels(
        (~opaque).astype(np.uint8),
        cv2.DIST_L2,
        5,
        labelType=cv2.DIST_LABEL_PIXEL,
    )
    flat_opaque = np.flatnonzero(opaque.ravel())
    lut = np.zeros(int(lbl_vor.max()) + 1, dtype=np.int64)
    lut[lbl_vor.ravel()[flat_opaque]] = flat_opaque
    vor_rgb = out.reshape(-1, 3)[lut[lbl_vor.ravel()]].reshape(out.shape).astype(np.float32)

    max_dist = max(120.0, 0.08 * float(min(rgb_u8.shape[:2])))
    semi = (alpha_f > 0.02) & (alpha_f < 0.97) & (dist_op <= max_dist)
    fixed_px = int(semi.sum())
    if fixed_px > 0:
        # Plus alpha est faible, plus la couleur observée est contaminée par le fond :
        # remplacement complet sur cheveux très fins (alpha <= 0.55), transition douce vers 0.97.
        w_fg = np.clip((0.97 - alpha_f) / (0.97 - 0.55), 0.0, 1.0)[..., None]
        blended = w_fg * vor_rgb + (1.0 - w_fg) * out.astype(np.float32)
        out[semi] = np.clip(np.round(blended[semi]), 0, 255).astype(np.uint8)
    out[alpha_f <= 0.02] = 0
    return out, fixed_px


def decontaminate_foreground_alpha(rgb_u8: np.ndarray, alpha_u8: np.ndarray) -> np.ndarray:
    """Décontamine les bords semi-transparents via propagation Voronoï depuis l'intérieur opaque."""
    alpha_f = np.clip(np.asarray(alpha_u8, dtype=np.float32) / 255.0, 0.0, 1.0)
    rgb_clean, _ = _decontaminate_foreground_voronoi(np.asarray(rgb_u8, dtype=np.uint8), alpha_f)
    return rgb_clean


def _compute_portrait_crown_matte(rgb_proxy: np.ndarray) -> np.ndarray | None:
    """Estime le matte portrait continu (birefnet-portrait) pour protéger le sommet des cheveux sombres."""
    try:
        import rembg

        sess = _MODEL_CACHE.get("rembg_portrait")
        if sess is None:
            sess = rembg.new_session("birefnet-portrait")
            _MODEL_CACHE["rembg_portrait"] = sess
        res = rembg.remove(Image.fromarray(rgb_proxy, mode="RGB"), session=sess)
        return (np.asarray(res.convert("RGBA"), dtype=np.float32)[..., 3] / 255.0).astype(np.float32)
    except Exception:
        return None


def fuse_instance_sam2_and_hr_matting(
    rgb_np: np.ndarray,
    m_sam: np.ndarray,
    m_excl: np.ndarray | None,
    a_hr: np.ndarray | None,
    *,
    has_multiple_people: bool = False,
    framing_type: str | None = None,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Fusion SAM2Matting : cœur SAM2 protégé + halo cheveux HR-matting + exclusion stricte + décontamination."""
    arr = np.asarray(rgb_np, dtype=np.uint8)
    if arr.ndim == 2:
        arr = np.stack([arr, arr, arr], axis=-1)
    elif arr.shape[2] == 4:
        arr = arr[..., :3]
    h, w = arr.shape[:2]

    sam_f = np.clip(np.asarray(m_sam, dtype=np.float32), 0.0, 1.0)
    excl_f = (
        np.clip(np.asarray(m_excl, dtype=np.float32), 0.0, 1.0)
        if m_excl is not None
        else np.zeros((h, w), dtype=np.float32)
    )
    hr_f = np.clip(np.asarray(a_hr, dtype=np.float32), 0.0, 1.0) if a_hr is not None else None

    min_dim = min(h, w)
    sam_bin = (sam_f > 0.5).astype(np.uint8)

    # 1. Zone d'exclusion dure autour des passants/éléments étrangers
    if (excl_f > 0.5).any():
        r_excl = max(2, min(18, int(round(0.004 * min_dim))))
        k_excl = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r_excl + 1, 2 * r_excl + 1))
        excl_dil = cv2.dilate((excl_f > 0.5).astype(np.uint8), k_excl) > 0
        excl_hard = (excl_f > 0.55) | (excl_dil & (~((sam_f > 0.70) & (excl_f <= 0.35))))
    else:
        excl_hard = np.zeros((h, w), dtype=bool)

    # 2. Cœur intérieur protégé haute confiance (préserve 100 % des masques blancs, dents, vêtements blancs,
    # sans retenir les zones d'incertitude 0.50..0.82 de SAM2 256×256 quand BiRefNet_HR voit du fond net)
    r_core = max(2, min(20, int(round(0.008 * min_dim))))
    k_core = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r_core + 1, 2 * r_core + 1))
    sam_conf = (sam_f >= 0.80).astype(np.uint8)
    core = (cv2.erode(sam_conf, k_core) > 0) & (~excl_hard)
    if not core.any() and (sam_bin > 0).any():
        core = (cv2.erode(sam_bin, k_core) > 0) & (~excl_hard)
    if not core.any() and (sam_bin > 0).any():
        core = (sam_bin > 0) & (~excl_hard)

    # 2b. Complément portrait crânien & ombres sombres sur sujet unique (évite toute encoche au sommet de cheveux sombres)
    crown_applied = False
    crown_matte: np.ndarray | None = None
    w_upper_2d: np.ndarray | None = None
    a_port: np.ndarray | None = None
    if (
        not has_multiple_people
        and not excl_hard.any()
        and framing_type in ("head_closeup", "bust_portrait")
    ):
        seg_proxy, used_proxy_crown = _make_lowlight_seg_proxy(arr)
        _, lmk, face_sc = _detect_primary_face_yunet(seg_proxy)
        if lmk is not None and face_sc >= 0.62:
            eye_y = float(min(lmk[0][1], lmk[1][1]))
            band = max(12.0, 0.08 * float(h))
            yy_col = np.arange(h, dtype=np.float32)[:, None]
            w_up = np.clip((eye_y + band - yy_col) / (2.0 * band), 0.0, 1.0)
            a_port = _compute_portrait_crown_matte(seg_proxy) if (used_proxy_crown or hr_f is None) else None

            # Enveloppe propre SAM2 (filtrage des micro-marches 8x8) + portrait/HR proxy, puis solide au cœur
            k_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
            k_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21))
            sam_clean_bin = cv2.morphologyEx((sam_f >= 0.56).astype(np.uint8), cv2.MORPH_OPEN, k_open)
            base_crown_bin = sam_clean_bin > 0
            if a_port is not None:
                base_crown_bin = base_crown_bin | (a_port >= 0.55)
            elif hr_f is not None:
                base_crown_bin = base_crown_bin | (hr_f >= 0.55)
            closed_bin = cv2.morphologyEx(base_crown_bin.astype(np.uint8), cv2.MORPH_CLOSE, k_close) > 0
            dist_crown = cv2.distanceTransform(closed_bin.astype(np.uint8), cv2.DIST_L2, 5)
            rim_px = max(4.0, 0.004 * float(min_dim))
            crown_solid = np.clip(dist_crown / rim_px, 0.0, 1.0).astype(np.float32)
            if a_port is not None:
                crown_cand = np.maximum(crown_solid, a_port)
            elif hr_f is not None:
                crown_cand = np.maximum(crown_solid, hr_f)
            else:
                crown_cand = crown_solid
            crown_matte = np.clip(crown_cand, 0.0, 1.0).astype(np.float32)
            w_upper_2d = np.broadcast_to(w_up, (h, w)).copy()
            crown_applied = True

    # 3. Halo fin pour mèches de cheveux & bords détaillés (~2.8 % de min(H, W))
    r_hair = max(8, min(64, int(round(0.028 * min_dim))))
    ext_seed = sam_bin > 0
    if crown_applied and crown_matte is not None and w_upper_2d is not None:
        ext_seed = ext_seed | ((crown_matte > 0.55) & (w_upper_2d > 0.25))
    if hr_f is not None and not excl_hard.any() and core.any():
        # Sans passant à exclure, inclure uniquement les régions solides HR-matting (hr_f > 0.65)
        # connectées au cœur (protège les couronnes de cheveux sombres sans attirer le bruit de fond).
        _, hr_lbl = cv2.connectedComponents((hr_f > 0.65).astype(np.uint8), connectivity=8)
        core_hr_ids = set(np.unique(hr_lbl[core])) - {0}
        if core_hr_ids:
            ext_seed = ext_seed | np.isin(hr_lbl, list(core_hr_ids))

    d_out = cv2.distanceTransform((~ext_seed).astype(np.uint8), cv2.DIST_L2, 5)
    halo_valid = (d_out <= float(r_hair)) & (~excl_hard)
    halo_weight = np.clip((float(r_hair) - d_out) / max(1.0, 0.35 * float(r_hair)), 0.0, 1.0)

    if hr_f is not None:
        luma = 0.299 * arr[..., 0].astype(np.float32) + 0.587 * arr[..., 1].astype(np.float32) + 0.114 * arr[..., 2].astype(np.float32)
        sam_smooth = cv2.GaussianBlur(sam_f, (0, 0), 2.0)
        alpha = np.where(halo_valid, hr_f * halo_weight, 0.0).astype(np.float32)
        if crown_applied and crown_matte is not None and w_upper_2d is not None:
            alpha = np.where(
                halo_valid,
                np.maximum(alpha, crown_matte * w_upper_2d * halo_weight),
                0.0,
            ).astype(np.float32)
        if a_port is not None:
            # Dans les ombres profondes d'un portrait (ex. épaule/cheveux sombres en bas de cadre),
            # le modèle portrait évite les poches semi-transparentes grisâtres de BiRefNet_HR.
            dark_port = halo_valid & (luma < 45.0) & (a_port >= 0.78)
            alpha[dark_port] = np.maximum(alpha[dark_port], a_port[dark_port])
        # Élimine les oscillations de patchs sombres lorsque SAM2 et BiRefNet confirment l'avant-plan
        solid_agree = halo_valid & (sam_smooth >= 0.72) & (hr_f >= 0.55)
        alpha[solid_agree] = np.maximum(sam_smooth[solid_agree], hr_f[solid_agree])
        # Dans le cœur haute-confiance : préserve toujours les blancs/clairs internes (masque, dents, tissu)
        # sans retenir les points d'incertitude sombres 256×256 de SAM2 quand BiRefNet_HR voit du fond net.
        core_protect = core & ((hr_f >= 0.20) | ((sam_smooth >= 0.90) & (luma >= 120.0)))
        alpha[core_protect] = np.maximum(sam_smooth[core_protect], hr_f[core_protect])
    else:
        alpha = np.where(halo_valid & (sam_f > 0.05), sam_f, 0.0).astype(np.float32)
        if crown_applied and crown_matte is not None and w_upper_2d is not None:
            alpha = np.maximum(alpha, crown_matte * w_upper_2d * halo_weight)

    # 4. Stricte annulation hors enveloppe et dans la zone d'exclusion
    alpha[excl_hard | (~halo_valid)] = 0.0

    # Nettoyage des micro-éclats flottants totalement déconnectés du cœur
    bin_vis = (alpha > 0.06).astype(np.uint8)
    n_cc, cc_lbl, cc_stats, _ = cv2.connectedComponentsWithStats(bin_vis, connectivity=8)
    if n_cc > 2 and core.any():
        core_labels = set(np.unique(cc_lbl[core])) - {0}
        main_mask = np.isin(cc_lbl, list(core_labels))
        if main_mask.any():
            d_main = cv2.distanceTransform((~main_mask).astype(np.uint8), cv2.DIST_L2, 5)
            max_gap = max(6.0, 0.02 * float(min_dim))
            keep_mask = main_mask.copy()
            for idx in range(1, n_cc):
                if idx in core_labels:
                    continue
                m_idx = cc_lbl == idx
                if float(cc_stats[idx, cv2.CC_STAT_AREA]) >= 24.0 and float(d_main[m_idx].min()) <= max_gap:
                    keep_mask |= m_idx
            alpha = np.where(keep_mask, alpha, 0.0).astype(np.float32)

    alpha[alpha <= 0.045] = 0.0

    # 5. Décontamination de couleur avant-plan sur pixels semi-transparents
    rgb_decontam, decontam_px = _decontaminate_foreground_voronoi(arr, alpha)
    alpha_u8 = np.clip(np.round(alpha * 255.0), 0, 255).astype(np.uint8)
    rgb_decontam[alpha_u8 == 0] = 0

    return rgb_decontam, alpha_u8, {
        "ok": True,
        "used_hr_matte": hr_f is not None,
        "portrait_crown_applied": bool(crown_applied),
        "r_hair_px": int(r_hair),
        "r_core_px": int(r_core),
        "core_fraction": round(float(core.mean()), 4),
        "excl_fraction": round(float(excl_hard.mean()), 4),
        "fg_fraction": round(float((alpha_u8 > 127).mean()), 4),
        "semi_transparent_px": int(((alpha_u8 > 5) & (alpha_u8 < 245)).sum()),
        "decontaminated_px": int(decontam_px),
    }


def measure_sensor_noise(rgb_np: np.ndarray) -> dict[str, Any]:
    """Mesure objective du bruit capteur (Immerkaer luma, chrominance et part d'ombres)."""
    arr = np.asarray(rgb_np, dtype=np.uint8)
    if arr.ndim == 2:
        arr = np.stack([arr, arr, arr], axis=-1)
    elif arr.shape[2] == 4:
        arr = arr[..., :3]
    h, w = arr.shape[:2]
    if h < 16 or w < 16:
        return {"sigma_luma": 0.0, "chroma_hf_p90": 0.0, "dark_fraction": 0.0, "is_noisy": False}

    lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB).astype(np.float32)
    lum = lab[..., 0]
    k_imm = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], dtype=np.float64)
    conv = cv2.filter2D(lum.astype(np.float64), cv2.CV_64F, k_imm)
    sigma_luma = float(np.sum(np.abs(conv)) * math.sqrt(0.5 * math.pi) / max(1.0, 6.0 * (w - 2) * (h - 2)))

    gx = cv2.Scharr(lum, cv2.CV_32F, 1, 0) / 16.0
    gy = cv2.Scharr(lum, cv2.CV_32F, 0, 1) / 16.0
    smooth = np.hypot(gx, gy) < 3.5
    if int(smooth.sum()) >= 64:
        res_a = np.abs(lab[..., 1] - cv2.GaussianBlur(lab[..., 1], (0, 0), 2.0))
        res_b = np.abs(lab[..., 2] - cv2.GaussianBlur(lab[..., 2], (0, 0), 2.0))
        chroma_hf_p90 = float(0.5 * (np.percentile(res_a[smooth], 90) + np.percentile(res_b[smooth], 90)))
    else:
        chroma_hf_p90 = 0.0

    dark_fraction = float((lum < 45.0).mean())
    luma_median = float(np.median(lum))
    is_noisy = bool(
        sigma_luma >= 1.25
        or chroma_hf_p90 >= 1.35
        or (dark_fraction >= 0.35 and luma_median < 65.0)
    )
    return {
        "sigma_luma": round(sigma_luma, 4),
        "chroma_hf_p90": round(chroma_hf_p90, 4),
        "dark_fraction": round(dark_fraction, 4),
        "luma_median": round(luma_median, 2),
        "is_noisy": is_noisy,
    }


def _load_spandrel_model(path: Path, cache_key: str, device: str):
    if cache_key in _MODEL_CACHE:
        model = _MODEL_CACHE[cache_key]
        model.to(device)
        return model
    import spandrel

    model = spandrel.ModelLoader(device=device).load_from_file(str(path))
    model.eval()
    _MODEL_CACHE[cache_key] = model
    return model


def _make_tile_weight_2d(
    th: int,
    tw: int,
    overlap: int,
    *,
    fade_top: bool,
    fade_bottom: bool,
    fade_left: bool,
    fade_right: bool,
) -> np.ndarray:
    """Fenêtre de Hann 2D garantissant des raccords C1 sans aucune ligne de couture."""
    wy = np.ones(th, dtype=np.float32)
    wx = np.ones(tw, dtype=np.float32)
    ov_y = min(overlap, th // 2)
    ov_x = min(overlap, tw // 2)
    if ov_y > 1:
        ramp_y = (0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, ov_y, endpoint=False)))).astype(np.float32)
        if fade_top:
            wy[:ov_y] *= np.maximum(ramp_y, 1e-3)
        if fade_bottom:
            wy[-ov_y:] *= np.maximum(ramp_y[::-1], 1e-3)
    if ov_x > 1:
        ramp_x = (0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, ov_x, endpoint=False)))).astype(np.float32)
        if fade_left:
            wx[:ov_x] *= np.maximum(ramp_x, 1e-3)
        if fade_right:
            wx[-ov_x:] *= np.maximum(ramp_x[::-1], 1e-3)
    return np.outer(wy, wx)[..., None]


def _run_nafnet_tiled(
    model: Any,
    img_01: np.ndarray,
    device: str,
    tile: int = 512,
    overlap: int = 48,
) -> np.ndarray:
    import torch

    h, w = img_01.shape[:2]
    eff_tile = max(64, int(tile))
    eff_ov = max(0, min(int(overlap), eff_tile // 3))
    stride = max(16, eff_tile - eff_ov)

    if h <= eff_tile and w <= eff_tile:
        ten = torch.from_numpy(img_01.transpose(2, 0, 1)).unsqueeze(0).to(device=device, dtype=torch.float32)
        with torch.inference_mode():
            pred = model(ten).clamp(0.0, 1.0)[0].detach().cpu().numpy().transpose(1, 2, 0)
        return pred.astype(np.float32)

    y_starts = list(range(0, max(1, h - eff_tile + 1), stride))
    if not y_starts or (y_starts[-1] + eff_tile) < h:
        y_starts.append(max(0, h - eff_tile))
    x_starts = list(range(0, max(1, w - eff_tile + 1), stride))
    if not x_starts or (x_starts[-1] + eff_tile) < w:
        x_starts.append(max(0, w - eff_tile))

    accum = np.zeros((h, w, 3), dtype=np.float32)
    weight_sum = np.zeros((h, w, 1), dtype=np.float32)

    with torch.inference_mode():
        for yi, y0 in enumerate(y_starts):
            y1 = min(h, y0 + eff_tile)
            for xi, x0 in enumerate(x_starts):
                x1 = min(w, x0 + eff_tile)
                patch = img_01[y0:y1, x0:x1]
                ten = torch.from_numpy(patch.transpose(2, 0, 1)).unsqueeze(0).to(device=device, dtype=torch.float32)
                pred = model(ten).clamp(0.0, 1.0)[0].detach().cpu().numpy().transpose(1, 2, 0)
                w2d = _make_tile_weight_2d(
                    y1 - y0,
                    x1 - x0,
                    eff_ov,
                    fade_top=yi > 0,
                    fade_bottom=yi < len(y_starts) - 1,
                    fade_left=xi > 0,
                    fade_right=xi < len(x_starts) - 1,
                )
                accum[y0:y1, x0:x1] += pred * w2d
                weight_sum[y0:y1, x0:x1] += w2d

    return np.clip(accum / np.maximum(weight_sum, 1e-6), 0.0, 1.0).astype(np.float32)


def _tenengrad_clean(rgb_u8: np.ndarray) -> float:
    """Tenengrad pré-filtré sigma=0.75 pour mesurer les vrais contours sans biais de grain ISO."""
    lum = cv2.cvtColor(rgb_u8, cv2.COLOR_RGB2GRAY).astype(np.float32)
    lum_s = cv2.GaussianBlur(lum, (0, 0), 0.75)
    gx = cv2.Scharr(lum_s, cv2.CV_32F, 1, 0) / 16.0
    gy = cv2.Scharr(lum_s, cv2.CV_32F, 0, 1) / 16.0
    return float(np.mean(gx * gx + gy * gy))


def deblur_and_denoise_nafnet(
    rgb_np: np.ndarray,
    *,
    do_denoise: bool = False,
    do_deblur: bool = True,
    tile: int = 512,
    overlap: int = 48,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Débruitage capteur (NAFNet-SIDD) et défloutage aveugle (NAFNet-REDS) par tuilage Hann."""
    arr = np.asarray(rgb_np, dtype=np.uint8)
    if arr.ndim == 2:
        arr = np.stack([arr, arr, arr], axis=-1)
    elif arr.shape[2] == 4:
        arr = arr[..., :3]

    avail = frontier_models_available()
    run_denoise = bool(do_denoise and avail["nafnet_sidd"])
    run_deblur = bool(do_deblur and avail["nafnet_reds"])
    if not (run_denoise or run_deblur):
        return arr.copy(), {"applied": False, "reason": "disabled_or_unavailable"}

    device = _select_torch_device()
    cur_f = arr.astype(np.float32) / 255.0
    stages: list[str] = []
    ten_ref_u8 = arr
    sidd_model = None
    reds_model = None

    try:
        if run_denoise:
            sidd_model = _load_spandrel_model(_NAFNET_SIDD_PATH, "nafnet_sidd", device)
            sidd_f = _run_nafnet_tiled(sidd_model, cur_f, device, tile=tile, overlap=overlap)
            _offload_model(sidd_model)
            # Mix contrôlé (85% SIDD / 15% source si déblur suit, 75% sinon) pour garder le micro-grain naturel
            mix = 0.85 if run_deblur else 0.75
            cur_f = np.clip(mix * sidd_f + (1.0 - mix) * cur_f, 0.0, 1.0).astype(np.float32)
            ten_ref_u8 = np.clip(np.round(cur_f * 255.0), 0, 255).astype(np.uint8)
            stages.append(f"NAFNet-SIDD-width32:{device}")

        ten_before = _tenengrad_clean(ten_ref_u8)

        if run_deblur:
            reds_model = _load_spandrel_model(_NAFNET_REDS_PATH, "nafnet_reds", device)
            cur_f = _run_nafnet_tiled(reds_model, cur_f, device, tile=tile, overlap=overlap)
            _offload_model(reds_model)
            stages.append(f"NAFNet-REDS-width64:{device}")

        out_u8 = np.clip(np.round(cur_f * 255.0), 0, 255).astype(np.uint8)

        # Contrôle de stabilité chromatique basse fréquence en CIE Lab
        lab_in = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB).astype(np.float32)
        lab_out = cv2.cvtColor(out_u8, cv2.COLOR_RGB2LAB).astype(np.float32)
        chroma_shift = float(
            np.mean(np.hypot(lab_out[..., 1] - lab_in[..., 1], lab_out[..., 2] - lab_in[..., 2]))
        )
        if chroma_shift > 3.5:
            ab_corr = cv2.GaussianBlur(lab_in[..., 1:] - lab_out[..., 1:], (0, 0), 9.0)
            lab_out[..., 1:] = np.clip(lab_out[..., 1:] + ab_corr, 0.0, 255.0)
            out_u8 = cv2.cvtColor(np.round(lab_out).astype(np.uint8), cv2.COLOR_LAB2RGB)
            chroma_shift = float(
                np.mean(np.hypot(lab_out[..., 1] - lab_in[..., 1], lab_out[..., 2] - lab_in[..., 2]))
            )

        ten_after = _tenengrad_clean(out_u8)
        ten_gain = ten_after / max(ten_before, 1e-6)

        return out_u8, {
            "applied": True,
            "stages": stages,
            "device": device,
            "tenengrad_before": round(ten_before, 3),
            "tenengrad_after": round(ten_after, 3),
            "tenengrad_gain": round(ten_gain, 3),
            "chroma_delta_lab": round(chroma_shift, 3),
        }
    finally:
        _offload_model(sidd_model)
        _offload_model(reds_model)


def _find_yunet_onnx() -> str | None:
    env_p = os.environ.get("AURORA_YUNET_ONNX", "").strip()
    if env_p and os.path.isfile(env_p):
        return env_p
    face_dir = os.environ.get("AURORA_FACE_CKPT_DIR") or os.path.expanduser("~/.cache/aurora/face_restore")
    cand = os.path.join(face_dir, "face_detection_yunet_2023mar.onnx")
    if os.path.isfile(cand):
        return cand
    try:
        import face_restore

        return face_restore.ensure_asset("face_detection_yunet_2023mar.onnx", allow_download=True)
    except Exception:
        return None


def _detect_primary_face_yunet(
    rgb_np: np.ndarray,
    conf: float = 0.62,
) -> tuple[tuple[int, int, int, int] | None, np.ndarray | None, float]:
    model_path = _find_yunet_onnx()
    if not model_path:
        return None, None, 0.0
    bgr = cv2.cvtColor(rgb_np, cv2.COLOR_RGB2BGR)
    best_bbox: tuple[int, int, int, int] | None = None
    best_lmk: np.ndarray | None = None
    best_score = -1.0

    for sc in (1.0, 0.5, 0.25, 2.0, 4.0):
        probe = bgr
        if sc != 1.0:
            interp = cv2.INTER_AREA if sc < 1.0 else cv2.INTER_CUBIC
            probe = cv2.resize(bgr, None, fx=sc, fy=sc, interpolation=interp)
        ph, pw = probe.shape[:2]
        if min(ph, pw) < 64:
            continue
        try:
            det = cv2.FaceDetectorYN.create(model_path, "", (pw, ph), conf, 0.3, 5000)
            _, faces = det.detect(probe)
        except cv2.error:
            continue
        if faces is None or len(faces) == 0:
            continue
        cand = max(faces, key=lambda f: float(f[2]) * float(f[3]))
        score = float(cand[-1])
        if score > best_score:
            best_score = score
            x, y, fw, fh = [float(v) / sc for v in cand[:4]]
            best_bbox = (int(round(x)), int(round(y)), int(round(fw)), int(round(fh)))
            best_lmk = np.array(cand[4:14], dtype=np.float32).reshape(5, 2) / float(sc)
        if best_score >= 0.90:
            break

    if best_lmk is None or best_score < conf:
        return None, None, 0.0
    eye_dist = float(np.linalg.norm(best_lmk[1] - best_lmk[0]))
    if eye_dist < 8.0:
        return None, None, 0.0
    return best_bbox, best_lmk, best_score


def _c2_elliptical_face_mask_512() -> np.ndarray:
    """Masque elliptique C2 strictement nul aux bords du canevas 512×512 (zéro couture carrée)."""
    yy, xx = np.mgrid[0:512, 0:512].astype(np.float32)
    cx, cy = 256.0, 286.0
    rx, ry = 186.0, 222.0
    r = np.sqrt(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2)
    t = np.clip((0.98 - r) / (0.98 - 0.52), 0.0, 1.0)
    # Polynôme quintique C2 : t^3 * (10 - 15t + 6t^2)
    mask = (t * t * t) * (10.0 - 15.0 * t + 6.0 * t * t)
    mask[0, :] = 0.0
    mask[-1, :] = 0.0
    mask[:, 0] = 0.0
    mask[:, -1] = 0.0
    return mask.astype(np.float32)


def _infer_gfpgan_spandrel(desc: Any, rgb512_u8: np.ndarray, device: str) -> np.ndarray:
    """Exécute GFPGANv1.4 chargé via spandrel avec respect exact du domaine [-1, 1] RGB."""
    import torch

    t01 = torch.from_numpy(rgb512_u8.astype(np.float32) / 255.0).permute(2, 0, 1).unsqueeze(0).to(
        device=device, dtype=torch.float32
    )
    arch_id = getattr(getattr(desc, "architecture", None), "id", "")
    is_gfpgan = arch_id == "GFPGAN" or hasattr(desc.model, "stylegan_decoder")
    with torch.inference_mode():
        if is_gfpgan:
            # GFPGANv1Clean attend [-1, 1] RGB et renvoie [-1, 1] RGB ;
            # desc(t) de spandrel clamperait à [0, 1] et écraserait les valeurs sombres.
            out_raw = desc.model(t01 * 2.0 - 1.0)[0]
            out_01 = (out_raw.clamp(-1.0, 1.0) + 1.0) * 0.5
        else:
            out_01 = desc(t01).clamp(0.0, 1.0)
    out_np = out_01[0].detach().cpu().numpy().transpose(1, 2, 0)
    return np.clip(np.round(out_np * 255.0), 0, 255).astype(np.uint8)


def restore_face_identity_locked(
    rgb_np: np.ndarray,
    *,
    fidelity_weight: float = 0.76,
    skip_if_masked: bool = False,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Restaure un visage humain par GFPGANv1.4 avec verrouillage mathématique d'identité et teinte Lab."""
    arr = np.asarray(rgb_np, dtype=np.uint8)
    if arr.ndim == 2:
        arr = np.stack([arr, arr, arr], axis=-1)
    elif arr.shape[2] == 4:
        arr = arr[..., :3]

    if skip_if_masked:
        return arr.copy(), {"applied": False, "reason": "skip_if_masked"}
    if not frontier_models_available()["gfpgan"]:
        return arr.copy(), {"applied": False, "reason": "gfpgan_unavailable"}

    bbox, landmarks, face_score = _detect_primary_face_yunet(arr)
    if landmarks is None or bbox is None:
        return arr.copy(), {"applied": False, "reason": "no_reliable_face"}

    affine, _ = cv2.estimateAffinePartial2D(landmarks, _FFHQ_TEMPLATE_512, method=cv2.LMEDS)
    if affine is None:
        return arr.copy(), {"applied": False, "reason": "alignment_failed"}

    aligned_512 = cv2.warpAffine(
        arr,
        affine,
        (512, 512),
        flags=cv2.INTER_LANCZOS4,
        borderMode=cv2.BORDER_REFLECT_101,
    )

    device = _select_torch_device()
    model = None
    try:
        model = _load_spandrel_model(_GFPGAN_PATH, "gfpgan", device)
        gfpgan_512 = _infer_gfpgan_spandrel(model, aligned_512, device)
    finally:
        _offload_model(model)

    # Cohérence structurelle basse fréquence (corrélation de Pearson dans le cœur facial)
    mask_512 = _c2_elliptical_face_mask_512()
    core_sel = mask_512 > 0.35

    lum_orig = cv2.GaussianBlur(cv2.cvtColor(aligned_512, cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 6.0)
    lum_gfp = cv2.GaussianBlur(cv2.cvtColor(gfpgan_512, cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 6.0)
    vo = lum_orig[core_sel] - float(lum_orig[core_sel].mean())
    vg = lum_gfp[core_sel] - float(lum_gfp[core_sel].mean())
    denom = float(np.linalg.norm(vo) * np.linalg.norm(vg))
    ncc_lowfreq = float(np.dot(vo, vg) / denom) if denom > 1e-6 else 0.0

    w_req = float(np.clip(fidelity_weight, 0.0, 1.0))
    w_eff = max(w_req, 0.86) if ncc_lowfreq < 0.92 else w_req

    # Verrouillage d'identité séparé en fréquence :
    # - Basses fréquences (géométrie faciale, proportions, ombres) : verrouillées à w_eff
    # - Hautes fréquences (cils, iris, sourcils, grain des lèvres) : restaurées depuis GFPGAN
    #   proportionnellement à la confiance structurelle ncc_lowfreq, tout en respectant w_req=1.0
    orig_f = aligned_512.astype(np.float32)
    gfp_f = gfpgan_512.astype(np.float32)
    orig_low = cv2.GaussianBlur(orig_f, (0, 0), 4.5)
    gfp_low = cv2.GaussianBlur(gfp_f, (0, 0), 4.5)
    orig_hf = orig_f - orig_low
    gfp_hf = gfp_f - gfp_low

    if ncc_lowfreq < 0.92 or w_req >= 0.95:
        w_hf = w_eff
    else:
        conf_scale = float(np.clip((ncc_lowfreq - 0.92) / 0.06, 0.0, 1.0))
        w_hf_target = max(0.24, 1.0 - 1.85 * (1.0 - w_req))
        w_hf = w_eff - conf_scale * (w_eff - min(w_eff, w_hf_target))

    blended_f = (w_eff * orig_low + (1.0 - w_eff) * gfp_low) + (w_hf * orig_hf + (1.0 - w_hf) * gfp_hf)
    blended_512 = np.clip(np.round(blended_f), 0.0, 255.0).astype(np.uint8)

    lab_orig = cv2.cvtColor(aligned_512, cv2.COLOR_RGB2LAB).astype(np.float32)
    lab_blend = cv2.cvtColor(blended_512, cv2.COLOR_RGB2LAB).astype(np.float32)
    ab_delta_low = cv2.GaussianBlur(lab_orig[..., 1:] - lab_blend[..., 1:], (0, 0), 12.0)
    lab_blend[..., 1:] = np.clip(lab_blend[..., 1:] + ab_delta_low, 0.0, 255.0)
    locked_512 = cv2.cvtColor(np.round(lab_blend).astype(np.uint8), cv2.COLOR_LAB2RGB)

    chroma_delta_lab = float(
        np.mean(
            np.hypot(
                lab_blend[..., 1][core_sel] - lab_orig[..., 1][core_sel],
                lab_blend[..., 2][core_sel] - lab_orig[..., 2][core_sel],
            )
        )
    )
    ten_before = _tenengrad_clean(aligned_512)
    ten_after = _tenengrad_clean(locked_512)
    ten_gain = ten_after / max(ten_before, 1e-6)

    # Re-projection inverse sans couture : préserve les hautes fréquences natives au-delà de 512 px
    h, w = arr.shape[:2]
    residual_512 = locked_512.astype(np.float32) - aligned_512.astype(np.float32)
    inv_residual = cv2.warpAffine(
        residual_512,
        affine,
        (w, h),
        flags=cv2.INTER_LANCZOS4 | cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0.0, 0.0, 0.0),
    )
    inv_mask = cv2.warpAffine(
        mask_512,
        affine,
        (w, h),
        flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0.0,
    )
    inv_mask = np.clip(inv_mask, 0.0, 1.0)[..., None]

    out_f = arr.astype(np.float32) + inv_mask * inv_residual
    out_u8 = np.clip(np.round(out_f), 0, 255).astype(np.uint8)

    return out_u8, {
        "applied": True,
        "device": device,
        "face_score": round(float(face_score), 4),
        "face_bbox": list(bbox),
        "fidelity_weight_requested": round(w_req, 3),
        "fidelity_weight_used": round(w_eff, 3),
        "ncc_lowfreq": round(ncc_lowfreq, 4),
        "chroma_delta_lab": round(chroma_delta_lab, 4),
        "tenengrad_before": round(ten_before, 3),
        "tenengrad_after": round(ten_after, 3),
        "tenengrad_gain": round(ten_gain, 3),
    }
