#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Planificateur stratégique 3D multi-entités, multi-moteurs & composeur spatial glTF 2.0.

Décompose toute demande 3D simple ou multi-entités (sans aucun dictionnaire codé en dur de
personnages) en spécifications typées (`EntitySpec`), assigne à chaque entité le moteur optimal
et son rôle cinématique, ordonnance les phases GPU par moteur (`Batch-by-Engine`), synthétise
les entités procédurales/CAO étanches multi-nœuds avec PBR/UV/normales en < 2 s, résout une
disposition spatiale BVH/raycast sans collision (`min_clearance >= 0.04`), et assemble 1..N GLB
(statiques, riggés, morph targets ou animés) en un fichier glTF 2.0 multi-nœuds sans fusion
destructrice.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import re
import sys
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import trimesh

_ICI = Path(__file__).resolve().parent
if str(_ICI) not in sys.path:
    sys.path.insert(0, str(_ICI))

import glb_io  # noqa: E402

SCHEMA_PLAN = "aurora.strategy-plan.v1"

ENTITY_TYPES = (
    "organic_character",
    "creature",
    "botanical",
    "mechanical_cad",
    "vehicle_articulated",
    "fluid_surface",
    "prop_sculptural",
    "architecture_world",
)

ENGINES = (
    "neural_trellis2",
    "neural_hunyuan3d",
    "cad_manifold64",
    "blender_procedural",
    "world_monde",
    "procedural_parametric",
)

KINEMATIC_ROLES = (
    "rig_only",
    "skeletal_fluid",
    "morph_wave_cloth_softbody",
    "particle_curl_fountain",
    "mechanical_coupled",
    "static_prop",
)

_NEURAL_ENGINES = frozenset({"neural_trellis2", "neural_hunyuan3d"})
_PROCEDURAL_ENGINES = frozenset({"procedural_parametric", "cad_manifold64", "blender_procedural"})

_DEFAULT_AVAILABLE_ENGINES: dict[str, bool] = {
    "neural_trellis2": True,
    "neural_hunyuan3d": False,
    "cad_manifold64": True,
    "blender_procedural": False,
    "world_monde": True,
    "procedural_parametric": True,
}


@dataclass
class EntitySpec:
    """Spécification complète d'une entité d'une scène 3D planifiée."""

    id: str
    index: int
    name: str | None
    named: bool
    label: str
    label_en: str
    entity_type: str
    engine: str
    kinematic_role: str
    procedural_kind: str | None = None
    motion: str = ""
    motion_en: str = ""
    medium: dict[str, Any] = field(default_factory=lambda: {"matiere": None, "relation": None, "justification": ""})
    emission: dict[str, Any] = field(default_factory=lambda: {"type": None, "point": None, "justification": ""})
    solo_flux_conditioning: bool = False
    requires_volumization_2d: bool = False
    spatial_relation: str = "auto"
    target_entity_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _norm(texte: str | None) -> str:
    dec = unicodedata.normalize("NFKD", str(texte or ""))
    sans = "".join(
        " " if c in ("'", "’", "ʼ", "`") else c
        for c in dec
        if not unicodedata.combining(c)
    )
    return " ".join(sans.casefold().split())


def _has_any(texte_norm: str, mots: tuple[str, ...]) -> bool:
    for m in mots:
        if " " in m:
            if m in texte_norm:
                return True
        elif m.endswith("*"):
            if re.search(rf"(?<![a-z0-9]){re.escape(m[:-1])}[a-z0-9]*", texte_norm):
                return True
        elif re.search(rf"(?<![a-z0-9]){re.escape(m)}(?![a-z0-9])", texte_norm):
            return True
    return False


_SUB_COMPONENT_NOUNS = (
    "rotor", "rotors", "helice", "helices", "propeller", "propellers", "aile", "ailes",
    "roue", "roues", "wheel", "wheels", "jambe", "jambes", "patte", "pattes", "bras",
    "serrure", "lock", "charniere", "charnieres", "hinge", "hinges", "loquet", "latch",
    "engrenage", "engrenages", "gear", "gears", "pignon", "pignons", "vis", "screw",
    "capteur", "sensor", "antenne", "antenna", "pile", "piles", "battery", "moteur",
    "vent", "wind", "vague", "vagues", "wave", "waves", "feuille", "feuilles", "leaves",
    "smoking", "tuxedo", "chapeau", "hat", "armure", "armor", "cape", "epee",
    "manteau", "coat", "veste", "jacket", "pantalon", "costume", "suit", "lunettes",
    "glasses", "casque", "helmet", "couronne", "crown", "bouclier", "shield",
    "queue", "tail", "camera", "tourelle", "turret",
)


def _detect_spatial_relation(texte_norm: str) -> str:
    if _has_any(texte_norm, ("face a", "face to face", "facing", "en face de", "contre")):
        return "face_to_face"
    if _has_any(texte_norm, ("orbite", "orbit", "orbiting", "tournant autour", "autour de")):
        return "orbit_around"
    if _has_any(texte_norm, ("au-dessus", "au dessus", "above", "hovering", "survolant", "survole", "plane au")):
        return "hover_above"
    if _has_any(texte_norm, ("assis sur", "sitting on", "sat on")):
        return "sit_on"
    if _has_any(texte_norm, ("debout sur", "pose sur", "standing on", "on top of")):
        return "stand_on"
    if _has_any(texte_norm, ("cote a cote", "side by side", "a cote de", "next to")):
        return "side_by_side"
    return "auto"


def _split_prompt_clauses(prompt: str) -> list[tuple[str, str]]:
    """Découpe linguistiquement un prompt sans contrat v2 en clauses (texte, relation_locale)."""
    brut = " ".join(str(prompt or "").split())
    if not brut:
        return []
    # Séparateurs explicites entre entités distinctes
    sep_rx = re.compile(
        r"\s*(?:,|;|\bet\b|\band\b|\bavec\b|\bwith\b|\bsurvole\b|\bsurvolant\b|\bflott(?:e|ant)\s+sur\b|"
        r"\bpos(?:e|es|ée|ées)\s+sur\b|\bface\s+à\b|\bface\s+a\b|\bfacing\b|\bvs\.?\b|\bà\s+côté\s+d[e']?\b|"
        r"\bnext\s+to\b|\bau[- ]dessus\s+d[e'u]+\b|\bhovering\s+above\b|\bassis\s+sur\b|\bsitting\s+on\b|"
        r"\bdebout\s+sur\b|\bstanding\s+on\b|\borbiting\s+around\b|\btournant\s+autour\s+d[e'u]+\b)\s*",
        re.IGNORECASE,
    )
    morceaux: list[tuple[str, str]] = []
    pos = 0
    for m in sep_rx.finditer(brut):
        gauche = brut[pos:m.start()].strip(" ,;")
        sep_txt = _norm(m.group(0))
        droite_preview = brut[m.end():].strip(" ,;")
        droite_mots = _norm(droite_preview).split()
        # Ne pas couper si le morceau de droite commence par un nom de sous-pièce/accessoire (ex: "drone avec 4 rotors et caméra")
        if gauche and droite_mots and not any(
            w in _SUB_COMPONENT_NOUNS for w in droite_mots[:3]
        ) and len(droite_mots) >= 1:
            morceaux.append((gauche, _detect_spatial_relation(sep_txt)))
            pos = m.end()
    reste = brut[pos:].strip(" ,;")
    if reste:
        morceaux.append((reste, "auto"))
    return morceaux or [(brut, "auto")]


def _classify_entity(
    text_norm: str,
    *,
    named: bool,
    lieu_type: str | None,
    conception: bool,
    corps_articule: bool,
) -> tuple[str, str | None]:
    """Classe une entité en `(entity_type, procedural_kind)` sans aucun hardcoding de nom."""
    if lieu_type in ("interieur", "ville", "nature"):
        return "architecture_world", None

    is_mechanical_explicit = not named and _has_any(
        text_norm,
        (
            "engrenage*", "gear*", "clockwork", "horloge", "pignon*",
            "moteur", "piston", "assemblage", "mecatronique", "mechatronic",
            "charniere*", "hinge*", "loquet", "turbine", "mecanisme", "mechanism",
            "cnc", "cad", "bras mecanique", "mechanical", "mecanique",
            "tourelle*", "turret*", "roue*", "wheel*", "rotor*",
        ),
    )
    is_cad_conception = conception or is_mechanical_explicit
    if is_cad_conception:
        if _has_any(text_norm, ("engrenage*", "gear*", "clockwork", "horloge", "pignon*")):
            return "mechanical_cad", "clockwork_gears"
        if _has_any(text_norm, ("drone", "quadcopter", "quadricoptere", "uav", "helicoptere", "helicopter", "rotor*", "helice*", "propeller*")):
            return "vehicle_articulated", "drone_quadcopter"
        if _has_any(text_norm, ("rover", "voiture", "car", "camion", "truck", "buggy", "vehicule", "vehicle", "roue*", "wheel*")):
            return "vehicle_articulated", "wheeled_rover"
        if _has_any(text_norm, ("coffre", "chest", "boite", "box", "tourelle*", "turret*")):
            return ("mechanical_cad" if conception else "prop_sculptural"), "articulated_chest"
        if _has_any(text_norm, ("assemblage", "mecatronique", "mechatronic", "charniere*", "hinge*", "loquet", "servo", "vis", "bras mecanique", "mechanical", "mecanique")):
            return "mechanical_cad", "mechatronic_assembly"
        return "mechanical_cad", "clockwork_gears"

    if _has_any(
        text_norm,
        (
            "drone", "quadcopter", "quadricoptere", "helicoptere", "helicopter", "rover",
            "voiture", "car", "camion", "truck", "char", "tank", "vaisseau", "avion",
            "plane", "moto", "motorcycle", "velo", "bicycle", "bateau", "boat", "sous-marin",
            "submarine", "vehicule", "vehicle",
        ),
    ):
        if _has_any(text_norm, ("drone", "quadcopter", "quadricoptere", "uav", "helicoptere", "helicopter", "rotor*")):
            return "vehicle_articulated", "drone_quadcopter"
        if _has_any(text_norm, ("rover", "voiture", "car", "camion", "truck", "buggy", "vehicule", "vehicle", "roue*", "wheel*")):
            return "vehicle_articulated", "wheeled_rover"
        if _has_any(text_norm, ("tank", "char", "tourelle*", "turret*")):
            return "vehicle_articulated", "articulated_chest"
        return "vehicle_articulated", "wheeled_rover"

    if _has_any(
        text_norm,
        ("drapeau", "flag", "banniere", "banner", "voile", "sail", "tissu", "cloth", "rideau", "curtain"),
    ):
        return "fluid_surface", "flag_cloth"

    if _has_any(text_norm, ("slime", "gelee", "jelly", "blob", "goutte", "droplet", "softbody", "mou")):
        return "fluid_surface", "softbody_slime"

    is_creature_words = _has_any(
        text_norm,
        (
            "dragon", "creature", "monstre", "monster", "animal", "loup", "wolf", "renard", "fox",
            "requin", "shark", "hyene", "hyena", "oiseau", "bird", "aigle", "eagle", "cheval", "horse",
            "chat", "cat", "chien", "dog", "baleine", "whale", "pieuvre", "octopus", "serpent", "snake",
            "dinosaure", "dinosaur", "tortue", "turtle", "herisson", "hedgehog", "crabe", "crab",
        ),
    )
    is_ocean_surface = (
        _has_any(text_norm, ("ocean", "mer", "sea", "vague", "waves", "lac", "lake", "riviere", "river", "piscine", "pool"))
        and not is_creature_words
        and not named
    )
    if is_ocean_surface:
        return "fluid_surface", "ocean_grid"

    if _has_any(
        text_norm,
        ("arbre", "tree", "chene", "oak", "sapin", "pine", "palmier", "palm", "bonsai", "fleur", "flower", "plante", "plant", "buisson", "bush"),
    ) and not named:
        return "botanical", "botanical_tree"

    if lieu_type == "architecture" or (
        not named
        and _has_any(text_norm, ("tour", "tower", "chateau", "castle", "temple", "maison", "house", "cathedrale", "pont", "bridge", "palais"))
    ):
        return "architecture_world", None

    if _has_any(
        text_norm,
        ("personnage", "character", "humain", "human", "homme", "man", "femme", "woman", "guerrier", "warrior",
         "chevalier", "knight", "astronaute", "astronaut", "robot", "sorcier", "wizard", "pirate", "heros", "hero"),
    ):
        return "organic_character", None

    if is_creature_words:
        return "creature", None

    if named or corps_articule:
        return "organic_character", None

    if _has_any(text_norm, ("coffre", "chest", "tourelle", "turret")):
        return "prop_sculptural", "articulated_chest"

    return "prop_sculptural", None


def _choose_engine(
    entity_type: str,
    procedural_kind: str | None,
    *,
    conception: bool,
    lieu_type: str | None,
    motion_norm: str,
    avail: dict[str, bool],
) -> str:
    if entity_type == "architecture_world":
        if lieu_type in ("interieur", "ville", "nature") and avail.get("world_monde", True):
            return "world_monde"
        if avail.get("neural_trellis2", True):
            return "neural_trellis2"
        if avail.get("neural_hunyuan3d", False):
            return "neural_hunyuan3d"
        return "procedural_parametric"

    if entity_type == "mechanical_cad":
        if (conception or procedural_kind in ("mechatronic_assembly", "clockwork_gears", "articulated_chest")) and avail.get("cad_manifold64", True):
            return "cad_manifold64"
        if avail.get("procedural_parametric", True):
            return "procedural_parametric"
        return "neural_trellis2" if avail.get("neural_trellis2", True) else "procedural_parametric"

    if entity_type == "vehicle_articulated":
        if procedural_kind in ("drone_quadcopter", "wheeled_rover", "articulated_chest") and avail.get("procedural_parametric", True):
            return "procedural_parametric"
        if avail.get("cad_manifold64", True):
            return "cad_manifold64"
        return "neural_trellis2" if avail.get("neural_trellis2", True) else "procedural_parametric"

    if entity_type == "fluid_surface":
        return "procedural_parametric"

    if entity_type == "botanical":
        if avail.get("blender_procedural", False):
            return "blender_procedural"
        return "procedural_parametric"

    if entity_type == "prop_sculptural" and procedural_kind == "articulated_chest":
        if avail.get("procedural_parametric", True):
            return "procedural_parametric"
        if avail.get("cad_manifold64", True):
            return "cad_manifold64"

    if avail.get("neural_trellis2", True):
        return "neural_trellis2"
    if avail.get("neural_hunyuan3d", False):
        return "neural_hunyuan3d"
    return "procedural_parametric"


def _choose_kinematic_role(
    entity_type: str,
    procedural_kind: str | None,
    *,
    medium: dict[str, Any],
    emission: dict[str, Any],
    motion_norm: str,
    animation_mode: str,
    corps_articule: bool,
) -> str:
    if animation_mode == "off":
        return "static_prop"
    if entity_type == "fluid_surface" or procedural_kind in ("ocean_grid", "flag_cloth", "softbody_slime"):
        return "morph_wave_cloth_softbody"
    if isinstance(emission, dict) and emission.get("type"):
        return "particle_curl_fountain"
    if entity_type in ("mechanical_cad", "vehicle_articulated") or procedural_kind in (
        "drone_quadcopter", "clockwork_gears", "wheeled_rover", "articulated_chest", "mechatronic_assembly"
    ):
        return "mechanical_coupled"
    if entity_type in ("organic_character", "creature"):
        mat = (medium or {}).get("matiere")
        if mat in ("liquide", "gaz"):
            return "skeletal_fluid"
        if animation_mode != "off" and (bool(motion_norm) or corps_articule or animation_mode == "on"):
            return "rig_only"
        return "rig_only" if corps_articule else "static_prop"
    if entity_type == "botanical" and _has_any(motion_norm, ("vent", "wind", "au vent", "dans le vent", "in the wind", "balanc*", "sway*")):
        return "morph_wave_cloth_softbody"
    return "static_prop"


def plan_3d_strategy(
    prompt: str,
    contrat: dict | None = None,
    *,
    animation_mode: str = "auto",
    reference_images: list[str] | None = None,
    style_profile: dict | None = None,
    available_engines: dict[str, bool] | None = None,
) -> dict[str, Any]:
    """Planifie la stratégie multi-entités, multi-moteurs et l'ordonnancement VRAM (< 5 ms, zéro LLM)."""
    avail = {**_DEFAULT_AVAILABLE_ENGINES, **(available_engines or {})}
    contrat_ok = isinstance(contrat, dict) and contrat.get("source") == "llm" and bool(contrat.get("sujets"))
    lieu_type = ((contrat or {}).get("lieu") or {}).get("type") if isinstance(contrat, dict) else None
    conception_flag = bool((contrat or {}).get("conception") is True)
    corps_flag = bool((contrat or {}).get("corps_articule") is True)

    style_cible = ((contrat or {}).get("style") or {}).get("cible") if isinstance(contrat, dict) else None
    env_3d = (style_profile or {}).get("3d_env") if isinstance(style_profile, dict) else {}
    requires_vol_2d = bool(
        os.environ.get("AURORA_GALBE_2D", "0") == "1"
        or (isinstance(env_3d, dict) and str(env_3d.get("AURORA_GALBE_2D") or "") == "1")
        or (isinstance(style_profile, dict) and style_profile.get("style_id") in ("cartoon_2d_flat", "anime_cel", "comic_ink"))
        or style_cible == "cel_2d"
    )

    relation_hint = _detect_spatial_relation(_norm(prompt))
    raw_items: list[dict[str, Any]] = []

    if contrat_ok:
        sujets = list(contrat["sujets"])
        for idx, s in enumerate(sujets):
            clause = str(s.get("clause") or s.get("nature") or s.get("nom") or prompt).strip()
            raw_items.append({
                "index": idx,
                "name": s.get("nom"),
                "named": bool(s.get("nomme")),
                "label": clause,
                "label_en": str(s.get("nature_en") or clause).strip(),
                "motion": str(s.get("mouvement") or "").strip(),
                "motion_en": str(s.get("mouvement_en") or "").strip(),
                "medium": dict(s.get("milieu") or s.get("medium") or {"matiere": None, "relation": None, "justification": ""}),
                "emission": dict(s.get("emission") or {"type": None, "point": None, "justification": ""}),
                "local_relation": "auto",
                "nature_hint": f"{s.get('nature') or ''} {s.get('nature_en') or ''}".strip(),
            })
    else:
        clauses = _split_prompt_clauses(prompt)
        for idx, (clause, rel) in enumerate(clauses):
            has_motion = _has_any(
                _norm(clause),
                (
                    "qui ", "anim*", "tourn*", "rebond*", "flott*", "vagu*", "ondul*",
                    "sway*", "spin*", "bounc*", "ouvr*", "ferm*", "open*", "close*",
                    "au vent", "dans le vent", "in the wind", "vent", "wind", "balanc*",
                    "marche", "walk*", "run*", "roul*", "roll*", "vol*", "fly*", "hover*",
                ),
            )
            raw_items.append({
                "index": idx,
                "name": None,
                "named": False,
                "label": clause,
                "label_en": clause,
                "motion": clause if has_motion else "",
                "motion_en": "",
                "medium": {"matiere": None, "relation": None, "justification": ""},
                "emission": {"type": None, "point": None, "justification": ""},
                "local_relation": rel,
                "nature_hint": clause,
            })

    entities: list[EntitySpec] = []
    for item in raw_items:
        idx = item["index"]
        combined = _norm(f"{item['label']} {item['nature_hint']} {item['label_en']}")
        motion_norm = _norm(f"{item['motion']} {item['motion_en']}")
        entity_type, proc_kind = _classify_entity(
            combined,
            named=item["named"],
            lieu_type=lieu_type if len(raw_items) == 1 or lieu_type in ("interieur", "ville", "nature") else None,
            conception=conception_flag,
            corps_articule=corps_flag,
        )
        engine = _choose_engine(
            entity_type,
            proc_kind,
            conception=conception_flag,
            lieu_type=lieu_type,
            motion_norm=motion_norm,
            avail=avail,
        )
        role = _choose_kinematic_role(
            entity_type,
            proc_kind,
            medium=item["medium"],
            emission=item["emission"],
            motion_norm=motion_norm,
            animation_mode=animation_mode,
            corps_articule=corps_flag or entity_type in ("organic_character", "creature"),
        )
        sp_rel = item["local_relation"] if item["local_relation"] != "auto" else relation_hint
        target_id = None
        if len(raw_items) >= 2 and sp_rel in ("stand_on", "sit_on", "hover_above", "orbit_around"):
            if idx == 0:
                target_id = "entity_1"
            else:
                sp_rel = "auto"

        entities.append(
            EntitySpec(
                id=f"entity_{idx}",
                index=idx,
                name=item["name"],
                named=item["named"],
                label=item["label"],
                label_en=item["label_en"],
                entity_type=entity_type,
                engine=engine,
                kinematic_role=role,
                procedural_kind=proc_kind,
                motion=item["motion"],
                motion_en=item["motion_en"],
                medium=item["medium"],
                emission=item["emission"],
                solo_flux_conditioning=False,
                requires_volumization_2d=requires_vol_2d and engine in _NEURAL_ENGINES,
                spatial_relation=sp_rel,
                target_entity_id=target_id,
            )
        )

    neural_entities = [e for e in entities if e.engine in _NEURAL_ENGINES]
    n_neural = len(neural_entities)
    solo_flux = n_neural >= 2
    for e in neural_entities:
        e.solo_flux_conditioning = solo_flux

    # Ordonnancement mémoire GPU Batch-by-Engine (zéro ping-pong VRAM)
    vram_schedule: list[dict[str, Any]] = []
    proc_ids = [e.id for e in entities if e.engine in _PROCEDURAL_ENGINES]
    world_ids = [e.id for e in entities if e.engine == "world_monde"]
    trellis_ids = [e.id for e in entities if e.engine == "neural_trellis2"]
    hunyuan_ids = [e.id for e in entities if e.engine == "neural_hunyuan3d"]

    if proc_ids:
        vram_schedule.append({"phase": "procedural_and_cad", "device": "cpu", "entities": proc_ids})
    if world_ids:
        vram_schedule.append({"phase": "world_monde", "device": "cpu_gpu", "entities": world_ids})
    if neural_entities and not reference_images:
        vram_schedule.append({
            "phase": "flux_conditioning_batch",
            "device": "gpu_flux",
            "solo_flux_conditioning": solo_flux,
            "entities": [e.id for e in neural_entities],
        })
    if trellis_ids:
        vram_schedule.append({"phase": "neural_trellis2_batch", "device": "gpu_trellis2", "entities": trellis_ids})
    if hunyuan_ids:
        vram_schedule.append({"phase": "neural_hunyuan3d_batch", "device": "gpu_hunyuan3d", "entities": hunyuan_ids})
    if len(entities) >= 2:
        vram_schedule.append({"phase": "bvh_layout_and_compose", "device": "cpu", "entities": [e.id for e in entities]})
    anim_ids = [e.id for e in entities if e.kinematic_role != "static_prop"]
    if anim_ids and animation_mode != "off":
        vram_schedule.append({"phase": "kinematic_animation", "device": "cpu", "entities": anim_ids})

    return {
        "schema": SCHEMA_PLAN,
        "prompt": prompt,
        "entities": [e.to_dict() for e in entities],
        "entity_count": len(entities),
        "neural_count": n_neural,
        "solo_flux_conditioning": solo_flux,
        "requires_volumization_2d": requires_vol_2d,
        "relation_hint": relation_hint,
        "vram_schedule": vram_schedule,
    }


# ---------------------------------------------------------------------------
#  Générateur Procédural & CAO Multi-Nœuds Étanche (< 2 s, PBR + Normales + UV)
# ---------------------------------------------------------------------------

def _uv_auto(vertices: np.ndarray) -> np.ndarray:
    """UV sphérique/planaire propre [N, 2] dans [0, 1] sans NaN."""
    v = np.asarray(vertices, dtype=np.float64)
    if not len(v):
        return np.zeros((0, 2), dtype=np.float32)
    bmin = v.min(axis=0)
    span = np.maximum(v.max(axis=0) - bmin, 1e-5)
    u = np.clip((v[:, 0] - bmin[0]) / span[0] * 0.65 + (v[:, 2] - bmin[2]) / span[2] * 0.35, 0.0, 1.0)
    w = np.clip((v[:, 1] - bmin[1]) / span[1], 0.0, 1.0)
    return np.column_stack([u, w]).astype(np.float32)


def _pbr(mesh: trimesh.Trimesh, rgba: list[int], metallic: float, roughness: float,
         uv: np.ndarray | None = None, *, base_color_texture=None, normal_texture=None,
         metallic_roughness_texture=None, alpha_mode: str | None = None,
         alpha_cutoff: float | None = None, double_sided: bool = False) -> trimesh.Trimesh:
    m = mesh.copy()
    _ = m.vertex_normals
    coords = uv.astype(np.float32) if uv is not None else _uv_auto(m.vertices)
    mat_kw: dict[str, Any] = {
        "baseColorFactor": rgba,
        "metallicFactor": float(metallic),
        "roughnessFactor": float(roughness),
    }
    if base_color_texture is not None:
        mat_kw["baseColorTexture"] = base_color_texture
    if normal_texture is not None:
        mat_kw["normalTexture"] = normal_texture
    if metallic_roughness_texture is not None:
        mat_kw["metallicRoughnessTexture"] = metallic_roughness_texture
    if alpha_mode is not None:
        mat_kw["alphaMode"] = alpha_mode
    if alpha_cutoff is not None:
        mat_kw["alphaCutoff"] = float(alpha_cutoff)
    if double_sided:
        mat_kw["doubleSided"] = True
    c0 = getattr(mesh, "vertex_attributes", {}).get("COLOR_0")
    m.visual = trimesh.visual.TextureVisuals(
        uv=coords,
        material=trimesh.visual.material.PBRMaterial(**mat_kw),
    )
    if c0 is not None and len(c0) == len(m.vertices):
        m.vertex_attributes["COLOR_0"] = np.asarray(c0, dtype=np.float32)
    return m


def _box(extents: tuple[float, float, float], center: tuple[float, float, float]) -> trimesh.Trimesh:
    m = trimesh.creation.box(extents=extents)
    m.apply_translation(center)
    return m


def _cyl(radius: float, height: float, center: tuple[float, float, float],
         sections: int = 24, axis: str = "y") -> trimesh.Trimesh:
    m = trimesh.creation.cylinder(radius=radius, height=height, sections=sections)
    # trimesh.creation.cylinder est orienté le long de Z
    if axis == "y":
        m.apply_transform(trimesh.transformations.rotation_matrix(math.pi * 0.5, [1.0, 0.0, 0.0]))
    elif axis == "x":
        m.apply_transform(trimesh.transformations.rotation_matrix(math.pi * 0.5, [0.0, 1.0, 0.0]))
    m.apply_translation(center)
    return m


def _build_toothed_gear_mesh(z_teeth: int, module_m: float, thickness: float,
                             r_bore: float, phase: float = 0.0) -> tuple[trimesh.Trimesh, float]:
    """Construit un engrenage extrudé 100 % étanche (anneau à dents trapézoïdales + moyeu)."""
    pitch_r = 0.5 * module_m * z_teeth
    r_root = max(r_bore + 0.015, pitch_r - 1.10 * module_m)
    r_tip = pitch_r + 0.85 * module_m
    n_pts = 4 * z_teeth
    da = 2.0 * math.pi / float(z_teeth)

    outer = []
    inner = []
    for k in range(z_teeth):
        a0 = phase + k * da
        angles = (a0, a0 + 0.16 * da, a0 + 0.44 * da, a0 + 0.60 * da)
        radii = (r_root, r_tip, r_tip, r_root)
        for ang, rad in zip(angles, radii):
            outer.append([rad * math.cos(ang), rad * math.sin(ang)])
            inner.append([r_bore * math.cos(ang), r_bore * math.sin(ang)])

    outer_np = np.array(outer, dtype=np.float64)
    inner_np = np.array(inner, dtype=np.float64)
    hz = 0.5 * thickness
    verts = np.vstack([
        np.column_stack([outer_np, np.full(n_pts, hz)]),
        np.column_stack([inner_np, np.full(n_pts, hz)]),
        np.column_stack([outer_np, np.full(n_pts, -hz)]),
        np.column_stack([inner_np, np.full(n_pts, -hz)]),
    ])
    # Indices : fo=[0..N), fi=[N..2N), bo=[2N..3N), bi=[3N..4N)
    faces = []
    for i in range(n_pts):
        j = (i + 1) % n_pts
        fo0, fo1 = i, j
        fi0, fi1 = n_pts + i, n_pts + j
        bo0, bo1 = 2 * n_pts + i, 2 * n_pts + j
        bi0, bi1 = 3 * n_pts + i, 3 * n_pts + j
        # Face avant (+Z)
        faces.append([fi0, fo0, fo1])
        faces.append([fi0, fo1, fi1])
        # Face arrière (-Z)
        faces.append([bo0, bi0, bi1])
        faces.append([bo0, bi1, bo1])
        # Pourtour extérieur
        faces.append([fo0, bo0, bo1])
        faces.append([fo0, bo1, fo1])
        # Alésage intérieur
        faces.append([bi0, fi0, fi1])
        faces.append([bi0, fi1, bi1])

    gear = trimesh.Trimesh(vertices=verts, faces=np.array(faces, dtype=np.int64), process=True)
    gear.fix_normals()
    return gear, pitch_r


def _build_watertight_grid_slab(
    xs: np.ndarray,
    zs: np.ndarray,
    y_top_fn,
    y_bottom: float,
    *,
    vertical_mode: bool = False,
) -> tuple[trimesh.Trimesh, np.ndarray]:
    """Grille régulière NxM (ex: 48×48) fermée en volume 100 % étanche avec UVs exactes."""
    nr, nc = xs.shape
    y_top = y_top_fn(xs, zs)
    if not vertical_mode:
        top_v = np.column_stack([xs.ravel(), y_top.ravel(), zs.ravel()])
        bot_v = np.column_stack([xs.ravel(), np.full(xs.size, y_bottom), zs.ravel()])
    else:
        # Drapeau : xs = X (pole->tip), zs = Y (bottom->top), y_top = Z (onde du vent)
        half_t = max(0.004, abs(y_bottom))
        top_v = np.column_stack([xs.ravel(), zs.ravel(), y_top.ravel() + half_t])
        bot_v = np.column_stack([xs.ravel(), zs.ravel(), y_top.ravel() - half_t])

    n_grid = nr * nc
    verts = np.vstack([top_v, bot_v])
    u_coords = np.linspace(0.0, 1.0, nc, dtype=np.float32)
    v_coords = np.linspace(0.0, 1.0, nr, dtype=np.float32)
    uu, vv = np.meshgrid(u_coords, v_coords)
    uv_half = np.column_stack([uu.ravel(), vv.ravel()])
    uv = np.vstack([uv_half, uv_half])

    faces: list[list[int]] = []
    for r in range(nr - 1):
        for c in range(nc - 1):
            t00 = r * nc + c
            t01 = t00 + 1
            t10 = (r + 1) * nc + c
            t11 = t10 + 1
            faces.append([t00, t10, t11])
            faces.append([t00, t11, t01])

            b00 = n_grid + t00
            b01 = n_grid + t01
            b10 = n_grid + t10
            b11 = n_grid + t11
            faces.append([b00, b11, b10])
            faces.append([b00, b01, b11])

    # Bords latéraux fermés pour garantir is_watertight == True
    for c in range(nc - 1):
        # Bord r = 0
        t0, t1 = c, c + 1
        b0, b1 = n_grid + t0, n_grid + t1
        faces.append([t0, t1, b1])
        faces.append([t0, b1, b0])
        # Bord r = nr - 1
        r0 = (nr - 1) * nc + c
        r1 = r0 + 1
        rb0, rb1 = n_grid + r0, n_grid + r1
        faces.append([r0, rb1, r1])
        faces.append([r0, rb0, rb1])

    for r in range(nr - 1):
        # Bord c = 0
        t0, t1 = r * nc, (r + 1) * nc
        b0, b1 = n_grid + t0, n_grid + t1
        faces.append([t0, b1, t1])
        faces.append([t0, b0, b1])
        # Bord c = nc - 1
        c0 = r * nc + (nc - 1)
        c1 = (r + 1) * nc + (nc - 1)
        cb0, cb1 = n_grid + c0, n_grid + c1
        faces.append([c0, c1, cb1])
        faces.append([c0, cb1, cb0])

    mesh = trimesh.Trimesh(vertices=verts, faces=np.array(faces, dtype=np.int64), process=True)
    mesh.fix_normals()
    return mesh, uv[:len(mesh.vertices)]


def _infer_procedural_kind(entity_spec: dict[str, Any]) -> str:
    explicit = str(entity_spec.get("procedural_kind") or "").strip()
    if explicit:
        return explicit
    txt = _norm(f"{entity_spec.get('label') or ''} {entity_spec.get('label_en') or ''} {entity_spec.get('entity_type') or ''}")
    _, inferred = _classify_entity(txt, named=False, lieu_type=None, conception=False, corps_articule=False)
    return inferred or "articulated_chest"


def generate_procedural_or_cad_entity(entity_spec: dict[str, Any], output_glb: str | Path) -> dict[str, Any]:
    """Génère en < 2 s un GLB multi-nœuds étanche, texturé PBR, avec normales et UVs propres."""
    out_path = Path(output_glb)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    kind = _infer_procedural_kind(entity_spec)
    label_norm = _norm(f"{entity_spec.get('label') or ''} {entity_spec.get('label_en') or ''}")

    if kind == "mechatronic_assembly":
        try:
            from mechatronic_cad_architect import synthesize_universal_mechatronic_assembly_glb
            prompt_ctx = str(entity_spec.get("label") or entity_spec.get("label_en") or "mechatronic assembly")
            res = synthesize_universal_mechatronic_assembly_glb(out_path, prompt_ctx)
            if res.get("ok") and out_path.is_file():
                return {
                    "ok": True,
                    "glb_path": str(out_path),
                    "procedural_kind": kind,
                    "nodes": [c.get("id") for c in (res.get("components") or []) if c.get("id")],
                    "watertight": bool(res.get("all_watertight", True)),
                    "verts": int(res.get("total_verts") or 0),
                    "faces": int(res.get("total_faces") or 0),
                }
        except Exception:  # noqa: BLE001
            kind = "clockwork_gears"

    scene = trimesh.Scene()
    nodes_created: list[str] = []
    node_extras: dict[str, dict[str, Any]] = {}
    watertight_all = True
    tot_verts = 0
    tot_faces = 0

    def add_node(
        name: str,
        mesh: trimesh.Trimesh,
        *,
        parent_node: str | None = None,
        translation: tuple[float, float, float] | None = None,
        extras: dict[str, Any] | None = None,
    ) -> None:
        nonlocal watertight_all, tot_verts, tot_faces
        if not mesh.is_watertight:
            watertight_all = False
        tot_verts += int(len(mesh.vertices))
        tot_faces += int(len(mesh.faces))
        tf = (
            trimesh.transformations.translation_matrix(
                [float(translation[0]), float(translation[1]), float(translation[2])]
            )
            if translation is not None
            else None
        )
        scene.add_geometry(
            mesh,
            node_name=name,
            geom_name=name,
            parent_node_name=parent_node,
            transform=tf,
        )
        if extras:
            node_extras[name] = dict(extras)
        nodes_created.append(name)

    if kind == "drone_quadcopter":
        body = _box((0.28, 0.08, 0.42), (0.0, 0.22, 0.0))
        dome = trimesh.creation.icosphere(subdivisions=2, radius=0.11)
        dome.apply_scale([1.15, 0.55, 1.35])
        dome.apply_translation([0.0, 0.27, 0.0])
        cam = _cyl(0.045, 0.07, (0.0, 0.17, 0.22), axis="z")
        skid_l = _box((0.025, 0.025, 0.44), (-0.15, 0.0125, 0.0))
        skid_r = _box((0.025, 0.025, 0.44), (0.15, 0.0125, 0.0))
        strut_fl = _box((0.02, 0.19, 0.03), (-0.14, 0.11, 0.12))
        strut_fr = _box((0.02, 0.19, 0.03), (0.14, 0.11, 0.12))
        strut_rl = _box((0.02, 0.19, 0.03), (-0.14, 0.11, -0.12))
        strut_rr = _box((0.02, 0.19, 0.03), (0.14, 0.11, -0.12))
        arms = []
        rotor_coords = {"Rotor_FL": (-0.34, 0.27, 0.32), "Rotor_FR": (0.34, 0.27, 0.32),
                        "Rotor_RL": (-0.34, 0.27, -0.32), "Rotor_RR": (0.34, 0.27, -0.32)}
        for rx, ry, rz in rotor_coords.values():
            arm = _box((0.035, 0.028, math.hypot(rx, rz)), (0.0, 0.0, 0.0))
            ang = math.atan2(rx, rz)
            arm.apply_transform(trimesh.transformations.rotation_matrix(ang, [0.0, 1.0, 0.0]))
            arm.apply_translation((0.5 * rx, 0.23, 0.5 * rz))
            pod = _cyl(0.038, 0.06, (rx, 0.24, rz), axis="y")
            arms.extend([arm, pod])
        chassis = trimesh.util.concatenate([body, dome, cam, skid_l, skid_r, strut_fl, strut_fr, strut_rl, strut_rr, *arms])
        add_node("Chassis_Main", _pbr(chassis, [52, 58, 68, 255], metallic=0.55, roughness=0.35))
        for r_name, (rx, ry, rz) in rotor_coords.items():
            # Hélices centrées en repère local (0, 0, 0) sous Chassis_Main pour rotation pure
            hub = _cyl(0.024, 0.025, (0.0, 0.012, 0.0), axis="y")
            blade1 = _box((0.30, 0.008, 0.032), (0.0, 0.02, 0.0))
            blade2 = _box((0.032, 0.008, 0.30), (0.0, 0.02, 0.0))
            add_node(
                r_name,
                _pbr(trimesh.util.concatenate([hub, blade1, blade2]), [210, 95, 42, 255], metallic=0.25, roughness=0.40),
                parent_node="Chassis_Main",
                translation=(rx, ry, rz),
            )

    elif kind == "clockwork_gears":
        mod_m = 0.022
        z0, z1, z2 = 16, 24, 12
        g0, r0 = _build_toothed_gear_mesh(z0, mod_m, 0.055, 0.032, phase=-0.30 * (2.0 * math.pi / z0))
        g1, r1 = _build_toothed_gear_mesh(z1, mod_m, 0.055, 0.032, phase=math.pi + 0.20 * (2.0 * math.pi / z1))
        g2, r2 = _build_toothed_gear_mesh(z2, mod_m, 0.055, 0.032, phase=-0.30 * (2.0 * math.pi / z2))
        x_center_shift = r0 + r1
        x0 = 0.0 - x_center_shift
        x1 = (r0 + r1) - x_center_shift
        x2 = (r0 + 2.0 * r1 + r2) - x_center_shift
        y_ax = r1 + 0.10

        span_x = (x2 + r2) - (x0 - r0) + 0.24
        base = _box((span_x, 0.05, 0.26), (0.5 * (x0 + x2), 0.025, 0.0))
        back_plate = _box((span_x - 0.06, y_ax + 0.10, 0.035), (0.5 * (x0 + x2), 0.5 * (y_ax + 0.10) + 0.04, -0.04))
        ax0 = _cyl(0.030, 0.14, (x0, y_ax, 0.015), axis="z")
        ax1 = _cyl(0.030, 0.14, (x1, y_ax, 0.015), axis="z")
        ax2 = _cyl(0.030, 0.14, (x2, y_ax, 0.015), axis="z")
        frame = trimesh.util.concatenate([base, back_plate, ax0, ax1, ax2])
        add_node("Frame_Base", _pbr(frame, [55, 62, 74, 255], metallic=0.72, roughness=0.42))
        add_node(
            "Gear_Drive",
            _pbr(g0, [205, 162, 72, 255], metallic=0.88, roughness=0.26),
            parent_node="Frame_Base",
            translation=(x0, y_ax, 0.04),
            extras={"pitch_radius": float(r0), "teeth": int(z0)},
        )
        add_node(
            "Gear_Driven_1",
            _pbr(g1, [182, 188, 198, 255], metallic=0.90, roughness=0.22),
            parent_node="Frame_Base",
            translation=(x1, y_ax, 0.04),
            extras={"pitch_radius": float(r1), "teeth": int(z1)},
        )
        add_node(
            "Gear_Driven_2",
            _pbr(g2, [195, 128, 68, 255], metallic=0.85, roughness=0.28),
            parent_node="Frame_Base",
            translation=(x2, y_ax, 0.04),
            extras={"pitch_radius": float(r2), "teeth": int(z2)},
        )

    elif kind == "wheeled_rover":
        r_wheel = 0.16
        deck = _box((0.52, 0.14, 0.84), (0.0, 0.28, 0.0))
        cabin = _box((0.40, 0.12, 0.44), (0.0, 0.41, -0.05))
        mast = _cyl(0.03, 0.24, (0.0, 0.54, 0.18), axis="y")
        head = _box((0.18, 0.08, 0.10), (0.0, 0.67, 0.20))
        ax_f = _cyl(0.025, 0.64, (0.0, r_wheel, 0.28), axis="x")
        ax_r = _cyl(0.025, 0.64, (0.0, r_wheel, -0.28), axis="x")
        chassis = trimesh.util.concatenate([deck, cabin, mast, head, ax_f, ax_r])
        add_node("Chassis_Main", _pbr(chassis, [202, 146, 56, 255], metallic=0.45, roughness=0.40))
        for w_name, (wx, wy, wz) in (
            ("Wheel_FL", (-0.33, r_wheel, 0.28)),
            ("Wheel_FR", (0.33, r_wheel, 0.28)),
            ("Wheel_RL", (-0.33, r_wheel, -0.28)),
            ("Wheel_RR", (0.33, r_wheel, -0.28)),
        ):
            # Roues centrées sur leur essieu local (0, 0, 0) et enfants directs de Chassis_Main
            tire = _cyl(r_wheel, 0.10, (0.0, 0.0, 0.0), sections=28, axis="x")
            hub = _cyl(r_wheel * 0.55, 0.11, (0.0, 0.0, 0.0), sections=20, axis="x")
            add_node(
                w_name,
                _pbr(trimesh.util.concatenate([tire, hub]), [44, 46, 52, 255], metallic=0.22, roughness=0.72),
                parent_node="Chassis_Main",
                translation=(wx, wy, wz),
            )

    elif kind == "articulated_chest":
        if _has_any(label_norm, ("tourelle*", "turret*", "tank", "canon", "cannon")):
            pedestal = _cyl(0.32, 0.26, (0.0, 0.13, 0.0), sections=16, axis="y")
            add_node("Root_Main", _pbr(pedestal, [72, 78, 86, 255], metallic=0.68, roughness=0.44))
            turret = _box((0.42, 0.22, 0.48), (0.0, 0.11, 0.0))
            add_node(
                "Turret_Yaw",
                _pbr(turret, [92, 102, 82, 255], metallic=0.62, roughness=0.40),
                parent_node="Root_Main",
                translation=(0.0, 0.26, 0.0),
            )
            barrel = _cyl(0.045, 0.68, (0.0, 0.0, 0.28), sections=20, axis="z")
            muzzle = _cyl(0.062, 0.10, (0.0, 0.0, 0.61), sections=20, axis="z")
            add_node(
                "Barrel_Pitch",
                _pbr(trimesh.util.concatenate([barrel, muzzle]), [48, 52, 58, 255], metallic=0.82, roughness=0.28),
                parent_node="Turret_Yaw",
                translation=(0.0, 0.13, 0.24),
            )
        else:
            chest_base = _box((0.76, 0.38, 0.50), (0.0, 0.19, 0.0))
            clasp = _box((0.12, 0.14, 0.04), (0.0, 0.34, 0.26))
            band_l = _box((0.06, 0.39, 0.52), (-0.28, 0.195, 0.0))
            band_r = _box((0.06, 0.39, 0.52), (0.28, 0.195, 0.0))
            add_node("Root_Main", _pbr(trimesh.util.concatenate([chest_base, clasp, band_l, band_r]), [128, 76, 42, 255], metallic=0.12, roughness=0.68))
            # Couvercle enfant direct de Root_Main avec pivot de charnière arrière exact en (0, 0, 0) local (= (0, 0.38, -0.26) sur le coffre)
            lid_slab = _box((0.78, 0.14, 0.52), (0.0, 0.07, 0.26))
            lid_band_l = _box((0.06, 0.15, 0.54), (-0.28, 0.075, 0.26))
            lid_band_r = _box((0.06, 0.15, 0.54), (0.28, 0.075, 0.26))
            add_node(
                "Lid_01",
                _pbr(trimesh.util.concatenate([lid_slab, lid_band_l, lid_band_r]), [146, 92, 48, 255], metallic=0.18, roughness=0.62),
                parent_node="Root_Main",
                translation=(0.0, 0.38, -0.26),
            )

    elif kind == "botanical_tree":
        from monde import materiaux as _mats, meubles as _mb

        def _tube_wt(points: list, rayons: list, *, sections: int = 10, flare_amp: float = 0.0,
                     flare_phase: float = 0.0) -> trimesh.Trimesh:
            pts_a = np.asarray(points, dtype=np.float64)
            rads_a = np.asarray(rayons, dtype=np.float64)
            m_n = len(pts_a)
            diffs = np.gradient(pts_a, axis=0)
            tang = diffs / np.maximum(np.linalg.norm(diffs, axis=1, keepdims=True), 1e-9)
            nrm = np.zeros_like(tang)
            ref = np.array([1.0, 0.0, 0.0]) if abs(tang[0, 0]) < 0.88 else np.array([0.0, 0.0, 1.0])
            n0 = np.cross(tang[0], ref)
            nrm[0] = n0 / max(float(np.linalg.norm(n0)), 1e-9)
            for i_s in range(1, m_n):
                vv = nrm[i_s - 1] - float(nrm[i_s - 1] @ tang[i_s]) * tang[i_s]
                nvv = float(np.linalg.norm(vv))
                nrm[i_s] = (vv / nvv) if nvv > 1e-9 else nrm[i_s - 1]
            binrm = np.cross(tang, nrm)
            thetas = np.linspace(0.0, 2.0 * math.pi, sections, endpoint=False)
            ct, st = np.cos(thetas), np.sin(thetas)
            t_frac = np.linspace(0.0, 1.0, m_n)
            anneaux = []
            for i_s in range(m_n):
                ri = max(float(rads_a[i_s]), 1e-4)
                rdir = ct[:, None] * nrm[i_s][None, :] + st[:, None] * binrm[i_s][None, :]
                if flare_amp > 0.0 and t_frac[i_s] < 0.28:
                    fl = (1.0 - t_frac[i_s] / 0.28) ** 1.65
                    rr = ri * (1.0 + flare_amp * fl * (0.45 + 0.55 * np.cos(5.0 * thetas + flare_phase)))
                else:
                    rr = np.full(sections, ri, dtype=np.float64)
                anneaux.append(pts_a[i_s][None, :] + rr[:, None] * rdir)
            verts_t = np.vstack([pts_a[0][None, :], *anneaux, pts_a[-1][None, :]])
            faces_t = []
            for j in range(sections):
                jn = (j + 1) % sections
                faces_t.append([0, 1 + jn, 1 + j])
            for i_s in range(m_n - 1):
                b0, b1 = 1 + i_s * sections, 1 + (i_s + 1) * sections
                for j in range(sections):
                    jn = (j + 1) % sections
                    faces_t.extend([[b0 + j, b0 + jn, b1 + j], [b0 + jn, b1 + jn, b1 + j]])
            top_i, last0 = 1 + m_n * sections, 1 + (m_n - 1) * sections
            for j in range(sections):
                jn = (j + 1) % sections
                faces_t.append([last0 + j, last0 + jn, top_i])
            mt = trimesh.Trimesh(vertices=verts_t, faces=np.asarray(faces_t, dtype=np.int64), process=True)
            mt.fix_normals()
            return mt

        rng_t = np.random.default_rng(137)
        # 1. Tronc organique courbe à empattement racinaire cannelé (100% étanche)
        pts_t = [
            (0.0, 0.0, 0.0), (0.015, 0.25, 0.01), (0.035, 0.55, 0.02),
            (0.04, 0.85, 0.01), (0.025, 1.12, -0.01),
        ]
        rads_t = [0.145, 0.112, 0.092, 0.074, 0.052]
        trunk = _tube_wt(pts_t, rads_t, sections=14, flare_amp=0.45, flare_phase=0.4)
        trunk.apply_translation((0.0, max(0.0, -float(trunk.bounds[0][1])), 0.0))
        tex_ecorce = _mats.textures("ecorce", 256)
        add_node("Trunk_Main", _pbr(
            trunk, [255, 255, 255, 255], metallic=0.0, roughness=1.0, uv=_uv_auto(trunk.vertices),
            base_color_texture=tex_ecorce["couleur"],
            normal_texture=tex_ecorce["normale"],
            metallic_roughness_texture=tex_ecorce["orm"],
        ))

        # 2. Trois ordres de ramification (Loi de Léonard de Vinci / Murray r_p^2.1 = sum r_c^2.1), tubes étanches
        branches = []
        branch_tips: list[np.ndarray] = []
        r_o1 = _mb._murray_partage(rads_t[-1], 5, rng_t)
        for k1 in range(5):
            az1 = k1 * _mb.ANGLE_OR + float(rng_t.uniform(-0.14, 0.14))
            y_att = 0.88 + 0.055 * k1
            p0 = np.array([0.03 * (1.0 - 0.1 * k1), y_att, 0.01])
            el1 = math.radians(float(rng_t.uniform(36.0, 52.0)))
            d1 = np.array([math.cos(el1) * math.cos(az1), math.sin(el1), math.cos(el1) * math.sin(az1)])
            len1 = float(rng_t.uniform(0.46, 0.58))
            p1_m = p0 + d1 * (0.55 * len1) + np.array([0.0, 0.05, 0.0])
            p1_e = p0 + d1 * len1 + np.array([0.0, 0.10, 0.0])
            branches.append(_tube_wt([p0 - 0.015 * d1, p1_m, p1_e],
                                     [r_o1[k1], r_o1[k1] * 0.72, r_o1[k1] * 0.45], sections=8))
            r_o2 = _mb._murray_partage(r_o1[k1] * 0.68, 2, rng_t)
            for k2 in range(2):
                p2_0 = p1_e if k2 == 0 else p1_m
                az2 = az1 + (0.65 if k2 == 0 else -0.70) + float(rng_t.uniform(-0.15, 0.15))
                el2 = el1 + float(rng_t.uniform(-0.2, 0.25))
                d2 = np.array([math.cos(el2) * math.cos(az2), max(0.15, math.sin(el2)), math.cos(el2) * math.sin(az2)])
                d2 /= max(float(np.linalg.norm(d2)), 1e-9)
                len2 = 0.55 * len1
                p2_e = p2_0 + d2 * len2
                branches.append(_tube_wt([p2_0 - 0.01 * d2, p2_e],
                                         [r_o2[k2], r_o2[k2] * 0.45], sections=6))
                branch_tips.append(p2_e)
                r_o3 = _mb._murray_partage(r_o2[k2] * 0.7, 2, rng_t)
                for k3 in range(2):
                    az3 = az2 + (0.55 if k3 == 0 else -0.60)
                    el3 = el2 + float(rng_t.uniform(-0.15, 0.30))
                    d3 = np.array([math.cos(el3) * math.cos(az3), max(0.1, math.sin(el3)), math.cos(el3) * math.sin(az3)])
                    d3 /= max(float(np.linalg.norm(d3)), 1e-9)
                    p3_e = p2_e + d3 * (0.48 * len2)
                    branches.append(_tube_wt([p2_e - 0.006 * d3, p3_e],
                                             [r_o3[k3], r_o3[k3] * 0.42], sections=5))
                    branch_tips.append(p3_e)

        branches_m = trimesh.util.concatenate(branches)
        add_node("Branches", _pbr(
            branches_m, [255, 255, 255, 255], metallic=0.0, roughness=1.0,
            uv=_uv_auto(branches_m.vertices),
            base_color_texture=tex_ecorce["couleur"],
            normal_texture=tex_ecorce["normale"],
            metallic_roughness_texture=tex_ecorce["orm"],
        ))

        # 3. Houppier organique asymétrique en sous-lobes ancrés aux extrémités des rameaux (zéro boule creuse)
        # + noyaux sombres intérieurs d'ombrage (atlas RGBA MASK + gradient AO COLOR_0)
        centre_h = np.array([0.02, 1.48, 0.0], dtype=np.float64)
        rx_h, ry_h, rz_h = 0.76, 0.56, 0.76
        centres_gr: list[tuple[np.ndarray, float]] = []
        for idx_t, tip in enumerate(branch_tips):
            sub_cnt = 4 if idx_t % 2 == 0 else 3
            for _ in range(sub_cnt):
                d_loc = rng_t.normal(size=3)
                d_loc /= max(float(np.linalg.norm(d_loc)), 1e-6)
                off = d_loc * float(rng_t.uniform(0.05, 0.22) * rx_h)
                off[1] *= 0.72
                centres_gr.append((tip + off, float(rng_t.uniform(0.18, 0.29))))
        for i_in in range(14):
            ang_i = i_in * _mb.ANGLE_OR
            rr_i = float(rng_t.uniform(0.16, 0.46))
            centres_gr.append((centre_h + np.array([rx_h * rr_i * math.cos(ang_i),
                                                    ry_h * float(rng_t.uniform(-0.35, 0.45)),
                                                    rz_h * rr_i * math.sin(ang_i)]),
                               float(rng_t.uniform(0.18, 0.26))))

        # Patron de coque mince galbée 3x3 étanche (18 sommets, 32 faces fermées, norme extérieure)
        ts_ = np.array([-1.0, 0.0, 1.0], dtype=np.float64)
        ag, bg = np.meshgrid(ts_, ts_, indexing="ij")
        af, bf = ag.ravel(), bg.ravel()
        uv_half = np.column_stack([0.5 + 0.5 * af, 0.5 + 0.5 * bf])
        uv_slab = np.vstack([uv_half, uv_half])
        faces_slab: list[list[int]] = []
        for rr in range(2):
            for cc in range(2):
                t00, t01, t10, t11 = rr * 3 + cc, rr * 3 + cc + 1, (rr + 1) * 3 + cc, (rr + 1) * 3 + cc + 1
                faces_slab.extend([[t00, t10, t11], [t00, t11, t01]])
                b00, b01, b10, b11 = 9 + t00, 9 + t01, 9 + t10, 9 + t11
                faces_slab.extend([[b00, b11, b10], [b00, b01, b11]])
        rim = [0, 1, 2, 5, 8, 7, 6, 3]
        for k_r in range(len(rim)):
            r0, r1 = rim[k_r], rim[(k_r + 1) % len(rim)]
            faces_slab.extend([[r0, r1, 9 + r1], [r0, 9 + r1, 9 + r0]])
        faces_slab_arr = np.asarray(faces_slab, dtype=np.int64)

        all_v, all_n, all_uv, all_f, all_c0 = [], [], [], [], []
        v_off = 0
        for pt_c, r_card in centres_gr:
            d_ext = pt_c - centre_h
            dn = d_ext / max(float(np.linalg.norm(d_ext)), 1e-9)
            ref = np.array([0.0, 1.0, 0.0]) if abs(dn[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
            u_a = np.cross(ref, dn)
            u_a /= max(float(np.linalg.norm(u_a)), 1e-9)
            v_a = np.cross(dn, u_a)
            ang_r = float(rng_t.uniform(0.0, 2.0 * math.pi))
            ca_r, sa_r = math.cos(ang_r), math.sin(ang_r)
            ur = ca_r * u_a + sa_r * v_a
            vr = -sa_r * u_a + ca_r * v_a
            for tilt, rot_c in ((0.35, 0.0), (-0.32, 1.3)):
                cc_, ss_ = math.cos(rot_c), math.sin(rot_c)
                ax1 = cc_ * ur + ss_ * vr
                ax2 = -ss_ * ur + cc_ * vr
                bombe = (0.18 - 0.16 * (af ** 2 + bf ** 2) * 0.5) * r_card
                top_pts = (
                    pt_c[None, :]
                    + (af * r_card)[:, None] * ax1[None, :]
                    + (bf * r_card * 0.82)[:, None] * (ax2 * math.cos(tilt) + dn * math.sin(tilt))[None, :]
                    + bombe[:, None] * dn[None, :]
                )
                eps_th = 0.0025
                pts_pair = np.vstack([top_pts + eps_th * dn[None, :], top_pts - eps_th * dn[None, :]])
                rel_p = pts_pair - centre_h[None, :]
                nrm_p = rel_p / np.maximum(np.linalg.norm(rel_p, axis=1, keepdims=True), 1e-6)
                d_ell = np.sqrt((rel_p[:, 0] / rx_h) ** 2 + (rel_p[:, 1] / ry_h) ** 2 + (rel_p[:, 2] / rz_h) ** 2)
                hn = np.clip((rel_p[:, 1] / ry_h + 1.0) * 0.5, 0.0, 1.0)
                ao = np.clip(0.38 + 0.62 * np.clip(0.68 * d_ell + 0.32 * hn, 0.0, 1.15), 0.38, 1.0)
                c0_p = np.column_stack([
                    np.clip(ao * (0.90 + 0.16 * hn), 0.2, 1.0),
                    np.clip(ao * (0.96 + 0.08 * hn), 0.2, 1.0),
                    np.clip(ao * (0.86 - 0.14 * hn), 0.2, 1.0),
                    np.ones_like(ao),
                ]).astype(np.float32)
                all_v.append(pts_pair)
                all_n.append(nrm_p)
                all_uv.append(uv_slab)
                all_f.append(faces_slab_arr + v_off)
                all_c0.append(c0_p)
                v_off += 18

        canopy_mesh = trimesh.Trimesh(
            vertices=np.vstack(all_v),
            faces=np.vstack(all_f),
            vertex_normals=np.vstack(all_n),
            process=False,
        )
        canopy_mesh.vertex_attributes["COLOR_0"] = np.vstack(all_c0)
        tex_feuilles = _mats.textures("feuillage", 256)
        add_node("Canopy_Foliage", _pbr(
            canopy_mesh, [255, 255, 255, 255], metallic=0.0, roughness=1.0, uv=np.vstack(all_uv),
            base_color_texture=tex_feuilles["couleur"],
            normal_texture=tex_feuilles["normale"],
            metallic_roughness_texture=tex_feuilles["orm"],
            alpha_mode="MASK", alpha_cutoff=0.42, double_sided=True,
        ))

    elif kind == "ocean_grid":
        n_sub = 48
        gx = np.linspace(-1.4, 1.4, n_sub + 1)
        gz = np.linspace(-1.4, 1.4, n_sub + 1)
        xs, zs = np.meshgrid(gx, gz)
        ocean, uv_ocean = _build_watertight_grid_slab(
            xs, gz * 0 + zs,
            lambda x, z: 0.18 + 0.028 * np.sin(2.4 * x) * np.cos(2.0 * z),
            y_bottom=0.0,
            vertical_mode=False,
        )
        add_node("Ocean_Surface", _pbr(ocean, [32, 118, 176, 255], metallic=0.06, roughness=0.14, uv=uv_ocean))

    elif kind == "flag_cloth":
        pole = _cyl(0.024, 1.80, (0.0, 0.90, 0.0), sections=16, axis="y")
        base_p = _cyl(0.11, 0.06, (0.0, 0.03, 0.0), sections=20, axis="y")
        finial = trimesh.creation.icosphere(subdivisions=2, radius=0.045)
        finial.apply_translation((0.0, 1.82, 0.0))
        add_node("Flag_Pole", _pbr(trimesh.util.concatenate([pole, base_p, finial]), [192, 198, 206, 255], metallic=0.88, roughness=0.25))

        n_sub = 48
        ux = np.linspace(0.026, 0.98, n_sub + 1)
        vy = np.linspace(1.06, 1.74, n_sub + 1)
        xs, ys = np.meshgrid(ux, vy)
        cloth, uv_cloth = _build_watertight_grid_slab(
            xs, ys,
            lambda x, y: 0.055 * ((x - 0.026) / 0.954) * np.sin(5.0 * x + 2.5 * y),
            y_bottom=0.006,
            vertical_mode=True,
        )
        add_node("Flag_Cloth", _pbr(cloth, [198, 48, 52, 255], metallic=0.02, roughness=0.78, uv=uv_cloth))

    else:  # "softbody_slime" ou repli générique organique
        slime = trimesh.creation.icosphere(subdivisions=4, radius=0.38)
        v = slime.vertices.copy()
        # Profil goutte/blob souple posé à plat sur y = 0
        yn = np.clip((v[:, 1] + 0.38) / 0.76, 0.0, 1.0)
        radial_bulge = 1.15 - 0.32 * (yn ** 1.4)
        v[:, 0] *= radial_bulge
        v[:, 2] *= radial_bulge
        v[:, 1] = np.maximum(0.0, (v[:, 1] + 0.36) * 0.95)
        slime.vertices = v
        slime.fix_normals()
        add_node("Slime_Core", _pbr(slime, [64, 196, 128, 255], metallic=0.04, roughness=0.16))

    glb_bytes = scene.export(file_type="glb", include_normals=True)
    tmp = out_path.with_suffix(".tmp.glb")
    tmp.write_bytes(glb_bytes)
    # Normalise la sérialisation glTF 2.0 : convertir toute matrice trimesh en `translation`
    # pure (requis pour l'animation TRS glTF 2.0) et attacher les `extras` par nœud (ex: pitch_radius).
    doc, blob = glb_io.load(tmp)
    changed_doc = False
    for mesh in doc.get("meshes") or []:
        for prim in mesh.get("primitives") or []:
            attrs = prim.get("attributes")
            if isinstance(attrs, dict) and "_COLOR_0" in attrs and "COLOR_0" not in attrs:
                attrs["COLOR_0"] = attrs.pop("_COLOR_0")
                changed_doc = True
    for nd in doc.get("nodes") or []:
        mat = nd.pop("matrix", None)
        if isinstance(mat, list) and len(mat) == 16:
            changed_doc = True
            m = np.array(mat, dtype=np.float64).reshape((4, 4)).T
            tr = [float(m[0, 3]), float(m[1, 3]), float(m[2, 3])]
            if np.allclose(m[:3, :3], np.eye(3), atol=1e-6):
                if any(abs(v) > 1e-7 for v in tr):
                    nd["translation"] = tr
            else:
                scale_v, _, angles_v, trans_v, _ = trimesh.transformations.decompose_matrix(m)
                nd["translation"] = [float(v) for v in trans_v]
                if not np.allclose(scale_v, [1.0, 1.0, 1.0], atol=1e-6):
                    nd["scale"] = [float(v) for v in scale_v]
                q_wxyz = trimesh.transformations.quaternion_from_euler(*angles_v)
                q_xyzw = [float(q_wxyz[1]), float(q_wxyz[2]), float(q_wxyz[3]), float(q_wxyz[0])]
                if not np.allclose(q_xyzw, [0.0, 0.0, 0.0, 1.0], atol=1e-6):
                    nd["rotation"] = q_xyzw
        nm = nd.get("name")
        if nm and nm in node_extras:
            changed_doc = True
            nd.setdefault("extras", {}).update(node_extras[nm])
    if changed_doc:
        glb_io.save(tmp, doc, blob)
    os.replace(tmp, out_path)
    return {
        "ok": True,
        "glb_path": str(out_path),
        "procedural_kind": kind,
        "nodes": nodes_created,
        "watertight": watertight_all,
        "verts": tot_verts,
        "faces": tot_faces,
    }


# ---------------------------------------------------------------------------
#  Solveur Spatial BVH / Raycast & Composeur glTF 2.0 Non-Destructif
# ---------------------------------------------------------------------------

def _quat_to_rot(q: list[float]) -> np.ndarray:
    x, y, z, w = [float(v) for v in q]
    return np.array([
        [1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w)],
        [2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w)],
        [2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y)],
    ], dtype=np.float64)


def _yaw_quat(angle_rad: float) -> list[float]:
    h = 0.5 * float(angle_rad)
    return [0.0, float(math.sin(h)), 0.0, float(math.cos(h))]


def _load_merged_trimesh(glb_path: str | Path) -> trimesh.Trimesh:
    sc = trimesh.load(str(glb_path), force="scene")
    if isinstance(sc, trimesh.Trimesh):
        return sc
    meshes = sc.dump()
    if not meshes:
        return trimesh.creation.box(extents=(0.5, 0.5, 0.5))
    return trimesh.util.concatenate(meshes) if len(meshes) > 1 else meshes[0]


def _transformed_bounds(mesh: trimesh.Trimesh, scale: list[float], rot_quat: list[float],
                        trans: list[float]) -> tuple[np.ndarray, np.ndarray]:
    verts = np.asarray(mesh.vertices, dtype=np.float64)
    if not len(verts):
        z = np.array(trans, dtype=np.float64)
        return z, z
    r = _quat_to_rot(rot_quat)
    s = np.asarray(scale, dtype=np.float64)
    v_w = (verts * s[None, :]) @ r.T + np.asarray(trans, dtype=np.float64)[None, :]
    return v_w.min(axis=0), v_w.max(axis=0)


def _raycast_support_y(support_mesh: trimesh.Trimesh, scale: list[float], rot_quat: list[float],
                       trans: list[float], cx: float, cz: float, fallback_top_y: float) -> float:
    m = support_mesh.copy()
    m.vertices = (np.asarray(m.vertices, dtype=np.float64) * np.asarray(scale)[None, :]) @ _quat_to_rot(rot_quat).T + np.asarray(trans)[None, :]
    top_bound = float(m.vertices[:, 1].max())
    offsets = ((0.0, 0.0), (0.06, 0.0), (-0.06, 0.0), (0.0, 0.06), (0.0, -0.06))
    origins = np.array([[cx + ox, top_bound + 1.0, cz + oz] for ox, oz in offsets], dtype=np.float64)
    dirs = np.tile(np.array([[0.0, -1.0, 0.0]], dtype=np.float64), (len(offsets), 1))
    try:
        locs, _, _ = m.ray.intersects_location(origins, dirs)
        if len(locs):
            return float(locs[:, 1].max())
    except Exception:  # noqa: BLE001
        pass
    return fallback_top_y


def _resolve_glb_path(item: dict[str, Any]) -> str:
    raw = item.get("glb_path") or item.get("path") or item.get("glb")
    if not raw or not str(raw).strip():
        raise KeyError("glb_path (ou alias 'path' / 'glb') requis dans l'entité")
    return str(raw)


def solve_scene_layout(entities_with_glbs: list[dict[str, Any]], relation_hint: str = "auto") -> list[dict[str, Any]]:
    """Calcule `(scale, translation, rotation_quat)` sans collision (BVH/AABB + raycast, `min_clearance >= 0.04`)."""
    if not entities_with_glbs:
        return []

    min_clearance = 0.05
    items: list[dict[str, Any]] = []
    meshes: list[trimesh.Trimesh] = []
    scales: list[list[float]] = []

    for idx, raw in enumerate(entities_with_glbs):
        item = dict(raw)
        glb_p = _resolve_glb_path(item)
        item["glb_path"] = glb_p
        mesh = _load_merged_trimesh(glb_p)
        meshes.append(mesh)
        bmin, bmax = np.asarray(mesh.bounds[0], dtype=np.float64), np.asarray(mesh.bounds[1], dtype=np.float64)
        ext = np.maximum(bmax - bmin, 1e-4)
        max_ext = float(ext.max())
        s_val = float(item["scale_hint"]) if item.get("scale_hint") else (
            1.4 / max_ext if max_ext > 10.0 else (0.8 / max_ext if max_ext < 0.05 else 1.0)
        )
        scales.append([s_val, s_val, s_val])
        item.setdefault("id", f"entity_{idx}")
        items.append(item)

    n = len(items)
    translations: list[list[float]] = [[0.0, 0.0, 0.0] for _ in range(n)]
    quats: list[list[float]] = [[0.0, 0.0, 0.0, 1.0] for _ in range(n)]
    stacked_pairs: set[tuple[int, int]] = set()

    if n == 1:
        bmin, bmax = _transformed_bounds(meshes[0], scales[0], quats[0], [0.0, 0.0, 0.0])
        cx, cz = 0.5 * (bmin[0] + bmax[0]), 0.5 * (bmin[2] + bmax[2])
        translations[0] = [-float(cx), -float(bmin[1]), -float(cz)]
    else:
        rel_global = relation_hint if relation_hint != "auto" else next(
            (
                str(it.get("spatial_relation") or "")
                for it in items
                if str(it.get("spatial_relation") or "auto") not in ("", "auto", "standalone")
            ),
            "side_by_side",
        )
        if rel_global in ("auto", "standalone", ""):
            rel_global = "side_by_side"

        if rel_global == "face_to_face":
            if n == 2:
                quats[0] = _yaw_quat(math.pi * 0.5)
                quats[1] = _yaw_quat(-math.pi * 0.5)
                b0_min, b0_max = _transformed_bounds(meshes[0], scales[0], quats[0], [0.0, 0.0, 0.0])
                b1_min, b1_max = _transformed_bounds(meshes[1], scales[1], quats[1], [0.0, 0.0, 0.0])
                gap = max(0.30, min_clearance + 0.15)
                w0_x = float(b0_max[0] - b0_min[0])
                w1_x = float(b1_max[0] - b1_min[0])
                total_w = w0_x + gap + w1_x
                x0 = -0.5 * total_w - float(b0_min[0])
                x1 = -0.5 * total_w + w0_x + gap - float(b1_min[0])
                translations[0] = [x0, -float(b0_min[1]), -0.5 * float(b0_min[2] + b0_max[2])]
                translations[1] = [x1, -float(b1_min[1]), -0.5 * float(b1_min[2] + b1_max[2])]
            else:
                radii = []
                for i in range(n):
                    bm0, bm1 = _transformed_bounds(meshes[i], scales[i], [0.0, 0.0, 0.0, 1.0], [0.0, 0.0, 0.0])
                    radii.append(0.5 * float(math.hypot(bm1[0] - bm0[0], bm1[2] - bm0[2])))
                r_ring = max(0.8, (sum(radii) + n * (min_clearance + 0.10)) / math.pi)
                for i in range(n):
                    ang = 2.0 * math.pi * float(i) / float(n)
                    px, pz = r_ring * math.sin(ang), r_ring * math.cos(ang)
                    quats[i] = _yaw_quat(ang + math.pi)
                    bm0, bm1 = _transformed_bounds(meshes[i], scales[i], quats[i], [0.0, 0.0, 0.0])
                    cx, cz = 0.5 * float(bm0[0] + bm1[0]), 0.5 * float(bm0[2] + bm1[2])
                    translations[i] = [px - cx, -float(bm0[1]), pz - cz]

        elif rel_global in ("stand_on", "sit_on", "hover_above"):
            id_to_idx = {it["id"]: idx for idx, it in enumerate(items)}
            # Par défaut : entité 1 est le support de l'entité 0 (et autres placées à côté)
            placed_flags = [False] * n
            # Identifier tous les supports ciblés
            targets: dict[int, int] = {}
            for i, it in enumerate(items):
                r_i = str(it.get("spatial_relation") or (rel_global if i == 0 else "auto"))
                if r_i in ("stand_on", "sit_on", "hover_above"):
                    t_idx = id_to_idx.get(it.get("target_entity_id"), 1 if i == 0 else 0)
                    if t_idx != i:
                        targets[i] = t_idx

            # D'abord ancrer tous les supports au sol (côte à côte si multiples)
            support_indices = [i for i in range(n) if i not in targets]
            x_cur = 0.0
            gap = max(0.12, min_clearance + 0.06)
            for s_idx in support_indices:
                bm0, bm1 = _transformed_bounds(meshes[s_idx], scales[s_idx], quats[s_idx], [0.0, 0.0, 0.0])
                tx = x_cur - float(bm0[0])
                translations[s_idx] = [tx, -float(bm0[1]), -0.5 * float(bm0[2] + bm1[2])]
                x_cur += float(bm1[0] - bm0[0]) + gap
                placed_flags[s_idx] = True

            # Centrer les supports sur X
            if support_indices:
                s_mins = [_transformed_bounds(meshes[s], scales[s], quats[s], translations[s])[0][0] for s in support_indices]
                s_maxs = [_transformed_bounds(meshes[s], scales[s], quats[s], translations[s])[1][0] for s in support_indices]
                shift_x = -0.5 * float(min(s_mins) + max(s_maxs))
                for s_idx in support_indices:
                    translations[s_idx][0] += shift_x

            # Empiler les entités portées sur leur support par raycast vertical exact
            # (d'abord stand_on/sit_on, puis hover_above pour garantir un dégagement vertical net au-dessus de l'ensemble)
            ordered_targets = sorted(
                targets.items(),
                key=lambda kv: 1 if str(items[kv[0]].get("spatial_relation") or rel_global) == "hover_above" else 0,
            )
            stacked_top_by_target: dict[int, float] = {}
            placed_on_target: dict[int, list[int]] = {}
            for i, t_idx in ordered_targets:
                sup_min, sup_max = _transformed_bounds(meshes[t_idx], scales[t_idx], quats[t_idx], translations[t_idx])
                sup_cx = 0.5 * float(sup_min[0] + sup_max[0])
                sup_cz = 0.5 * float(sup_min[2] + sup_max[2])
                y_surf = _raycast_support_y(
                    meshes[t_idx], scales[t_idx], quats[t_idx], translations[t_idx],
                    sup_cx, sup_cz, float(sup_max[1]),
                )
                r_i = str(items[i].get("spatial_relation") or rel_global)
                sup_h = max(0.1, float(sup_max[1] - sup_min[1]))
                bm0, bm1 = _transformed_bounds(meshes[i], scales[i], quats[i], [0.0, 0.0, 0.0])
                cx_i = 0.5 * float(bm0[0] + bm1[0])
                cz_i = 0.5 * float(bm0[2] + bm1[2])
                if r_i == "hover_above":
                    base_top = max(y_surf, stacked_top_by_target.get(t_idx, y_surf))
                    vert_gap = max(0.45, 0.35 * sup_h, min_clearance)
                    translations[i] = [sup_cx - cx_i, base_top + vert_gap - float(bm0[1]), sup_cz - cz_i]
                else:
                    vert_gap = max(0.015, 0.02) if r_i in ("stand_on", "sit_on") else max(0.05, min_clearance)
                    translations[i] = [sup_cx - cx_i, y_surf + vert_gap - float(bm0[1]), sup_cz - cz_i]
                    top_i = translations[i][1] + float(bm1[1])
                    stacked_top_by_target[t_idx] = max(stacked_top_by_target.get(t_idx, y_surf), top_i)
                stacked_pairs.add((min(i, t_idx), max(i, t_idx)))
                for sib in placed_on_target.get(t_idx, []):
                    stacked_pairs.add((min(i, sib), max(i, sib)))
                placed_on_target.setdefault(t_idx, []).append(i)

        elif rel_global == "orbit_around":
            bm0, bm1 = _transformed_bounds(meshes[0], scales[0], quats[0], [0.0, 0.0, 0.0])
            translations[0] = [-0.5 * float(bm0[0] + bm1[0]), -float(bm0[1]), -0.5 * float(bm0[2] + bm1[2])]
            r_center = 0.5 * float(math.hypot(bm1[0] - bm0[0], bm1[2] - bm0[2]))
            orb_r = []
            for i in range(1, n):
                om0, om1 = _transformed_bounds(meshes[i], scales[i], [0.0, 0.0, 0.0, 1.0], [0.0, 0.0, 0.0])
                orb_r.append(0.5 * float(math.hypot(om1[0] - om0[0], om1[2] - om0[2])))
            r_orbit = r_center + (max(orb_r) if orb_r else 0.3) + max(0.28, min_clearance + 0.16)
            for k, i in enumerate(range(1, n)):
                ang = 2.0 * math.pi * float(k) / float(max(1, n - 1))
                px, pz = r_orbit * math.sin(ang), r_orbit * math.cos(ang)
                quats[i] = _yaw_quat(ang + math.pi * 0.5)
                om0, om1 = _transformed_bounds(meshes[i], scales[i], quats[i], [0.0, 0.0, 0.0])
                translations[i] = [
                    px - 0.5 * float(om0[0] + om1[0]),
                    0.35 - float(om0[1]),
                    pz - 0.5 * float(om0[2] + om1[2]),
                ]

        else:  # side_by_side
            gap = max(0.10, min_clearance + 0.05)
            x_cur = 0.0
            for i in range(n):
                bm0, bm1 = _transformed_bounds(meshes[i], scales[i], quats[i], [0.0, 0.0, 0.0])
                translations[i] = [x_cur - float(bm0[0]), -float(bm0[1]), -0.5 * float(bm0[2] + bm1[2])]
                x_cur += float(bm1[0] - bm0[0]) + gap
            mins_x = [_transformed_bounds(meshes[i], scales[i], quats[i], translations[i])[0][0] for i in range(n)]
            maxs_x = [_transformed_bounds(meshes[i], scales[i], quats[i], translations[i])[1][0] for i in range(n)]
            shift_x = -0.5 * float(min(mins_x) + max(maxs_x))
            for i in range(n):
                translations[i][0] += shift_x

    # Passe de garantie anti-collision BVH/AABB : assure `min_clearance >= 0.04` entre entités non empilées
    for _ in range(8):
        moved = False
        aabbs = [_transformed_bounds(meshes[i], scales[i], quats[i], translations[i]) for i in range(n)]
        for i in range(n):
            for j in range(i + 1, n):
                if (i, j) in stacked_pairs:
                    continue
                a0, a1 = aabbs[i]
                b0, b1 = aabbs[j]
                ov_x = min(a1[0], b1[0]) - max(a0[0], b0[0])
                ov_y = min(a1[1], b1[1]) - max(a0[1], b0[1])
                ov_z = min(a1[2], b1[2]) - max(a0[2], b0[2])
                if ov_x > -min_clearance and ov_y > -min_clearance and ov_z > -min_clearance:
                    push = min_clearance + ov_x + 0.01
                    sign = 1.0 if (0.5 * (b0[0] + b1[0]) >= 0.5 * (a0[0] + a1[0])) else -1.0
                    translations[j][0] += sign * push * 0.5
                    translations[i][0] -= sign * push * 0.5
                    moved = True
        if not moved:
            break

    placed: list[dict[str, Any]] = []
    for i, item in enumerate(items):
        wmin, wmax = _transformed_bounds(meshes[i], scales[i], quats[i], translations[i])
        placed.append({
            **item,
            "scale": [round(float(v), 6) for v in scales[i]],
            "translation": [round(float(v), 6) for v in translations[i]],
            "rotation_quat": [round(float(v), 6) for v in quats[i]],
            "world_aabb": {"min": [round(float(v), 6) for v in wmin], "max": [round(float(v), 6) for v in wmax]},
        })
    return placed


def _remap_texture_indices_inplace(obj: Any, tex_off: int) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, dict) and k.lower().endswith("texture") and isinstance(v.get("index"), int):
                v["index"] += tex_off
            _remap_texture_indices_inplace(v, tex_off)
    elif isinstance(obj, list):
        for elem in obj:
            _remap_texture_indices_inplace(elem, tex_off)


def compose_multi_entity_gltf_scene(placed_entities: list[dict[str, Any]], output_glb: str | Path) -> dict[str, Any]:
    """Assemble 1..N GLB (statiques, riggés, morph targets ou animés) en un glTF 2.0 multi-nœuds sans fusion destructrice."""
    if not placed_entities:
        raise ValueError("aucune entité à composer")

    out_path = Path(output_glb)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    out_doc: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "AuroraIA-StrategyPlanner"},
        "scene": 0,
        "scenes": [{"name": "AuroraMultiEntityScene", "nodes": []}],
        "nodes": [],
        "meshes": [],
        "materials": [],
        "textures": [],
        "images": [],
        "samplers": [],
        "skins": [],
        "accessors": [],
        "bufferViews": [],
        "buffers": [{"byteLength": 0}],
    }
    merged_blob = bytearray()
    merged_samplers: list[dict[str, Any]] = []
    merged_channels: list[dict[str, Any]] = []
    ext_used: set[str] = set()
    ext_req: set[str] = set()

    for idx, item in enumerate(placed_entities):
        doc, blob = glb_io.load(_resolve_glb_path(item))
        ext_used.update(doc.get("extensionsUsed") or [])
        ext_req.update(doc.get("extensionsRequired") or [])

        bv_off = len(out_doc["bufferViews"])
        acc_off = len(out_doc["accessors"])
        img_off = len(out_doc["images"])
        samp_off = len(out_doc["samplers"])
        tex_off = len(out_doc["textures"])
        mat_off = len(out_doc["materials"])
        mesh_off = len(out_doc["meshes"])
        skin_off = len(out_doc["skins"])
        node_off = len(out_doc["nodes"])

        # 1) BufferViews alignés sur 4 octets
        for src_bv in doc.get("bufferViews") or []:
            bv = copy.deepcopy(src_bv)
            while len(merged_blob) % 4:
                merged_blob.append(0)
            src_start = int(bv.get("byteOffset", 0) or 0)
            src_len = int(bv.get("byteLength", 0) or 0)
            bv["buffer"] = 0
            bv["byteOffset"] = len(merged_blob)
            if src_len > 0:
                merged_blob.extend(memoryview(blob)[src_start:src_start + src_len])
            out_doc["bufferViews"].append(bv)

        # 2) Accessors (avec sparse si présent)
        for src_acc in doc.get("accessors") or []:
            acc = copy.deepcopy(src_acc)
            if isinstance(acc.get("bufferView"), int):
                acc["bufferView"] += bv_off
            sparse = acc.get("sparse")
            if isinstance(sparse, dict):
                if isinstance(sparse.get("indices"), dict) and isinstance(sparse["indices"].get("bufferView"), int):
                    sparse["indices"]["bufferView"] += bv_off
                if isinstance(sparse.get("values"), dict) and isinstance(sparse["values"].get("bufferView"), int):
                    sparse["values"]["bufferView"] += bv_off
            out_doc["accessors"].append(acc)

        # 3) Images, Samplers, Textures, Materials
        for src_img in doc.get("images") or []:
            img = copy.deepcopy(src_img)
            if isinstance(img.get("bufferView"), int):
                img["bufferView"] += bv_off
            out_doc["images"].append(img)

        for src_sp in doc.get("samplers") or []:
            out_doc["samplers"].append(copy.deepcopy(src_sp))

        for src_tx in doc.get("textures") or []:
            tx = copy.deepcopy(src_tx)
            if isinstance(tx.get("source"), int):
                tx["source"] += img_off
            if isinstance(tx.get("sampler"), int):
                tx["sampler"] += samp_off
            out_doc["textures"].append(tx)

        for src_mat in doc.get("materials") or []:
            mat = copy.deepcopy(src_mat)
            _remap_texture_indices_inplace(mat, tex_off)
            out_doc["materials"].append(mat)

        # 4) Meshes (y compris morph targets dans primitives[].targets)
        for src_mesh in doc.get("meshes") or []:
            mesh = copy.deepcopy(src_mesh)
            for prim in mesh.get("primitives") or []:
                attrs = prim.get("attributes") or {}
                for ak, av in list(attrs.items()):
                    if isinstance(av, int):
                        attrs[ak] = av + acc_off
                if isinstance(prim.get("indices"), int):
                    prim["indices"] += acc_off
                if isinstance(prim.get("material"), int):
                    prim["material"] += mat_off
                targets = prim.get("targets")
                if isinstance(targets, list):
                    for tgt in targets:
                        if isinstance(tgt, dict):
                            for tk, tv in list(tgt.items()):
                                if isinstance(tv, int):
                                    tgt[tk] = tv + acc_off
            out_doc["meshes"].append(mesh)

        # 5) Skins
        for src_skin in doc.get("skins") or []:
            skin = copy.deepcopy(src_skin)
            if isinstance(skin.get("inverseBindMatrices"), int):
                skin["inverseBindMatrices"] += acc_off
            if isinstance(skin.get("skeleton"), int):
                skin["skeleton"] += node_off
            if isinstance(skin.get("joints"), list):
                skin["joints"] = [int(j) + node_off for j in skin["joints"]]
            out_doc["skins"].append(skin)

        # 6) Nodes + nœud parent portant la transformation spatiale de l'entité
        src_scenes = doc.get("scenes") or [{"nodes": list(range(len(doc.get("nodes") or [])))}]
        src_sc_idx = int(doc.get("scene", 0) or 0)
        src_roots = [int(r) + node_off for r in (src_scenes[src_sc_idx].get("nodes") or [])]

        for src_node in doc.get("nodes") or []:
            node = copy.deepcopy(src_node)
            if isinstance(node.get("children"), list):
                node["children"] = [int(c) + node_off for c in node["children"]]
            if isinstance(node.get("mesh"), int):
                node["mesh"] += mesh_off
            if isinstance(node.get("skin"), int):
                node["skin"] += skin_off
            out_doc["nodes"].append(node)

        wrapper_idx = len(out_doc["nodes"])
        wrapper_node = {
            "name": str(item.get("id") or f"Entity_{idx}"),
            "translation": [float(v) for v in (item.get("translation") or [0.0, 0.0, 0.0])],
            "rotation": [float(v) for v in (item.get("rotation_quat") or [0.0, 0.0, 0.0, 1.0])],
            "scale": [float(v) for v in (item.get("scale") or [1.0, 1.0, 1.0])],
            "children": src_roots,
        }
        out_doc["nodes"].append(wrapper_node)
        out_doc["scenes"][0]["nodes"].append(wrapper_idx)

        # 7) Animations fusionnées dans un seul clip unifié `animations[0]`
        for anim in doc.get("animations") or []:
            samp_base = len(merged_samplers)
            for s in anim.get("samplers") or []:
                sc = copy.deepcopy(s)
                if isinstance(sc.get("input"), int):
                    sc["input"] += acc_off
                if isinstance(sc.get("output"), int):
                    sc["output"] += acc_off
                merged_samplers.append(sc)
            for ch in anim.get("channels") or []:
                cc = copy.deepcopy(ch)
                if isinstance(cc.get("sampler"), int):
                    cc["sampler"] += samp_base
                tgt = cc.get("target")
                if isinstance(tgt, dict) and isinstance(tgt.get("node"), int):
                    tgt["node"] += node_off
                merged_channels.append(cc)

    while len(merged_blob) % 4:
        merged_blob.append(0)
    out_doc["buffers"] = [{"byteLength": len(merged_blob)}]
    if merged_samplers and merged_channels:
        out_doc["animations"] = [{
            "name": "AuroraUnifiedSceneMotion",
            "samplers": merged_samplers,
            "channels": merged_channels,
        }]
    if ext_used:
        out_doc["extensionsUsed"] = sorted(ext_used)
    if ext_req:
        out_doc["extensionsRequired"] = sorted(ext_req)

    # La spécification glTF 2.0 interdit les tableaux optionnels vides
    for opt_key in ("skins", "textures", "images", "samplers", "materials", "meshes", "accessors", "bufferViews"):
        if not out_doc.get(opt_key):
            out_doc.pop(opt_key, None)

    size_bytes = glb_io.save(out_path, out_doc, bytes(merged_blob))
    return {
        "ok": True,
        "glb_path": str(out_path),
        "entity_count": len(placed_entities),
        "node_count": len(out_doc["nodes"]),
        "mesh_count": len(out_doc.get("meshes") or []),
        "skin_count": len(out_doc.get("skins") or []),
        "animation_channels": len(merged_channels),
        "size_bytes": int(size_bytes),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Planificateur stratégique multi-entités & composeur glTF 2.0")
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--contrat", default=None, help="Chemin optionnel vers un contrat aurora.lecture-demande.v2")
    parser.add_argument("--animation", default="auto", choices=("auto", "on", "off"))
    parser.add_argument("--relation", default="auto")
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--build-scene", action="store_true")
    parser.add_argument("--output-glb", default=None)
    args = parser.parse_args(argv)

    contrat = None
    if args.contrat:
        contrat = json.loads(Path(args.contrat).read_text(encoding="utf-8"))
    plan = plan_3d_strategy(args.prompt, contrat, animation_mode=args.animation)
    if args.plan_only or not args.build_scene:
        print(json.dumps(plan, ensure_ascii=False))
        return 0

    out_glb = Path(args.output_glb or (Path.cwd() / "scene_strategy.glb")).resolve()
    work_dir = out_glb.parent / (out_glb.stem + "_entities")
    work_dir.mkdir(parents=True, exist_ok=True)
    built: list[dict[str, Any]] = []
    for ent in plan["entities"]:
        ent_glb = work_dir / f"{ent['id']}.glb"
        gen = generate_procedural_or_cad_entity(ent, ent_glb)
        built.append({**ent, "glb_path": gen["glb_path"]})
    placed = solve_scene_layout(built, relation_hint=args.relation)
    composed = compose_multi_entity_gltf_scene(placed, out_glb)
    print(json.dumps({"plan": plan, "placed": placed, "composed": composed}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
