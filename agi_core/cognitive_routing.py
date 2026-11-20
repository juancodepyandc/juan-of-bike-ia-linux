"""Routage cognitif multi-modèles et calibration d'effort par phase.

Ce module différencie dynamiquement le modèle Ollama et les hyperparamètres
d'inférence (`think`, `temperature`, `num_predict`, budget de réflexion) selon
quatre phases cognitives (`research`, `reflection`, `test`, `correction`) et
quatre niveaux d'effort (`low`, `medium`, `high`, `max`).

Garde-fous anti-régression :
  - Repli propre sur `parent_model` en mode hors-ligne ou fixture de test
    lorsque `installed_models` est vide et qu'aucune surcharge explicite
    (`requested_model`, `AURORA_PHASE_MODELS`) n'est fournie, tout en
    calibrant `effort`, `think`, `temperature` et `num_predict`.
  - Respect du budget mémoire/RAM : évite de sélectionner des poids ~50 Gio
    (ex. `qwen3-coder-next`) sur une machine à RAM limitée sauf s'ils sont déjà
    résidents (`loaded_models`) ou que la RAM libre est suffisante.
  - Prévention du biais d'auto-confirmation lors de la phase `test` : évite de
    vérifier avec le même modèle que le brouillon quand un autre vérificateur
    est installé.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
import re
from typing import Any, Iterable
import unicodedata

COGNITIVE_PHASES: tuple[str, ...] = ("research", "reflection", "test", "correction")
EFFORT_LEVELS: tuple[str, ...] = ("low", "medium", "high", "max")

_PHASE_EFFORT_PROFILES: dict[tuple[str, str], dict[str, Any]] = {
    ("research", "low"): {"think": False, "temperature": 0.15, "num_predict": 1024},
    ("research", "medium"): {"think": False, "temperature": 0.20, "num_predict": 2048},
    ("research", "high"): {"think": True, "temperature": 0.25, "num_predict": 4096},
    ("research", "max"): {"think": True, "temperature": 0.25, "num_predict": 6144},
    ("reflection", "low"): {"think": False, "temperature": 0.20, "num_predict": 1536},
    ("reflection", "medium"): {"think": True, "temperature": 0.25, "num_predict": 3072},
    ("reflection", "high"): {"think": True, "temperature": 0.30, "num_predict": 6144},
    ("reflection", "max"): {"think": True, "temperature": 0.35, "num_predict": 8192},
    ("test", "low"): {"think": False, "temperature": 0.0, "num_predict": 1024},
    ("test", "medium"): {"think": False, "temperature": 0.0, "num_predict": 2048},
    ("test", "high"): {"think": True, "temperature": 0.0, "num_predict": 4096},
    ("test", "max"): {"think": True, "temperature": 0.0, "num_predict": 6144},
    ("correction", "low"): {"think": False, "temperature": 0.05, "num_predict": 2048},
    ("correction", "medium"): {"think": True, "temperature": 0.05, "num_predict": 3072},
    ("correction", "high"): {"think": True, "temperature": 0.05, "num_predict": 6144},
    ("correction", "max"): {"think": True, "temperature": 0.05, "num_predict": 8192},
}

_CALL_SITE_DEFAULTS: dict[str, tuple[str, str]] = {
    "_review_completion": ("reflection", "high"),
    "completion_review": ("reflection", "high"),
    "_propose_completion_audit": ("test", "high"),
    "request_audit": ("test", "high"),
    "_recover_stagnation": ("correction", "max"),
    "recovery": ("correction", "max"),
    "completion_proposal": ("reflection", "low"),
}

_CORRECTION_RE = re.compile(
    r"\b(?:fix|repair|patch|debug|remediate|correct(?:or|ion)?|corriger|reparer|resoudre|"
    r"rescuer|stagnation|regression|erreur|bug|failure|echec|recovery|refactor)\b"
)
_TEST_RE = re.compile(
    r"\b(?:test(?:s|ing)?|audit(?:or|ing)?|verify|verifier|verificateur|validate|valider|"
    r"validator|check|assert(?:ion)?|qa|eval(?:uator)?|benchmark|sandbox|critic|red[- ]?team|"
    r"prober|preuve|sympy|z3|holdout|fidelity|compliance)\b"
)
_REFLECTION_RE = re.compile(
    r"\b(?:plan(?:ner|ning)?|architect(?:e|ure)?|design|conception|strategie|strategy|"
    r"decompose|analyse(?:r)?|analyze|review|synthese|synthesis|orchestr(?:e|ator)?|"
    r"lead|decide|arbitrage|first[- ]principles|premiers principes|raisonnement|reason|hypothesis)\b"
)
_RESEARCH_RE = re.compile(
    r"\b(?:search|recherche(?:r)?|discover|decouvrir|explore|inspect(?:ion|er)?|list(?:ing)?|"
    r"read(?:er)?|lire|fetch|scrape|collect|gather|recon|inventaire|catalog|probe|observer|"
    r"extract(?:or)?|transcrib(?:e|er)|context[- ]injector)\b"
)
_MAX_EFFORT_RE = re.compile(
    r"\b(?:max|critique|critical|exhaustive|exhaustif|approfondi|profond|deep|"
    r"root[- ]cause|cause racine|zero[- ]day|0-day|stagnation|complexe)\b"
)
_LIGHT_EFFORT_RE = re.compile(
    r"\b(?:simple|quick|rapide|leger|brief|court|trivial|ping|status|list)\b"
)


def _norm_text(text: str) -> str:
    return unicodedata.normalize("NFKD", (text or "").casefold()).encode("ascii", "ignore").decode()


@dataclass(frozen=True)
class CognitiveRoute:
    phase: str
    effort: str
    model: str
    parent_model: str
    route_source: str
    think: bool
    temperature: float
    num_predict: int
    context_tokens: int | None
    extra_options: dict[str, Any]
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def infer_cognitive_phase(
    task: str = "",
    explicit_phase: str = "",
    explicit_effort: str = "",
    agent_definition: dict[str, Any] | None = None,
    call_site: str = "",
) -> tuple[str, str]:
    """Déduit `(phase, effort)` depuis les surcharges explicites, le site d'appel,
    la définition d'agent ou l'intention générale de la tâche."""
    norm_phase = (explicit_phase or "").strip().lower()
    norm_effort = (explicit_effort or "").strip().lower()
    if norm_phase not in COGNITIVE_PHASES:
        norm_phase = ""
    if norm_effort not in EFFORT_LEVELS:
        norm_effort = ""

    site_key = (call_site or "").strip()
    if site_key in _CALL_SITE_DEFAULTS:
        s_phase, s_effort = _CALL_SITE_DEFAULTS[site_key]
        norm_phase = norm_phase or s_phase
        norm_effort = norm_effort or s_effort

    if agent_definition and isinstance(agent_definition, dict):
        ag_phase = str(agent_definition.get("cognitive_phase") or "").strip().lower()
        ag_effort = str(agent_definition.get("effort_level") or "").strip().lower()
        if not norm_phase and ag_phase in COGNITIVE_PHASES:
            norm_phase = ag_phase
        if not norm_effort and ag_effort in EFFORT_LEVELS:
            norm_effort = ag_effort
        if not norm_phase:
            ag_blob = _norm_text(
                " ".join(
                    str(agent_definition.get(k) or "")
                    for k in ("name", "feature", "role_type", "description", "role")
                )
            )
            if _CORRECTION_RE.search(ag_blob):
                norm_phase = "correction"
                norm_effort = norm_effort or ("max" if "rescuer" in ag_blob or "patcher" in ag_blob else "high")
            elif _TEST_RE.search(ag_blob):
                norm_phase = "test"
                norm_effort = norm_effort or "high"
            elif agent_definition.get("role_type") in {"orchestrator", "master"} or _REFLECTION_RE.search(ag_blob):
                norm_phase = "reflection"
                norm_effort = norm_effort or "high"
            elif _RESEARCH_RE.search(ag_blob) or agent_definition.get("permissions") == "SAFE":
                norm_phase = "research"
                norm_effort = norm_effort or "low"

    task_norm = _norm_text(task)
    if not norm_phase and task_norm:
        if _CORRECTION_RE.search(task_norm):
            norm_phase = "correction"
            norm_effort = norm_effort or ("max" if _MAX_EFFORT_RE.search(task_norm) else "high")
        elif _TEST_RE.search(task_norm):
            norm_phase = "test"
            norm_effort = norm_effort or ("medium" if _LIGHT_EFFORT_RE.search(task_norm) else "high")
        elif _REFLECTION_RE.search(task_norm):
            norm_phase = "reflection"
            norm_effort = norm_effort or ("max" if _MAX_EFFORT_RE.search(task_norm) else "high")
        elif _RESEARCH_RE.search(task_norm):
            norm_phase = "research"
            norm_effort = norm_effort or ("low" if _LIGHT_EFFORT_RE.search(task_norm) or len(task_norm) < 120 else "medium")

    if not norm_phase:
        norm_phase = "reflection"

    if not norm_effort:
        if norm_phase == "research":
            norm_effort = "low" if len(task_norm) < 120 else "medium"
        elif norm_phase == "reflection":
            norm_effort = "max" if _MAX_EFFORT_RE.search(task_norm) else "high"
        elif norm_phase == "test":
            norm_effort = "high"
        else:
            norm_effort = "max" if _MAX_EFFORT_RE.search(task_norm) else "high"

    return norm_phase, norm_effort


def _parse_phase_model_overrides() -> dict[str, str]:
    raw = os.environ.get("AURORA_PHASE_MODELS", "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(k).strip().lower(): str(v).strip() for k, v in parsed.items() if isinstance(v, str) and v.strip()}


def _normalize_models(items: Iterable[Any]) -> tuple[list[str], dict[str, int]]:
    names: list[str] = []
    sizes: dict[str, int] = {}
    for item in items or ():
        if isinstance(item, str) and item.strip():
            name = item.strip()
            if name not in names:
                names.append(name)
        elif isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip():
            name = item["name"].strip()
            if name not in names:
                names.append(name)
            sz = item.get("size")
            if isinstance(sz, int) and sz > 0:
                sizes[name] = sz
    return names, sizes


def _estimated_footprint_bytes(name: str, known_sizes: dict[str, int]) -> int:
    if name in known_sizes:
        return known_sizes[name]
    low = name.lower()
    if any(tag in low for tag in ("coder-next", "qwen-cyber", "70b", "72b")):
        return 50 * 1024**3
    if any(tag in low for tag in ("32b", "30b", "27b")):
        return 18 * 1024**3
    if any(tag in low for tag in ("14b", "16b")):
        return 10 * 1024**3
    if any(tag in low for tag in ("8b", "7b", "9b")):
        return 6 * 1024**3
    return 8 * 1024**3


def _is_embedding_model(name: str) -> bool:
    low = name.lower()
    return "embed" in low and "vl" not in low and "coder" not in low


def _candidate_patterns(phase: str, effort: str, module: str) -> list[str]:
    mod = (module or "").strip().lower()
    is_visual = mod in {"3d", "image", "drawing", "video"}
    if phase == "research":
        if effort in {"low", "medium"}:
            return [
                "qwen3-vl:8b-instruct",
                "qwen3-vl:8b",
                ":8b",
                ":7b",
                ":9b",
                "orcarouter/qwen3.8-27b",
                "qwen3-vl:30b",
            ]
        return [
            "qwen3-vl:30b" if is_visual else "orcarouter/qwen3.8-27b",
            "orcarouter/qwen3.8-27b",
            "qwen3-vl:30b",
            "qwen3-vl:8b-instruct",
            "qwen3-vl:8b",
            "deepseek-r1:32b",
        ]
    if phase == "reflection":
        if effort in {"low", "medium"}:
            return [
                "orcarouter/qwen3.8-27b",
                "qwen3-vl:8b-instruct",
                "qwen3-vl:8b",
                "deepseek-r1:32b",
                "qwen3-coder:30b",
            ]
        return [
            "deepseek-r1:32b",
            "orcarouter/qwen3.8-27b",
            "qwen3-vl:30b" if is_visual else "qwen3-coder-next",
            "qwen3-coder-next",
            "qwen3-coder:30b",
            "qwen3-vl:30b",
        ]
    if phase == "test":
        return [
            "qwen3-coder:30b",
            "deepseek-r1:32b",
            "orcarouter/qwen3.8-27b",
            "qwen3-vl:30b" if is_visual else "qwen3-vl:8b-instruct",
            "qwen3-vl:8b",
        ]
    # correction
    if effort in {"low", "medium"}:
        return [
            "qwen3-coder:30b",
            "orcarouter/qwen3.8-27b",
            "qwen3-vl:8b-instruct",
            "qwen3-vl:8b",
        ]
    return [
        "qwen3-coder:30b",
        "qwen3-coder-next",
        "orcarouter/qwen3.8-27b",
        "qwen3-vl:30b" if is_visual else "deepseek-r1:32b",
        "deepseek-r1:32b",
    ]


def _pick_from_catalog(
    patterns: list[str],
    installed: list[str],
    known_sizes: dict[str, int],
    loaded_set: set[str],
    *,
    available_ram_bytes: int | None,
    avoid_model: str,
) -> str | None:
    usable = [m for m in installed if not _is_embedding_model(m)]
    if not usable:
        return None

    def fits_memory(name: str) -> bool:
        if name in loaded_set or available_ram_bytes is None:
            return True
        footprint = _estimated_footprint_bytes(name, known_sizes)
        # Keep safe OS headroom (~4 GiB) unless only large models exist
        return footprint <= max(4 * 1024**3, available_ram_bytes - 2 * 1024**3)

    ranked: list[str] = []
    for pat in patterns:
        p_low = pat.lower()
        matches = [m for m in usable if p_low in m.lower() and m not in ranked]
        # Prefer already-loaded model within the exact same pattern tier
        matches.sort(key=lambda m: (m not in loaded_set, m))
        for m in matches:
            if fits_memory(m):
                ranked.append(m)

    if not ranked:
        # Try without strict memory cap if nothing fit, or pick any usable
        for pat in patterns:
            p_low = pat.lower()
            for m in usable:
                if p_low in m.lower() and m not in ranked:
                    ranked.append(m)
        if not ranked:
            ranked = list(usable)

    if avoid_model and len(ranked) > 1:
        filtered = [m for m in ranked if m != avoid_model]
        if filtered:
            return filtered[0]
    return ranked[0] if ranked else None


def resolve_cognitive_route(
    parent_model: str,
    phase: str,
    effort: str,
    *,
    requested_model: str = "",
    installed_models: Iterable[Any] = (),
    loaded_models: Iterable[Any] = (),
    agent_definition: dict[str, Any] | None = None,
    module: str = "",
    policy: Any = None,
    available_ram_bytes: int | None = None,
    avoid_model: str = "",
) -> CognitiveRoute:
    """Résout le couple `(model, options)` adapté à la phase cognitive et à l'effort."""
    clean_phase = phase.strip().lower() if phase and phase.strip().lower() in COGNITIVE_PHASES else "reflection"
    clean_effort = effort.strip().lower() if effort and effort.strip().lower() in EFFORT_LEVELS else "medium"
    profile = _PHASE_EFFORT_PROFILES[(clean_phase, clean_effort)]
    think = bool(profile["think"])
    temperature = float(profile["temperature"])
    num_predict = int(profile["num_predict"])

    context_tokens = getattr(policy, "context_tokens", None) if policy is not None else None
    extra_options: dict[str, Any] = {
        "temperature": temperature,
        "num_predict": num_predict,
    }
    if isinstance(context_tokens, int) and 1024 <= context_tokens <= 131072:
        extra_options["num_ctx"] = context_tokens

    installed_list, known_sizes = _normalize_models(installed_models)
    loaded_list, _ = _normalize_models(loaded_models)
    loaded_set = set(loaded_list)

    if available_ram_bytes is None and installed_list:
        try:
            import psutil
            available_ram_bytes = int(psutil.virtual_memory().total)
        except Exception:
            available_ram_bytes = None

    overrides = _parse_phase_model_overrides()
    compound_key = f"{clean_phase}:{clean_effort}"

    # 1. Explicit requested model
    if requested_model and requested_model.strip():
        chosen = requested_model.strip()
        return CognitiveRoute(
            phase=clean_phase,
            effort=clean_effort,
            model=chosen,
            parent_model=parent_model,
            route_source="requested",
            think=think,
            temperature=temperature,
            num_predict=num_predict,
            context_tokens=context_tokens,
            extra_options=extra_options,
            reason=f"Explicit model {chosen} requested for {clean_phase}/{clean_effort}",
        )

    # 2. Environment phase overrides
    env_model = overrides.get(compound_key) or overrides.get(clean_phase)
    if env_model:
        return CognitiveRoute(
            phase=clean_phase,
            effort=clean_effort,
            model=env_model,
            parent_model=parent_model,
            route_source="env_override",
            think=think,
            temperature=temperature,
            num_predict=num_predict,
            context_tokens=context_tokens,
            extra_options=extra_options,
            reason=f"AURORA_PHASE_MODELS override for {clean_phase}/{clean_effort}",
        )

    # 3. Offline / fixture fallback when no catalog is available
    if not installed_list:
        return CognitiveRoute(
            phase=clean_phase,
            effort=clean_effort,
            model=parent_model,
            parent_model=parent_model,
            route_source="offline_parent_fallback",
            think=think,
            temperature=temperature,
            num_predict=num_predict,
            context_tokens=context_tokens,
            extra_options=extra_options,
            reason=f"Offline/fixture fallback on parent_model={parent_model} with calibrated {clean_phase}/{clean_effort} options",
        )

    # 4. Agent definition preferred_model when installed (except if anti-confirmation bias triggers in test phase)
    if agent_definition and isinstance(agent_definition, dict):
        pref = str(agent_definition.get("preferred_model") or "").strip()
        if pref and pref in installed_list and not (clean_phase == "test" and avoid_model and pref == avoid_model):
            footprint = _estimated_footprint_bytes(pref, known_sizes)
            ram_ok = (available_ram_bytes is None) or (pref in loaded_set) or (footprint <= available_ram_bytes)
            if ram_ok:
                return CognitiveRoute(
                    phase=clean_phase,
                    effort=clean_effort,
                    model=pref,
                    parent_model=parent_model,
                    route_source="agent_definition",
                    think=think,
                    temperature=temperature,
                    num_predict=num_predict,
                    context_tokens=context_tokens,
                    extra_options=extra_options,
                    reason=f"Agent specialty preferred_model {pref} available for {clean_phase}/{clean_effort}",
                )

    # 5. Catalog-driven intelligent selection
    patterns = _candidate_patterns(clean_phase, clean_effort, module)
    eff_avoid = avoid_model if clean_phase == "test" else ""
    picked = _pick_from_catalog(
        patterns,
        installed_list,
        known_sizes,
        loaded_set,
        available_ram_bytes=available_ram_bytes,
        avoid_model=eff_avoid,
    )
    chosen = picked or parent_model
    return CognitiveRoute(
        phase=clean_phase,
        effort=clean_effort,
        model=chosen,
        parent_model=parent_model,
        route_source="installed_catalog",
        think=think,
        temperature=temperature,
        num_predict=num_predict,
        context_tokens=context_tokens,
        extra_options=extra_options,
        reason=f"Catalog selection {chosen} for {clean_phase}/{clean_effort} (module={module or 'general'})",
    )
