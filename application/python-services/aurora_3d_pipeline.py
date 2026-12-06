#!/usr/bin/env python
"""Aurora 3D end-to-end orchestrator — one command turns a prompt into a
Meshy-grade GLB with full audit trail.

Chain:
   1. Optional pre-route: classify the prompt (subject_kind_extractor) so
      we know whether to use multi-view by default (organic / character /
      creature → multi-view yes; product / generic → single-view to save
      compute).
   2. FLUX synth (single or multi-view) → reference PNG(s).
   3. TRELLIS.2 run on the front view (+ multi-view aux if available).
   4. auto_rescue chain (extract kind → score → bake / reshape if needed).
   5. Return audit JSON: every stage's path + score + delta.

Idempotent — re-runs with the same run_id reuse existing intermediate
files unless --force is passed.

Usage:
   python aurora_3d_pipeline.py --prompt "..." --run-id X [--multi-view]
   python aurora_3d_pipeline.py --prompt "..." --run-id X --auto-multiview
                       (decides multi-view based on extracted kind)
   python aurora_3d_pipeline.py --prompt "..." --run-id X --force --pretty

Schema: aurora.pipeline.v1.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT_DIR = REPO_ROOT / "application" / "output" / "3d"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from subject_kind_extractor import extract_kind  # noqa: E402
from flux_reference_synth import audit_multiview_consistency, synth, synth_multiview  # noqa: E402
from auto_rescue_mesh import auto_rescue  # noqa: E402
from neural_process import run_neural_process  # noqa: E402
try:
    # Faithful-scene composer: forces every requested facet (identity, decor,
    # mechanical, fluids, luminous, motion) of a COMPOUND prompt into an explicit
    # MUST-render contract so the CLI/tunnel path matches the UI's fidelity
    # instead of letting FLUX collapse the scene to its dominant noun.
    from faithful_scene_prompt import compose_faithful_prompt, refine_subject_kind  # noqa: E402
except ImportError:  # composer is a soft dependency — pipeline still runs without it
    compose_faithful_prompt = None  # type: ignore[assignment]
    refine_subject_kind = None  # type: ignore[assignment]
try:
    from optimize_textured_mesh import optimize as _optimize_textured_mesh  # noqa: E402
except ImportError:  # optional viewer-optimisation step
    _optimize_textured_mesh = None  # type: ignore[assignment]
try:
    from tracker_helper import record_dispatch as _record_tracker_dispatch  # noqa: E402
except ImportError:  # tracker_helper is a soft dependency
    _record_tracker_dispatch = None  # type: ignore[assignment]

# Choix du pipeline renvoyé au moteur de routage de l'interface.
# Le miroir Python (route_test.py) a été retiré : on retombe proprement
# sur le défaut FLUX -> Hunyuan3D quand aucun routeur n'est disponible.
_SCRIPTS_DIR = REPO_ROOT / "application" / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
try:
    from route_test import route_pipeline  # noqa: E402
except ImportError:  # routeur absent — l'orchestrateur continue (défaut FLUX)
    route_pipeline = None  # type: ignore[assignment]

# Kinds where multi-view materially helps (silhouette / aspect axis is the
# usual failure for these). For abstract-shape kinds (sphere, generic) the
# extra cost rarely pays off.
MULTIVIEW_RECOMMENDED_KINDS = {
    "character", "humanoid", "quadruped", "creature", "vehicle", "pc_tower",
    "case", "computer",
    # iter24.fix: motherboards / electrical_system need multi-view because
    # silhouette + component layout (M.2 slots, OLED screen, IO ports) is the
    # whole point of recognisability. Single front view loses ~40% of the
    # identity for users who know the brand.
    "motherboard", "electrical_system", "pcb",
}


# La table de repères visuels par nom de marque (cartes mères, câbles…) ajoutée au prompt de référence par motif
# est retirée du moteur le 21/11/2026 (archivée dans archives/moteur_prompt_reference_20261121/) : une règle par
# nom est interdite ; un produit nommé est décrit par le modèle de langage et retrouvé sur de vraies images.


_UI_DIAGNOSTIC_SPLIT_RE = re.compile(
    r"\n+(?:Animation is (?:explicitly OFF|enabled):|"
    r"Intent 3D detecte:|"
    r"Preset d action ou mouvement selectionne:|"
    r"Contraintes 3D prioritaires:|"
    r"Contraintes de mouvement ou articulation:|"
    r"Sous-ensembles mobiles a (?:rendre lisibles|separer visuellement):|"
    r"Sous-ensembles fixes ou ancrages|"
    r"Priorites de detail 3D:|"
    r"Recherche technique prioritaire:|"
    r"Risques a respecter:|"
    r"Verification multi-vues requise:|"
    r"Notes de reference:)",
    re.IGNORECASE,
)


def _strip_internal_ui_diagnostics(prompt: str) -> str:
    """Retire les blocs de diagnostic interne ajoutes par l'interface avant de
    soumettre le prompt au decoupage de scene, au classifieur ou a FLUX.
    Conserve les precisions utilisateur explicites ("Precision 3D utilisateur:")."""
    raw = (prompt or "").strip()
    if not raw:
        return ""
    m = _UI_DIAGNOSTIC_SPLIT_RE.search(raw)
    if not m:
        return raw
    clean_head = raw[:m.start()].strip()
    tail = raw[m.start():]
    extras: list[str] = []
    for pat in (
        r"Precision 3D utilisateur:\s*(.+)",
        r"Precision utilisateur:\s*(.+)",
        r"Mouvement nomme\s+\"[^\"]+\"\s+compris[^:]*:\s*(.+)",
    ):
        for hit in re.finditer(pat, tail, flags=re.IGNORECASE):
            val = hit.group(1).strip()
            if val and val not in clean_head:
                extras.append(val)
    if extras:
        return (clean_head + "\n" + "\n".join(extras)).strip()
    return clean_head or raw


def _a_une_texture_image(glb: str) -> bool:
    """Verifie qu'un GLB possede une vraie baseColorTexture reliee a une image."""
    try:
        import json as _json
        import struct as _st
        with open(glb, "rb") as _f:
            _h = _f.read(12)
            if len(_h) < 12 or _h[:4] != b"glTF":
                return False
            _lg, _typ = _st.unpack("<II", _f.read(8))
            if _typ != 0x4E4F534A:
                return False
            _doc = _json.loads(_f.read(_lg).decode("utf-8", "replace"))
        if not _doc.get("textures") or not _doc.get("images"):
            return False
        for _m in _doc.get("materials", []):
            _pbr = _m.get("pbrMetallicRoughness") or {}
            if _pbr.get("baseColorTexture") is not None:
                return True
        return False
    except Exception:  # noqa: BLE001
        return False


def _a_de_la_couleur(glb: str) -> bool:
    """Un GLB porte-t-il une COULEUR reelle (et pas une metallicRoughness nue ou un gris neutre) ?

    TRELLIS/`to_glb` ou les moteurs shape-only peuvent sortir un mesh dont le seul
    materiau a une texture metallicRoughness sans baseColorTexture, ou un
    baseColorFactor gris neutre uniforme [0.5, 0.5, 0.5]. Ici on exige un albedo
    exploitable : baseColorTexture reelle, COLOR_0 par sommet, OU un
    baseColorFactor chromatique (saturation > 0.04).
    """
    try:
        import json as _json
        import struct as _st
        with open(glb, "rb") as _f:
            _h = _f.read(12)
            if len(_h) < 12 or _h[:4] != b"glTF":
                return False
            _lg, _typ = _st.unpack("<II", _f.read(8))
            if _typ != 0x4E4F534A:
                return False
            _doc = _json.loads(_f.read(_lg).decode("utf-8", "replace"))
        has_images = bool(_doc.get("textures") and _doc.get("images"))
        for _m in _doc.get("materials", []):
            _pbr = _m.get("pbrMetallicRoughness") or {}
            if _pbr.get("baseColorTexture") and has_images:
                return True
            _fct = _pbr.get("baseColorFactor")
            if _fct and len(_fct) >= 3:
                _r, _g, _b = float(_fct[0]), float(_fct[1]), float(_fct[2])
                if max(_r, _g, _b) - min(_r, _g, _b) > 0.04:
                    return True
        if any('COLOR_0' in primitive.get('attributes', {})
               for mesh in _doc.get('meshes', []) for primitive in mesh.get('primitives', [])):
            return True
        return False
    except Exception:  # noqa: BLE001
        return False


def _explicit_material_requested(prompt: str, kind: str | None = None) -> bool:
    """Detecte si le prompt demande explicitement une texture ou matiere PBR specifique."""
    text = f"{prompt or ''} {kind or ''}".lower()
    if re.search(
        r"\b(texture[sd]?|textur[eé][es]?|mati[eè]res?|mat[eé]riaux?|materials?|pbr|"
        r"bois|wood(?:en)?|ch[eê]ne|noyer|acajou|m[eé]tal(?:lique)?|metal(?:lic)?|"
        r"acier|steel|fer|iron|chrome|chrom[eé]|or|gold|dor[eé]|cuivre|copper|bronze|laiton|"
        r"verre|glass|cristal|crystal|eau|water|marbre|marble|pierre|stone|b[eé]ton|concrete|"
        r"cuir|leather|tissu|fabric|velours|velvet|soie|silk|fourrure|fur|peluche|plush|laine|wool|"
        r"carbone|carbon|n[eé]on|neon|led|rgb|bross[eé]|brushed|verni|laqu[eé]|clearcoat|rouill[eé]|rust)\b",
        text,
    ):
        return True
    return False



# POSE DE REPOS POUR LE SQUELETTE (15/11/2026). Quand l'animation est demandée, le sujet animé
# par son propre corps est reconstruit AVANT son mouvement : membres droits et écartés du corps,
# rien qui se touche. Une référence en pleine action (personnage en course, bras devant le torse)
# fond les membres entre eux à la reconstruction et déchire le rig ; le mouvement est porté par
# l'animation, pas par la sculpture. Formulé pour toute anatomie, pas seulement les bipèdes.
REST_POSE_CUES = (
    "at rest in a neutral rigging pose before any movement starts: body straight and symmetric, every limb, "
    "fin, wing or tail held slightly away from the body (arms about 45 degrees from the torso and legs slightly "
    "apart for a biped), nothing touching or crossing, no action, no motion blur, "
    "full body entirely visible from head to feet, front view, isolated on clean neutral background, "
    "sharp detailed face, clear detailed eyes")


def resolve_photo_framing_and_identity(
    rectify_meta: dict[str, Any] | None = None,
    semantique: dict[str, Any] | None = None,
    prompt: str = "",
) -> tuple[str | None, bool]:
    """Résout de façon générale `framing_type` (`bust_portrait`, `head_closeup`, `three_quarter`, `full_body`)
    et `is_real_human` depuis les métadonnées de `photo_rectifier` et de l'analyse sémantique."""
    rm = rectify_meta if isinstance(rectify_meta, dict) else {}
    sem = semantique if isinstance(semantique, dict) else {}
    sem_in_rm = rm.get("semantique") if isinstance(rm.get("semantique"), dict) else {}
    merged_sem = {**sem_in_rm, **sem}

    raw_framing = (
        rm.get("framing_type")
        or (rm.get("cadrage") or {}).get("framing_type")
        or rm.get("plan_cadrage")
        or merged_sem.get("framing_type")
        or merged_sem.get("plan_cadrage")
    )
    framing_norm: str | None = None
    if raw_framing:
        ft = str(raw_framing).strip().lower().replace("-", "_").replace(" ", "_")
        alias_map = {
            "bust_portrait": "bust_portrait",
            "bust": "bust_portrait",
            "buste": "bust_portrait",
            "portrait_buste": "bust_portrait",
            "upper_body": "bust_portrait",
            "head_closeup": "head_closeup",
            "closeup": "head_closeup",
            "close_up": "head_closeup",
            "gros_plan": "head_closeup",
            "tete": "head_closeup",
            "head": "head_closeup",
            "headshot": "head_closeup",
            "three_quarter": "three_quarter",
            "trois_quarts": "three_quarter",
            "mi_corps": "three_quarter",
            "half_body": "three_quarter",
            "full_body": "full_body",
            "corps_entier": "full_body",
            "plein_pied": "full_body",
        }
        framing_norm = alias_map.get(ft, ft if ft in {"bust_portrait", "head_closeup", "three_quarter", "full_body"} else None)

    restyle_re = bool(
        re.search(
            r"\b(cartoon|anime|manga|chibi|figurine|cel[- ]?shad|voxel|clay|pixar|peluche)\b",
            prompt or "",
            re.I,
        )
    )
    nat = str(merged_sem.get("nature_sujet") or "").strip().lower()
    med = str(merged_sem.get("medium_origine") or "").strip().lower()
    is_real_human = bool(
        rm.get("is_real_human") is True
        or merged_sem.get("is_real_human") is True
        or (nat == "personne_reelle" and med != "dessin_2d_plat")
        or (
            bool(rm.get("visage_detecte"))
            and med == "photo_reelle"
            and nat not in {"personnage_cartoon_2d", "animal_creature", "objet"}
        )
    )
    if restyle_re and nat != "personne_reelle" and rm.get("is_real_human") is not True and merged_sem.get("is_real_human") is not True:
        is_real_human = False
    return framing_norm, is_real_human


def moteurs_de_forme(choix: str | None) -> tuple[str, str]:
    """Moteur de forme principal et moteur de repli. Le choix ne dépend que de ce que l'appelant demande
    explicitement, jamais du sujet : (« trellis », « hunyuan3d ») par défaut, l'inverse sur demande."""
    if choix in ("hunyuan3d", "hunyuanworld", "hunyuanworldmirror"):
        return "hunyuan3d", "trellis"
    return "trellis", "hunyuan3d"


def _identite_du_contrat(lecture) -> dict:
    """Ce que la lecture de la demande sait déjà de l'identité, pour le contrat de fidélité : `{"identite": nom}`
    (ou None quand aucun sujet n'est nommé). Sans lecture valide : rien, le contrat cherche lui-même."""
    if not (isinstance(lecture, dict) and lecture.get("source") == "llm"):
        return {}
    noms = [str(s.get("nom")) for s in (lecture.get("sujets") or []) if s.get("nomme") and s.get("nom")]
    return {"identite": noms[0] if noms else None}


# Interdiction de marquage, commune aux deux voies du prompt de référence.
_SANS_MARQUAGE = (", no lettering, labels, logos, signatures, watermarks or 3D print branding unless explicitly "
                  "requested by the user; reference branding is not a user request")


def _lecture_pour_reference(lecture: dict | None, style_demande: dict | None) -> dict | None:
    """Le contrat de lecture qui pilote le prompt de référence, ou None (voie ancienne).

    L'appelant le passe (`lecture=`) ; à défaut, `style_demande` est l'objet `style` d'une lecture rangée dans
    `_LECTURES_DEMANDE` (le pipeline passe `_lecture.get("style")`, le même objet) : la lecture est retrouvée par
    identité de cet objet, jamais par ressemblance de texte.
    """
    if isinstance(lecture, dict) and lecture.get("source") == "llm":
        return lecture
    if isinstance(style_demande, dict):
        for _lu in list(_LECTURES_DEMANDE.values()):
            if isinstance(_lu, dict) and _lu.get("source") == "llm" and _lu.get("style") is style_demande:
                return _lu
    return None


def _prompt_reference_du_contrat(lecture: dict, *, motion_prompt: str | None, framing_type: str | None,
                                 objet_isole: bool, interroger=None) -> str:
    """Voie unique du prompt de référence quand la demande a été lue (faithful_scene_prompt.composer_prompt_reference).

    L'audit de la composition est rangé dans la lecture (`lecture["prompt_reference"]`) et une composition de repli
    (modèle de langage indisponible après reprise) est dite sur la sortie de progression.
    """
    from faithful_scene_prompt import composer_prompt_reference

    composition = composer_prompt_reference(
        lecture, animation_appliquee=bool(str(motion_prompt or "").strip()), repos=REST_POSE_CUES,
        cadrage=framing_type, objet_isole=objet_isole, interroger=interroger)
    audit = composition["audit"]
    lecture["prompt_reference"] = audit
    description = audit.get("description") or {}
    if description.get("source") != "llm":
        print("PROGRESS:reference:description du sujet indisponible (%s) — composition minimale tirée du contrat de "
              "lecture" % str(description.get("motif"))[:160], flush=True)
    if audit.get("contradictions"):
        print("PROGRESS:reference:prompt de référence incohérent — %s" % " ; ".join(audit["contradictions"]), flush=True)
    return composition["prompt"].rstrip(" .") + _SANS_MARQUAGE


def enhance_flux_prompt(prompt: str, *, motion_prompt: str | None = None,
                        subject_kind: str | None = None,
                        objet_isole: bool = False,
                        corps_articule: bool | None = None,
                        framing_type: str | None = None,
                        style_demande: dict | None = None,
                        sujets_nommes: list | None = None,
                        lecture: dict | None = None,
                        interroger_modele=None) -> str:
    """Prompt de l'image de référence (voies CLI, tunnel, extension).

    VOIE UNIQUE QUAND LA DEMANDE A ÉTÉ LUE (21/11/2026). Avec un contrat de lecture valide (`lecture=`, ou retrouvé
    par `style_demande`), le prompt est composé d'un seul chemin depuis ce contrat : description du sujet par le
    modèle de langage local, pose (repos de rig si `motion_prompt` annonce une animation, sinon l'action demandée
    avec ses objets), médium du style DEMANDÉ, cadrage et fond (faithful_scene_prompt.composer_prompt_reference).
    `interroger_modele(systeme, message, modele) -> texte` remplace l'accès au modèle (tests hors ligne).

    Sans lecture (ancien appelant) : l'ancienne composition par couches demeure — directeur cognitif, repères de
    corps, garde-fous de style, contrat multi-éléments (compound only), isolement d'un objet de scène.
    """
    _lecture_ref = _lecture_pour_reference(lecture, style_demande)
    if _lecture_ref is not None:
        return _prompt_reference_du_contrat(_lecture_ref, motion_prompt=motion_prompt, framing_type=framing_type,
                                            objet_isole=objet_isole, interroger=interroger_modele)
    out = _strip_internal_ui_diagnostics(prompt).strip()
    _demande_nue = out          # les mots de la demande, avant tout enrichissement
    # LE STYLE VIENT DE LA DEMANDE, D'UNE SEULE SOURCE (21/11/2026). `style_demande` est le style lu par
    # `lecture_demande` (ses mots exacts, ou rien). Sans lui, plusieurs détecteurs se contredisaient : pour
    # « une exploratrice polaire en parka » la consigne disait à la fois « photorealistic » et « authentic anime
    # cel-shaded styling », et le classeur de styles, lancé sur le texte enrichi, lisait le mot « anime » dans la
    # liste des exclusions. Règle : aucun mot de style dans la demande = rendu réaliste ; le style ne se déduit
    # jamais du sujet.
    _style_lu = isinstance(style_demande, dict)
    _style_dit = " ".join(str((style_demande or {}).get("texte") or "").split()) if _style_lu else ""
    _aucun_style_demande = _style_lu and not _style_dit and not (style_demande or {}).get("cible")
    # Style lu mais lecture introuvable (appelant qui copie le dict, tunnel, CLI) : le médium vient quand même du
    # style DEMANDÉ (universal_style_engine.clause_de_medium), jamais du classeur lancé sur le sujet ni des modes de
    # rendu du directeur (contre-preuve du 21/11/2026 : « style anime » y recevait « detailed realistic skin » et
    # « physically based studio photography », le défaut (d) du banc).
    _medium_lu = None
    if _style_lu:
        try:
            from universal_style_engine import clause_de_medium as _clause_de_medium
            _medium_lu = _clause_de_medium(style_demande)
        except Exception as _exc_med:  # noqa: BLE001 — dit ; le classeur reprend la main
            print("PROGRESS:reference:clause de médium indisponible (%r)" % (_exc_med,), flush=True)
    _photographique = _medium_lu is None or bool(_medium_lu.get("photographique"))
    _ontology_decision = None
    try:
        if str(REPO_ROOT) not in sys.path:
            sys.path.insert(0, str(REPO_ROOT))
        from agi_core.prompt_intelligence import analyze_and_direct_prompt
        _ontology_decision = analyze_and_direct_prompt(out, target_module="3d")
    except Exception as _exc_dir:  # noqa: BLE001 — la panne est dite, la voie de repli continue
        print("PROGRESS:reference:directeur du prompt en panne (%r) — gabarits de repli" % (_exc_dir,), flush=True)
        _ontology_decision = None
    if isinstance(_ontology_decision, dict) and _ontology_decision.get("llm_panne"):
        print("PROGRESS:reference:modèle de langage indisponible pour le prompt (%s) — gabarit de repli"
              % str(_ontology_decision["llm_panne"])[:160], flush=True)

    if _ontology_decision:
        _eng_subj = (_ontology_decision.get("english_subject") or "").strip()
        _directed_en = (_ontology_decision.get("directed_prompt_en") or "").strip()
        # Sans modèle de langage, le directeur ne traduit plus (tables archivées le 21/11/2026) : sa description
        # reprend la demande telle quelle, déjà en tête du prompt ; elle n'y est pas recopiée une seconde fois.
        if _demande_nue and _demande_nue in _directed_en:
            _directed_en = _directed_en.replace(_demande_nue, "the subject described above")
        _has_style_or_canon = bool(
            _ontology_decision.get("canonical_character_id")
            or _ontology_decision.get("explicit_stylized_override")
            or _ontology_decision.get("explicit_real_textures_override")
            or _ontology_decision.get("effective_render_mode") in {
                "native_anime_stylized",
                "hybrid_real_to_stylized",
                "hybrid_anime_with_real_textures",
                "native_game_stylized",
            }
        )
        if _directed_en and _directed_en[:36].lower() not in out.lower():
            out = out.rstrip(",.") + ", " + _directed_en
        elif _eng_subj and _has_style_or_canon and _eng_subj[:36].lower() not in out.lower():
            out = out.rstrip(",.") + ", " + _eng_subj

    _kind_l = (subject_kind or "").lower()
    # AUCUNE LISTE DE MOTS NE DÉCIDE DU CORPS (contre-preuve du 21/11/2026). Cette voie s'exécute quand la lecture de
    # la demande manque — le cas même du banc, modèle en panne mémoire — et décidait du corps par des listes de
    # métiers et d'espèces (« boxeuse », « renard »…) et par des références de modèles de cartes mères :
    # une règle par sujet, et le défaut de l'escrimeuse (métier absent des listes = objet). Ce qui décide, dans
    # l'ordre : la lecture (`corps_articule`), le genre que l'appelant a déterminé (`subject_kind`), puis l'ontologie
    # du directeur cognitif ; sans aucun des trois, le sujet n'est pas déclaré un corps.
    _kinds_de_corps = {"character", "creature", "humanoid", "quadruped"}
    # genres d'appelant qui ne sont jamais un corps (énumération des genres du pipeline, `kind`)
    _kinds_sans_corps = {"motherboard", "pc_tower", "computer", "product", "vehicle", "gadget", "architecture"}
    _ontologies_de_corps = {"anime_manga_character", "real_human_subject", "game_character_or_asset", "game_3d_character"}
    _est_corps = corps_articule if corps_articule is not None else bool(
        _kind_l in _kinds_de_corps
        or (_kind_l not in _kinds_sans_corps and _ontology_decision
            and _ontology_decision.get("subject_ontology") in _ontologies_de_corps))
    # Revêtement d'un corps (plumes, écailles, chitine, fourrure) : la classe de surface que le directeur a lue, ou
    # le genre de l'appelant ; jamais une liste d'espèces.
    _surfaces_animales = {"feathered_avian", "scaled_draconic_reptilian", "chitin_arthropod", "furred_mammal"}
    if _est_corps:
        if motion_prompt and framing_type not in {"bust_portrait", "head_closeup"}:
            # Le mouvement a déjà été retiré du sujet par la lecture de la demande ; une liste de
            # verbes ne le retirait que pour les tournures prévues (« qui cours » passait).
            _base_cues = REST_POSE_CUES
        elif framing_type == "head_closeup":
            _base_cues = ("close-up head and shoulders portrait framing matching reference, front view, "
                          "isolated on clean white studio background, sharp detailed face, clear detailed eyes")
        elif framing_type == "bust_portrait":
            _base_cues = ("bust portrait framing from head to upper torso matching reference, without inventing legs, "
                          "front view, isolated on clean white studio background, sharp detailed face, clear detailed eyes")
        else:
            _base_cues = ("full body entirely visible from head to feet, front view, isolated on clean white studio background, "
                          "sharp detailed face, clear detailed eyes")
        _surface_class = (_ontology_decision or {}).get("creature_surface_class", "humanoid_or_generic")
        _render_mode = (_ontology_decision or {}).get("effective_render_mode", "native_photorealistic")
        _stylized_submode = (_ontology_decision or {}).get("stylized_submode")
        if _aucun_style_demande:
            _render_mode, _stylized_submode = "native_photorealistic", None
        if _medium_lu is not None and not _photographique and _render_mode in {
                "native_photorealistic", "hybrid_anime_with_real_textures"}:
            # le style demandé n'est pas une photographie : aucune peau réelle (les mots du médium suivent plus bas)
            _render_mode = "style_demande_non_photographique"
        if _render_mode in {"native_anime_stylized", "hybrid_real_to_stylized", "native_game_stylized"}:
            if _stylized_submode in {"cartoon_figurine", "figurine_toy"}:
                _pose_cues = _base_cues + ", complete full-body head-to-toe 3D collectible cartoon vinyl/chibi figurine with oversized cartoon head (1:2.5 head-to-body ratio), big expressive glossy 3D cartoon eyes, smooth moulded PVC and painted resin toy surfaces without realistic human skin pores, compact sculpted cartoon body holding signature accessory, standing on a circular collector display pedestal base"
            elif _stylized_submode == "clay_or_plush":
                _pose_cues = _base_cues + ", tactile 3D claymation and plush toy aesthetic, rounded volumetric forms, clean articulated limbs"
            elif _stylized_submode == "lowpoly_voxel":
                _pose_cues = _base_cues + ", crisp geometric low-poly and voxel 3D in-game aesthetic, clean faceted planes, articulated limbs"
            elif _stylized_submode == "cartoon_3d":
                _pose_cues = _base_cues + ", authentic 3D cartoon animation aesthetic, vibrant cartoon colors, expressive cartoon silhouette and proportions, clean stylized cartoon surfaces without realistic human skin pores, articulated hands and limbs"
            elif _render_mode == "native_game_stylized" and _stylized_submode is None:
                _pose_cues = _base_cues + ", authentic 100% faithful in-game 3D character and asset reproduction, preserving the original video game's canonical geometry, armor/costume details, proportions, and native game-engine PBR materials without altering its original artistic style, detailed articulated hands and limbs"
            else:
                _pose_cues = _base_cues + ", authentic anime cel-shaded styling, clean stylized anime skin without realistic human skin pores, detailed articulated hands"
        elif _render_mode == "hybrid_anime_with_real_textures":
            _pose_cues = _base_cues + ", preserve iconic character silhouette and costume with photorealistic real human skin pores, detailed articulated hands"
        elif _kind_l in {"creature", "quadruped"} or _surface_class in _surfaces_animales:
            if _surface_class == "feathered_avian":
                _pose_cues = _base_cues + ", wings and tail feathers clearly defined, highly detailed natural plumage"
            elif _surface_class == "scaled_draconic_reptilian":
                _pose_cues = _base_cues + ", tail and limbs clearly separated, highly detailed natural scales and dermal plates"
            elif _surface_class == "chitin_arthropod":
                _pose_cues = _base_cues + ", articulated legs and pincers clearly separated, detailed chitinous exoskeleton"
            else:
                _pose_cues = _base_cues + ", tail fully visible, highly detailed natural fur"
        else:
            # Le revêtement d'un corps vient de sa description, jamais de cette clause : « detailed realistic skin »
            # donnait une peau à un robot de métal rouillé (contre-preuve du 21/11/2026).
            _pose_cues = _base_cues + ", detailed hands"
        if framing_type in {"bust_portrait", "head_closeup"}:
            if _base_cues[:24] not in out:
                out = out.rstrip(",.") + ", " + _pose_cues
        elif "full body entirely visible" not in out:
            out = out.rstrip(",.") + ", " + _pose_cues
    if _ontology_decision:
        _mandatory = _ontology_decision.get("mandatory_attributes_en") or []
        if _mandatory:
            out = out.rstrip(",.") + ", mandatory details: " + "; ".join(_mandatory)
    # LA LISTE DES EXCLUSIONS FERME LES CLAUSES POSITIVES (22/11/2026). Elle s'écrit « strictly exclude: a, b, c » :
    # toute clause accolée APRÈS elle par une virgule en devenait un élément. Mesure (test_style_sans_anatomie,
    # exploratrice polaire sans style demandé) : la clause de médium photographique se lisait « strictly exclude:
    # cartoon style, anime style, high-end photorealistic image… » — le médium demandé était EXCLU. Elle est donc
    # posée après le médium et les garde-fous de style, qui s'accolent par des virgules.
    _excluded = (_ontology_decision.get("excluded_items_en") or []) if _ontology_decision else []

    # Les garde-fous de style du moteur de styles mêlent le médium (trait, matière, blocs) et, parce qu'ils ont
    # été écrits pour des personnages, la figure (« character », « full body standing », yeux, bouche). Accolées
    # à un objet, les clauses de figure lui donnaient une silhouette de personnage (banc du 21/11/2026) : un
    # sujet sans corps ne reçoit que les clauses du médium.
    try:
        from universal_style_engine import classify_style as _classify_flux_style, garde_fous_sans_figure
        # Le classeur lit les mots de la demande, jamais le texte enrichi (dont la liste des exclusions). Un style
        # lu donne son médium lui-même : le classeur ne sert qu'aux appelants qui ne disent aucun style.
        _s_prof = None if (_aucun_style_demande or _medium_lu is not None) else _classify_flux_style(_demande_nue)
        if _medium_lu is not None and _medium_lu.get("texte") and _medium_lu["texte"][:32].lower() not in out.lower():
            out = out.rstrip(",.") + ", " + _medium_lu["texte"]
        if _s_prof and _s_prof.get("style_id") != "photorealistic_pbr":
            _pos_g = (_s_prof.get("2d_positive_guardrails") or "").strip()
            if not _est_corps:
                _pos_g = garde_fous_sans_figure(_pos_g)
            if _pos_g and _pos_g[:32].lower() not in out.lower():
                out = out.rstrip(",.") + ", " + _pos_g
    except Exception:  # noqa: BLE001
        pass
    if _excluded:
        out = out.rstrip(",.") + ", strictly exclude: " + ", ".join(_excluded)

    # Layer 2 — faithful-scene contract (compound prompts only; no-op otherwise).
    # JAMAIS pour un objet SEUL d'une scene. L'orchestrateur genere une entite
    # a la fois et lui accole l'ambiance de la scene ("eclairage neon vert et
    # cyan sur fond sombre"); le contrat lit cette ambiance comme des elements
    # a rendre et ordonne "ne simplifie pas a un seul sujet". FLUX dessine donc
    # de vrais TUBES NEON a cote du sujet, et la porte compare ensuite un mug
    # 3D seul a une reference mug + deux neons: "ne correspond pas a la
    # demande". Mesure du 27/08: bureau, souris, mug et personnage refuses de
    # cette facon, scene reduite a deux objets. Une sous-generation doit
    # produire UN sujet isole — l'ambiance l'eclaire, elle ne s'y ajoute pas.
    # Le contrat de fidélité se calcule sur LA DEMANDE, jamais sur le texte enrichi : lu sur l'enrichissement, il
    # rendait obligatoire ce que les couches précédentes venaient d'inventer (« water tank » d'une description
    # devenait « l'eau doit être rendue », « standing » d'un gabarit devenait un sujet secondaire à dessiner).
    if compose_faithful_prompt is not None and not objet_isole:
        try:
            # `sujets_nommes` : les noms propres que la lecture de la demande a trouvés (liste vide = aucun).
            # Quand l'appelant la fournit, le contrat ne redemande pas l'identité à un second modèle.
            _options_contrat = {} if sujets_nommes is None else {"identite": (sujets_nommes[0] if sujets_nommes else None)}
            composed = compose_faithful_prompt(
                _demande_nue, subject_kind=subject_kind, motion_prompt=motion_prompt, **_options_contrat,
            )
            _texte_contrat = str(composed.get("prompt") or "")
            if composed.get("applied") and _texte_contrat.startswith(_demande_nue):
                out = out + _texte_contrat[len(_demande_nue):]
        except Exception as exc:  # noqa: BLE001 — never break synth on composer error
            sys.stderr.write(f"[faithful-scene] composer failed: {exc}\n")

    # Layer 3 — ISOLEMENT, pour un objet SEUL d'une scene. L'orchestrateur
    # accole l'ambiance de la scene a chaque entite ("eclairage neon vert et
    # cyan sur fond sombre"); FLUX la prend au mot et dessine de vrais TUBES
    # NEON a cote du sujet. La reference du mug en portait deux — et la porte,
    # comparant un mug 3D seul a cette image, a conclu "ne correspond pas a la
    # demande" (idem bureau, souris, personnage: scene reduite a deux objets
    # le 27/08). L'ambiance doit ECLAIRER le sujet, pas peupler le cadre.
    if objet_isole:
        # L'EXPOSITION compte autant que l'isolement: cette image ne sert pas
        # a faire joli, elle sert a TEXTURER. Une ambiance "fond sombre" rend
        # une reference a 49/255 dont 68% de pixels quasi noirs, et le service
        # en tire un atlas 8K a 1,2/255 — du noir plein, sans un detail
        # (mesure du 27/08 sur la chaise: geometrie parfaite, texture morte,
        # refusee par la porte). La teinte de l'ambiance doit COLORER la
        # lumiere, jamais plonger le sujet dans le noir.
        out = out.rstrip(" .,") + (
            ". UN SEUL objet dans l'image: le sujet decrit, isole et entier, "
            "centre, sur fond uni neutre CLAIR (gris moyen), pleinement "
            "ECLAIRE et bien expose, matiere et couleurs nettement lisibles, "
            "aucune zone bouchee dans le noir. L'eclairage cite (neons, "
            "lumieres) teinte la lumiere mais AUCUNE source lumineuse, aucun "
            "tube, aucun meuble ni accessoire ne doit apparaitre dans le "
            "cadre, et le fond n'est jamais sombre.")

    if not _photographique:
        out = _sans_clauses_photographiques(out, _demande_nue)
    return out + _SANS_MARQUAGE


def _sans_clauses_photographiques(texte: str, demande: str) -> str:
    """Retire de NOS clauses (jamais des mots de la demande) celles qui disent une photographie ou une peau réelle,
    quand le style demandé n'en est pas une. Les clauses sont séparées par des virgules ou des points ; la demande,
    en tête, est gardée telle quelle. Ce qui est retiré est dit sur la sortie de progression."""
    from faithful_scene_prompt import _mots_de_photographie

    tete, reste = (texte[:len(demande)], texte[len(demande):]) if demande and texte.startswith(demande) else ("", texte)
    gardees, retirees = [], []
    for morceau in re.split(r"(?<=[,.;])\s+", reste):
        (retirees if _mots_de_photographie(morceau, demande) else gardees).append(morceau)
    if retirees:
        print("PROGRESS:reference:style demandé non photographique — clauses photographiques retirées : %s"
              % " | ".join(m.strip(" ,.;") for m in retirees)[:300], flush=True)
    return (tete + " ".join(gardees)).rstrip(" ,;")



def _record_pipeline_dispatch(run_id: str, prompt: str, started_at: str, *,
                              status: str, verdict: str,
                              files_touched: list[str] | None = None,
                              metadata: dict | None = None) -> None:
    """Best-effort tracker dispatch under 3d-lead. Never raises."""
    if _record_tracker_dispatch is None:
        return
    try:
        _record_tracker_dispatch(
            "3d-lead",
            f"pipeline {run_id}: {prompt[:60]}",
            started_at=started_at,
            status=status,
            verdict=verdict,
            files_touched=files_touched or [],
            metadata=metadata,
        )
    except Exception:  # noqa: BLE001 — never break the pipeline on tracking
        pass


def _kind_to_intent_purpose(kind: str | None) -> str:
    """Map the Stage-0 subject kind to the Hunyuan worker's intent_purpose so the
    correct shape/texture quality branch fires (v90)."""
    k = (kind or "").lower()
    if k in {"character", "humanoid", "creature", "quadruped"}:
        return "character"
    if k in {"product", "gadget", "motherboard", "computer", "pc_tower", "case",
             "vehicle", "sphere"}:
        return "product"
    if k in {"mechanical_part", "assembly", "mechanism"}:
        return "mechanical_part"
    return "visual_preview"


def trellis_python() -> str:
    """Interpreteur qui sait REELLEMENT charger TRELLIS.2.

    CAUSE RACINE mesuree le 2026-07-22 (l'app et le CLI ne se comportaient pas
    pareil): l'application lance le pipeline avec le python de ComfyUI, ou
    TRELLIS est INDISPONIBLE ("ImportError: No module named 'flex_gemm'"), alors
    que le venv de l'application le charge parfaitement. Resultat: depuis l'UI,
    TRELLIS etait juge absent -> bascule multivue/Hunyuan -> echecs, pendant que
    les memes commandes en CLI (venv app) marchaient. On resout en pointant
    explicitement l'interpreteur qui possede TRELLIS.
    Surchargeable par AURORA_TRELLIS_PY.
    """
    env_py = os.environ.get("AURORA_TRELLIS_PY")
    if env_py and os.path.isfile(env_py):
        return env_py
    venv_py = REPO_ROOT / "application" / ".venv" / "bin" / "python"
    if venv_py.is_file():
        return str(venv_py)
    return sys.executable


_NEURAL_AVAIL_CACHE: dict = {}


def hunyuan_python() -> str:
    """Use the application's engine environment, as for TRELLIS."""
    env_py = os.environ.get("AURORA_HUNYUAN_PY")
    if env_py and os.path.isfile(env_py):
        return env_py
    venv_py = REPO_ROOT / "application" / ".venv" / "bin" / "python"
    return str(venv_py) if venv_py.is_file() else sys.executable


def neural_engine_readiness(engine: str) -> dict:
    """Probe imports and CUDA in the interpreter that will execute the engine.

    No weights are loaded. A short-lived cache avoids repeating expensive
    imports within a run while allowing a repaired driver to be detected.
    """
    if engine not in {"trellis", "hunyuan3d"}:
        return {"available": False, "engine": engine,
                "error": f"Moteur neural inconnu : {engine}"}
    py = trellis_python() if engine == "trellis" else hunyuan_python()
    key = (engine, py, os.environ.get("AURORA_TRELLIS_ROOT"))
    cached = _NEURAL_AVAIL_CACHE.get(key)
    if cached and time.monotonic() - cached[0] < 15:
        return dict(cached[1])
    engine_dir = str(REPO_ROOT / "application" / "python-services" / "aurora_hunyuan")
    code = """import importlib, json, sys
result = {'available': False}
try:
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA indisponible : aucun GPU CUDA utilisable dans ce Python; verifier le pilote NVIDIA avec nvidia-smi')
    torch.cuda.init()
    sys.path.insert(0, sys.argv[1])
    if sys.argv[2] == 'trellis':
        wrapper = importlib.import_module('aurora_trellis_wrapper')
        result['available'] = bool(wrapper.is_available())
        result['error'] = wrapper.import_error() if not result['available'] else None
    else:
        from hy3dgen.shapegen import Hunyuan3DDiTFlowMatchingPipeline
        from hy3dgen.texgen import Hunyuan3DPaintPipeline
        wrapper = importlib.import_module('aurora_hunyuan_wrapper')
        result['available'] = bool(wrapper.is_available())
        result['error'] = None if result['available'] else 'Hunyuan3D indisponible dans ce Python'
except Exception as exc:
    result['error'] = type(exc).__name__ + ': ' + str(exc)
print('AURORA_3D_READINESS:' + json.dumps(result))
"""
    result = {"available": False, "engine": engine, "python": py}
    try:
        proc = subprocess.run([py, "-c", code, engine_dir, engine],
                              capture_output=True, text=True, timeout=60)
        payload = next((line[len("AURORA_3D_READINESS:"):]
                        for line in reversed((proc.stdout or "").splitlines())
                        if line.startswith("AURORA_3D_READINESS:")), None)
        if payload is not None:
            result.update(json.loads(payload))
            result["available"] = bool(result.get("available")) and proc.returncode == 0
        else:
            result["error"] = (proc.stderr or proc.stdout or
                               f"Sonde terminee avec le code {proc.returncode}")[-600:]
    except subprocess.TimeoutExpired:
        result["error"] = "Verification des dependances et de CUDA expiree apres 60 secondes"
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"{type(exc).__name__}: {exc}"
    _NEURAL_AVAIL_CACHE[key] = (time.monotonic(), dict(result))
    return result


def trellis_is_available() -> bool:
    """Teste la dispo de TRELLIS DANS l'interpreteur qui l'executera (sous-process).

    Un import in-process repondait selon le python COURANT (celui de ComfyUI
    depuis l'app) et donnait donc une reponse fausse pour le sous-process reel.
    """
    return bool(neural_engine_readiness("trellis")["available"])


def check_neural_runtime(engine: str = "auto") -> dict:
    """Inspect reconstruction engines only; no LLM, weights or generation."""
    choice = os.environ.get("AURORA_3D_ENGINE", engine or "auto").strip().lower()
    names = [choice] if choice in {"trellis", "hunyuan3d"} else ["trellis", "hunyuan3d"]
    engines = {name: neural_engine_readiness(name) for name in names}
    ready = any(item.get("available") for item in engines.values())
    remote = None
    if not ready and choice == "auto" and os.environ.get("AURORA_MESHY", "0") == "1":
        try:
            import meshy_client
            # joignable checks for configured credentials before sending a
            # read-only service request; it never starts a reconstruction.
            remote = meshy_client.joignable()
        except Exception as exc:  # noqa: BLE001
            remote = {"ok": False, "motif": f"{type(exc).__name__}: {exc}"}
        ready = bool(remote.get("ok"))
    error = None
    if not ready:
        reasons = "; ".join(f"{name}: {item.get('error') or 'indisponible'}"
                            for name, item in engines.items())
        error = f"Generation 3D neurale indisponible — {reasons}"
    return {"ok": bool(ready), "engines": engines, "engine": choice,
            "remote": remote, "error": error}


def _reexec_under_mem_scope() -> None:
    """Re-execute le pipeline ENTIER sous un plafond memoire cgroup (anti-GEL).

    Cause racine des gels machine (verifiee au journal): PAS un OOM kernel, mais un
    THRASH SWAP — 30 Go de RAM + 71 Go de swap: quand une etape lourde deborde
    (textures 16K ~1 Go/couche, spill GPU->RAM de l'allocateur TRELLIS), le systeme
    part en pagination massive, le bureau gele, et seul un reset dur s'en sort
    (journal qui s'arrete net a 05:17 sans aucun message).

    Fix GENERAL (pas un cache-misere): tout le pipeline + ses sous-process (TRELLIS,
    MV-Adapter, Blender...) tournent dans un scope systemd avec MemoryHigh/MemoryMax
    et MemorySwapMax bornes. Si une etape deborde, ELLE meurt (erreur claire dans
    l'audit) — la machine, elle, ne gele JAMAIS. Overridable par env, opt-out via
    AURORA_MEM_SCOPE_DISABLE=1.
    """
    if os.environ.get("AURORA_MEM_SCOPED") == "1":
        print("PROGRESS:memoire:plafond memoire actif (scope systemd) — protection du processus, sans garantie contre tout gel du PC",
              flush=True)
        return
    if os.environ.get("AURORA_MEM_SCOPE_DISABLE") == "1":
        return
    import shutil as _sh
    if not _sh.which("systemd-run"):
        return
    try:
        _probe = subprocess.run(
            ["systemd-run", "--user", "--scope", "--quiet", "--collect",
             "-p", "MemoryMax=1G", "true"],
            capture_output=True, timeout=15)
        if _probe.returncode != 0:
            return
    except Exception:  # noqa: BLE001
        return
    # Swap BORNE (6G): TRELLIS a besoin de ~25.5G au chargement (mesure OOM
    # kernel) — impossible en RAM pure sur 30G, mais un debordement BREF en swap
    # passe tres bien. Ce qui gele la machine est le CHURN SOUTENU, pas le pic:
    # sans MemoryHigh il n'y a pas de boucle de recyclage, et oomd
    # (ManagedOOMSwap=kill) tue le scope si le swap churne vraiment.
    # PAS de MemoryHigh: l'allocateur TRELLIS managé utilise de la memoire CUDA
    # UNIFIEE, NON-RECUPERABLE par le noyau. Un High force alors un recyclage
    # perpetuel a vide (pression 40-60%, process fige a High pile, pilote GPU
    # bloque -> ecran fige — constate a la boite noire, mort 06:29). Seul le
    # plafond DUR reste: le depasser = OOM-kill NET, pas d'agonie.
    # Dimension mesuree: la geometrie 1536_cascade managee a tenu 25 min sous
    # 26G+6G avant OOM, avec psiIo=0 tout du long (swap = pages froides parquees,
    # PAS de churn). Le pic legitime demande ~28G+quelques G de parking. La
    # protection anti-gel n'est PAS le plafond (il tue le travail legitime) mais
    # la SENTINELLE (_freeze_sentinel): churn IO / RAM epuisee -> abort propre.
    _max = os.environ.get("AURORA_MEM_MAX_GB", "29")
    _swap = os.environ.get("AURORA_MEM_SWAP_MAX_GB", "28")
    os.environ["AURORA_MEM_SCOPED"] = "1"
    sys.stdout.flush()
    sys.stderr.flush()
    os.execvp("systemd-run", [
        "systemd-run", "--user", "--scope", "--quiet", "--collect",
        "-p", f"MemoryMax={_max}G",
        "-p", f"MemorySwapMax={_swap}G",
        # PAS de ManagedOOMSwap=kill: mesure du 2026-07-22 19:25 — oomd a tue un run
        # PARFAITEMENT SAIN (pression memoire 0%, pression disque 0%) uniquement
        # parce que le swap atteignait 5.2 Go. Depuis le retrait de la cle USB il ne
        # reste que 8 Go de swap: le declencheur "90% du swap" devient un cheveu sur
        # la gachette pour une charge qui deborde normalement de quelques Go.
        # La vraie borne reste MemoryMax (plafond DUR) + la sentinelle (io/memoire/
        # vram/nvme), qui elles jugent la DETRESSE et pas le simple volume.
        sys.executable, *sys.argv,
    ])


def _freeze_sentinel() -> None:
    """Sentinelle anti-gel INTEGREE: surveille la pression IO et la RAM.

    Signature d'un gel imminent (mesuree sur 4 gels reels): pression IO/memoire
    SOUTENUE + RAM epuisee -> le bureau se fige avant que quiconque reagisse.
    Signature d'un run sain (mesuree aussi): psiIo ~0 meme avec 8G en swap
    (pages froides parquees). La sentinelle tue donc le pipeline PROPREMENT
    (SIGTERM puis exit) si: psi io 'full' avg10 > 45 sur 3 mesures consecutives,
    ou MemAvailable < 800 Mo sur 3 mesures. Toujours active, cout nul.
    Desactivable: AURORA_FREEZE_SENTINEL=0.
    """
    if os.environ.get("AURORA_FREEZE_SENTINEL", "1") != "1":
        return
    import signal
    import threading

    def _watch() -> None:
        bad_io = 0
        bad_mem = 0
        bad_ram = 0
        bad_swap = 0
        prev_pswpin = -1.0
        prev_pswpin_t = 0.0
        bad_vram = 0
        bad_nvme = 0
        while True:
            time.sleep(10)
            try:
                with open("/proc/pressure/io", "r", encoding="utf-8") as fh:
                    _full = [ln for ln in fh if ln.startswith("full")]
                io_avg = float(_full[0].split("avg10=")[1].split()[0]) if _full else 0.0
                # Pression MEMOIRE 'full': l'agonie fatale mesuree (94% pendant
                # 9 min, mort 12:43) avait psiIo BAS (swap NVMe rapide) et RAM
                # libre >800M (tout partait en swap): seuls les stalls memoire
                # la voyaient. C'est LE signal du sur-engagement (ex: Ollama
                # 17G + FLUX2 25G sur 30G).
                with open("/proc/pressure/memory", "r", encoding="utf-8") as fh:
                    _fullm = [ln for ln in fh if ln.startswith("full")]
                mem_avg = float(_fullm[0].split("avg10=")[1].split()[0]) if _fullm else 0.0
                with open("/proc/meminfo", "r", encoding="utf-8") as fh:
                    _ma = [ln for ln in fh if ln.startswith("MemAvailable")]
                avail_mb = int(_ma[0].split()[1]) // 1024 if _ma else 99999
            except Exception:  # noqa: BLE001
                continue
            # VRAM: seuil 15900 (et non 15200). nvidia-smi lit le TOTAL GPU
            # (torch + contexte CUDA ~0.5G + bureau/UI ~1G) alors que
            # AURORA_VRAM_FRACTION=0.92 ne borne QUE torch (~15.0G): un bake 8192
            # SAIN atteignait donc 15.2-16.2G et la sentinelle tuait le pipeline
            # AVANT que le ladder to_glb ne retombe a 4096 (faux positif structurel).
            vram_mb = 0
            try:
                _sm = subprocess.run(
                    ["nvidia-smi", "--query-gpu=memory.used",
                     "--format=csv,noheader,nounits"],
                    capture_output=True, text=True, timeout=8)
                vram_mb = int((_sm.stdout or "0").strip().splitlines()[0])
            except Exception:  # noqa: BLE001
                pass
            # NVMe: le Crucial T705 (Gen5) surchauffe sous ecritures soutenues ->
            # blocage controleur -> root en I/O error -> machine figee (ecran
            # 'Failed to spawn executor: Input/output error' constate). On abandonne
            # AVANT le seuil de blocage (~80°C+): 76°C soutenus = stop propre.
            nvme_c = 0
            try:
                import glob as _glob
                for _h in _glob.glob("/sys/class/hwmon/hwmon*"):
                    try:
                        with open(_h + "/name", "r", encoding="utf-8") as fh:
                            if fh.read().strip() != "nvme":
                                continue
                        with open(_h + "/temp1_input", "r", encoding="utf-8") as fh:
                            nvme_c = max(nvme_c, int(fh.read().strip()) // 1000)
                    except Exception:  # noqa: BLE001
                        continue
            except Exception:  # noqa: BLE001
                pass
            # 31/07: 44-50% d'io pendant le spill GPU->RAM est NORMAL sur
            # cette machine (64 Go de swap); le gel historique etait a >85%.
            bad_io = bad_io + 1 if io_avg > 70.0 else 0
            bad_mem = bad_mem + 1 if mem_avg > 65.0 else 0
            # RAM libre basse SEULE != danger, depuis que le swap est un fichier
            # NVMe de 32 Go (plus de cle USB lente). Mesure 2026-07-22 19:32: le
            # chargement de TRELLIS fait descendre la RAM dispo a 639 Mo avec
            # io=1% et memPsi=0% — le noyau pagine tranquillement sur du rapide,
            # aucun gel. On exige donc RAM basse ET un debut de detresse (pression
            # memoire reelle), tout en gardant un PLANCHER ABSOLU a 250 Mo qui
            # coupe quoi qu'il arrive (lecon du 18:51: ne jamais tout relacher).
            # 31/07: 787 Mo dispo + psi 15% = pic legitime de TRELLIS, pas
            # un gel (run tue a tort a 100%% du sampling). On exige une vraie
            # asphyxie: quasi plus rien de disponible, ou pression memoire
            # soutenue ET forte.
            bad_ram = bad_ram + 1 if (avail_mb < 250
                                      or (avail_mb < 600 and mem_avg > 40.0)) else 0
            # VRAM: nvidia-smi lit le TOTAL GPU (TRELLIS cape a 0.92 + contexte CUDA
            # + bureau/UI). Un bake 8192 SAIN atteint ~15.6-16.2G brievement -> le
            # cap torch force deja l'OOM->ladder 4096, la sentinelle ne doit PAS le
            # doubler. Seuil releve a 15900 (juste sous le 16303 physique) et 3
            # echantillons (30s) pour ne capter QUE la famine reelle soutenue.
            bad_vram = bad_vram + 1 if vram_mb > 15900 else 0
            # NVMe: le T705 Gen5 tourne HOT (72-80C normal en ecriture, throttle
            # interne ~82-84C), d'autant que APST=0 + pcie_aspm=off le maintiennent
            # pleine puissance. 76C etait un faux positif; le vrai risque est 82C+.
            # 30/07: le seuil 82 degC TUAIT les generations lancees depuis
            # l'UI (mesure: "SENTINELLE — nvme=83deg" -> "TRELLIS n'a pas
            # produit de mesh", message trompeur). Or 83 degC n'a rien de
            # critique: un NVMe throttle tout seul vers 80-85 et sa limite
            # d'arret est a 90-95. On ne tire donc qu'a l'approche du VRAI
            # danger, et seulement si la chaleur PERSISTE.
            _nvme_seuil = float(os.environ.get("AURORA_SENTINEL_NVME", "89"))
            bad_nvme = bad_nvme + 1 if nvme_c >= _nvme_seuil else 0
            # SWAP: le gel du 24/07 (Xid 109 CTX SWITCH TIMEOUT pendant l'etape
            # materiaux) est survenu avec TOUS les criteres ci-dessus au vert
            # (io 0.04%, psi mem bas, RAM dispo 3.8G, NVMe froid) mais 22 Go en
            # swap et commit 135%: le GPU fait des fautes de pages servies
            # depuis le swap et rate son context-switch -> driver deadlock.
            # On coupe proprement AVANT ce point de non-retour.
            swap_gb = 0.0
            try:
                with open("/proc/meminfo", "r", encoding="utf-8") as fh:
                    _mi = {l.split(":")[0]: l.split()[1] for l in fh if ":" in l}
                swap_gb = (float(_mi.get("SwapTotal", 0))
                           - float(_mi.get("SwapFree", 0))) / 1048576.0
            except Exception:  # noqa: BLE001
                pass
            # 31/07: 15 Go de swap occupe n'a rien d'anormal avec 64 Go —
            # seuil recale sur la nouvelle taille.
            _swap_seuil = float(os.environ.get("AURORA_SENTINEL_SWAP_GB", "40"))
            # LE VRAI SIGNAL EST LA RELECTURE DEPUIS LE SWAP (pswpin), pas le
            # niveau ni la croissance. 2e sortie reelle (Pikachu, 24/07 13h):
            # swap 6->22,7 Go pendant le CHARGEMENT TRELLIS = eviction SAINE
            # (le systeme sort du swap l'encodeur Mistral froid de 17 Go pour
            # faire de la place — ca ecrit VERS le swap). Le mode fatal (nuit
            # du 24/07) etait l'inverse: le GPU sert ses pages DEPUIS le swap
            # en continu (Xid 109 apres des minutes de pswpin massif). On ne
            # tire donc que sur une relecture SOUTENUE: pswpin > ~5000 pages/s
            # (~20 Mo/s) sur 5 echantillons (~50 s), avec un swap deja gros.
            pswpin_rate = 0.0
            try:
                with open("/proc/vmstat", "r", encoding="utf-8") as fh:
                    _vm = dict(l.split() for l in fh if l.startswith("pswp"))
                _pin = float(_vm.get("pswpin", 0))
                _now_t = time.time()
                if prev_pswpin >= 0:
                    _dt = max(_now_t - prev_pswpin_t, 1e-3)
                    pswpin_rate = (_pin - prev_pswpin) / _dt
                prev_pswpin, prev_pswpin_t = _pin, _now_t
            except Exception:  # noqa: BLE001
                pass
            _pin_seuil = float(os.environ.get("AURORA_SENTINEL_PSWPIN", "5000"))
            # 26/07: la relecture seule a tue un run SAIN (60k p/s = un gros
            # modele qui se RECHARGE depuis 64 Go de swap, psi memoire 7%).
            # Le thrash mortel combine relecture massive ET pression memoire.
            bad_swap = bad_swap + 1 if (swap_gb > _swap_seuil
                                        and pswpin_rate > _pin_seuil
                                        and mem_avg > 25.0) else 0
            if (bad_io >= 3 or bad_mem >= 2 or bad_ram >= 3 or bad_vram >= 3
                    or bad_nvme >= 4 or bad_swap >= 5):
                print("PROGRESS:error:SENTINELLE ANTI-GEL — io=%.0f%% memPsi=%.0f%% "
                      "ram=%dMo vram=%dMo nvme=%d°C swap=%.1fGo relecture=%.0fp/s: "
                      "abandon propre AVANT le gel machine"
                      % (io_avg, mem_avg, avail_mb, vram_mb, nvme_c, swap_gb,
                         pswpin_rate),
                      flush=True)
                sys.stdout.flush()
                # trace lisible par le pipeline ET par l'UI: le motif reel
                try:
                    _mot = ("io_sature" if bad_io >= 3
                            else "pression_memoire" if bad_mem >= 2
                            else "ram_epuisee" if bad_ram >= 3
                            else "vram_saturee" if bad_vram >= 3
                            else "disque_brulant" if bad_nvme >= 4
                            else "churn_swap")
                    Path(os.environ.get("AURORA_SENTINEL_TRACE",
                                        "/tmp/aurora_sentinelle.txt")).write_text(
                        "SENTINELLE motif=%s nvme=%dC io=%.0f%% ram=%dMo\n"
                        % (_mot, nvme_c, io_avg, avail_mb), encoding="utf-8")
                except Exception:  # noqa: BLE001
                    pass
                # EMPORTER LES ENFANTS. Tuer seulement le pipeline laissait le
                # sous-processus TRELLIS ORPHELIN avec ses 21,7 Go (constate le
                # 24/07: 38 min de survie apres l'abandon, machine toujours
                # saturee, relance impossible). On termine d'abord toute la
                # descendance, puis soi-meme.
                try:
                    os.system("pkill -TERM -P %d" % os.getpid())
                    time.sleep(4)
                    os.system("pkill -KILL -P %d" % os.getpid())
                except Exception:  # noqa: BLE001
                    pass
                os.kill(os.getpid(), signal.SIGTERM)
                time.sleep(5)
                os._exit(75)  # noqa: WPS437

    threading.Thread(target=_watch, daemon=True, name="freeze-sentinel").start()


def _interactive_confirm(image_paths: list, title: str, output_dir, run_id: str,
                         tag: str, audit: list, mode: str = "lot") -> dict:
    if os.environ.get("AURORA_REF_CONFIRM") != "1" or not sys.stdin.isatty():
        return {"accepted": True, "reason": "", "timeout": False, "verdict": "oui", "photo": None, "jetees": []}
    req = Path(output_dir) / f"{run_id}_confirm_{tag}_request.json"
    ans = Path(output_dir) / f"{run_id}_confirm_{tag}_answer.json"
    alive = Path(output_dir) / f"{run_id}_confirm_{tag}_alive.json"
    mode = mode or "lot"
    # nonce: le chemin est REUTILISE a chaque nouvelle tentative du meme tag
    # (3 essais photo, 3 essais lot). Sans lui l'UI dedoublonnait sur le chemin
    # et ignorait en silence toutes les demandes apres la premiere.
    nonce = str(time.time_ns())
    try:
        ans.unlink(missing_ok=True)
        alive.unlink(missing_ok=True)
        req.write_text(json.dumps({
            "title": title,
            "images": [str(p) for p in image_paths],
            "answer_path": str(ans),
            "alive_path": str(alive),
            "nonce": nonce,
            "tag": tag,
            "mode": mode,
        }, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        audit.append({"stage": f"confirm_{tag}", "ok": False, "error": repr(exc)})
        return {"accepted": True, "reason": "", "timeout": False}
    print(f"PROGRESS:confirm_req:{req}", flush=True)
    _t0 = time.time()
    # Deux horloges. _limit = delai SANS personne devant l'ecran (run non
    # surveille, CLI, bridge): on accepte tacitement pour ne jamais bloquer.
    # _max = garde-fou absolu. Tant que l'UI ecrit son battement de coeur
    # (fenetre ouverte devant l'utilisateur), on N'EXPIRE PAS: c'est lui qui
    # decide, pas le chronometre.
    _limit = float(os.environ.get("AURORA_REF_CONFIRM_TIMEOUT", "600"))
    _max = float(os.environ.get("AURORA_REF_CONFIRM_MAX", "7200"))
    _beat_ttl = 45.0
    _next_ping = 120.0
    while True:
        if ans.is_file():
            try:
                _d = json.loads(ans.read_text(encoding="utf-8"))
                _out = {"accepted": bool(_d.get("accepted")),
                        "photo": str(_d.get("photo") or "").strip() or None,
                        "jetees": _d.get("jetees") or [],
                        "reason": str(_d.get("reason") or "").strip(),
                        "verdict": str(_d.get("verdict") or
                                       ("oui" if _d.get("accepted") else "non")),
                        "choix": _d.get("choix"),
                        "timeout": False}
                audit.append({"stage": f"confirm_{tag}", "accepted": _out["accepted"],
                              "reason": _out["reason"][:160]})
                for _f in (req, ans, alive):
                    try:
                        _f.unlink(missing_ok=True)
                    except Exception:  # noqa: BLE001
                        pass
                return _out
            except Exception:  # noqa: BLE001
                # reponse illisible (ecriture en cours ou corrompue): on retente,
                # mais SANS court-circuiter le garde-fou de duree ci-dessous.
                time.sleep(1.0)
        _el = time.time() - _t0
        try:
            _watched = (time.time() - alive.stat().st_mtime) < _beat_ttl
        except OSError:
            _watched = False
        if _el >= _max or (_el >= _limit and not _watched):
            break
        if _el >= _next_ping:
            print("PROGRESS:reference:validation attendue depuis %d s%s"
                  % (int(_el), " (fenetre ouverte)" if _watched else
                     " — sans reponse, acceptation tacite a %d s" % int(_limit)),
                  flush=True)
            _next_ping += 120.0
        time.sleep(2.0)
    audit.append({"stage": f"confirm_{tag}", "accepted": True, "timeout": True,
                  "waited_s": int(time.time() - _t0)})
    for _f in (req, alive):
        try:
            _f.unlink(missing_ok=True)
        except Exception:  # noqa: BLE001
            pass
    return {"accepted": True, "reason": "", "verdict": "oui", "timeout": True}


def _free_gpu_before_shape(audit: list | None = None) -> None:
    """Libere la VRAM des AUTRES process GPU avant le shape+paint TRELLIS.2.

    Cause racine du "mesh gris depuis l'app": FLUX reste charge dans ComfyUI (~10-12 Go)
    apres la synthese des references, et un modele Ollama (qwen3-vl) reste warm. Le paint
    PBR (~14 Go) fait alors OOM a toutes les resolutions -> shape_only -> mesh gris.
    On evince Ollama (keep_alive=0) puis ComfyUI (/free) — meme logique que le chemin video.
    Best-effort: aucun echec ne bloque la generation.
    """
    freed = []
    try:
        import photo_rectifier as _pr_vram
        _rel_pr = _pr_vram.release_rectifier_vram()
        freed.extend(_rel_pr.get("freed") or [])
    except Exception:
        pass
    base = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
    # 1) Ollama: decharge tous les modeles residents
    try:
        with urllib.request.urlopen(f"{base}/api/ps", timeout=4) as _r:
            _ps = json.loads(_r.read().decode())
        for _m in (_ps.get("models") or []):
            _name = _m.get("name")
            if not _name:
                continue
            try:
                _req = urllib.request.Request(
                    f"{base}/api/generate",
                    data=json.dumps({"model": _name, "prompt": "",
                                     "keep_alive": 0, "stream": False}).encode(),
                    headers={"Content-Type": "application/json"})
                urllib.request.urlopen(_req, timeout=15).read()
                freed.append(_name)
            except Exception:
                pass
    except Exception:
        pass
    # 2) ComfyUI: decharge FLUX/Kontext de la VRAM
    try:
        _req2 = urllib.request.Request(
            "http://127.0.0.1:8188/free",
            data=json.dumps({"unload_models": True, "free_memory": True}).encode(),
            headers={"Content-Type": "application/json"})
        urllib.request.urlopen(_req2, timeout=6).read()
        freed.append("comfyui/flux")
    except Exception:
        pass
    # ATTENDRE que la VRAM soit REELLEMENT rendue avant de charger le modele suivant.
    # Sans ca, un modele lourd (TRELLIS/SDXL/Hunyuan) peut demarrer alors que le
    # precedent n'a pas fini de rendre sa VRAM -> deux charges en meme temps -> GEL.
    # Best-effort: on sonde nvidia-smi, plafonne l'attente, et on n'echoue jamais.
    # 90 s et non 20: la decharge d'un llama-server (13 Go) n'est pas instantanee.
    # A 20 s on repartait en paint VRAM pleine et FLUX expirait 1800 s plus tard
    # (run Natsu_dragneel, models/fusil vide, scene repliee en objet unique).
    _vram_wait = float(os.environ.get("AURORA_VRAM_WAIT_S", "90"))
    _vram_floor = int(os.environ.get("AURORA_VRAM_FREE_MB", "3600"))
    _t0 = time.time()
    _used = -1
    _prev_used = -1
    _stable_since = _t0
    while time.time() - _t0 < _vram_wait:
        try:
            _q = subprocess.run(["nvidia-smi", "--query-gpu=memory.used",
                                 "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, timeout=5)
            _used = int((_q.stdout or "0").strip().splitlines()[0])
            if _used <= _vram_floor:
                break
            if _prev_used >= 0 and abs(_used - _prev_used) <= 64:
                if _used <= _vram_floor + 600 and (time.time() - _stable_since) >= 8.0:
                    break
            else:
                _stable_since = time.time()
            _prev_used = _used
        except Exception:  # noqa: BLE001
            break
        time.sleep(2)
    # RAPPORT HONNETE: dire ce qu'on a mesure, pas ce qu'on a demande. Le journal
    # annoncait "VRAM liberee" meme quand rien n'avait ete rendu, ce qui a masque
    # la cause reelle des paints FLUX expires. "ok" vaut desormais la mesure.
    _enough = 0 <= _used <= _vram_floor
    _elapsed = int(time.time() - _t0)
    # Qui tient encore la carte : le banc du 28/11/2026 est parti en 1024_cascade avec 5,4 Go pris par on ne sait
    # quel processus. Nommé ici (pid, nom, Mo ; « ce_processus » quand c'est la génération elle-même), jamais coupé.
    _detenteurs = [] if _enough else _detenteurs_de_la_carte()
    if audit is not None:
        audit.append({"stage": "vram_evict_before_paint", "ok": _enough,
                      "freed": freed, "vram_used_mb": _used,
                      "vram_floor_mb": _vram_floor, "attente_s": _elapsed, "detenteurs": _detenteurs})
    if _enough:
        print(f"PROGRESS:vram:VRAM liberee avant paint "
              f"(evince: {', '.join(freed) or 'rien'}; {_used} Mo en {_elapsed}s)",
              flush=True)
    else:
        print(f"PROGRESS:vram:ATTENTION VRAM non liberee avant paint "
              f"({_used if _used >= 0 else 'inconnue'} Mo > {_vram_floor} Mo "
              f"apres {_elapsed}s) — le paint peut echouer"
              + (" ; tenue par " + ", ".join("%s (pid %s, %s Mo)" % (d["nom"], d["pid"], d["mo"])
                                             for d in _detenteurs) if _detenteurs else ""), flush=True)


def _detenteurs_de_la_carte() -> list[dict]:
    """Processus qui tiennent de la mémoire sur la carte (nvidia-smi), le plus gros d'abord. Lecture seule."""
    try:
        _q = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory",
                             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5)
    except Exception:  # noqa: BLE001
        return []
    lignes = []
    for ligne in (_q.stdout or "").splitlines():
        champs = [c.strip() for c in ligne.split(",")]
        if len(champs) != 3 or not champs[0].isdigit():
            continue
        pid, nom, mo = int(champs[0]), champs[1], champs[2]
        lignes.append({"pid": pid, "nom": "ce_processus" if pid == os.getpid() else Path(nom).name,
                       "chemin": nom, "mo": int(mo) if mo.isdigit() else None})
    return sorted(lignes, key=lambda d: -(d["mo"] or 0))


def _ollama_reachable(timeout_s: float = 3.0) -> bool:
    base = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
    try:
        with urllib.request.urlopen(f"{base}/api/tags", timeout=timeout_s):
            return True
    except Exception:
        return False


def _selectionner_source_mouvement(motion_prompt: str, run_id: str, output_dir: Path, *,
                                  motion_derive: bool) -> tuple[str | None, dict]:
    """Sélectionne une source humanoïde et conserve la preuve du choix pour le rig."""
    from mouvement_source import choisir_la_source, vision_par_defaut

    lecture = _LECTURES_DEMANDE.get(run_id) if motion_derive else {"mouvement": motion_prompt}
    dossier = output_dir / f"{run_id}_sources_mouvement"
    rapport = choisir_la_source(motion_prompt, dossier, lecture=lecture, vision=vision_par_defaut)
    source = (rapport.get("meilleur") or {}).get("bvh")
    chemin = str(dossier / "choix.json")
    if not isinstance(source, str) or not Path(source).is_file():
        return None, {"ok": False, "motif": rapport.get("motif") or "BVH sélectionné introuvable",
                      "rapport": chemin}
    return source, {"ok": True, "bvh": source, "rapport": chemin, "motif": rapport.get("motif"),
                    "phrase_verifiee": (rapport.get("choix") or {}).get("phrase_verifiee") is True}


def run_motion_bake(rescued_mesh: Path, motion_prompt: str, run_id: str,
                    output_dir: Path, subject_kind: str = "", prompt: str = "",
                    _motion_derive: bool = False) -> dict:
    """Optional last stage: parse motion_prompt, run rigify_autorig with the
    parsed JSON to get an animated GLB. Falls back to None if motion parser
    can't extract anything (returns null)."""
    import subprocess
    # `audit` propre a cette etape : la branche eau y ecrivait alors qu'`audit` n'existe
    # que dans main() -> NameError avale (try/except) qui FAISAIT ECHOUER TOUTE
    # l'animation d'eau en silence. Local ici = la branche eau s'execute vraiment.
    audit: list = []
    parser = REPO_ROOT / "application" / "python-services" / "motion_parser.py"
    rigify = REPO_ROOT / "application" / "python-services" / "rigify_autorig.py"
    if not parser.is_file() or not rigify.is_file():
        return {"ok": False, "error": "motion_parser.py or rigify_autorig.py missing"}

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    motion_json_path = output_dir / f"{run_id}_motion.json"
    rigged_path = output_dir / f"{run_id}_RIGGED.glb"

    proc = subprocess.run(
        [sys.executable, str(parser), "--prompt", motion_prompt],
        capture_output=True, timeout=15, check=False,
    )
    parsed = (proc.stdout or b"").decode("utf-8", errors="replace").strip()

    # EAU PRIORITAIRE sur le parseur de mouvement : des mots d'eau comme "ondule",
    # "coule", "ruisselle" matchent A TORT des presets de creature (ex: creature.slither)
    # et envoient l'eau vers le RIGGING (qui echoue). Des qu'un NOM d'eau explicite est
    # present, on force le chemin d'animation d'eau (sculpted_water_animator + flux).
    _mp_low0 = (motion_prompt or "").lower()
    _water_nouns = ("eau", " water", "cascade", "fontaine", "bassin", "riviere",
                    "rivière", "ruisseau", "ruisselle", "mer ", "lac", "ocean",
                    "océan", "vague", "aquatique", "flaque", "etang", "étang",
                    "torrent", "flot", "jet d'eau")
    if any(n in _mp_low0 for n in _water_nouns):
        if parsed and parsed != "null":
            print("PROGRESS:animation:sujet d'eau detecte — routage vers l'animateur d'eau "
                  "(le parseur de mouvement avait matche un preset a tort)", flush=True)
        parsed = "null"

    # PLAN DE SCENE (27/07): le classifieur ne rendait QU'UNE categorie pour
    # toute la demande -> un sujet multi-domaine (moulin: eau + engrenages +
    # farine + lanterne + banniere) perdait tout sauf un domaine, en silence.
    # Le routeur decompose en ACTEURS typés par la physique (8 axes enumeres,
    # aucune liste de sujets) et dit, pour chacun, quel solveur et quelle
    # representation glTF employer. Journalise: l'utilisateur voit ce qui a
    # ete compris et ce qui sera produit.
    plan_scene = {}
    try:
        sys.path.insert(0, str(REPO_ROOT / "application" / "python-services"))
        import domain_router as _dr
        # le routeur juge sur la demande ENTIERE (celle de l'utilisateur),
        # jamais sur le fragment que l'orchestrateur de scene lui transmet.
        _texte_plan = " ".join(x for x in (
            os.environ.get("AURORA_MOTION_ORIGINAL", ""),
            os.environ.get("AURORA_PROMPT_ORIGINAL", ""),
            motion_prompt or "") if x)
        plan_scene = _dr.plan(_texte_plan or motion_prompt, kind=subject_kind)
        audit.append({"stage": "plan_scene", **{k: v for k, v in
                                                plan_scene.items()
                                                if k != "prompt"}})
        if plan_scene.get("acteurs"):
            print("PROGRESS:animation:plan de scene — %d acteur(s), domaines: %s"
                  % (len(plan_scene["acteurs"]),
                     ", ".join(plan_scene.get("domaines") or [])), flush=True)
            for _a in plan_scene["acteurs"]:
                _sup = ", ".join(x["solveur"] for x in
                                 _a.get("solveurs_supplementaires", []))
                print("PROGRESS:animation:  %s : %s/%s -> %s%s"
                      % (_a.get("id"), _a.get("matiere"), _a.get("origine"),
                         _a.get("solveur"),
                         (" + " + _sup) if _sup else ""), flush=True)
            if plan_scene.get("multi_domaine"):
                print("PROGRESS:animation:demande MULTI-DOMAINE — chaque acteur "
                      "part sur son solveur (plus de domaine perdu)", flush=True)
    except Exception as _pse:  # noqa: BLE001
        audit.append({"stage": "plan_scene", "ok": False, "error": repr(_pse)})

    # DOMAINE REEL POUR LE CHOIX DU SQUELETTE. extract_kind() (subject_kind)
    # est du regex PUR sur le prompt: "Happy" (un nom propre, sans mot-cle
    # "chat"/"creature") ne matche rien -> defaut HUMAIN pour un chat aile.
    # plan_scene, lui, a deja tranche correctement ("domaines: creature",
    # confirme au log) — pour un acteur unique, on s'en sert en repli quand
    # subject_kind n'a rien dit de precis.
    _domain_kind = ""
    try:
        _acteurs_ps = plan_scene.get("acteurs") or []
        if len(_acteurs_ps) == 1:
            _domain_kind = str(_acteurs_ps[0].get("famille_metriques") or "").lower()
    except Exception:  # noqa: BLE001
        pass

    # FRISE MULTI-PISTE. "un guerrier qui attaque avec une flamme" contient
    # DEUX demandes: un corps qui bouge et un phenomene physique. Une seule
    # categorie etait retenue pour toute la phrase et la flamme etait perdue.
    # On decoupe d'abord, on saura ensuite quoi produire et sur quel support.
    timeline = {}
    try:
        sys.path.insert(0, str(REPO_ROOT / "application" / "python-services"))
        from motion_timeline_planner import plan as _plan_timeline
        timeline = _plan_timeline(motion_prompt)
        if timeline.get("tracks"):
            audit.append({"stage": "timeline", **{k: v for k, v in timeline.items()
                                                  if k != "tracks"},
                          "pistes": timeline["tracks"]})
            print("PROGRESS:animation:frise du mouvement — %s"
                  % timeline.get("resume", ""), flush=True)
            for _t in timeline["tracks"]:
                if _t["piste"] != "sujet":
                    print("PROGRESS:animation:  piste %s (%s) de %.1fs a %.1fs : %s"
                          % (_t["piste"], _t["categorie"], _t["t0"], _t["t1"],
                             _t["texte"][:60]), flush=True)
        if timeline.get("composite"):
            print("PROGRESS:animation:demande COMPOSITE — le corps part sur le "
                  "squelette, l'effet sur son propre support", flush=True)
    except Exception as _tle:  # noqa: BLE001
        audit.append({"stage": "timeline", "ok": False, "error": repr(_tle)})

    # MOUVEMENTS NOMMES (trends, danses, memes). "fais le 67" n'est pas un
    # verbe de geste: c'est un NOM. Le resolveur (LLM + Wikipedia, aucune
    # liste en dur) le traduit en description biomecanique precise; cette
    # description remplace le prompt pour la generation. Un nom non resolu
    # echoue EXPLICITEMENT — jamais un geste invente a la place.
    _trend_desc = ""
    import re as _re_t
    _named_rx = _re_t.compile(
        r"\b(?:fais|refais|danse|execute|ex[ée]cute)\s+(?:le|la|l'|un|une)\s*[\w\d]"
        r"|\b(?:trend|tendance|meme|m[eè]me|d[ée]fi|challenge)\b", _re_t.I)
    if os.environ.get("AURORA_TREND", "1") == "1" and (
            (not parsed or parsed == "null")
            or _named_rx.search(motion_prompt or "")):
        try:
            sys.path.insert(0, str(REPO_ROOT / "application" / "python-services"))
            import motion_trend_resolver as _mtr
            _tr = _mtr.resolve(motion_prompt)
            audit.append({"stage": "trend_resolver",
                          **{k: v for k, v in _tr.items()}})
            if _tr.get("named_move") and _tr.get("description_en"):
                _trend_desc = _tr["description_en"]
                _trend_nom = str(_tr.get("name") or "")
                # duree issue de la RECHERCHE (nb de phases x tempo), pas
                # d'une constante: sans elle, HY-Motion tronque a ~5 s et la
                # sequence complete n'y tient pas.
                _trend_duree = float(_tr.get("duration_s") or 0.0)
                _parsed_avant_trend = parsed   # le prereglage reste le REPLI
                parsed = "null"   # un mouvement nomme tente d'abord la
                                  # generation fidele (sa vraie biomecanique)
                print("PROGRESS:animation:mouvement nomme compris (%s, via %s) "
                      "— generation depuis sa biomecanique"
                      % (_tr.get("name"), _tr.get("source")), flush=True)
            elif _tr.get("named_move"):
                print("PROGRESS:animation:mouvement nomme '%s' NON resolu — "
                      "rien n'est invente a sa place"
                      % _tr.get("name"), flush=True)
        except Exception as _tre:  # noqa: BLE001
            audit.append({"stage": "trend_resolver", "ok": False,
                          "error": repr(_tre)})

    hymotion_bvh = ""
    _parsed_avant_trend = locals().get("_parsed_avant_trend", None)
    # SUJET HUMANOIDE = GENERATION D'ABORD, prereglage en REPLI. Deux raisons
    # verifiees: (1) le rig MIA ignore les prereglages non-locomotion (ils
    # ciblent des os Rigify inexistants -> "exported no glTF animations");
    # (2) une description multi-phases ("s'accroupit, frappe, se releve")
    # ecrasee en punch+jump PERD des phases. Le prereglage reste le repli via
    # _parsed_avant_trend si la generation echoue.
    if (parsed and parsed != "null" and _parsed_avant_trend is None
            and str(subject_kind or "").lower() in
            ("character", "human", "humanoid")):
        _parsed_avant_trend = parsed
        parsed = "null"
        print("PROGRESS:animation:description libre — generation fidele "
              "tentee d'abord (prereglage %s garde en repli)"
              % "matche", flush=True)
    if not parsed or parsed == "null":
        # HY-MOTION AVANT LE REPLI PHYSIQUE. Les 28 prefixages couvrent les
        # gestes NOMMES; tout ce qui est decrit librement ("esquive puis
        # contre-attaque en tournant sur lui-meme") n'y correspond a rien et ne
        # produisait aucun mouvement. HY-Motion genere depuis la description.
        # On ne l'appelle que pour un sujet ANIME: une fontaine ou un ventilateur
        # doivent continuer vers le classifieur physique.
        _hm_low = ((str(locals().get("prompt") or "")) + " " + (motion_prompt or "")).lower()
        # Frontieres de mots obligatoires: en sous-chaines, "fauteuil"
        # contient "il " et "meuble" matchait "elle" — un meuble partait en
        # generation de mouvement humain.
        import re as _re_v
        _est_vivant = (str(subject_kind or "").lower() in
                       ("character", "human", "humanoid", "creature", "animal")
                       or _domain_kind in ("character", "human", "humanoid", "creature", "animal")
                       or bool(_re_v.search(
                           r"\b(homme|femme|personnage|guerrier|guerriere|guerri\u00e8re|humain|"
                           r"soldat|danseur|danseuse|enfant|athlete|athl\u00e8te|"
                           r"chevalier|samourai|samoura\u00ef|combattant|combattante|"
                           r"maitre|ma\u00eetre|boxeur|ninja|hero|h\u00e9ros|h\u00e9ro\u00efne|"
                           r"il|elle|quelqu'un|person|man|woman|warrior|"
                           r"character|he|she|someone)\b", _hm_low)))
        # UN NOM SEUL N'EST PAS UN MOUVEMENT. "Pikachu" declenchait une
        # generation de geste arbitraire (le modele invente ce qu'on ne lui a
        # pas demande). On exige soit un verbe de geste reconnu par la frise
        # (piste corps), soit un prereglage reconnu par motion_parser, soit
        # un verbe d'action corporelle naturel. Sans cela: repli classifieur
        # -> respiration/idle, jamais un geste invente.
        _a_un_geste = (bool((motion_prompt or "").strip() and not _motion_derive)
                       or any(t.get("piste") == "corps"
                              for t in (timeline.get("tracks") or []))
                       or bool(_parsed_avant_trend and _parsed_avant_trend != "null")
                       or bool(_re_v.search(
                           r"\b(qui|en\s+train|fait|faisant|fais|execute|ex\u00e9cute|"
                           r"effectue|realise|r\u00e9alise|encha[i\u00ee]ne|"
                           r"marche|marcher|court|courir|saute|sauter|bondit|bondir|"
                           r"esquive|esquiver|frappe|frapper|danse|danser|tourne|tourner|"
                           r"avance|avancer|recule|reculer|salue|saluer|l\u00e8ve|lever|"
                           r"levant|baisse|baisser|accroupit|accroupir|incline|incliner|"
                           r"donne|donner|lance|lancer|attaque|attaquer|pare|parer|"
                           r"applaudit|applaudir|pirouette|roulade|salto|boxe|boxer|"
                           r"uppercut|crochet|revers|balayage|feinte|garde|jongle|jongler|"
                           r"titube|tituber|glisse|glisser|rampe|ramper| nage|nager|"
                           r"s['’]?\u00e9tire|\u00e9tire|\u00e9tirer|fl\u00e9chit|fl\u00e9chir|"
                           r"pivote|pivoter|sprinte|sprinter|trottine|trottiner|"
                           r"walk|walks|walking|run|runs|running|jump|jumps|jumping|"
                           r"dodge|dodges|kick|kicks|punch|punches|dance|dances|"
                           r"wave|waves|bow|bows|crouch|crouches|spin|spins|"
                           r"performing|doing|performs)\b", _hm_low)))
        if not _a_un_geste and _est_vivant:
            print("PROGRESS:animation:aucun geste decrit — pas de mouvement "
                  "invente (respiration/repos par defaut)", flush=True)
        # MOUVEMENT NOMME = D'ABORD LE BVH APPRIS D'UNE VRAIE EXECUTION
        # (video -> pose -> BVH, motion_video_learn; memorise a vie). La
        # generation texte->mouvement IMAGINE un geste plausible, elle ne
        # REPRODUIT pas une choregraphie: la macarena generee etait un
        # balancement quelconque, l'accroupi-frappe-bond a ete lu "ski".
        _nom_appris = str(locals().get("_trend_nom") or "")
        if (_nom_appris and not hymotion_bvh
                and os.environ.get("AURORA_VIDEO_LEARN", "1") == "1"):
            try:
                _vl_py = REPO_ROOT / "application" / ".venv" / "bin" / "python"
                _vl_script = (REPO_ROOT / "application" / "python-services"
                              / "motion_video_learn.py")
                print("PROGRESS:animation:apprentissage du geste depuis une "
                      "vraie execution (video)...", flush=True)
                _vl = subprocess.run(
                    [str(_vl_py), str(_vl_script), "--name", _nom_appris,
                     "--duration", str(locals().get("_trend_duree") or 8.0)],
                    capture_output=True, text=True, timeout=1500, check=False)
                _vlj = json.loads(next(
                    (l for l in reversed((_vl.stdout or "").splitlines())
                     if l.strip().startswith("{")), "{}"))
                audit.append({"stage": "video_learn", **_vlj})
                if (_vlj.get("ok") and _vlj.get("bvh")
                        and os.path.isfile(_vlj["bvh"])):
                    hymotion_bvh = _vlj["bvh"]
                    print("PROGRESS:animation:geste appris d'une vraie "
                          "execution (%s) — retarget direct"
                          % (_vlj.get("source") or "video"), flush=True)
                else:
                    print("PROGRESS:animation:apprentissage video indisponible "
                          "(%s) -> generation" % str(_vlj.get("error"))[:80],
                          flush=True)
            except Exception as _vle:  # noqa: BLE001
                audit.append({"stage": "video_learn", "ok": False,
                              "error": repr(_vle)})
        if (not hymotion_bvh and _a_un_geste and str(subject_kind).lower() in {"human", "humanoid", "character"}
                and os.environ.get("AURORA_SELECTION_SOURCE_MOUVEMENT") == "1"):
            print("PROGRESS:animation:comparaison mesurée des sources de mouvement...", flush=True)
            try:
                hymotion_bvh, selection = _selectionner_source_mouvement(
                    motion_prompt, run_id, output_dir, motion_derive=_motion_derive)
            except Exception as erreur:  # le repli historique reste disponible
                selection = {"ok": False, "motif": f"{type(erreur).__name__}: {erreur}"}
            audit.append({"stage": "selection_source_mouvement", **selection})
        if ((_est_vivant and _a_un_geste) or _trend_desc) \
                and not hymotion_bvh \
                and os.environ.get("AURORA_HYMOTION", "1") == "1":
            try:
                sys.path.insert(0, str(REPO_ROOT / "application" / "python-services"))
                import hymotion_generate as _hm
                _ok_hm, _why_hm = _hm.available()
                if _ok_hm:
                    print("PROGRESS:animation:aucun geste connu ne correspond — "
                          "generation libre du mouvement (HY-Motion)...", flush=True)
                    # cascade de duree: recherche du geste > frise grammaticale
                    # > defaut court. Jamais une constante qui tronque.
                    _hm_duree = (float(locals().get("_trend_duree") or 0.0)
                                 or float(timeline.get("duree_s") or 0.0) or 4.0)
                    _hmr = _hm.generate(_trend_desc or motion_prompt,
                                        str(Path(output_dir) / f"{run_id}_hymotion"),
                                        duration=_hm_duree)
                    audit.append({"stage": "hymotion", **{k: v for k, v in _hmr.items()
                                                          if k != "files"},
                                  "fichiers": len(_hmr.get("files") or [])})
                    if _hmr.get("ok"):
                        print("PROGRESS:animation:mouvement genere (%d fichier(s), %ss)"
                              % (len(_hmr.get("files") or []),
                                 _hmr.get("elapsed_s")), flush=True)
                        # Le .npz SMPL-X ne sert a rien tel quel: on le convertit
                        # en BVH, le seul format que la chaine de rig sait
                        # reprojeter sur le squelette du sujet.
                        _npz = next((f for f in (_hmr.get("files") or [])
                                     if str(f).endswith(".npz")), None)
                        if _npz:
                            try:
                                # SOUS-PROCESSUS avec l'interpreteur de l'app:
                                # la conversion importe torch/smplx, absents de
                                # l'interpreteur ComfyUI qui execute ce pipeline
                                # quand il est lance depuis l'UI. Un import
                                # direct marchait en CLI et cassait dans l'app —
                                # exactement la divergence deja payee une fois.
                                _venv_py = str(REPO_ROOT / "application" / ".venv" / "bin" / "python")
                                if not os.path.isfile(_venv_py):
                                    _venv_py = sys.executable
                                _bvh_out = str(Path(output_dir) / f"{run_id}_MOTION.bvh")
                                _cvp = subprocess.run(
                                    [_venv_py, str(REPO_ROOT / "application" /
                                                   "python-services" / "hymotion_to_bvh.py"),
                                     "--npz", _npz, "--output", _bvh_out],
                                    capture_output=True, text=True, timeout=900)
                                _cv_line = next((l for l in reversed(
                                    (_cvp.stdout or "").splitlines())
                                    if l.strip().startswith("{")), "{}")
                                _cv = json.loads(_cv_line)
                                audit.append({"stage": "hymotion_to_bvh", **_cv})
                                if _cv.get("ok") and _cv.get("format") == "bvh":
                                    hymotion_bvh = _cv["file"]
                                    print("PROGRESS:animation:mouvement converti "
                                          "(%d images) — retargetage sur le squelette"
                                          % _cv.get("frames", 0), flush=True)
                            except Exception as _cve:  # noqa: BLE001
                                audit.append({"stage": "hymotion_to_bvh",
                                              "ok": False, "error": repr(_cve)})
                    else:
                        print("PROGRESS:animation:generation libre indisponible (%s)"
                              % str(_hmr.get("error"))[:90], flush=True)
                else:
                    audit.append({"stage": "hymotion", "ok": False, "error": _why_hm})
            except Exception as _hme:  # noqa: BLE001
                audit.append({"stage": "hymotion", "ok": False, "error": repr(_hme)})
        # REPLI INTELLIGENT: la generation libre a echoue mais le parseur
        # AVAIT un geste valide ("danse" -> dance_default)? On le reprend au
        # lieu de degrader vers le classifieur — jeter un prereglage qui
        # marchait a livre un Pikachu PARFAITEMENT IMMOBILE (24/07).
        # (repli valable pour TOUT prereglage mis de cote — mouvement nomme OU
        # description libre passee en generation d'abord: exiger _trend_desc
        # laissait la voie libre finir en "motion_parser returned null".)
        if (not hymotion_bvh and _parsed_avant_trend
                and _parsed_avant_trend != "null"):
            parsed = _parsed_avant_trend
            print("PROGRESS:animation:generation libre indisponible -> repli "
                  "sur le geste connu du parseur", flush=True)
    # (re-test: le repli peut avoir RESTAURE un prereglage valide, et un BVH
    # genere en main DOIT partir directement au rig — la branche classifieur
    # detournait le flux vers ses bakers et rendait AVANT le retargetage: la
    # macarena etait generee, convertie... puis jamais appliquee.)
    if (not parsed or parsed == "null") and not hymotion_bvh:
        classifier = REPO_ROOT / "application" / "python-services" / "motion_intent_classifier.py"
        baker = REPO_ROOT / "application" / "python-services" / "motion_intent_baker.py"
        intent = {}
        if classifier.is_file() and baker.is_file():
            try:
                cp = subprocess.run([sys.executable, str(classifier), "--prompt", motion_prompt],
                                    capture_output=True, text=True, timeout=180, check=False)
                if cp.returncode == 0:
                    intent = json.loads(cp.stdout)
            except Exception:  # noqa: BLE001
                intent = {}
        category = (intent or {}).get("category", "rigid_static")
        # LE PLAN DE SCENE FAIT AUTORITE (27/07). Une scene (moulin: eau qui
        # entraine la roue qui entraine la meule, farine, lanterne, banniere)
        # a des acteurs INDEPENDANTS mais COUPLES. Le classifieur n'en rendait
        # qu'un seul et les autres disparaissaient. On garde ici l'acteur
        # PRINCIPAL (celui qui porte le sujet) pour la passe de base, et on
        # memorise les acteurs SECONDAIRES pour les passes suivantes.
        _acteurs_plan = list((plan_scene or {}).get("acteurs") or [])
        _acteurs_sec = []
        if _acteurs_plan:
            _ordre = {"mecanisme": 0, "rig_squelette": 0, "rbd": 1,
                      "tissu": 2, "emissif": 3, "houdini_flip": 4,
                      "houdini_grains": 5, "houdini_pyro": 6}
            _acteurs_plan.sort(key=lambda a: _ordre.get(a.get("solveur"), 9))
            _princ = _acteurs_plan[0]
            if _princ.get("categorie_baker"):
                category = _princ["categorie_baker"]
                print("PROGRESS:animation:acteur principal '%s' -> categorie %s"
                      % (_princ.get("id"), category), flush=True)
            _vus = {category}
            for _a in _acteurs_plan[1:]:
                _c = _a.get("categorie_baker")
                if _c and _c not in _vus:
                    _vus.add(_c)
                    _acteurs_sec.append(_a)
                for _sup in _a.get("solveurs_supplementaires", []):
                    _cs = {"emissif": "led_emission",
                           "materiau_anime": "thermal_melt"}.get(_sup.get("solveur"))
                    if _cs and _cs not in _vus:
                        _vus.add(_cs)
                        _acteurs_sec.append({**_a, "categorie_baker": _cs,
                                             "id": _a.get("id", "") + "_emission"})
            if _acteurs_sec:
                print("PROGRESS:animation:%d acteur(s) secondaire(s) a animer: %s"
                      % (len(_acteurs_sec),
                         ", ".join("%s(%s)" % (a.get("id"), a.get("categorie_baker"))
                                   for a in _acteurs_sec)), flush=True)
        # Sur une demande composite, la piste EFFET fait autorite: le
        # classifieur lit la phrase entiere et rendait "creature_organic" pour
        # "un guerrier avec une flamme" — la flamme disparaissait.
        _eff = next((t for t in (timeline.get("tracks") or [])
                     if t.get("piste") == "effet" and t.get("categorie")), None)
        if _eff and timeline.get("composite"):
            print("PROGRESS:animation:effet retenu pour la 2e piste: %s"
                  % _eff["categorie"], flush=True)
            category = _eff["categorie"]
        confidence = float((intent or {}).get("confidence") or 0.0)
        import shutil as _sh
        _mp_low = (motion_prompt or "").lower()
        _wants_water = any(k in _mp_low for k in ("eau", "coule", "cascade", "water",
                            "ruisselle", "ruissel", "bassin", "fontaine", "flot",
                            "riviere", "rivière", "torrent", "onde"))
        _wants_gas = (any(k in _mp_low for k in ("vapeur", "fumee", "brume", "steam", "smoke", "fog"))
                      or category == "gas_volume")
        water_info = None
        gas_input = Path(rescued_mesh)
        if category == "fluid_flow" or (_wants_water and category in ("gas_volume", "rigid_static", "", None)):
            try:
                sys.path.insert(0, str(REPO_ROOT / "application" / "python-services"))
                from sculpted_water_animator import animate_sculpted_water
                from motion_spec import build_motion_spec
                _eau_path = output_dir / f"{run_id}_EAU.glb"
                _spec = build_motion_spec(prompt if "prompt" in dir() else "", motion_prompt)
                print(f"PROGRESS:animation:spec du mouvement ({_spec['element_mobile']}): "
                      f"{_spec['type_mouvement']} {_spec['direction']}, vitesse {_spec['vitesse']}, "
                      f"amplitude {_spec['amplitude']}, couleur {_spec['couleur_cible']}", flush=True)
                print(f"PROGRESS:animation:critere de verification: {_spec['description_attendue'][:160]}", flush=True)
                audit.append({"stage": "motion_spec", **_spec})
                _rubrique = _spec["description_attendue"]
                if float(_spec.get("amplitude", 1.0)) <= 0.01:
                    print("PROGRESS:animation:matiere figee demandee — aucune animation de fluide", flush=True)
                    water_info = "fige (spec)"
                else:
                  _amp = float(_spec["amplitude"])
                  for _essai in range(2):
                    sw = animate_sculpted_water(rescued_mesh, _eau_path, amp_scale=_amp,
                                                couleur_cible=str(_spec["couleur_cible"]),
                                                vitesse=float(_spec["vitesse"]))
                    if not sw.get("ok"):
                        break
                    water_info = sw.get("info")
                    gas_input = _eau_path
                    if os.environ.get("AURORA_ANIM_JUDGE", "1") != "1":
                        break
                    try:
                        from anim_frames_probe import probe_frames
                        from vlm_judge import ask_vlm
                        _sonde_dir = output_dir / f"{run_id}_sonde_eau"
                        _pr = probe_frames(_eau_path, _sonde_dir)
                        if not _pr.get("ok"):
                            break
                        print(f"PROGRESS:animation:juge IA — comparaison de {len(_pr['frames'])} frames a la description de reference (essai {_essai + 1})", flush=True)
                        _verdict = ask_vlm(_pr["frames"][:3],
                                           "Voici 3 images successives d'une animation de fontaine. "
                                           "Description de reference attendue: " + _rubrique +
                                           " Ces images sont-elles CONFORMES (mouvement d'eau credible, "
                                           "pierre immobile, pas d'artefact) ?",
                                           schema_hint='{"conforme": true|false, "defauts": ["..."], '
                                                       '"eau_trop_discrete": true|false}',
                                           timeout=180)
                        _def = ", ".join((_verdict.get("defauts") or [])[:3])
                        print(f"PROGRESS:animation:verdict juge: {'CONFORME' if _verdict.get('conforme') else 'NON conforme'} {(_def and '(' + _def[:120] + ')') or ''}", flush=True)
                        audit.append({"stage": "eau_juge", "essai": _essai + 1,
                                      "conforme": bool(_verdict.get("conforme")),
                                      "defauts": _verdict.get("defauts")})
                        if _verdict.get("conforme"):
                            break
                        if _verdict.get("eau_trop_discrete") and _essai == 0:
                            _amp = _amp * 1.7
                            print("PROGRESS:animation:mouvement trop discret — nouvelle passe amplifiee", flush=True)
                            continue
                        break
                    except Exception as _je:  # noqa: BLE001
                        audit.append({"stage": "eau_juge", "ok": False, "error": repr(_je)})
                        break
            except Exception:  # noqa: BLE001
                pass
        _spec_out = _spec if "_spec" in dir() else None

        def _sim_fluide(final_path: Path) -> dict:
            """Simulation FLIP reelle (fluid_sim_baker) sur le GLB final anime.
            Activee par AURORA_FLUID_SIM=1 (pose par --max-precision) quand la
            spec decrit un vrai ecoulement liquide. Echec = non bloquant."""
            if os.environ.get("AURORA_FLUID_SIM") != "1":
                return {}
            # DEUX PORTES, une seule simulation. La spec d'animation ouvrait la
            # porte, mais le classifieur d'intention a sa propre categorie
            # "fluid_flow" qui ne la declenchait JAMAIS: une fontaine reconnue
            # comme telle repartait quand meme sur la surface d'eau procedurale
            # au lieu de la vraie cuisson FLIP. Les deux mènent maintenant ici.
            _par_intention = (isinstance(intent, dict)
                              and intent.get("category") == "fluid_flow")
            if not _par_intention:
                if _spec_out is None:
                    return {}
                if str(_spec_out.get("type_mouvement")) not in (
                        "ecoulement", "chute", "tourbillon", "montee"):
                    return {}
                if float(_spec_out.get("amplitude", 1.0) or 0.0) <= 0.01:
                    return {}
            try:
                from fluid_sim_baker import bake_fluid_sim
                sim_path = output_dir / f"{run_id}_SIM.glb"
                print("PROGRESS:animation:simulation fluide reelle (FLIP Mantaflow) — cuisson physique du jet", flush=True)
                r = bake_fluid_sim(final_path, sim_path,
                                   viscosite=("epais" if str(_spec_out.get("viscosite")) == "epais" else "fluide"))
                try:
                    audit.append({"stage": "fluid_sim", "ok": bool(r.get("ok")),
                                  "info": r.get("info"), "error": r.get("error")})
                except Exception:  # noqa: BLE001
                    pass
                if r.get("ok") and sim_path.is_file():
                    print("PROGRESS:animation:simulation fluide OK — " + str(r.get("info"))[-160:], flush=True)
                    return {"sim_mesh": str(sim_path), "fluid_sim_info": r.get("info")}
                print("PROGRESS:animation:simulation fluide echouee (mouvement sculpte conserve)", flush=True)
            except Exception as _se:  # noqa: BLE001
                try:
                    audit.append({"stage": "fluid_sim", "ok": False, "error": repr(_se)})
                except Exception:  # noqa: BLE001
                    pass
            return {}

        def _animer_acteurs_secondaires(glb_courant: Path) -> dict:
            """Fait bouger CHAQUE acteur restant du plan de scene.

            Une scene (moulin) a des acteurs couples: l'eau entraine la roue
            qui entraine la meule; la lanterne emet; la banniere ondule. Le
            pipeline n'en animait qu'UN. On enchaine ici les bakers, chacun
            sur le resultat du precedent: les animations s'ADDITIONNENT dans
            le meme fichier.
            """
            if not _acteurs_sec or os.environ.get("AURORA_MULTI_ACTEURS", "1") != "1":
                return {}
            faits, rates = [], []
            courant = Path(glb_courant)
            for _i, _a in enumerate(_acteurs_sec):
                _cat = _a.get("categorie_baker")
                _sortie = output_dir / ("%s_acteur%d_%s.glb" % (run_id, _i, _cat))
                print("PROGRESS:animation:acteur %s -> %s (%d/%d)"
                      % (_a.get("id"), _cat, _i + 1, len(_acteurs_sec)), flush=True)
                # VRAI SOLVEUR HOUDINI pour les domaines qu'il fait le mieux
                _hou_dom = {"houdini_flip": "flip", "houdini_grains": "grains",
                            "houdini_pyro": "pyro",
                            "tissu": "vellum"}.get(_a.get("solveur"))
                if _hou_dom and os.environ.get("AURORA_HOUDINI", "1") == "1":
                    try:
                        import houdini_sim as _hs
                        _ok_h, _why_h = _hs.available()
                        if _ok_h:
                            print("PROGRESS:animation:  simulation Houdini (%s)..."
                                  % _hou_dom, flush=True)
                            _hr = _hs.simulate(
                                _hou_dom,
                                str(output_dir / ("%s_sim_%s" % (run_id, _a.get("id")))),
                                duration_s=4.0, fps=24,
                                source_mesh=str(courant), timeout_s=3600)
                            audit.append({"stage": "houdini_%s" % _hou_dom,
                                          "acteur": _a.get("id"), **{
                                              k: v for k, v in _hr.items()
                                              if k != "verification"}})
                            if _hr.get("ok"):
                                # la sequence devient une ANIMATION glTF
                                _glb_sim = None
                                try:
                                    import sim_vers_glb as _svg
                                    _cv = _svg.convertir(
                                        _hr["dossier"],
                                        str(output_dir / ("%s_%s_anim.glb"
                                                          % (run_id, _a.get("id")))),
                                        fps=24, max_particules=4000)
                                    audit.append({"stage": "sim_vers_glb",
                                                  "acteur": _a.get("id"), **_cv})
                                    if _cv.get("ok"):
                                        _glb_sim = _cv["sortie"]
                                        print("PROGRESS:animation:  %s -> animation "
                                              "glTF (%s, %s images)"
                                              % (_a.get("id"), _cv.get("mode"),
                                                 _cv.get("frames")), flush=True)
                                except Exception as _ce:  # noqa: BLE001
                                    audit.append({"stage": "sim_vers_glb",
                                                  "ok": False, "error": repr(_ce)})
                                faits.append({"acteur": _a.get("id"),
                                              "solveur": "houdini_" + _hou_dom,
                                              "frames": _hr.get("frames"),
                                              "glb_anime": _glb_sim,
                                              "dossier": _hr.get("dossier")})
                                print("PROGRESS:animation:  %s simule (%s images Houdini)"
                                      % (_a.get("id"), _hr.get("frames")), flush=True)
                                continue
                            print("PROGRESS:animation:  Houdini %s indisponible (%s) "
                                  "-> baker Blender" % (_hou_dom,
                                                        str(_hr.get("erreur"))[:70]),
                                  flush=True)
                        else:
                            print("PROGRESS:animation:  Houdini absent (%s)" % _why_h,
                                  flush=True)
                    except Exception as _he:  # noqa: BLE001
                        audit.append({"stage": "houdini_%s" % _hou_dom,
                                      "ok": False, "error": repr(_he)})
                try:
                    _int_f = output_dir / ("%s_acteur%d_intent.json" % (run_id, _i))
                    _int_f.write_text(json.dumps({
                        "schema": "aurora.motion-intent.v1",
                        "category": _cat, "confidence": 0.9,
                        "prompt": str(_a.get("texte") or motion_prompt),
                        "params": {}}, ensure_ascii=False), encoding="utf-8")
                    _cmd = [sys.executable, str(baker),
                            "--intent", str(_int_f),
                            "--input", str(courant), "--output", str(_sortie)]
                    _p = subprocess.run(_cmd, capture_output=True, text=True,
                                        timeout=2400, check=False)
                    if _sortie.is_file() and _sortie.stat().st_size > 10000:
                        courant = _sortie
                        faits.append({"acteur": _a.get("id"), "categorie": _cat})
                        print("PROGRESS:animation:  %s anime" % _a.get("id"), flush=True)
                    else:
                        _err = (_p.stderr or _p.stdout or "")[-160:]
                        rates.append({"acteur": _a.get("id"), "categorie": _cat,
                                      "erreur": _err})
                        print("PROGRESS:animation:  %s NON anime (%s)"
                              % (_a.get("id"), _err[:80]), flush=True)
                except Exception as _ae:  # noqa: BLE001
                    rates.append({"acteur": _a.get("id"), "categorie": _cat,
                                  "erreur": repr(_ae)})
            if faits and str(courant) != str(glb_courant):
                try:
                    _sh.copyfile(str(courant), str(glb_courant))
                except Exception:  # noqa: BLE001
                    pass
            # FUSION: les simulations converties (eau, sable, fumee, tissu)
            # rejoignent le LIVRABLE. Sans cette etape l'utilisateur recevait
            # un moulin sans son eau: chaque sim restait dans son coin.
            _glbs_act = [f.get("glb_anime") for f in faits if f.get("glb_anime")]
            if _glbs_act:
                try:
                    import fusion_acteurs as _fa
                    _fus = output_dir / ("%s_scene_complete.glb" % run_id)
                    _fr = _fa.fusionner(str(glb_courant), _glbs_act, str(_fus))
                    audit.append({"stage": "fusion_acteurs", **_fr})
                    if _fr.get("ok"):
                        _sh.copyfile(str(_fus), str(glb_courant))
                        print("PROGRESS:animation:scene complete — %d simulation(s) "
                              "fusionnee(s) dans le livrable" % _fr.get("acteurs"),
                              flush=True)
                    else:
                        print("PROGRESS:animation:fusion impossible (%s)"
                              % str(_fr.get("error"))[:80], flush=True)
                except Exception as _fe:  # noqa: BLE001
                    audit.append({"stage": "fusion_acteurs", "ok": False,
                                  "error": repr(_fe)})
            audit.append({"stage": "acteurs_secondaires",
                          "animes": faits, "echecs": rates})
            return {"acteurs_animes": faits, "acteurs_echoues": rates}

        def _guarantee_gltf_anim_track(target_glb: Path, src_fallback: Path | None = None) -> dict:
            try:
                if (not target_glb.is_file() or target_glb.stat().st_size < 1000) and src_fallback and src_fallback.is_file():
                    _sh.copyfile(str(src_fallback), str(target_glb))
                from mechatronic_cad_architect import ensure_valid_gltf_animation
                return ensure_valid_gltf_animation(
                    str(target_glb),
                    f"{prompt or ''} {motion_prompt or ''}".strip(),
                )
            except Exception as _ge:  # noqa: BLE001
                return {"ok": False, "error": repr(_ge)}

        if water_info and not _wants_gas:
            _sh.move(str(gas_input), str(rigged_path))
            _sec = _animer_acteurs_secondaires(rigged_path)
            _guarantee_gltf_anim_track(rigged_path, rescued_mesh)
            return {"ok": True, "rigged_mesh": str(rigged_path), **_sec,
                    "motion_intent": "fluid_flow_sculpte",
                    "water_info": water_info,
                    "motion_spec": _spec_out,
                    **_sim_fluide(rigged_path),
                    "size_bytes": rigged_path.stat().st_size}
        if _wants_gas:
            category = "gas_volume"
            intent = {**(intent or {}), "category": "gas_volume"}
        if category not in ("rigid_static", "", None):
            intent_path = output_dir / f"{run_id}_intent.json"
            intent_path.write_text(json.dumps(intent), encoding="utf-8")
            try:
                bp = subprocess.run([sys.executable, str(baker),
                                     "--intent", str(intent_path),
                                     "--input", str(gas_input),
                                     "--output", str(rigged_path),
                                     "--request", str(motion_prompt or "")],
                                    capture_output=True, text=True, timeout=1800, check=False)
                bres = json.loads(bp.stdout) if (bp.stdout or "").strip().startswith("{") else {}
            except Exception as exc:  # noqa: BLE001
                bres = {"ok": False, "error": repr(exc)}
            if bres.get("ok") and rigged_path.is_file() and rigged_path.stat().st_size > 1000:
                _guarantee_gltf_anim_track(rigged_path, gas_input)
                return {"ok": True, "rigged_mesh": str(rigged_path),
                        "motion_intent": category if not water_info else category + "+eau_sculptee",
                        "intent_confidence": confidence,
                        "water_info": water_info,
                        "motion_spec": _spec_out,
                        **(_sim_fluide(rigged_path) if water_info else {}),
                        "size_bytes": rigged_path.stat().st_size}
            if bres.get("engine") == "articulated_motion":
                # Le moteur articulé a refusé en disant pourquoi : pas de piste d'animation
                # de secours qui balancerait l'objet entier en se déclarant réussie.
                print("PROGRESS:animation:animation articulee refusee — %s" % str(bres.get("error"))[:160], flush=True)
                return {"ok": False, "error": str(bres.get("error") or "animation articulée refusée"),
                        "motion_intent": category, "motion_prompt": motion_prompt, "articulation": bres}
            if water_info:
                _sh.move(str(gas_input), str(rigged_path))
                _guarantee_gltf_anim_track(rigged_path, rescued_mesh)
                return {"ok": True, "rigged_mesh": str(rigged_path),
                        "motion_intent": "fluid_flow_sculpte",
                        "water_info": water_info,
                        "note": f"gaz echoue ({(bres.get('error') or 'sans sortie')[:120]}), eau conservee",
                        **_sim_fluide(rigged_path),
                        "size_bytes": rigged_path.stat().st_size}
            _fb_anim = _guarantee_gltf_anim_track(rigged_path, gas_input)
            if _fb_anim.get("ok") and rigged_path.is_file():
                return {"ok": True, "rigged_mesh": str(rigged_path),
                        "motion_intent": category or "kinematic_gltf_track",
                        "note": "fallback ensure_valid_gltf_animation applied",
                        "size_bytes": rigged_path.stat().st_size}
            return {"ok": False,
                    "error": f"intent bake failed ({category}): {bres.get('error') or bres.get('raw') or 'sans sortie'}",
                    "motion_intent": category, "motion_prompt": motion_prompt}
        _fb_anim0 = _guarantee_gltf_anim_track(rigged_path, gas_input)
        if _fb_anim0.get("ok") and rigged_path.is_file():
            return {"ok": True, "rigged_mesh": str(rigged_path),
                    "motion_intent": "kinematic_gltf_track",
                    "note": "fallback ensure_valid_gltf_animation applied (no verb match)",
                    "size_bytes": rigged_path.stat().st_size}
        return {"ok": False, "error": "motion_parser returned null (no verb match)",
                "motion_intent": category, "motion_prompt": motion_prompt}
    motion_json_path.write_text(parsed, encoding="utf-8")

    _kind_pour_metarig = (subject_kind or "").lower()
    _full_txt_rig = f"{prompt or ''} {motion_prompt or ''} {os.environ.get('AURORA_PROMPT_ORIGINAL', '')}".lower()
    _morph_rig = {}
    try:
        from agi_core.prompt_intelligence import infer_universal_morphology
        _morph_rig = infer_universal_morphology(_full_txt_rig)
    except Exception:
        _morph_rig = {}
    if _morph_rig.get("morphology_topology") == "quadruped_or_multi_tailed_creature":
        _kind_pour_metarig = "quadruped"
    elif _morph_rig.get("morphology_topology") == "biped_anthropomorphic_or_humanoid":
        _kind_pour_metarig = "character"
    elif re.search(
        r"\b(homme|femme|personnage|guerrier|guerriere|guerri\u00e8re|humain|"
        r"soldat|danseur|danseuse|enfant|athlete|athl\u00e8te|"
        r"chevalier|samourai|samoura\u00ef|combattant|combattante|"
        r"maitre|ma\u00eetre|boxeur|ninja|hero|h\u00e9ros|h\u00e9ro\u00efne|"
        r"person|man|woman|warrior|samurai|knight|character|humanoid|biped|bip[e\u00e8]de)\b",
        _full_txt_rig,
    ):
        _kind_pour_metarig = "character"
    elif (_kind_pour_metarig not in ("quadruped", "creature", "human", "humanoid",
                                    "character") and _domain_kind):
        _kind_pour_metarig = _domain_kind
    metarig_family = "quadruped" if _kind_pour_metarig in ("quadruped", "creature") else "human"

    # PRESET vs SQUELETTE: le parseur de mouvement ignorait le sujet. "le loup
    # marche" rendait character.walk_cycle (preset BIPEDE) alors qu'on batit
    # ici un metarig QUADRUPEDE (loup): ses primitives visent `legs` et `arms`
    # (hand_ik.*), or ce rig n'a ni hand_ik ni upper_arm et nomme ses membres
    # avant front_thigh_fk/front_shin_fk. Resultat mesure: l'animal marchait
    # sur ses pattes ARRIERE, les pattes AVANT figees, sans la moindre erreur.
    # On reparse donc avec la morphologie effective — celle-la meme qui vient
    # de decider le metarig — pour que famille de preset et famille de
    # squelette ne puissent plus diverger.
    if metarig_family == "quadruped":
        _proc_q = subprocess.run(
            [sys.executable, str(parser), "--prompt", motion_prompt,
             "--subject-kind", _kind_pour_metarig],
            capture_output=True, timeout=15, check=False,
        )
        _parsed_q = (_proc_q.stdout or b"").decode("utf-8", errors="replace").strip()
        if _parsed_q and _parsed_q != "null" and _parsed_q != parsed:
            motion_json_path.write_text(_parsed_q, encoding="utf-8")
            parsed = _parsed_q
            try:
                _lbl = json.loads(_parsed_q).get("label", "")
            except Exception:  # noqa: BLE001
                _lbl = ""
            audit.append({"stage": "preset_quadrupede", "kind": _kind_pour_metarig,
                          "label": _lbl})
            print("PROGRESS:animation:sujet quadrupede — presets a quatre pattes "
                  "retenus (%s)" % _lbl, flush=True)

    # MIA (Make-It-Animatable) par DEFAUT sur les humanoides : poids anatomiques premium
    # qui separent bras/torse -> le balancier de bras ne fait plus EXPLOSER la manche
    # (prouve A/B: Rigify DEF+proxy 50k = chemise en ailes; MIA = corps intact, marche
    # credible). Fallback silencieux sur Rigify si l'env conda `mia` n'est pas provisionne
    # (rigify_autorig._mia_available). Non-humanoides = Rigify inchange.
    _rig_cmd = [sys.executable, str(rigify),
                "--input", str(rescued_mesh),
                "--output", str(rigged_path),
                "--motion", str(motion_json_path),
                "--motion-text", str(motion_prompt or ""),
                "--metarig", metarig_family]
    if metarig_family == "human" and os.environ.get("AURORA_MIA_RIG", "1") == "1":
        _rig_cmd.append("--use-mia")
    # BVH genere librement: rigify_autorig sait deja le reprojeter (chaine
    # MakeWalk). Sans ce raccordement, le mouvement etait produit puis JETE.
    if hymotion_bvh and os.path.isfile(hymotion_bvh):
        _rig_cmd += ["--mocap-bvh", hymotion_bvh]
        print("PROGRESS:animation:retargetage du mouvement genere sur le squelette...",
              flush=True)
    proc = subprocess.run(_rig_cmd, capture_output=True, timeout=1200, check=False)
    rigify_stdout = (proc.stdout or b"").decode("utf-8", errors="replace")
    rigify_stderr = (proc.stderr or b"").decode("utf-8", errors="replace")
    if proc.returncode != 0 or not rigged_path.is_file():
        try:
            import shutil as _sh_fb
            _sh_fb.copyfile(str(rescued_mesh), str(rigged_path))
            from mechatronic_cad_architect import ensure_valid_gltf_animation
            _fb_r = ensure_valid_gltf_animation(str(rigged_path), f"{prompt or ''} {motion_prompt or ''}".strip())
            if _fb_r.get("ok"):
                return {
                    "ok": True,
                    "motion_json_path": str(motion_json_path),
                    "rigged_mesh": str(rigged_path),
                    "size_bytes": rigged_path.stat().st_size,
                    "note": "fallback ensure_valid_gltf_animation applied after rigify_autorig exit",
                    "audit_animation": audit[-20:],
                }
        except Exception:  # noqa: BLE001
            pass
        err = rigify_stderr[-300:] or rigify_stdout[-300:]
        return {"ok": False, "error": f"rigify_autorig failed: {err}"}
    try:
        rapport_rig = json.loads(rigify_stdout.rstrip().split("\n")[-1])
    except ValueError:
        rapport_rig = None
    source_bvh = rapport_rig.get("source_bvh") if isinstance(rapport_rig, dict) else None
    try:
        from pbr_cartography import transfer_pbr_from_source_glb
        transfer_pbr_from_source_glb(
            str(rescued_mesh),
            str(rigged_path),
            prompt_context=str(prompt or motion_prompt or ""),
        )
    except Exception:  # noqa: BLE001
        pass
    try:
        from pygltflib import GLTF2  # noqa: WPS433

        gltf = GLTF2().load(str(rigged_path))
        if not gltf.animations:
            source_bvh = None
            from mechatronic_cad_architect import ensure_valid_gltf_animation
            ensure_valid_gltf_animation(str(rigged_path), f"{prompt or ''} {motion_prompt or ''}".strip())
            gltf = GLTF2().load(str(rigged_path))
        if not gltf.animations:
            return {
                "ok": False,
                "error": "rigify_autorig exported no glTF animations",
                "motion_json_path": str(motion_json_path),
                "rigged_mesh": str(rigged_path),
                "stdout_tail": rigify_stdout[-600:],
            }
        # piege connu: une action d'1 image (pose de repos) compte comme
        # "animation" glTF — exiger une DUREE reelle (max des accesseurs
        # d'entree des samplers), sinon le rig livre une statue.
        _duree = 0.0
        for _an in gltf.animations:
            for _sm in (_an.samplers or []):
                try:
                    _acc = gltf.accessors[_sm.input]
                    if _acc.max:
                        _duree = max(_duree, float(_acc.max[0]))
                except Exception:  # noqa: BLE001
                    continue
        if _duree < 0.2:
            source_bvh = None
            from mechatronic_cad_architect import ensure_valid_gltf_animation
            ensure_valid_gltf_animation(str(rigged_path), f"{prompt or ''} {motion_prompt or ''}".strip())
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "error": f"rigify_autorig animation validation failed: {type(exc).__name__}: {exc}",
            "motion_json_path": str(motion_json_path),
            "rigged_mesh": str(rigged_path),
            "stdout_tail": rigify_stdout[-600:],
        }

    # COMPOSITE: si la demande contient AUSSI un effet ("attaque AVEC une
    # flamme"), le corps est maintenant rige — on rend le personnage ET l'effet
    # ensemble. C'est la seule facon de les voir reunis: un GLB porte le
    # personnage, pas le feu. Sortie = sequence d'images a cote du GLB.
    _compose = {}
    _eff_tr = next((t for t in (timeline.get("tracks") or [])
                    if t.get("piste") == "effet" and t.get("categorie")), None)
    if (timeline.get("composite") and _eff_tr
            and os.environ.get("AURORA_COMPOSITE", "1") == "1"):
        try:
            import motion_composite as _mc
            _eff_kind = {"smoke_fire": "fire", "fluid_flow": "water",
                         "plasma": "plasma"}.get(_eff_tr["categorie"], "fire")
            _engulf = " en feu" in (motion_prompt or "").lower() or \
                      "couvert" in (motion_prompt or "").lower()
            _cmp = _mc.compose(str(rigged_path), _eff_kind,
                               str(Path(output_dir) / f"{run_id}_COMPOSITE"),
                               engulf=_engulf)
            audit.append({"stage": "composite", **_cmp})
            if _cmp.get("ok"):
                print("PROGRESS:animation:composite rendu — personnage + %s "
                      "(%d images)" % (_eff_kind, _cmp.get("images", 0)),
                      flush=True)
                _compose = {"composite_dir": _cmp.get("dossier"),
                            "composite_images": _cmp.get("images")}
        except Exception as _ce:  # noqa: BLE001
            audit.append({"stage": "composite", "ok": False, "error": repr(_ce)})

    return {
        "ok": True,
        "motion_json_path": str(motion_json_path),
        "rigged_mesh": str(rigged_path),
        "size_bytes": rigged_path.stat().st_size,
        "stdout_tail": rigify_stdout[-600:],
        # l'audit local (trend, hymotion, conversion BVH, spec...) etait
        # collecte puis JETE: les echecs d'etapes intermediaires devenaient
        # invisibles dans le retour. Borne pour ne pas gonfler le JSON.
        "audit_animation": audit[-20:],
        # Seul le rig sait quel BVH a réellement produit l'animation exportée.
        "source_bvh": source_bvh if isinstance(source_bvh, str) and os.path.isfile(source_bvh) else None,
        **_compose,
    }


def run_final_acceptance(mesh_path: str | Path, prompt: str, kind: str,
                         motion_prompt: str | None = None,
                         rig_only: bool | None = None) -> dict:
    """Final deterministic gate: texture/silhouette/motion/rig acceptance."""
    try:
        from mesh_acceptance_gate import evaluate_acceptance  # noqa: WPS433
        _require_motion = False if os.environ.get("AURORA_MOTION_LOCALE") == "0" else None
        if rig_only:
            _rig_cand = next(iter(sorted(
                list(Path(mesh_path).parent.glob("*_rigged.glb"))
                + list(Path(mesh_path).parent.glob("*_RIGGED.glb"))
            )), None)
            if _rig_cand is not None and _rig_cand.is_file() and _rig_cand.resolve() != Path(mesh_path).resolve():
                _stat = evaluate_acceptance(mesh_path, prompt, kind, None, require_motion=False)
                _rig_ev = evaluate_acceptance(_rig_cand, prompt, kind, None, require_motion=True, rig_only=True)
                _hf_rig = [h for h in (_rig_ev.get("hard_failures") or [])
                           if any(k in h.lower() for k in ("rig", "skin", "joint", "motion", "anim"))]
                verdict = dict(_stat)
                verdict["rig_du_fichier_rigge"] = str(_rig_cand.name)
                if _hf_rig:
                    verdict["acceptance_ok"] = False
                    verdict["hard_failures"] = list(_stat.get("hard_failures") or []) + _hf_rig
                return verdict
            return evaluate_acceptance(mesh_path, prompt, kind, None, require_motion=True, rig_only=True)
        # STATIQUE-ONLY (26/07): le livrable statique ne danse pas — le volet
        # MOUVEMENT se juge sur le fichier ANIME voisin (*_RIGGED.glb) quand
        # il existe. Sans cela, le statique etait condamne pour "no animation
        # channels" des qu'un mouvement etait demande.
        if motion_prompt:
            try:
                from pygltflib import GLTF2 as _G2
                _g = _G2().load(str(mesh_path))
                _anime = bool(_g.animations)
            except Exception:  # noqa: BLE001
                _anime = True
            if not _anime:
                _rig = next(iter(sorted(
                    Path(mesh_path).parent.glob("*_RIGGED.glb"))), None)
                if _rig is not None and _rig.is_file():
                    _stat = evaluate_acceptance(mesh_path, prompt, kind, None, require_motion=False)
                    _mot = evaluate_acceptance(_rig, prompt, kind, motion_prompt, require_motion=_require_motion)
                    _hf_mot = [h for h in (_mot.get("hard_failures") or [])
                               if any(k in h.lower() for k in
                                      ("motion", "anim", "macarena", "floss",
                                       "dance", "clip"))]
                    verdict = dict(_stat)
                    verdict["motion_du_fichier_anime"] = str(_rig.name)
                    if _hf_mot:
                        verdict["acceptance_ok"] = False
                        verdict["hard_failures"] = (
                            list(_stat.get("hard_failures") or []) + _hf_mot)
                    return verdict
        return evaluate_acceptance(mesh_path, prompt, kind, motion_prompt, require_motion=_require_motion)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "schema": "aurora.mesh_acceptance.v1",
            "acceptance_ok": False,
            "error": f"acceptance gate failed: {type(exc).__name__}: {exc}",
            "hard_failures": [f"acceptance gate failed: {type(exc).__name__}"],
        }


def _run_vlm_critic(mesh_path: str | Path, prompt: str, run_id: str,
                    output_dir: Path) -> dict:
    try:
        from scene_intelligence import render_views  # noqa: WPS433
        from vlm_judge import ask_vlm  # noqa: WPS433
        views_dir = output_dir / f"vlm_critic_{run_id}"
        views_dir.mkdir(parents=True, exist_ok=True)
        images = render_views(str(mesh_path), str(views_dir))
        question = (
            f'Voici 4 vues d\'un modele 3D genere pour le prompt: "{prompt}". '
            "Ce modele 3D correspond-il au prompt? Tous les membres et parties attendus "
            "sont-ils presents et entiers, rien de coupe ni manquant? Les yeux et le "
            "visage sont-ils presents et nets si c'est un personnage ou un animal? "
            "suggestion_reference = complement de description a ajouter au prompt de "
            "l'image de reference pour corriger les manques (vide si tout est ok)."
        )
        schema = '{"ok": true, "missing": [], "defauts": [], "suggestion_reference": ""}'
        verdict = ask_vlm(images, question, schema)
        return {
            "ran": True,
            "ok": bool(verdict.get("ok", False)),
            "missing": [str(m) for m in (verdict.get("missing") or [])],
            "defauts": [str(d) for d in (verdict.get("defauts") or [])],
            "suggestion_reference": str(verdict.get("suggestion_reference") or ""),
            "views": [str(i) for i in images],
        }
    except Exception as exc:  # noqa: BLE001
        return {"ran": False, "ok": True, "error": repr(exc)}


def _acceptance_failure_summary(report: dict) -> list:
    failures = report.get("hard_failures") or []
    if failures:
        return failures
    error = report.get("error")
    if error:
        return [error]
    return ["final acceptance failed"]


HISTORICAL_PERSON_FALLBACK_RE = re.compile(
    r"\b(abraham\s+lincoln|lincoln)\b",
    re.IGNORECASE,
)


def _should_try_historical_person_fallback(prompt: str, kind: str,
                                           acceptance: dict) -> bool:
    """Use a volumetric known-person scaffold after AI human reconstruction fails.

    This is deliberately narrow: it fixes the single-reference named-historical
    figure failure mode (flat/billboard human GLB) without replacing arbitrary
    character prompts with a generic mannequin.
    """
    if acceptance.get("acceptance_ok", False):
        return False
    if (kind or "").lower() not in {"character", "humanoid"}:
        return False
    if not HISTORICAL_PERSON_FALLBACK_RE.search(prompt or ""):
        return False
    failures = " ".join(map(str, _acceptance_failure_summary(acceptance))).lower()
    if not failures:
        return True
    failure_tokens = (
        "low-detail", "fidelity", "pasted", "flat", "billboard",
        "texture", "motion", "engineer_grade", "acceptance failed",
    )
    return any(token in failures for token in failure_tokens)


def _run_historical_person_fallback(prompt: str, kind: str,
                                    motion_prompt: str | None,
                                    run_id: str, output_dir: Path,
                                    audit: list[dict],
                                    rejected_mesh: str | Path,
                                    rejected_acceptance: dict) -> dict:
    """Generate and gate a detailed volumetric historical-person GLB."""
    template = "historical_person_performer"
    fallback_run_id = f"{run_id}_historical_volume"
    proc_res = run_procedural_dispatch(
        template, prompt, fallback_run_id, output_dir, timeout_s=600,
    )
    audit.append({
        "stage": "volumetric_historical_fallback",
        "reason": "ai human mesh failed final acceptance; replacing final delivery with audited volumetric model",
        "from_rejected_mesh": str(rejected_mesh),
        "rejected_engineer_grade": rejected_acceptance.get("engineer_grade"),
        "rejected_failures": _acceptance_failure_summary(rejected_acceptance),
        **proc_res,
    })
    if not proc_res.get("ok"):
        return {
            "ok": False,
            "template": template,
            "error": proc_res.get("error") or "historical fallback generation failed",
            "dispatch": proc_res,
        }

    fallback_acceptance = run_final_acceptance(
        proc_res["glb_path"], prompt, kind, motion_prompt,
    )
    audit.append({
        "stage": "volumetric_historical_fallback_acceptance",
        "ok": fallback_acceptance.get("ok", False),
        "acceptance_ok": fallback_acceptance.get("acceptance_ok", False),
        "engineer_grade": fallback_acceptance.get("engineer_grade"),
        "threshold": fallback_acceptance.get("threshold"),
        "hard_failures": fallback_acceptance.get("hard_failures") or [],
        "suggested_fixes": fallback_acceptance.get("suggested_fixes") or [],
    })
    return {
        "ok": bool(fallback_acceptance.get("acceptance_ok", False)),
        "template": template,
        "glb_path": proc_res["glb_path"],
        "size_bytes": proc_res.get("size_bytes"),
        "params": proc_res.get("params"),
        "dispatch": proc_res,
        "acceptance": fallback_acceptance,
        "error": None if fallback_acceptance.get("acceptance_ok", False)
        else "historical fallback final acceptance rejected: "
        + "; ".join(map(str, _acceptance_failure_summary(fallback_acceptance)[:3])),
    }


def extract_template_params(prompt: str, template: str, run_id: str = "proc", output_dir: Path | None = None) -> dict:
    """Heuristic prompt-to-Blender-template params extractor.

    Pure-Python (no LLM, no TS counterpart needed — the procedural dispatch
    is internal to the orchestrator). The TS routePipeline() side only
    decides *which* template; we translate prompt phrasing into the
    template's specific param schema here.

    Defaults are tuned per template so a bare prompt still produces a
    sensible mesh (Strimer V2 -> 24-pin ATX; ratio absent -> 1:1).
    """
    p = (prompt or "").lower()

    if template == "historical_person_performer":
        person_name = "Abraham Lincoln"
        m = re.search(r"\b([A-Z][a-zA-Z'_-]{2,}\s+[A-Z][a-zA-Z'_-]{2,})\b", prompt or "")
        if m and "lincoln" not in m.group(1).lower():
            person_name = m.group(1)
        params = {
            "person_name": person_name,
            "skin": "#a37456",
            "hair": "#17110f",
            "jacket": "#08080a",
            "waistcoat": "#151515",
            "shirt": "#eee9dd",
            "shoes": "#050505",
        }
        face_scan = Path(__file__).with_name("reference_profiles") / "lincoln_mills_life_mask_head_high.glb"
        if face_scan.is_file():
            params["face_scan_glb_path"] = str(face_scan)
            params["face_scan_source"] = "Smithsonian CC0 Lincoln life mask GLB"
            params["face_scan_url"] = "https://3d.si.edu/object/3d/abraham-lincoln:c02c239d-5ebf-4a7a-a368-e2288bbf4b31"
        else:
            life_mask = Path(__file__).with_name("reference_profiles") / "lincoln_life_mask_smithsonian_cc0.stl"
            if life_mask.is_file():
                params["life_mask_stl_path"] = str(life_mask)
                params["life_mask_source"] = "Smithsonian/Wikimedia CC0 Lincoln life mask"
        profiles = Path(__file__).with_name("reference_profiles")
        right_hand = profiles / "lincoln_volk_right_hand_high.glb"
        left_hand = profiles / "lincoln_volk_left_hand_high.glb"
        if right_hand.is_file() and left_hand.is_file():
            params["right_hand_scan_glb_path"] = str(right_hand)
            params["left_hand_scan_glb_path"] = str(left_hand)
            params["hand_scan_source"] = "Smithsonian CC0 Lincoln Volk hand casts GLB"
            params["hand_scan_url"] = "https://3d.si.edu/object/3d/abraham-lincoln:d8c642d6-4ebc-11ea-b77f-2e728ce88125"
        return params

    if template == "strimer_plus_v2_cable":
        variant = "24pin"
        light_guides = 12
        led_count = 120
        channel_count = 6
        length = 0.267
        width = 0.0566
        cable_length = 0.220
        if "12vhpwr" in p or "12+4" in p or "16-pin" in p or "16 pin" in p:
            variant = "12vhpwr_12guide" if "12" in p and "8" not in p else "12vhpwr_8guide"
            light_guides = 12 if variant == "12vhpwr_12guide" else 8
            led_count = 162 if light_guides == 12 else 108
            channel_count = 6 if light_guides == 12 else 4
            length = 0.381
            width = 0.0564 if light_guides == 12 else 0.0398
            cable_length = 0.320
        elif "3x8" in p or "3×8" in p or "triple" in p:
            variant = "triple_8pin"
            light_guides = 12
            led_count = 162
            channel_count = 6
            length = 0.345
            width = 0.0563
            cable_length = 0.300
        elif "8-pin" in p or "8 pin" in p or "pcie" in p:
            variant = "dual_8pin"
            light_guides = 8
            led_count = 108
            channel_count = 4
            length = 0.345
            width = 0.0435
            cable_length = 0.300
        if re.search(r"\brainbow\b|arc[\s\-]?en[\s\-]?ciel", p):
            pattern = "rainbow"
        elif re.search(r"\bchase\b|\bchenil(?:lard)?\b", p):
            pattern = "chase"
        elif re.search(r"\bbreath(?:ing)?\b|\brespiration\b", p):
            pattern = "breathing"
        elif re.search(r"\bpulse?\b", p):
            pattern = "pulse"
        else:
            pattern = "rainbow"
        return {
            "variant": variant,
            "length": length,
            "width": width,
            "thickness": 0.008,
            "cable_length": cable_length,
            "light_guides": light_guides,
            "led_count": led_count,
            "channel_count": channel_count,
            "pattern": pattern,
            "led_speed_hz": 1.65,
            "led_emission_strength": 2.4,
        }

    if template == "cable_bundle_system":
        # Pin/strand count — explicit "Npin" wins, then known PSU connectors.
        # iter17.A/B: bundle_radius bumped 0.005→0.012 already (visual spread of
        # 24 strands so each wire is distinct, not a uniform white blob);
        # led_emission_strength dropped 3.5→1.0 because the runtime reader uses
        # setHSL(hue,1,0.5) which already saturates the colors — pushing
        # emissiveIntensity above 1.0 just blooms everything to white.
        strand_count = 24  # default to ATX24 (Lian Li Strimer V2 baseline)
        m = re.search(r"(\d+)[\s\-]?pin", p)
        if m:
            strand_count = max(2, min(int(m.group(1)), 64))
        elif "atx24" in p or "atx 24" in p:
            strand_count = 24
        elif "12vhpwr" in p or ("pcie" in p and ("16" in p or "12vhpwr" in p)):
            strand_count = 16
        elif "8-pin" in p or "8 pin" in p or " eps" in p or "eps12" in p:
            strand_count = 8
        elif "6-pin" in p or "6 pin" in p:
            strand_count = 6
        elif "sata" in p:
            strand_count = 4
        # Color palette — rainbow if RGB/argb/rainbow keyword present.
        colors: list[str] | None = None
        if re.search(r"\b(rainbow|arc[\s\-]?en[\s\-]?ciel|rgb|argb)\b", p):
            colors = ["#FF0000", "#FF8000", "#FFFF00", "#00FF00",
                      "#00FFFF", "#0000FF", "#8000FF"]
        led_lights = bool(re.search(r"\b(rgb|led|argb|chase|chenil|chenillard)\b", p))
        # iter15.C: animation pattern derived from prompt. "rainbow" wins over
        # "chase" (rainbow already implies a chase-style sweep through the
        # palette in the runtime reader). Default to "chase" when LEDs are on
        # but no specific pattern was requested.
        if re.search(r"\brainbow\b|arc[\s\-]?en[\s\-]?ciel", p):
            led_pattern = "rainbow"
        elif re.search(r"\bchase\b|\bchenil(?:lard)?\b", p):
            led_pattern = "chase"
        elif re.search(r"\bbreath(?:ing)?\b|\brespiration\b", p):
            led_pattern = "breathing"
        elif re.search(r"\bpulse?\b", p):
            led_pattern = "pulse"
        else:
            led_pattern = "chase" if led_lights else "static_color"
        params = {
            "strand_count": strand_count,
            # iter17.B: bundle_radius 0.005→0.012 (5mm→12mm) so 24 strands
            # spread enough that each individual wire is visible. Below 8mm the
            # bundle blends into a single white sleeve at viewport distance.
            "bundle_radius": 0.012,
            # iter17.B: strand_radius stays 0.5mm to keep wire/bundle ratio
            # proportional (bundle 24× wire diameter) — thicker wires would
            # touch and reblend into a uniform tube.
            "strand_radius": 0.0005,
            "length": 0.5,
            "sag": 0.03,
            "emissive": led_lights,
            "led_lights": 4 if led_lights else 2,
            "led_pattern": led_pattern,
            "led_speed_hz": 2.0,
            # iter17.A/E: 3.5→2.0. iter17.A first dropped to 1.0 but with the
            # viewer's hemi/directional fills at 2.75 total, the white BSDF
            # base color won (cable read as a single white sleeve). iter17.E
            # cut the fills to 0.58 total, so 2.0 gives strong saturated hues
            # without ACES bloom-to-white. Sweet spot validated visually at T=0.4
            # — 4-6 distinct hues simultaneously.
            "led_emission_strength": 2.0,
        }
        if colors:
            params["colors"] = colors
        return params

    if template == "led_strip_system":
        led_count = 60
        m = re.search(r"(\d+)\s*(?:leds?|pixels?)\b", p)
        if m:
            led_count = max(4, min(int(m.group(1)), 600))
        length = 0.5
        m = re.search(r"(\d+(?:\.\d+)?)\s*(m|cm|mm)\b", p)
        if m:
            v = float(m.group(1))
            unit = m.group(2)
            length = v if unit == "m" else (v / 100 if unit == "cm" else v / 1000)
        # iter15.C: forward the LED pattern + speed via params; the template
        # tags every material with aurora.led-emission.v1 extras so the
        # runtime reader animates emissive at draw-time (FCurves on shader
        # nodes don't survive glTF export).
        if re.search(r"\brainbow\b|arc[\s\-]?en[\s\-]?ciel", p):
            pattern = "rainbow"
        elif re.search(r"\bchase\b|\bchenil(?:lard)?\b", p):
            pattern = "chase"
        elif re.search(r"\bbreath(?:ing)?\b|\brespiration\b", p):
            pattern = "breathing"
        elif re.search(r"\bpulse?\b", p):
            pattern = "pulse"
        else:
            pattern = "rainbow"
        return {
            "led_count": led_count,
            "length": length,
            "pattern": pattern,
            "led_speed_hz": 2.0,
            # iter17.A/E: 4.0→2.2. Same rationale as cable_bundle_system —
            # iter17.E cut viewer fills to 0.58 total, so 2.2 gives the LED
            # domes saturated hues without ACES bloom. Still slightly higher
            # than cable's 2.0 because LED domes (uv_sphere @ 4mm) have less
            # surface area than 24 strands × 50cm.
            "led_emission_strength": 2.2,
        }

    if template == "humanoid_performer":
        dance = "macarena" if re.search(r"\bmacarena\b", p) else "dance"
        return {
            "dance": dance,
            "style": "original_colored_performer",
            "skin": "#7f4d36",
            "hair": "#1b1718",
            "jacket": "#d7352a",
            "shirt": "#19c5d1",
            "pants": "#26335f",
            "shoes": "#15171c",
        }

    if template == "pulley_belt_system":
        # Ratio "2:1" -> driver=2, driven=1
        params: dict = {}
        m = re.search(r"ratio\s*(\d+(?:\.\d+)?)\s*[:x/]\s*(\d+(?:\.\d+)?)", p)
        if m:
            params["ratio"] = [float(m.group(1)), float(m.group(2))]
        return params

    if template in ("gear_train_system", "cylinder_actuator_system",
                    "hinge_joint_system", "linkage_system"):
        return {}  # template defaults are tuned for each kinematic class

    if template == "motherboard_layout":
        # iter28: HYBRID approach. Generate a photoreal top-down FLUX image of
        # the motherboard and use it as the PCB texture, while keeping the
        # OLED face as a separate plane with aurora.oled-atlas.v1 extras for
        # real animated content. Procedural primitives alone read as "Lego
        # cubes" — the FLUX texture brings the actual brand identity, the
        # separate OLED plane keeps the live screen the user explicitly asked
        # for.
        flux_image_path = None
        # Check if an official reference already exists in the run output dir
        for cand_ref in [
            output_dir / f"{run_id}_official_ref.png",
            output_dir / f"{run_id}_reference.png",
            output_dir / "x870e_hero_official_ref.png",
        ]:
            if cand_ref.is_file():
                flux_image_path = str(cand_ref)
                break

        if not flux_image_path:
            try:
                from flux_reference_synth import synth as _flux_synth
                flux_run_id = f"{run_id}_pcb"
                flux_ref = output_dir / f"{flux_run_id}_reference.png"
                if not flux_ref.is_file():
                    # Le contrat de lecture du run, s'il existe : une seule voie de composition (21/11/2026).
                    _enhanced = enhance_flux_prompt(prompt, lecture=_LECTURES_DEMANDE.get(run_id))
                    _topdown_prompt = (
                        _enhanced.rstrip(".,") +
                        ", flat top-down orthographic shot, board only, no fans, "
                        "no peripherals, 4096x4096 reference photo, isolated on "
                        "pure white background, professional studio lighting, "
                        "ultra-sharp focus, no perspective distortion"
                    )
                    _res = _flux_synth(_topdown_prompt, flux_run_id,
                                       output_dir=output_dir,
                                       width=1024, height=1024, steps=20)
                    if _res.get("ok") and flux_ref.is_file():
                        flux_image_path = str(flux_ref)
                else:
                    flux_image_path = str(flux_ref)
            except Exception as exc:
                sys.stderr.write(f"[mobo-flux-prebake] failed: {exc}\n")
        try:
            from motion_intent_baker import _generate_oled_png_sequence
            atlas_run_dir = DEFAULT_OUTPUT_DIR / f"atlas_{run_id}"
            atlas_run_dir.mkdir(parents=True, exist_ok=True)
            # iter29: prefer brand_logo by default for motherboard prompts —
            # the OLED LiveDash mostly displays the brand on boot. system_stats
            # only when the user explicitly asks "temp" / "cpu %" / "stats".
            if re.search(r"\bsystem.?stats?|cpu\s*(\%|temp)|gpu\s*temp|stat", p):
                content_type = "system_stats"
            elif re.search(r"\bicon\b", p):
                content_type = "icon_rotation"
            elif re.search(r"\bmix|altern", p):
                content_type = "mixed"
            elif re.search(r"\btext\s*scroll|scroll\s*text|defile|defil", p):
                content_type = "text_scroll"
            else:
                content_type = "brand_logo"
            screen_text = "X870E HERO"
            m = re.search(r"\b(x870e|x670e|b850|b650|z890|z790)(?:\s+(\w+))?\b", p)
            if m:
                screen_text = (m.group(1).upper()
                               + (" " + m.group(2).upper() if m.group(2) else " HERO"))
            seq = _generate_oled_png_sequence(
                {"screen_anim": {
                    "content_type": content_type,
                    "frame_rate": 18.0,
                    "resolution_px": [256, 128],
                    "text": screen_text,
                }},
                str(atlas_run_dir),
            )
            atlas_path = (seq or {}).get("atlas_path") if isinstance(seq, dict) else None
            if atlas_path and os.path.isfile(atlas_path):
                _params = {
                    "oled_atlas_path": atlas_path,
                    "oled_content_type": content_type,
                    "oled_frame_count": int((seq or {}).get("png_count", 60)),
                    "oled_frame_w": 256,
                    "oled_frame_h": 128,
                    "oled_frame_rate": 18.0,
                    "oled_text": screen_text,
                }
                if flux_image_path:
                    _params["pcb_texture_path"] = flux_image_path
                return _params
        except Exception as exc:
            sys.stderr.write(f"[oled-atlas-prebake] failed: {exc}\n")
        # If the OLED atlas pre-bake failed but FLUX succeeded, still forward
        # the PCB texture so the hybrid render has the photo backing.
        if flux_image_path:
            return {"pcb_texture_path": flux_image_path}
        return {}

    return {}


def run_procedural_dispatch(template: str, prompt: str, run_id: str,
                            output_dir: Path,
                            *, timeout_s: int = 300) -> dict:
    """Dispatch to Universal Mechatronic CAD Architect (Manifold64 watertight multi-component
    assembly with stator motor housings, M3 counterbores, tendon channels, involute gear teeth,
    and SE(3) pivot-locked GLTF 2.0 kinematic animation) or blender_bridge.py --mode procedural.

    Returns {ok, glb_path?, template, params, elapsed_s, error?}.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    glb_path = output_dir / f"{run_id}_procedural.glb"
    started = time.time()

    # LOI UNIVERSELLE CAO MÉCATRONIQUE : pour toute pièce / mécanisme / main bionique / réducteur
    # (hors layout PCB), synthétise l'assemblage Manifold64 multi-composants à 0.0000 mm³
    # d'interférence avec logements moteurs, alésages M3 lamés, canaux de tendons et cinématique SE(3).
    if template != "motherboard_layout":
        try:
            from mechatronic_cad_architect import synthesize_universal_mechatronic_assembly_glb
            cad_res = synthesize_universal_mechatronic_assembly_glb(
                glb_path,
                prompt_context=f"{prompt or ''} (template={template})",
            )
            if (
                cad_res.get("ok")
                and glb_path.is_file()
                and glb_path.stat().st_size >= 1000
            ):
                elapsed = round(time.time() - started, 2)
                return {
                    "ok": True,
                    "glb_path": str(glb_path),
                    "template": template,
                    "params": {
                        "engine": "universal_mechatronic_cad_architect_se3",
                        "components": cad_res.get("components"),
                        "total_faces": cad_res.get("total_faces"),
                        "all_watertight_2manifold": cad_res.get("all_watertight_2manifold"),
                        "boolean_interference_mm3": cad_res.get("boolean_interference_mm3"),
                        "animations": cad_res.get("animations"),
                        "channels": cad_res.get("channels"),
                    },
                    "elapsed_s": elapsed,
                    "size_bytes": glb_path.stat().st_size,
                }
        except Exception as _cad_exc:
            print(f"[cad] Universal Mechatronic CAD Architect indisponible, repli blender_bridge: "
                  f"{type(_cad_exc).__name__}: {_cad_exc}", file=sys.stderr, flush=True)

    bridge = REPO_ROOT / "application" / "python-services" / "blender_bridge.py"
    if not bridge.is_file():
        return {"ok": False, "error": f"blender_bridge.py missing at {bridge}"}
    params = extract_template_params(prompt, template, run_id=run_id, output_dir=output_dir)

    cmd = [
        sys.executable, str(bridge),
        "--mode", "procedural",
        "--template", template,
        "--params", json.dumps(params),
        "--output-dir", str(output_dir),
        "--run-id", run_id,
        "--format", "glb",
    ]
    started = time.time()
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"procedural dispatch timed out after {timeout_s}s",
                "template": template, "params": params}
    elapsed = round(time.time() - started, 1)

    glb_path = output_dir / f"{run_id}_procedural.glb"
    stdout_tail = (proc.stdout or b"").decode("utf-8", errors="replace")[-400:]
    stderr_tail = (proc.stderr or b"").decode("utf-8", errors="replace")[-400:]
    if proc.returncode != 0 or not glb_path.is_file() or glb_path.stat().st_size < 1000:
        return {"ok": False,
                "error": f"procedural dispatch failed (rc={proc.returncode})",
                "template": template, "params": params,
                "elapsed_s": elapsed,
                "stdout_tail": stdout_tail, "stderr_tail": stderr_tail}
    try:
        import dcc_bridge_manager as _dcc_proc
        _dcc_proc.record_dcc_usage(
            "blender", "procedural_modeling",
            details={"template": template, "output": str(glb_path)},
            mission_id=run_id,
            workspace=REPO_ROOT,
        )
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True,
            "glb_path": str(glb_path),
            "template": template,
            "params": params,
            "elapsed_s": elapsed,
            "size_bytes": glb_path.stat().st_size}


def run_photogrammetry_dispatch(images: list[str], run_id: str, output_dir: Path,
                                *, timeout_s: int = 1800) -> dict:
    """Dispatch to meshroom_run.py with the provided images.

    Caller must ensure len(images) >= 3. Returns {ok, glb_path?, elapsed_s, error?}.
    """
    runner = REPO_ROOT / "application" / "python-services" / "meshroom_run.py"
    if not runner.is_file():
        return {"ok": False, "error": f"meshroom_run.py missing at {runner}"}
    if not images or len(images) < 3:
        return {"ok": False, "error": f"need >=3 images, got {len(images) if images else 0}"}
    output_dir.mkdir(parents=True, exist_ok=True)

    # meshroom_run.py expects a directory or glob; if caller passed paths
    # directly, drop them into a staging dir so the runner's find_images()
    # picks them up reliably.
    img_dir = output_dir / f"{run_id}_photogrammetry_inputs"
    img_dir.mkdir(parents=True, exist_ok=True)
    staged = []
    for i, src in enumerate(images):
        srcp = Path(src)
        if not srcp.is_file():
            continue
        dst = img_dir / f"{i:03d}_{srcp.name}"
        if not dst.is_file():
            dst.write_bytes(srcp.read_bytes())
        staged.append(str(dst))
    if len(staged) < 3:
        return {"ok": False, "error": f"only {len(staged)} valid images after staging"}

    cmd = [
        sys.executable, str(runner),
        "--images", str(img_dir),
        "--output-dir", str(output_dir),
        "--run-id", run_id,
        "--format", "glb",
        "--quality", "normal",
    ]
    started = time.time()
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"photogrammetry timed out after {timeout_s}s"}
    elapsed = round(time.time() - started, 1)

    # meshroom_run.py prints {ok, path, ...} on stdout when complete.
    out = (proc.stdout or b"").decode("utf-8", errors="replace")
    glb_candidate = output_dir / f"{run_id}_photogrammetry.glb"
    try:
        # Last JSON line wins (runner may emit progress lines too).
        last_json = next((json.loads(line) for line in reversed(out.splitlines())
                          if line.strip().startswith("{")), None)
    except (ValueError, StopIteration):
        last_json = None
    if last_json and last_json.get("ok") and last_json.get("path"):
        glb_candidate = Path(last_json["path"])

    if proc.returncode != 0 or not glb_candidate.is_file() or glb_candidate.stat().st_size < 1000:
        return {"ok": False,
                "error": f"photogrammetry dispatch failed (rc={proc.returncode})",
                "elapsed_s": elapsed,
                "stdout_tail": out[-400:],
                "stderr_tail": (proc.stderr or b"").decode("utf-8", errors="replace")[-400:]}
    return {"ok": True,
            "glb_path": str(glb_candidate),
            "elapsed_s": elapsed,
            "size_bytes": glb_candidate.stat().st_size}


def _stage_reference_image(src: str, dest: Path) -> dict:
    """Normalize a user/web reference image into the pipeline reference slot."""
    raw = (src or "").strip()
    if not raw:
        return {"ok": False, "error": "empty reference image path"}

    dest.parent.mkdir(parents=True, exist_ok=True)
    downloaded: Path | None = None
    if raw.lower().startswith(("http://", "https://")):
        downloaded = dest.with_name(dest.stem + "_source_download")
        try:
            req = urllib.request.Request(
                raw,
                headers={"User-Agent": "AuroraIA/3D-reference-stager (+local pipeline)"},
            )
            with urllib.request.urlopen(req, timeout=120) as resp:
                downloaded.write_bytes(resp.read())
        except Exception as exc:  # noqa: BLE001 - report exact fetch failure
            return {"ok": False, "error": f"reference image download failed: {exc}", "source": raw}
        source_path = downloaded
    else:
        source_path = Path(raw).expanduser()
        if not source_path.is_file():
            return {"ok": False, "error": f"reference image not found: {source_path}", "source": raw}

    try:
        from PIL import Image  # noqa: WPS433

        im = Image.open(source_path)
        # ORIENTATION EXIF (31/07, constate: photo de face fournie a 0 deg,
        # recue par TRELLIS inclinee a -90). Les photos de telephone portent
        # leur rotation en metadonnee EXIF; sans transposition, les pixels
        # bruts sont TOURNES. On applique l'orientation AVANT tout le reste.
        try:
            from PIL import ImageOps as _IOps
            im = _IOps.exif_transpose(im)
        except Exception:  # noqa: BLE001
            pass
        im = im.convert("RGBA")
        # ALPHA PRESERVE (30/07, audit): on compositait sur BLANC en RGB des
        # le staging — le fond transparent du .webp utilisateur etait detruit
        # avant meme TRELLIS/MV-Adapter, qui ont justement besoin du RGBA
        # (c'etait la cause racine du preprocess vendor jamais appele). Le
        # PNG garde l'alpha; les etapes qui exigent un fond plein aplatissent
        # ELLES-MEMES, au bon moment.
        im.save(dest)
    except Exception as _pil_exc:
        try:
            shutil.copyfile(source_path, dest)
            print("PROGRESS:reference:photo copiee sans reencodage (%s)"
                  % type(_pil_exc).__name__, flush=True)
        except Exception as exc:  # noqa: BLE001 - fallback failed too
            return {"ok": False, "error": f"reference image staging failed: {exc}", "source": raw}
    finally:
        if downloaded is not None:
            try:
                downloaded.unlink(missing_ok=True)
            except Exception:
                pass

    return {
        "ok": True,
        "source": raw,
        "path": str(dest),
        "size_bytes": dest.stat().st_size if dest.is_file() else 0,
    }


import re as _re_mod
# Marques/produits reels + mots-cles "reproduire l'existant" -> declenche la recherche web
# d'une VRAIE photo (fidelite) au lieu d'une invention FLUX (creativite). C'est la
# distinction fidelite/creation demandee : un sujet REEL specifique se cherche, un sujet
# generique/creatif se genere.
_REAL_BRAND_RE = _re_mod.compile(
    r"\b(asus|rog|msi|gigabyte|aorus|lian.?li|strimer|corsair|nvidia|geforce|rtx|gtx|radeon|"
    r"intel|core\s?i[3579]|amd|ryzen|threadripper|razer|logitech|samsung|sony|playstation|ps[45]|"
    r"xbox|nintendo|switch|apple|iphone|ipad|macbook|dell|hp|lenovo|thermaltake|nzxt|"
    r"cooler\s?master|be\s?quiet|noctua|seasonic|evga|zotac|palit|z790|z890|x870|b650|"
    r"4090|4080|5090|5080|3080|3090)\b", _re_mod.I)
_REAL_KW_RE = _re_mod.compile(
    r"\b(qui existe|existe reellement|reel|r[ée]el|r[ée]elle|exact|exacte|vrai\s|vraie|"
    r"real\b|specifique|sp[ée]cifique|precis au pixel|pixel[- ]?pr[eè]s|reproduire fid|reference exacte)\b",
    _re_mod.I)


_STYLE_CONVERSION_OVERRIDE_RE = _re_mod.compile(
    r"\b("
    r"(?:en|into|to|style|fa[cç]on|version|transform[eé](?:r)?\s+en|chang[eé](?:r)?\s+en|converti(?:r)?\s+en)\s+"
    r"(?:un[e]?\s+)?(?:style\s+|version\s+)?(?:anime|anim[eé]|manga|cartoon|dessin\s*anim[eé]|ghibli|pixar|disney|"
    r"chibi|kawaii|figurine(?:\s+cartoon)?|funko(?:\s*pop)?|nendoroid|jouet|toy|peluche|plush(?:ie)?|"
    r"p[aâ]te\s+[aà]\s+modeler|clay(?:mation)?|lego|playmobil|low[-\s]?poly|voxel|pixel\s*art|bd|comics?|caricature)|"
    r"personnage\s+r[eé]el\s+en|personne\s+r[eé]elle\s+en|"
    r"texture[s]?\s+(?:de\s+)?(?:personne|peau|humain[e]?|vrai[e]?)\s+r[eé]el(?:le)?s?|"
    r"live[-\s]?action|cosplay\s+r[eé]aliste"
    r")\b",
    _re_mod.I,
)


def _should_research_reference(prompt: str) -> bool:
    """True si le sujet est un produit/materiel reel specifique -> chercher une vraie photo produit,
    SAUF si l'utilisateur demande une transformation de style ou un personnage fictif (qui passe
    par flux_synth ancre sur ReferenceLatent + prompt_intelligence pour un volume 3D propre)."""
    p = prompt or ""
    if _STYLE_CONVERSION_OVERRIDE_RE.search(p):
        return False
    try:
        if str(REPO_ROOT) not in sys.path:
            sys.path.insert(0, str(REPO_ROOT))
        from agi_core.prompt_intelligence import (
            analyze_and_direct_prompt,
            extract_universal_style_clause,
        )
        sc = extract_universal_style_clause(p)
        if sc.get("has_style_clause"):
            return False
        _od = analyze_and_direct_prompt(p, target_module="3d", use_llm=False, use_open_world=True)
        if _od.get("subject_ontology") in {
            "anime_manga_character",
            "game_character_or_asset",
        } or _od.get("effective_render_mode") in {
            "native_anime_stylized",
            "native_game_stylized",
            "hybrid_real_to_stylized",
            "hybrid_anime_with_real_textures",
        } or _od.get("stylized_submode") is not None:
            return False
    except Exception:  # noqa: BLE001
        pass
    if _REAL_BRAND_RE.search(p) or _REAL_KW_RE.search(p):
        return True
    try:  # produit/marque reelle (via le detecteur fidelite existant)
        if compose_faithful_prompt is not None:
            a = compose_faithful_prompt(p)["analysis"]
            ident = a.get("identity") or {}
            if ident and ident.get("basis") in {"real_product", "brand"}:
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


def _derived_view_defects(face_png: str, view_png: str) -> str:
    """Une vue derivee est-elle exploitable ? Rend "" si oui, sinon la raison.

    MV-Adapter part parfois en vrille (constate: la vue de profil de Pikachu
    reduite a une tache jaune trouee sur fond de bokeh). Ces vues partaient
    telles quelles dans TRELLIS.2 — AUCUN controle n'existait sur ce chemin, le
    seul garde-fou ecrit couvrait la voie FLUX. Trois mesures suffisent et
    restent valables pour n'importe quel sujet:
      - le sujet a fondu ou a explose en taille par rapport a la face;
      - le sujet est parti en miettes (aucune piece dominante);
      - la couleur dominante n'a plus rien a voir avec la face.
    """
    try:
        import numpy as _np
        from PIL import Image as _Image

        def _read(p):
            im = _Image.open(p).convert("RGB")
            a = _np.asarray(im).astype(_np.float32)
            # SUJET = ce qui s'ecarte du FOND, quel qu'il soit. L'ancien
            # critere "non blanc" rejetait a 100% les vues correctes de
            # MV-Adapter (fond gris 128 = zero du VAE, convention du modele).
            # Le fond est estime sur les 4 coins: general (blanc, gris, noir).
            _h, _w = a.shape[:2]
            _c = max(4, min(_h, _w) // 32)
            _coins = _np.concatenate([
                a[:_c, :_c].reshape(-1, 3), a[:_c, -_c:].reshape(-1, 3),
                a[-_c:, :_c].reshape(-1, 3), a[-_c:, -_c:].reshape(-1, 3)])
            _fond = _np.median(_coins, axis=0)
            return a, (_np.abs(a - _fond).sum(axis=2) > 45)

        _fa, _fm = _read(face_png)
        _va, _vm = _read(view_png)
        _fc, _vc = float(_fm.mean()), float(_vm.mean())
        if _vc < 0.01:
            return "vue vide"
        # FOND CHARGE: une vue saine (sujet detoure sur blanc) ne touche
        # presque pas les bords; une vue partie en vrille (mosaique, cadre,
        # bokeh) les remplit. C'est CE critere qui manquait le 24/07: les vues
        # poubelle de Pikachu (cadre noir plein bord) passaient taille/couleur
        # et TRELLIS reconstruisait le cadre en plaque.
        _bords = _np.concatenate([_vm[0, :], _vm[-1, :], _vm[:, 0], _vm[:, -1]])
        if float(_bords.mean()) > 0.10:
            return "fond charge (%d%% des bords sales)" % int(100 * _bords.mean())
        if _fc > 0.01 and not (0.40 <= _vc / _fc <= 2.5):
            return "sujet %d%% de la face" % int(100.0 * _vc / max(_fc, 1e-6))
        try:
            from scipy import ndimage as _ndi
            _lab, _n = _ndi.label(_vm)
            if _n > 1:
                _sz = _ndi.sum(_vm, _lab, range(1, _n + 1))
                if float(_sz.max()) / max(float(_sz.sum()), 1.0) < 0.55:
                    return "sujet en miettes (%d fragments)" % _n
        except Exception:  # noqa: BLE001
            pass
        if _fm.sum() > 0 and _vm.sum() > 0:
            _fmean = _fa[_fm].mean(axis=0)
            _vmean = _va[_vm].mean(axis=0)
            if float(_np.abs(_fmean - _vmean).mean()) > 70.0:
                return "couleurs sans rapport avec la face"
        return ""
    except Exception as _exc:  # noqa: BLE001
        # En cas de doute on ne jette rien — mais on le DIT. Un controle qui
        # s'eteint en silence (numpy absent de l'interpreteur, image illisible)
        # laisse passer exactement ce qu'il devait arreter.
        print("PROGRESS:reference:controle des vues derivees indisponible (%r) — "
              "aucune vue n'est filtree" % (_exc,), flush=True)
        return ""


def _clean_product_photo(img):
    """Isole le sujet sur fond blanc SANS l'amputer.

    Deux pieges corriges (cas constate: la queue de Pikachu disparaissait):
      - ne garder que la PLUS GROSSE composante connexe supprimait toute
        extremite fine que le masque detache du corps (queue, oreille, antenne,
        anse, cable, aile);
      - un seuil alpha dur a 0.5 effacait les bords fins ou semi-transparents.
    On ferme donc le masque pour rattacher ce qui ne tient qu'a quelques pixels,
    et on garde TOUTES les parties significatives (une queue = 1 a 3% du corps),
    en ne jetant que les vraies poussieres (filigrane, eclat de fond).
    """
    try:
        from rembg import remove as _rembg_remove
        import numpy as _np
        from PIL import Image as _Image
        rgba = _rembg_remove(img.convert("RGB"))
        a = _np.asarray(rgba)[:, :, 3].astype(_np.float32) / 255.0
        mask = a > 0.35
        if mask.sum() < 500:
            return img
        try:
            from scipy import ndimage as _ndi
            _r = max(2, int(round(0.006 * max(mask.shape))))
            _k = _np.ones((_r, _r), bool)
            closed = _ndi.binary_closing(mask, structure=_k)
            lab, n = _ndi.label(closed)
            if n > 1:
                sizes = _ndi.sum(closed, lab, range(1, n + 1))
                _big = float(sizes.max())
                _keep = [i + 1 for i, s in enumerate(sizes)
                         if float(s) >= max(0.015 * _big, 150.0)]
                mask = mask & _np.isin(lab, _keep)
        except Exception:  # noqa: BLE001
            pass
        cov = float(mask.mean())
        if not (0.02 < cov < 0.92):
            return img
        rgb = _np.asarray(img.convert("RGB")).astype(_np.float32)
        nonwhite = rgb.min(axis=2) < 235
        kept = float((mask & nonwhite).sum()) / max(float(nonwhite.sum()), 1.0)
        if kept < 0.75:
            return img
        out = _np.where(mask[..., None], rgb, 255.0).astype("uint8")
        return _Image.fromarray(out)
    except Exception:  # noqa: BLE001
        return img


def _character_visual_desc(name: str) -> tuple[str, bool]:
    """Ask the local LLM for a SHORT visual description of a named subject so we
    can (a) disambiguate the web search and (b) verify a candidate image actually
    shows THAT subject — even when the vision model doesn't recognize the name.
    The LLM knows Goldorak is a giant black/white/red robot; that description
    rejects the wrong 'Goldorak' anime-girl the raw search returns.

    Returns (description, is_real_person). A name shared by a real person AND a
    fictional/game avatar (e.g. a rapper with a famous Fortnite skin) made the LLM
    describe the SKIN instead of the human when asked generically for a
    "character/robot" — real photos of the actual person then failed every
    downstream check because they didn't match a hallucinated costume. Asking
    the LLM to name the domain FIRST forces it to pick one referent.
    """
    ow_summary = ""
    is_ow_real = False
    try:
        if str(REPO_ROOT) not in sys.path:
            sys.path.insert(0, str(REPO_ROOT))
        # Import mort retiré (21/11/2026) : `CANONICAL_CHARACTER_LORE` (descriptions par nom codées en dur) et
        # `_normalize` n'existent plus dans agi_core.prompt_intelligence ; leur import faisait échouer tout le bloc,
        # si bien que la recherche ouverte et le choix du modèle n'étaient jamais atteints.
        from agi_core.prompt_intelligence import _select_available_ollama_model
    except Exception as exc:  # noqa: BLE001 — sans sélecteur, le modèle de repli est dit
        _select_available_ollama_model = None  # type: ignore[assignment]
        print("PROGRESS:reference:choix du modèle de langage indisponible (%r) — modèle de repli" % (exc,), flush=True)
    # La recherche ouverte (Wikipédia, réseau) est indépendante du choix du modèle : sa panne ne doit pas le désarmer
    # (contre-preuve D6) ; elle est dite, et la description se fait sans contexte.
    try:
        from agi_core.prompt_intelligence import resolve_open_world_entity
        ow = resolve_open_world_entity(name or "")
        if ow and ow.get("summary_extract"):
            ow_summary = str(ow["summary_extract"])
            is_ow_real = ow.get("inferred_ontology") == "real_human_subject"
    except Exception as exc:  # noqa: BLE001
        print("PROGRESS:reference:recherche ouverte indisponible (%r) — description sans contexte web" % (exc,),
              flush=True)

    try:
        import urllib.request as _url
        model = os.environ.get("AURORA_MOTION_LLM", "")
        if not model and callable(_select_available_ollama_model):
            model, _ = _select_available_ollama_model()
        model = model or "qwen3-vl:8b"
        grounding = f"\nWikipedia context: {ow_summary}\n" if ow_summary else "\n"
        sys_msg = (
            "Describe the exact canonical physical appearance of the named subject (person, fictional character, cartoon, creature, or robot). "
            "Identify: is this a real living/historical human, or fictional? What is its species/body type, official colors, distinctive face, hair, snout, or outfit? "
            "Output STRICT JSON only: {\"is_real_person\": true|false, \"species\": \"...\", \"description\": \"...\"}"
        )
        raw_prompt = (
            f"<|im_start|>system\n{sys_msg}<|im_end|>\n"
            f"<|im_start|>user\nSubject: '{name}'{grounding}<|im_end|>\n"
            f"<|im_start|>assistant\n<think>\n\n</think>\n{{"
        )
        body = json.dumps({
            "model": model,
            "prompt": raw_prompt,
            "raw": True,
            "stream": False,
            "options": {"temperature": 0.1, "num_predict": 1024, "stop": ["<|im_end|>"]},
        }).encode()
        req = _url.Request("http://127.0.0.1:11434/api/generate", data=body,
                           headers={"Content-Type": "application/json"})
        with _url.urlopen(req, timeout=45) as r:
            out = "{" + json.loads(r.read().decode()).get("response", "").strip()
        a, b = out.find("{"), out.rfind("}")
        if a >= 0 and b > a:
            d = json.loads(out[a:b + 1])
            desc_val = d.get("description")
            if isinstance(desc_val, dict):
                desc = ", ".join(f"{k}: {v}" for k, v in desc_val.items() if isinstance(v, (str, int, float)))
            else:
                desc = str(desc_val or "").strip()
            species = str(d.get("species") or "").strip()
            if species and species.lower() not in desc.lower():
                desc = f"{species}, {desc}"
            return desc[:200], bool(d.get("is_real_person", is_ow_real))
    except Exception:  # noqa: BLE001
        pass
    if ow_summary:
        return ow_summary[:200], is_ow_real
    return "", False


def _reference_photo_ok(png_path: str, prompt: str, visual_desc: str = "") -> tuple[bool, str, str]:
    try:
        sys.path.insert(0, str(REPO_ROOT / "application" / "python-services"))
        from vlm_judge import ask_vlm
        _desc_clause = ("" if not visual_desc else
                        f" Le sujet demande ressemble a: '{visual_desc}'. Si l'image ne "
                        f"correspond PAS a cette description (mauvais personnage/objet), ok=false.")
        verdict = ask_vlm([png_path],
                          "Photo candidate comme reference pour une reconstruction 3D FIDELE de: '%s'. "
                          "Reponds ok=false (STRICT) si UN SEUL de ces defauts est present, car ils "
                          "degradent la reconstruction: "
                          "(1) le sujet est COUPE/RECADRE - une partie sort du cadre ou touche un bord "
                          "(il faut le sujet ENTIER avec une marge de fond sur les 4 cotes, y compris "
                          "le DESSOUS/l'arriere s'ils devraient etre visibles); "
                          "(2) un filigrane/watermark/logo/texte superpose (meme discret, ex 'Magnific', "
                          "'shutterstock', un site web); "
                          "(3) des GOUTTES d'eau/condensation/reflets brillants parasites (ils se "
                          "reconstruisent en relief/grumeaux); "
                          "(4) fond non neutre, eclairage colore artistique, ou plusieurs objets; "
                          "(10) l'image montre PLUSIEURS exemplaires du sujet: planche d'animation, "
                          "etapes numerotees d'un mouvement, grille de variantes, feuille de poses ou "
                          "vues multiples cote a cote — la reconstruction recopierait la planche "
                          "entiere (verifie le 13/11: six coffres pour un). Il faut UN seul exemplaire "
                          "par objet demande; "
                          "(5) ce n'est pas EXACTEMENT le sujet demande (variante/fan-art/autre modele); "
                          "(6) rendu ARTISTIQUE ou stylise: aquarelle, peinture, coups de pinceau, "
                          "ECLABOUSSURES/taches, croquis, esquisse, mosaique, sticker decoratif, "
                          "poster avec effets — il faut le rendu OFFICIEL ou photographique PROPRE "
                          "du sujet, jamais une oeuvre d'art derivee (verifie: une aquarelle "
                          "eclaboussee reconstruite = geometrie en miettes). Au MOINDRE doute sur "
                          "le style, ok=false; "
                          "(9) OMBRE PORTEE ou reflet au sol sous le sujet: elle est "
                          "reconstruite comme une MASSE NOIRE collee au modele "
                          "(verifie) — le sujet doit flotter sur un fond uni sans "
                          "ombre projetee, sinon ok=false; "
                          "(8) SILHOUETTE floue: le contour du sujet doit etre NET. "
                          "Une fourrure est acceptee et meme normale (loup, peluche) "
                          "tant que sa masse est lisible; ce qui est refuse, c'est un "
                          "contour perdu dans un halo de meches volantes, un flou de "
                          "bougé ou une profondeur de champ qui mange les bords "
                          "(la reconstruction en fait de la mousse); "
                          "(7) rendu PLAT sans volume: dessin anime en aplats de couleur avec "
                          "contours noirs (cel-shading, artwork 2D officiel de personnage) — la "
                          "reconstruction 3D a besoin d'ombres et de volume; un aplat 3/4 donne "
                          "un blob (verifie). Seul un rendu VOLUMETRIQUE (photo, rendu 3D, "
                          "figurine photographiee) convient; un artwork 2D plat -> ok=false "
                          "(la synthese produira la vue volumetrique). "
                          "Sinon ok=true. Indique aussi l'orientation vue: 'face' (sujet vu de face), "
                          "'trois_quarts' (de biais), 'dos' (arriere), 'profil' (cote)." % prompt
                          + _desc_clause,
                          schema_hint='{"ok": true|false, "raison": "...", '
                                      '"orientation": "face|trois_quarts|dos|profil"}',
                          timeout=90)
        if isinstance(verdict, dict) and "ok" in verdict:
            ori = str(verdict.get("orientation", "")).strip().lower()
            if ori not in ("face", "trois_quarts", "dos", "profil"):
                ori = "inconnu"
            return bool(verdict["ok"]), str(verdict.get("raison", "")), ori
    except Exception:  # noqa: BLE001
        pass
    # POLARITE: refuser quand on ne peut pas juger. Accepter par defaut a
    # laisse passer une aquarelle eclaboussee qui a ruine la reconstruction
    # entiere; le repli synthese FLUX vaut toujours mieux qu'une reference
    # non jugee.
    return False, "vlm indisponible: refus par prudence", "inconnu"


def _research_additional_view(front_photo: str, view_label: str, prompt: str,
                               output_dir: Path, run_id: str,
                               log=lambda *a: None) -> str | None:
    """Cherche UNE vue supplementaire (dos/cote) du MEME sujet que front_photo
    sur le web, quand l'utilisateur n'a fourni qu'une photo.

    Retire le 30/07 car non valide: le dos venait du web par simple mot-cle
    texte (parfois un autre sujet) et les cotes etaient invente en FLUX
    img2img depuis la meme photo (ailes perdues, queue-patte). Ici chaque
    candidat est verifie PAR VLM (meme sujet demande) ET par comparaison
    directe avec la photo de l'utilisateur (_same_product) — les deux gates
    deja fiables sur la recherche de reference frontale. Sans correspondance
    validee, retourne None et l'appelant garde son repli existant
    (MV-Adapter / mono-vue), rien n'est degrade."""
    script = REPO_ROOT / "application" / "python-services" / "reference_visual_search.py"
    if not script.is_file():
        return None
    try:
        _ident = None
        try:
            from faithful_scene_prompt import _detect_identity as _det_id
            _ident = _det_id(prompt)
        except Exception:  # noqa: BLE001
            _ident = None
        _nm = (_ident or {}).get("name") or prompt
        view_word = "back view" if view_label == "back" else "side profile"
        queries = [f"{_nm} {view_word} photo", f"{_nm} {view_word}"]
        import io as _io2, base64 as _b64_2
        from PIL import Image as _Image2
        seen_urls: set[str] = set()
        for query in queries:
            log(f"PROGRESS:reference:recherche vue {view_label} sur le web: \"{query[:60]}\"")
            try:
                p = subprocess.run([sys.executable, str(script), "--query", query, "--limit", "6"],
                                   capture_output=True, text=True, timeout=70)
                line = next((l for l in reversed((p.stdout or "").splitlines()) if l.strip().startswith("{")), "")
                cands = (json.loads(line).get("candidates") if line else None) or []
            except Exception:  # noqa: BLE001
                continue
            for c in cands:
                url = c.get("imageUrl")
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                try:
                    d = subprocess.run([sys.executable, str(script), "--download-url", url],
                                       capture_output=True, text=True, timeout=45)
                    dl = next((l for l in reversed((d.stdout or "").splitlines()) if l.strip().startswith("{")), "")
                    dj = json.loads(dl) if dl else {}
                    if not dj.get("ok") or not dj.get("base64"):
                        continue
                    img = _Image2.open(_io2.BytesIO(_b64_2.b64decode(dj["base64"]))).convert("RGB")
                    if min(img.size) < 400:
                        continue
                    cand_path = output_dir / f"{run_id}_{view_label}_web_candidate.png"
                    img.save(cand_path)
                    ok_photo, why, _ = _reference_photo_ok(str(cand_path), prompt)
                    if not ok_photo:
                        log(f"PROGRESS:reference:vue {view_label} web rejetee ({why[:60]})")
                        cand_path.unlink(missing_ok=True)
                        continue
                    if not _same_product(front_photo, str(cand_path), prompt):
                        log(f"PROGRESS:reference:vue {view_label} web ecartee "
                            "(sujet different de votre photo)")
                        cand_path.unlink(missing_ok=True)
                        continue
                    log(f"PROGRESS:reference:vue {view_label} trouvee sur le web "
                        "et validee contre votre photo")
                    return str(cand_path)
                except Exception:  # noqa: BLE001
                    continue
    except Exception:  # noqa: BLE001
        pass
    return None


def _same_product(path_a: str, path_b: str, prompt: str) -> bool:
    """Porte a DEUX etages. Mesure (repetee, meme apres renforcement du
    prompt): un humain qui saute, vu de dos, valide comme "meme sujet" qu'un
    chat aile bleu — PIRE, la MEME image envoyee deux fois recoit deux
    categories differentes du VLM ("humain" puis "animal_reel", verifie sur
    qwen3-vl:8b ET :30b). La comparaison multi-images d'un VLM local n'est
    PAS fiable ici, quelle que soit la taille du modele: on verifie D'ABORD
    au CHIFFRE (cosinus CLIP, deja utilise comme porte de coherence ailleurs
    dans ce fichier — jamais confus entre deux images), puis on exige une
    MAJORITE (2/3) sur la comparaison VLM fine comme second avis, jamais un
    seul appel."""
    try:
        import subprocess as _sp_prod
        _sim_r = _sp_prod.run(
            [sys.executable, str(Path(__file__).parent / "auto_tag_images.py"),
             "--similarity-ref", path_a, "--images", path_b],
            capture_output=True, text=True, timeout=90)
        for _l in reversed((_sim_r.stdout or "").splitlines()):
            if _l.strip().startswith("{"):
                _sj = json.loads(_l)
                if _sj.get("ok") and _sj.get("cosinus"):
                    _cos = float(_sj["cosinus"][0])
                    if _cos < float(os.environ.get("AURORA_SAME_PRODUCT_COS", "0.75")):
                        return False
                break
    except Exception:  # noqa: BLE001
        pass
    try:
        from vlm_judge import ask_vlm
        votes = []
        for _ in range(3):
            try:
                verdict = ask_vlm([path_a, path_b],
                                  "Image 1 = photo de l'utilisateur (verite "
                                  "terrain). Image 2 = candidat trouve sur "
                                  "le web pour: '%s'. Ces deux images "
                                  "montrent-elles EXACTEMENT le meme sujet "
                                  "(meme espece/type d'objet, memes "
                                  "attributs visibles — silhouette, "
                                  "couleurs, ailes/membres/formes) ? "
                                  "Reponds false SANS HESITER si l'image 2 "
                                  "montre un sujet different (autre espece, "
                                  "des personnes au lieu d'un personnage/"
                                  "objet, une scene sans rapport, un "
                                  "filigrane/watermark qui couvre l'image) "
                                  "— au moindre doute, false." % prompt,
                                  schema_hint='{"meme_produit": true|false, '
                                              '"raison": "..."}',
                                  timeout=90)
                if isinstance(verdict, dict) and "meme_produit" in verdict:
                    votes.append(bool(verdict["meme_produit"]))
            except Exception:  # noqa: BLE001
                continue
        if len(votes) >= 2:
            return sum(votes) * 2 > len(votes)
    except Exception:  # noqa: BLE001
        pass
    # POLARITE (meme doctrine que _reference_photo_ok juste au-dessus):
    # refuser quand on ne peut pas juger. L'ancien "return True" par defaut
    # a laisse passer un candidat SANS RAPPORT (photo stock de personnes,
    # watermark BIGSTOCK partout) sous charge GPU (timeout probable du VLM
    # pendant un pipeline concurrent) -> injecte tel quel dans TRELLIS comme
    # "vue de dos validee", geometrie detruite. Un candidat non juge doit
    # etre rejete, jamais accepte par defaut.
    return False


def _research_real_reference(prompt: str, out_path, log=lambda *a: None) -> bool:
    """Cherche sur le web une VRAIE photo du sujet et la telecharge -> out_path.
    Utilise reference_visual_search.py (DuckDuckGo/Bing). Best-effort: False si rien d'exploitable."""
    script = REPO_ROOT / "application" / "python-services" / "reference_visual_search.py"
    if not script.is_file():
        return False
    try:
        # Subject-aware queries. A named character (Goldorak, Natsu...) needs
        # official art / a character reference sheet / turnaround (front+back+side
        # of the CANONICAL character), NOT a "product photo" (which returns fan-art
        # or nothing). A generic object needs the WHOLE object isolated (fixes the
        # cropped top-down apple whose bottom came out empty). Products keep the
        # product-photo queries.
        _ident = None
        try:
            from faithful_scene_prompt import _detect_identity as _det_id
            _ident = _det_id(prompt)
        except Exception:  # noqa: BLE001
            pass
        _nm = (_ident or {}).get("name") or prompt
        _is_product = bool(_REAL_BRAND_RE.search(prompt)) if "_REAL_BRAND_RE" in globals() else False
        _is_char = bool(_ident and _ident.get("basis") == "named_identity" and not _is_product)
        # LLM visual description disambiguates the search AND lets the VLM reject a
        # wrong candidate (the raw 'Goldorak' search returns an anime girl; the
        # description 'giant black/white/red robot' rejects it).
        _char_desc, _is_real_person = _character_visual_desc(_nm) if _is_char else ("", False)
        if _char_desc:
            log(f"PROGRESS:reference:description LLM du personnage: \"{_char_desc[:80]}\"")
        # On cherche EN PREMIER les images a fond transparent: le sujet y est
        # deja detoure proprement (entier, queue et extremites comprises), ce
        # qu'aucun detourage automatique ne garantit.
        if _is_char and _is_real_person:
            # Une VRAIE personne n'a pas d'"art officiel"/planche de reference —
            # ces requetes ramenent du fan-art/jeu video (constate: Travis Scott ->
            # skin Fortnite). On cherche des vraies photos deja detourees/isolees.
            front_queries = [
                f"{_nm} png transparent background isolated cutout",
                f"{_nm} portrait photo white background studio",
                f"{_nm} headshot transparent background",
                f"{_nm} photo",
            ]
        elif _is_char:
            _dq = (" " + _char_desc) if _char_desc else ""
            front_queries = [
                f"{_nm}{_dq} official art full body png transparent background",
                f"{_nm}{_dq} official art full body front view white background",
                f"{_nm} character reference sheet turnaround{_dq}",
                f"{_nm}{_dq} front view",
            ]
        elif _is_product:
            front_queries = [
                f"{prompt} png transparent background product cutout",
                f"{prompt} product photo high resolution white background",
            ]
        else:
            front_queries = [
                f"{prompt} png transparent background isolated cutout",
                f"{prompt} whole object isolated on white background high resolution photo",
                f"{prompt} full product photo studio white background",
            ]
        if _re_mod.search(r"\b(led|rgb|argb|lumineux|neon|strimer|lightstrip)\b", prompt, _re_mod.I):
            front_queries.insert(0, f"{prompt} product photo unlit powered off white leds")
        query_specs = [(q, 2) for q in front_queries]
        if _is_char and _is_real_person:
            query_specs.append((f"{_nm} portrait side profile photo", 1))
        elif _is_char:
            query_specs.append((f"{_nm} character reference sheet back view", 1))
            query_specs.append((f"{_nm} official art side profile", 1))
        else:
            query_specs.append((f"{prompt} back rear view isolated white background", 1))

        def _fetch_cands(query):
            p = subprocess.run([sys.executable, str(script), "--query", query, "--limit", "8"],
                               capture_output=True, text=True, timeout=70)
            line = next((l for l in reversed((p.stdout or "").splitlines()) if l.strip().startswith("{")), "")
            return (json.loads(line).get("candidates") if line else None) or []
        import io as _io, base64 as _b64
        import tempfile as _tmpmod
        from PIL import Image as _Image
        seen_urls = set()
        base = str(out_path)
        stem = base[:-4] if base.lower().endswith(".png") else base
        for _old_v in range(2, 9):
            try:
                os.remove(f"{stem}_v{_old_v}.png")
            except OSError:
                pass
        slots = {"face": None, "dos": None, "extra": None}
        for query, _quota in query_specs:
            if slots["face"] and slots["dos"]:
                break
            log(f"PROGRESS:reference:recherche web: \"{query[:80]}\"")
            _cands = _fetch_cands(query)
            # LA DEFINITION DE LA REFERENCE EST LE PLAFOND DE TOUTE LA CHAINE.
            # Les candidats arrivaient dans l'ordre du moteur de recherche: on
            # retenait la premiere acceptable, souvent une vignette (constate:
            # une face de 500x500 -> MV-Adapter delire -> mesh rate). On essaie
            # desormais les plus definies d'abord, sans changer le seuil bas
            # (mieux vaut une petite image juste que pas d'image du tout).
            def _area(c):
                try:
                    return int(c.get("width") or 0) * int(c.get("height") or 0)
                except Exception:  # noqa: BLE001
                    return 0
            if any(_area(c) for c in _cands):
                _cands = sorted(_cands, key=_area, reverse=True)
            _cands = _cands[:8]
            log(f"PROGRESS:reference:{len(_cands)} candidate(s) trouvee(s)")
            for c in _cands:
                if slots["face"] and slots["dos"] and slots["extra"]:
                    break
                url = c.get("imageUrl")
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                try:
                    d = subprocess.run([sys.executable, str(script), "--download-url", url],
                                       capture_output=True, text=True, timeout=45)
                    dl = next((l for l in reversed((d.stdout or "").splitlines()) if l.strip().startswith("{")), "")
                    dj = json.loads(dl) if dl else {}
                    if not dj.get("ok") or not dj.get("base64"):
                        continue
                    img = _Image.open(_io.BytesIO(_b64.b64decode(dj["base64"])))
                    # FOND TRANSPARENT D'ORIGINE = decoupe deja faite a la main,
                    # la meilleure source qui soit: aucun detourage automatique
                    # ne fera mieux et ne risquera d'amputer une extremite.
                    _orig_cutout = False
                    if img.mode != "RGB":
                        img = img.convert("RGBA")
                        _al = img.split()[3]
                        _px = float(img.size[0] * img.size[1]) or 1.0
                        _orig_cutout = (sum(_al.histogram()[:16]) / _px) > 0.05
                        _bg = _Image.new("RGB", img.size, (255, 255, 255))
                        _bg.paste(img, mask=_al)
                        img = _bg
                    if min(img.size) < 480:
                        log(f"PROGRESS:reference:photo ignoree (resolution {img.size[0]}x{img.size[1]} < 480)")
                        continue
                    # PORTE DE BORDS PROGRAMMATIQUE (26/07): le VLM laisse
                    # passer des sujets en scene (rue en bokeh validee -> decor
                    # reconstruit DANS le modele, "sujet eclate"). Une
                    # reference de reconstruction a un fond uni: bords sales
                    # -> rejet deterministe, aucune opinion.
                    try:
                        import numpy as _np_b
                        _ab = _np_b.asarray(img.convert("RGB")).astype(_np_b.float32)
                        _mb = _ab.min(axis=2) < 235
                        _bords = _np_b.concatenate(
                            [_mb[0, :], _mb[-1, :], _mb[:, 0], _mb[:, -1]])
                        if float(_bords.mean()) > 0.10:
                            log("PROGRESS:reference:photo ignoree (fond charge: "
                                "%d%% des bords non blancs)" % int(100 * _bords.mean()))
                            continue
                    except Exception:  # noqa: BLE001
                        pass
                    cand = _tmpmod.mktemp(suffix=".png")
                    if _orig_cutout:
                        log("PROGRESS:reference:fond transparent d'origine — decoupe conservee telle quelle")
                    else:
                        img = _clean_product_photo(img)
                    img.save(cand)
                    ok_photo, why, ori = _reference_photo_ok(cand, prompt, visual_desc=_char_desc)
                    if not ok_photo:
                        log(f"PROGRESS:reference:photo rejetee par l'IA ({why[:60]})")
                        os.remove(cand)
                        continue
                    slot = None
                    if ori in ("face", "trois_quarts") and not slots["face"]:
                        if ori == "trois_quarts" and min(img.size) < 640:
                            pass
                        else:
                            slot = "face"
                    elif ori == "dos" and not slots["dos"]:
                        slot = "dos"
                    elif not slots["extra"] and ori != "inconnu":
                        slot = "extra"
                    if slot is None:
                        os.remove(cand)
                        continue
                    slots[slot] = cand
                    log(f"PROGRESS:reference:photo {slot} VALIDEE — orientation {ori}, {img.size[0]}x{img.size[1]}, source {url.split('/')[2] if '//' in url else url[:40]}")
                except Exception:  # noqa: BLE001
                    continue
        if not slots["face"]:
            for k in ("dos", "extra"):
                if slots[k]:
                    os.remove(slots[k])
            log("PROGRESS:reference:aucune photo de FACE trouvee -> repli synthese")
            return False
        for k in ("dos", "extra"):
            if slots[k] and not _same_product(slots["face"], slots[k], prompt):
                log(f"PROGRESS:reference:photo {k} ecartee (produit different de la face)")
                os.remove(slots[k])
                slots[k] = None
        log("PROGRESS:reference:selection finale: face" + (" + dos" if slots["dos"] else "") + (" + vue extra" if slots["extra"] else ""))
        import shutil as _sh
        if os.path.dirname(base):
            os.makedirs(os.path.dirname(base), exist_ok=True)
        _sh.move(slots["face"], base)
        vi = 2
        for k in ("dos", "extra"):
            if slots[k]:
                _sh.move(slots[k], f"{stem}_v{vi}.png")
                vi += 1
        return True
    except Exception as _rre:  # noqa: BLE001
        log(f"PROGRESS:reference:erreur copie reference: {_rre!r}")
        return False
    return False


def _emission_demandee(*textes: str) -> tuple[bool, str]:
    """La demande reclame-t-elle des surfaces qui EMETTENT de la lumiere ?

    Rend (oui/non, teintes nommees separees par des virgules pour
    emissive_synth). C'est du vocabulaire de langue, pas une liste de sujets:
    un ecran allume, une enseigne neon, des phares, une lampe ou un ventilateur
    RGB passent tous par les memes mots. Le SUJET n'est jamais devine ici —
    c'est la texture qui decidera de ce qui brille reellement.
    """
    import re as _re_em
    texte = " ".join(t for t in textes if t).lower()
    if not texte:
        return False, ""
    # accents retires: "allumé"/"allume", "éclairé"/"eclaire" s'ecrivent des deux
    # facons dans les demandes reelles.
    for _a, _b in (("é", "e"), ("è", "e"), ("ê", "e"), ("à", "a"), ("û", "u")):
        texte = texte.replace(_a, _b)
    _MOTS_EMISSION = (
        r"neon|led\b|leds\b|allum|eclair|retroeclair|retro-eclair|luminescen|"
        r"lumineu|luminos|incandescen|fluorescen|phosphorescen|rougeoy|"
        r"backlit|glow|glowing|lit\b|illuminat|emissive|emitting|"
        r"ecran.{0,12}(allum|actif|on\b)|screen.{0,12}(on\b|lit\b|display)"
    )
    if not _re_em.search(_MOTS_EMISSION, texte):
        return False, ""
    # teintes nommees a proximite: emissive_synth connait des noms anglais.
    _COULEURS = {
        "vert": "green", "verte": "green", "green": "green",
        "cyan": "cyan", "turquoise": "cyan",
        "bleu": "blue", "bleue": "blue", "blue": "blue",
        "rouge": "red", "red": "red",
        "orange": "orange",
        "jaune": "yellow", "yellow": "yellow",
        "violet": "violet", "violette": "violet", "purple": "purple",
        "magenta": "magenta", "rose": "pink", "pink": "pink",
        "blanc": "white", "blanche": "white", "white": "white",
    }
    trouvees = []
    for mot, nom in _COULEURS.items():
        if _re_em.search(r"\b%s\b" % _re_em.escape(mot), texte) and nom not in trouvees:
            trouvees.append(nom)
    # Un ecran allume rend surtout du BLANC: on garde le blanc disponible pour
    # ne pas eteindre un tableau de bord clair. Mais cette regle ne vaut que
    # pour l'objet LUI-MEME: en la jugeant sur la demande entiere, le mot
    # "ecran" de la scene ajoutait le blanc au clavier et a la souris, et le
    # masque happait alors toutes leurs surfaces claires (mesure: 32,9% du
    # clavier, 15,6% de la souris — un retroeclairage ne couvre pas un tiers
    # d'un clavier). Les COULEURS nommees restent lues sur toute la demande
    # (la teinte des neons est une propriete de la scene), le blanc non.
    _texte_objet = (textes[0] or "").lower() if textes else ""
    for _a, _b in (("é", "e"), ("è", "e"), ("ê", "e"), ("à", "a"), ("û", "u")):
        _texte_objet = _texte_objet.replace(_a, _b)
    if trouvees and "white" not in trouvees and _re_em.search(
            r"ecran|screen|afficheur|dashboard|tableau de bord|moniteur",
            _texte_objet):
        trouvees.append("white")
    return True, ",".join(trouvees)


# Lecture de la demande par run : les relances internes de run_pipeline reçoivent déjà le sujet
# séparé, elles doivent retrouver le mouvement lu dans la demande d'origine.
_LECTURES_DEMANDE: dict[str, dict] = {}

# Champs du contrat de lecture recopiés dans l'étape d'audit `lecture_demande`. Les cinq derniers portent ce dont
# dépendent l'échelle, le tri de visibilité et la cible d'export (mesuré le 21/11/2026 : deux échelles perdues sans
# trace, faute de les voir dans l'audit ou au journal).
CHAMPS_AUDIT_LECTURE = ("source", "demande", "sujet", "sujet_en", "mouvement", "exemplaires", "corps_articule",
                        "raison", "usages", "cote_m", "taille_usuelle_m", "voit_au_travers", "style", "pieces")


def decider_tri_visibilite(lecture: dict | None, interrupteur: str | None = None) -> dict:
    """Le générateur doit-il ne garder que la paroi vue de l'extérieur (`AURORA_PAROI_EXTERIEURE=1`) ?

    Mesuré le 21/11/2026 (`paroi_exterieure`) : 19 à 40 % seulement des triangles livrés se voient de l'extérieur.
    Le tri n'est demandé que si la lecture dit le sujet OPAQUE (`voit_au_travers.present is False` : rien dont on
    voie l'intérieur à travers ; inconnu ne vaut pas opaque, un contenu visible effacé ne se rattrape pas) ET si
    l'interrupteur `AURORA_TRI_VISIBILITE` vaut « 1 », son défaut depuis le 06/12/2026. Origine de ce défaut :
    jugement des deux lois en 1536_cascade (même référence, graine 1, code 3c600a8, générées sur l'A100, jugées par
    `juge_3d.envers` et `juge_3d.verdict`, application/output/3d/juge/paroi/20261206/deux_lois_a100/) — avec le tri,
    l'aire vue par l'envers tombe de 20,07 % à 0,21 % (remaillé) et de 5,92 % à 0,39 % (sans remaillage), l'écart
    de relief à la référence de 28,6° à 5,5° et de 12,1° à 6,3°, l'intérieur visible de 0,22 % à 0,034 % et de
    0,88 % à 0,029 %, la courbe d'auto-intersection de 152 à 7,1 ; recouvrement inchangé (0,957 contre 0,959). La
    réparation du pipeline (`faces_retournees`) ne rattrape que la couleur du natif, pas sa géométrie.
    « 0 » reste l'interrupteur de retour à l'export sans tri.
    Rend {"demande": bool, "raison": str, "interrupteur": str, "voit_au_travers": bool | None}.
    """
    inter = str(os.environ.get("AURORA_TRI_VISIBILITE", "1") if interrupteur is None else interrupteur).strip()
    lue = isinstance(lecture, dict) and lecture.get("source") == "llm"
    vat = (lecture or {}).get("voit_au_travers") if lue else None
    present = vat.get("present") if isinstance(vat, dict) else None
    base = {"interrupteur": inter, "voit_au_travers": present}
    if not lue:
        return {**base, "demande": False, "raison": "aucune lecture valide de la demande : opacité du sujet inconnue"}
    if present is True:
        return {**base, "demande": False, "raison": "le sujet laisse voir au travers (%s) : rien n'est retiré comme "
                "caché" % (vat.get("justification") or "lecture de la demande")}
    if present is not False:
        return {**base, "demande": False, "raison": "la lecture ne dit pas si l'on voit au travers du sujet : opacité "
                "inconnue, rien n'est retiré"}
    if inter != "1":
        return {**base, "demande": False, "raison": "sujet opaque, mais AURORA_TRI_VISIBILITE vaut « %s » (le défaut 1, "
                "mesuré le 06/12/2026, est coupé)" % inter}
    return {**base, "demande": True, "raison": "sujet opaque (rien dont on voie l'intérieur à travers) et "
            "AURORA_TRI_VISIBILITE=1 : seule la paroi vue de l'extérieur est gardée"}


def cible_triangles_usage(lecture: dict | None) -> dict | None:
    """Cible de triangles de l'export quand la demande dit l'usage « jeu » ; None sans cet usage (rien ne change).

    La cible n'est pas recopiée : c'est le seuil EFFECTIF du contrôle `jeu.triangles` du juge mesuré (base du
    registre `juge_3d.controles`, resserrée par le cliquet `juge_3d.seuils` s'il l'a été), lu au moment du run.
    Le générateur l'applique par AURORA_TRELLIS2_DECIMATION (`aurora_trellis_wrapper.py`, decimation_target).
    Rend {"usage", "cle", "cible", "origine"} ou, si le registre est illisible, {"usage", "cle", "cible": None,
    "motif"} : une cible qu'on ne peut pas lire est dite, jamais devinée.
    """
    usages = (lecture or {}).get("usages") if isinstance(lecture, dict) else None
    if not any(isinstance(u, dict) and u.get("usage") == "jeu" for u in usages or []):
        return None
    cle = "jeu.triangles"
    try:
        from juge_3d import controles as _controles_juge  # noqa: F401 — inscrit les seuils au registre
        from juge_3d import seuils as _seuils_juge
        cible = int(_seuils_juge.valeur(cle))
        origine = _seuils_juge.BASE[cle][2]
    except Exception as exc:  # noqa: BLE001
        return {"usage": "jeu", "cle": cle, "cible": None,
                "motif": "seuil %s illisible au registre du juge (%r) : cible d'export inchangée" % (cle, exc)}
    return {"usage": "jeu", "cle": cle, "cible": cible, "origine": origine}


# USAGES SERVIS PAR LA LIVRAISON (28/11/2026). Banc de nuit du 28/11 : la lanterne et le personnage riggé, demandés
# sans usage dit, sont livrés à 560 280 et 626 110 triangles ; le banc les juge « prêts pour un moteur de jeu »
# (plafond 135 000) et les refuse. Sans usage dit, la cible n'existait pas : le générateur exportait à son plafond
# par défaut et rien, en aval, ne ramenait le fichier livré au budget d'un usage. Décision de Juan du 20/11/2026 :
# un modèle sert les quatre usages (affichage web, moteurs de jeu, impression 3D, film). Loi : les usages servis
# sont ceux que la demande dit, sinon les quatre ; dès que le jeu est servi, chaque fichier livré tient son budget
# (`budget_d_usage`), quel que soit le chemin qui l'a produit. Un usage DIT qui a sa propre densité (film,
# impression) garde un exemplaire dense du fichier, à côté (`<nom>_dense.glb`).
USAGES_PAR_DEFAUT = ("web", "jeu", "impression", "film")
USAGES_A_DENSITE_PROPRE = ("film", "impression")


def usages_servis(lecture: dict | None) -> dict:
    """{"usages": [noms], "dits": bool} : les usages que la demande dit, sinon les quatre usages par défaut."""
    usages = (lecture or {}).get("usages") if isinstance(lecture, dict) else None
    dits = [u.get("usage") if isinstance(u, dict) else u for u in usages or []]
    dits = [u for u in dict.fromkeys(dits) if isinstance(u, str) and u]
    return {"usages": dits, "dits": True} if dits else {"usages": list(USAGES_PAR_DEFAUT), "dits": False}


def usages_a_densite_propre(lecture: dict | None) -> list:
    """Usages DITS par la demande qui gardent leur propre densité à côté du fichier du jeu (film, impression)."""
    servis = usages_servis(lecture)
    return [u for u in servis["usages"] if servis["dits"] and u in USAGES_A_DENSITE_PROPRE]


def _personnages_a_cote(fichiers: dict, personnages=None) -> dict:
    """Fichiers des personnages livrés à part (`_livrer_personnages`) : ceux qu'il a rendus, et ceux que l'arborescence
    de la livraison porte à côté des fichiers livrés (`modele/personnages/`, `mouvement/personnages/`). Clé : le
    chemin relatif à la racine du run. Un exemplaire dense gardé pour un usage dit n'en fait pas partie."""
    vus: dict = {}
    for p in personnages or []:
        for k in ("glb", "rigged_glb"):
            if isinstance(p, dict) and p.get(k) and Path(str(p[k])).is_file():
                vus[Path(str(p[k])).resolve()] = Path(str(p[k]))
    for chemin in fichiers.values():
        if not chemin:
            continue
        dossier = Path(str(chemin)).parent / DOSSIER_DES_PERSONNAGES
        if dossier.is_dir():
            for glb in sorted(dossier.glob("*.glb")):
                if not glb.stem.endswith(("_dense", "_jeu")):
                    vus.setdefault(glb.resolve(), glb)
    rendus = {}
    for chemin in vus.values():
        cle = "%s/%s/%s" % (chemin.parent.parent.name, chemin.parent.name, chemin.name)
        rendus[cle] = chemin
    return rendus


def _tenir_les_usages(livraison: dict | None, statique, anime, lecture: dict | None, audit: list, *,
                      piece_de_scene: bool = False, personnages=None, cles: tuple | None = None) -> None:
    """Chaque fichier livré tient le budget de triangles des usages servis (loi ci-dessus, `budget_d_usage`).

    « Chaque fichier livré » : les fichiers de la livraison (`FICHIERS_LIVRES_A_POSER`) et les personnages livrés à
    part à côté d'eux (contre-épreuve B2 du 28/11 : quatre copies par personnage restaient à la densité d'export).
    `cles` restreint l'étape à ces clés de la livraison : un fichier écrit APRÈS le cœur (matières composées,
    contre-épreuve B1) repasse par la même loi sans que les autres soient recomptés."""
    servis = usages_servis(lecture)
    etape: dict = {"stage": "budget_usage", "usages": servis["usages"], "usages_dits": servis["dits"]}
    if cles:
        etape["portee"] = list(cles)
    if piece_de_scene:
        audit.append({**etape, "ok": True, "skipped": True,
                      "motif": "pièce d'une scène composée : le budget porte sur la scène que compose l'orchestrateur"})
        return
    if "jeu" not in servis["usages"]:
        audit.append({**etape, "ok": True, "skipped": True,
                      "motif": "aucun usage servi n'a de budget de triangles (%s)" % ", ".join(servis["usages"])})
        return
    cible = cible_triangles_usage({"usages": [{"usage": "jeu"}]}) or {}
    etape.update({"cle": cible.get("cle"), "budget": cible.get("cible"), "origine": cible.get("origine")})
    if not cible.get("cible"):
        audit.append({**etape, "ok": False, "motif": cible.get("motif") or "budget du jeu illisible"})
        return
    try:
        import budget_d_usage
    except Exception as exc:  # noqa: BLE001
        audit.append({**etape, "ok": False, "error": "module budget_d_usage illisible : %r" % (exc,)})
        return
    denses = usages_a_densite_propre(lecture)
    jeu_implicite = not servis["dits"] and os.environ.get("AURORA_NATIVE_PRECISION") == "1"
    rapports: dict = {}
    if cles:
        fichiers = {cle: (livraison or {}).get(cle) for cle in cles}
        a_cote = {}
    else:
        fichiers = _fichiers_livres(livraison, statique, anime)
        a_cote = _personnages_a_cote(fichiers, personnages)
    for cle, chemin in {**fichiers, **a_cote}.items():
        if not chemin or not Path(str(chemin)).is_file():
            continue
        chemin = Path(str(chemin))
        try:
            cible_jeu = chemin
            if (denses or jeu_implicite) and budget_d_usage.compter(chemin)["triangles_dessines"] > int(cible["cible"]):
                if jeu_implicite:
                    cible_jeu = chemin.with_name(chemin.stem + "_jeu.glb")
                    shutil.copy2(chemin, cible_jeu)
                else:
                    dense = chemin.with_name(chemin.stem + "_dense.glb")
                    shutil.copy2(chemin, dense)
                    if isinstance(livraison, dict) and cle in fichiers:
                        livraison[cle + "_dense"] = str(dense)
                    rapports.setdefault(cle, {})["dense"] = {"fichier": str(dense), "usages": denses}
            r = budget_d_usage.tenir(cible_jeu, int(cible["cible"]),
                                     dire=lambda m: print("PROGRESS:livraison:%s" % m, flush=True))
            if cible_jeu != chemin:
                rapports.setdefault(cle, {})["fichier_jeu"] = str(cible_jeu)
                if r.get("atteint") and isinstance(livraison, dict) and cle in fichiers:
                    livraison[cle + "_jeu"] = str(cible_jeu)
        except Exception as exc:  # noqa: BLE001 — une panne est dite, le juge mesurera le fichier tel quel
            r = {"atteint": False, "motif": "panne de la réduction : %r" % (exc,)}
        rapports.setdefault(cle, {}).update({k: r.get(k) for k in (
            "triangles_avant", "triangles_apres", "atteint", "palier", "modifie", "motif", "duree_s")})
    audit.append({**etape, "ok": bool(rapports) and all(r.get("atteint") for r in rapports.values()),
                  "fichiers": rapports, **({} if rapports else {"motif": "aucun fichier livré trouvé"})})


def _rattacher_les_pieces(livraison: dict | None, statique, anime, audit: list, *, sujet_unique: bool,
                          piece_de_scene: bool = False) -> None:
    """Un sujet d'un seul tenant ne flotte pas en morceaux : chaque pièce détachée de peu est rattachée au corps
    (`fragments_flottants.rattacher`), sur chaque fichier livré. Plusieurs sujets, une scène ou un assemblage ont
    des pièces légitimement séparées : rien n'y est déplacé."""
    etape: dict = {"stage": "rattacher_pieces"}
    if piece_de_scene or not sujet_unique:
        audit.append({**etape, "ok": True, "skipped": True,
                      "motif": "pièce de scène" if piece_de_scene else "plusieurs sujets : pièces séparées admises"})
        return
    try:
        import fragments_flottants
    except Exception as exc:  # noqa: BLE001
        audit.append({**etape, "ok": False, "error": "module fragments_flottants illisible : %r" % (exc,)})
        return
    rapports: dict = {}
    fichiers = dict(_fichiers_livres(livraison, statique, anime))
    # l'exemplaire dense gardé pour un usage dit (film, impression) est le même sujet : mêmes pièces rattachées
    fichiers.update({cle: chemin for cle, chemin in (livraison or {}).items()
                     if isinstance(cle, str) and cle.endswith("_dense")})
    for cle, chemin in fichiers.items():
        if not chemin or not Path(str(chemin)).is_file():
            continue
        try:
            r = fragments_flottants.rattacher(chemin)
        except Exception as exc:  # noqa: BLE001
            r = {"modifie": False, "erreur": "panne du rattachement : %r" % (exc,)}
        rapports[cle] = {k: r.get(k) for k in ("modifie", "fragments_flottants", "inclusions", "grappes_rattachees",
                                                "fragments_flottants_apres", "motif", "erreur", "grappes")}
        if r.get("modifie"):
            print("PROGRESS:livraison:%s — %d grappe(s) de pièces rattachée(s) au corps" % (
                Path(str(chemin)).name, int(r.get("grappes_rattachees") or 0)), flush=True)
    audit.append({**etape, "ok": not any(r.get("erreur") for r in rapports.values()), "fichiers": rapports})


# MARQUE D'UNE PIÈCE DE SCÈNE (27/11/2026). `--no-scene` (allow_scene=False) ne dit QUE « ne relance pas
# l'orchestrateur de scène » : l'interface le pose pour tout sujet isolé (ModelView.tsx, referenceFraming
# 'isolated_subject'), l'orchestrateur pour chacune de ses pièces. Lire « pièce de scène » dans allow_scene=False
# privait de cote et de sol tout objet demandé seul (contre-preuve D1). La marque est posée par le pipeline autour
# de son appel à `scene_orchestrator.orchestrate_scene` : elle passe aux pièces, qu'elles tournent en sous-processus
# (environnement hérité) ou dans ce processus, et elle est retirée au retour.
MARQUE_PIECE_DE_SCENE = "AURORA_PIECE_DE_SCENE"


def _est_piece_de_scene() -> bool:
    """Vrai seulement pour un appel lancé par l'orchestrateur de scène du pipeline (marque `MARQUE_PIECE_DE_SCENE`)."""
    return os.environ.get(MARQUE_PIECE_DE_SCENE) == "1"


def _orchestrer_la_scene(orchestrate_scene, prompt: str, run_id: str, output_dir: Path) -> dict:
    """Appelle l'orchestrateur de scène avec la marque de pièce posée pour ses pièces, puis la rend à son état."""
    avant = os.environ.get(MARQUE_PIECE_DE_SCENE)
    os.environ[MARQUE_PIECE_DE_SCENE] = "1"
    try:
        return orchestrate_scene(prompt, run_id, output_dir)
    finally:
        if avant is None:
            os.environ.pop(MARQUE_PIECE_DE_SCENE, None)
        else:
            os.environ[MARQUE_PIECE_DE_SCENE] = avant


def _racine_du_run(output_dir: Path, run_id: str) -> Path:
    """Dossier racine du run (celui qui contient `journal/`, `modele/`…) : même loi que `_reference_par_identite`."""
    output_dir = Path(output_dir)
    return (output_dir.parent if output_dir.name in {"models", "work"} and output_dir.parent.name == run_id
            else output_dir)


def _ecrire_lecture_au_journal(lecture: dict, racine: Path) -> str | None:
    """Écrit le contrat de lecture ENTIER (avec `reponse_modele`) dans `<run>/journal/lecture.json`, dès qu'il est
    connu. Rend le chemin écrit ; une écriture impossible est rendue comme motif (« panne : … »), jamais tue."""
    try:
        chemin = Path(racine) / "journal" / "lecture.json"
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(json.dumps(lecture, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        return str(chemin)
    except Exception as exc:  # noqa: BLE001 — l'audit dit que le journal manque, et pourquoi
        return "panne : écriture de journal/lecture.json impossible (%r)" % (exc,)


def _conception_assemblage(demande: str, run_id: str, output_dir: Path, audit: list, started_at: float) -> dict | None:
    """Conçoit l'objet comme un assemblage (moteur `application/engineering_assembly_pipeline.py`).

    Rend None seulement si le moteur juge que la demande n'est pas un objet en pièces assemblées :
    le pipeline visuel reprend alors. Un échec de conception est rendu tel quel, jamais maquillé.
    """
    racine_run = output_dir.parent if output_dir.name in {"models", "work"} else output_dir
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    try:
        from application.engineering_assembly_pipeline import depuis_demande
    except Exception as exc:  # noqa: BLE001
        audit.append({"stage": "assemblage", "ok": False, "error": f"moteur d'assemblage indisponible : {exc!r}"[:240]})
        return {"ok": False, "schema": "aurora.pipeline.v1", "run_id": run_id, "prompt": demande, "kind": "assemblage",
                "pipeline": "assemblage_ingenierie", "error": "moteur d'assemblage indisponible", "audit_trail": audit}
    print("PROGRESS:assemblage:conception par pieces, liaisons et fixations", flush=True)
    res = depuis_demande(demande, dossier=racine_run)
    if res.get("hors_portee"):
        audit.append({"stage": "assemblage", "ok": False, "hors_portee": True, "raison": res.get("raison")})
        return None
    rapport = res.get("rapport") or {}
    fichiers = rapport.get("fichiers") or {}
    controles = {k: v.get("ok") for k, v in (rapport.get("controles") or {}).items()}
    audit.append({"stage": "assemblage", "ok": bool(res.get("ok")), "verdict": rapport.get("verdict"),
                  "controles": controles, "dossier": res.get("dossier"), "raison": res.get("raison")})
    if not rapport:
        return {"ok": False, "schema": "aurora.pipeline.v1", "run_id": run_id, "prompt": demande, "kind": "assemblage",
                "pipeline": "assemblage_ingenierie", "error": f"conception impossible : {res.get('raison')}",
                "audit_trail": audit}
    glb = fichiers.get("assemblage")
    anime = bool((rapport.get("chronologie_animation") or {}).get("duree_s"))
    echecs = [k for k, v in controles.items() if not v]
    return {
        "ok": bool(res.get("ok")), "schema": "aurora.pipeline.v1", "run_id": run_id, "prompt": demande,
        "kind": "assemblage", "pipeline": "assemblage_ingenierie", "final_mesh": glb,
        "rigged_mesh": glb if anime else None, "textured": False,
        "livraison": {"modele_couleurs": glb, "vue_eclatee": fichiers.get("eclate"), "coupe": fichiers.get("coupe"),
                      "dossier": str(Path(res.get("dossier") or racine_run) / "DOSSIER.md")},
        "assemblage": {"verdict": rapport.get("verdict"), "controles": controles,
                       "nomenclature": rapport.get("nomenclature"), "apercus": fichiers.get("apercus")},
        "elapsed_s": round(time.time() - started_at, 1),
        "error": None if res.get("ok") else "contrôles non conformes : " + ", ".join(echecs),
        "audit_trail": audit,
    }


_ATTRIBUTION_IDENTITE: dict[str, list[int]] = {}
_ANATOMIE_MULTIVUES_PAR_RUN: dict[str, dict[int, dict]] = {}


def _collecter_ancres_dossier(dossier: dict) -> list[str]:
    chemins: list[str] = []
    for entree in dossier.get("sujets") or []:
        if not isinstance(entree, dict) or not entree.get("etabli"):
            continue
        ancs = [str(a) for a in (entree.get("ancres") or []) if a and Path(str(a)).is_file()]
        if not ancs:
            ancs = [
                str(r.get("chemin"))
                for r in (entree.get("retenues") or [])
                if isinstance(r, dict) and r.get("chemin") and Path(str(r["chemin"])).is_file()
            ]
        chemins.extend(ancs[:2])
    return chemins


def _doit_normaliser_anatomie_3d(chemins: list[str], *, galbe_2d: bool = False) -> bool:
    """Décide de manière déterministe si `anatomie_vues_3d` doit inspecter et normaliser les vues."""
    _anat_flag = os.environ.get("AURORA_ANATOMIE_3D", "1").strip().lower()
    if _anat_flag not in ("1", "always"):
        return False
    if os.environ.get("AURORA_IDENTITE_MULTI_TOILE", "0") == "1":
        return False
    if _anat_flag == "always" or galbe_2d:
        return True
    try:
        from cartoon_2d_volumizer import detecter_aplat_cartoon_2d as _det_ap
        from PIL import Image as _PilAn
    except Exception:
        _det_ap = None
        _PilAn = None
    try:
        from pose_analyse import analyser as _pa_an
    except Exception:
        _pa_an = None
    for ap in chemins:
        if not ap or not Path(ap).is_file():
            continue
        if _det_ap is not None and _PilAn is not None:
            try:
                with _PilAn.open(ap) as _ima:
                    if _det_ap(_ima.convert("RGBA")).get("is_cartoon_2d"):
                        return True
            except Exception:
                pass
        if _pa_an is not None:
            try:
                _res_pa = _pa_an(ap)
                if _res_pa.get("ok") and not _res_pa.get("pose_canonique", True):
                    return True
            except Exception:
                pass
    return False


def _assurer_comfyui(delai_s: float = 240.0) -> bool:
    """Attend le moteur, même si la requête de démarrage du pont reste ouverte."""
    import threading
    import urllib.request

    from comfy_client import check_comfy_health

    if check_comfy_health().get("online"):
        return True
    if delai_s <= 0:
        return False

    def demander_demarrage() -> None:
        req = urllib.request.Request("http://127.0.0.1:3001/api/comfyui/start", data=b"{}",
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=delai_s):
                pass
        except OSError:
            # Une autre demande peut déjà avoir lancé le moteur. Seule sa disponibilité directe décide.
            pass

    debut = time.monotonic()
    fin = debut + delai_s
    prochain_bilan = debut + 15.0
    print("PROGRESS:reference:démarrage du moteur d'images (ComfyUI)...", flush=True)
    threading.Thread(target=demander_demarrage, name="comfyui-start", daemon=True).start()
    while (restant := fin - time.monotonic()) > 0:
        time.sleep(min(3.0, restant))
        if check_comfy_health().get("online"):
            return True
        maintenant = time.monotonic()
        if maintenant >= prochain_bilan:
            print("PROGRESS:reference:attente de disponibilité de ComfyUI (%d s)..." % (maintenant - debut),
                  flush=True)
            prochain_bilan = maintenant + 15.0
    return False


def _reference_par_identite(contrat: dict, run_id: str, output_dir: Path, animation: str, audit: list) -> dict:
    """Dossier d'identité (images réelles qui s'accordent) → référence FLUX conditionnée par ces images
    → juge contre le dossier et la demande → nouvel essai ciblé, au plus AURORA_IDENTITE_ESSAIS fois.

    Rend {"ok": True, "front_ref": chemin, "attribution": [...]} ou {"ok": False, "error": ...,
    "identite_non_etablie": bool}. Aucun repli sur une description de mémoire.
    """
    try:
        import identite_visuelle
        import juge_identite
        import reference_identite
        import flux_reference_synth
    except ImportError as exc:
        return {"ok": False, "error": f"modules d'identité absents de cette version ({exc})"}
    run_root = output_dir.parent if output_dir.name in {"models", "work"} and output_dir.parent.name == run_id else output_dir
    journal = run_root / "journal"
    journal.mkdir(parents=True, exist_ok=True)
    print("PROGRESS:reference:identité — recherche de vraies images de chaque sujet nommé...", flush=True)
    _style_c = contrat.get("style") if isinstance(contrat.get("style"), dict) else {}
    _veut_decrire = os.environ.get("AURORA_IDENTITE_DECRIRE", "1") != "0" and (
        bool(str(_style_c.get("cible") or "").strip() or str(_style_c.get("texte") or "").strip())
        or os.environ.get("AURORA_IDENTITE_DECRIRE") == "always"
    )
    _fn_decrire = getattr(identite_visuelle, "decrire_par_defaut", None) if _veut_decrire else None
    # ÉPREUVE DES ANCRES (21/11/2026). Deux sources indépendantes doivent montrer le MÊME individu : sans elle,
    # « une exploratrice polaire » (une description, pas un nom) était « établie » sur quinze personnes
    # différentes en parka, puis toute référence était refusée contre ces ancres et la demande échouait.
    _options_identite = {}
    if _fn_decrire is not None:
        _options_identite["decrire"] = _fn_decrire
    _fn_meme = getattr(identite_visuelle, "meme_individu_par_defaut", None)
    if _fn_meme is not None and os.environ.get("AURORA_IDENTITE_EPREUVE", "1") != "0":
        _options_identite["meme_individu"] = _fn_meme
    dossier = identite_visuelle.etablir(contrat, REPO_ROOT / ".aurora" / "identite", journal, **_options_identite)
    planche_path = journal / "planche_identite.png"
    if planche_path.is_file():
        print(f"PROGRESS:reference:planche_identite:{planche_path}", flush=True)
    nommes = [s for s in dossier.get("sujets") or [] if s.get("nom")]
    # Un nom dont les images montrent des individus différents désigne une CATÉGORIE : le sujet est générique,
    # il se génère d'après la demande, sans identité à tenir. Ce n'est pas une identité « introuvable ».
    categories = [s for s in nommes if not s.get("etabli") and s.get("categorie")]
    manquants = [s for s in nommes if not s.get("etabli") and not s.get("categorie")]
    audit.append({"stage": "identite_visuelle", "ok": not manquants,
                  "planche_identite": str(planche_path) if planche_path.is_file() else None,
                  "sujets": [{k: s.get(k) for k in ("nom", "etabli", "categorie", "epreuve_des_ancres", "raison",
                                                    "domaines")} for s in nommes]})
    if categories and not manquants:
        _noms_generiques = {str(s.get("nom")) for s in categories}
        for _sc in contrat.get("sujets") or []:
            if str(_sc.get("nom")) in _noms_generiques:
                # Les étapes suivantes tiennent tout sujet qui porte un nom pour une identité à vérifier : le
                # nom est retiré (gardé à part pour la trace), les mots de la demande restent dans `sujet`.
                _sc["nom_generique"], _sc["nom"], _sc["nomme"] = _sc.get("nom"), None, False
        print("PROGRESS:reference:identité — %s : une catégorie, pas une identité ; sujet générique, généré d'après "
              "la demande" % ", ".join(sorted(_noms_generiques)), flush=True)
        if len(categories) == len(nommes):
            return {"ok": True, "generique": True, "identite": str(journal / "identite.json"),
                    "planche_identite": str(planche_path) if planche_path.is_file() else None}
    if manquants:
        raisons = "; ".join(f"{s.get('nom')} : {s.get('raison')}" for s in manquants)
        print("PROGRESS:reference:identité non établie — " + raisons[:200], flush=True)
        return {"ok": False, "identite_non_etablie": True, "identite": str(journal / "identite.json"),
                "planche_identite": str(planche_path) if planche_path.is_file() else None,
                "error": "identite_non_etablie : " + raisons[:300]}
    architecture = (contrat.get("lieu") or {}).get("type") == "architecture"
    # Une seule loi « une animation sera-t-elle appliquée ? » pour le pipeline et pour ses preuves
    # (`reference_identite.animation_appliquee`, 21/11/2026) : la copie locale de la règle est retirée.
    animer = reference_identite.animation_appliquee(animation, contrat.get("sujets") or [],
                                                    architecture=architecture)
    # Noms propres de TOUS les sujets (contrat et dossier) : une action qui nomme un autre sujet n'envoie pas
    # ce nom au dessin (`reference_identite.pose_sans_noms`, troisième contre-preuve du 21/11/2026).
    _noms_sujets = [str(n) for n in ([s.get("nom") for s in contrat.get("sujets") or [] if isinstance(s, dict)]
                                     + [e.get("nom") for e in dossier.get("sujets") or []
                                        if isinstance(e, dict) and e.get("etabli")])
                    if n]  # un nom-catégorie (sujet générique, retiré du contrat ci-dessus) n'est pas un nom propre
    # Journal des synthèses de face par sujet (prompts, graines, verdicts d'identité et de pose) : écrit tel quel,
    # accepté ou non, pour que le nombre d'essais et les votes soient lus, pas affirmés.
    _journal_f3d: list[dict] = []
    _galbe_2d = os.environ.get("AURORA_GALBE_2D", "0") == "1"
    _toutes_ancres = _collecter_ancres_dossier(dossier)
    if (
        not architecture
        and _toutes_ancres
        and not any(k in str(contrat.get("demande") or "").lower() for k in ("relief", "bas-relief", "plaque", "medaillon"))
        and _doit_normaliser_anatomie_3d(_toutes_ancres, galbe_2d=_galbe_2d)
    ):
        try:
            import anatomie_vues_3d as _av3d
            _composeur_anat = getattr(reference_identite, "composer_reference_depuis_decoupes", None)
            _trouver_entree = getattr(reference_identite, "_entree_du_dossier", None)
            _sujets_c = list(contrat.get("sujets") or [])
            _entrees_d = [e for e in (dossier.get("sujets") or []) if isinstance(e, dict)]
            _per_sujet: dict[int, dict] = {}
            _decoupes_anat: dict[int, str] = {}
            _any_norm = False
            for _idx_m, _suj_m in enumerate(_sujets_c):
                _ent_m = (
                    _trouver_entree(_idx_m, _suj_m, _entrees_d)
                    if callable(_trouver_entree)
                    else next((e for e in _entrees_d if e.get("index") == _idx_m), None)
                )
                if _ent_m is None:
                    continue
                _ancs_m = [str(a) for a in (_ent_m.get("ancres") or []) if a and Path(str(a)).is_file()]
                if not _ancs_m:
                    _ancs_m = [
                        str(r.get("chemin"))
                        for r in (_ent_m.get("retenues") or [])
                        if isinstance(r, dict) and r.get("chemin") and Path(str(r["chemin"])).is_file()
                    ]
                if not _ancs_m:
                    continue
                _nom_m = str(_suj_m.get("nom") or "")
                _nat_m = str(_suj_m.get("nature_en") or _suj_m.get("nature") or "")
                print(f"PROGRESS:reference:anatomie 3D VLM de {_nom_m or f'sujet {_idx_m + 1}'}...", flush=True)
                _anat_m = _av3d.analyser_anatomie_et_vue_sujet(
                    _ancs_m, nom=_nom_m, nature=_nat_m, work_dir=journal,
                )
                # CONTRAT DE POSE (21/11/2026, banc « Asterix qui brandit son glaive », animation désactivée : la
                # référence montrait le personnage bras le long du corps, sans glaive). Animation appliquée →
                # repos de rig ; statique avec action → pose de l'action, objets tenus ; sinon pose neutre.
                _pose_m = reference_identite.pose_de_reference(_suj_m, animation=animer, noms=_noms_sujets)
                if _pose_m.get("mode") == "repos":
                    _pose_m["reperes_repos"] = REST_POSE_CUES
                # Une ancre déjà de face n'est recopiée telle quelle que si la pose n'a rien à changer : en pose
                # d'action, la recopie livrerait l'ancre sans l'action demandée.
                if _av3d.necessite_normalisation_3d(_anat_m) or _pose_m.get("mode") == "action":
                    _any_norm = True
                    print(f"PROGRESS:reference:synthèse face 3D, pose {_pose_m.get('mode')} "
                          f"({_nom_m or f'sujet {_idx_m + 1}'})...", flush=True)
                    _f3d = _av3d.synthetiser_face_3d_canonique(
                        _ancs_m, _anat_m, output_dir, f"{run_id}_sujet_{_idx_m}",
                        identite_par_image=True, pose=_pose_m,
                        verifier_identite=reference_identite.verificateur_identite(
                            contrat, dossier, _idx_m, pose=_pose_m,
                            dossier_decoupes=journal / f"juge_reference_sujet_{_idx_m}",
                            run_id=f"{run_id}_sujet_{_idx_m}"),
                    )
                    _f3d_png = _f3d.get("face_3d_png")
                    _essais_f3d = list(_f3d.get("essais") or [])
                    _journal_f3d.append({"sujet": _idx_m, "nom": _nom_m or None, "pose": _f3d.get("pose") or _pose_m,
                                         "statut": _f3d.get("statut"), "motif": _f3d.get("motif"),
                                         "verdict": _f3d.get("verdict"), "essais": _essais_f3d})
                    if not (_f3d.get("ok") and _f3d_png and Path(str(_f3d_png)).is_file()):
                        # Refus ou indisponibilité DITS : le sujet n'entre pas dans la composition, la chaîne
                        # suivante (planche, puis rendu FLUX jugé) reprend. Jamais un succès silencieux.
                        audit.append({"stage": "anatomie_vues_3d", "ok": False, "sujet": _idx_m,
                                      "statut": _f3d.get("statut"),
                                      "motif": _f3d.get("motif") or _f3d.get("error"),
                                      "essais": len(_essais_f3d), "pose": _pose_m.get("mode")})
                        print(f"PROGRESS:reference:synthèse face 3D refusée ({_nom_m or f'sujet {_idx_m + 1}'}) : "
                              f"{str(_f3d.get('motif') or _f3d.get('error') or _f3d.get('statut'))[:200]}", flush=True)
                    else:
                        print(f"PROGRESS:reference:multi-vues 360° anatomiques ({_nom_m or f'sujet {_idx_m + 1}'})...", flush=True)
                        _mv3d = _av3d.generer_multivues_anatomiques_3d(
                            str(_f3d_png),
                            _ancs_m,
                            _anat_m,
                            output_dir,
                            f"{run_id}_sujet_{_idx_m}",
                            face_y_range=tuple(_f3d["y_range"]) if _f3d.get("y_range") else None,
                            pose=_pose_m,
                            identite_par_image=True,
                        )
                        _per_sujet[_idx_m] = {
                            "face_3d": str(_f3d_png),
                            "extra_views": list(_mv3d.get("extra_views") or []),
                            "anatomie": _anat_m,
                            "face_verdict": _f3d.get("verdict"),
                            "face_statut": _f3d.get("statut"),
                            "face_motif": _f3d.get("motif"),
                            "face_essais": len(_essais_f3d),
                            "pose": _pose_m.get("mode"),
                            "mv_verdicts": _mv3d.get("verdicts"),
                        }
                        _decoupes_anat[_idx_m] = str(_f3d_png)
                else:
                    _canon_p = output_dir / f"{run_id}_sujet_{_idx_m}_face_3d.png"
                    _av3d.detourer_et_centrer_rgba(_ancs_m[0], _canon_p, canvas_size=1024, marge_ratio=0.08)
                    _per_sujet[_idx_m] = {
                        "face_3d": str(_canon_p),
                        "extra_views": [],
                        "anatomie": _anat_m,
                        # Ancre déjà de face et pose sans action à dessiner : recopiée, rien n'a été jugé.
                        "face_statut": "recopie_ancre",
                        "face_essais": 0,
                        "pose": _pose_m.get("mode"),
                    }
                    _decoupes_anat[_idx_m] = str(_canon_p)

            if _journal_f3d:
                (journal / "anatomie_vues_3d_essais.json").write_text(
                    json.dumps(_journal_f3d, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            if _any_norm and len(_decoupes_anat) == len(_sujets_c) and len(_sujets_c) >= 1:
                _front_cible = output_dir / f"{run_id}_reference.png"
                if callable(_composeur_anat):
                    _comp_a = _composeur_anat(
                        [_decoupes_anat[i] for i in range(len(_sujets_c))],
                        _front_cible,
                    )
                    _front_ok = bool(_comp_a.get("ok") and _comp_a.get("reference_path") and Path(_comp_a["reference_path"]).is_file())
                    _front_res_path = str(_comp_a.get("reference_path") or _front_cible)
                else:
                    shutil.copyfile(_decoupes_anat[0], _front_cible)
                    _front_ok = _front_cible.is_file()
                    _front_res_path = str(_front_cible)
                if _front_ok:
                    _ANATOMIE_MULTIVUES_PAR_RUN[run_id] = _per_sujet
                    try:
                        (output_dir / f"{run_id}_anatomie_multivues.json").write_text(
                            json.dumps(_per_sujet, ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                    except Exception:
                        pass
                    _ATTRIBUTION_IDENTITE[run_id] = list(range(len(_sujets_c)))
                    # Le VRAI verdict : statut de chaque synthèse (accepte, accepte_sans_action, recopie_ancre),
                    # motif et nombre d'essais lus dans le journal, jamais « accepte » ni « 1 essai » écrits d'office.
                    _statuts_m = [str(v.get("face_statut") or "") for v in _per_sujet.values()]
                    _statut_g = "accepte_sans_action" if "accepte_sans_action" in _statuts_m else "accepte"
                    _motifs_m = [str(v.get("face_motif")) for v in _per_sujet.values() if v.get("face_motif")]
                    _essais_g = sum(int(v.get("face_essais") or 0) for v in _per_sujet.values())
                    (journal / "identite_verdicts.json").write_text(
                        json.dumps([{
                            "essai": _essais_g,
                            "mode": "anatomie_vues_3d",
                            "verdict": "accepte",  # l'identité ; la demande entière se lit dans `statut`
                            "statut": _statut_g,
                            "motif": " ; ".join(_motifs_m) or None,
                            "image": _front_res_path,
                            "sujets": _per_sujet,
                            "journal_essais": _journal_f3d,
                        }], ensure_ascii=False, indent=2, default=str),
                        encoding="utf-8",
                    )
                    audit.append({
                        "stage": "anatomie_vues_3d",
                        "ok": True,
                        "statut": _statut_g,
                        "sujets": {
                            str(k): {
                                "face_3d": v.get("face_3d"),
                                "extra_views": v.get("extra_views"),
                                "angle_vue_ancre": (v.get("anatomie") or {}).get("angle_vue_ancre"),
                                "est_cartoon_2d_plat": (v.get("anatomie") or {}).get("est_cartoon_2d_plat"),
                                "statut": v.get("face_statut"),
                                "motif": v.get("face_motif"),
                                "verdict": v.get("face_verdict"),
                                "essais": v.get("face_essais"),
                                "pose": v.get("pose"),
                            }
                            for k, v in _per_sujet.items()
                        },
                    })
                    audit.append({"stage": "reference_identite", "ok": True, "essais": _essais_g,
                                  "mode": "anatomie_vues_3d", "statut": _statut_g,
                                  "motif": " ; ".join(_motifs_m) or None})
                    return {
                        "ok": True,
                        "front_ref": _front_res_path,
                        "attribution": _ATTRIBUTION_IDENTITE[run_id],
                        "dossier": dossier,
                        "planche_identite": str(planche_path) if planche_path.is_file() else None,
                        "mode_reference": "anatomie_vues_3d",
                        "anatomie_par_sujet": _per_sujet,
                    }
        except Exception as _anat_exc:  # noqa: BLE001
            audit.append({"stage": "anatomie_vues_3d", "ok": False, "error": repr(_anat_exc)})
    # Extraction directe depuis la planche d'identité quand un asset complet (>=160px RGBA) est disponible
    # et qu'aucun transfert de style, galbe 2D->3D ni modification d'apparence n'exige une re-synthèse FLUX.
    _extracteur_planche = getattr(reference_identite, "extraire_reference_depuis_planche", None)
    if (callable(_extracteur_planche)
            and not _galbe_2d
            and os.environ.get("AURORA_IDENTITE_DIRECT_PLANCHE", "1") != "0"):
        direct = _extracteur_planche(
            contrat, dossier, output_dir / f"{run_id}_reference.png",
            animation=animer, forcer_repli=False,
        )
        if direct.get("ok") and direct.get("reference_path") and Path(direct["reference_path"]).is_file():
            print("PROGRESS:reference:identité — asset complet extrait directement depuis la planche d'identité", flush=True)
            _ATTRIBUTION_IDENTITE[run_id] = list(range(len(contrat.get("sujets") or [])))
            (journal / "identite_verdicts.json").write_text(
                json.dumps([{
                    "essai": 0,
                    "mode": "direct_planche",
                    "verdict": "accepte",
                    "image": direct["reference_path"],
                    "assets_utilises": direct.get("assets_utilises", []),
                }], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            audit.append({
                "stage": "reference_identite",
                "ok": True,
                "essais": 0,
                "mode": "direct_planche",
                "assets_utilises": direct.get("assets_utilises", []),
            })
            return {
                "ok": True,
                "front_ref": str(direct["reference_path"]),
                "attribution": _ATTRIBUTION_IDENTITE[run_id],
                "dossier": dossier,
                "planche_identite": str(planche_path) if planche_path.is_file() else None,
                "mode_reference": "direct_planche",
            }
    if not _assurer_comfyui():
        return {"ok": False, "error": "moteur d'images indisponible pour le rendu d'identité",
                "identite": str(journal / "identite.json"),
                "planche_identite": str(planche_path) if planche_path.is_file() else None}
    consigne = reference_identite.prompt_reference_identite(contrat, dossier, animation=animer,
                                                            rest_pose_cues=REST_POSE_CUES)
    essais = max(1, int(os.environ.get("AURORA_IDENTITE_ESSAIS", "3")))
    n_sujets = max(1, len(contrat.get("sujets") or []))
    verdicts = []
    corrections: list[str] = []
    renforces: list[int] = []
    decoupes_acceptees: dict[int, dict] = {}
    _composeur_decoupes = getattr(reference_identite, "composer_reference_depuis_decoupes", None)

    def _enregistrer_decoupes_acceptees(verdict_courant: dict, tag_essai) -> None:
        for s_item in verdict_courant.get("sujets") or []:
            if not isinstance(s_item, dict) or s_item.get("statut") != "accepte":
                continue
            idx_s = s_item.get("index")
            dec_s = s_item.get("decoupe")
            if idx_s is None or int(idx_s) in decoupes_acceptees or not dec_s or not Path(str(dec_s)).is_file():
                continue
            cible_s = output_dir / f"{run_id}_sujet_{int(idx_s)}_accepte.png"
            shutil.copyfile(str(dec_s), str(cible_s))
            decoupes_acceptees[int(idx_s)] = {
                "path": str(cible_s),
                "essai": tag_essai,
                "nom": s_item.get("nom"),
            }

    def _ancres_reelles_suffisantes(dossier_courant: dict) -> bool:
        try:
            from PIL import Image as _PilImg
        except Exception:  # noqa: BLE001
            return False
        for entree in dossier_courant.get("sujets") or []:
            if not isinstance(entree, dict) or not entree.get("etabli"):
                continue
            for cle in ("ancres", "retenues"):
                for item in entree.get(cle) or []:
                    p_str = (item.get("chemin") or item.get("path")) if isinstance(item, dict) else item
                    if not p_str:
                        continue
                    p_ancre = Path(str(p_str))
                    if not p_ancre.is_file():
                        continue
                    try:
                        with _PilImg.open(p_ancre) as _im:
                            if max(_im.size) >= 64:
                                return True
                    except Exception:  # noqa: BLE001
                        continue
        return False

    def _synthetiser_sujets_solo(essais_solo: int, mode_final: str) -> dict | None:
        sujets_contrat = list(contrat.get("sujets") or [])
        entrees_dossier = [e for e in (dossier.get("sujets") or []) if isinstance(e, dict)]
        _trouver_entree = getattr(reference_identite, "_entree_du_dossier", None)
        for idx_m in range(n_sujets):
            if idx_m in decoupes_acceptees or idx_m >= len(sujets_contrat):
                continue
            sujet_m = sujets_contrat[idx_m]
            entree_m = (
                _trouver_entree(idx_m, sujet_m, entrees_dossier)
                if callable(_trouver_entree)
                else next((e for e in entrees_dossier if e.get("index") == idx_m), None)
            )
            if entree_m is None and sujet_m.get("nom"):
                continue
            sub_contrat = {**contrat, "sujets": [{**sujet_m}]}
            sub_dossier = {**dossier, "sujets": ([{**entree_m, "index": 0}] if entree_m is not None else [])}
            sub_consigne = reference_identite.prompt_reference_identite(
                sub_contrat, sub_dossier, animation=animer, rest_pose_cues=REST_POSE_CUES, renforces=[0],
            )
            sub_corr: list[str] = []
            nom_aff = str(sujet_m.get("nom") or f"sujet {idx_m + 1}")
            for essai_s in range(1, essais_solo + 1):
                pos_s = sub_consigne["positif"] + ("" if not sub_corr else ". CORRECTIONS: " + " ".join(sub_corr))
                print(f"PROGRESS:reference:identité — synthèse dédiée de {nom_aff} ({essai_s}/{essais_solo})...", flush=True)
                res_s = flux_reference_synth.synth(
                    pos_s,
                    f"{run_id}_identite_solo_{idx_m}_{essai_s}",
                    output_dir=output_dir,
                    steps=20,
                    width=1024,
                    height=1280,
                    seed=1009 + 7919 * essai_s + 997 * idx_m,
                    reference_images=sub_consigne["references"],
                    reference_megapixels=1.0,
                    negative_prompt=sub_consigne.get("negatif") or None,
                )
                if not res_s.get("ok"):
                    verdicts.append({"essai": f"solo_{idx_m}_{essai_s}", "sujet": idx_m, "rendu": False, "erreur": res_s.get("error")})
                    continue
                img_s = res_s.get("reference_path") or str(output_dir / f"{run_id}_identite_solo_{idx_m}_{essai_s}_reference.png")
                verd_s = juge_identite.juger_reference(img_s, sub_dossier, sub_contrat)
                verdicts.append({"essai": f"solo_{idx_m}_{essai_s}", "sujet": idx_m, "image": img_s, **verd_s})
                print(f"PROGRESS:reference:identité — juge solo ({nom_aff}) : {verd_s.get('verdict')}", flush=True)
                if verd_s.get("verdict") == "accepte":
                    s0 = (verd_s.get("sujets") or [{}])[0]
                    src_dec = str(s0.get("decoupe") or img_s)
                    if Path(src_dec).is_file():
                        cible_s = output_dir / f"{run_id}_sujet_{idx_m}_accepte.png"
                        shutil.copyfile(src_dec, str(cible_s))
                        decoupes_acceptees[idx_m] = {
                            "path": str(cible_s),
                            "essai": f"solo_{idx_m}_{essai_s}",
                            "nom": sujet_m.get("nom"),
                        }
                        break
                sub_corr = [r for s in verd_s.get("sujets") or [] for r in s.get("raisons") or []][:4]

        if len(decoupes_acceptees) == n_sujets and callable(_composeur_decoupes):
            comp = _composeur_decoupes(
                [decoupes_acceptees[i]["path"] for i in range(n_sujets)],
                output_dir / f"{run_id}_reference.png",
            )
            if comp.get("ok") and comp.get("reference_path") and Path(comp["reference_path"]).is_file():
                print("PROGRESS:reference:identité — référence multi-personnages composée depuis les sujets validés", flush=True)
                _ATTRIBUTION_IDENTITE[run_id] = list(range(n_sujets))
                verdicts.append({
                    "essai": "composition_finale",
                    "mode": mode_final,
                    "verdict": "accepte",
                    "image": comp["reference_path"],
                    "sujets_retenus": decoupes_acceptees,
                })
                (journal / "identite_verdicts.json").write_text(json.dumps(verdicts, ensure_ascii=False, indent=2), encoding="utf-8")
                audit.append({"stage": "reference_identite", "ok": True, "essais": len(verdicts), "mode": mode_final})
                return {"ok": True, "front_ref": str(comp["reference_path"]), "attribution": _ATTRIBUTION_IDENTITE[run_id],
                        "dossier": dossier, "planche_identite": str(planche_path) if planche_path.is_file() else None,
                        "mode_reference": mode_final}
        return None

    _multi_toile_force = os.environ.get("AURORA_IDENTITE_MULTI_TOILE", "0") == "1"
    _solo_first_env = os.environ.get("AURORA_IDENTITE_SOLO_FIRST")
    _solo_first = (
        n_sujets >= 2
        and not architecture
        and callable(_composeur_decoupes)
        and not _multi_toile_force
        and (_solo_first_env == "1" or (_solo_first_env != "0" and _ancres_reelles_suffisantes(dossier)))
    )
    if _solo_first:
        _res_solo_first = _synthetiser_sujets_solo(essais, "flux_juge_solo_compose")
        if _res_solo_first is not None:
            return _res_solo_first
    else:
        for essai in range(1, essais + 1):
            if renforces:
                # Identité ou plan du corps refusé au rendu précédent : plus de pixels pour les sujets refusés
                # (seconde ancre, références à 1 MP), jamais plus de texte (15/11/2026).
                consigne = reference_identite.prompt_reference_identite(contrat, dossier, animation=animer,
                                                                        rest_pose_cues=REST_POSE_CUES,
                                                                        renforces=renforces)
            positif = consigne["positif"] + ("" if not corrections else ". CORRECTIONS: " + " ".join(corrections))
            print(f"PROGRESS:reference:identité — rendu conditionné par {len(consigne['references'])} image(s) réelle(s), "
                  f"essai {essai}/{essais}...", flush=True)
            # N sujets côte à côte, séparés par un écart net : une toile plus large qu'un portrait, pour que
            # chaque sujet garde sa résolution et que la découpe multi-personnages les retrouve un par un.
            _h_synth = 1280 if (n_sujets == 1 and not architecture) else 1024
            res = flux_reference_synth.synth(positif, f"{run_id}_identite_{essai}", output_dir=output_dir, steps=20,
                                             width=min(2048, 1024 + 512 * (n_sujets - 1)), height=_h_synth,
                                             seed=1 + 7919 * essai, reference_images=consigne["references"],
                                             reference_megapixels=1.0 if renforces else flux_reference_synth.REFERENCE_MEGAPIXELS,
                                             negative_prompt=consigne.get("negatif") or None)
            if not res.get("ok"):
                verdicts.append({"essai": essai, "rendu": False, "erreur": res.get("error")})
                continue
            image = res.get("reference_path") or str(output_dir / f"{run_id}_identite_{essai}_reference.png")
            verdict = juge_identite.juger_reference(image, dossier, contrat)
            verdicts.append({"essai": essai, "image": image, **verdict})
            print(f"PROGRESS:reference:identité — juge : {verdict.get('verdict')} "
                  f"{'; '.join(r for s in verdict.get('sujets') or [] for r in s.get('raisons') or [])[:160]}", flush=True)
            if verdict.get("verdict") == "accepte":
                front = output_dir / f"{run_id}_reference.png"
                shutil.copyfile(image, front)
                _ATTRIBUTION_IDENTITE[run_id] = list((verdict.get("attribution") or {}).get("permutation") or [])
                (journal / "identite_verdicts.json").write_text(json.dumps(verdicts, ensure_ascii=False, indent=2), encoding="utf-8")
                audit.append({"stage": "reference_identite", "ok": True, "essais": essai, "mode": "flux_juge"})
                return {"ok": True, "front_ref": str(front), "attribution": _ATTRIBUTION_IDENTITE[run_id],
                        "dossier": dossier, "planche_identite": str(planche_path) if planche_path.is_file() else None,
                        "mode_reference": "flux_juge"}
            if n_sujets >= 2 and not architecture and callable(_composeur_decoupes):
                _enregistrer_decoupes_acceptees(verdict, essai)
                if len(decoupes_acceptees) == n_sujets:
                    comp = _composeur_decoupes(
                        [decoupes_acceptees[i]["path"] for i in range(n_sujets)],
                        output_dir / f"{run_id}_reference.png",
                    )
                    if comp.get("ok") and comp.get("reference_path") and Path(comp["reference_path"]).is_file():
                        print("PROGRESS:reference:identité — tous les sujets ont été validés individuellement, composition studio...", flush=True)
                        _ATTRIBUTION_IDENTITE[run_id] = list(range(n_sujets))
                        verdicts.append({
                            "essai": essai,
                            "mode": "flux_juge_cumule",
                            "verdict": "accepte",
                            "image": comp["reference_path"],
                            "sujets_retenus": decoupes_acceptees,
                        })
                        (journal / "identite_verdicts.json").write_text(json.dumps(verdicts, ensure_ascii=False, indent=2), encoding="utf-8")
                        audit.append({"stage": "reference_identite", "ok": True, "essais": essai, "mode": "flux_juge_cumule"})
                        return {"ok": True, "front_ref": str(comp["reference_path"]), "attribution": _ATTRIBUTION_IDENTITE[run_id],
                                "dossier": dossier, "planche_identite": str(planche_path) if planche_path.is_file() else None,
                                "mode_reference": "flux_juge_cumule"}
                # Dès qu'une partie des sujets est déjà validée à l'unanimité, ne plus rejouer ceux qui sont acquis :
                # synthétiser uniquement le(s) sujet(s) manquant(s) en portrait solo dédié (2 ancres à 1 MP).
                if 1 <= len(decoupes_acceptees) < n_sujets:
                    break
            corrections = [r for s in verdict.get("sujets") or [] for r in s.get("raisons") or []][:6]
            renforces = sorted({
                int(s["index"]) for s in verdict.get("sujets") or []
                if ("identite" in (s.get("axes_refuses") or []) or "plan_du_corps" in (s.get("axes_refuses") or []))
                and s.get("index") is not None
            })

        # Synthèse ciblée solo des sujets restants en mode multi-personnages (zéro perte des sujets déjà acceptés
        # et zéro interférence inter-personnages pour les sujets restants).
        if (n_sujets >= 2
                and not architecture
                and callable(_composeur_decoupes)
                and len(decoupes_acceptees) < n_sujets):
            _res_cumule = _synthetiser_sujets_solo(
                max(1, min(essais, 2 if not decoupes_acceptees else essais)),
                "flux_juge_cumule",
            )
            if _res_cumule is not None:
                return _res_cumule

    # Repli de sécurité sur l'asset vérifié de la planche d'identité (sans modifications d'apparence
    # et uniquement si l'asset n'est pas un aplat 2D encré qui donnerait une carte plate en 3D).
    if (callable(_extracteur_planche)
            and not architecture
            and not any(bool(s.get("modifications")) for s in (contrat.get("sujets") or []))
            and os.environ.get("AURORA_IDENTITE_REPLI_PLANCHE", "1") != "0"):
        repli = _extracteur_planche(
            contrat, dossier, output_dir / f"{run_id}_reference.png",
            animation=animer, forcer_repli=True,
        )
        autoriser_aplat = os.environ.get("AURORA_IDENTITE_AUTORISER_APLAT_2D", "0") == "1"
        if (repli.get("ok")
                and (not repli.get("aplat_2d_present") or autoriser_aplat)
                and repli.get("reference_path")
                and Path(repli["reference_path"]).is_file()):
            print("PROGRESS:reference:identité — repli propre sur l'asset vérifié de la planche d'identité", flush=True)
            _ATTRIBUTION_IDENTITE[run_id] = list(range(len(contrat.get("sujets") or [])))
            # L'asset de la planche est une ancre telle qu'elle a été trouvée : une action demandée en livraison
            # statique n'y est pas dessinée. L'identité est acceptée, la demande en partie seulement, et c'est dit.
            _actions_non_dessinees = [
                str(s.get("nom") or f"sujet {i + 1}") for i, s in enumerate(contrat.get("sujets") or [])
                if isinstance(s, dict) and reference_identite.pose_de_reference(
                    s, animation=animer, noms=_noms_sujets).get("mode") == "action"]
            _statut_repli = "accepte_sans_action" if _actions_non_dessinees else "accepte"
            _motif_repli = (("repli sur l'asset de la planche : l'action demandée n'est pas dessinée (%s)"
                             % ", ".join(_actions_non_dessinees)) if _actions_non_dessinees else None)
            verdicts.append({
                "essai": essais + 1,
                "mode": "repli_planche",
                "verdict": "accepte",  # l'identité ; la demande entière se lit dans `statut`
                "statut": _statut_repli,
                "motif": _motif_repli,
                "image": repli["reference_path"],
                "assets_utilises": repli.get("assets_utilises", []),
            })
            (journal / "identite_verdicts.json").write_text(json.dumps(verdicts, ensure_ascii=False, indent=2), encoding="utf-8")
            audit.append({
                "stage": "reference_identite",
                "ok": True,
                "essais": essais,
                "mode": "repli_planche",
                "statut": _statut_repli,
                "motif": _motif_repli,
                "assets_utilises": repli.get("assets_utilises", []),
            })
            return {
                "ok": True,
                "front_ref": str(repli["reference_path"]),
                "attribution": _ATTRIBUTION_IDENTITE[run_id],
                "dossier": dossier,
                "planche_identite": str(planche_path) if planche_path.is_file() else None,
                "mode_reference": "repli_planche",
            }
        if repli.get("ok") and repli.get("aplat_2d_present") and not autoriser_aplat:
            try:
                Path(str(repli["reference_path"])).unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
    (journal / "identite_verdicts.json").write_text(json.dumps(verdicts, ensure_ascii=False, indent=2), encoding="utf-8")
    # Les refus de la synthèse de face (voie anatomie) sont dits avec ceux du rendu FLUX : aucun motif perdu.
    _motifs_f3d = ["sujet %s : %s" % (j.get("sujet"), j.get("motif") or j.get("statut"))
                   for j in _journal_f3d if j.get("statut") not in ("accepte", "accepte_sans_action")]
    audit.append({"stage": "reference_identite", "ok": False, "essais": essais,
                  **({"refus_anatomie_vues_3d": _motifs_f3d} if _motifs_f3d else {})})
    dernier = next((v for v in reversed(verdicts) if v.get("verdict")), {})
    return {"ok": False, "identite": str(journal / "identite.json"),
            "planche_identite": str(planche_path) if planche_path.is_file() else None,
            "error": (f"identité refusée après {essais} essai(s) : "
                      + ("; ".join(r for s in dernier.get("sujets") or [] for r in s.get("raisons") or [])
                         or str(dernier.get("raison") or "rendu impossible"))[:300]
                      + ((" ; synthèse de face : " + " ; ".join(_motifs_f3d))[:300] if _motifs_f3d else ""))}


def _verifier_architecture(mesh: Path, run_root: Path, contrat: dict, dossier: dict | None) -> dict:
    from monde.rendu import rendre_vues

    rendus = rendre_vues(mesh, run_root / "apercus", prefixe="architecture",
                         vues=("rasante", "aerienne_sud_est", "aerienne_nord_ouest"))
    verification = {"rendus": rendus}
    if not rendus["ok"]:
        verification["error"] = "contrôle f3d architectural incomplet"
    elif dossier and len(contrat.get("sujets") or []) == 1:
        from juge_identite import juger_modele

        verdict = juger_modele({0: [vue["png"] for vue in rendus["rendus"]]}, dossier, contrat)
        verification["identite"] = verdict
        if verdict.get("verdict") != "accepte":
            raisons = [r for s in verdict.get("sujets") or [] for r in s.get("raisons") or []]
            verification["error"] = "identité du modèle architectural : " + (
                "; ".join(raisons) or str(verdict.get("raison") or verdict.get("verdict")))[:300]
    journal = run_root / "journal" / "architecture.json"
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text(json.dumps(verification, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": "error" not in verification, "journal": str(journal), "planche": rendus["planche"],
            "error": verification.get("error")}


_CORPS_PAR_GENRE = {"character", "creature", "humanoid", "quadruped"}
_PERSONNAGES_PLACES: dict[str, list[dict]] = {}


def _run_id_de(run_root: Path) -> str:
    return Path(run_root).name


# Dossier des personnages livrés à part, à côté du modèle et du mouvement (modele/<ici>/, mouvement/<ici>/) : écrit
# par `_livrer_personnages`, lu par `_tenir_les_usages` (chaque fichier livré tient le budget de l'usage).
DOSSIER_DES_PERSONNAGES = "personnages"


def _livrer_personnages(run_root: Path, places: list[dict], audit: list) -> list[dict]:
    """Copie chaque personnage placé dans modele/personnages/ : le dossier travail/ peut être purgé,
    et l'animation par personnage a besoin d'eux après la livraison (15/11/2026)."""
    if not places:
        return []
    import shutil as _sh
    dossier = Path(run_root) / "modele" / DOSSIER_DES_PERSONNAGES
    dossier.mkdir(parents=True, exist_ok=True)
    livres = []
    for p in places:
        src = Path(str(p.get("glb") or ""))
        if not src.is_file():
            continue
        cible = dossier / f"personnage_{int(p.get('index', len(livres))) + 1}.glb"
        _sh.copy2(src, cible)
        ref = Path(str(p.get("reference") or ""))
        ref_cible = None
        if ref.is_file():
            ref_cible = dossier / f"personnage_{int(p.get('index', len(livres))) + 1}_reference{ref.suffix}"
            _sh.copy2(ref, ref_cible)
            try:
                # Évite que livraison_organisee (`*_reference.png` -> `reference/face.png`) n'écrase
                # la référence multi-personnages de la scène par la découpe du personnage 1.
                if (
                    ref.parent.resolve() == Path(run_root).resolve()
                    and ref.name != f"{_run_id_de(run_root)}_reference.png"
                ):
                    ref.unlink(missing_ok=True)
            except Exception:
                pass
        entree = {"index": int(p.get("index", len(livres))), "glb": str(cible),
                  "reference": str(ref_cible) if ref_cible else None}
        rig_src = Path(str(p.get("rigged_glb") or ""))
        if rig_src.is_file():
            dossier_mouv_p = Path(run_root) / "mouvement" / DOSSIER_DES_PERSONNAGES
            dossier_mouv_p.mkdir(parents=True, exist_ok=True)
            rig_cible = dossier_mouv_p / f"personnage_{int(p.get('index', len(livres))) + 1}_rigge.glb"
            _sh.copy2(rig_src, rig_cible)
            entree["rigged_glb"] = str(rig_cible)
        attribution = _ATTRIBUTION_IDENTITE.get(_run_id_de(run_root)) or []
        if entree["index"] < len(attribution):
            entree["sujet"] = int(attribution[entree["index"]])      # attribué par le juge d'identité
        livres.append(entree)
    audit.append({"stage": "personnages_livres", "ok": bool(livres), "nombre": len(livres)})
    return livres


def reference_selon_animation(lecture: dict | None, prompt: str, animation: str,
                              motion_prompt: str | None = None,
                              subject_kind_hint: str | None = None) -> dict:
    """Ce que la référence montre selon le bouton Animation (15/11/2026).

    Animation activée : le sujet AVANT son mouvement ; un corps qui s'anime lui-même est posé au
    repos pour le squelette (`corps_articule`). Animation désactivée : le résultat est statique, la
    pose ou l'action demandée EST le sujet (« un homme qui court » statique = une figure en pleine
    course). `auto` garde la séparation pour les appelants qui ne disent rien (CLI, scènes).
    """
    from faithful_scene_prompt import mouvement_du_contrat

    lue = bool(lecture) and lecture.get("source") == "llm"
    # le mouvement de tête, sinon celui des sujets (contrat v2) : la même lecture que la composition et la dérivation
    mouvement_lu = mouvement_du_contrat(lecture) if lue else ""
    corps = bool(lecture.get("corps_articule")) if lue else None
    sujet = str(lecture.get("sujet") or "") if lue else ""
    choix = {"prompt": prompt, "mouvement_reference": None, "corps_articule": corps, "message": ""}
    if animation == "off":
        if mouvement_lu:
            choix["message"] = "animation desactivee — la reference garde la pose demandee « %s »" % prompt[:80]
        return choix
    if mouvement_lu:
        choix["mouvement_reference"] = mouvement_lu
        if sujet and sujet != prompt:
            choix["prompt"] = sujet
            choix["message"] = ("la reference montrera « %s » ; le mouvement « %s » est reserve a l'animation"
                                % (sujet[:80], mouvement_lu[:80]))
    if motion_prompt:
        choix["mouvement_reference"] = motion_prompt
    if animation == "on":
        choix["mouvement_reference"] = choix["mouvement_reference"] or "animation demandee"
        if corps is None and (subject_kind_hint or "").lower() in _CORPS_PAR_GENRE:
            choix["corps_articule"] = True
    return choix


def mouvement_a_deriver(animation: str | None, motion_prompt: str | None, lecture: dict | None, prompt: str, *,
                        motion_locale: bool = True, mouvement_demande=None) -> dict:
    """Le mouvement à animer après la reconstruction : {"motion_prompt", "derive", "audit"}.

    Un mouvement passé par l'appelant est gardé tel quel, sauf animation désactivée. Sinon il est DÉRIVÉ de la demande quand la lecture (seule
    autorité quand elle existe) dit un mouvement ; sans lecture valide, le détecteur de la porte en décide — SAUF
    animation désactivée (21/11/2026) : le résultat est alors statique et l'action demandée est sculptée dans la pose
    de la référence ; rien n'est dérivé, et l'audit le dit. Animation activée sans mouvement à dériver : l'audit le
    dit aussi. `mouvement_demande(texte) -> bool` est injectable (par défaut mesh_acceptance_gate.motion_requested).
    """
    from faithful_scene_prompt import mouvement_du_contrat

    lue = lecture if isinstance(lecture, dict) else {}
    # Mouvement effectif du contrat : champ de tête, sinon les mouvements des sujets (contre-preuve du 22/11/2026)
    mouvement_lu = mouvement_du_contrat(lue) if lue.get("source") == "llm" else ""
    if str(animation or "").strip().lower() == "off":
        # Le bouton Animation désactivé est la décision de l'utilisateur, même face à un mouvement passé
        # explicitement : la référence sculpte alors l'action (reference_selon_animation ne réserve aucun
        # mouvement), donc rien n'est animé — sinon la référence porterait l'action pendant que le rig l'anime
        # (contre-preuve du 21/11/2026). Le mouvement écarté est dit dans l'audit.
        action = mouvement_lu
        audit = {"stage": "motion_derive", "skipped": True,
                 "reason": "animation désactivée : aucun mouvement n'est dérivé de la demande",
                 "action_dans_la_pose": action or None}
        if motion_prompt:
            audit["mouvement_explicite_ecarte"] = motion_prompt
            audit["reason"] = ("animation désactivée : le mouvement passé « %s » n'est pas animé, l'action reste "
                               "sculptée dans la pose" % str(motion_prompt)[:80])
            print("PROGRESS:animation:" + audit["reason"], flush=True)
        return {"motion_prompt": None, "derive": False, "audit": audit}
    if motion_prompt:
        return {"motion_prompt": motion_prompt, "derive": False, "audit": None}
    active = str(animation or "").strip().lower() == "on"
    if not motion_locale or not str(prompt or "").strip():
        return {"motion_prompt": None, "derive": False, "audit": None}
    demande = str(lue.get("demande") or prompt)
    # LE CONTRAT DE LECTURE DÉCIDE QUAND IL EST LU (contre-preuve du 21/11/2026). Le détecteur par expressions
    # régulières de la porte lisait « volant » (de voiture) comme un verbe de vol et faisait animer un volant alors
    # que la lecture disait mouvement = « ». Il ne sert plus que de repli quand aucune lecture valide n'existe.
    lu = lue.get("source") == "llm"
    if lu:
        voulu, juge = bool(mouvement_lu), "lecture_demande"
    else:
        try:
            if mouvement_demande is None:
                from mesh_acceptance_gate import motion_requested as mouvement_demande
            voulu, juge = bool(mouvement_demande(demande)), "detecteur_de_mouvement"
        except Exception as exc:  # noqa: BLE001 — le détecteur en panne ne dérive rien, et l'audit le dit
            return {"motion_prompt": None, "derive": False,
                    "audit": {"stage": "motion_derive", "ok": False,
                              "error": "détecteur de mouvement en panne : %r" % (exc,)}}
    if not voulu:
        # Animation activée mais rien à animer : la référence a été posée au repos pour le rig
        # (reference_selon_animation) et aucune animation ne suivra — l'étage le DIT au lieu de se taire.
        audit = ({"stage": "motion_derive", "skipped": True, "decide_par": juge,
                  "reason": "animation activée, mais la demande ne décrit aucun mouvement : rien n'est animé"}
                 if active else None)
        return {"motion_prompt": None, "derive": False, "audit": audit}
    if lu:
        # LE MOUVEMENT DÉRIVÉ EST LE MOUVEMENT LU, pas la demande entière (contre-preuve du 21/11/2026). La phrase
        # « une escrimeuse aux longs cheveux argentés et à la cape rouge, style anime, qui salue puis se met en
        # garde » a donné au banc 0 piste corps et une piste tissu (le mot « cape ») : apparence, style et geste
        # mêlés. Le contrat sépare `mouvement` (mots exacts de la demande) ; la référence le réserve déjà seul
        # (reference_selon_animation), l'animation dit la même chose. Le sujet reste connu de l'animateur par la
        # demande (`prompt` de run_motion_bake).
        return {"motion_prompt": mouvement_lu, "derive": True, "audit": None}
    return {"motion_prompt": demande, "derive": True, "audit": None}


def _avancement_sur_la_sortie_standard():
    """Contexte où les lignes d'avancement du moteur de styles vont sur la sortie standard (lue par le pont au fil
    du run). Sans le moteur (module illisible), un contexte vide : rien n'est émis par lui, rien n'est perdu."""
    try:
        from universal_style_engine import avancement_vers
    except Exception:  # noqa: BLE001
        import contextlib
        return contextlib.nullcontext()
    return avancement_vers(lambda ligne: print(ligne, flush=True))


def _vues_des_images_fournies(images: list[str], classement: dict | None) -> dict[str, str]:
    if not images:
        return {}
    tags = classement.get("tags") if isinstance(classement, dict) and classement.get("ok") is True else None
    if len(images) == 1 or not isinstance(tags, dict):
        return {"front": images[0]}
    face = tags.get("front")
    vues = {"front": face if face in images else images[0]}
    for orientation in ("back", "left", "right", "top", "bottom"):
        image = tags.get(orientation)
        if image in images and image not in vues.values():
            vues[orientation] = image
    return vues


def _exporter_l_imprimable(result: dict, images: list) -> dict:
    """Lance la tâche de suite qui écrira `<modèle>.imprimable.stl/.glb` à côté du fichier statique livré
    (`export_imprimable.lancer_la_suite`) et ajoute l'étape `imprimable` (« en_cours », chemins attendus) à l'audit.
    Rend le résumé (`export_imprimable.resume`). Une livraison refusée n'est pas exportée (« absent »)."""
    import export_imprimable

    audit = result.setdefault("audit_trail", [])
    livraison = result.get("livraison") if isinstance(result.get("livraison"), dict) else {}
    affichage = livraison.get("modele_couleurs") or (result.get("final_mesh") if not result.get("rigged_mesh") else None)
    if not result.get("ok"):
        rapport = {"etat": "absent", "present": False, "motif": "livraison refusée : rien à exporter"}
    elif not affichage or not Path(str(affichage)).is_file():
        rapport = {"etat": "absent", "present": False, "motif": "aucun fichier statique livré à solidifier"}
    else:
        affichage = Path(str(affichage))
        racine = affichage.parent.parent
        # La référence est détourée par la suite (le détourage peut charger un modèle) ; sans elle, la fidélité y
        # est dite non mesurée.
        candidates = [racine / "reference" / "face_detouree.png", livraison.get("reference_face"),
                      racine / "reference" / "face.png", result.get("front_reference")] + list(images)
        # TÂCHE DE SUITE (06/12/2026) : l'export (~650 s) ne retarde pas la livraison du fichier d'affichage. Le
        # journal dit « en_cours » avec les chemins attendus ; la suite (ce script, `--suite-imprimable`, détaché)
        # écrit ensuite « present » ou « absent » et son motif, dans le journal et dans journal/audit.json.
        commande = [sys.executable, str(Path(__file__).resolve()), export_imprimable.OPTION_SUITE]
        # Calcul lourd en mémoire vive (pic mesuré ~15 Go) : il passe par le verrou des calculs lourds du poste,
        # comme tout calcul lourd (un seul à la fois), sans la carte. AURORA_IMPRIMABLE_VERROU=0 le lance directement.
        verrou = REPO_ROOT / "scripts" / "verrou_lourd.sh"
        if verrou.is_file() and os.environ.get("AURORA_IMPRIMABLE_VERROU", "1") != "0":
            commande = [str(verrou), "--nom", "suite imprimable %s" % racine.name, "--carte", "0",
                        "--ram", export_imprimable.MEMOIRE_DE_LA_SUITE, "--attente", "43200", "--"] + commande
        rapport = export_imprimable.lancer_la_suite(
            affichage, racine / "journal" / "imprimable.json", commande,
            references=[str(c) for c in candidates if c], cwd=Path(__file__).resolve().parent)
        livraison["imprimable_stl_attendu"] = rapport.get("stl_attendu")
        livraison["imprimable_glb_attendu"] = rapport.get("glb_attendu")
    resume = export_imprimable.resume(rapport)
    audit.append({"stage": "imprimable", "ok": resume["etat"] != "absent", **resume})
    print("PROGRESS:imprimable:%s" % (
        "en cours — %s et %s à la fin de l'export" % (resume["stl_attendu"], resume["glb_attendu"])
        if resume["etat"] == "en_cours" else "absent — %s" % resume["motif"]), flush=True)
    return resume


def run_pipeline(prompt: str, run_id: str, *, defer_matter: bool = False, **options) -> dict:
    """Pipeline 3D complet. Le résultat garde la demande de l'utilisateur comme `prompt` ;
    le sujet au repos montré par la référence, quand il en diffère, est rendu à part."""
    # AVANCEMENT DU MOTEUR DE STYLES SUR LA SORTIE STANDARD (28/11/2026). `universal_style_engine.dire_avancement`
    # écrit sur la sortie d'erreur quand l'appelant ne lui donne pas d'émetteur ; le pont ne lit la sortie d'erreur
    # qu'à la fin du run : les lignes PROGRESS du moteur de styles n'arrivaient à l'interface qu'une fois tout fini.
    # Pendant le cœur, elles partent sur la sortie standard, comme toutes les lignes PROGRESS du pipeline.
    with _avancement_sur_la_sortie_standard():
        result = _run_pipeline_core(prompt, run_id, **options)
    lecture = _LECTURES_DEMANDE.get(run_id) or {}
    _piece = _est_piece_de_scene()
    # Étapes déjà rendues par le cœur : celles qui suivent (échelle, sol, matières, juge des autres voies) sont
    # ajoutées au journal à la fin (contre-preuve D3 : elles manquaient à journal/audit.json).
    _n_audit_coeur = len(result.get("audit_trail") or []) if isinstance(result, dict) else 0
    if isinstance(result, dict) and result.get("ok") and result.get("is_scene"):
        from pipeline_delivery import scene_artifacts

        fichiers_scene = {"final_mesh": result.get("final_mesh"), **scene_artifacts(result)}
        for role, fichier_scene in fichiers_scene.items():
            try:
                chemin_scene = Path(fichier_scene) if fichier_scene else None
                disponible = bool(chemin_scene and chemin_scene.is_file() and chemin_scene.stat().st_size)
            except (OSError, TypeError, ValueError):
                disponible = False
            if not disponible:
                erreur = f"fichier de la scène absent ou vide ({role})"
                result.update(ok=False, error=erreur, regenerable=False)
                result.setdefault("audit_trail", []).append({"stage": "livraison_scene", "ok": False, "error": erreur})
                break
    # ÉCHELLE ET SOL SUR LES AUTRES VOIES (21/11/2026). La voie principale les applique avant son juge ; une scène,
    # un lieu, un assemblage, une voie procédurale ou photogrammétrique rendaient leur fichier sans l'une ni l'autre,
    # et sans le dire. Ils passent ici, avant les matières et le juge des autres voies.
    try:
        if (isinstance(result, dict) and result.get("ok") and result.get("final_mesh")
                and not any(isinstance(e, dict) and e.get("stage") == "echelle_reelle"
                            for e in result.get("audit_trail") or [])):
            _liv_av = result.get("livraison") if isinstance(result.get("livraison"), dict) else None
            _statique_av = result.get("final_mesh") if not result.get("rigged_mesh") else None
            if _liv_av is not None and not any(_liv_av.get(k) for k in FICHIERS_LIVRES_A_POSER):
                # Livraison d'une scène ou d'un lieu : son fichier composé est le fichier livré.
                _statique_av = result.get("final_mesh")
            _echelle_et_sol(_liv_av, _statique_av, result.get("rigged_mesh"), lecture,
                            result.setdefault("audit_trail", []),
                            scene=bool(result.get("is_scene")), assemblage=result.get("kind") == "assemblage",
                            piece_de_scene=_piece,
                            # même loi que `_photos_utilisateur` de la voie principale : une référence synthétisée
                            # par le pipeline ou l'interface n'est pas une photo de l'utilisateur
                            photo_utilisateur=bool([im for im in (options.get("images") or []) if str(im) not in set(
                                os.environ.get("AURORA_SYNTHETIC_REFERENCES", "").split("::")) - {""}]))
            # Même loi que la voie principale : budget de triangles des usages servis (une scène composée ou un
            # assemblage le tiennent aussi, d'un bloc), puis pièces rattachées sur le fichier final (un sujet d'un
            # seul tenant seulement).
            _tenir_les_usages(_liv_av, _statique_av, result.get("rigged_mesh"), lecture, result["audit_trail"],
                              piece_de_scene=_piece)
            _rattacher_les_pieces(_liv_av, _statique_av, result.get("rigged_mesh"), result["audit_trail"],
                                  sujet_unique=not (result.get("is_scene") or result.get("kind") == "assemblage"
                                                    or (lecture.get("exemplaires") if isinstance(
                                                        lecture.get("exemplaires"), int) else 1) > 1),
                                  piece_de_scene=_piece)
    except Exception as exc:  # noqa: BLE001 — une panne est dite, le juge mesurera l'écart
        result.setdefault("audit_trail", []).append({"stage": "echelle_reelle", "ok": False,
                                                     "error": "panne de l'échelle des autres voies : %r" % (exc,)})
    # Les matières sont composées sur le fichier final, après les transformations et l'articulation.
    try:
        livraison = result.get("livraison") or {}
        modele = livraison.get("modele_couleurs")
        if modele and Path(modele).is_file() and not result.get("is_scene"):
            from matiere_objet import composer, effets_du_contrat

            contrat = options.get("contrat")
            if not isinstance(contrat, dict) or contrat.get("source") != "llm":
                contrat = lecture
            effets = effets_du_contrat(contrat)
            racine_run = Path(modele).parent.parent
            if effets and defer_matter:
                chemin = racine_run / "journal" / "contrat_matieres.json"
                chemin.parent.mkdir(parents=True, exist_ok=True)
                chemin.write_text(json.dumps(contrat, ensure_ascii=False), encoding="utf-8")
                result["contrat_matieres"] = str(chemin)
            elif effets:
                source = Path(livraison.get("mouvement_couleurs") or result.get("rigged_mesh") or modele)
                # Le fichier composé garde la nature de sa source : composé depuis le fichier ANIMÉ, il va dans
                # mouvement/ (arborescence de la livraison), jamais dans modele/ qui est statique (contre-preuve D4).
                if source != Path(modele):
                    sortie = racine_run / "mouvement" / "matieres_couleurs.glb"
                    sortie.parent.mkdir(parents=True, exist_ok=True)
                else:
                    sortie = Path(modele).with_name("matieres_couleurs.glb")
                rapport = composer(source, sortie, effets, racine=racine_run,
                                   reference=livraison.get("reference_face") or result.get("front_reference"))
                result.setdefault("audit_trail", []).append({"stage": "matieres", **rapport})
                if rapport.get("glb"):
                    livraison["matieres_couleurs"] = rapport["glb"]
                    if rapport["effets"].get("emissions", {}).get("ok"):
                        livraison["emission_couleurs"] = rapport["glb"]
                    result["final_mesh"] = rapport["glb"]
                    # Le fichier composé est un fichier LIVRÉ, écrit après le budget du cœur : un liquide contenu
                    # est un volume neuf (73 580 triangles pour un verre, contre-épreuve B1). Même loi, sur lui seul.
                    _tenir_les_usages(livraison, None, None, lecture, result.setdefault("audit_trail", []),
                                      piece_de_scene=_piece, cles=("matieres_couleurs",))
    except Exception as exc:  # noqa: BLE001 — le modèle reste disponible et l'effet manqué est rapporté
        result.setdefault("audit_trail", []).append({"stage": "matieres", "ok": False, "error": str(exc)[:240]})
    # JUGE MESURÉ SUR LES AUTRES VOIES (21/11/2026). La reconstruction d'un sujet est jugée à la fin de son
    # pipeline ; un assemblage d'ingénierie, une scène composée ou un lieu entier rendaient leur résultat sans
    # passer devant le juge. Ils y passent ici, avec ce que leur voie promet.
    try:
        if (isinstance(result, dict) and result.get("ok") and result.get("final_mesh") and "juge" not in result
                and Path(str(result["final_mesh"])).is_file() and os.environ.get("AURORA_JUGE_MESURE", "decide") != "0"):
            import juge_livraison
            _exig_av, _ctx_av = juge_livraison.exigences_d_une_autre_voie(
                scene=bool(result.get("is_scene")), assemblage=result.get("kind") == "assemblage",
                # une pièce de scène n'est pas mise à la cote ni posée seule : ni cote ni usage ne la jugent
                # plusieurs exemplaires : la cote est celle d'un exemplaire, que le contrôle du fichier entier ne lit pas
                cote_m=None if _piece or _exemplaires_lus(lecture) > 1 else lecture.get("cote_m"),
                usages=None if _piece else lecture.get("usages"))
            _fichier_av = Path(str(result["final_mesh"]))
            print("PROGRESS:juge:mesure de la livraison (%s)" % ", ".join(_exig_av), flush=True)
            _juge_av = juge_livraison.juger_la_livraison(
                _fichier_av, None, _exig_av, _ctx_av, reparer=False,
                journal=_fichier_av.parent.parent / "journal" / "verdict_mesure.json")
            _juge_av["mode"] = os.environ.get("AURORA_JUGE_MESURE", "decide")
            _juge_av["decide"] = _juge_av["mode"] == "decide"
            result["juge"] = _juge_av
            result.setdefault("audit_trail", []).append({"stage": "juge_mesure", "ok": _juge_av["verdict"] == "accepte", **{
                k: _juge_av.get(k) for k in ("verdict", "resume", "exigences", "etats", "avis", "controles_manques", "mode", "journal")}})
            print("PROGRESS:juge:%s — %s" % (_juge_av["verdict"].upper(), str(_juge_av.get("resume"))[:300]), flush=True)
            if _juge_av["decide"] and _juge_av["verdict"] == "refuse":
                result["ok"] = False
                result["error"] = "juge_mesure: %s" % str(_juge_av.get("resume"))[:400]
                result["regenerable"] = bool(_juge_av.get("regenerable"))
    except Exception as _exc_jav:  # noqa: BLE001
        erreur = "panne du juge mesuré : %r" % (_exc_jav,)
        result.setdefault("audit_trail", []).append({"stage": "juge_mesure", "ok": False, "error": erreur})
        if result.get("is_scene") and os.environ.get("AURORA_JUGE_MESURE", "decide") == "decide":
            result.update(ok=False, error=erreur, regenerable=False)
    # EXPORT IMPRIMABLE SUR DEMANDE (06/12/2026). Un solide fermé écrit À CÔTÉ du fichier d'affichage livré, jamais à
    # sa place (empreinte vérifiée avant et après) ; présent seulement si l'instrument l'accepte, sinon absent avec
    # son motif. Coût mesuré (~650 s, ~15 Go sur 1,5 M faces) : seulement si `--imprimable on` l'a demandé.
    if isinstance(result, dict) and os.environ.get("AURORA_IMPRIMABLE") == "1":
        result["imprimable"] = _exporter_l_imprimable(result, options.get("images") or [])
    if isinstance(result, dict):
        _ajouter_au_journal_d_audit(result, _n_audit_coeur, _dossier_de_travail_du_run(
            options.get("output_dir", DEFAULT_OUTPUT_DIR), _strip_internal_ui_diagnostics(prompt), run_id), run_id)
    demande = lecture.get("demande")
    if isinstance(result, dict) and lecture.get("source") == "llm" and demande and result.get("prompt") != demande:
        result["sujet_reference"] = result.get("prompt")
        result["prompt"] = demande
    return result


def _dossier_de_travail_du_run(output_dir, prompt: str, run_id: str) -> Path:
    """Dossier de travail du run, même loi pour le cœur et pour `run_pipeline` (qui complète son journal) : un
    appel qui cible output/3d hors de conversations/ reçoit output/3d/conversations/<sujet>_<run_id>/<run_id>/work ;
    un dossier qui ne porte pas le run reçoit un sous-dossier <run_id>."""
    output_dir = Path(output_dir)
    try:
        _out_res = output_dir.resolve()
        _def_res = DEFAULT_OUTPUT_DIR.resolve()
        if "conversations" not in output_dir.parts and (_out_res == _def_res or _out_res.parent == _def_res):
            _topic_slug = re.sub(r"[^a-zA-Z0-9]+", "_", (prompt or run_id).lower()).strip("_")[:42] or "session_3d"
            output_dir = DEFAULT_OUTPUT_DIR / "conversations" / f"{_topic_slug}_{run_id}" / run_id / "work"
        elif output_dir.name not in {"models", "work"} and run_id not in output_dir.parts:
            output_dir = output_dir / run_id
    except Exception:
        if output_dir.name != "models" and run_id not in output_dir.parts:
            output_dir = output_dir / run_id
    return output_dir


def _ajouter_au_journal_d_audit(result: dict, deja: int, output_dir, run_id: str) -> None:
    """Range dans `<run>/journal/audit.json` les étapes que `run_pipeline` a ajoutées après le cœur.

    Le journal écrit par le cœur est gardé tel quel et complété des étapes `audit_trail[deja:]` ; sans journal (une
    voie qui rend avant la fin du cœur : scène, lieu…), l'audit entier est écrit. Une écriture impossible est dite
    dans l'audit (étape `journal_audit`), jamais tue."""
    audit = result.get("audit_trail")
    if not isinstance(audit, list):
        return
    try:
        chemin = _racine_du_run(Path(output_dir), run_id) / "journal" / "audit.json"
        ecrit = None
        if chemin.is_file():
            try:
                ecrit = json.loads(chemin.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001 — un journal illisible est remplacé par l'audit entier
                ecrit = None
        # Le journal du cœur est écrit depuis la même liste d'audit : plus court que les étapes rendues par le cœur,
        # il a été écrit avant ses dernières étapes, et l'audit rendu (qui le contient) le remplace.
        complet = isinstance(ecrit, list) and len(ecrit) >= deja
        if complet and not audit[deja:]:
            return
        contenu = (ecrit + audit[deja:]) if complet else audit
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(json.dumps(contenu, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        audit.append({"stage": "journal_audit", "ok": False,
                      "error": "journal/audit.json non complété après le cœur : %r" % (exc,)})


def _run_pipeline_core(prompt: str, run_id: str, *,
                 output_dir: Path = DEFAULT_OUTPUT_DIR,
                 multi_view: bool | None = None,
                 motion_prompt: str | None = None,
                 force: bool = False,
                 images: list[str] | None = None,
                 purpose: str = "visual_preview",
                 subject_kind_hint: str | None = None,
                 allow_scene: bool = True,
                 engine: str = "auto",
                 animation: str = "auto",
                 contrat: dict | None = None,
                 _vlm_retry: bool = False) -> dict:
    prompt = _strip_internal_ui_diagnostics(prompt)
    # Appel en pièce d'une scène composée : lu à la marque posée par l'orchestrateur du pipeline (`_est_piece_de_scene`),
    # jamais à `allow_scene=False`, que l'interface pose aussi pour un sujet isolé. Une pièce n'est ni mise à
    # l'échelle ni posée au sol seule : l'orchestrateur la place dans l'ensemble.
    _piece_de_scene = _est_piece_de_scene()
    animation = str(animation or "auto").lower()
    if animation not in {"auto", "on", "off"}:
        return {"ok": False, "error": f"animation inconnue : {animation!r} (auto, on, off)"}
    if not prompt.strip():
        return {"ok": False, "error": "empty prompt"}
    if not run_id.strip():
        return {"ok": False, "error": "empty run_id"}

    # ISOLATION PAR RUN DANS CONVERSATIONS/. L'UI passe deja un dossier propre au run
    # (runPaths.work = .../output/3d/conversations/<sujet>/<run_id>/work). Si l'appelant
    # cible output/3d sans passer par conversations/, on cree automatiquement
    # output/3d/conversations/<sujet_slug>/<run_id>/work pour une parite 100 % avec l'UI.
    output_dir = _dossier_de_travail_du_run(output_dir, prompt, run_id)

    started_at = time.time()
    started_at_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started_at))
    audit: list[dict] = []

    # CE QU'IL FAUT MONTRER n'est pas CE QUI DOIT BOUGER. La référence (recherche web, juge,
    # synthèse) décrit le sujet dans l'état où le mouvement commence ; tant que la phrase entière
    # la décrivait, « coffre avec une animation d'ouverture » trouvait une planche de six coffres
    # à six stades d'ouverture, que la reconstruction recopiait (run du 13/11/2026). L'appelant
    # qui passe déjà `motion_prompt` a fait la séparation lui-même.
    _lecture = _LECTURES_DEMANDE.get(run_id)
    if _lecture is None and isinstance(contrat, dict) and contrat.get("source") == "llm":
        _lecture = _LECTURES_DEMANDE[run_id] = contrat
    if _lecture is None and not motion_prompt:
        try:
            from lecture_demande import lire_demande as _lire_demande
            _lecture = _lire_demande(prompt)
        except Exception as _exc_lecture:  # noqa: BLE001
            _lecture = {"source": "indisponible", "raison": repr(_exc_lecture)[:160], "demande": prompt,
                        "sujet": prompt, "mouvement": "", "exemplaires": None}
        _LECTURES_DEMANDE[run_id] = _lecture
    if _lecture is not None:
        audit.append({"stage": "lecture_demande", "animation": animation, **{k: _lecture.get(k) for k in
                      CHAMPS_AUDIT_LECTURE if k in _lecture},
                      "journal": _ecrire_lecture_au_journal(_lecture, _racine_du_run(output_dir, run_id))})
    _choix_ref = reference_selon_animation(_lecture, prompt, animation, motion_prompt, subject_kind_hint)
    if _choix_ref["message"]:
        print("PROGRESS:comprehension:" + _choix_ref["message"], flush=True)
    prompt = _choix_ref["prompt"]
    _mouvement_reference = _choix_ref["mouvement_reference"]
    _corps_articule = _choix_ref["corps_articule"]
    _exemplaires_attendus = (_lecture or {}).get("exemplaires")
    # CONCEPTION D'INGÉNIERIE (14/11/2026). Une demande qui porte sur des pièces à fabriquer et à
    # assembler (« une boîte en bois avec un couvercle à charnière et un loquet ») n'est pas une image
    # à reconstruire : le moteur d'assemblage la conçoit pièce par pièce, liaisons usinées sur les
    # deux pièces, quincaillerie normalisée et contrôles mesurés. AURORA_3D_ASSEMBLAGE=0 désactive.
    if (_lecture or {}).get("conception") is True and not images and os.environ.get("AURORA_3D_ASSEMBLAGE", "1") != "0":
        _res_asm = _conception_assemblage(str(_lecture.get("demande") or prompt), run_id, output_dir, audit, started_at)
        if _res_asm is not None:
            return _res_asm
    output_dir.mkdir(parents=True, exist_ok=True)
    required_space = 2 * 1024 ** 3
    available_space = shutil.disk_usage(output_dir).free
    if available_space < required_space:
        return {
            "ok": False, "error": "insufficient disk space for 3D generation",
            "required_bytes": required_space, "available_bytes": available_space,
            "output_dir": str(output_dir), "audit_trail": audit,
        }
    # HYGIENE MEMOIRE DES L'ENTREE (30/07, retour utilisateur: « Ollama n'a
    # pas libere correctement les modeles precedents avant le swap »). La
    # liberation n'existait qu'AVANT TRELLIS: les modeles de la session de
    # chat precedente restaient parques en swap pendant toute la reference.
    # Ici on decharge Ollama immediatement — chaque etape rechargera ce dont
    # elle a besoin, rien ne traine.
    try:
        import urllib.request as _urq
        with _urq.urlopen("http://127.0.0.1:11434/api/ps", timeout=8) as _pr:
            _loaded = json.loads(_pr.read().decode("utf-8")).get("models", [])
        for _lm in _loaded:
            _ur = _urq.Request(
                "http://127.0.0.1:11434/api/generate",
                data=json.dumps({"model": _lm.get("name"),
                                 "keep_alive": 0}).encode("utf-8"),
                headers={"Content-Type": "application/json"}, method="POST")
            with _urq.urlopen(_ur, timeout=30) as _uresp:
                _uresp.read()
        if _loaded:
            print("PROGRESS:memoire:%d modele(s) Ollama liberes en entree de run"
                  % len(_loaded), flush=True)
    except Exception:  # noqa: BLE001
        pass
    _semantique_photo_0: dict[str, Any] | None = None
    _req_imgs_init = [
        str(_im_p).strip()
        for _im_p in (images or [])
        if str(_im_p).strip() and Path(str(_im_p).strip()).is_file()
    ]
    if _req_imgs_init and os.environ.get("AURORA_PHOTO_SEMANTIQUE", "1") == "1":
        try:
            from photo_rectifier import analyser_semantique_photo_3d as _anal_sem_p

            _semantique_photo_0 = _anal_sem_p(_req_imgs_init[0], prompt=prompt, unload_vlm=True)
            audit.append({"stage": "photo_semantic_analysis", "ok": True, **_semantique_photo_0})
        except Exception as _sp_exc:  # noqa: BLE001
            audit.append({"stage": "photo_semantic_analysis", "ok": False, "error": repr(_sp_exc)[:200]})

    _style_prof = None
    try:
        from universal_style_engine import aligner_sur_cible as _aligner, classify_style as _classify_style
        _style_prof = _classify_style(prompt)
        # le style DEMANDÉ (contrat de demande, mots exacts) l'emporte sur le style déduit du sujet
        _contrat_style = contrat if isinstance(contrat, dict) and contrat.get("source") == "llm" else (
            _lecture if isinstance(_lecture, dict) and _lecture.get("source") == "llm" else None)
        _style_prof = _aligner(_style_prof, ((_contrat_style or {}).get("style") or {}).get("cible"), prompt)
        _explicit_style_words = bool(
            re.search(
                r"\b(r[eé]aliste|realistic|photoreal\w*|cartoon|anim[eé]|animatique|cel[- ]?shad|voxel|figurine|pixar|clay)\b",
                prompt or "",
                re.I,
            )
        )
        if (
            _semantique_photo_0
            and not _style_prof.get("impose_par_la_demande")
            and not _explicit_style_words
            and _style_prof.get("style_id") == "realistic_pbr"
            and not _style_prof.get("matched_tags")
        ):
            if _semantique_photo_0.get("cible_rendu") == "animatique":
                _cible_photo = "cel_2d" if _semantique_photo_0.get("medium_origine") == "dessin_2d_plat" else "cgi_3d"
                _style_prof = _aligner(_style_prof, _cible_photo, prompt)
                _style_prof["3d_env"] = dict(_style_prof.get("3d_env") or {})
                _style_prof["3d_env"]["AURORA_ROUGHNESS_FLOOR"] = "0.72"
                _style_prof["3d_env"]["AURORA_3D_STYLE"] = "stylized 3D cartoon matte"
                _style_prof["source_photo_cible"] = "animatique"
            elif _semantique_photo_0.get("cible_rendu") == "realisme":
                _style_prof["3d_env"] = dict(_style_prof.get("3d_env") or {})
                _style_prof["3d_env"]["AURORA_3D_STYLE"] = "realistic_pbr"
                _style_prof["source_photo_cible"] = "realisme"
        for _sk, _sv in (_style_prof.get("3d_env") or {}).items():
            # Ne pas ré-imposer l'ancien remesh 512³ (REMESH=1 / REMESH_PROJECT=0.5) sur la géométrie native 1536³/1024³
            if str(_sk) == "AURORA_TRELLIS2_REMESH" and str(_sv) == "1":
                continue
            if str(_sk) == "AURORA_TRELLIS2_REMESH_PROJECT" and str(_sv) == "0.5":
                continue
            os.environ[str(_sk)] = str(_sv)
        os.environ["AURORA_3D_PROMPT"] = prompt
        if not os.environ.get("AURORA_3D_STYLE") or not (_semantique_photo_0 and _style_prof.get("source_photo_cible")):
            os.environ["AURORA_3D_STYLE"] = str(_style_prof.get("3d_env", {}).get("AURORA_3D_STYLE") or _style_prof.get("style_id") or "")
        audit.append({
            "stage": "style_classification",
            "ok": True,
            "style_id": _style_prof.get("style_id"),
            "label": _style_prof.get("label"),
            "impose_par_la_demande": _style_prof.get("impose_par_la_demande"),
            "source_photo_cible": _style_prof.get("source_photo_cible"),
            "3d_env": _style_prof.get("3d_env"),
        })
    except Exception:  # noqa: BLE001
        pass
    _rectify_meta_0: dict[str, Any] | None = None
    _framing_type, _is_real_human = resolve_photo_framing_and_identity(
        _rectify_meta_0, _semantique_photo_0, prompt
    )
    if _framing_type:
        os.environ["AURORA_FRAMING_TYPE"] = _framing_type
    os.environ["AURORA_IS_REAL_HUMAN"] = "1" if _is_real_human else "0"
    _strategy_plan = None
    try:
        from three_d_strategy_planner import plan_3d_strategy as _plan_3d_strategy
        _contrat_plan = contrat if isinstance(contrat, dict) else (_lecture if isinstance(_lecture, dict) else None)
        _strategy_plan = _plan_3d_strategy(
            prompt,
            _contrat_plan,
            animation_mode=animation,
            reference_images=images,
            style_profile=_style_prof,
        )
        audit.append({
            "stage": "strategy_plan",
            "ok": True,
            "entity_count": _strategy_plan.get("entity_count"),
            "neural_count": _strategy_plan.get("neural_count"),
            "solo_flux_conditioning": _strategy_plan.get("solo_flux_conditioning"),
            "requires_volumization_2d": _strategy_plan.get("requires_volumization_2d"),
            "relation_hint": _strategy_plan.get("relation_hint"),
            "entities": [
                {
                    "id": _e.get("id"),
                    "entity_type": _e.get("entity_type"),
                    "engine": _e.get("engine"),
                    "kinematic_role": _e.get("kinematic_role"),
                    "procedural_kind": _e.get("procedural_kind"),
                }
                for _e in (_strategy_plan.get("entities") or [])
            ],
            "vram_schedule": _strategy_plan.get("vram_schedule"),
        })
    except Exception:  # noqa: BLE001
        pass
    # JOURNAL SUR DISQUE. Au gel du 24/07, AUCUNE trace de l'etape en cours
    # n'a survecu (le stdout meurt avec l'app): l'etape n'a pu etre
    # reconstituee que par les dates de fichiers. Chaque ligne est desormais
    # AUSSI ecrite dans journal/pipeline.log, flushee ligne a ligne.
    if os.environ.get("AURORA_LOG_DISQUE", "1") == "1":
        try:
            _jdir = (output_dir.parent if output_dir.name == "models"
                     else output_dir) / "journal"
            _jdir.mkdir(parents=True, exist_ok=True)
            _jf = open(_jdir / "pipeline.log", "a", encoding="utf-8", buffering=1)
            _jf.write("\n===== run %s — %s =====\n" % (run_id, started_at_iso))

            class _Tee:
                def __init__(self, *flux):
                    self._flux = flux

                def write(self, data):
                    for f in self._flux:
                        try:
                            f.write(data)
                        except Exception:  # noqa: BLE001
                            pass
                    return len(data)

                def flush(self):
                    for f in self._flux:
                        try:
                            f.flush()
                        except Exception:  # noqa: BLE001
                            pass

            sys.stdout = _Tee(sys.__stdout__, _jf)
        except Exception:  # noqa: BLE001
            pass

    # ACTIVÉ PAR DÉFAUT depuis la fusion relue du 15/11/2026 (AURORA_IDENTITE_IMAGES=0 pour la couper) :
    # identite_visuelle établit le dossier, reference_identite écrit la consigne (pixels seulement, aucun
    # attribut ni vêtement en texte), juge_identite refuse une référence qui ne ressemble pas aux ancres.
    # IDENTITÉ PAR DE VRAIES IMAGES (15/11/2026). « Zig et Sharko » sortait en hyène tachetée et requin
    # génériques : la référence était dessinée par FLUX à partir d'un texte (un dictionnaire de noms codé en
    # dur). Pour tout sujet NOMMÉ sans photo de l'utilisateur, l'identité vient désormais d'un dossier
    # d'images réelles qui s'accordent entre elles ; la référence est conditionnée par ces images et jugée
    # contre elles, sinon elle est refaite. Identité non établie = on le dit et on demande, jamais de repli
    # sur un dictionnaire.
    _contrat = contrat if isinstance(contrat, dict) and contrat.get("source") == "llm" else (
        _lecture if isinstance(_lecture, dict) and _lecture.get("source") == "llm" else None)
    _photos_utilisateur = [im for im in (images or []) if str(im) not in set(
        os.environ.get("AURORA_SYNTHETIC_REFERENCES", "").split("::")) - {""}]
    # LIEU ENTIER (15/11/2026) : une maison meublée, une ville ou un paysage se construisent d'un bloc par le
    # moteur de scènes « monde » (programme typé → plan → disposition mesurée → géométrie paramétrique →
    # matériaux → glTF → rendus f3d → porte). Découpés en objets isolés, ils donnaient trois pièces-objets
    # posées en ligne, sans mur commun ni meuble. AURORA_MONDE=0 rend l'ancien chemin.
    from lecture_demande import LIEUX_MONDE
    _lieu = ((_contrat or {}).get("lieu") or {}).get("type")
    _architecture = _lieu == "architecture"
    _dossier_identite = None
    _anat_sujets: dict[int, dict] = {}
    if _architecture:
        if len((_contrat or {}).get("sujets") or []) == 1:
            allow_scene = False
        subject_kind_hint = "architecture"
        audit.append({"stage": "perimetre_3d", "type": _lieu, "voie": "reconstruction"})
    if _lieu in LIEUX_MONDE and not _photos_utilisateur and os.environ.get("AURORA_MONDE", "1") != "0":
        _racine_run = output_dir.parent if output_dir.name in {"models", "work"} and output_dir.parent.name == run_id else output_dir
        try:
            from monde.composer import composer_depuis_demande
        except ImportError as _exc:
            audit.append({"stage": "monde", "ok": False, "error": f"moteur de scènes absent : {_exc}"})
        else:
            print(f"PROGRESS:monde:lieu entier ({_lieu}) — programme de scène, plan, disposition, matériaux...", flush=True)
            _monde = composer_depuis_demande(str(_contrat.get("demande") or prompt), _racine_run,
                                            contrat=_contrat, audit=audit)
            # vue par défaut = la maquette (murs coupés, sans plafond) quand elle existe ; la visite à pied
            # se fait dans la scène complète (plafonds, portes sur leurs gonds), livrée à part
            _livraison = {k: v for k, v in {"scene_couleurs": _monde.get("glb_maquette") or _monde.get("glb"),
                                            "scene_visite": _monde.get("glb"), "scene_maquette": _monde.get("glb_maquette"),
                                            "apercus": _monde.get("planche")}.items() if v}
            return {"ok": bool(_monde.get("ok")), "schema": "aurora.pipeline.v1", "run_id": run_id, "prompt": prompt,
                    "is_scene": True, "monde": _monde, "final_mesh": _monde.get("glb"), "livraison": _livraison,
                    "error": None if _monde.get("ok") else (_monde.get("error") or "; ".join(
                        (_monde.get("porte") or {}).get("raisons") or [])[:400] or "scène refusée"),
                    "audit_trail": audit}
    if (_contrat and any(s.get("nomme") for s in _contrat.get("sujets") or [])
            and not _photos_utilisateur and os.environ.get("AURORA_IDENTITE_IMAGES", "1") != "0"):
        _ri = _reference_par_identite(_contrat, run_id, output_dir, animation, audit)
        if not _ri.get("ok"):
            return {"ok": False, "schema": "aurora.pipeline.v1", "run_id": run_id, "prompt": prompt,
                    "error": _ri.get("error") or "référence par identité impossible",
                    "identite_non_etablie": bool(_ri.get("identite_non_etablie")),
                    "identite": _ri.get("identite"), "audit_trail": audit}
        if not _ri.get("generique"):
            images = [_ri["front_ref"]]
            _dossier_identite = _ri.get("dossier")
            _anat_sujets = dict(_ri.get("anatomie_par_sujet") or {})
            if _anat_sujets:
                _ANATOMIE_MULTIVUES_PAR_RUN[run_id] = _anat_sujets
            os.environ["AURORA_SYNTHETIC_REFERENCES"] = "::".join(
                [p for p in os.environ.get("AURORA_SYNTHETIC_REFERENCES", "").split("::") if p] + [_ri["front_ref"]])
            allow_scene = False
        # Sujet générique (le « nom » était une catégorie) : aucune identité à tenir, la voie ordinaire continue.

    # SCENE MULTI-OBJETS. "un homme assis sur une chaise" doit produire un homme ET
    # une chaise: sans ce branchement, l'orchestrateur existait mais n'etait appele
    # de NULLE PART (ni pipeline, ni bridge) et le prompt donnait un homme SEUL.
    # `allow_scene=False` coupe la recursion: l'orchestrateur rappelle run_pipeline
    # pour chaque objet, et "un homme" n'est evidemment pas une scene.
    # 30/07 (audit): l'orchestrateur de scene decoupait meme les demandes
    # AVEC photo — le sujet de la photo devenait un fragment textuel et la
    # reference partait en synthese. Une photo FOURNIE PAR L'UTILISATEUR = un
    # seul sujet, la scene ne se decoupe que sur du texte pur.
    #
    # 27/09 (retour Juan: « y a pas de multi-entite ... pas de scene »): cette
    # condition etait aussi appliquee aux references SYNTHETISEES PAR LE
    # PIPELINE LUI-MEME. Or l'UI genere TOUJOURS une image FLUX a partir du
    # texte avant d'appeler le pipeline, puis la passe via --image : depuis
    # l'UI, `images` n'etait donc JAMAIS vide et l'orchestrateur etait
    # permanently saute — toute demande multi-objets partait en objet unique.
    # Le raisonnement de l'audit du 30/07 (une photo = un sujet) ne vaut que
    # pour une photo REELLE ; une image synthetisee ne montre qu'un seul objet
    # alors que le texte en demande plusieurs, donc la decoupe doit se faire.
    # `synthetic_reference` leve donc ce blocage pour cette seule categorie.
    _images_reelles = [im for im in (images or [])
                       if str(im) not in set(os.environ.get(
                           "AURORA_SYNTHETIC_REFERENCES", "").split("::")) - {""}]
    if allow_scene and not _images_reelles and os.environ.get("AURORA_SCENE_ORCH", "1") == "1":
        try:
            sys.path.insert(0, str(Path(__file__).parent))
            from scene_orchestrator import orchestrate_scene
            # L'analyse de scene a besoin du LLM. S'il ne repond pas (modele
            # a froid, HTTP 500 faute de RAM), `split_scene_prompt` rend
            # honnetement {"is_scene": False, "error": ...} — mais ce site
            # d'appel ne regardait QUE `is_scene`, et l'echec devenait
            # "objet unique". Paye le 26/08: la scene poste de travail est
            # partie en UN seul sujet TRELLIS, rendant un homme assis dans le
            # vide, sans siege ni bureau. Un echec n'est pas une conclusion:
            # on libere la memoire et on redemande avant de renoncer.
            # L'analyse a besoin d'un modele de langue qui tient en memoire.
            # Lance sur une machine chargee, il rend un 500 et la scene part
            # en objet unique. On fait de la place AVANT de demander.
            _free_gpu_before_shape(audit)
            _sc = _orchestrer_la_scene(orchestrate_scene, prompt, run_id, output_dir)
            if _sc.get("error"):
                print("PROGRESS:scene:analyse indisponible (%s) — liberation "
                      "memoire et 2e tentative" % str(_sc.get("error"))[:80],
                      flush=True)
                _free_gpu_before_shape(audit)
                _sc = _orchestrer_la_scene(orchestrate_scene, prompt, run_id, output_dir)
            if _sc.get("error"):
                audit.append({"stage": "scene_orchestrator", "ok": False,
                              "error": str(_sc.get("error")),
                              "consequence": "scene NON analysee — le sujet part "
                                             "en objet unique, ce n'est PAS un "
                                             "verdict sur le prompt"})
                print("PROGRESS:scene:ATTENTION analyse de scene IMPOSSIBLE (%s) — "
                      "le prompt part en objet unique alors qu'il decrit peut-etre "
                      "plusieurs objets" % str(_sc.get("error"))[:80], flush=True)
            if _sc.get("is_scene"):
                _sc.setdefault("audit_trail", []).append({
                    "stage": "scene_orchestrator", "ok": bool(_sc.get("ok")),
                    "plan": _sc.get("plan"), "upright": _sc.get("upright"),
                    # la scène est mise en mètres par l'orchestrateur, à la taille réelle de son socle
                    "echelle_scene": _sc.get("echelle_scene"),
                    "tailles": [e.get("tailles") for e in _sc.get("composition") or [] if isinstance(e, dict)],
                })
                _sc["schema"] = "aurora.pipeline.v1"
                _sc["run_id"] = run_id
                _sc["final_mesh"] = _sc.get("scene_glb")
                return _sc
        except Exception as _sce:  # noqa: BLE001
            audit.append({"stage": "scene_orchestrator", "ok": False,
                          "error": repr(_sce)})

    # Stage 0 — classify
    extraction = extract_kind(prompt)
    kind = subject_kind_hint or extraction["kind"]
    # Rescue misrouted compound prompts: a named human identity ("Keanu Reeves
    # on a motorcycle") otherwise first-matches `vehicle` and loses the human
    # fidelity + rigging contracts. Only applies when the caller did NOT pass an
    # explicit subject kind (explicit hint always wins).
    kind_refine = None
    if not subject_kind_hint and refine_subject_kind is not None:
        try:
            kind_refine = refine_subject_kind(prompt, kind, motion_prompt)
            if kind_refine.get("changed"):
                kind = kind_refine["kind"]
        except Exception:  # noqa: BLE001
            kind_refine = None
    if not subject_kind_hint and _semantique_photo_0 and kind in {"generic", "product", "object", ""}:
        _nat_sem = str(_semantique_photo_0.get("nature_sujet") or "").strip().lower()
        if _nat_sem in {"personne_reelle", "personnage_cartoon_2d", "personnage_3d_animatique"}:
            kind = "character"
        elif _nat_sem == "animal_creature":
            kind = "creature"
        elif _nat_sem == "objet":
            kind = "object"
    audit.append({
        "stage": "extract_kind",
        "kind": extraction["kind"],
        "effective_kind": kind,
        "confidence": extraction["confidence"],
        "matched_pattern": extraction["matched_pattern"],
        "kind_rescued": bool(kind_refine and kind_refine.get("changed")),
        "kind_rescue_reason": (kind_refine or {}).get("reason"),
    })
    _engine_choice = os.environ.get("AURORA_3D_ENGINE", engine or "auto").lower()
    _character_request = kind in {"character", "humanoid", "quadruped", "creature"}

    # Stage 0.5 — consult router (routePipeline mirror) BEFORE committing
    # to FLUX -> Hunyuan3D. iter14: if the router selects procedural or
    # photogrammetry we dispatch immediately and skip the AI generation
    # branch entirely. fallback_pipeline kicks in only on dispatch failure.
    image_count = len(images) if images else 0
    routing = None
    if route_pipeline is not None:
        try:
            routing = route_pipeline(
                prompt,
                image_count=image_count,
                purpose=purpose,
                subject_kind=subject_kind_hint or kind or "product",
            )
        except Exception as exc:  # noqa: BLE001 — router must never break the orchestrator
            routing = None
            audit.append({"stage": "route", "ok": False,
                          "error": f"route_pipeline raised: {exc}"})
    if routing is not None:
        audit.append({
            "stage": "route",
            "ok": True,
            "pipeline": routing.get("pipeline"),
            "procedural_template": routing.get("procedural_template"),
            "fallback_pipeline": routing.get("fallback_pipeline"),
            "system_class": routing.get("system_class"),
            "flags": routing.get("flags"),
            "probable_pipeline": routing.get("probable_pipeline"),
        })

        # ── Procedural dispatch ──
        # Aurora: si TRELLIS.2 est dispo, on IGNORE le routage procedural. Le procedural
        # produit une PLANCHE PLATE texturee (ex: une "carte mere" = photo plaquee sur un plan),
        # alors que TRELLIS donne du vrai 3D coherent sur perso/creature/objet technique. Le
        # procedural ne reste utile que si TRELLIS est indispo.
        # Probe the engine interpreter and its driver, not just imports in the
        # current (possibly ComfyUI) Python. A missing GPU must leave valid
        # procedural object routes usable.
        _conception_explicite = bool(
            (isinstance(_lecture, dict) and _lecture.get("conception") is True)
            or (isinstance(contrat, dict) and contrat.get("conception") is True)
        )
        _trellis_avail = (
            trellis_is_available()
            if (routing.get("pipeline") == "procedural" and not _conception_explicite)
            else False
        )
        _should_procedural = (
            routing.get("pipeline") == "procedural"
            and (not _trellis_avail or _conception_explicite)
            and _engine_choice == "auto"
            and not _character_request
            and routing.get("procedural_template") not in ("motherboard_layout",)
        )
        if _trellis_avail and routing.get("pipeline") == "procedural" and not _should_procedural:
            audit.append({"stage": "route_override", "ok": True,
                          "note": "TRELLIS.2 dispo -> AI 3D au lieu du procedural (vrai 3D vs planche plate)",
                          "was": routing.get("procedural_template")})
        if _should_procedural and routing.get("procedural_template"):
            template = routing["procedural_template"]
            sys.stderr.write(f"[procedural-dispatch] {template} for "
                             f"prompt={prompt[:80]!r}\n")
            proc_res = run_procedural_dispatch(template, prompt, run_id, output_dir)
            audit.append({"stage": "procedural", **proc_res})
            proc_front_reference = None
            proc_images = [str(img).strip() for img in (images or []) if str(img).strip()]
            if proc_images:
                proc_ref = output_dir / f"{run_id}_reference.png"
                if force or not proc_ref.is_file():
                    staged = _stage_reference_image(proc_images[0], proc_ref)
                else:
                    staged = {
                        "ok": True,
                        "source": proc_images[0],
                        "path": str(proc_ref),
                        "size_bytes": proc_ref.stat().st_size,
                        "skipped": True,
                        "reason": "reference exists; pass --force to restage",
                    }
                audit.append({
                    "stage": "input_reference",
                    "ok": staged.get("ok", False),
                    "mode": "procedural_reference",
                    "views": {"front": {"path": staged.get("path"), "source": staged.get("source")}},
                    "error": staged.get("error"),
                })
                if not staged.get("ok"):
                    return {
                        "ok": False,
                        "schema": "aurora.pipeline.v1",
                        "error": f"input reference rejected: {staged.get('error')}",
                        "run_id": run_id,
                        "prompt": prompt,
                        "kind": kind,
                        "pipeline": "procedural",
                        "procedural_template": template,
                        "audit_trail": audit,
                    }
                proc_front_reference = str(proc_ref)
            if proc_res.get("ok"):
                elapsed = round(time.time() - started_at, 1)
                final_acceptance = run_final_acceptance(
                    proc_res["glb_path"], prompt, kind, motion_prompt,
                )
                print(f"PROGRESS:finalisation:controle final — note {final_acceptance.get('engineer_grade')}/100 (seuil {final_acceptance.get('threshold')})", flush=True)
                audit.append({
                    "stage": "final_acceptance_gate",
                    "ok": final_acceptance.get("ok", False),
                    "acceptance_ok": final_acceptance.get("acceptance_ok", False),
                    "engineer_grade": final_acceptance.get("engineer_grade"),
                    "threshold": final_acceptance.get("threshold"),
                    "hard_failures": final_acceptance.get("hard_failures") or [],
                    "suggested_fixes": final_acceptance.get("suggested_fixes") or [],
                })
                if not final_acceptance.get("acceptance_ok", False):
                    failures = _acceptance_failure_summary(final_acceptance)
                    _record_pipeline_dispatch(
                        run_id, prompt, started_at_iso,
                        status="blocked",
                        verdict=("procedural final acceptance rejected: "
                                 + "; ".join(map(str, failures[:3]))),
                        files_touched=[proc_res["glb_path"]],
                        metadata={
                            "run_id": run_id,
                            "kind": kind,
                            "pipeline": "procedural",
                            "procedural_template": template,
                            "elapsed_s": elapsed,
                            "final_mesh": proc_res["glb_path"],
                            "acceptance_ok": False,
                            "engineer_grade": final_acceptance.get("engineer_grade"),
                            "acceptance_failures": failures,
                        },
                    )
                    return {
                        "ok": False,
                        "schema": "aurora.pipeline.v1",
                        "error": "final acceptance rejected: "
                                 + "; ".join(map(str, failures[:3])),
                        "run_id": run_id,
                        "prompt": prompt,
                        "kind": kind,
                        "pipeline": "procedural",
                        "procedural_template": template,
                        "params": proc_res.get("params"),
                        "final_mesh": proc_res["glb_path"],
                        "raw_mesh": proc_res["glb_path"],
                        "front_reference": proc_front_reference,
                        "size_bytes": proc_res["size_bytes"],
                        "elapsed_s": elapsed,
                        "acceptance": final_acceptance,
                        "audit_trail": audit,
                    }
                _record_pipeline_dispatch(
                    run_id, prompt, started_at_iso,
                    status="done",
                    verdict=(f"procedural ({template}), elapsed {elapsed}s, "
                             f"{proc_res['size_bytes']} bytes, "
                             f"acceptance {final_acceptance.get('engineer_grade')}/"
                             f"{final_acceptance.get('threshold')}"),
                    files_touched=[proc_res["glb_path"]],
                    metadata={
                        "run_id": run_id,
                        "kind": kind,
                        "pipeline": "procedural",
                        "procedural_template": template,
                        "params": proc_res.get("params"),
                        "elapsed_s": elapsed,
                        "final_mesh": proc_res["glb_path"],
                        "acceptance_ok": True,
                        "engineer_grade": final_acceptance.get("engineer_grade"),
                    },
                )
                return {
                    "ok": True,
                    "schema": "aurora.pipeline.v1",
                    "run_id": run_id,
                    "prompt": prompt,
                    "kind": kind,
                    "pipeline": "procedural",
                    "procedural_template": template,
                    "params": proc_res.get("params"),
                    "final_mesh": proc_res["glb_path"],
                    "raw_mesh": proc_res["glb_path"],
                    "front_reference": proc_front_reference,
                    "size_bytes": proc_res["size_bytes"],
                    "elapsed_s": elapsed,
                    "acceptance": final_acceptance,
                    "audit_trail": audit,
                }
            # Procedural failed → log and fall through to AI generation.
            sys.stderr.write(f"[procedural-fallback] {proc_res.get('error')} "
                             f"-> falling back to "
                             f"{routing.get('fallback_pipeline', 'ai_generation')}\n")
            audit.append({"stage": "procedural_fallback",
                          "to": routing.get("fallback_pipeline", "ai_generation"),
                          "reason": proc_res.get("error")})

        # ── Photogrammetry dispatch ──
        elif routing.get("pipeline") == "photogrammetry":
            sys.stderr.write(f"[photogrammetry-dispatch] {len(images or [])} images\n")
            photo_res = run_photogrammetry_dispatch(images or [], run_id, output_dir)
            audit.append({"stage": "photogrammetry", **photo_res})
            if photo_res.get("ok"):
                elapsed = round(time.time() - started_at, 1)
                final_acceptance = run_final_acceptance(
                    photo_res["glb_path"], prompt, kind, motion_prompt,
                )
                audit.append({
                    "stage": "final_acceptance_gate",
                    "ok": final_acceptance.get("ok", False),
                    "acceptance_ok": final_acceptance.get("acceptance_ok", False),
                    "engineer_grade": final_acceptance.get("engineer_grade"),
                    "threshold": final_acceptance.get("threshold"),
                    "hard_failures": final_acceptance.get("hard_failures") or [],
                    "suggested_fixes": final_acceptance.get("suggested_fixes") or [],
                })
                if not final_acceptance.get("acceptance_ok", False):
                    failures = _acceptance_failure_summary(final_acceptance)
                    _record_pipeline_dispatch(
                        run_id, prompt, started_at_iso,
                        status="blocked",
                        verdict=("photogrammetry final acceptance rejected: "
                                 + "; ".join(map(str, failures[:3]))),
                        files_touched=[photo_res["glb_path"]],
                        metadata={
                            "run_id": run_id,
                            "kind": kind,
                            "pipeline": "photogrammetry",
                            "elapsed_s": elapsed,
                            "final_mesh": photo_res["glb_path"],
                            "acceptance_ok": False,
                            "engineer_grade": final_acceptance.get("engineer_grade"),
                            "acceptance_failures": failures,
                        },
                    )
                    return {
                        "ok": False,
                        "schema": "aurora.pipeline.v1",
                        "error": "final acceptance rejected: "
                                 + "; ".join(map(str, failures[:3])),
                        "run_id": run_id,
                        "prompt": prompt,
                        "kind": kind,
                        "pipeline": "photogrammetry",
                        "final_mesh": photo_res["glb_path"],
                        "raw_mesh": photo_res["glb_path"],
                        "front_reference": None,
                        "size_bytes": photo_res["size_bytes"],
                        "elapsed_s": elapsed,
                        "acceptance": final_acceptance,
                        "audit_trail": audit,
                    }
                _record_pipeline_dispatch(
                    run_id, prompt, started_at_iso,
                    status="done",
                    verdict=f"photogrammetry, elapsed {elapsed}s, "
                            f"{photo_res['size_bytes']} bytes, "
                            f"acceptance {final_acceptance.get('engineer_grade')}/"
                            f"{final_acceptance.get('threshold')}",
                    files_touched=[photo_res["glb_path"]],
                    metadata={
                        "run_id": run_id,
                        "kind": kind,
                        "pipeline": "photogrammetry",
                        "elapsed_s": elapsed,
                        "final_mesh": photo_res["glb_path"],
                        "acceptance_ok": True,
                        "engineer_grade": final_acceptance.get("engineer_grade"),
                    },
                )
                return {
                    "ok": True,
                    "schema": "aurora.pipeline.v1",
                    "run_id": run_id,
                    "prompt": prompt,
                    "kind": kind,
                    "pipeline": "photogrammetry",
                    "final_mesh": photo_res["glb_path"],
                    "raw_mesh": photo_res["glb_path"],
                    "front_reference": None,
                    "size_bytes": photo_res["size_bytes"],
                    "elapsed_s": elapsed,
                    "acceptance": final_acceptance,
                    "audit_trail": audit,
                }
            sys.stderr.write(f"[photogrammetry-fallback] {photo_res.get('error')} "
                             f"-> falling back to ai_generation\n")
            audit.append({"stage": "photogrammetry_fallback",
                          "to": "ai_generation",
                          "reason": photo_res.get("error")})

    # Only the neural branch requires CUDA. Fail before synthesising references
    # when no reconstruction engine can run; do not replace a character with a
    # procedural scaffold because the NVIDIA driver is unavailable.
    _existing_mesh = output_dir / f"{run_id}_mesh.glb"
    if not (not force and _existing_mesh.is_file() and _existing_mesh.stat().st_size > 1000):
        _runtime = check_neural_runtime(_engine_choice)
        _engine_readiness = _runtime["engines"]
        audit.append({"stage": "neural_preflight", **_runtime})
        if not _runtime["ok"]:
            return {"ok": False, "schema": "aurora.pipeline.v1",
                    "error": _runtime["error"],
                    "error_code": "neural_engine_unavailable", "run_id": run_id,
                    "prompt": prompt, "kind": kind, "pipeline": "ai_generation",
                    "engine": _engine_choice, "readiness": _engine_readiness,
                    "audit_trail": audit}

    # Decide multi-view (None means auto).
    # v83-3dloop: l'utilisateur veut systematiquement du 360° (faces avant ET
    # arriere coherentes), pas du single-view qui fait halluciner le dos par
    # Hunyuan3D-2.0. DEFAUT = True (multi-view + Hunyuan3D-2mv) pour tous les
    # sujets — le surcout temps/VRAM est assume. `--single-view` force l'ancien
    # comportement. Les sujets procedural Blender ignorent ce flag en aval.
    if multi_view is None:
        multi_view = True
    # TRELLIS.2 reconstruit une 3D COHERENTE depuis UNE seule image : la synthese 4-vues
    # (lente ~5 min ET source du double-visage via fusion incoherente) est inutile et non
    # consommee par TRELLIS. Si TRELLIS est dispo -> single-view (front only) : synthese ~4x
    # plus rapide + resultat propre. (Fallback Hunyuan garde le multivue.)
    try:
        _tr_probe_dir = str(REPO_ROOT / "application" / "python-services" / "aurora_hunyuan")
        if _tr_probe_dir not in sys.path:
            sys.path.insert(0, _tr_probe_dir)
        if trellis_is_available():
            multi_view = False
            audit.append({"stage": "trellis2_singleview", "ok": True,
                          "note": "TRELLIS.2 dispo -> single-view, synthese 4-vues sautee"})
    except Exception:  # noqa: BLE001
        pass
    audit.append({"stage": "multi_view_decision", "multi_view": multi_view,
                  "kind": kind, "auto_recommended": True,
                  "default_policy": "always_multiview_v83"})

    # Stage 1 — FLUX synth (skip if reference exists and --force not set)
    front_ref = output_dir / f"{run_id}_reference.png"
    back_ref  = output_dir / f"{run_id}_back_reference.png"
    left_ref  = output_dir / f"{run_id}_left_reference.png"
    right_ref = output_dir / f"{run_id}_right_reference.png"
    reference_synth_result = None

    # === AUTO-ALIMENTATION (fidelite vs creation) ===
    # Sujet REEL specifique (marque/modele/produit) -> l'IA cherche elle-meme une VRAIE
    # photo sur le web et TRELLIS la reproduit fidelement. Sujet generique/creatif -> FLUX invente.
    _use_researched = False
    _req_imgs_now = [str(img).strip() for img in (images or []) if str(img).strip()]
    if (not _req_imgs_now and not (not force and front_ref.is_file())
            and os.environ.get("AURORA_REFERENCE_RESEARCH", "1") == "1"
            and _should_research_reference(prompt)):
        print("PROGRESS:reference:sujet reel detecte -> recherche autonome d'une vraie photo...", flush=True)
        if _research_real_reference(prompt, front_ref, log=lambda m: print(m, flush=True)):
            _use_researched = True
            multi_view = False  # une vraie photo -> single-view (TRELLIS reproduit fidelement)
            audit.append({"stage": "reference_research", "ok": True,
                          "note": "vraie photo web utilisee comme reference (fidelite)"})
        else:
            audit.append({"stage": "reference_research", "ok": False,
                          "note": "aucune photo web exploitable -> FLUX (creation)"})

    input_reference_result = None
    _user_extra_views: list = []
    if len(_anat_sujets) == 1 and 0 in _anat_sujets and _anat_sujets[0].get("extra_views"):
        for _slot_ev, _evp in enumerate(_anat_sujets[0]["extra_views"], start=2):
            if _evp and Path(str(_evp)).is_file():
                _dst_ev = output_dir / f"{run_id}_reference_v{_slot_ev}.png"
                try:
                    if Path(str(_evp)).resolve() != _dst_ev.resolve():
                        shutil.copyfile(str(_evp), str(_dst_ev))
                    _user_extra_views.append(str(_dst_ev))
                except Exception:
                    _user_extra_views.append(str(_evp))
        if _user_extra_views:
            os.environ["AURORA_TRELLIS2_MULTIVIEW"] = "1"
    requested_images = [str(img).strip() for img in (images or []) if str(img).strip()]

    # RECTIFICATION DE LA PHOTO REELLE. Une photo de telephone arrive
    # sous-exposee (mesure sur un selfie: luma 30/255, 68% de l'image sous le
    # seuil de noir, nettete 4.6): TRELLIS reconstruisait alors une texture
    # noire, et aucune etape en aval ne pouvait la rattraper — le plafond est
    # en ENTREE. photo_rectifier corrige l'exposition sur le POINT BLANC
    # mesure (le teint reste celui de la photo, jamais une luminance cible qui
    # eclaircirait une peau mate), eteint le reflet d'ecran sur les lunettes
    # et detoure en gardant les meches. Auto-adaptatif: une photo deja bien
    # exposee ressort inchangee (gain ~1.0). L'original de l'utilisateur n'est
    # jamais modifie — la version rectifiee vit dans le run.
    if requested_images and _dossier_identite is None and os.environ.get("AURORA_RECTIFIER", "1") == "1":
        # LIBERER AVANT LE DETOURAGE, pas seulement avant TRELLIS.
        #
        # `_free_gpu_before_shape` n'etait appelee qu'a l'entree de la
        # reconstruction (ligne ~4316). Or le rectifieur charge BiRefNet pour
        # detourer le sujet, et ComfyUI garde ses poids en RAM SYSTEME apres
        # la synthese FLUX qui vient de s'achever — mesure sur le run
        # `juandigits_hero` : ComfyUI tenait 16 365 Mo, la RAM disponible
        # tombait a 2,4 Go, le swap montait a 15,2 Go, et la sentinelle
        # anti-gel coupait proprement le run juste avant le detourage.
        # L'appel a `/free` rend ces 16 Go (mesure : 16 365 -> 769 Mo).
        #
        # La sentinelle a bien fait son travail : ce n'est pas elle qu'il faut
        # desarmer, c'est la pression qu'il faut retirer avant de charger un
        # modele de plus.
        _free_gpu_before_shape(audit)
        _rect_out = []
        for _i, _src in enumerate(requested_images):
            try:
                from photo_rectifier import rectify_photo_for_3d as _rect
                _dst = output_dir / ("%s_photo%d_rectifiee.png" % (run_id, _i))
                try:
                    _r = _rect(
                        _src,
                        str(_dst),
                        log=lambda m: print(m, flush=True),
                        semantic=_semantique_photo_0 if _i == 0 else None,
                        prompt=prompt,
                    )
                except TypeError:
                    _r = _rect(_src, str(_dst), log=lambda m: print(m, flush=True))
                _inst = _r.get("instances") if isinstance(_r, dict) else None
                if _i == 0 and isinstance(_r, dict):
                    _rectify_meta_0 = dict(_r)
                    if isinstance(_r.get("semantique"), dict):
                        _semantique_photo_0 = {**(_r.get("semantique") or {}), **(_semantique_photo_0 or {})}
                    _framing_type, _is_real_human = resolve_photo_framing_and_identity(
                        _rectify_meta_0, _semantique_photo_0, prompt
                    )
                    if _framing_type:
                        os.environ["AURORA_FRAMING_TYPE"] = _framing_type
                    os.environ["AURORA_IS_REAL_HUMAN"] = "1" if _is_real_human else "0"
                    audit.append({
                        "stage": "framing_and_identity_propagation",
                        "ok": True,
                        "framing_type": _framing_type,
                        "is_real_human": _is_real_human,
                    })
                if _r.get("ok") and _inst:
                    from photo_rectifier import reference_trop_d_exemplaires as _trop
                    if _trop(_inst, _exemplaires_attendus):
                        audit.append({"stage": "reference_exemplaires", "ok": False, "image": _i,
                                      "attendus": _exemplaires_attendus, **_inst})
                        print("PROGRESS:reference:image refusee — elle montre %d exemplaires de la meme forme "
                              "(planche, grille ou etapes d'un mouvement) alors que la demande en attend %s ; "
                              "une reference propre du sujet seul est preparee a la place"
                              % (_inst["exemplaires"], _exemplaires_attendus or 1), flush=True)
                        continue
                if _r.get("ok") and _dst.is_file():
                    _av = _r.get("mesures_avant", {})
                    _ap = _r.get("mesures_apres", {})
                    audit.append({"stage": "photo_rectifier", "image": _i,
                                  **{k: v for k, v in _r.items()
                                     if k not in ("rgba", "white")}})
                    print("PROGRESS:reference:photo rectifiee — luminosite %s->%s, "
                          "nettete %s->%s%s"
                          % (_av.get("luma_moyenne"), _ap.get("luma_moyenne"),
                             _av.get("nettete"), _ap.get("nettete"),
                             (", reflet de lunettes eteint"
                              if (_r.get("reflets") or {}).get("applique") else "")),
                          flush=True)
                    _rect_out.append(str(_dst))
                else:
                    _rect_out.append(_src)
            except Exception as _re:  # noqa: BLE001
                audit.append({"stage": "photo_rectifier", "ok": False,
                              "image": _i, "error": repr(_re)[:200]})
                _rect_out.append(_src)
        requested_images = _rect_out

    if requested_images:
        def extract_json(text):
            # Find the last valid json object in the stdout
            try:
                # Try parsing the whole thing first
                return json.loads(text.strip())
            except Exception:
                # Fallback: find the first { and last }
                match = re.search(r'\{.*\}', text.strip(), re.DOTALL)
                if match:
                    try:
                        return json.loads(match.group(0))
                    except:
                        pass
            return {}

        # 0. DEDOUBLONNAGE PAR CONTENU (31/07, constate: la MEME photo poussée
        # deux fois etait etiquetee face + droite -> TRELLIS fusionnait deux
        # vues identiques et dechirait la geometrie). Deux fichiers au meme
        # contenu = UNE seule vue, quel que soit leur nom.
        try:
            # EMPREINTE PERCEPTUELLE (31/07): le meme visuel re-encode
            # PNG vs JPG a des octets differents — le sha1 laissait passer le
            # doublon (constate: encore un faux « droite »). On compare les
            # PIXELS (16x16 gris, distance de Hamming <= 8 = meme image).
            import numpy as _npdd
            from PIL import Image as _Imdd
            def _ph(_p):
                _im = _Imdd.open(_p).convert("L").resize((16, 16))
                _a = _npdd.asarray(_im, dtype=_npdd.float32)
                return (_a > _a.mean()).flatten()
            _vus_h = []
            _uniq = []
            for _ri in requested_images:
                try:
                    _h = _ph(_ri)
                except Exception:  # noqa: BLE001
                    _uniq.append(_ri)
                    continue
                if not any(int((_h != _x).sum()) <= 8 for _x in _vus_h):
                    _vus_h.append(_h)
                    _uniq.append(_ri)
            if len(_uniq) < len(requested_images):
                print("PROGRESS:reference:%d image(s) identique(s) ignoree(s) "
                      "(meme contenu = une seule vue)"
                      % (len(requested_images) - len(_uniq)), flush=True)
                audit.append({"stage": "input_reference_policy",
                              "doublons_contenu": len(requested_images) - len(_uniq)})
                requested_images = _uniq
        except Exception:  # noqa: BLE001
            pass

        # En l'absence de classement valide, la première image reste la référence
        # principale. L'ordre de dépôt ne justifie aucune vue latérale ou arrière.
        try:
            tag_cmd = [sys.executable, str(Path(__file__).parent / "auto_tag_images.py"), "--images"] + requested_images
            tag_res = subprocess.run(tag_cmd, capture_output=True, text=True, timeout=600)
            tag_data = extract_json(tag_res.stdout) if tag_res.returncode == 0 else None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            tag_data = None
        tagged_images = _vues_des_images_fournies(requested_images, tag_data)
        if len(requested_images) > len(tagged_images):
            audit.append({"stage": "input_reference_policy", "vues_fournies": len(requested_images),
                          "vues_retenues": list(tagged_images),
                          "raison": "aucune direction déduite de l’ordre des images"})

        # 2. Photo unique fournie: trois strategies possibles, choisies selon
        # ce que le sujet permet — jamais une vue inventee sans validation.
        # 30/07 (audit historique): le dos venait du web par simple mot-cle
        # texte (parfois un AUTRE sujet) et les cotes etaient invente en FLUX
        # img2img depuis la meme photo (ailes perdues, queue-patte) -> tout
        # avait ete coupe, laissant seulement MV-Adapter/mono-vue. Restaure
        # ici EN VALIDE: une recherche web tentee pour un sujet nommable,
        # chaque candidat verifie par VLM (bon sujet demande) ET compare
        # directement a la photo fournie (_same_product) — si rien ne passe
        # ces deux portes, on retombe exactement sur le comportement precedent
        # (MV-Adapter invente les vues, ou mono-vue si un seul angle suffit).
        if len(requested_images) == 1 and _dossier_identite is None:
            multi_view = False
            _found_web_view = False
            _anat_single_done = False
            _mode_int_s = str((_semantique_photo_0 or {}).get("mode_intention") or "auto")
            _med_orig_s = str((_semantique_photo_0 or {}).get("medium_origine") or "")
            _restyle_demande_s = bool(
                re.search(
                    r"\b(cartoon|anime|manga|chibi|figurine|cel[- ]?shad|stylis[eé]|voxel|clay|pixar|peluche)\b",
                    prompt or "",
                    re.I,
                )
            ) or (_mode_int_s == "modification_ciblee" and bool((_semantique_photo_0 or {}).get("modifications_demandees")))
            _skip_flux_human_or_bust = bool(
                (_is_real_human or _framing_type in {"bust_portrait", "head_closeup"})
                and _med_orig_s != "dessin_2d_plat"
                and not _restyle_demande_s
            )
            _skip_flux_direct_photo = (
                (_mode_int_s == "fidelite_stricte" and _med_orig_s in {"photo_reelle", "rendu_3d_animatique"})
                or _skip_flux_human_or_bust
            )
            if _skip_flux_direct_photo:
                _anat_single_done = True
                audit.append({
                    "stage": "anatomie_vues_3d",
                    "ok": True,
                    "single_image": True,
                    "skipped_flux_strict_fidelity": True,
                    "skipped_flux_human_or_bust": _skip_flux_human_or_bust,
                    "framing_type": _framing_type,
                    "is_real_human": _is_real_human,
                    "medium_origine": _med_orig_s,
                })
            elif (
                os.environ.get("AURORA_ANATOMIE_3D", "1").strip().lower() in ("1", "always")
                and not any(k in (prompt or "").lower() for k in ("relief", "bas-relief", "plaque", "medaillon"))
                and _doit_normaliser_anatomie_3d(
                    [tagged_images["front"]],
                    galbe_2d=(os.environ.get("AURORA_GALBE_2D", "0") == "1"),
                )
            ):
                try:
                    import anatomie_vues_3d as _av3d_s
                    _anat_s = _av3d_s.analyser_anatomie_et_vue_sujet(
                        [tagged_images["front"]],
                        nom="",
                        nature=prompt,
                        work_dir=output_dir / "journal",
                    )
                    if _semantique_photo_0:
                        if _semantique_photo_0.get("profil_facial_type") and not _anat_s.get("profil_facial_type"):
                            _anat_s["profil_facial_type"] = _semantique_photo_0["profil_facial_type"]
                        if _semantique_photo_0.get("attributs_verrouilles_en"):
                            _anat_s["attributs_verrouilles_en"] = list(_semantique_photo_0["attributs_verrouilles_en"])
                        if _semantique_photo_0.get("modifications_demandees"):
                            _anat_s["modifications_demandees"] = _semantique_photo_0["modifications_demandees"]
                    if _framing_type and not _anat_s.get("framing_type"):
                        _anat_s["framing_type"] = _framing_type
                    _anat_s["is_real_human"] = bool(_is_real_human)
                    if _av3d_s.necessite_normalisation_3d(_anat_s):
                        try:
                            _f3d_s = _av3d_s.synthetiser_face_3d_canonique(
                                [tagged_images["front"]],
                                _anat_s,
                                output_dir,
                                f"{run_id}_anat",
                                mode_intention=_mode_int_s,
                                semantique=_semantique_photo_0,
                            )
                        except TypeError:
                            _f3d_s = _av3d_s.synthetiser_face_3d_canonique(
                                [tagged_images["front"]], _anat_s, output_dir, f"{run_id}_anat",
                            )
                        _f3d_spng = _f3d_s.get("face_3d_png")
                        if _f3d_spng and Path(str(_f3d_spng)).is_file():
                            _monoview_hero_skip = (
                                os.environ.get("AURORA_TRELLIS2_MONOVIEW_HERO", "1") == "1"
                                and (_engine_choice in {"auto", "trellis", "trellis2"})
                                and trellis_is_available()
                            )
                            if _monoview_hero_skip:
                                _evs_s = []
                            else:
                                _mv3d_s = _av3d_s.generer_multivues_anatomiques_3d(
                                    str(_f3d_spng),
                                    [tagged_images["front"]],
                                    _anat_s,
                                    output_dir,
                                    f"{run_id}_anat",
                                    face_y_range=tuple(_f3d_s["y_range"]) if _f3d_s.get("y_range") else None,
                                )
                                _evs_s = list(_mv3d_s.get("extra_views") or [])
                            _anat_sujets = {
                                0: {
                                    "face_3d": str(_f3d_spng),
                                    "extra_views": _evs_s,
                                    "anatomie": _anat_s,
                                }
                            }
                            _ANATOMIE_MULTIVUES_PAR_RUN[run_id] = _anat_sujets
                            tagged_images["front"] = str(_f3d_spng)
                            for _sl_s, _ev_s in enumerate(_evs_s, start=2):
                                _dst_s = output_dir / f"{run_id}_reference_v{_sl_s}.png"
                                if Path(str(_ev_s)).is_file():
                                    shutil.copyfile(str(_ev_s), str(_dst_s))
                                    _user_extra_views.append(str(_dst_s))
                            if _user_extra_views:
                                os.environ["AURORA_TRELLIS2_MULTIVIEW"] = "1"
                            _anat_single_done = True
                            audit.append({
                                "stage": "anatomie_vues_3d",
                                "ok": True,
                                "single_image": True,
                                "extra_views": len(_user_extra_views),
                                "multiview_skipped_monoview_hero": bool(_monoview_hero_skip),
                            })
                except Exception as _as_exc:  # noqa: BLE001
                    audit.append({"stage": "anatomie_vues_3d", "ok": False, "single_image": True, "error": repr(_as_exc)})
            try:
                from faithful_scene_prompt import _detect_identity as _det_id_sv
                _ident_sv = _det_id_sv(prompt)
            except Exception:  # noqa: BLE001
                _ident_sv = None
            if not _ident_sv and not _anat_single_done:
                # LE TEXTE SEUL RATE LES NOMS COURTS/AMBIGUS: "Happy" lu isole
                # du prompt passe pour l'adjectif, jamais pour le chat de
                # Fairy Tail — mesure sur ce sujet precis (aucune recherche
                # web tentee, aplat 2D jamais volumise par une vraie vue).
                # La PHOTO fournie leve l'ambiguite que le texte seul ne peut
                # pas lever.
                try:
                    from vlm_judge import ask_vlm as _idvlm
                    _idv = _idvlm(
                        [tagged_images["front"]],
                        "Ce sujet est-il un personnage/mascotte/robot FICTIF "
                        "largement reconnaissable (jeu, anime, film, marque) "
                        "ou une personne CELEBRE ? Si oui, nomme-le "
                        "precisement (personnage + oeuvre/franchise). JSON "
                        'strict: {"reconnu": true|false, "nom": "..."}',
                        schema_hint='{"reconnu": true|false, "nom": "..."}')
                    if isinstance(_idv, dict) and _idv.get("reconnu") and _idv.get("nom"):
                        _ident_sv = {"name": str(_idv["nom"])[:80],
                                     "basis": "named_identity"}
                except Exception:  # noqa: BLE001
                    pass
            if os.environ.get("AURORA_WEB_ADDITIONAL_VIEW") == "1" and _ident_sv and _ident_sv.get("basis") == "named_identity":
                _back_found = _research_additional_view(
                    tagged_images["front"], "back", prompt, output_dir, run_id,
                    log=lambda m: print(m, flush=True))
                if _back_found:
                    tagged_images["back"] = _back_found
                    _found_web_view = True
                    try:
                        import shutil as _shwv
                        _v2_dst = output_dir / f"{run_id}_reference_v2.png"
                        _shwv.copyfile(_back_found, _v2_dst)
                        os.environ["AURORA_TRELLIS2_MULTIVIEW"] = "1"
                        _user_extra_views.append(str(_v2_dst))
                        print("PROGRESS:reference:vue dos reelle branchee sur "
                              "la reconstruction (TRELLIS multivue)", flush=True)
                    except Exception:  # noqa: BLE001
                        pass
            audit.append({"stage": "input_reference_policy",
                          "photo_unique": True, "vue_web_trouvee": _found_web_view,
                          "identite_detectee": (_ident_sv or {}).get("name"),
                          "reason": ("vue reelle trouvee et validee sur le web -> TRELLIS multivue"
                                     if _found_web_view else
                                     "reconstruction fidele de la reference fournie (mono-vue / MV-Adapter)")})

        # 3. Stage the views
        view_targets = {"front": front_ref, "back": back_ref, "left": left_ref, "right": right_ref}
        staged_views = {}
        for view, src in tagged_images.items():
            if view in view_targets:
                target = view_targets[view]
                _same_file = False
                try:
                    _same_file = Path(str(src)).resolve() == target.resolve()
                except Exception:
                    _same_file = False
                if _same_file and target.is_file():
                    staged = {"ok": True, "source": src, "path": str(target), "size_bytes": target.stat().st_size, "skipped": True}
                elif force or not target.is_file():
                    staged = _stage_reference_image(src, target)
                else:
                    staged = {"ok": True, "source": src, "path": str(target), "size_bytes": target.stat().st_size, "skipped": True}
                if staged.get("ok"):
                    staged_views[view] = staged

        input_reference_result = {
            "ok": True,
            "schema": "aurora.input_reference.v1",
            "mode": "multiview_input" if len(staged_views) == 4 else "single_input",
            "views": staged_views,
            "image_count": len(requested_images),
        }
        audit.append({
            "stage": "input_reference",
            "ok": True,
            "mode": input_reference_result["mode"],
            "views": {v: {"path": d.get("path"), "source": d.get("source")} for v, d in staged_views.items()},
        })

        # PLUSIEURS images fournies = VRAIES vues -> TRELLIS multivue directement.
        # Regle utilisateur: on REPRODUIT fidelement ce qui est fourni, on ne
        # regenere RIEN (plus il y a d'images, plus c'est precis). Les vues non-face
        # deviennent {run}_reference_v2/_v3/... que le wrapper TRELLIS consomme
        # (extra_views), et la derivation MV-Adapter est SAUTEE (les vraies vues
        # priment sur des vues devinees). 1 seule image = comportement existant:
        # MV-Adapter devine les vues manquantes (lot a valider).
        # UNE seule photo ne peut PAS fournir un second angle. Le tagger CLIP
        # range une image unique sous plusieurs etiquettes (mesure sur un
        # selfie: la MEME photo classee a la fois "front" et "right"), donc
        # `len(staged_views) >= 2` ne prouve rien sur le nombre de vues REELLES:
        # la face repartait en _reference_v2.png et TRELLIS recevait deux fois
        # la meme image comme deux angles — precisement la fusion de vues
        # identiques qui dechire la geometrie (piege deja documente plus haut).
        # On exige donc des SOURCES distinctes, verifiees au contenu.
        _src_face = (staged_views.get("front") or {}).get("source")
        if len(requested_images) >= 2 and len(staged_views) >= 2:
            import shutil as _shcp
            _slot = 2
            _vus_src = {os.path.realpath(_src_face)} if _src_face else set()
            for _v in ("back", "left", "right"):
                _sv = staged_views.get(_v) or {}
                _srcp = _sv.get("path")
                _orig = _sv.get("source")
                if not (_srcp and os.path.isfile(_srcp)):
                    continue
                if _orig and os.path.realpath(_orig) in _vus_src:
                    audit.append({"stage": "user_multiview_input", "vue": _v,
                                  "ignoree": "meme fichier source que la face"})
                    continue
                if _orig:
                    _vus_src.add(os.path.realpath(_orig))
                _dstp = output_dir / f"{run_id}_reference_v{_slot}.png"
                try:
                    _shcp.copyfile(_srcp, str(_dstp))
                    _user_extra_views.append(str(_dstp))
                    _slot += 1
                except Exception:  # noqa: BLE001
                    pass
            if _user_extra_views:
                os.environ["AURORA_TRELLIS2_MULTIVIEW"] = "1"
                audit.append({"stage": "user_multiview_input", "ok": True,
                              "extra_views": len(_user_extra_views),
                              "note": "vraies vues utilisateur -> TRELLIS multivue; "
                                      "MV-Adapter et toute regeneration SAUTES"})

    if _use_researched:
        audit.append({"stage": "flux_synth", "skipped": True,
                      "reason": "reference reelle recuperee sur le web (fidelite) -> pas de FLUX"})
        reference_synth_result = {"ok": True, "researched": True}
    elif input_reference_result is not None:
        reference_synth_result = input_reference_result
    elif not force and front_ref.is_file():
        audit.append({"stage": "flux_synth", "skipped": True,
                      "reason": "reference exists; pass --force to regenerate"})
        reference_synth_result = None
    else:
        # iter24.fix: enrich the prompt with brand-specific visual cues for
        # recognisable products (X870E Hero, ROG, Strimer, ...). The user's
        # verbatim prompt stays at the front; cues are appended after a comma
        # so the FLUX diffusion model gets a stronger signal on PCB color,
        # branded heatsinks, OLED placement, AURA RGB zones, etc. The orig
        # prompt is preserved in the audit_trail for diagnostic.
        flux_prompt = enhance_flux_prompt(
            prompt, motion_prompt=_mouvement_reference,
            objet_isole=not allow_scene,
            subject_kind=subject_kind_hint or kind,
            corps_articule=_corps_articule,
            framing_type=_framing_type,
            style_demande=(_lecture.get("style") if isinstance(_lecture, dict) and _lecture.get("source") == "llm"
                           else None),
            sujets_nommes=([str(_s.get("nom")) for _s in (_lecture.get("sujets") or []) if _s.get("nomme") and _s.get("nom")]
                           if isinstance(_lecture, dict) and _lecture.get("source") == "llm" else None),
            lecture=(_lecture if isinstance(_lecture, dict) and _lecture.get("source") == "llm" else None),
        )
        if flux_prompt != prompt:
            faithful_analysis = None
            if compose_faithful_prompt is not None:
                try:
                    faithful_analysis = compose_faithful_prompt(
                        prompt, subject_kind=subject_kind_hint or kind,
                        motion_prompt=motion_prompt, **_identite_du_contrat(_lecture),
                    )["analysis"]
                except Exception:  # noqa: BLE001
                    faithful_analysis = None
            # La composition (source de la description, panne du modèle, contradictions) est rapportée avec l'étape
            # qui la produit : un run qui s'arrête avant le mouvement garde la trace de la panne (contre-preuve du
            # 21/11/2026).
            _compo_flux = ((_lecture or {}).get("prompt_reference") if isinstance(_lecture, dict) else None)
            audit.append({"stage": "flux_prompt_enhanced",
                          "prompt_reference": _compo_flux if isinstance(_compo_flux, dict) else None,
                          "original_chars": len(prompt),
                          "enhanced_chars": len(flux_prompt),
                          "appended_chars": len(flux_prompt) - len(prompt),
                          "faithful_compound": bool(faithful_analysis and faithful_analysis.get("compound")),
                          "faithful_families": (faithful_analysis or {}).get("families"),
                          "faithful_identity": (faithful_analysis or {}).get("identity")})
        _verified_web_ref_path = None
        _ref_denoise_3d = 0.08
        try:
            if str(REPO_ROOT) not in sys.path:
                sys.path.insert(0, str(REPO_ROOT))
            from agi_core.prompt_intelligence import analyze_and_direct_prompt
            # Demande lue : la composition n'a plus besoin du modèle de langage du directeur. Ce second appel ne sert
            # qu'à la référence web vérifiée et au débruitage ; il relançait le 27B (le second « CUDA out of memory »
            # du banc du 21/11/2026). Sans lecture valide, l'ancien comportement est gardé (None : réglage de l'environnement).
            _lecture_valide = isinstance(_lecture, dict) and _lecture.get("source") == "llm"
            _dir_3d = analyze_and_direct_prompt(_strip_internal_ui_diagnostics(prompt).strip(), target_module="3d",
                                                use_llm=(False if _lecture_valide else None))
            _cand_wref = str((_dir_3d or {}).get("verified_web_reference_path") or "").strip()
            _is_style_override_3d = bool(
                (_dir_3d or {}).get("effective_render_mode") == "hybrid_real_to_stylized"
                or (((_dir_3d or {}).get("syntactic_style_clause") or {}).get("has_style_clause")
                    and not (_dir_3d or {}).get("explicit_real_textures_override"))
            )
            _ref_denoise_3d = 0.74 if _is_style_override_3d else 0.08
            if _cand_wref and Path(_cand_wref).is_file():
                _verified_web_ref_path = _cand_wref
                audit.append({"stage": "visual_web_reference_grounded", "path": _verified_web_ref_path, "denoise": _ref_denoise_3d})
        except Exception:  # noqa: BLE001
            _verified_web_ref_path = None

        if multi_view:
            res = synth_multiview(
                flux_prompt, run_id, output_dir=output_dir,
                subject_kind=subject_kind_hint or kind,
                motion_prompt=motion_prompt,
                reference_image=_verified_web_ref_path,
                reference_denoise=_ref_denoise_3d,
            )
        else:
            _k_syn = (subject_kind_hint or kind or "").lower()
            if _verified_web_ref_path:
                res = synth(flux_prompt, run_id, output_dir=output_dir,
                            width=1024, height=1024, steps=20,
                            reference_image=_verified_web_ref_path,
                            reference_denoise=_ref_denoise_3d)
            elif _k_syn in ("character", "humanoid", "creature", "quadruped"):
                res = synth(flux_prompt, run_id, output_dir=output_dir,
                            width=1024, height=1408, steps=20,
                            reference_image=_verified_web_ref_path)
            else:
                res = synth(flux_prompt, run_id, output_dir=output_dir,
                            width=1216, height=1216, steps=20,
                            reference_image=_verified_web_ref_path)
        reference_synth_result = res
        if not res.get("ok") and multi_view and front_ref.is_file() and front_ref.stat().st_size > 50_000:
            # REPLI NON DESTRUCTIF. La synthese multivue echoue des qu'UNE vue
            # derivee diverge (palette/nettete) — alors que la FACE, elle, est
            # bonne et suffit a TRELLIS.2 (qui reconstruit depuis une seule image).
            # Avant, ce cas tuait toute la generation (constate en reel: "back:
            # palette diverges too much from front reference" -> 0 mesh alors que
            # les 4 images etaient produites). On jette les vues divergentes et on
            # continue en single-view au lieu de tout perdre.
            for _bad in (back_ref, left_ref, right_ref):
                try:
                    _bad.unlink(missing_ok=True)
                except Exception:  # noqa: BLE001
                    pass
            multi_view = False
            audit.append({"stage": "multiview_degrade_to_single", "ok": True,
                          "reason": str(res.get("error"))[:200],
                          "note": "vues derivees divergentes jetees; la FACE valide "
                                  "suffit a TRELLIS.2 -> on continue au lieu d'echouer"})
            print("PROGRESS:reference:vues derivees incoherentes -> on garde la face "
                  "et on continue en vue unique", flush=True)
            res = {"ok": True, "degraded_to_single_view": True,
                   "error": None, "elapsed_s": res.get("elapsed_s")}
            reference_synth_result = res
        if not res.get("ok"):
            _record_pipeline_dispatch(run_id, prompt, started_at_iso,
                                      status="blocked",
                                      verdict=f"flux_synth failed: {res.get('error')}")
            return {"ok": False, "error": f"flux_synth failed: {res.get('error')}",
                    "audit_trail": audit}
        audit.append({"stage": "flux_synth", "ok": True,
                      "multi_view": multi_view,
                      "elapsed_s": res.get("elapsed_s"),
                      "seed": res.get("seed"),
                      "attempts": res.get("attempts"),
                      "terminal_recommendation": res.get("terminal_recommendation")})

        # VERROU PERSONNAGE. Quand la recherche web echoue, on tombe sur FLUX qui
        # INVENTE le personnage SANS aucun controle -> il peut sortir un autre perso
        # (la reference "un peu dans le theme mais pas le bon perso" que tu decris).
        # On valide donc la reference FLUX contre la description du perso, et on
        # REGENERE (seed different, cues renforcees) si elle ne correspond pas.
        _k_lock = (subject_kind_hint or kind or "").lower()
        if (not multi_view and not _verified_web_ref_path
                and _k_lock in ("character", "humanoid", "creature")
                and _should_research_reference(prompt) and front_ref.is_file()
                and os.environ.get("AURORA_CHARACTER_LOCK", "1") == "1"):
            try:
                _nm_lock = None
                if compose_faithful_prompt is not None:
                    _idl = compose_faithful_prompt(prompt, **_identite_du_contrat(_lecture))["analysis"].get("identity") or {}
                    _nm_lock = _idl.get("name")
                _desc_lock, _ = _character_visual_desc(_nm_lock or prompt)
                for _try in range(2):
                    _okc, _whyc, _ = _reference_photo_ok(str(front_ref), prompt,
                                                         visual_desc=_desc_lock)
                    audit.append({"stage": "character_lock_check", "attempt": _try,
                                  "ok": _okc, "why": _whyc[:120]})
                    if _okc:
                        break
                    print("PROGRESS:reference:la reference ne correspond pas au "
                          "personnage (%s) -> regeneration renforcee..." % _whyc[:60],
                          flush=True)
                    _fp2 = "%s, %s, EXACTEMENT ce personnage, personnage officiel" % (
                        flux_prompt, _desc_lock or "")
                    _res2 = synth(_fp2, run_id, output_dir=output_dir,
                                  width=1024, height=1408, steps=20,
                                  seed=(1234 + _try * 911))
                    if not _res2.get("ok"):
                        break
            except Exception as _lce:  # noqa: BLE001
                audit.append({"stage": "character_lock_check", "ok": False,
                              "error": repr(_lce)})

    # VALIDATION UTILISATEUR (vert/rouge) de la reference — dans le VRAI chemin.
    # Couvre la ref FLUX inventee ET la ref recuperee sur le web (le cas "il a
    # choppe un autre personnage du meme nom"). Pas la ref fournie via --image
    # (l'utilisateur l'a choisie lui-meme). Regle: une photo ACCEPTEE est
    # VERROUILLEE telle quelle (jamais retouchee). Un REFUS (motif optionnel,
    # COMPRIS: injecte dans le prompt de regeneration) regenere; 3 refus ->
    # echec propre plutot que 20 min de reconstruction sur un mauvais sujet.
    if (os.environ.get("AURORA_REF_CONFIRM") == "1" and front_ref.is_file()
            and input_reference_result is None and not multi_view and sys.stdin.isatty()):
        # LIBERER LA MEMOIRE AVANT D'ATTENDRE. Pendant que l'utilisateur regarde la
        # photo (minutes), FLUX restait residant dans ComfyUI (~15 Go RAM) -> avec le
        # reste du systeme, 30 Go satures -> thrash swap -> ecran fige/noir (constate
        # au journal, mort 05:55 sans OOM kernel). La ref est deja ecrite: on decharge.
        # Un refus rechargera FLUX (plus lent, mais le PC ne gele jamais).
        _free_gpu_before_shape(audit)
        # OUI / NON / PEUT-ETRE (demande de Juan):
        #   OUI       -> la photo est verrouillee, on enchaine.
        #   NON       -> la refusee est SUPPRIMEE immediatement et on regenere.
        #   PEUT-ETRE -> la photo est mise de cote (essais/) et on regenere.
        # Au bout de 5 tentatives sans OUI: s'il y a des "peut-etre", on les
        # met COTE A COTE et l'utilisateur en CHOISIT une; sinon echec propre.
        _essais_dir = Path(output_dir) / "essais"
        _candidats: list = []
        _dec = {"accepted": True, "verdict": "oui"}
        _MAX_TENTATIVES = 5
        for _cft in range(_MAX_TENTATIVES):
            _dec = _interactive_confirm(
                [front_ref], "Cette reference est-elle le bon sujet ?",
                output_dir, run_id, "front", audit, mode="tri")
            if _dec["accepted"]:
                break
            _verdict = _dec.get("verdict") or "non"
            _fb = _dec["reason"]
            if _verdict == "peutetre":
                try:
                    _essais_dir.mkdir(parents=True, exist_ok=True)
                    _cand = _essais_dir / ("essai_%d.png" % (len(_candidats) + 1))
                    shutil.copy2(str(front_ref), str(_cand))
                    _candidats.append(_cand)
                    print("PROGRESS:reference:mise de cote (peut-etre %d/%d) -> "
                          "nouvelle proposition..." % (len(_candidats),
                                                       _MAX_TENTATIVES),
                          flush=True)
                except Exception as _cpe:  # noqa: BLE001
                    audit.append({"stage": "confirm_front_essai", "ok": False,
                                  "error": repr(_cpe)})
            else:
                # NON: suppression IMMEDIATE de la refusee (elle sera de toute
                # facon remplacee, mais rien d'elle ne doit rester sur disque).
                try:
                    front_ref.unlink(missing_ok=True)
                except Exception:  # noqa: BLE001
                    pass
                print("PROGRESS:reference:refusee et supprimee (%s) -> "
                      "regeneration..." % (_fb[:60] or "sans motif"),
                      flush=True)
            if _cft == _MAX_TENTATIVES - 1:
                break
            try:
                _fp_base = flux_prompt  # voie synth: prompt enrichi deja construit
            except NameError:  # voie recherche web: pas encore de prompt FLUX
                # Même voie que la référence d'origine (contrat de lecture, style demandé, pose selon l'animation) :
                # une régénération après refus ne retombe pas sur l'ancienne composition (contre-preuve du 21/11/2026).
                _lu_regen = _lecture if isinstance(_lecture, dict) and _lecture.get("source") == "llm" else None
                _fp_base = enhance_flux_prompt(
                    prompt, motion_prompt=_mouvement_reference,
                    objet_isole=not allow_scene,
                    subject_kind=subject_kind_hint or kind,
                    corps_articule=_corps_articule,
                    framing_type=_framing_type,
                    style_demande=(_lu_regen or {}).get("style"),
                    lecture=_lu_regen)
            _fpc = ("%s. %s. EXACTEMENT le sujet demande." % (_fp_base, _fb)
                    if _fb else _fp_base)
            _resc = synth(_fpc, run_id, output_dir=output_dir,
                          width=1024, height=1408, steps=20,
                          seed=(4242 + _cft * 977))
            if not _resc.get("ok"):
                audit.append({"stage": "confirm_front_regen", "ok": False,
                              "error": _resc.get("error")})
                break
        if not _dec["accepted"] and not _candidats:
            # 31/07 (retour Juan: « au bout de la 3e fois d'un non il genere
            # quand meme »): tous les refus epuises, aucune mise de cote ->
            # on N'IMPOSE RIEN. Arret propre avec les motifs donnes.
            audit.append({"stage": "confirm_front", "ok": False,
                          "refus_epuises": True, "dernier_motif": _fb})
            return {"ok": False,
                    "error": "reference refusee %d fois (%s) — generation "
                             "ARRETEE, aucune image ne sera imposee. Reformulez "
                             "la demande ou fournissez une photo."
                             % (_MAX_TENTATIVES, (_fb or "sans motif")[:120]),
                    "audit_trail": audit}
        if not _dec["accepted"] and _candidats:
            # GALERIE: toutes les "peut-etre" cote a cote, l'utilisateur clique
            # celle qu'il retient puis valide.
            _pick = _interactive_confirm(
                _candidats,
                "Aucun oui franc: cliquez la proposition a retenir, puis validez.",
                output_dir, run_id, "front", audit, mode="choix")
            _idx = _pick.get("choix")
            if isinstance(_idx, int) and 0 <= _idx < len(_candidats):
                shutil.copy2(str(_candidats[_idx]), str(front_ref))
                _dec = {"accepted": True, "verdict": "choix"}
                print("PROGRESS:reference:proposition %d retenue" % (_idx + 1),
                      flush=True)
        # nettoyage: les essais non retenus disparaissent
        try:
            if _essais_dir.is_dir():
                shutil.rmtree(_essais_dir)
        except Exception:  # noqa: BLE001
            pass
        if not _dec["accepted"]:
            return {"ok": False,
                    "error": "reference refusee par l'utilisateur "
                             "(%d tentatives)" % _MAX_TENTATIVES,
                    "audit_trail": audit}

    if multi_view:
        view_paths = {
            "front": front_ref,
            "back": back_ref,
            "left": left_ref,
            "right": right_ref,
        }
        turnaround = audit_multiview_consistency(
            view_paths, subject_kind=subject_kind_hint or kind,
            motion_prompt=motion_prompt,
        )
        audit.append({
            "stage": "turnaround_reference_audit",
            "ok": turnaround.get("ok", False),
            "failures": turnaround.get("failures") or [],
        })
        if not turnaround.get("ok"):
            failures = turnaround.get("failures") or ["turnaround reference audit failed"]
            # Aurora: fallback NON DESTRUCTIF. Avant, on effacait back+left+right et on
            # repassait en single-view -> Hunyuan hallucinait l'arriere A PLAT (ailerons
            # Goldorak en "planches"). Desormais on GARDE front+back (la vraie profondeur
            # avant/arriere), on ne jette que les vues LATERALES (souvent incoherentes).
            # On ne repasse full single-view que si le back est absent.
            back_ok = back_ref.is_file()
            audit.append({
                "stage": "turnaround_reference_audit_fallback",
                "warning": ("audit partiel: on garde front+back, on jette left/right"
                            if back_ok else "audit echoue: back absent -> single view"),
                "failures": failures,
                "kept_back": back_ok,
            })
            for view_path in [left_ref, right_ref]:
                if view_path.is_file():
                    try:
                        view_path.unlink()
                    except Exception:
                        pass
            if not back_ok:
                multi_view = False

    # Stage 2 — Hunyuan3D
    mesh_path = output_dir / f"{run_id}_mesh.glb"

    def _native_ok(_mp):
        if os.environ.get('AURORA_NATIVE_PRECISION') == '1' or os.environ.get('AURORA_MIA_RIG', '1') == '1':
            return True  # Maximum precision and MIA rigging retain native geometry/UVs.
        _mp = str(_mp or "").strip().lower()
        if not _mp:
            return True
        _fluid = ("eau", "coule", "cascade", "vapeur", "fumee", "brume", "goutte",
                  "water", "steam", "smoke", "fog", "led", "clignote", "pulse")
        _rig = ("marche", "court", "danse", "saute", "vole", "nage", "assis",
                "walk", "run", "dance", "jump", "galop", "trot")
        return any(k in _mp for k in _fluid) and not any(k in _mp for k in _rig)

    _keep_native = False
    # Ces deux temoins n'existaient QUE dans la branche de generation: un
    # maillage REUTILISE (mesh deja present) partait donc plus bas sur un nom
    # non defini. Et surtout, un fichier reutilise est une livraison FINIE —
    # le repasser dans la chaine de reparation ecrite pour un atlas brut la
    # detruit (c'est la lecon deja payee sur les textures de service).
    _tache_service = None
    _texture_deja_finie = False
    if not force and mesh_path.is_file() and mesh_path.stat().st_size > 1000:
        audit.append({"stage": "hunyuan3d", "skipped": True,
                      "mesh_path": str(mesh_path),
                      "reason": "mesh exists; pass --force to regenerate"})
        raw_dense_path = Path(str(mesh_path))
        # un mesh present n'est une texture FINIE que s'il porte VRAIMENT de la
        # couleur (baseColorTexture/factor). Sans verifier, la 1re passe qui a
        # echoue la chaine couleur (albedo manquant, TRELLIS ne sort qu'une
        # metallicRoughness) etait "livree finie", la 2e sautait toute la
        # chaine et revenait sur le mesh brut blanc. Mesure 26/09: loutre/fusil
        # sans aucune baseColorTexture -> blanc dans le viewer.
        try:
            _reel_tex = _a_de_la_couleur(str(mesh_path))
        except Exception:  # noqa: BLE001
            _reel_tex = True  # doute -> on garde l'ancien comportement
        _texture_deja_finie = bool(_reel_tex)
        # On RECHARGE l'identifiant de tache ecrit lors de la generation: il ne
        # decrit pas la texture mais le DROIT de riger et d'animer ce maillage
        # sans le re-televerser. Le perdre transformait une reutilisation en
        # personnage fige.
        try:
            _t = mesh_path.with_suffix(".tache")
            if _t.is_file():
                _tache_service = _t.read_text(encoding="utf-8").strip() or None
                if _tache_service:
                    audit.append({"stage": "tache_service_rechargee",
                                  "tache": _tache_service})
        except OSError:
            pass
        _keep_native = _native_ok(motion_prompt)
        if _keep_native:
            audit.append({"stage": "native_quality", "ok": True,
                          "note": "mesh existant reutilise tel quel: aucune etape destructrice "
                                  "(fidelity/taubin/optimize/normal-bake sautes)"})
    else:
        # === STAGE 2 — GENERATEUR 3D NEURAL (TRELLIS.2, repli Hunyuan3D-2) ===
        # Le moteur ne se choisit plus sur des mots de la demande (21/11/2026). Une liste (« car », « voiture »,
        # « machine », « camera »…, cherchés comme sous-chaînes, plus tout sujet classé véhicule, mécanique ou
        # électronique) envoyait ces sujets vers Hunyuan3D-2. Mesuré sur le banc : « un camion de pompiers en
        # low-poly » y est sorti en plaque à la texture en lambeaux (forme « plaque », 100 000 faces), là où la
        # même référence passe par TRELLIS.2 pour tout autre sujet. Un seul moteur principal pour tout sujet ;
        # l'autre sert de repli en cas d'échec, ou quand il est demandé explicitement (--engine hunyuan3d).
        _shape_ok = False
        _primary_engine, _secondary_engine = moteurs_de_forme(_engine_choice)
        if _engine_choice in ("hunyuanworld", "hunyuanworldmirror"):
            print("PROGRESS:engine:Moteur HunyuanWorldMirror (réplication stricte) demandé.", flush=True)

        # VOIE LOCALE PAR DEFAUT (decision du proprietaire, 20/11/2026): rien
        # ne quitte la machine et chaque essai mesure le moteur local seul.
        # Le service distant n'est consulte que sur demande explicite
        # (AURORA_MESHY=1); `meshy_client.voie_autorisee` garde chaque requete.
        _tache_service = None
        if _engine_choice == "auto" and os.environ.get("AURORA_MESHY", "0") == "1":
            try:
                sys.path.insert(0, str(Path(__file__).parent))
                import meshy_client
                _service = meshy_client.joignable()
            except Exception as _mexc:  # noqa: BLE001
                _service = {"ok": False, "motif": repr(_mexc)}
            if _service.get("ok"):
                print("PROGRESS:shape:Atlas construit la geometrie...", flush=True)
                _dire = lambda m: print("PROGRESS:shape:Atlas — %s" % m, flush=True)
                try:
                    if front_ref.is_file():
                        _msh = meshy_client.depuis_image(str(front_ref), mesh_path,
                                                         progression=_dire)
                    else:
                        _msh = meshy_client.depuis_texte(prompt, mesh_path,
                                                         progression=_dire)
                except Exception as _mexc:  # noqa: BLE001
                    _msh = {"ok": False, "erreur": repr(_mexc)}
                audit.append({"stage": "reconstruction", "voie": "service",
                              "ok": bool(_msh.get("ok")),
                              "error": _msh.get("erreur"),
                              "octets": _msh.get("octets")})
                if _msh.get("ok"):
                    _shape_ok = True
                    # L'identifiant de tache ouvre le rig et l'animation sans
                    # avoir a re-televerser le maillage.
                    _tache_service = _msh.get("tache")
                    # PERSISTE A COTE DU MAILLAGE. Sans cela, un maillage
                    # REUTILISE (regeneration sautee) perdait son identifiant:
                    # la mise en pose s'arretait sur "aucune tache de service —
                    # le personnage reste fige" et le sujet ressortait en
                    # T-pose alors qu'il avait ete rige et assis au passage
                    # precedent (mesure du 27/08, 2e essai de la scene VIZION).
                    if _tache_service:
                        try:
                            mesh_path.with_suffix(".tache").write_text(
                                str(_tache_service), encoding="utf-8")
                        except OSError:
                            pass
                    print("PROGRESS:shape:Atlas a pose la geometrie — %.1f Mo"
                          % (_msh["octets"] / 1048576.0), flush=True)
                else:
                    # Un echec du service n'est pas un echec de la generation:
                    # on le dit et on continue sur la voie locale.
                    print("PROGRESS:shape:Atlas — voie distante indisponible (%s), "
                          "il reprend en local" % str(_msh.get("erreur"))[:80],
                          flush=True)
            else:
                audit.append({"stage": "reconstruction", "voie": "locale",
                              "motif": _service.get("motif")})

        def _run_hunyuan3d_engine(front_ref_path: Path, out_mesh_path: Path, prompt_str: str, audit_list: list, octree_res: int = 512, steps: int = 30) -> dict:
            readiness = neural_engine_readiness("hunyuan3d")
            if not readiness.get("available"):
                return {"ok": False, "error": readiness.get("error"),
                        "readiness": readiness}
            _hy_dir = str(REPO_ROOT / "application" / "python-services" / "aurora_hunyuan")
            _hy_wrapper = str(Path(_hy_dir) / "aurora_hunyuan_wrapper.py")
            print(f"PROGRESS:shape:Atlas sculpte le volume ({octree_res} res, {steps} passes) puis les matieres...", flush=True)
            _free_gpu_before_shape(audit_list)
            _hy_cmd = [hunyuan_python(), _hy_wrapper, str(front_ref_path), str(out_mesh_path), "--octree", str(octree_res), "--steps", str(steps), "--device", "cuda"]
            _timeout = int(os.environ.get("AURORA_HUNYUAN_TIMEOUT_S", "3600"))
            try:
                _p = run_neural_process(_hy_cmd, timeout=_timeout, progress_label="Reconstruction Hunyuan3D en cours")
                _res = {}
                for _line in reversed((_p.stdout or "").splitlines()):
                    if _line.startswith("AURORA_HUNYUAN_RESULT:"):
                        try:
                            _res = json.loads(_line[len("AURORA_HUNYUAN_RESULT:"):])
                            break
                        except Exception:
                            pass
                if not _res:
                    _res = {"ok": False, "error": (_p.stderr or _p.stdout or "no output")[-400:]}
                return _res
            except Exception as _exc:
                return {"ok": False, "error": f"Hunyuan3D-2 subprocess failed: {_exc!r}"}

        if not _shape_ok and _primary_engine == "hunyuanworld":
            print("PROGRESS:shape:Atlas sculpte le monde en Splats (HunyuanWorld)...", flush=True)
            _free_gpu_before_shape(audit)
            _hw_wrapper = str(REPO_ROOT / "application" / "python-services" / "run_monobloc_world.py")
            _hw_out = str(mesh_path).replace(".glb", ".ply")
            _hw_cmd = [sys.executable, _hw_wrapper, "--input", str(front_ref), "--output", _hw_out]
            try:
                subprocess.run(_hw_cmd, check=True)
                if Path(_hw_out).is_file():
                    _shape_ok = True
                    mesh_path = Path(_hw_out)
                    audit.append({"stage": "hunyuanworld", "ok": True, "mesh_path": str(mesh_path)})
            except Exception as e:
                audit.append({"stage": "hunyuanworld", "ok": False, "error": str(e)})

        if not _shape_ok and _primary_engine == "hunyuan3d":
            _hy = _run_hunyuan3d_engine(front_ref, mesh_path, prompt, audit)
            if _hy.get("ok") and mesh_path.is_file() and mesh_path.stat().st_size > 1000:
                _shape_ok = True
                audit.append({"stage": "hunyuan3d", "ok": True, "mesh_path": str(mesh_path),
                              "faces": _hy.get("faces"), "verts": _hy.get("verts"),
                              "elapsed_s": _hy.get("elapsed_s")})
                print(f"PROGRESS:shape:Atlas a pose la geometrie — {_hy.get('faces') or '?'} faces", flush=True)
            else:
                print(f"PROGRESS:shape:Atlas change de methode ({_hy.get('error')})...", flush=True)
                audit.append({"stage": "hunyuan3d", "ok": False, "error": _hy.get("error")})

        _trellis_ok = False
        _trellis_available = False
        if not _shape_ok:
            try:
                _tr_dir = str(REPO_ROOT / "application" / "python-services" / "aurora_hunyuan")
                if _tr_dir not in sys.path:
                    sys.path.insert(0, _tr_dir)
                _trellis_available = trellis_is_available()
                if _trellis_available:
                    _flat_art = False
                    _mv_on = (os.environ.get("AURORA_MVADAPTER_MV", "1") == "1"
                              and multi_view is not False and not _user_extra_views and not _anat_sujets)
                    if _mv_on and front_ref.is_file():
                        try:
                            from vlm_judge import ask_vlm as _avlm
                            _sty = _avlm(
                                [str(front_ref)],
                                "Cette image est-elle un personnage/objet STYLISE "
                                "(cartoon, anime, aplat de couleurs, contours "
                                "dessines) plutot qu'une photo realiste ? Reponds "
                                "JSON: {\"stylise\": true|false}",
                                schema_hint='{"stylise": true|false}')
                            if isinstance(_sty, dict) and _sty.get("stylise") is True:
                                _flat_art = True
                                _mv_on = True
                                print("PROGRESS:reference:aplat 2D detecte -> "
                                      "VOLUMISATION par vues derivees (identite "
                                      "ancree sur la reference pour volume 3D 360°)",
                                      flush=True)
                                audit.append({"stage": "mvadapter_multiview",
                                              "stylise": True, "flat_art": True,
                                              "note": "volumisation MV (aplat 2D)"})
                        except Exception:  # noqa: BLE001
                            pass
                # === ARBRE DE DECISION toutes-poses (01/08, etape 5) ===
                # Des FAITS mesures decident de la route — plus jamais une
                # derivation condamnee d'avance.
                _upright_angle = 0.0
                if _mv_on and _framing_type in {"bust_portrait", "head_closeup"} and not _flat_art:
                    _mv_on = False
                    audit.append({
                        "stage": "arbre_decision_framing",
                        "mv_on": False,
                        "framing_type": _framing_type,
                        "is_real_human": _is_real_human,
                    })
                    print("PROGRESS:reference:cadrage %s -> MONO-VUE "
                          "(respect strict du cadrage portrait/buste sans inventer de jambes)"
                          % _framing_type, flush=True)
                if _mv_on and front_ref.is_file():
                    try:
                        from pose_analyse import analyser as _pan
                        _pa = _pan(str(front_ref))
                        audit.append({"stage": "arbre_decision", **_pa})
                        if _pa.get("ok"):
                            if (_pa.get("tronque") or _pa.get("plein_cadre")) and not _flat_art:
                                _mv_on = False
                                print("PROGRESS:reference:sujet tronque/plein-cadre "
                                      "-> MONO-VUE (deriver inventerait le hors-champ)",
                                      flush=True)
                            elif _pa.get("portrait_serre_indice") and not _flat_art:
                                if _is_real_human:
                                    _mv_on = False
                                    print("PROGRESS:reference:portrait humain serre -> "
                                          "MONO-VUE (identite faciale preservee)", flush=True)
                                else:
                                    try:
                                        from vlm_judge import ask_vlm as _pvlm
                                        _pf = _pvlm([str(front_ref)],
                                                    "Est-ce un PORTRAIT SERRE (tete/buste "
                                                    "occupant l'essentiel du cadre) ? JSON: "
                                                    "{\"portrait_serre\": true|false}",
                                                    schema_hint='{"portrait_serre": true|false}')
                                        if isinstance(_pf, dict) and _pf.get("portrait_serre") is True:
                                            _mv_on = False
                                            print("PROGRESS:reference:portrait serre -> "
                                                  "MONO-VUE (la derivation plein-pied "
                                                  "detruirait le visage)", flush=True)
                                    except Exception:  # noqa: BLE001
                                        pass
                            _kind_redressable = (subject_kind_hint or kind or "").lower() in (
                                "character", "creature", "personnage", "body_part")
                            if not _kind_redressable and not _pa.get("pose_canonique"):
                                audit.append({"stage": "arbre_decision",
                                              "note": "objet allonge: axe horizontal = "
                                                      "canonique, aucun redressement"})
                            if (_mv_on and _kind_redressable and not _flat_art
                                    and not _pa.get("pose_canonique")):
                                if _pa.get("pca_stable"):
                                    # REDRESSEMENT 2D REVERSIBLE (etape 6): on
                                    # derive et reconstruit en canonique, la
                                    # rotation inverse sera ecrite dans le GLB.
                                    _upright_angle = float(_pa.get("angle_vertical_deg") or 0.0)
                                    print("PROGRESS:reference:pose inclinee (%.0f deg) "
                                          "-> redressement reversible avant derivation"
                                          % _upright_angle, flush=True)
                                    try:
                                        from PIL import Image as _ImU
                                        _imu = _ImU.open(str(front_ref))
                                        _imu = _imu.rotate(-_upright_angle, expand=True,
                                                           fillcolor=(0, 0, 0, 0) if "A" in _imu.getbands() else None)
                                        _up_ref = output_dir / ("%s_reference_redresse.png" % run_id)
                                        _imu.save(str(_up_ref))
                                        front_ref_derivation = _up_ref
                                    except Exception:  # noqa: BLE001
                                        _upright_angle = 0.0
                                        front_ref_derivation = front_ref
                                else:
                                    # ETAPE 7: proposer de FOURNIR une 2e photo
                                    # (vraie vue > vue devinee), sinon mono-vue.
                                    _mv_on = False
                                    if os.environ.get("AURORA_REF_CONFIRM") == "1":
                                        _d2 = _interactive_confirm(
                                            [str(front_ref)],
                                            "Pose difficile a deriver. Une 2e photo "
                                            "sous un autre angle rendrait le volume "
                                            "exact — joignez-la via le bouton, ou "
                                            "Accepter pour continuer en mono-vue.",
                                            output_dir, run_id, "photo2", audit,
                                            mode="photo")
                                        _p2 = _d2.get("photo")
                                        if _p2 and os.path.isfile(_p2):
                                            _dst2 = output_dir / ("%s_reference_v2.png" % run_id)
                                            try:
                                                from PIL import Image as _I2, ImageOps as _IO2
                                                _im2 = _IO2.exif_transpose(_I2.open(_p2))
                                                _im2.save(str(_dst2))
                                                _user_extra_views.append(str(_dst2))
                                                os.environ["AURORA_TRELLIS2_MULTIVIEW"] = "1"
                                                print("PROGRESS:reference:2e photo recue "
                                                      "-> vraies vues, derivation sautee",
                                                      flush=True)
                                            except Exception:  # noqa: BLE001
                                                pass
                                    if not _user_extra_views:
                                        print("PROGRESS:reference:pose non canonique et "
                                              "axe instable -> MONO-VUE", flush=True)
                    except Exception as _pae:  # noqa: BLE001
                        audit.append({"stage": "arbre_decision", "ok": False,
                                      "error": repr(_pae)})
                if "front_ref_derivation" not in dir():
                    front_ref_derivation = front_ref
                if _mv_on and front_ref.is_file():
                    try:
                        sys.path.insert(0, str(Path(__file__).parent))
                        import mvadapter_multiview as _mv
                        if _mv.available():
                            # LIBERER LA VRAM D'ABORD. MV-Adapter charge SDXL (~15 Go);
                            # si FLUX/ComfyUI (~12 Go) est encore resident, la carte 16 Go
                            # sature -> GEL du PC. On evince ComfyUI+Ollama avant.
                            # 03/08: la description de pose (qwen-vl 7 Go)
                            # doit se faire AVANT l'eviction — elle re-polluait
                            # la carte juste apres l'attente VRAM -> OOM SDXL.
                            _pose_desc = ""
                            try:
                                from vlm_judge import ask_vlm as _pv
                                _pr = _pv([str(front_ref)],
                                          "Decris la POSE du sujet en UNE courte "
                                          "phrase anglaise factuelle (ex: 'lying "
                                          "on his side, head tilted, eyes "
                                          "closed'). JSON: {\"pose\": \"...\"}",
                                          schema_hint='{"pose": "..."}')
                                if isinstance(_pr, dict):
                                    _pose_desc = str(_pr.get("pose") or "")[:120]
                            except Exception:  # noqa: BLE001
                                pass
                            _free_gpu_before_shape(audit)
                            # 03/08 (volu4): l'eviction est ASYNCHRONE — SDXL
                            # plein-GPU (15,8 Go) chargeait pendant que qwen-vl
                            # (7 Go) se videait encore -> OOM sur GPU pourtant
                            # libre 30 s plus tard. On attend la VRAM REELLE.
                            try:
                                for _w in range(24):
                                    _sm = subprocess.run(
                                        ["nvidia-smi", "--query-gpu=memory.used",
                                         "--format=csv,noheader,nounits"],
                                        capture_output=True, text=True, timeout=10)
                                    _used = int((_sm.stdout or "9999").strip().splitlines()[0])
                                    if _used < 2500:
                                        break
                                    print("PROGRESS:reference:attente liberation "
                                          "VRAM (%d Mio occupes)..." % _used,
                                          flush=True)
                                    time.sleep(5)
                            except Exception:  # noqa: BLE001
                                pass
                            print("PROGRESS:shape:Atlas prend plusieurs vues coherentes "
                                  "pour lever l'ambiguite de profondeur...", flush=True)
                            # Lot de vues derivees DEPUIS la photo acceptee. Si l'UI est
                            # la (--confirm-ref), on demande "ce lot convient-il ?" —
                            # refus (motif compris) = nouvelles vues; 3 refus = repli
                            # front-only (jamais un lot refuse dans la reconstruction).
                            _mv_seed = 42
                            _mv_text = prompt
                            _photo_reelle = bool(images)
                            # 31/07 (retour Juan: « les 3 refus sont juste 3x
                            # les memes derives »): re-deriver avec un autre
                            # seed reproduit le meme echec. UN lot; refuse =>
                            # question mono-vue/arret immediatement. +1 de
                            # marge (jamais un nouveau LOT au meme seed): les
                            # deux "continue" plus bas (OOM, ref_scale 1.3)
                            # sont chacun un essai UNIQUE avec un PARAMETRE
                            # different, pas un reroll — sans cette marge la
                            # borne par defaut (1) les rendait tous deux
                            # inertes (le continue terminait la boucle au lieu
                            # de relancer, verifie: aucun 2e appel i2mv trace).
                            for _lot_try in range(int(os.environ.get("AURORA_MV_LOTS", "1")) + 1):
                                _mvr = _mv.generate(str(front_ref_derivation), str(output_dir),
                                                    "%s_reference" % run_id,
                                                    text=_mv_text, seed=_mv_seed,
                                                    pose_desc=_pose_desc,
                                                    photo_reelle=_photo_reelle,
                                                    pick=([0, 2, 3] if _flat_art else None))
                                if not _mvr.get("ok"):
                                    audit.append({"stage": "mvadapter_multiview",
                                                  "ok": False,
                                                  "error": _mvr.get("error")})
                                    # 03/08 (volu3): OOM VRAM transitoire (le
                                    # bureau tenait la carte). UNE relance
                                    # apres re-eviction + 30 s.
                                    if "out of memory" in str(_mvr.get("error", "")).lower() \
                                            and _lot_try == 0:
                                        print("PROGRESS:reference:VRAM saturee "
                                              "pour les vues — re-eviction et "
                                              "nouvel essai dans 30 s (fermez "
                                              "les applis GPU)", flush=True)
                                        _free_gpu_before_shape(audit)
                                        time.sleep(30)
                                        continue
                                    if _flat_art:
                                        # un aplat SANS vues volumiques ne peut
                                        # donner qu'une carte: on refuse TOUT DE
                                        # SUITE au lieu de bruler 3 h.
                                        return {"ok": False,
                                                "error": "aplat 2D: vues "
                                                         "volumiques impossibles "
                                                         "(%s) — liberez la VRAM "
                                                         "(fermez navigateur/"
                                                         "applis GPU) et relancez"
                                                         % str(_mvr.get("error"))[:120],
                                                "audit_trail": audit}
                                    break
                                audit.append({"stage": "mvadapter_multiview", "ok": True,
                                              "views": len(_mvr.get("views") or []),
                                              "azimuths": _mvr.get("azimuths"),
                                              "attempt": _lot_try})
                                # CONTROLE QUALITE AUTOMATIQUE. Ce chemin envoyait les
                                # vues derivees dans TRELLIS.2 sans AUCUNE verification:
                                # une vue delirante (sujet fondu, en miettes, couleurs
                                # parties) ruinait toute la reconstruction. On jette les
                                # vues defectueuses; s'il n'en reste aucune, on repart
                                # sur la face seule plutot que d'empoisonner le modele.
                                _good_views = []
                                # ETAPE 8: porte CHIFFREE (cosinus CLIP) avant
                                # le juge VLM — l'ecart d'embedding attrape
                                # l'« autre personne » que l'oeil VLM rate.
                                _cos_par_vue = {}
                                try:
                                    _sim_cmd = [sys.executable,
                                                str(Path(__file__).parent / "auto_tag_images.py"),
                                                "--similarity-ref", str(front_ref_derivation),
                                                "--images"] + [str(v) for v in (_mvr.get("views") or [])]
                                    _sp2 = subprocess.run(_sim_cmd, capture_output=True,
                                                          text=True, timeout=600)
                                    for _l in reversed((_sp2.stdout or "").splitlines()):
                                        if _l.strip().startswith("{"):
                                            _sj = json.loads(_l)
                                            if _sj.get("ok"):
                                                _cos_par_vue = {str(v): c for v, c in
                                                                zip(_mvr.get("views") or [],
                                                                    _sj.get("cosinus") or [])}
                                            break
                                    if _cos_par_vue:
                                        audit.append({"stage": "porte_coherence_clip",
                                                      "cosinus": {Path(k).name: round(v, 3)
                                                                  for k, v in _cos_par_vue.items()}})
                                except Exception:  # noqa: BLE001
                                    pass
                                def _meme_sujet(_vp):
                                    _c = _cos_par_vue.get(str(_vp))
                                    if _c is not None and _c < float(os.environ.get(
                                            "AURORA_COHERENCE_COS", "0.60")):
                                        print("PROGRESS:reference:vue rejetee par la "
                                              "porte chiffree (cos=%.2f < 0.60)" % _c,
                                              flush=True)
                                        return False
                                    try:
                                        from vlm_judge import ask_vlm as _iv
                                        _r = _iv([str(front_ref), str(_vp)],
                                                 "Image 1 = reference. Image 2 = "
                                                 "vue derivee sous un autre angle. "
                                                 "Est-ce le MEME sujet (meme "
                                                 "personne/creature, memes couleurs, "
                                                 "memes attributs — ailes, coiffure, "
                                                 "vetements) ? JSON: "
                                                 "{\"meme_sujet\": true|false}",
                                                 schema_hint='{"meme_sujet": true|false}')
                                        return not (isinstance(_r, dict)
                                                    and _r.get("meme_sujet") is False)
                                    except Exception:  # noqa: BLE001
                                        return True
                                for _v in (_mvr.get("views") or []):
                                    _why = _derived_view_defects(str(front_ref), str(_v))
                                    if _why:
                                        print("PROGRESS:reference:vue derivee jetee (%s)"
                                              % _why, flush=True)
                                        audit.append({"stage": "mv_view_rejected",
                                                      "view": os.path.basename(str(_v)),
                                                      "reason": _why})
                                        # une vue rejetee SUPPRIMEE tout de
                                        # suite: laissee sur disque, elle
                                        # partait dans la livraison comme
                                        # "reference retenue" (damier livre).
                                        try:
                                            os.remove(str(_v))
                                        except OSError:
                                            pass
                                    else:
                                        if _meme_sujet(_v):
                                            _good_views.append(_v)
                                        else:
                                            print("PROGRESS:reference:vue derivee "
                                                  "rejetee (pas le meme sujet que "
                                                  "la reference)", flush=True)
                                            try:
                                                Path(_v).unlink(missing_ok=True)
                                            except Exception:  # noqa: BLE001
                                                pass
                                if not _good_views:
                                    # ETAPE 8b: rejets d'identite => UNE relance
                                    # avec la reference RENFORCEE (ref_scale
                                    # 1.3), MEME seed — re-seeder rejoue le
                                    # meme echec (prouve le 31/07).
                                    if os.environ.get("AURORA_MV_REF_SCALE") != "1.3":
                                        os.environ["AURORA_MV_REF_SCALE"] = "1.3"
                                        print("PROGRESS:reference:vues rejetees -> "
                                              "relance avec reference renforcee "
                                              "(ref_scale 1.3, meme seed)", flush=True)
                                        audit.append({"stage": "mvadapter_multiview",
                                                      "all_views_rejected": True,
                                                      "relance_ref_scale": 1.3})
                                        continue
                                    print("PROGRESS:reference:toutes les vues derivees sont "
                                          "inexploitables -> reconstruction depuis la face seule",
                                          flush=True)
                                    audit.append({"stage": "mvadapter_multiview", "ok": False,
                                                  "all_views_rejected": True,
                                                  "attempt": _lot_try})
                                    continue
                                _mvr["views"] = _good_views
                                if os.environ.get("AURORA_REF_CONFIRM") != "1":
                                    os.environ["AURORA_TRELLIS2_MULTIVIEW"] = "1"
                                    break
                                _lot = ([str(front_ref)]
                                        + [str(v) for v in _good_views])
                                _dlc = _interactive_confirm(
                                    _lot,
                                    "Ce lot de vues (derivees de la photo acceptee) convient-il ?",
                                    output_dir, run_id, "lot", audit)
                                if _dlc["accepted"]:
                                    # 31/07: tri IMAGE PAR IMAGE — l'utilisateur
                                    # peut jeter certaines vues du lot; on ne
                                    # garde que les siennes (index 0 = face).
                                    _jet = _dlc.get("jetees") or []
                                    if _jet:
                                        _gardees = [v for _iv, v in enumerate(_good_views)
                                                    if (_iv + 1) not in _jet]
                                        for _iv, v in enumerate(_good_views):
                                            if (_iv + 1) in _jet:
                                                try:
                                                    Path(v).unlink(missing_ok=True)
                                                except Exception:  # noqa: BLE001
                                                    pass
                                        _mvr["views"] = _gardees
                                        print("PROGRESS:reference:tri du lot — %d "
                                              "vue(s) gardee(s), %d jetee(s)"
                                              % (len(_gardees), len(_jet)), flush=True)
                                        if not _gardees:
                                            os.environ.pop("AURORA_TRELLIS2_MULTIVIEW", None)
                                            break
                                    os.environ["AURORA_TRELLIS2_MULTIVIEW"] = "1"
                                    break
                                _mv_seed += 1013 + _lot_try
                                if _dlc["reason"]:
                                    _mv_text = "%s. %s" % (prompt, _dlc["reason"])
                                print("PROGRESS:reference:lot refuse -> nouvelles vues derivees...",
                                      flush=True)
                            else:
                                os.environ.pop("AURORA_TRELLIS2_MULTIVIEW", None)
                                audit.append({"stage": "mvadapter_multiview", "ok": False,
                                              "user_refused_lots": True,
                                              "note": "repli front-only (la face acceptee reste la seule source)"})
                                _suite = _interactive_confirm(
                                    [str(front_ref)],
                                    "Vues derivees refusees. CONTINUER avec la "
                                    "face seule (mono-vue) ? Accepter = oui; "
                                    "Non = ARRET complet de la generation.",
                                    output_dir, run_id, "monovue", audit)
                                if not _suite["accepted"]:
                                    return {"ok": False,
                                            "error": "generation arretee a votre "
                                                     "demande apres refus des vues "
                                                     "derivees (rien n'a ete impose)",
                                            "audit_trail": audit}
                                print("PROGRESS:reference:vos refus ont elimine "
                                      "les vues derivees — reconstruction depuis "
                                      "la FACE SEULE (validee par vous)", flush=True)
                    except Exception as _mve:  # noqa: BLE001
                        audit.append({"stage": "mvadapter_multiview", "ok": False,
                                      "error": repr(_mve)})
                print("PROGRESS:shape:Atlas construit la geometrie et les matieres depuis la reference...", flush=True)
                _free_gpu_before_shape(audit)  # libere ComfyUI/FLUX/Ollama avant TRELLIS
                # SOUS-PROCESS dedie: env propre (CUDA_HOME/nvcc pour le JIT nvdiffrast) et
                # surtout la VRAM du modele 4B (~11 Go) est 100% liberee a la sortie. En
                # in-process le modele restait cache -> OOM du repli Hunyuan -> rescue CPU tres lent.
                # 01/08 (2e OOM cgroup mesure a 23,5 Go): parent et TRELLIS
                # partagent le MEME plafond — on vide le parent (rembg/torch/
                # caches) avant de ceder la place a l'enfant.
                try:
                    import gc as _gc
                    for _mod in ("rembg", "torch"):
                        _m = sys.modules.get(_mod)
                        if _m is not None and _mod == "torch":
                            try:
                                _m.cuda.empty_cache()
                            except Exception:  # noqa: BLE001
                                pass
                    _gc.collect()
                except Exception:  # noqa: BLE001
                    pass
                _wrapper = str(Path(_tr_dir) / "aurora_trellis_wrapper.py")
                _tr_env = {**os.environ}
                _tr_env.setdefault("CUDA_HOME", "/usr/local/cuda-12.8")
                _tr_env["PATH"] = "/usr/local/cuda-12.8/bin" + os.pathsep + _tr_env.get("PATH", "")
                _tr_env.setdefault("ATTN_BACKEND", "xformers")
                if _framing_type:
                    _tr_env["AURORA_FRAMING_TYPE"] = _framing_type
                _tr_env["AURORA_IS_REAL_HUMAN"] = "1" if _is_real_human else "0"
                # TRI DE VISIBILITÉ (21/11/2026) : décidé par la lecture de la demande et l'interrupteur, jamais
                # hérité en silence de l'environnement (un « 1 » résiduel effacerait le contenu d'un verre).
                _lecture_gen = _LECTURES_DEMANDE.get(run_id) or _lecture
                _tri_vis = decider_tri_visibilite(_lecture_gen)
                _tr_env["AURORA_PAROI_EXTERIEURE"] = "1" if _tri_vis["demande"] else "0"
                audit.append({"stage": "tri_visibilite", **_tri_vis})
                print("PROGRESS:shape:tri de visibilité %s — %s" % ("demandé" if _tri_vis["demande"] else "non demandé",
                                                                    _tri_vis["raison"][:160]), flush=True)
                # USAGE JEU : la cible de triangles de l'export est le seuil du contrôle jeu.triangles du juge.
                _cible_usage = cible_triangles_usage(_lecture_gen)
                _usages_denses = usages_a_densite_propre(_lecture_gen)
                if _cible_usage is not None and _usages_denses:
                    # Le film ou l'impression, dits avec le jeu, gardent leur densité : l'export reste dense et le
                    # fichier du jeu est ramené au budget à la livraison (`_tenir_les_usages`).
                    audit.append({"stage": "cible_usage", "ok": True, "skipped": True, **_cible_usage,
                                  "motif": "usage(s) %s aussi dit(s) : export dense, budget du jeu tenu à la "
                                           "livraison" % ", ".join(_usages_denses)})
                    _cible_usage = None
                if _cible_usage is not None:
                    if _cible_usage.get("cible"):
                        _tr_env["AURORA_TRELLIS2_DECIMATION"] = str(int(_cible_usage["cible"]))
                    audit.append({"stage": "cible_usage", "ok": bool(_cible_usage.get("cible")), **_cible_usage})
                    print("PROGRESS:shape:usage jeu — cible d'export %s triangles (%s)"
                          % (_cible_usage.get("cible"), _cible_usage.get("cle")), flush=True)
                _tr = {}
                try:
                    _free_req = urllib.request.Request(
                        "http://127.0.0.1:8188/free",
                        data=json.dumps({"unload_models": True, "free_memory": True}).encode("utf-8"),
                        headers={"Content-Type": "application/json"}, method="POST")
                    with urllib.request.urlopen(_free_req, timeout=30) as _fr:
                        _fr.read()
                    print("PROGRESS:memoire:memoire liberee avant la construction", flush=True)
                except Exception:  # noqa: BLE001
                    pass
                try:
                    with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=10) as _pr:
                        _loaded = json.loads(_pr.read().decode("utf-8")).get("models", [])
                    for _lm in _loaded:
                        _ur = urllib.request.Request(
                            "http://127.0.0.1:11434/api/generate",
                            data=json.dumps({"model": _lm.get("name"), "keep_alive": 0}).encode("utf-8"),
                            headers={"Content-Type": "application/json"}, method="POST")
                        with urllib.request.urlopen(_ur, timeout=30) as _uresp:
                            _uresp.read()
                    if _loaded:
                        print("PROGRESS:memoire:%d modele(s) decharges avant la construction" % len(_loaded), flush=True)
                except Exception:  # noqa: BLE001
                    pass
                # ECHELLE ANTI-GEL (gel du 24/07, Xid 109 pendant les
                # materiaux avec 22 Go en swap): si le systeme est DEJA charge
                # en entrant dans TRELLIS, on reduit la texture au lieu de
                # tenter le 16K — un modele livre en 8K vaut mieux qu'un PC
                # gele a 90% de l'etape. Seuil AURORA_SWAP_LADDER_GB (12 Go).
                try:
                    with open("/proc/meminfo", "r", encoding="utf-8") as _fh:
                        _mi = {l.split(":")[0]: l.split()[1] for l in _fh if ":" in l}
                    _swap_used_gb = (float(_mi.get("SwapTotal", 0))
                                     - float(_mi.get("SwapFree", 0))) / 1048576.0
                except Exception:  # noqa: BLE001
                    _swap_used_gb = 0.0
                # 30/07: seuil recalcule pour le swap 64 Go (il datait des
                # 8-32 Go: a 12 Go on degradait la texture alors que la
                # machine avait 50 Go de marge).
                _ladder = float(os.environ.get("AURORA_SWAP_LADDER_GB", "30"))
                if _swap_used_gb > _ladder:
                    # 31/07 (doctrine Juan): on ne BAISSE JAMAIS la qualite en
                    # silence. Au lieu de degrader la texture, on ATTEND que la
                    # memoire se libere (les modeles Ollama/FLUX expirent en
                    # ~60 s, le swap se draine), en informant. Degradation
                    # seulement si AURORA_QUALITE_MAX=0 explicitement.
                    if os.environ.get("AURORA_QUALITE_MAX", "1") == "1":
                        _attente_max = float(os.environ.get("AURORA_ATTENTE_MEMOIRE_S", "900"))
                        _t0_att = time.time()
                        while _swap_used_gb > _ladder and time.time() - _t0_att < _attente_max:
                            print("PROGRESS:memoire:swap a %.1f Go — ATTENTE de la "
                                  "liberation memoire (%.0f s) au lieu de reduire la "
                                  "texture" % (_swap_used_gb, time.time() - _t0_att),
                                  flush=True)
                            time.sleep(20)
                            try:
                                with open("/proc/meminfo", "r", encoding="utf-8") as _fh2:
                                    _mi2 = {l.split(":")[0]: l.split()[1] for l in _fh2 if ":" in l}
                                _swap_used_gb = (int(_mi2.get("SwapTotal", 0))
                                                 - int(_mi2.get("SwapFree", 0))) / 1048576.0
                            except Exception:  # noqa: BLE001
                                break
                        audit.append({"stage": "texture_ladder", "attente_s": round(time.time() - _t0_att),
                                      "swap_gb": round(_swap_used_gb, 1),
                                      "texture": os.environ.get("AURORA_TRELLIS2_TEXTURE", "max"),
                                      "qualite_conservee": True})
                        print("PROGRESS:memoire:on continue en QUALITE MAX (swap %.1f Go)"
                              % _swap_used_gb, flush=True)
                    else:
                        os.environ["AURORA_TRELLIS2_TEXTURE"] = "4096"
                        os.environ["AURORA_TRELLIS2_16K"] = "0"
                        print("PROGRESS:memoire:swap deja a %.1f Go — texture reduite "
                              "a 4K (AURORA_QUALITE_MAX=0)" % _swap_used_gb, flush=True)
                        audit.append({"stage": "texture_ladder", "swap_gb": round(_swap_used_gb, 1),
                                      "texture": "4096", "seize_k": False})
                try:
                    # GARDE RAM GLOBALE (01/08, preuve journal 15:53: OOM
                    # noyau declenche par VS Code, victime = TRELLIS a 25 Go
                    # apres 1 h de calcul). Sur 30 Go physiques, TRELLIS +
                    # bureau charge ne tiennent pas ENSEMBLE. Doctrine: on
                    # n'abaisse pas la qualite et on ne meurt pas — on ATTEND
                    # la RAM en le disant clairement.
                    try:
                        # 03/08: 26,5 Go exigeait plus que le repos de CETTE machine (25,6
                        # libres a vide) — 30 min d'attente perdues a chaque run. Le pic
                        # mesure (TRELLIS 24,5 + parent) tient dans 25 Go + swap cgroup.
                        # 03/08 b: en passe de PEINTURE le parent porte deja le maillage
                        # (10 M faces ~1,5 Go) — 24,4 Go libres est un etat SAIN a ce
                        # stade. 23,5 Go couvre le pic peinture mesure sans bloquer.
                        _besoin_mb = float(os.environ.get("AURORA_RAM_REQUISE_MB", "8000"))
                        _t0_ram = time.time()
                        while time.time() - _t0_ram < float(os.environ.get(
                                "AURORA_RAM_ATTENTE_MAX_S", "1800")):
                            with open("/proc/meminfo", "r", encoding="utf-8") as _mf:
                                _mi3 = {l.split(":")[0]: int(l.split()[1])
                                        for l in _mf if ":" in l}
                            _dispo_mb = _mi3.get("MemAvailable", 0) / 1024.0
                            if _dispo_mb >= _besoin_mb:
                                break
                            print("PROGRESS:memoire:RAM insuffisante pour la "
                                  "reconstruction (%.1f Go libres, besoin ~%.1f) "
                                  "— FERMEZ des applications (navigateur, "
                                  "VS Code...) ou j'attends (%.0f s)"
                                  % (_dispo_mb / 1024, _besoin_mb / 1024,
                                     time.time() - _t0_ram), flush=True)
                            time.sleep(15)
                        else:
                            print("PROGRESS:memoire:attente RAM epuisee — je "
                                  "tente quand meme (risque d'arret par le "
                                  "noyau si le bureau reste charge)", flush=True)
                    except Exception:  # noqa: BLE001
                        pass
                    _tr_src = front_ref_derivation if _upright_angle else front_ref
                    if _flat_art and not _anat_sujets and not _user_extra_views:
                        try:
                            import shutil as _shv
                            _stem0 = str(output_dir / ("%s_reference" % run_id))
                            _volu = output_dir / ("%s_reference_volu.png" % run_id)
                            if os.path.isfile(_stem0 + "_v2.png"):
                                _shv.copyfile(_stem0 + "_v2.png", str(_volu))
                                for _a, _b in (("_v3.png", "_volu_v2.png"),
                                               ("_v4.png", "_volu_v3.png")):
                                    if os.path.isfile(_stem0 + _a):
                                        _shv.copyfile(_stem0 + _a,
                                                      str(output_dir / ("%s_reference%s" % (run_id, _b))))
                                _tr_src = _volu
                                print("PROGRESS:shape:face volumisee retenue "
                                      "pour la reconstruction (aplat 2D)",
                                      flush=True)
                        except Exception as _fve:  # noqa: BLE001
                            audit.append({"stage": "volumisation", "ok": False,
                                          "error": repr(_fve)})
                    _multi_chars = []
                    if os.environ.get("AURORA_MULTI_CHARACTER_3D", "1") == "1":
                        try:
                            from trellis_multi_character import (
                                detect_and_crop_characters as _dcc,
                                merge_character_glbs as _mcg,
                            )
                            _multi_chars = _dcc(str(_tr_src), str(output_dir), run_id)
                        except Exception as _mce:  # noqa: BLE001
                            audit.append({"stage": "multi_character_detect", "ok": False, "error": repr(_mce)})
                    if len(_multi_chars) >= 2:
                        print(f"PROGRESS:shape:{len(_multi_chars)} personnages cote a cote detectes — reconstruction 3D individuelle pleine resolution...", flush=True)
                        _mc_ok = True
                        _peak_vram = 0.0
                        _mc_env = {
                            **_tr_env,
                            "AURORA_TRELLIS2_TEXTURE": os.environ.get("AURORA_TRELLIS2_MC_TEXTURE", "4096"),
                            "AURORA_TRELLIS2_DECIMATION": os.environ.get("AURORA_TRELLIS2_MC_DECIMATION", "500000"),
                        }
                        if _cible_usage is not None and _cible_usage.get("cible"):
                            # Le juge compte les triangles du fichier COMPOSÉ : la cible se partage entre les
                            # personnages (définition : la somme des parts ne dépasse pas la cible).
                            _part_mc = max(1, int(_cible_usage["cible"]) // len(_multi_chars))
                            _mc_reglee = str(_mc_env["AURORA_TRELLIS2_DECIMATION"]).strip()
                            _mc_env["AURORA_TRELLIS2_DECIMATION"] = str(min(
                                _part_mc, int(_mc_reglee) if _mc_reglee.isdigit() else _part_mc))
                            audit.append({"stage": "cible_usage", "ok": True, "par_personnage": _part_mc,
                                          "personnages": len(_multi_chars), "cle": _cible_usage.get("cle")})
                        for _ci in _multi_chars:
                            _c_idx = _ci["index"] + 1
                            if not force and os.path.isfile(_ci["glb_path"]) and os.path.getsize(_ci["glb_path"]) > 100_000:
                                print(f"PROGRESS:shape:personnage {_c_idx}/{len(_multi_chars)} deja present — reutilisation...", flush=True)
                                _ctr = {"ok": True, "peak_vram_gb": 0.0}
                                continue
                            print(f"PROGRESS:shape:reconstruction 3D du personnage {_c_idx}/{len(_multi_chars)}...", flush=True)
                            _anat_i = (_anat_sujets or {}).get(_ci["index"]) or {}
                            _c_face = str(_anat_i.get("face_3d") or "")
                            if _c_face and os.path.isfile(_c_face):
                                try:
                                    shutil.copyfile(_c_face, _ci["ref_path"])
                                except Exception:
                                    pass
                            _c_extras = [
                                str(_ev)
                                for _ev in (_anat_i.get("extra_views") or [])
                                if _ev and os.path.isfile(str(_ev))
                            ]
                            _c_cmd = [trellis_python(), _wrapper, str(_ci["ref_path"]), str(_ci["glb_path"])]
                            if _c_extras:
                                _c_cmd += ["--extra-views"] + _c_extras
                            _is_cartoon_ci = bool((_anat_i.get("anatomie") or {}).get("est_cartoon_2d_plat"))
                            _ci_env = {
                                **_mc_env,
                                **({"AURORA_TRELLIS2_MULTIVIEW": "1"} if _c_extras else {}),
                                **({"AURORA_TRELLIS2_MONOVIEW_HERO": "1"} if (_c_face and os.path.isfile(_c_face)) else {}),
                                **({"AURORA_3D_STYLE": "stylized 3D cartoon matte"} if (_is_cartoon_ci and not _mc_env.get("AURORA_3D_STYLE")) else {}),
                            }
                            _cp = run_neural_process(
                                _c_cmd,
                                env=_ci_env,
                                timeout=int(os.environ.get("AURORA_TRELLIS_TIMEOUT_S", "10800")),
                            )
                            _ctr = {}
                            for _cline in reversed((_cp.stdout or "").splitlines()):
                                if _cline.startswith("AURORA_TRELLIS_RESULT:"):
                                    _ctr = json.loads(_cline[len("AURORA_TRELLIS_RESULT:"):])
                                    break
                            if not _ctr.get("ok") or not os.path.isfile(_ci["glb_path"]):
                                _mc_ok = False
                                break
                            try:
                                from porte_anti_masque import mesurer as _pam_mc
                                _v_mc = _pam_mc(str(_ci["glb_path"]))
                                if _v_mc.get("masque"):
                                    print(f"PROGRESS:shape:masque plat detecte sur personnage {_c_idx} — relance seed 1014...", flush=True)
                                    Path(_ci["glb_path"]).unlink(missing_ok=True)
                                    _cp2 = run_neural_process(
                                        _c_cmd + ["--seed", "1014"],
                                        env=_ci_env,
                                        timeout=int(os.environ.get("AURORA_TRELLIS_TIMEOUT_S", "10800")),
                                    )
                                    for _cline2 in reversed((_cp2.stdout or "").splitlines()):
                                        if _cline2.startswith("AURORA_TRELLIS_RESULT:"):
                                            _ctr = json.loads(_cline2[len("AURORA_TRELLIS_RESULT:"):])
                                            break
                            except Exception:  # noqa: BLE001
                                pass
                            _peak_vram = max(_peak_vram, float(_ctr.get("peak_vram_gb") or 0.0))
                        if _mc_ok:
                            _any_cartoon_anat = any(
                                bool(((_anat_sujets or {}).get(_ak) or {}).get("anatomie", {}).get("est_cartoon_2d_plat"))
                                for _ak in (_anat_sujets or {})
                            )
                            _prev_pctx = os.environ.get("AURORA_PROMPT_CONTEXT")
                            if _any_cartoon_anat:
                                os.environ["AURORA_PROMPT_CONTEXT"] = f"{prompt} stylized 3D cartoon matte".strip()
                            try:
                                if os.environ.get("AURORA_MC_LOSSLESS_COMPOSE", "1") == "1":
                                    import trimesh as _tm_mc
                                    import three_d_strategy_planner as _tdsp_mc
                                    _entities_mc = []
                                    _placed_infos_mc = []
                                    _total_faces_mc = 0
                                    _total_verts_mc = 0
                                    _prev_right_x = None
                                    for _p_i, _ci_p in enumerate(_multi_chars):
                                        _sc_p = _tm_mc.load(str(_ci_p["glb_path"]), force="mesh", process=False)
                                        _gm_p = list(_sc_p.geometry.values())[0] if isinstance(_sc_p, _tm_mc.Scene) else _sc_p
                                        _total_faces_mc += int(len(_gm_p.faces))
                                        _total_verts_mc += int(len(_gm_p.vertices))
                                        _b_p = _gm_p.bounds
                                        _h_cur = max(float(_b_p[1, 1] - _b_p[0, 1]), 1e-6)
                                        _s_p = float(_ci_p.get("h_rel", 1.0)) / _h_cur
                                        _cx_p = 0.5 * float(_b_p[0, 0] + _b_p[1, 0]) * _s_p
                                        _cz_p = 0.5 * float(_b_p[0, 2] + _b_p[1, 2]) * _s_p
                                        _half_w = 0.5 * float(_b_p[1, 0] - _b_p[0, 0]) * _s_p
                                        _tx_target = float(_ci_p.get("x_center_rel", (_p_i - 0.5) * 0.7))
                                        if _prev_right_x is not None and (_tx_target - _half_w) < (_prev_right_x + 0.08):
                                            _tx_target = _prev_right_x + 0.08 + _half_w
                                        _prev_right_x = _tx_target + _half_w
                                        _tx_p = _tx_target - _cx_p
                                        _ty_p = float(_ci_p.get("y_min_rel", 0.0)) - float(_b_p[0, 1]) * _s_p
                                        _tz_p = -_cz_p
                                        _entities_mc.append({
                                            "id": f"Personnage_{_p_i + 1}",
                                            "glb_path": str(_ci_p["glb_path"]),
                                            "translation": [_tx_p, _ty_p, _tz_p],
                                            "scale": [_s_p, _s_p, _s_p],
                                        })
                                        _cible_p = Path(str(mesh_path)).with_name(f"{Path(str(mesh_path)).stem}_personnage_{_ci_p['index'] + 1}.glb")
                                        shutil.copy2(str(_ci_p["glb_path"]), str(_cible_p))
                                        _ref_cible_p = None
                                        if _ci_p.get("ref_path") and os.path.isfile(str(_ci_p["ref_path"])):
                                            _rp_src = Path(str(_ci_p["ref_path"]))
                                            _ref_cible_p = Path(str(mesh_path)).with_name(
                                                f"{Path(str(mesh_path)).stem}_personnage_{_ci_p['index'] + 1}_reference{_rp_src.suffix}"
                                            )
                                            shutil.copy2(str(_rp_src), str(_ref_cible_p))
                                        _placed_infos_mc.append({
                                            "index": int(_ci_p["index"]),
                                            "glb": str(_cible_p),
                                            "reference": str(_ref_cible_p) if _ref_cible_p else None,
                                            "scale": _s_p,
                                            "translation": [_tx_p, _ty_p, _tz_p],
                                        })
                                    _comp_mc = _tdsp_mc.compose_multi_entity_gltf_scene(_entities_mc, str(mesh_path))
                                    _mres = {
                                        "ok": bool(_comp_mc.get("ok")),
                                        "faces": _total_faces_mc,
                                        "verts": _total_verts_mc,
                                        "characters": len(_multi_chars),
                                        "quality": "1024_cascade_multi_entity_lossless",
                                        "personnages": _placed_infos_mc,
                                    }
                                else:
                                    _mres = _mcg(_multi_chars, str(mesh_path))
                            finally:
                                if _any_cartoon_anat:
                                    if _prev_pctx is None:
                                        os.environ.pop("AURORA_PROMPT_CONTEXT", None)
                                    else:
                                        os.environ["AURORA_PROMPT_CONTEXT"] = _prev_pctx
                            # chaque personnage, à sa place dans la scène, pour l'animer seul ensuite
                            _PERSONNAGES_PLACES[run_id] = [p for p in (_mres.get("personnages") or []) if p.get("glb")]
                            if _mres.get("ok") and mesh_path.is_file():
                                _tr = {**_mres, "peak_vram_gb": _peak_vram}
                                audit.append({"stage": "multi_character_trellis", "ok": True, **_tr})
                    if not _tr.get("ok"):
                        _single_anat = (_anat_sujets or {}).get(0) or {}
                        _single_face = str(_single_anat.get("face_3d") or "")
                        if _single_face and os.path.isfile(_single_face) and not _upright_angle:
                            _tr_src = Path(_single_face)
                        _tr_cmd = [trellis_python(), _wrapper, str(_tr_src), str(mesh_path)]
                        _extra_liste = []
                        if _user_extra_views:
                            _extra_liste = [str(_ev) for _ev in _user_extra_views if _ev and os.path.isfile(str(_ev))]
                        else:
                            _stem = str(front_ref)
                            _stem = _stem[:-4] if _stem.lower().endswith(".png") else _stem
                            for _vi in (2, 3, 4):
                                _vp = f"{_stem}_v{_vi}.png"
                                if os.path.isfile(_vp):
                                    _extra_liste.append(_vp)
                        if _extra_liste:
                            _tr_cmd += ["--extra-views"] + _extra_liste
                        _is_cartoon_single = bool((_single_anat.get("anatomie") or {}).get("est_cartoon_2d_plat"))
                        _single_tr_env = {
                            **_tr_env,
                            **({"AURORA_TRELLIS2_MONOVIEW_HERO": "1"} if (_single_face and os.path.isfile(_single_face)) else {}),
                            **({"AURORA_3D_STYLE": "stylized 3D cartoon matte"} if (_is_cartoon_single and not _is_real_human and not _tr_env.get("AURORA_3D_STYLE")) else {}),
                        }
                        # UN NOUVEL ESSAI EST UN NOUVEAU TIRAGE (15/11/2026). Après un refus de la porte,
                        # la même image repartait avec la même graine : 481 944 puis 482 040 faces, le même
                        # défaut, refusé deux fois. La graine suit le numéro d'essai.
                        _tirage = int(os.environ.get("AURORA_PERFECTION_TIRAGE", "1") or 1)
                        if _tirage > 1:
                            _tr_cmd += ["--seed", str(1 + 7919 * (_tirage - 1))]
                        _p = run_neural_process(_tr_cmd,
                                               env=_single_tr_env, timeout=int(os.environ.get("AURORA_TRELLIS_TIMEOUT_S", "10800")))
                        for _line in reversed((_p.stdout or "").splitlines()):
                            if _line.startswith("AURORA_TRELLIS_RESULT:"):
                                _tr = json.loads(_line[len("AURORA_TRELLIS_RESULT:"):]); break
                        if not _tr:
                            _tr = {"ok": False, "error": (_p.stderr or _p.stdout or "no output")[-400:]}
                except Exception as _se:  # noqa: BLE001
                    _tr = {"ok": False, "error": f"subprocess: {_se!r}"}
                # VOLUME MESURE (20/11/2026). Remplace la « porte anti-masque », qui exemptait par mots
                # du prompt, relancait le meme calcul avec une autre graine puis livrait la coque. Une image
                # seule ne dit rien de l'arriere du sujet: changer la graine ne change pas l'information.
                # Ici le fichier est MESURE (juge_3d.solidite: volume, plaque ou coque), l'attente vient de
                # la nature du sujet ou d'une question de geometrie posee a la vision, et une coque que rien
                # n'explique est reconstruite par un moteur multi-vues a partir de la face et des vues que la
                # face ne montre pas (volume_multivues). Une reconstruction qui echoue est un echec dit, jamais
                # une coque livree.
                if (_tr.get("ok") and mesh_path.is_file()
                        and os.environ.get("AURORA_VOLUME_MESURE", "1") == "1"):
                    try:
                        import volume_multivues as _volume_multivues
                        try:
                            _reference_forme = str(_tr_src)
                        except NameError:      # voie a plusieurs personnages: pas de source unique
                            _reference_forme = str(front_ref)
                        # Les photos de profil et de dos donnees par l'utilisateur remplacent les vues inventees.
                        _vues_fournies = {}
                        try:
                            for _nom_vue, _etiquette in (("gauche", "left"), ("dos", "back"), ("droite", "right")):
                                _photo_vue = (tagged_images or {}).get(_etiquette)
                                if _photo_vue:
                                    _vues_fournies[_nom_vue] = str(_photo_vue)
                        except NameError:
                            pass
                        _bilan_volume = _volume_multivues.assurer_le_volume(
                            mesh_path, _reference_forme,
                            etre_vivant=bool(_is_real_human or _corps_articule),
                            cadrage=str(_framing_type or ""), photo_reelle=bool(_is_real_human),
                            vues_fournies=_vues_fournies, python=trellis_python(), environnement=_tr_env,
                            lancer=lambda _cmd, _env: run_neural_process(
                                _cmd, env=_env, timeout=int(os.environ.get("AURORA_TRELLIS_TIMEOUT_S", "10800")),
                                progress_label="Reconstruction du volume en cours"),
                            dire=lambda _message: print("PROGRESS:shape:%s" % _message, flush=True))
                        audit.append({"stage": "volume_mesure", **_bilan_volume})
                        if not _bilan_volume["ok"]:
                            _tr = {"ok": False, "error": _bilan_volume["erreur"]}
                        elif _bilan_volume["action"] == "reconstruit":
                            _tr["volume_multivues"] = True
                            _tr["faces"] = _bilan_volume.get("faces") or _tr.get("faces")
                    except Exception as _vme:  # noqa: BLE001
                        # Une mesure qui echoue n'est pas un succes: elle est ecrite dans l'audit et dite.
                        audit.append({"stage": "volume_mesure", "ok": False, "error": repr(_vme)})
                        print("PROGRESS:shape:avertissement — forme non mesuree (%s)" % str(_vme)[:160], flush=True)
                if (_tr.get("ok") and mesh_path.is_file() and _upright_angle
                        and abs(_upright_angle) > 3.0):
                    # ROTATION INVERSE (etape 6): le modele reconstruit debout
                    # revient dans la pose reelle de la photo.
                    try:
                        from perfection_gate import tourner_buffers_z as _tbz
                        _tbz(str(mesh_path), _upright_angle)
                        audit.append({"stage": "redressement_inverse",
                                      "angle_deg": _upright_angle})
                        print("PROGRESS:shape:pose reelle restauree (%.0f deg)"
                              % _upright_angle, flush=True)
                    except Exception as _tze:  # noqa: BLE001
                        audit.append({"stage": "redressement_inverse", "ok": False,
                                      "error": repr(_tze)})
                if _tr.get("ok") and mesh_path.is_file() and mesh_path.stat().st_size > 1000:
                    _trellis_ok = True
                    audit.append({"stage": "trellis2", "ok": True, "mesh_path": str(mesh_path),
                                  "faces": _tr.get("faces"), "verts": _tr.get("verts"),
                                  "peak_vram_gb": _tr.get("peak_vram_gb"), "quality": _tr.get("quality"),
                                  "quality_demandee": _tr.get("quality_demandee"),
                                  "essais_qualite": _tr.get("essais_qualite"),
                                  # dépliage : rapport des axes de l'atlas mesuré, et ce qui a été corrigé
                                  "atlas": _tr.get("atlas"),
                                  # tri de visibilité : bilan de la paroi extérieure rendu par l'export
                                  "paroi": _tr.get("paroi")})
                    print(f"PROGRESS:shape:geometrie native posee — {_tr.get('faces') or '?'} faces ({_tr.get('quality')})", flush=True)
                    for _ess in (_tr.get("essais_qualite") or []):
                        if not _ess.get("ok"):
                            print("PROGRESS:shape:palier %s abandonné (%s ; %s Mo libres sur %s) — palier suivant"
                                  % (_ess.get("qualite"), (_ess.get("motif") or "?")[:120],
                                     _ess.get("carte_libre_mo", "?"), _ess.get("carte_totale_mo", "?")), flush=True)
                    _atlas_tr = _tr.get("atlas") if isinstance(_tr.get("atlas"), dict) else None
                    if _atlas_tr and _atlas_tr.get("rapport_des_axes"):
                        print("PROGRESS:shape:atlas de texture — rapport des axes %.3f, étirement médian %.3f → %.3f%s"
                              % (_atlas_tr["rapport_des_axes"], _atlas_tr.get("anisotropie_mediane") or 0.0,
                                 _atlas_tr.get("anisotropie_mediane_livree") or 0.0,
                                 " (corrigé)" if _atlas_tr.get("corrige") else ""), flush=True)
                    # BALAYAGE CAPILLAIRE : deja effectue en memoire par pbr_cartography
                    # (_prune_disconnected_micro_crumbs) avant l'injection des extensions
                    # KHR_materials_*. Desactive par defaut pour ne pas ecraser les extensions glTF.
                    if os.environ.get("AURORA_BALAYAGE", "0") == "1":
                        try:
                            _venv_py2 = str(REPO_ROOT / "application" / ".venv" / "bin" / "python")
                            if not os.path.isfile(_venv_py2):
                                _venv_py2 = sys.executable
                            _sw_out = str(mesh_path) + ".propre.glb"
                            _swp = subprocess.run(
                                [_venv_py2, str(REPO_ROOT / "application" /
                                                "python-services" / "poussiere_capillaire.py"),
                                 "--input", str(mesh_path), "--output", _sw_out],
                                capture_output=True, text=True, timeout=1200)
                            _sw_line = next((l for l in reversed(
                                (_swp.stdout or "").splitlines())
                                if l.strip().startswith("{")), "{}")
                            _sw = json.loads(_sw_line)
                            if _sw.get("ok") and os.path.isfile(_sw_out)                                     and os.path.getsize(_sw_out) > 1000:
                                os.replace(_sw_out, str(mesh_path))
                                audit.append({"stage": "balayage_capillaire", **_sw})
                                if _sw.get("ilots_retires"):
                                    print("PROGRESS:qualite:%d confettis de meches "
                                          "balayes (%.1f%% de l'aire)"
                                          % (_sw["ilots_retires"],
                                             _sw.get("aire_retiree_pct", 0)),
                                          flush=True)
                            else:
                                audit.append({"stage": "balayage_capillaire",
                                              "ok": False,
                                              "error": str(_sw.get("error"))[:160]})
                        except Exception as _swe:  # noqa: BLE001
                            audit.append({"stage": "balayage_capillaire",
                                          "ok": False, "error": repr(_swe)})
                    raw_dense_path = Path(str(mesh_path))
                    audit.append({"stage": "mesh_sanitize", "skipped": True,
                                  "reason": "geometrie TRELLIS.2 single-image native conservee "
                                            "(qualite maximale prouvee; assainissement reserve "
                                            "aux meshes issus de fusion multi-vues)"})
                    _keep_native = _native_ok(motion_prompt)
                    if _keep_native:
                        audit.append({"stage": "native_quality", "ok": True,
                                      "note": "objet statique TRELLIS.2: mesh+texture natifs "
                                              "integralement conserves (fidelity/taubin/optimize/"
                                              "normal-bake sautes, prouves destructeurs)"})
                        print("PROGRESS:qualite:mesh + texture natifs conserves integralement (aucune etape destructrice)", flush=True)
                    _k_fid = (subject_kind_hint or kind or "").lower()
                    _fid_character = _k_fid in ("character", "humanoid", "creature", "quadruped")
                    if (_fid_character and not _use_researched) or bool(_anat_sujets) or len(_multi_chars) >= 2:
                        audit.append({"stage": "texture_fidelity", "skipped": True,
                                      "reason": "personnage/anatomie_vues_3d: texture 360 TRELLIS.2 conservee (evite ecrasement par vue 22 deg ou planche)"})
                    _needs_reference_color = not _a_de_la_couleur(str(mesh_path)) or not _a_une_texture_image(str(mesh_path))
                    if (os.environ.get("AURORA_TEXTURE_FIDELITY", "1") == "1"
                            and front_ref.is_file()
                            and (not _keep_native or _needs_reference_color)
                            and (not ((_fid_character and not _use_researched) or bool(_anat_sujets) or len(_multi_chars) >= 2) or _needs_reference_color)
                            and (_use_researched or not multi_view or _needs_reference_color)):
                        try:
                            print("PROGRESS:texture_fidelity:projection de la photo de reference sur la face avant...", flush=True)
                            _fid_out = output_dir / f"{run_id}_mesh_fidelity.glb"
                            _fid_script = str(REPO_ROOT / "application" / "python-services" / "texture_fidelity.py")
                            _fid_cmd = [sys.executable, _fid_script,
                                        "--mesh", str(mesh_path),
                                        "--photo", str(front_ref),
                                        "--output", str(_fid_out)]
                            _fp = subprocess.run(_fid_cmd, capture_output=True, text=True, timeout=3600)
                            _fid = {}
                            for _fl in reversed((_fp.stdout or "").splitlines()):
                                if _fl.startswith("AURORA_FIDELITY_RESULT:"):
                                    _fid = json.loads(_fl[len("AURORA_FIDELITY_RESULT:"):]); break
                            if _fid.get("ok") and _fid_out.is_file() and _fid_out.stat().st_size > 1000:
                                try:
                                    import stage_quality_gate as _sqg
                                    _gate = _sqg.gate(mesh_path, _fid_out, "texture_fidelity")
                                except Exception as _ge:  # noqa: BLE001
                                    _gate = {"skipped": True, "reason": repr(_ge)}
                                if _gate.get("degraded"):
                                    audit.append({"stage": "texture_fidelity", "ok": False,
                                                  "reverted": True,
                                                  "gate": _gate,
                                                  "note": "projection annulee: degradation detectee, mesh precedent conserve"})
                                else:
                                    mesh_path = _fid_out
                                    audit.append({"stage": "texture_fidelity", "ok": True,
                                                  "mesh_path": str(_fid_out),
                                                  "gate": _gate,
                                                  "axis": _fid.get("axis"),
                                                  "coverage": _fid.get("coverage"),
                                                  "refined": _fid.get("refined")})
                            else:
                                audit.append({"stage": "texture_fidelity", "ok": False,
                                              "error": _fid.get("error") or (_fp.stderr or _fp.stdout or "no output")[-300:]})
                        except Exception as _fe:
                            audit.append({"stage": "texture_fidelity", "ok": False, "error": repr(_fe)})
                    elif not _trellis_ok:
                        audit.append({"stage": "trellis2", "ok": False,
                                      "error": _tr.get("error")})
                    if _trellis_ok:
                        _shape_ok = True
                elif _trellis_available:
                    audit.append({"stage": "trellis2", "ok": False,
                                  "error": _tr.get("error") or "echec subprocess TRELLIS.2"})
                else:
                    audit.append({"stage": "trellis2", "skipped": True,
                                  "reason": "TRELLIS.2 indisponible dans l'interpreteur (%s)"
                                            % trellis_python()})
            except Exception as _e:  # noqa: BLE001
                audit.append({"stage": "trellis2", "ok": False, "error": repr(_e)})

        if not _shape_ok and not _trellis_ok:
            if _primary_engine != "hunyuan3d":
                print("PROGRESS:shape:Atlas reprend la construction par une autre methode...", flush=True)
                _hy = _run_hunyuan3d_engine(front_ref, mesh_path, prompt, audit)
                if _hy.get("ok") and mesh_path.is_file() and mesh_path.stat().st_size > 1000:
                    _shape_ok = True
                    audit.append({"stage": "hunyuan3d", "ok": True, "mesh_path": str(mesh_path),
                                  "faces": _hy.get("faces"), "verts": _hy.get("verts"),
                                  "elapsed_s": _hy.get("elapsed_s"), "fallback_from": "trellis"})
                    print(f"PROGRESS:shape:Atlas a pose la geometrie — {_hy.get('faces') or '?'} faces", flush=True)

        if not _shape_ok and not _trellis_ok:
            _tr_err = (_tr.get("error") if isinstance(_tr, dict) else None) or "echec des moteurs 3D (TRELLIS.2 et Hunyuan3D-2)"
            # 01/08: un OOM du cgroup restait invisible ("n'a pas produit de
            # mesh"). memory.events du scope se lit sans droits — on nomme le
            # tueur quand oom_kill a augmente.
            try:
                with open("/proc/self/cgroup", "r", encoding="utf-8") as _cgf:
                    _cgp = _cgf.read().strip().split("::")[-1]
                _evp = "/sys/fs/cgroup" + _cgp + "/memory.events"
                with open(_evp, "r", encoding="utf-8") as _evf:
                    _ev = dict(l.split() for l in _evf if " " in l)
                if int(_ev.get("oom_kill", 0)) > 0:
                    _tr_err = ("TUE PAR LA LIMITE MEMOIRE DU GROUPE "
                               "(oom_kill=%s, plafond %s Go) — %s"
                               % (_ev.get("oom_kill"),
                                  os.environ.get("AURORA_MEM_MAX_GB", "?"),
                                  str(_tr_err)[:150]))
            except Exception:  # noqa: BLE001
                pass
            # OOM GLOBAL (01/08): un OOM noyau declenche par une AUTRE appli
            # (VS Code a 15:53, preuve journal) n'incremente PAS les compteurs
            # du cgroup — on interroge le journal noyau, lisible par juan.
            try:
                _jc = subprocess.run(
                    ["journalctl", "-k", "--since", "-3 hours", "--no-pager"],
                    capture_output=True, text=True, timeout=20)
                _looms = [l for l in (_jc.stdout or "").splitlines()
                          if "Out of memory: Killed process" in l
                          or "invoked oom-killer" in l]
                if _looms:
                    _tr_err = ("TUE PAR LE NOYAU (OOM GLOBAL: bureau + "
                               "reconstruction > RAM physique — fermez des "
                               "applications et relancez) [%s] — %s"
                               % (_looms[-1][-120:], str(_tr_err)[:150]))
            except Exception:  # noqa: BLE001
                pass
            # 31/07: quand la sentinelle a tue TRELLIS, l'erreur ne montrait
            # que des barres de progression — le motif REEL etait dans la
            # trace. On le joint pour que l'utilisateur sache QUI a tue et
            # POURQUOI, au lieu d'un faux « TRELLIS n'a pas produit de mesh ».
            try:
                _tp = os.environ.get("AURORA_SENTINEL_TRACE", "/tmp/aurora_sentinelle.txt")
                if os.path.isfile(_tp) and os.path.getmtime(_tp) >= started_at:
                    _tr_err = "%s — %s" % (Path(_tp).read_text(encoding="utf-8").strip()[:200], str(_tr_err)[:200])
            except Exception:  # noqa: BLE001
                pass
            audit.append({"stage": "trellis2", "ok": False,
                          "trellis_error": str(_tr_err)[-600:]})
            _record_pipeline_dispatch(run_id, prompt, started_at_iso, status="blocked",
                                      verdict="3d engines failed: %s" % str(_tr_err)[:150])
            try:
                _jd = (output_dir.parent if output_dir.name in {"models", "work"} and output_dir.parent.name == run_id else output_dir) / "journal"
                _jd.mkdir(parents=True, exist_ok=True)
                (_jd / "audit.json").write_text(
                    json.dumps(audit, ensure_ascii=False, indent=1, default=str),
                    encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass
            return {"ok": False,
                    "error": "Moteurs 3D ont echoue: %s" % (str(_tr_err)[:200]),
                    "audit_trail": audit}

    # Stage 3 — auto_rescue
    rescue_dir = output_dir / f"rescue_{run_id}"
    rescue = auto_rescue(mesh_path, front_ref, prompt, rescue_dir)
    if not rescue.get("ok"):
        _record_pipeline_dispatch(run_id, prompt, started_at_iso,
                                  status="blocked",
                                  verdict=f"auto_rescue failed: {rescue.get('error')}")
        return {"ok": False, "error": f"auto_rescue failed: {rescue.get('error')}",
                "audit_trail": audit}
    audit.append({"stage": "auto_rescue", "ok": True,
                  "initial_score": rescue["initial_score"],
                  "final_score": rescue["final_score"],
                  "score_delta": rescue["score_delta"],
                  "final_mesh": rescue["final_mesh"],
                  "rescue_audit": rescue["audit_trail"]})

    # Stage 3.5 — viewer optimisation for textured meshes (UV-preserving decimation
    # + gltfpack quantisation). Pixel-identical look, ~35-45% smaller GLB, lighter to
    # load in three.js. Best-effort: skipped silently if pymeshlab / gltfpack absent
    # or the mesh has no baseColor texture. Keeps the un-optimised mesh as raw_mesh.
    # Le service livre un PBR DEJA FINI. La chaine de reparation qui suit a
    # ete ecrite pour rattraper un atlas fragmente (bake de normales 8k, AO,
    # precision native, matieres par zones). Appliquee a une texture finie,
    # elle la detruit: mesure le 27/08 sur un personnage — brut, le t-shirt
    # portait "VIZION" parfaitement lisible; apres la chaine, texture
    # dechiquetee de taches couleur peau, refusee a 25/100 par la porte. On
    # ne repare donc que ce qui a besoin d'etre repare.
    # Une texture est FINIE dans deux cas: le service vient de la livrer, ou
    # l'on reutilise un fichier deja livre. Dans les deux cas la chaine de
    # reparation (bake de normales, precision native, matieres par zones) n'a
    # rien a rattraper et tout a abimer.
    # DATE CRITERE SUR LA COULEUR, PAS SUR LA TACHE: le `.tache` (droit de
    # riger/animer) est PERSISTE a cote du mesh et reutilise au 2e essai d'une
    # scene — il prouve un droit, pas une texture. Mesure 26/09 (loutre/fusil):
    # la 2e passe voyait `_tache_service` non vide, sautait toute la chaine de
    # couleur, et livrait le mesh TRELLIS BRUT sans baseColorTexture (= BLANC
    # dans le viewer). Un mesh "finie" doit porter une vraie couleur.

    final_mesh_path = rescue["final_mesh"]
    # RAFFINAGE DE FORME JUGÉ (05/12/2026, `raffinage_geometrie`) : Direct3D-V3 régénère la surface depuis ce
    # maillage et la référence détourée ; le candidat, ramené au même budget de faces et texturé à l'identique, ne
    # remplace le maillage que si le juge mesuré le préfère sur les exigences de la demande. Avant le rig : le
    # mouvement et la livraison partent de la forme retenue. Une scène, une pièce de scène ou plusieurs sujets ne
    # passent pas par la porte (le moteur régénère un objet unique).
    if not _piece_de_scene:
        final_mesh_path = _raffiner_la_forme(
            final_mesh_path, front_ref, run_id=run_id, output_dir=output_dir, audit=audit,
            sujet_unique=not (_PERSONNAGES_PLACES.get(run_id) or (locals().get("_exemplaires_attendus") or 1) > 1),
            etre_vivant=bool(locals().get("_is_real_human") or locals().get("_corps_articule")))
    # FACES VUES PAR L'ENVERS (05/12/2026, `faces_retournees`) : la coque mince générée a des plaques orientées
    # vers l'intérieur, cuites avec la couleur du dedans ; elles font des taches dans tout afficheur qui dessine
    # les faces arrière. Leur texture reçoit celle de l'autre côté de la coque (ce que montre un afficheur
    # conforme). Après la forme retenue, avant le rig : tout ce qui suit part de la texture réparée.
    final_mesh_path = _reparer_les_faces_retournees(final_mesh_path, run_id=run_id, output_dir=output_dir,
                                                    audit=audit)

    _a_reel = False
    try:
        _a_reel = _a_de_la_couleur(str(final_mesh_path)) and _a_une_texture_image(str(final_mesh_path))
    except Exception:  # noqa: BLE001
        _a_reel = False
    _mat_explicite = _explicit_material_requested(prompt, kind)
    _texture_du_service = bool(_a_reel)
    if _texture_du_service:
        print("PROGRESS:matieres:texture livree finie — Atlas conserve l'albedo natif"
              + (" et enrichit les canaux PBR demandes" if _mat_explicite else ""),
              flush=True)
        audit.append({"stage": "post_traitement_texture", "skipped": True,
                      "reason": "texture finie fournie par le service",
                      "explicit_material_requested": _mat_explicite})

    # Stage 3.4 — MV-Adapter UV-aware re-texturing for hard-surface reproductions.
    # TRELLIS.2 / Hunyuan3D paint textures into the fragmented atlas that Marching
    # Cubes produces (hundreds of tiny UV islands), so branded symbols (X/O/Sq/Tri
    # on a DualSense, D-pad arrows, product logos) land on random UV shards and
    # read as scribbles. MV-Adapter regenerates a clean 4K UV atlas by diffusing
    # 6 consistent views from the FLUX reference then un-projecting via CV-CUDA
    # + nvdiffrast — no atlas-fragmentation artefacts, buttons cleanly individuated.
    # Opt-in: AURORA_MVADAPTER_RETEXTURE=1 (auto-set by --max-precision when the
    # subject is hard-surface: product/gadget/vehicle/pc_tower/computer/case).
    # Runs in a separate conda env (mvadapter, torch cu128 Blackwell) via subprocess;
    # ~90s of extra runtime on Blackwell. Best-effort — skipped silently if the env
    # isn't provisioned.
    # Hard-surface kinds where MV-Adapter's UV-aware retexturing shines. Organic
    # subjects (character/humanoid/creature/quadruped) are excluded — their textures
    # are noise-tolerant enough that TRELLIS's atlas paint already reads well, and
    # MV-Adapter's ortho views quantize skin tones aggressively.
    MVADAPTER_HARD_SURFACE_KINDS = {
        "product", "gadget", "vehicle", "pc_tower", "case",
        "computer", "architecture", "sphere",
    }
    _mv_want = os.environ.get("AURORA_MVADAPTER_RETEXTURE", "0") == "1"
    _mv_kind_ok = kind in MVADAPTER_HARD_SURFACE_KINDS
    if _mv_want and _mv_kind_ok and not _texture_du_service:
        try:
            import mvadapter_retexture as _mv  # noqa: WPS433
            _mv_pre = _mv.preflight()
            if not _mv_pre.get("ready"):
                audit.append({"stage": "mvadapter_retexture", "ok": False,
                              "reason": "env not provisioned", "preflight": _mv_pre})
            else:
                _mv_out_dir = str(output_dir / "mvadapter")
                _mv_res = _mv.retexture(
                    in_mesh=final_mesh_path,
                    reference=front_ref,
                    save_dir=_mv_out_dir,
                    save_name=f"{run_id}_mvadapter",
                )
                audit.append({"stage": "mvadapter_retexture",
                              **{k: v for k, v in _mv_res.items() if k != "log_tail"}})
                if _mv_res.get("ok") and _mv_res.get("out_mesh") and Path(_mv_res["out_mesh"]).is_file():
                    final_mesh_path = _mv_res["out_mesh"]
        except Exception as exc:  # noqa: BLE001
            audit.append({"stage": "mvadapter_retexture", "ok": False, "error": repr(exc)})
    elif _mv_want and not _mv_kind_ok:
        audit.append({"stage": "mvadapter_retexture", "skipped": True,
                      "reason": f"kind={kind} is not hard-surface"})

    # v90 Stage 3.45 — UV-safe Taubin smoothing on the textured mesh. The
    # manifold/smoothing rescue is skipped for textured meshes (it would wreck
    # painted UVs), leaving raw Marching-Cubes faceting (the "cubique" look).
    # Taubin moves vertex positions only (UVs/topology untouched), so it removes
    # faceting while keeping the texture intact.
    if _keep_native:
        audit.append({"stage": "taubin_smooth", "skipped": True, "reason": "mesh natif conserve"})
    else:
        try:
            import mesh_taubin as _taubin  # noqa: WPS433
            _sm_out = str(output_dir / f"{run_id}_mesh_smooth.glb")
            _sm = _taubin.taubin_smooth(final_mesh_path, _sm_out,
                                        iterations=int(os.environ.get("AURORA_TAUBIN_ITERS", "8")))
            audit.append({"stage": "taubin_smooth", **{k: v for k, v in _sm.items() if k != "output"}})
            if _sm.get("ok"):
                final_mesh_path = _sm_out
        except Exception as exc:  # noqa: BLE001
            audit.append({"stage": "taubin_smooth", "ok": False, "error": repr(exc)})
    if _keep_native:
        audit.append({"stage": "optimize_textured_mesh", "skipped": True,
                      "reason": "mesh natif conserve (decimation prouvee destructrice des UV natifs)"})
    elif _optimize_textured_mesh is not None and not _texture_du_service:
        try:
            opt_out = str(output_dir / f"{run_id}_mesh_opt.glb")
            opt_res = _optimize_textured_mesh(final_mesh_path, opt_out, kind)
            audit.append({"stage": "optimize_textured_mesh", **opt_res})
            if opt_res.get("ok") and opt_res.get("changed") and Path(opt_out).is_file():
                final_mesh_path = opt_out
        except Exception as exc:  # noqa: BLE001
            audit.append({"stage": "optimize_textured_mesh", "ok": False, "error": repr(exc)})

    # Stage 3.6 — bake a high→low tangent-space normal map from the raw dense
    # Hunyuan shape onto the decimated PBR mesh. Adds visual richness (surface
    # detail of the dense mesh) at the cost of a single 2k normal-map texture.
    # Best-effort: skipped silently if Blender unavailable, the bake fails, or
    # the inputs aren't valid.
    try:
        if (not _keep_native and not _texture_du_service
                and Path(mesh_path).is_file() and Path(final_mesh_path).is_file()
                and str(final_mesh_path) != str(mesh_path)):
            import bake_normal_map as _bake  # noqa: WPS433
            _normal_png = str(output_dir / f"{run_id}_normal.png")
            # Normal map 8K (8192x8192) par defaut pour capturer le micro-relief haute frequence
            _nres = int(os.environ.get("AURORA_NORMAL_RES", "8192"))
            _dense_src = str(raw_dense_path) if ("raw_dense_path" in dir() and Path(str(raw_dense_path)).is_file()) else str(mesh_path)
            _bake_res = _bake.bake_normal(_dense_src, str(final_mesh_path), _normal_png, res=_nres)
            audit.append({"stage": "bake_normal", **_bake_res})
            if _bake_res.get("ok") and Path(_normal_png).is_file():
                try:
                    import trimesh as _tm  # noqa: WPS433
                    from PIL import Image as _Img  # noqa: WPS433
                    _fm = _tm.load(final_mesh_path, force="mesh", process=False)
                    _mat = getattr(getattr(_fm, "visual", None), "material", None)
                    if _mat is not None:
                        _mat.normalTexture = _Img.open(_normal_png).convert("RGB")
                        _fm.export(final_mesh_path)
                except Exception as _exc:  # noqa: BLE001
                    audit.append({"stage": "bake_normal_attach", "ok": False, "error": repr(_exc)})
    except Exception as exc:  # noqa: BLE001
        audit.append({"stage": "bake_normal", "ok": False, "error": repr(exc)})

    if os.environ.get("AURORA_AO", "1") == "1" and not _texture_du_service:
        try:
            import bake_ao_map as _ao
            _ao_png = str(output_dir / f"{run_id}_ao.png")
            _ao_res = int(os.environ.get("AURORA_AO_RES", "4096"))
            _ao_bake = _ao.bake_ao(str(final_mesh_path), _ao_png, res=_ao_res)
            if _ao_bake.get("ok"):
                _ao_out = str(output_dir / f"{run_id}_mesh_ao.glb")
                _ao_att = _ao.attach_ao(str(final_mesh_path), _ao_png, _ao_out)
                print(f"PROGRESS:matieres:occlusion ambiante cuite ({_ao_res}px)", flush=True)
                audit.append({"stage": "ao_bake", "ok": bool(_ao_att.get("ok")),
                              "res": _ao_res, "ao_png": _ao_png,
                              "ao_mean": _ao_bake.get("ao_mean"),
                              "ao_std": _ao_bake.get("ao_std"),
                              "modes": _ao_att.get("modes"),
                              "error": _ao_att.get("error")})
                if _ao_att.get("ok"):
                    final_mesh_path = _ao_out
            else:
                audit.append({"stage": "ao_bake", "ok": False, "res": _ao_res,
                              "error": _ao_bake.get("error")})
        except Exception as exc:
            audit.append({"stage": "ao_bake", "ok": False, "error": repr(exc)})
    else:
        audit.append({"stage": "ao_bake", "skipped": True, "reason": "AURORA_AO=0"})

    material_manifest_data = None
    material_intel_enabled = os.environ.get("AURORA_MATERIAL_INTEL", "1") == "1"
    if material_intel_enabled and (not _texture_du_service or _mat_explicite):
        try:
            import material_intel_classifier as _matintel
            import material_manifest as _matman
            _canon = _matintel.to_canonical(_matintel.classify(prompt, kind))
            _mat_valid, _mat_errors = _matman.validate(_canon)
            if _mat_valid:
                _canon = _matman.normalize(_canon)
                _vision_info = None
                if os.environ.get("AURORA_VLM_MATERIALS") == "1" and _ollama_reachable():
                    try:
                        import material_vision_pass as _mvp
                        _mvp_in = output_dir / f"{run_id}_materials_pre_vision.json"
                        _mvp_in.write_text(json.dumps(_canon, ensure_ascii=True, indent=2),
                                           encoding="utf-8")
                        _mvp_out = output_dir / f"{run_id}_materials_vision.json"
                        _vision_info = _mvp.run_pass(
                            str(final_mesh_path), str(_mvp_in), str(_mvp_out),
                            str(output_dir / f"{run_id}_matvision"),
                            timeout=int(os.environ.get("AURORA_VISION_TIMEOUT", "300")))
                        _enriched = json.loads(_mvp_out.read_text(encoding="utf-8"))
                        _kept = [z for z in _enriched.get("zones", [])
                                 if _matman.validate({"schema": _matman.SCHEMA_ID,
                                                      "zones": [z]})[0]]
                        if _kept:
                            _canon = _matman.normalize({**_canon, "zones": _kept})
                            _canon["vision"] = _enriched.get("vision")
                    except Exception as _vexc:
                        _vision_info = {"ok": False, "error": repr(_vexc)}
                try:
                    from zone_mask_baker import bake_zone_masks as _bzm
                    _mask_res = _bzm(str(final_mesh_path), _canon,
                                     str(output_dir / f"{run_id}_masques"))
                    audit.append({"stage": "zone_masks", **_mask_res})
                    print(f"PROGRESS:matieres:{_mask_res.get('masks', 0)} masque(s) de zone genere(s) depuis la vision", flush=True)
                    try:
                        from zone_mask_baker import refine_water_masks as _rwm
                        _rw = _rwm(str(final_mesh_path), _canon)
                        if _rw.get("refined"):
                            audit.append({"stage": "zone_masks_refine", **_rw})
                            print(f"PROGRESS:matieres:masque eau affine par la couleur reelle ({_rw['refined']} zone(s), plus de bord carre)", flush=True)
                    except Exception as _rwe:  # noqa: BLE001
                        audit.append({"stage": "zone_masks_refine", "ok": False, "error": repr(_rwe)})
                    try:
                        _zeau = next((z for z in _canon.get("zones", [])
                                      if str(z.get("label", "")).lower() in ("water", "eau", "lava", "lave")
                                      and (z.get("target") or {}).get("mask_png")), None)
                        if _zeau is not None:
                            from texture_despeckle import despeckle_glb as _dspk
                            _dsp_out = output_dir / f"{run_id}_mesh_propre.glb"
                            _dsp = _dspk(str(final_mesh_path), str(_dsp_out),
                                         mask_out=str(_zeau["target"]["mask_png"]),
                                         couleur=("chaud" if "lav" in str(_zeau.get("label", "")).lower() else "bleu"))
                            audit.append({"stage": "texture_despeckle", **_dsp})
                            if _dsp.get("ok") and _dsp_out.is_file():
                                final_mesh_path = str(_dsp_out)
                                print(f"PROGRESS:matieres:{_dsp['mouchetures_purgees_px']} px de mouchetures purges de la texture (pierre propre)", flush=True)
                    except Exception as _de:  # noqa: BLE001
                        audit.append({"stage": "texture_despeckle", "ok": False, "error": repr(_de)})
                except Exception as _mze:  # noqa: BLE001
                    audit.append({"stage": "zone_masks", "ok": False, "error": repr(_mze)})
                _materials_json = output_dir / f"{run_id}_materials.json"
                _materials_json.write_text(json.dumps(_canon, ensure_ascii=True, indent=2),
                                           encoding="utf-8")
                material_manifest_data = _canon
                audit.append({"stage": "material_intel", "ok": True,
                              "manifest": str(_materials_json),
                              "model": _canon.get("model"),
                              "zones": [z.get("zone_id") for z in _canon.get("zones", [])],
                              "vision": _vision_info})
            else:
                audit.append({"stage": "material_intel", "ok": False,
                              "errors": _mat_errors[:6]})
        except Exception as exc:
            audit.append({"stage": "material_intel", "ok": False, "error": repr(exc)})
    else:
        audit.append({"stage": "material_intel", "skipped": True,
                      "reason": "AURORA_MATERIAL_INTEL=0"})

    if (material_intel_enabled and material_manifest_data is not None
            and not _texture_du_service):
        _synth_entry = {"stage": "channel_synth", "ok": False}
        _mat_zones = material_manifest_data.get("zones", [])
        try:
            import roughness_synth as _rs
            _base_rough = 0.6
            _zone_masks_rough = []
            for _z in sorted(_mat_zones, key=lambda z: -float(z.get("confidence", 0.0))):
                _zch = _z.get("channels") or {}
                _zmask = (_z.get("target") or {}).get("mask_png")
                if "roughness" in _zch and _zmask and Path(str(_zmask)).is_file():
                    _zone_masks_rough.append((str(_zmask), float(_zch["roughness"])))
            _labels_speciaux = ("water", "glass", "crystal", "led", "screen", "gem", "ice", "mirror")
            for _z in sorted(_mat_zones, key=lambda z: -float(z.get("confidence", 0.0))):
                _zch = _z.get("channels") or {}
                _zlab = str(_z.get("label") or "").lower()
                if ("roughness" in _zch and not (_z.get("target") or {}).get("mask_png")
                        and _zlab not in _labels_speciaux):
                    _base_rough = float(_zch["roughness"])
                    break
            _rough_png = str(output_dir / f"{run_id}_roughness.png")
            _rough_glb = str(output_dir / f"{run_id}_mesh_rough.glb")
            _rs_res = _rs._run(argparse.Namespace(
                glb=str(final_mesh_path), output=_rough_png, base=_base_rough,
                jitter=0.08, cavity=0.25, dark=0.07, size=2048, seed=7,
                apply=_rough_glb, masks=_zone_masks_rough))
            _synth_entry["roughness"] = {"ok": True, "base": _base_rough,
                                         "stats": _rs_res.get("stats")}
            if Path(_rough_glb).is_file():
                final_mesh_path = _rough_glb
        except Exception as exc:
            _synth_entry["roughness"] = {"ok": False, "error": repr(exc)}
        _emissive_zone = next(
            (z for z in _mat_zones
             if z.get("label") in ("led", "screen")
             or "emissiveFactor" in (z.get("channels") or {})
             or "emissiveStrength" in (z.get("channels") or {})), None)
        if _emissive_zone is not None:
            try:
                import emissive_synth as _es
                _em_png = str(output_dir / f"{run_id}_emissive.png")
                _em_glb = str(output_dir / f"{run_id}_mesh_emissive.glb")
                _em_strength = float((_emissive_zone.get("channels") or {})
                                     .get("emissiveStrength", 5.0))
                _es_res = _es._run(argparse.Namespace(
                    glb=str(final_mesh_path), output=_em_png, hues="",
                    strength=_em_strength, sat_min=0.55, val_min=0.65, size=2048,
                    apply=_em_glb))
                _synth_entry["emissive"] = {"ok": True,
                                            "zone": _emissive_zone.get("zone_id"),
                                            "strength": _em_strength,
                                            "coverage_pct": _es_res.get("coverage_pct")}
                if Path(_em_glb).is_file():
                    final_mesh_path = _em_glb
            except Exception as exc:
                _synth_entry["emissive"] = {"ok": False, "error": repr(exc)}
        else:
            _synth_entry["emissive"] = {"skipped": True,
                                        "reason": "no led/screen/emissive zone in manifest"}
        _synth_entry["ok"] = (bool(_synth_entry.get("roughness", {}).get("ok"))
                              or bool(_synth_entry.get("emissive", {}).get("ok")))
        audit.append(_synth_entry)
    elif _texture_du_service:
        # EMISSIF SUR UNE TEXTURE DEJA FINIE. Sauter la chaine de reparation
        # est juste (elle dechiquette une texture finie), mais l'emissif
        # partait avec elle: neons, ecran allume, ventilateurs RGB et clavier
        # retroeclaire sortaient ETEINTS (mesure: emissiveFactor [0,0,0] sur
        # tout le studio VIZION, aucune extension declaree).
        # Or emissive_synth n'est PAS une retouche: il LIT la baseColor pour en
        # deriver un masque et n'AJOUTE qu'emissiveTexture + emissiveFactor +
        # KHR_materials_emissive_strength. La couleur livree n'est jamais
        # modifiee. C'est donc la seule etape matieres qui reste legitime ici.
        # Auto-limitant: le masque vient de la TEXTURE — si rien n'y est
        # lumineux, la couverture est nulle et on n'applique rien.
        _em_entry = {"stage": "channel_synth_emissif", "ok": False}
        try:
            _veut_em, _teintes = _emission_demandee(
                prompt, os.environ.get("AURORA_PROMPT_ORIGINAL", ""))
            _em_entry["demande_lumineuse"] = _veut_em
            _em_entry["teintes"] = _teintes
            if _veut_em and final_mesh_path and Path(str(final_mesh_path)).is_file():
                import emissive_synth as _es2
                _em_png2 = str(output_dir / f"{run_id}_emissive.png")
                _em_glb2 = str(output_dir / f"{run_id}_mesh_emissive.glb")
                # SATURATION: un tube ETEINT est peint en VERRE PALE, pas en
                # couleur vive — mesure sur les neons du bureau VIZION: teinte
                # cyan franche mais saturation mediane 0.03 (p90 0.18), la ou
                # le defaut 0.55 vise une surface deja allumee. A 0.55 le
                # masque etait vide: 0.00%. Quand la demande NOMME les teintes,
                # c'est le filtre de teinte qui porte la selectivite (le bois,
                # 72,7% de cet atlas, est exclu d'office), donc on peut relacher
                # la saturation sans ouvrir la porte au reste de l'objet.
                _sat_min = 0.18 if _teintes else 0.55
                _em_entry["sat_min"] = _sat_min
                _r2 = _es2._run(argparse.Namespace(
                    glb=str(final_mesh_path), output=_em_png2, hues=_teintes,
                    strength=float(os.environ.get("AURORA_EMISSIVE_STRENGTH", "5.0")),
                    sat_min=_sat_min, val_min=0.60, size=2048, apply=_em_glb2))
                _cov = float(_r2.get("coverage_pct") or 0.0)
                _em_entry["coverage_pct"] = _cov
                # une couverture quasi nulle = rien de lumineux dans la
                # texture: on ne remplace pas le fichier pour rien.
                if _cov >= 0.05 and Path(_em_glb2).is_file():
                    final_mesh_path = _em_glb2
                    _em_entry["ok"] = True
                    print("PROGRESS:matieres:surfaces lumineuses allumees "
                          "(%.2f%% de la texture%s) — couleur livree intacte"
                          % (_cov, (", teintes: " + _teintes) if _teintes else ""),
                          flush=True)
                else:
                    _em_entry["skipped"] = "aucune surface lumineuse dans la texture"
        except Exception as _eme:  # noqa: BLE001
            _em_entry["error"] = repr(_eme)
        audit.append(_em_entry)
    else:
        audit.append({"stage": "channel_synth", "skipped": True,
                      "reason": ("AURORA_MATERIAL_INTEL=0" if not material_intel_enabled
                                 else "no material manifest")})

    # GÉNÉRATION PAR PIÈCES (05/12/2026, `generation_par_pieces`) : quand la lecture de la demande annonce des pièces
    # distinctes (champ `pieces`), le maillage fin est découpé en une primitive par pièce sur le guide de PartCrafter,
    # et ne l'est que si les pièces complétées par HoloPart sont mesurées saines. Après la chaîne de forme et de
    # matières (qui relit le fichier d'un seul tenant) et avant le rig, qui voit alors les pièces. Une scène, une
    # pièce de scène ou plusieurs sujets n'y passent pas.
    if not _piece_de_scene:
        final_mesh_path = _generer_par_pieces(
            final_mesh_path, front_ref, lecture=_LECTURES_DEMANDE.get(run_id), run_id=run_id, output_dir=output_dir,
            audit=audit,
            sujet_unique=not (_PERSONNAGES_PLACES.get(run_id) or (locals().get("_exemplaires_attendus") or 1) > 1))

    # Stage 4 (optional) — motion bake via rigify
    # Un humain decrit le mouvement DANS la phrase ("un homme qui marche", "une
    # fontaine qui coule"), pas dans un champ separe. Sans motion_prompt explicite,
    # on le DERIVE du prompt principal et on laisse la machinerie de mouvement
    # (motion_parser puis classifier LLM) trancher s'il y a un vrai mouvement :
    # "un homme qui marche" -> character.walk_cycle ; "un homme"/"une pomme" -> null
    # -> rigid_static -> aucune animation. Aucun verbe code en dur, c'est l'IA qui
    # comprend le mouvement decrit naturellement.
    # 31/07 (mesure sur le vase de preuve): deriver motion_prompt du prompt
    # PRINCIPAL sans filtre faisait croire a l'acceptation finale que TOUT
    # run "voulait du mouvement" — un vase statique etait rejete pour
    # « motion required but no animation channels ». On ne derive que si le
    # prompt contient REELLEMENT un mouvement (meme detecteur que la porte),
    # et la variable reste distincte pour l'acceptation.
    # Quand la posture vient d'un squelette pose en aval (voie service), la
    # derivation locale est au mieux redondante, au pire fausse: elle a
    # route un ENTREPRENEUR vers l'animateur d'eau (27/08). L'appelant qui
    # sait qu'il posera le personnage lui-meme coupe cette passe.
    # ANIMATION DÉSACTIVÉE = AUCUN MOUVEMENT DÉRIVÉ (21/11/2026). Banc du 21/11/2026 : « Asterix qui brandit son
    # glaive », animation désactivée, a quand même dérivé un mouvement de la phrase et tenté une animation (étape
    # motion_bake, refusée). Le bouton Animation est la décision de l'utilisateur : désactivé, le résultat est
    # statique et l'action demandée est SCULPTÉE dans la pose de la référence (reference_selon_animation garde la
    # phrase entière, le prompt de référence porte la pose de l'action avec ses objets tenus).
    _motion_locale = os.environ.get("AURORA_MOTION_LOCALE", "1") == "1"
    if not _motion_locale and not motion_prompt:
        audit.append({"stage": "motion_locale", "skipped": True,
                      "reason": "la posture est posee par un squelette en aval"})
    # Composition du prompt de référence (voie du contrat de lecture) : rapportée au journal du run.
    _compo_ref = (_LECTURES_DEMANDE.get(run_id) or {}).get("prompt_reference")
    if isinstance(_compo_ref, dict) and not any(e.get("stage") == "prompt_reference" for e in audit):
        audit.append({"stage": "prompt_reference", **_compo_ref})
    _derivation = mouvement_a_deriver(animation, motion_prompt, _LECTURES_DEMANDE.get(run_id), prompt,
                                      motion_locale=_motion_locale)
    motion_prompt, _motion_derive = _derivation["motion_prompt"], _derivation["derive"]
    if _derivation["audit"]:
        audit.append(_derivation["audit"])
    if _motion_derive:
        print(f"PROGRESS:animation:mouvement derive du prompt naturel: '{motion_prompt[:80]}'", flush=True)
    rigged_mesh = None
    _rig_only_applied = False
    _rig_only_report: dict | None = None
    if motion_prompt:
        motion_res = run_motion_bake(
            Path(final_mesh_path), motion_prompt, run_id, output_dir,
            subject_kind=(subject_kind_hint or kind or ""),
            prompt=prompt,
            _motion_derive=_motion_derive,
        )
        audit.append({"stage": "motion_bake",
                      "motion_prompt": motion_prompt,
                      **motion_res})
        if motion_res.get("ok"):
            rigged_mesh = motion_res["rigged_mesh"]
            _bvh_source_mouvement = motion_res.get("source_bvh")
            try:
                from pbr_cartography import transfer_pbr_from_source_glb as _tpbr_anim
                _tpbr_anim(str(final_mesh_path), str(rigged_mesh), prompt_context=prompt)
            except Exception:  # noqa: BLE001
                pass
            _fspec = motion_res.get("motion_spec") or {}
            if (material_manifest_data is not None
                    and float(_fspec.get("amplitude", 0.0) or 0.0) > 0.01):
                _labels_fluides = ("water", "eau", "lava", "lave", "sea", "lake", "river")
                for _z in material_manifest_data.get("zones", []):
                    if (str(_z.get("label", "")).lower() in _labels_fluides
                            and (_z.get("target") or {}).get("mask_png")):
                        _z["flow"] = {"vitesse": float(_fspec.get("vitesse", 1.0)),
                                      "direction": [0.0, -1.0]}
                        print(f"PROGRESS:matieres:ecoulement continu embarque dans le GLB "
                              f"(zone {_z.get('zone_id')}, vitesse {_fspec.get('vitesse', 1.0)})", flush=True)
    elif _motion_locale and str(animation or "").strip().lower() == "on":
        try:
            from universal_gltf_rigger import (
                detect_rig_only_request,
                rig_glb_universally,
                rig_multi_character_glbs,
            )
            _rig_det = detect_rig_only_request(
                prompt,
                animation_flag=animation,
                motion_prompt=motion_prompt,
                request_reading=_LECTURES_DEMANDE.get(run_id) or _contrat,
            )
            if _rig_det.get("rig_only"):
                _rig_out = output_dir / f"{run_id}_rigged.glb"
                _contrat_r = _LECTURES_DEMANDE.get(run_id) or _contrat or {}
                _natures_r = [
                    str(s.get("nature_en") or s.get("nature") or "").strip()
                    for s in (_contrat_r.get("sujets") or [])
                    if isinstance(s, dict) and str(s.get("nature_en") or s.get("nature") or "").strip()
                ]
                _rig_prompt_ctx = f"{prompt} ({', '.join(_natures_r)})" if _natures_r else prompt
                _rig_sk = subject_kind_hint or (kind if kind and kind != "generic" else "auto")
                _places_rig = _PERSONNAGES_PLACES.get(run_id) or []
                print("PROGRESS:rig:Animation activée sans mouvement — rigging squelettique universel glTF 2.0...", flush=True)
                if len(_places_rig) >= 2 and all(Path(str(p.get("glb") or "")).is_file() for p in _places_rig):
                    _rig_res = rig_multi_character_glbs(
                        _places_rig,
                        _rig_out,
                        sujets_contrat=list(_contrat_r.get("sujets") or []),
                        attribution=list(_ATTRIBUTION_IDENTITE.get(run_id) or []),
                        prompt_fallback=_rig_prompt_ctx,
                        subject_kind=_rig_sk,
                        rig_only=True,
                        reference_static_glb=final_mesh_path,
                    )
                    if _rig_res.get("ok"):
                        for _pr in _rig_res.get("personnages_rigges") or []:
                            _idx_pr = int(_pr.get("index", -1))
                            if 0 <= _idx_pr < len(_places_rig):
                                _places_rig[_idx_pr]["rigged_glb"] = _pr.get("rigged_glb")
                else:
                    _rig_res = rig_glb_universally(
                        final_mesh_path,
                        _rig_out,
                        prompt=_rig_prompt_ctx,
                        subject_kind=_rig_sk,
                        rig_only=True,
                        reference_static_glb=final_mesh_path,
                    )
                audit.append({"stage": "universal_rig_only", **_rig_res})
                if _rig_res.get("ok") and _rig_out.is_file():
                    rigged_mesh = str(_rig_out)
                    _rig_only_applied = True
                    _rig_only_report = _rig_res
                    print(f"PROGRESS:rig:{_rig_res.get('user_message_fr', 'Modèle bien riggé.')}", flush=True)
        except Exception as _ure:  # noqa: BLE001
            audit.append({"stage": "universal_rig_only", "ok": False, "error": repr(_ure)})

    # POIDS DE PEAU (21/11/2026). Mesuré sur le banc : les rigs livrés déchirent le maillage (étirement p99 de 44
    # à 169 sous l'épreuve de pose, contre 0,1 à 4,7 pour quatre rigs professionnels), parce que leurs poids
    # suivent la distance à l'os dans l'espace : une main contre la hanche part avec le bassin. Ils sont
    # recalculés le long de la SURFACE pour le même squelette (`poids_de_peau`), ici, avant la planche argile,
    # les portes et le rangement, pour que tout ce qui suit voie le rig livré. Le fichier n'est remplacé que si le
    # rig MESURÉ est meilleur ; sinon il reste tel quel et l'audit dit pourquoi. AURORA_POIDS_DE_PEAU=0 coupe.
    if rigged_mesh and os.environ.get("AURORA_POIDS_DE_PEAU", "1") == "1":
        _a_reponderer = [str(rigged_mesh)] + [
            str(_p.get("rigged_glb")) for _p in (_PERSONNAGES_PLACES.get(run_id) or [])
            if _p.get("rigged_glb") and Path(str(_p.get("rigged_glb"))).is_file()
            and str(_p.get("rigged_glb")) != str(rigged_mesh)]
        for _fichier_rig in _a_reponderer:
            try:
                import poids_de_peau as _pdp
                _pp = _pdp.recalculer(_fichier_rig)
                audit.append(_audit_des_poids_de_peau(_fichier_rig, _pp))
                _av, _ap = _pp.get("avant") or {}, _pp.get("apres") or {}
                if _pp.get("modifie"):
                    print("PROGRESS:rig:poids de peau recalculés le long de la surface (%s) — étirement sous pose "
                          "%.3g → %.3g, surface captée par un os voisin %.3g → %.3g"
                          % (Path(_fichier_rig).name, _av.get("etirement_p99") or 0.0, _ap.get("etirement_p99") or 0.0,
                             _av.get("captation") or 0.0, _ap.get("captation") or 0.0), flush=True)
                else:
                    print("PROGRESS:rig:poids de peau gardés (%s) — %s"
                          % (Path(_fichier_rig).name, str(_pp.get("motif"))[:200]), flush=True)
            except Exception as _ppe:  # noqa: BLE001 - le fichier d'origine est intact : le juge mesuré tranchera
                audit.append({"stage": "poids_de_peau", "ok": False, "fichier": Path(_fichier_rig).name,
                              "error": repr(_ppe)})

    # MOUVEMENT EN ARGILE. Pendant anime du {run}_GEOMETRIE.png statique:
    # les couleurs masquent les defauts de deformation (dechirures, plis,
    # glissements de pieds); la planche argile les montre. Produit pour CHAQUE
    # generation animee, par le meme chemin UI/CLI. AURORA_MOTION_CLAY=0 coupe.
    if rigged_mesh and not _rig_only_applied and os.environ.get("AURORA_MOTION_CLAY", "1") == "1":
        try:
            import motion_clay_render as _mcr
            _clay = _mcr.render(str(rigged_mesh),
                                str(output_dir / f"{run_id}_MOUVEMENT_GEOMETRIE.png"),
                                frames=8)
            audit.append({"stage": "motion_clay", **{k: v for k, v in _clay.items()
                                                     if k != "frames_dir"}})
            if _clay.get("ok"):
                print("PROGRESS:animation:planche argile du mouvement ecrite "
                      "(%d instants, variation %s)" % (_clay.get("frames", 0),
                                                       _clay.get("variation")),
                      flush=True)
            else:
                print("PROGRESS:animation:planche argile impossible (%s)"
                      % str(_clay.get("error"))[:80], flush=True)
        except Exception as _mce:  # noqa: BLE001
            audit.append({"stage": "motion_clay", "ok": False, "error": repr(_mce)})

    # STATIQUE UNIQUEMENT. Avec rigged_mesh ici, la chaine materiaux->matte
    # s'appliquait au modele ANIME: le "modele" livre contenait la danse, et
    # juges/rendus/viewer regardaient une FRAME de mouvement — d'ou "bras
    # fondus", "penche", "il tourne sur lui-meme" (verdicts utilisateur), des
    # semaines de fausses pistes. Le fichier anime a sa propre voie.
    final_delivery_mesh = final_mesh_path
    if material_intel_enabled and material_manifest_data is not None:
        try:
            import glb_material_writer as _gmw
            _mw_out = str(output_dir / f"{run_id}_final_materials.glb")
            _mw_res = _gmw.apply_manifest(str(final_delivery_mesh),
                                          material_manifest_data, _mw_out,
                                          alpha_fallback=False)
            # GARDE D'INTEGRITE GEOMETRIQUE. Cet ecrivain a DESINTEGRE un
            # modele (bisection 25/07: mesh_ao parfait -> final_materials en
            # poussiere/mini, matte herite). Une etape doit PROUVER qu'elle
            # n'a pas detruit la geometrie: faces identiques, bbox stable,
            # sinon elle est annulee et la chaine continue sur le fichier sain.
            if _mw_res.get("ok"):
                try:
                    # Un écrivain de MATIÈRES ne déplace AUCUN sommet et ne retire aucun triangle. La garde
                    # compare donc les triangles eux-mêmes, quel que soit leur découpage en primitives : comparer
                    # un nombre de sommets annulait toute découpe par zone de matière (un lecteur qui recopie les
                    # sommets de chaque primitive en compte trois fois plus pour trois primitives).
                    from juge_3d import maillage as _mj_ig
                    _memes, _ecart_ig = _mj_ig.memes_triangles(_mj_ig.lire(str(final_delivery_mesh)),
                                                               _mj_ig.lire(_mw_out))
                    if not _memes:
                        _mw_res = {"ok": False,
                                   "error": "integrite geometrique violee (%s)" % _ecart_ig}
                        print("PROGRESS:matieres:etape ANNULEE — integrite "
                              "geometrique violee, mesh precedent conserve",
                              flush=True)
                        try:
                            os.remove(_mw_out)
                        except OSError:
                            pass
                except Exception as _ige:  # noqa: BLE001
                    audit.append({"stage": "material_write_integrite",
                                  "ok": False, "error": repr(_ige)})
            _mw_gate = {}
            if _mw_res.get("ok"):
                try:
                    import stage_quality_gate as _sqg
                    _mw_transp = any(
                        float((z.get("channels") or {}).get("transmission", 0.0)) >= 0.5
                        and (z.get("target") or {}).get("mask_png")
                        for z in (material_manifest_data.get("zones") or []))
                    _mw_gate = _sqg.gate(final_delivery_mesh, _mw_out, "material_write",
                                         expected_transparency=_mw_transp)
                    if _mw_transp:
                        print("PROGRESS:matieres:transparence attendue (zone eau/verre) — "
                              "gate saturation adapte", flush=True)
                except Exception as _ge:  # noqa: BLE001
                    _mw_gate = {"skipped": True, "reason": repr(_ge)}
            print(f"PROGRESS:matieres:{_mw_res.get('zones_applied', 0)} zone(s) de matiere appliquee(s)", flush=True)
            audit.append({"stage": "material_write", "ok": bool(_mw_res.get("ok")),
                          "output": _mw_res.get("output"),
                          "zones_applied": _mw_res.get("zones_applied"),
                          "materials_touched": _mw_res.get("materials_touched"),
                          "extensions_used": _mw_res.get("extensions_used"),
                          "gate": _mw_gate,
                          "errors": _mw_res.get("errors")})
            if _mw_res.get("ok"):
                if _mw_gate.get("degraded"):
                    try:
                        shutil.copyfile(str(final_delivery_mesh), _mw_out)
                    except Exception:  # noqa: BLE001
                        pass
                    audit.append({"stage": "material_write_revert", "reverted": True,
                                  "reasons": _mw_gate.get("reasons"),
                                  "note": "materiaux annules: degradation detectee, mesh precedent copie en final"})
                final_delivery_mesh = _mw_out
        except Exception as exc:
            audit.append({"stage": "material_write", "ok": False, "error": repr(exc)})
    else:
        audit.append({"stage": "material_write", "skipped": True,
                      "reason": ("AURORA_MATERIAL_INTEL=0" if not material_intel_enabled
                                 else "no material manifest")})

    # v79w — Native texture precision (position-independent). Kills the baked
    # cream/yellow tint + medium shadow bake on "white/light plastic" regions
    # of TRELLIS.2 atlases. Purely chroma clamp + value floor on an HSV mask,
    # NO spatial op (blur/dilate/CLAHE), so it can't reveal atlas UV islands.
    # Opt-in via AURORA_NATIVE_PRECISION=1 (auto-set by --max-precision).
    # Skipped silently if the mesh has no baseColorTexture (procedural, etc.).
    if os.environ.get("AURORA_LIGHT_PLASTIC_PRECISION") == "1":
        try:
            import native_texture_precision as _prec
            _prec_out = str(output_dir / f"{run_id}_final_precision.glb")
            _prec_res = _prec.run(
                str(final_delivery_mesh), _prec_out,
                delight_strength=float(os.environ.get("AURORA_PRECISION_STRENGTH", "0.55")),
                clahe_clip=float(os.environ.get("AURORA_PRECISION_CLAHE", "0.0")),
                clahe_tile=int(os.environ.get("AURORA_PRECISION_TILE", "32")),
            )
            audit.append({"stage": "native_texture_precision", **{
                k: v for k, v in _prec_res.items() if k not in ("input", "output")
            }, "output": _prec_out})
            if _prec_res.get("ok"):
                final_delivery_mesh = _prec_out
                print("PROGRESS:matieres:precision native appliquee "
                      f"(chroma killed {_prec_res.get('delight',{}).get('chroma_killed',0)}, "
                      f"band lifted {_prec_res.get('delight',{}).get('band_lifted',0)})",
                      flush=True)
        except Exception as exc:  # noqa: BLE001
            audit.append({"stage": "native_texture_precision", "ok": False,
                          "error": repr(exc)})
    else:
        audit.append({"stage": "native_texture_precision", "skipped": True,
                      "reason": "Original albedo preserved: global light-plastic correction is not a general material enhancement."})

    # VISAGE : le generateur re-echantillonne sa reference a 518 px -> sur un cadrage
    # plein-pied la tete n'y fait plus que ~55 px, et il ne peut pas sculpter des yeux
    # qu'il ne voit pas (d'ou les yeux en pastilles et la barbe en bouillie). Mais
    # l'information EXISTE: la reference, elle, a un visage net aux yeux ouverts.
    # On la reprojette donc sur la tete, recalee par ses 5 reperes faciaux (le
    # detecteur les donne sur la reference ET sur un rendu ortho du mesh), puis par
    # flot optique. Mesure dans le vrai viewer: nettete du visage +90%/+60%/+125%.
    # No-op silencieux si aucun visage n'est detecte (objet, animal, vehicule...).
    if os.environ.get("AURORA_FACE_REFINE") == "1":
        try:
            _fr_script = str(REPO_ROOT / "application" / "python-services" / "face_refine.py")
            _fr_out = str(output_dir / f"{run_id}_face.glb")
            _fr_cmd = [sys.executable, _fr_script, str(final_delivery_mesh),
                       _fr_out, "--views", "3", "--res", "1024",
                       "--strength", os.environ.get("AURORA_FACE_STRENGTH", "0.85")]
            if front_ref.is_file():
                _fr_cmd += ["--reference", str(front_ref)]
            _fr = subprocess.run(_fr_cmd, capture_output=True, text=True,
                                 timeout=2400, check=False)
            _fr_res = {}
            for _line in (_fr.stdout or "").splitlines():
                if _line.startswith("AURORA_FACE_REFINE_RESULT "):
                    _fr_res = json.loads(_line.split(" ", 1)[1])
            if _fr_res.get("ok") and os.path.isfile(_fr_out) and os.path.getsize(_fr_out) > 1000:
                final_delivery_mesh = _fr_out
                audit.append({"stage": "face_refine", "ok": True,
                              "front_azimuth": _fr_res.get("front_azimuth"),
                              "views": len(_fr_res.get("views") or []),
                              "texels": _fr_res.get("texels"), "output": _fr_out})
            else:
                audit.append({"stage": "face_refine", "skipped": True,
                              "reason": _fr_res.get("error") or "aucun visage"})
        except Exception as _fre:  # noqa: BLE001
            audit.append({"stage": "face_refine", "ok": False, "error": repr(_fre)})

    # REALISME MATIERE : deja calibre par style dans pbr_cartography.py lorsque
    # _texture_du_service est actif. Ce fallback Blender ne tourne que pour les
    # maillages externes depourvus de calibration ORM native.
    if os.environ.get("AURORA_ROUGHNESS_REALISM", "0") == "1" and not _texture_du_service:
        try:
            import shutil as _sh
            _rr_script = str(REPO_ROOT / "application" / "python-services" / "roughness_realism.py")
            _rr_out = str(output_dir / f"{run_id}_matte.glb")
            _blender = os.environ.get("AURORA_BLENDER") or _sh.which("blender") or "blender"
            _gloss_requested = re.search(r"\b(glossy|glazed|polished|brillant|brillante|verni|vernie)\b", prompt, re.I)
            _rr_floor = os.environ.get("AURORA_ROUGHNESS_FLOOR", "0.18" if _gloss_requested else "0.62")
            _rr = subprocess.run([_blender, "-b", "-P", _rr_script, "--",
                                  str(final_delivery_mesh), _rr_out, _rr_floor],
                                 capture_output=True, text=True, timeout=600, check=False)
            if "ROUGH_REALISM_OK" in (_rr.stdout or "") and os.path.isfile(_rr_out) and os.path.getsize(_rr_out) > 1000:
                final_delivery_mesh = _rr_out
                audit.append({"stage": "roughness_realism", "ok": True,
                              "floor": float(_rr_floor), "output": _rr_out})
            else:
                audit.append({"stage": "roughness_realism", "ok": False,
                              "error": (_rr.stderr or _rr.stdout or "")[-200:]})
        except Exception as _rre:  # noqa: BLE001
            audit.append({"stage": "roughness_realism", "ok": False, "error": repr(_rre)})

    # Synthèse géométrique et optique native des vases/récipients creux en verre/cristal gravés
    try:
        from crystal_vessel_sculptor import (
            is_engraved_or_shaped_vessel_prompt as _is_crystal_vessel,
            generate_crystal_vessel_deliverables as _gen_crystal_vessel,
        )
        _eff_vessel_prompt = f"{prompt} {os.environ.get('AURORA_PROMPT_ORIGINAL', '')}"
        if _is_crystal_vessel(_eff_vessel_prompt) and re.search(
            r"\b(verre|cristal|glass|crystal|transparent|refractif|refractive|grav(?:er|é|ee|es|ure)|forme\s+de\s+c(?:oe|œ)ur)\b",
            _eff_vessel_prompt.lower(),
        ):
            _cv_out = str(output_dir / f"{run_id}_crystal_vessel.glb")
            _cv_modify_src = os.environ.get("AURORA_MODIFY_FROM_GLB") or str(output_dir)
            _cv_res = _gen_crystal_vessel(
                prompt=_eff_vessel_prompt,
                output_glb_path=_cv_out,
                modify_from=_cv_modify_src,
            )
            if _cv_res.get("ok") and Path(_cv_out).is_file():
                final_delivery_mesh = _cv_out
                mesh_path = Path(_cv_out)
                audit.append({"stage": "crystal_vessel_sculptor", **_cv_res})
    except Exception as _cve:  # noqa: BLE001
        audit.append({"stage": "crystal_vessel_sculptor", "ok": False, "error": repr(_cve)})

    # Garantie d'integrite PBR et des 9 extensions optiques glTF 2.0 (KHR_materials_*)
    # sur le livrable statique final et le livrable anime avant controles et livraison.
    try:
        from pbr_cartography import (
            inject_gltf_optical_extensions as _inject_pbr_ext,
            resolve_pbr_optical_profile as _resolve_pbr_prof,
            transfer_pbr_from_source_glb as _transfer_pbr_final,
        )
        _style_ctx_pbr = os.environ.get("AURORA_PROMPT_CONTEXT") or os.environ.get("AURORA_3D_STYLE") or ""
        _pbr_prompt_eff = f"{prompt} {_style_ctx_pbr}".strip() if _style_ctx_pbr else prompt
        _pbr_prof_final = _resolve_pbr_prof(_pbr_prompt_eff)
        _env_rf = os.environ.get("AURORA_ROUGHNESS_FLOOR")
        if _env_rf:
            try:
                _pbr_prof_final["roughness_floor"] = max(float(_pbr_prof_final.get("roughness_floor", 0.0)), float(_env_rf))
            except ValueError:
                pass
        if Path(str(mesh_path)).is_file() and Path(str(final_delivery_mesh)).is_file():
            if Path(str(mesh_path)).resolve() != Path(str(final_delivery_mesh)).resolve():
                _transfer_pbr_final(str(mesh_path), str(final_delivery_mesh), prompt_context=_pbr_prompt_eff)
            _inject_pbr_ext(str(final_delivery_mesh), _pbr_prof_final)
        if rigged_mesh and Path(str(rigged_mesh)).is_file() and Path(str(final_delivery_mesh)).is_file():
            _transfer_pbr_final(str(final_delivery_mesh), str(rigged_mesh), prompt_context=_pbr_prompt_eff)
            _inject_pbr_ext(str(rigged_mesh), _pbr_prof_final)
    except Exception:  # noqa: BLE001
        pass

    # ── GEOMETRIE PURE (toujours produite) ──────────────────────────────────
    # Demande utilisateur: parmi les nombreux fichiers (matte, ao, rough,
    # final_materials...) on ne distingue pas la geometrie. On produit donc
    # SYSTEMATIQUEMENT un rendu blanc mat, sans texture ni couleur, clairement
    # nomme GEOMETRIE — pour juger le lissage, les details et la progression
    # d'une generation a l'autre. Desactivable: AURORA_GEOMETRIE=0.
    if os.environ.get("AURORA_GEOMETRIE", "1") == "1":
        try:
            sys.path.insert(0, str(Path(__file__).parent))
            from mesh_screenshot import render_mesh_screenshots as _rms  # noqa: WPS433
            _geo_png = str(output_dir / f"{run_id}_GEOMETRIE.png")
            print("PROGRESS:geometrie:rendu de la geometrie pure (blanc mat, sans texture)...",
                  flush=True)
            _geo = _rms(mesh_path=str(final_delivery_mesh), output_path=_geo_png,
                        views=["front", "left", "back", "right"],
                        resolution=(900, 900), clay=True)
            audit.append({"stage": "geometrie_pure", "ok": bool(_geo.get("ok")),
                          "vues": [s.get("path") for s in (_geo.get("screenshots") or [])],
                          "sommets": _geo.get("vertex_count"),
                          "faces": _geo.get("face_count"),
                          "error": _geo.get("error")})
        except Exception as _geoe:  # noqa: BLE001
            audit.append({"stage": "geometrie_pure", "ok": False, "error": repr(_geoe)})

    if os.environ.get("AURORA_VLM_CRITIC") == "1":
        critic = _run_vlm_critic(final_delivery_mesh, prompt, run_id, output_dir)
        audit.append({"stage": "vlm_critic", **critic})
        suggestion = critic.get("suggestion_reference") or ", ".join(critic.get("missing") or [])
        if critic.get("ran") and not critic.get("ok") and not _vlm_retry and suggestion:
            retry_prompt = prompt.rstrip(",. ") + ", " + suggestion
            audit.append({"stage": "vlm_critic_retry", "ok": True,
                          "retry_prompt": retry_prompt[:500]})
            retry = _run_pipeline_core(
                retry_prompt, run_id,
                output_dir=output_dir, multi_view=multi_view,
                motion_prompt=motion_prompt, force=True,
                images=images, purpose=purpose,
                subject_kind_hint=subject_kind_hint, animation=animation, contrat=contrat,
                engine=engine, allow_scene=allow_scene, _vlm_retry=True,
            )
            retry["audit_trail"] = audit + (retry.get("audit_trail") or [])
            retry["vlm_retry"] = True
            retry["original_prompt"] = prompt
            return retry
    # Auto-correction texture/couleur avant l'acceptation finale: si le mesh
    # livre est encore depourvu de couleur reelle (gris/blanc sans texture ni COLOR_0)
    # alors qu'une reference visuelle existe, on projette la reference (texture_fidelity)
    # puis on cuit les couleurs par sommet en repli pour ne jamais livrer un mesh nu.
    try:
        if Path(str(final_delivery_mesh)).is_file() and not _a_de_la_couleur(str(final_delivery_mesh)) and front_ref.is_file():
            print("PROGRESS:matieres:auto-correction couleur/texture sur le mesh final...", flush=True)
            _ac_fid_out = output_dir / f"{run_id}_autocorrect_fidelity.glb"
            _ac_fid_script = str(REPO_ROOT / "application" / "python-services" / "texture_fidelity.py")
            _ac_fp = subprocess.run(
                [sys.executable, _ac_fid_script, "--mesh", str(final_delivery_mesh), "--photo", str(front_ref), "--output", str(_ac_fid_out)],
                capture_output=True, text=True, timeout=1800, check=False,
            )
            if _ac_fid_out.is_file() and _ac_fid_out.stat().st_size > 1000 and _a_de_la_couleur(str(_ac_fid_out)):
                final_delivery_mesh = str(_ac_fid_out)
                audit.append({"stage": "autocorrection_texture", "ok": True, "method": "texture_fidelity", "output": str(_ac_fid_out)})
            else:
                from auto_rescue_mesh import bake as _ac_bake
                _ac_baked_out = output_dir / f"{run_id}_autocorrect_baked.glb"
                _ac_b = _ac_bake(Path(str(final_delivery_mesh)), front_ref, _ac_baked_out, kind)
                if _ac_b.get("ok") and _ac_baked_out.is_file() and _ac_baked_out.stat().st_size > 1000:
                    final_delivery_mesh = str(_ac_baked_out)
                    audit.append({"stage": "autocorrection_texture", "ok": True, "method": "bake_vertex_colors", "output": str(_ac_baked_out)})
                else:
                    audit.append({"stage": "autocorrection_texture", "ok": False, "error": _ac_b.get("error")})
    except Exception as _ace:  # noqa: BLE001
        audit.append({"stage": "autocorrection_texture", "ok": False, "error": repr(_ace)})

    # l'acceptation ne juge le MOUVEMENT que s'il a ete DEMANDE (explicite ou
    # reellement decrit) — jamais sur une derive par copie du prompt.
    final_acceptance = run_final_acceptance(
        final_delivery_mesh, prompt, kind,
        motion_prompt if not _motion_derive or rigged_mesh else None,
        rig_only=True if _rig_only_applied else None,
    )
    audit.append({
        "stage": "final_acceptance_gate",
        "ok": final_acceptance.get("ok", False),
        "acceptance_ok": final_acceptance.get("acceptance_ok", False),
        "engineer_grade": final_acceptance.get("engineer_grade"),
        "threshold": final_acceptance.get("threshold"),
        "hard_failures": final_acceptance.get("hard_failures") or [],
        "suggested_fixes": final_acceptance.get("suggested_fixes") or [],
    })

    if not final_acceptance.get("acceptance_ok", False):
        # Passe d'auto-correction sur echec de la porte finale (auto_rescue + re-verification)
        try:
            print("PROGRESS:qualite:auto-correction suite au controle qualite final...", flush=True)
            _retry_rescue_dir = output_dir / f"rescue_final_{run_id}"
            _retry_rescue = auto_rescue(Path(str(final_delivery_mesh)), front_ref, prompt, _retry_rescue_dir)
            if _retry_rescue.get("ok") and _retry_rescue.get("final_mesh") and Path(str(_retry_rescue["final_mesh"])).is_file():
                _cand_mesh = str(_retry_rescue["final_mesh"])
                _cand_acc = run_final_acceptance(
                    _cand_mesh, prompt, kind,
                    motion_prompt if not _motion_derive or rigged_mesh else None,
                )
                audit.append({
                    "stage": "final_acceptance_self_correction",
                    "ok": _cand_acc.get("ok", False),
                    "acceptance_ok": _cand_acc.get("acceptance_ok", False),
                    "engineer_grade": _cand_acc.get("engineer_grade"),
                    "mesh": _cand_mesh,
                })
                if _cand_acc.get("acceptance_ok", False) or (
                    float(_cand_acc.get("engineer_grade") or 0) > float(final_acceptance.get("engineer_grade") or 0)
                ):
                    final_delivery_mesh = _cand_mesh
                    final_acceptance = _cand_acc
        except Exception as _sc_exc:  # noqa: BLE001
            audit.append({"stage": "final_acceptance_self_correction", "ok": False, "error": repr(_sc_exc)})

    elapsed = round(time.time() - started_at, 1)
    if not final_acceptance.get("acceptance_ok", False):
        failures = final_acceptance.get("hard_failures") or [final_acceptance.get("error") or "final acceptance failed"]
        historical_fallback = None
        if (os.environ.get("AURORA_HISTORICAL_PERSON_FALLBACK") == "1"
                and _engine_choice == "auto"
                and _should_try_historical_person_fallback(prompt, kind, final_acceptance)):
            historical_fallback = _run_historical_person_fallback(
                prompt, kind, motion_prompt, run_id, output_dir, audit,
                final_delivery_mesh, final_acceptance,
            )
            if historical_fallback.get("ok"):
                elapsed = round(time.time() - started_at, 1)
                fallback_mesh = historical_fallback["glb_path"]
                fallback_acceptance = historical_fallback["acceptance"]
                _record_pipeline_dispatch(
                    run_id, prompt, started_at_iso,
                    status="done",
                    verdict=(
                        "ai_generation rejected, accepted volumetric historical fallback "
                        f"({historical_fallback['template']}), elapsed {elapsed}s, "
                        f"acceptance {fallback_acceptance.get('engineer_grade')}/"
                        f"{fallback_acceptance.get('threshold')}"
                    ),
                    files_touched=[
                        str(front_ref), str(mesh_path), str(final_delivery_mesh),
                        str(fallback_mesh),
                    ],
                    metadata={
                        "run_id": run_id,
                        "kind": kind,
                        "multi_view": multi_view,
                        "elapsed_s": elapsed,
                        "pipeline": "ai_generation+procedural_fallback",
                        "procedural_template": historical_fallback["template"],
                        "rejected_mesh": str(final_delivery_mesh),
                        "final_mesh": str(fallback_mesh),
                        "rejected_engineer_grade": final_acceptance.get("engineer_grade"),
                        "acceptance_ok": True,
                        "engineer_grade": fallback_acceptance.get("engineer_grade"),
                    },
                )
                return {
                    "ok": True,
                    "schema": "aurora.pipeline.v1",
                    "run_id": run_id,
                    "prompt": prompt,
                    "kind": kind,
                    "pipeline": "ai_generation+procedural_fallback",
                    "procedural_template": historical_fallback["template"],
                    "params": historical_fallback.get("params"),
                    "multi_view": multi_view,
                    "motion_prompt": motion_prompt,
                    "rigged_mesh": None,
                    "front_reference": str(front_ref),
                    "raw_mesh": str(mesh_path),
                    "rescued_mesh": rescue["final_mesh"],
                    "rejected_mesh": str(final_delivery_mesh),
                    "final_mesh": str(fallback_mesh),
                    "size_bytes": historical_fallback.get("size_bytes"),
                    "initial_score": rescue["initial_score"],
                    "final_score": rescue["final_score"],
                    "score_delta": rescue["score_delta"],
                    "elapsed_s": elapsed,
                    "acceptance": fallback_acceptance,
                    "rejected_acceptance": final_acceptance,
                    "fallback_reason": "original AI/hunyuan human mesh failed final acceptance",
                    "audit_trail": audit,
                }
            audit.append({
                "stage": "volumetric_historical_fallback_failed",
                "error": historical_fallback.get("error"),
            })

        _record_pipeline_dispatch(
            run_id, prompt, started_at_iso,
            status="blocked",
            verdict=f"final acceptance rejected: {'; '.join(map(str, failures[:3]))}",
            files_touched=[str(front_ref), str(mesh_path), str(final_delivery_mesh)],
            metadata={
                "run_id": run_id,
                "kind": kind,
                "multi_view": multi_view,
                "elapsed_s": elapsed,
                "final_mesh": str(final_delivery_mesh),
                "acceptance_ok": False,
                "engineer_grade": final_acceptance.get("engineer_grade"),
                "acceptance_failures": failures,
            },
        )
        return {
            "ok": False,
            "schema": "aurora.pipeline.v1",
            "error": "final acceptance rejected: " + "; ".join(map(str, failures[:3])),
            "run_id": run_id,
            "prompt": prompt,
            "kind": kind,
            "multi_view": multi_view,
            "motion_prompt": motion_prompt,
            "rigged_mesh": rigged_mesh,
            "front_reference": str(front_ref),
            "raw_mesh": str(mesh_path),
            "rescued_mesh": rescue["final_mesh"],
            "final_mesh": str(final_delivery_mesh),
            "initial_score": rescue["initial_score"],
            "final_score": rescue["final_score"],
            "score_delta": rescue["score_delta"],
            "elapsed_s": elapsed,
            "acceptance": final_acceptance,
            "historical_fallback": historical_fallback,
            "audit_trail": audit,
        }

    # TEXTURE HAUTE DEFINITION DEPUIS LA REFERENCE (texture_reference_hd) : la vue de face est projetee sur la
    # couleur de base en boucle fermee, et le resultat n'est adopte que si le juge de fidelite monte sans qu'aucune
    # vue ne baisse (06/12/2026, personnage du banc : structure 0,636 -> 0,648). AURORA_TEXTURE_HD=0 pour debrayer.
    if (os.environ.get("AURORA_TEXTURE_HD", "1") == "1" and front_ref.is_file()
            and str(final_delivery_mesh).lower().endswith(".glb") and Path(str(final_delivery_mesh)).is_file()):
        try:
            import texture_reference_hd as _thd
            print("PROGRESS:texture:haute_definition - projection de la reference, juge avant/apres", flush=True)
            _thd_sortie = Path(str(final_delivery_mesh)).with_name(Path(str(final_delivery_mesh)).stem + "_texture_hd.glb")
            # Super-résolution SeedVR2 de la référence : DÉSACTIVÉE par défaut (AURORA_TEXTURE_SR=1 pour l'essayer).
            # Banc multivue du 06/12/2026 (scripts/evaluation/banc_super_resolution_vues.py, personnage du banc,
            # chaque vue jugée contre son image d'origine) : agrandie partout, la face monte (0,628 -> 0,633) mais le
            # profil 90 s'effondre (0,178 -> 0,087, ΔE +0,74) et l'accord global baisse (0,251 -> 0,229) ; face seule
            # agrandie, accord global 0,251 -> 0,253 mais le profil 270 recule au-delà du bruit (-0,0017). Le juge à
            # une vue de l'étape ne voyait que la face : il adoptait un gain payé ailleurs.
            _thd_sr, _thd_sr_info = None, {"ok": False, "motif": "AURORA_TEXTURE_SR=0"}
            if os.environ.get("AURORA_TEXTURE_SR", "0") == "1":
                import super_resolution_vues as _srv
                _thd_sr_info = _srv.agrandir(front_ref, front_ref.with_name(front_ref.stem + "_seedvr2.png"))
                print("PROGRESS:texture:super_resolution - %s" % _thd_sr_info.get("motif"), flush=True)
                if _thd_sr_info.get("ok"):
                    _thd_sr = _thd_sr_info["sortie"]
            _thd_r = _thd.affiner_meilleur(final_delivery_mesh, front_ref, _thd_sortie, super_resolue=_thd_sr)
            audit.append({"stage": "texture_haute_definition", "ok": True, "adopte": _thd_r.get("adopte"),
                          "source": _thd_r.get("source"), "accords": _thd_r.get("accords"),
                          "super_resolution": {k: _thd_sr_info.get(k) for k in ("ok", "motif", "s", "taille")},
                          "motif": _thd_r.get("motif"),
                          "accord_avant": (_thd_r.get("controle") or {}).get("accord_avant"),
                          "tours": (_thd_r.get("controle") or {}).get("tours")})
            if _thd_r.get("adopte"):
                final_delivery_mesh = _thd_r["glb"]
            print("PROGRESS:texture:haute_definition - %s" % ("adoptee" if _thd_r.get("adopte") else
                                                            "refusee par le juge, texture d'origine conservee"),
                  flush=True)
        except Exception as _thd_exc:  # noqa: BLE001 - l'etape est rapportee ; la livraison garde l'original
            audit.append({"stage": "texture_haute_definition", "ok": False, "error": repr(_thd_exc)})

    # LIVRAISON ORGANISEE. Sans elle, tout finissait melange dans models/
    # (GLB + photos + prompt en double) et references/ ne contenait que des
    # vues abandonnees. Chaque chose a UN dossier lisible; versions couleurs
    # ET geometrie pure pour le modele et le mouvement; intermediaires dans
    # travail/. AURORA_ORGANISER=0 pour debrayer.
    livraison = {}
    if os.environ.get("AURORA_ORGANISER", "1") == "1":
        # One protected geometric repair before judging. The gate must not
        # repeat the same expensive Blender pass on residual boundaries.
        _geometry_repair_attempted = False
        try:
            from perfection_gate import audit_trous as _audit_trous, reparer_trous_sans_perte as _safe_repair
            _before_geometry = _audit_trous(str(final_delivery_mesh))
            _bords = int(_before_geometry.get("bords_ouverts", 0) or 0)
            if _bords > 200 and not (_keep_native or _texture_du_service):
                print("PROGRESS:geometrie:rebouchage - %d aretes de bord detectees"
                      % _bords, flush=True)
                _geometry_repair_attempted = True
                _repair = _safe_repair(str(final_delivery_mesh), _before_geometry)
                audit.append({"stage": "reparation_geometrique", **_repair,
                              "bords_ouverts_avant": _bords,
                              "bords_ouverts_apres": (_repair.get("after") or {}).get("bords_ouverts")})
                if not _repair.get("original_preserved", True):
                    return {"ok": False, "error": "Geometric repair restoration failed; original backup retained",
                            "audit_trail": audit, "backup": _repair.get("retained_backup")}
                print("PROGRESS:geometrie:rebouchage - %s"
                      % ("termine" if _repair.get("ok") else "refuse, original conserve"), flush=True)
            else:
                audit.append({"stage": "reparation_geometrique", "ok": True,
                              "bords_ouverts_avant": _bords,
                              "note": "original conserve" if (_keep_native or _texture_du_service) else "maillage deja ferme, aucune reparation"})
        except Exception as _rge:
            audit.append({"stage": "reparation_geometrique", "ok": False,
                          "error": repr(_rge)})

        try:
            # PORTE DE PERFECTION (doctrine 25/07: « c'est a mon IA de dire
            # s'il est parfait ou non sinon il refait »). Le pipeline repare
            # (trous, orientation espace-brut, gouttieres) puis JUGE contre la
            # reference. parfait=false => LIVRAISON REFUSEE: on ne livre
            # jamais un fichier trompeur.
            try:
                from perfection_gate import porte as _porte, porte_structure as _porte_struct
                _ref_juge = str(front_ref) if front_ref.is_file() else None
                # Only judge the selected deliverable, never a failed intermediate export.
                _cand_final = final_delivery_mesh
                # LE MATTE SEUL NE VOIT JAMAIS LES COULEURS. _cand_final est
                # sans texture (silhouette/forme uniquement) — le VRAI livrable
                # texture (final_delivery_mesh, celui qui devient
                # modele_couleurs.glb) n'etait jamais regarde par le juge: une
                # projection de couleur ratee (mesure: face tachee/noire)
                # passait tout droit jusqu'a l'utilisateur. On le juge aussi,
                # seulement s'il differe du matte deja prevu.
                _cand_tex = (final_delivery_mesh if final_delivery_mesh
                             and Path(str(final_delivery_mesh)).is_file()
                             and Path(str(final_delivery_mesh)) != Path(str(_cand_final or ""))
                             else None)
                for _cible in (_cand_final, _cand_tex, rigged_mesh):
                    if not (_cible and Path(str(_cible)).is_file()):
                        continue
                    # le fichier ANIME (rigged_mesh) est juge a une pose
                    # arbitraire du mouvement (aucune frame fixee au rendu de
                    # controle) — le comparer a une photo immobile refusait a
                    # tort CHAQUE generation animee (verifie: score 25 identique
                    # sur 2 tirages TRELLIS independants -> bug de methode, pas
                    # de hasard de tirage). Le personnage est deja valide par
                    # le fichier statique juge juste avant; seule la coherence
                    # structurelle (rig qui fusionne/eparpille la geometrie)
                    # reste a verifier ici.
                    if _cible == rigged_mesh:
                        _v = _porte_struct(str(_cible))
                    else:
                        _pg_ctx = prompt
                        if _semantique_photo_0:
                            _pg_desc = str(_semantique_photo_0.get("sujet_desc_en") or "").strip()
                            _pg_attrs = ", ".join(str(x).strip() for x in (_semantique_photo_0.get("attributs_verrouilles_en") or []) if str(x).strip())
                            _pg_extra = " — ".join(x for x in (_pg_desc, _pg_attrs) if x)
                            if _pg_extra:
                                _pg_ctx = f"{prompt} (isolated foreground subject only, background removed: {_pg_extra})"
                        _v = _porte(str(_cible), _ref_juge, contexte=_pg_ctx,
                                    repair_geometry=not (_geometry_repair_attempted or _keep_native or _texture_du_service),
                                    preserve_native=bool(_keep_native or _texture_du_service))
                    audit.append({"stage": "perfection_gate",
                                  "fichier": Path(str(_cible)).name, **_v})
                    print("PROGRESS:perfection:%s — avis visuel %s, %s"
                          % (Path(str(_cible)).name, _v.get("score"),
                             ("aucun défaut signalé par le juge visuel" if _v.get("parfait")
                              else "defauts: " + "; ".join(_v.get("defauts") or [])[:160]),
                             ), flush=True)
                    # JUGE MESURÉ (21/11/2026). La porte de vision répare et donne son AVIS ; la décision
                    # appartient aux mesures de `juge_livraison`, prises sur les fichiers livrés. Mesuré sur le
                    # banc : cette porte donnait la même note à une coque et à un volume, et laissait passer
                    # des rigs qui étirent le maillage vingt fois plus que le pire rig professionnel.
                    # AURORA_JUGE_MESURE=avis ou 0 lui rend la décision.
                    if (not _v.get("parfait") and os.environ.get("AURORA_PERFECTION_STRICTE", "1") == "1"
                            and os.environ.get("AURORA_JUGE_MESURE", "decide") in ("0", "avis")):
                        return {
                            "ok": False,
                            "error": "perfection_gate: %s refuse (%s)"
                                     % (Path(str(_cible)).name,
                                        "; ".join(_v.get("defauts") or [])[:300]),
                            # L'IDENTIFIANT DE TACHE SURVIT AU REFUS. Il ne
                            # decrit pas la qualite du rendu: c'est la poignee
                            # qui permet de rigger et d'ANIMER le maillage sans
                            # le re-televerser. En le laissant tomber ici, un
                            # personnage refuse arrivait chez l'orchestrateur
                            # avec tache=None -> "aucune tache de service, le
                            # personnage reste fige": ni squelette, ni marche,
                            # ni passage debout->assis (mesure: studio VIZION,
                            # aucun dossier mouvement/ produit).
                            "tache_service": _tache_service,
                            "final_mesh": str(final_mesh_path),
                            # un maillage refusé reste animable quand l'animation est activée :
                            # chaque personnage placé est livré pour l'animer seul (15/11/2026)
                            "personnages": _livrer_personnages(
                                output_dir.parent if output_dir.name in {"models", "work"} and output_dir.parent.name == run_id else output_dir,
                                _PERSONNAGES_PLACES.get(run_id) or [], audit) or None,
                            "audit_trail": audit,
                        }
            except Exception as _pge:  # noqa: BLE001
                audit.append({"stage": "perfection_gate", "ok": False,
                              "error": repr(_pge)})
                return {"ok": False, "error": f"quality validation unavailable: {_pge}",
                        "final_mesh": str(final_delivery_mesh), "audit_trail": audit}

            # DILATATION D'ATLAS avant rangement: les gouttieres sombres entre
            # ilots UV mouchetaient tout le modele aux coutures (verifie
            # Pikachu 25/07: peau poivree -> propre apres remplissage par le
            # texel valide le plus proche).
            try:
                from atlas_dilate import dilater as _dilater
                for _g in (final_mesh_path, rigged_mesh):
                    if _g and Path(str(_g)).is_file() and not (_keep_native or _texture_du_service):
                        _dr = _dilater(str(_g))
                        audit.append({"stage": "atlas_dilate",
                                      "fichier": Path(str(_g)).name,
                                      "ok": bool(_dr.get("ok"))})
            except Exception as _de:  # noqa: BLE001
                audit.append({"stage": "atlas_dilate", "ok": False,
                              "error": repr(_de)})
            from livraison_organisee import organiser as _organiser
            _run_root = output_dir.parent if output_dir.name in {"models", "work"} and output_dir.parent.name == run_id else output_dir
            if _architecture:
                _controle_archi = _verifier_architecture(Path(final_delivery_mesh or final_mesh_path), _run_root,
                                                         _contrat, _dossier_identite)
                audit.append({"stage": "architecture_f3d", **_controle_archi})
                if not _controle_archi["ok"]:
                    return {"ok": False, "error": _controle_archi["error"], "audit_trail": audit}
            # AVANT le rangement : il déplace work/ dans travail/ puis le supprime (15/11/2026, premier
            # essai réel : modele/personnages/ restait vide). Le rangement ne touche jamais modele/.
            _personnages_livres = _livrer_personnages(_run_root, _PERSONNAGES_PLACES.get(run_id) or [], audit)
            livraison = _organiser(
                _run_root, run_id,
                # 30/07 (audit): on emballait final_mesh_path, FIGE avant la
                # chaine qualite — la livraison n'etait PAS le fichier juge
                # (sans visage reprojete, sans rugosite, sans matieres). Le
                # GLB livre est desormais exactement celui que la porte a vu.
                final_mesh=str(final_delivery_mesh or final_mesh_path) if (final_delivery_mesh or final_mesh_path) else None,
                rigged_mesh=str(rigged_mesh) if rigged_mesh else None,
                front_reference=str(front_ref) if front_ref.is_file() else None)
            audit.append({"stage": "livraison", **{k: v for k, v in livraison.items()
                                                   if k != "deplaces"}})
            if not livraison.get("ok"):
                return {"ok": False, "error": "delivery validation failed: " + str(livraison.get("error")),
                        "audit_trail": audit}
            if livraison.get("ok"):
                _liv = livraison.get("livraison") or {}
                if _liv.get("modele_couleurs"):
                    final_mesh_path = _liv["modele_couleurs"]
                if _liv.get("mouvement_couleurs"):
                    rigged_mesh = _liv["mouvement_couleurs"]
                _arbo_txt = ", ".join(livraison.get("arborescence") or ["modele/", "apercus/", "reference/", "prompt/", "journal/"])
                print(f"PROGRESS:livraison:arborescence rangee — {_arbo_txt}", flush=True)
                try:
                    from hygiene_disque import nettoyer_temporaires_run as _nettoyer_tmp
                    _hyg = _nettoyer_tmp(run_id=run_id, max_age_minutes=30, dry_run=False)
                    audit.append({
                        "stage": "hygiene_disque",
                        "ok": True,
                        "freed_mb": _hyg.get("freed_mb", 0.0),
                        "removed_count": _hyg.get("removed_count", 0),
                    })
                except Exception as _hyg_exc:  # noqa: BLE001
                    audit.append({"stage": "hygiene_disque", "ok": False, "error": repr(_hyg_exc)})
                # Dossier representatif optionnel (desactive par defaut pour eviter les doublons pbr_*_pack)
                if os.environ.get("AURORA_PBR_PACK_SYMLINK", "0") == "1":
                    try:
                        _raw_name = (prompt or (kind or "subject")).strip()
                        _clean_slug = re.sub(r'[^a-zA-Z0-9]+', '_', _raw_name.lower()).strip('_')[:40]
                        if _clean_slug:
                            _pack_dir = _run_root.parent / f"pbr_{_clean_slug}_pack"
                            if _pack_dir.resolve() != _run_root.resolve():
                                if os.path.islink(_pack_dir) or _pack_dir.exists():
                                    try:
                                        _pack_dir.unlink(missing_ok=True)
                                    except Exception:
                                        pass
                                _pack_dir.symlink_to(_run_root.name, target_is_directory=True)
                                print(f"PROGRESS:livraison:dossier representatif disponible -> {_pack_dir.name}", flush=True)
                    except Exception as _se:  # noqa: BLE001
                        pass
        except Exception as _oe:  # noqa: BLE001
            audit.append({"stage": "livraison", "ok": False, "error": repr(_oe)})
            return {"ok": False, "error": f"delivery failed: {_oe}", "audit_trail": audit}

    _record_pipeline_dispatch(
        run_id, prompt, started_at_iso,
        status="done",
        verdict=(f"kind={kind}, score {rescue['initial_score']}->{rescue['final_score']} "
                 f"(delta {rescue['score_delta']:+}), elapsed {elapsed}s"
                 + (f", rigged={Path(rigged_mesh).name}" if rigged_mesh else "")),
        files_touched=[str(front_ref), str(mesh_path), final_mesh_path]
                      + ([rigged_mesh] if rigged_mesh else []),
        metadata={
            "run_id": run_id,
            "kind": kind,
            "multi_view": multi_view,
            "initial_score": rescue["initial_score"],
            "final_score": rescue["final_score"],
            "score_delta": rescue["score_delta"],
            "elapsed_s": elapsed,
            "has_motion": bool(rigged_mesh),
            "final_mesh": str(final_delivery_mesh),
            "acceptance_ok": True,
            "engineer_grade": final_acceptance.get("engineer_grade"),
        },
    )
    # 30/07 (audit): l'audit_trail ne vivait que dans le JSON stdout — sur un
    # run UI il n'atterrissait jamais dans le dossier visible par
    # l'utilisateur. Regle « tout teste doit etre emis sur conversation »:
    # le journal complet est ecrit dans journal/audit.json a CHAQUE fin de run.
    _dcc_traceability: dict | None = None
    _planche_identite_out: str | None = None
    try:
        from dcc_bridge_manager import DCCBridgeManager as _DCCMgr
        _dcc_traceability = _DCCMgr(workspace=REPO_ROOT).format_user_traceability_summary(mission_id=run_id)
    except Exception:  # noqa: BLE001
        _dcc_traceability = None
    try:
        _jdir2 = (output_dir.parent if output_dir.name in {"models", "work"} and output_dir.parent.name == run_id else output_dir) / "journal"
        _jdir2.mkdir(parents=True, exist_ok=True)
        if (_jdir2 / "planche_identite.png").is_file():
            _planche_identite_out = str(_jdir2 / "planche_identite.png")
        (_jdir2 / "audit.json").write_text(
            json.dumps(audit, ensure_ascii=False, indent=1, default=str),
            encoding="utf-8")
        if _dcc_traceability is not None:
            (_jdir2 / "apps_utilisees.json").write_text(
                json.dumps(_dcc_traceability, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
    except Exception:  # noqa: BLE001
        pass
    _liv_dict = (livraison.get("livraison") if isinstance(livraison, dict) else None)
    if isinstance(_liv_dict, dict) and _liv_dict.get("planche_identite"):
        _planche_identite_out = _liv_dict["planche_identite"]
    # ÉCHELLE RÉELLE PUIS POSE AU SOL (21/11/2026) : cote de la demande, sinon taille usuelle estimée ; puis point le
    # plus bas à y = 0, emprise centrée. Chaque cas où l'une ou l'autre ne s'applique pas est DIT dans l'audit.
    _lecture_fin = locals().get("_lecture") if isinstance(locals().get("_lecture"), dict) else {}
    # Une pièce de scène est laissée à l'orchestrateur (ni cote ni sol) : le juge ne lui demande donc ni la cote
    # ni les exigences de l'usage, qui portent sur l'ensemble composé (contre-preuve D7).
    # Plusieurs exemplaires : la cote est celle d'UN exemplaire, mise et vérifiée exemplaire par exemplaire par
    # l'échelle (`echelle_reelle.ensembles`) ; le contrôle du juge mesure le fichier entier, il recevrait le groupe.
    _cote_m = None if _piece_de_scene or _exemplaires_lus(_lecture_fin) > 1 else _lecture_fin.get("cote_m")
    _usages_juge = None if _piece_de_scene else _lecture_fin.get("usages")
    _echelle_et_sol(_liv_dict, final_mesh_path, rigged_mesh, _lecture_fin, audit,
                    photo_utilisateur=bool(locals().get("_photos_utilisateur")),
                    piece_de_scene=_piece_de_scene,
                    personnages=locals().get("_personnages_livres") or None)
    # BUDGET DES USAGES PUIS PIÈCES RATTACHÉES (28/11/2026) : sur chaque fichier livré, avant le juge — le fichier
    # tient le budget de triangles des usages servis, puis une pièce du sujet détachée de peu rejoint le corps. Le
    # rattachement vient APRÈS la réduction : il porte sur la géométrie que le juge mesurera (mesuré sur la
    # lanterne : la réduction écartait le verre de sa monture de 0,46 % à 0,63 % de la diagonale).
    _sujet_unique = not (_PERSONNAGES_PLACES.get(run_id) or (locals().get("_exemplaires_attendus") or 1) > 1)
    _tenir_les_usages(_liv_dict, final_mesh_path, rigged_mesh, _lecture_fin, audit, piece_de_scene=_piece_de_scene,
                      personnages=locals().get("_personnages_livres") or None)
    _rattacher_les_pieces(_liv_dict, final_mesh_path, rigged_mesh, audit, sujet_unique=_sujet_unique,
                          piece_de_scene=_piece_de_scene)
    if rigged_mesh:
        # FIDÉLITÉ DU TRANSFERT (21/11/2026, `transfert_mouvement`) : mesurée sur le fichier animé LIVRÉ, après
        # l'échelle et la pose au sol, et rangée dans l'audit. Aucun seuil : il ne se pose qu'après étalonnage
        # sur des livraisons acceptées (cliquet juge_3d).
        _mesurer_transfert_mouvement(locals().get("_bvh_source_mouvement"),
                                     (_liv_dict or {}).get("mouvement_couleurs") or rigged_mesh,
                                     _racine_du_run(output_dir, run_id), audit)
    _juge = _juger_la_livraison_mesuree(
        _liv_dict, final_mesh_path, rigged_mesh, front_ref, run_id=run_id, output_dir=output_dir, audit=audit,
        cote_m=_cote_m, usages=_usages_juge,
        etre_vivant=bool(locals().get("_is_real_human") or locals().get("_corps_articule")),
        sujet_unique=_sujet_unique,
        mouvement_demande=bool(motion_prompt or locals().get("_mouvement_reference")), kind=kind)
    # journal/audit.json était écrit AVANT l'échelle, la pose au sol et le juge : ces étapes manquaient au journal
    # du run (banc du 21/11/2026). Il est réécrit ici, complet.
    try:
        (_racine_du_run(output_dir, run_id) / "journal" / "audit.json").write_text(
            json.dumps(audit, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    except Exception as _exc_aj:  # noqa: BLE001
        audit.append({"stage": "journal_audit", "ok": False, "error": repr(_exc_aj)})
    _mouvement_refuse = None
    if _juge and _juge.get("decide") and _juge["verdict"] == "refuse":
        _fichiers_refuses = {m.get("fichier") for m in _juge["manques"]}
        if rigged_mesh and _fichiers_refuses == {"anime"}:
            # Le modèle tient toutes ses exigences, le fichier animé non : le modèle est livré, le mouvement
            # est retiré de la livraison et la raison est dite. Rien de trompeur n'est présenté comme réussi.
            _mouvement_refuse = {"fichier": str(rigged_mesh), "resume": _juge["resume"], "manques": _juge["manques"]}
            print("PROGRESS:juge:mouvement REFUSÉ, modèle statique livré — %s" % _juge["resume"][:300], flush=True)
            rigged_mesh = None
        else:
            print("PROGRESS:juge:livraison REFUSÉE — %s" % _juge["resume"][:300], flush=True)
            return {
                "ok": False, "schema": "aurora.pipeline.v1", "run_id": run_id, "prompt": prompt, "kind": kind,
                "error": "juge_mesure: %s" % _juge["resume"][:400],
                "juge": _juge, "regenerable": bool(_juge.get("regenerable")),
                "controles_manques": _juge.get("controles_manques"),
                "tache_service": _tache_service, "front_reference": str(front_ref),
                "final_mesh": str(final_mesh_path if not rigged_mesh else rigged_mesh),
                "livraison": _liv_dict, "elapsed_s": elapsed, "audit_trail": audit,
            }
    return {
        "ok": True,
        "schema": "aurora.pipeline.v1",
        "run_id": run_id,
        "prompt": prompt,
        "kind": kind,
        "juge": _juge,
        "mouvement_refuse": _mouvement_refuse,
        "multi_view": multi_view,
        "motion_prompt": motion_prompt,
        "rigged_mesh": rigged_mesh,
        "rig_only": _rig_only_applied,
        "rig_report": _rig_only_report,
        "rigging_message": ("Mouvement refusé par le juge mesuré, modèle statique livré : " + _mouvement_refuse["resume"][:400]
                            if _mouvement_refuse else (_rig_only_report or {}).get("user_message_fr")),
        "planche_identite": _planche_identite_out,
        "dcc_traceability": _dcc_traceability,
        "front_reference": str(front_ref),
        "raw_mesh": str(mesh_path),
        "tache_service": _tache_service,
        "rescued_mesh": rescue["final_mesh"],
        "final_mesh": str(final_mesh_path if not rigged_mesh else rigged_mesh),
        "livraison": _liv_dict,
        # plusieurs personnages reconstruits séparément : chacun livré à sa place (modele/personnages/)
        "personnages": locals().get("_personnages_livres") or None,
        "textured": _a_de_la_couleur(str(final_mesh_path if not rigged_mesh else rigged_mesh)),
        "initial_score": rescue["initial_score"],
        "final_score": rescue["final_score"],
        "score_delta": rescue["score_delta"],
        "elapsed_s": elapsed,
        "acceptance": final_acceptance,
        "audit_trail": audit,
    }


# Fichiers livrés que l'échelle et la pose au sol traitent, dans l'ordre de la livraison (`pipeline_delivery`).
FICHIERS_LIVRES_A_POSER = ("modele_couleurs", "modele_geometrie", "mouvement_couleurs", "mouvement_geometrie")


def _fichiers_livres(livraison: dict | None, statique, anime) -> dict:
    """Les fichiers livrés (clé de livraison → chemin), le statique et l'animé servant quand la livraison les tait."""
    livraison = livraison if isinstance(livraison, dict) else {}
    fichiers = {cle: livraison.get(cle) for cle in FICHIERS_LIVRES_A_POSER}
    if not fichiers["modele_couleurs"] and statique:
        fichiers["modele_couleurs"] = str(statique)
    if not fichiers["mouvement_couleurs"] and anime:
        fichiers["mouvement_couleurs"] = str(anime)
    return fichiers


def _exemplaires_lus(lecture: dict | None) -> int:
    """Nombre d'exemplaires du sujet que la lecture de la demande dit (1 quand elle ne dit rien de lisible)."""
    n = (lecture or {}).get("exemplaires") if isinstance(lecture, dict) else None
    return n if isinstance(n, int) and not isinstance(n, bool) and n > 1 else 1


def _echelle_et_sol(livraison: dict | None, statique, anime, lecture: dict | None, audit: list, *,
                    photo_utilisateur: bool = False, scene: bool = False, piece_de_scene: bool = False,
                    assemblage: bool = False, personnages=None) -> None:
    """Met chaque fichier livré à l'échelle réelle, puis le pose au sol. Une seule loi pour toutes les voies.

    Échelle (`echelle_reelle.appliquer`) : la cote de la demande (`lecture.cote_m`) ; sinon la taille usuelle
    ESTIMÉE par la lecture (`taille_usuelle_m`, moyenne géométrique de la fourchette), pour une demande en texte
    seulement (une photo peut ne montrer qu'un buste, que la lecture ne voit pas). Mesuré le 21/11/2026 : « un verre
    a pied rempli de limonade » et « une escrimeuse … » sont arrivés au juge sans étape `echelle_reelle` ni trace du
    pourquoi. Chaque cas où l'échelle ne s'applique pas est maintenant écrit (`skipped`, `motif`).
    Sol (`echelle_reelle.poser_au_sol`), APRÈS l'échelle (l'échelle déplace le point bas) : le fichier ENTIER, jamais
    pièce par pièce — une scène composée se pose d'un bloc, une pièce de scène est laissée à l'orchestrateur qui la
    place, et des personnages livrés à part (pièces de la composition) ne sont pas reposés un par un.
    """
    lecture = lecture if isinstance(lecture, dict) else {}
    cote_m = lecture.get("cote_m")
    exemplaires = _exemplaires_lus(lecture)
    motif = None
    if piece_de_scene:
        motif = "pièce d'une scène composée : l'orchestrateur de scène la met à l'échelle et la place dans l'ensemble"
    elif assemblage:
        motif = "assemblage d'ingénierie : conçu à ses cotes réelles (mm → m) par le moteur d'assemblage"
    elif scene:
        # La lecture définit la cote comme la dimension donnée POUR LE SUJET, et la taille usuelle comme celle d'un
        # sujet : ni l'une ni l'autre n'est celle de l'ensemble (un homme de 1,80 m assis sur une chaise : la scène
        # est plus basse que lui debout ; la mettre à 1,80 m l'agrandirait, contre-preuve D8).
        motif = (("scène composée : la cote de la demande (%s) est celle du sujet, pas de l'ensemble" % (cote_m,))
                 if cote_m else
                 "scène composée sans cote dans la demande : la taille usuelle estimée est celle d'un sujet, pas de "
                 "l'ensemble")
    elif cote_m:
        _mettre_a_la_cote(livraison, statique, anime, cote_m, audit, exemplaires=exemplaires)
    elif photo_utilisateur:
        motif = ("photo de l'utilisateur sans cote dans la demande : la photo peut ne montrer qu'une partie du sujet, "
                 "la taille usuelle estimée n'est pas appliquée")
    elif lecture.get("source") != "llm":
        motif = ("aucune lecture valide de la demande (source : %s) : ni cote ni taille usuelle connue"
                 % (lecture.get("source") or "absente"))
    elif not isinstance(lecture.get("taille_usuelle_m"), dict):
        motif = "la demande ne donne pas de cote et la lecture n'estime aucune taille usuelle"
    else:
        usuelle = lecture["taille_usuelle_m"]
        try:
            estimee = {usuelle["axe"]: round(float(usuelle["min"] * usuelle["max"]) ** 0.5, 6)}
        except Exception as exc:  # noqa: BLE001 — une estimation illisible est dite, pas devinée
            motif = "taille usuelle illisible (%r) : échelle non appliquée" % (exc,)
        else:
            _mettre_a_la_cote(livraison, statique, anime, estimee, audit, estimee=usuelle, exemplaires=exemplaires)
    if motif:
        audit.append({"stage": "echelle_reelle", "ok": False, "skipped": True, "applique": False, "motif": motif,
                      "cote_m": cote_m or None})
        print("PROGRESS:livraison:échelle réelle non appliquée — %s" % motif, flush=True)
    if piece_de_scene:
        audit.append({"stage": "pose_au_sol", "ok": False, "skipped": True, "applique": False,
                      "motif": "pièce d'une scène composée : posée par l'orchestrateur dans l'ensemble, pas seule"})
        return
    _poser_au_sol(livraison, statique, anime, audit, scene=scene, personnages=personnages)


def _poser_au_sol(livraison: dict | None, statique, anime, audit: list, *, scene: bool = False,
                  personnages=None) -> None:
    """`echelle_reelle.poser_au_sol` sur chaque fichier livré (modèle et mouvement, couleurs et géométrie)."""
    rapports: dict = {}
    try:
        import echelle_reelle
        for cle, chemin in _fichiers_livres(livraison, statique, anime).items():
            if chemin and Path(str(chemin)).is_file():
                r = echelle_reelle.poser_au_sol(str(chemin))
                rapports[cle] = {k: r.get(k) for k in ("modifie", "plus_bas_avant", "plus_bas_apres", "centre_avant",
                                                       "deplacement_m", "motif") if k in r}
    except Exception as exc:  # noqa: BLE001 — une pose en panne est dite ; le juge mesurera l'écart au sol
        rapports["panne"] = repr(exc)
    entree = {"stage": "pose_au_sol",
              "ok": bool(rapports) and "panne" not in rapports and all(
                  r.get("modifie") or "déjà" in str(r.get("motif")) for r in rapports.values() if isinstance(r, dict)),
              "portee": "scène entière, d'un bloc" if scene else "fichier entier", "fichiers": rapports}
    if not rapports:
        entree["motif"] = "aucun fichier livré à poser"
    if personnages:
        entree["personnages"] = ("livrés à part, pièces de la composition : non reposés un par un "
                                 "(le fichier composé l'est)")
    audit.append(entree)
    print("PROGRESS:livraison:pose au sol — %s" % ", ".join(
        "%s %s" % (cle, "posé" if r.get("modifie") else r.get("motif")) for cle, r in rapports.items()
        if isinstance(r, dict)) or entree.get("motif") or rapports.get("panne"), flush=True)


def _mesurer_transfert_mouvement(bvh, glb, racine: Path, audit: list) -> dict:
    """`transfert_mouvement.mesurer_fidelite(bvh, glb)` dans l'audit (étape `transfert_mouvement`), rapport entier
    au journal (`journal/transfert_mouvement.json`). Sans BVH source connu, l'étape dit pourquoi elle ne mesure pas.
    Rend l'entrée d'audit."""
    entree: dict = {"stage": "transfert_mouvement", "bvh": str(bvh) if bvh else None,
                    "glb": str(glb) if glb else None, "mesurable": False}
    if not bvh or not Path(str(bvh)).is_file():
        entree.update({"ok": False, "motif": (
            "Le rig n'a confirmé aucun BVH source lisible pour l'animation exportée ; "
            "fidélité du transfert non mesurée")})
    elif not glb or not Path(str(glb)).is_file():
        entree.update({"ok": False, "motif": "fichier animé livré introuvable : fidélité du transfert non mesurée"})
    else:
        try:
            import transfert_mouvement
            rapport = transfert_mouvement.mesurer_fidelite(str(bvh), str(glb))
        except Exception as exc:  # noqa: BLE001 — une mesure en panne est dite, elle ne passe pas pour un accord
            entree.update({"ok": False, "motif": "panne de l'instrument de fidélité : %r" % (exc,)})
        else:
            chemin = None
            try:
                chemin = Path(racine) / "journal" / "transfert_mouvement.json"
                chemin.parent.mkdir(parents=True, exist_ok=True)
                chemin.write_text(json.dumps(rapport, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
            except Exception as exc:  # noqa: BLE001
                entree["journal_motif"] = "rapport non écrit : %r" % (exc,)
                chemin = None
            entree.update({
                "ok": bool(rapport.get("mesurable")), "mesurable": bool(rapport.get("mesurable")),
                "motif": rapport.get("motif"), "conclusion": rapport.get("conclusion"),
                "temps": rapport.get("temps"),
                "global": (rapport.get("par_le_temps") or {}).get("global"),
                "racine": {k: v for k, v in ((rapport.get("par_le_temps") or {}).get("racine") or {}).items()},
                "limites": list(rapport.get("limites") or [])[:12],
                "journal": str(chemin) if chemin else None})
    audit.append(entree)
    print("PROGRESS:animation:fidélité du transfert — %s" % (
        entree.get("conclusion") or entree.get("motif") or "mesurée")[:240], flush=True)
    return entree


def _mettre_a_la_cote(livraison: dict | None, statique, anime, cote_m: dict, audit: list,
                      estimee: dict | None = None, exemplaires: int = 1) -> None:
    """Applique la cote à chaque fichier livré (couleurs et géométrie, modèle et mouvement). `estimee` : la
    fourchette dont la cote est tirée quand elle n'est pas donnée par la demande ; l'audit le dit. `exemplaires` :
    la cote vaut pour UN exemplaire, mesuré dans le fichier (`echelle_reelle.appliquer`, contre-épreuve C1)."""
    fichiers = _fichiers_livres(livraison, statique, anime)
    rapports = {}
    try:
        import echelle_reelle
        for cle, chemin in fichiers.items():
            if chemin and Path(str(chemin)).is_file():
                r = (echelle_reelle.appliquer(str(chemin), cote_m, exemplaires=exemplaires) if exemplaires > 1
                     else echelle_reelle.appliquer(str(chemin), cote_m))
                rapports[cle] = {**{k: r.get(k) for k in ("modifie", "avant_m", "apres_m", "facteur", "motif")},
                                 **{k: r[k] for k in ("exemplaires", "portee") if k in r}}
    except Exception as _exc_cote:  # noqa: BLE001 - une mise à l'échelle en panne est dite ; le juge mesurera l'écart
        rapports["panne"] = repr(_exc_cote)
    entree = {"stage": "echelle_reelle", "ok": bool(rapports) and "panne" not in rapports and all(
        r.get("modifie") or "déjà" in str(r.get("motif")) for r in rapports.values()), "cote_m": cote_m,
        "estimee": estimee, "fichiers": rapports, **({"exemplaires": exemplaires} if exemplaires > 1 else {})}
    if not rapports:
        # un instrument qui n'a rien trouvé à mesurer ne conclut pas (contre-preuve D2 : all([]) passait pour un succès)
        entree["motif"] = "aucun fichier livré trouvé à mettre à la cote (%s)" % (
            ", ".join(str(c) for c in fichiers.values() if c) or "aucun chemin")
    audit.append(entree)
    print("PROGRESS:livraison:échelle réelle %s%s — %s" % (cote_m, " (estimée)" if estimee else "", ", ".join(
        "%s %s m" % (cle, r.get("apres_m")) for cle, r in rapports.items() if isinstance(r, dict))), flush=True)


# Ce que l'audit garde d'un recalcul des poids de peau (28/11/2026) : le bilan chiffré, la loi retenue et l'essai
# de la bande harmonique. Sans ces deux dernières, deux livraisons au même bilan ne disaient pas par quelle loi elles
# l'avaient obtenu, et l'emploi de la bande restait invisible dans journal/audit.json.
_CLES_D_AUDIT_DES_POIDS_DE_PEAU = ("modifie", "motif", "avant", "apres", "duree_s", "memoire_max_mo",
                                   "loi_retenue", "bande_harmonique")


def _audit_des_poids_de_peau(fichier, rapport: dict) -> dict:
    """Entrée d'audit d'un recalcul réussi des poids de peau, sans les tableaux de calcul du rapport."""
    return {"stage": "poids_de_peau", "ok": True, "fichier": Path(str(fichier)).name,
            **{_k: rapport.get(_k) for _k in _CLES_D_AUDIT_DES_POIDS_DE_PEAU}}


def _raffiner_la_forme(maillage, reference, *, run_id: str, output_dir: Path, audit: list, sujet_unique: bool,
                       etre_vivant: bool):
    """Porte de raffinage de forme (`raffinage_geometrie.porte`) : rend le maillage à poursuivre, le candidat adopté
    ou l'original. Les exigences sont celles que le juge de livraison posera sur le fichier statique (même loi,
    `juge_livraison.exigences_de_la_demande`), sans celles du mouvement, que la forme seule ne porte pas encore.
    Toute impossibilité est dite dans l'audit ; aucune ne bloque la génération."""
    if not sujet_unique:
        audit.append({"stage": "raffinage_forme", "ok": True, "adopte": False,
                      "motif": "plusieurs sujets : le moteur régénère un objet unique"})
        return maillage
    try:
        import raffinage_geometrie
        if not raffinage_geometrie.active():
            audit.append({"stage": "raffinage_forme", "ok": True, "adopte": False,
                          "motif": "porte coupée (AURORA_RAFFINAGE_FORME=0)"})
            return maillage
        if not raffinage_geometrie.moteurs_demandes():
            # aucun moteur par défaut : chacun a été refusé par le juge actuel sur les sujets mesurés
            audit.append({"stage": "raffinage_forme", "ok": True, "adopte": False,
                          "motif": "aucun moteur demandé (AURORA_RAFFINAGE_MOTEURS vide)"})
            return maillage
        import juge_livraison
        racine = _racine_du_run(output_dir, run_id)
        dossier = racine / "raffinage_forme"
        detouree, motif_ref = juge_livraison.reference_detouree(
            str(reference) if reference and Path(str(reference)).is_file() else None,
            dossier / "reference_detouree.png")
        if motif_ref:
            audit.append({"stage": "raffinage_forme", "ok": False, "adopte": False, "motif": motif_ref})
            return maillage
        attente = "volume" if etre_vivant else next(
            ((e.get("attente") or {}).get("forme") for e in reversed(audit)
             if e.get("stage") == "volume_mesure" and e.get("attente")), "inconnue")
        exigences, contexte = juge_livraison.exigences_de_la_demande(
            sujet_unique=True, forme_attendue="volume" if attente in ("volume", "inconnue") else attente,
            texture=_a_de_la_couleur(str(maillage)), reference=detouree, fichier_anime=False)
        print("PROGRESS:forme:raffinage de la forme — candidat jugé contre le maillage (%s)" % ", ".join(exigences),
              flush=True)
        _free_gpu_before_shape(audit)
        r = raffinage_geometrie.porte(maillage, detouree, exigences, contexte, dossier)
        audit.append({"stage": "raffinage_forme", "ok": True, "adopte": r["adopte"], "moteur": r.get("moteur"),
                      "motif": r.get("motif"), "maillage": r["maillage"], "rapport": str(dossier / "porte.json"),
                      "candidats": [{k: c.get(k) for k in ("moteur", "adopte", "motif", "raisons", "gain")}
                                    for c in r["candidats"]]})
        print("PROGRESS:forme:%s" % ("forme raffinée adoptée (%s)" % r["moteur"] if r["adopte"]
                                     else "forme d'origine gardée — %s" % r.get("motif")), flush=True)
        return r["maillage"] if r["adopte"] else maillage
    except Exception as exc:  # noqa: BLE001 — dite, jamais avalée ; la génération continue sur l'original
        audit.append({"stage": "raffinage_forme", "ok": False, "adopte": False, "motif": "panne : %r" % (exc,)})
        return maillage


def pieces_annoncees(lecture: dict | None) -> list[dict]:
    """Pièces distinctes que la lecture STRUCTURÉE de la demande annonce (`lecture_demande`, champ `pieces`, chacune
    justifiée par les mots de la demande). Une lecture non valide n'annonce rien : aucun mot du prompt n'est relu."""
    if not (isinstance(lecture, dict) and lecture.get("source") == "llm"):
        return []
    return [p for p in lecture.get("pieces") or [] if isinstance(p, dict) and p.get("nom")]


# Plafond de garde d'un appel de moteur de pièces, pas une mesure : dix-sept fois la plus longue inférence PartCrafter
# mesurée (104,6 s pour 8 pièces, épreuve du 28/11/2026) ; HoloPart n'a pas encore de durée mesurée (OOM le 28/11).
DELAI_MOTEUR_PIECES_S = 1800.0


def _arete_mediane(chemin) -> float:
    """Longueur médiane des arêtes d'un maillage : son pas d'échantillonnage de la surface."""
    import numpy as np
    import generation_par_pieces as gpp
    m = gpp.charger_maillage(chemin)
    return float(np.median(m.edges_unique_length)) if len(m.faces) else 0.0


def _cellule_holopart(patch) -> float:
    """Pas de la grille de décodage de HoloPart pour ce patch, dans le repère du monde (définition, réglages de
    `generation_par_pieces`) : le patch est centré sur sa boîte et mis à l'échelle pour que sa plus grande
    demi-étendue vaille 0,95 × HOLOPART_ECHELLE_LOCALE, puis décodé sur [-B, B]³ à 2⁹ cellules par côté."""
    import numpy as np
    import generation_par_pieces as gpp
    demi = float(np.max(patch.extents)) / 2
    return 2 * gpp.HOLOPART_BORNES / 2 ** 9 * demi / (0.95 * gpp.HOLOPART_ECHELLE_LOCALE)


def juger_les_pieces(maillage, verification: dict, scene_patchs) -> dict:
    """Le découpage complété est-il sain ? Lit les mesures de `generation_par_pieces.verifier_completion`.

    Sain si chaque pièce complétée est fermée et sans arête non variété, si chaque pièce reproduit sa partie
    visible (95e centile de l'écart du patch d'origine à la pièce) et si aucune pièce n'entre dans une autre (95e
    centile de la profondeur des points dedans) à plus d'une RÉSOLUTION près. La résolution d'une pièce est, par
    définition, le plus grand des deux pas d'échantillonnage en jeu : l'arête médiane du maillage fin (pas de la
    partie visible) et la cellule de la grille où HoloPart décode ce patch (`_cellule_holopart`) ; un écart plus
    petit n'est pas mesurable entre ces deux surfaces. Elle ne dépend jamais de la pièce rendue : une complétion
    grossière ne s'excuse pas elle-même. Rend {"sain", "raisons", "tolerances"} (en fraction de la taille, comme
    les mesures)."""
    import generation_par_pieces as gpp
    mesures = verification.get("mesures") or {}
    pieces, noms = mesures.get("pieces") or [], mesures.get("noms_pieces") or []
    taille = float(mesures.get("taille") or 0.0)
    if not pieces or len(noms) != len(pieces) or taille <= 0:
        return {"sain": False, "raisons": ["mesures de complétion incomplètes"], "tolerances": []}
    patchs = gpp._patchs_par_nom(scene_patchs)
    arete_fin = _arete_mediane(maillage)
    tolerances = [max(arete_fin, _cellule_holopart(patchs[nom])) / taille for nom in noms]
    raisons = []
    for i, p in enumerate(pieces):
        if not p.get("fermee") or p.get("aretes_non_varietes"):
            raisons.append("pièce %d non fermée ou non variété" % i)
    fidelite = mesures.get("fidelite_visible") or []
    for i, f in enumerate(fidelite if len(fidelite) == len(pieces) else [None] * len(pieces)):
        if not isinstance(f, dict):
            raisons.append("fidélité de la partie visible %d non mesurée" % i)
        elif f["p95"] > tolerances[i]:
            raisons.append("pièce %d s'écarte de sa partie visible (p95 %.4g > %.4g)" % (i, f["p95"], tolerances[i]))
    for cle, pen in (mesures.get("penetrations") or {}).items():
        i, j = (int(x) for x in cle.split("->"))
        if not pen.get("mesurable"):
            raisons.append("pénétration %s non mesurable" % cle)
        elif pen["profondeur_p95"] > max(tolerances[i], tolerances[j]):
            raisons.append("pièce %d entre dans la pièce %d (profondeur p95 %.4g, %.1f %% des points)"
                           % (i, j, pen["profondeur_p95"], 100 * pen["part_dedans"]))
    return {"sain": not raisons, "raisons": raisons, "tolerances": tolerances}


def ecrire_pieces_texturees(maillage, etiquettes, sortie) -> dict:
    """Une primitive par pièce sur le GLB TEXTURÉ lui-même (`zones_en_primitives.reecrire_primitives`) : les
    primitives partagent sommets, UV et matériau d'origine, seules les listes d'indices changent ; texture,
    extensions de matériau et positions restent intactes, la partie visible est donc celle du maillage d'origine
    au triangle près. Exige une seule primitive de triangles, dont les faces sont celles qui ont été étiquetées."""
    import numpy as np
    import pygltflib
    import zones_en_primitives as zep
    g = pygltflib.GLTF2().load(str(maillage))
    prims = [(i_m, i_p) for i_m, m in enumerate(g.meshes or []) for i_p, _ in enumerate(m.primitives or [])]
    if len(prims) != 1:
        return {"ok": False, "motif": "%d primitives dans le maillage : une seule est découpée" % len(prims)}
    i_m, i_p = prims[0]
    prim = g.meshes[i_m].primitives[i_p]
    if int(prim.mode if prim.mode is not None else zep.TRIANGLES) != zep.TRIANGLES:
        return {"ok": False, "motif": "primitive hors triangles"}
    blob = g.binary_blob()
    n_sommets = int(g.accessors[int(prim.attributes.POSITION)].count)
    faces = zep._faces(g, prim, n_sommets, blob)
    etiquettes = np.asarray(etiquettes).astype(np.int64)
    if len(faces) != len(etiquettes):
        return {"ok": False, "motif": "%d faces dans le GLB pour %d étiquettes" % (len(faces), len(etiquettes))}
    materiau = prim.material
    valeurs = sorted(int(e) for e in np.unique(etiquettes))
    zep.reecrire_primitives(g, {"primitives": [{"maillage": i_m, "primitive": i_p, "faces": faces,
                                                "etiquettes": etiquettes}]},
                            {e: (materiau if materiau is not None else 0) for e in valeurs})
    for e, neuve in zip(valeurs, g.meshes[i_m].primitives):
        neuve.material = materiau
        neuve.extras = {**(neuve.extras or {}), "aurora_piece": e}
    Path(sortie).parent.mkdir(parents=True, exist_ok=True)
    g.save(str(sortie))
    relu = pygltflib.GLTF2().load(str(sortie))
    blob = relu.binary_blob()
    comptes = [len(zep._faces(relu, p, n_sommets, blob)) for p in relu.meshes[i_m].primitives]
    if sum(comptes) != len(faces) or len(comptes) != len(valeurs):
        return {"ok": False, "motif": "relecture : %d faces en %d primitives pour %d faces en %d pièces"
                % (sum(comptes), len(comptes), len(faces), len(valeurs))}
    return {"ok": True, "fichier": str(sortie), "faces_par_piece": comptes, "faces_conservees": int(sum(comptes))}


def _generer_par_pieces(maillage, reference, *, lecture: dict | None, run_id: str, output_dir: Path, audit: list,
                        sujet_unique: bool, executer=None):
    """Génération par pièces (`generation_par_pieces`) : rend le maillage découpé en pièces, ou l'original.

    Déclenchée par la lecture structurée (`pieces_annoncees`). PartCrafter, sur la référence détourée, donne un
    GUIDE de découpe (une pièce par pièce annoncée, plus la masse principale) ; chaque face du maillage fin est
    étiquetée par la pièce la plus proche après recalage ; HoloPart complète chaque pièce ; `juger_les_pieces`
    décide sur les mesures. Seul un découpage sain remplace le maillage, et il découpe le GLB texturé lui-même
    (`ecrire_pieces_texturees`) ; les pièces complétées restent rangées dans `<run>/pieces/holopart`. Toute
    impossibilité (environnement absent, panne ou délai d'un moteur, mesure défavorable) est dite dans l'audit avec
    son motif ; aucune ne bloque la génération, qui continue sur le maillage d'un seul tenant.
    AURORA_GENERATION_PAR_PIECES=0 coupe l'étape ; `executer` remplace le lanceur de sous-processus (tests)."""
    etape = {"stage": "generation_par_pieces", "adopte": False}
    if os.environ.get("AURORA_GENERATION_PAR_PIECES", "1") == "0":
        audit.append({**etape, "ok": True, "motif": "étape coupée (AURORA_GENERATION_PAR_PIECES=0)"})
        return maillage
    annoncees = pieces_annoncees(lecture)
    if not annoncees:
        audit.append({**etape, "ok": True, "motif": "la lecture de la demande n'annonce aucune pièce distincte"})
        return maillage
    etape["annoncees"] = [p["nom"] for p in annoncees]
    if not sujet_unique:
        audit.append({**etape, "ok": True, "motif": "plusieurs sujets : le guide de découpe lit un objet unique"})
        return maillage
    try:
        import numpy as np
        import generation_par_pieces as gpp
        import juge_livraison
        dossier = _racine_du_run(output_dir, run_id) / "pieces"
        nombre = min(len(annoncees) + 1, gpp.PARTCRAFTER_PIECES_MAX)
        etape.update(nombre=nombre, dossier=str(dossier))
        detouree, motif_ref = juge_livraison.reference_detouree(
            str(reference) if reference and Path(str(reference)).is_file() else None,
            dossier / "reference_detouree.png")
        if motif_ref:
            audit.append({**etape, "ok": False, "motif": "référence : %s" % motif_ref})
            return maillage
        moteur = {"python": gpp.PYTHON_PIECES,
                  "delai": float(os.environ.get("AURORA_PIECES_DELAI_S", DELAI_MOTEUR_PIECES_S)),
                  **({"executer": executer} if executer is not None else {})}
        print("PROGRESS:pieces:génération par pièces — guide PartCrafter à %d pièces (%s)"
              % (nombre, ", ".join(etape["annoncees"])), flush=True)
        _free_gpu_before_shape(audit)
        guide = gpp.generer_pieces(detouree, dossier / "partcrafter", [nombre], **moteur)
        if not guide.get("ok"):
            audit.append({**etape, "ok": False, "motif": "guide PartCrafter : %s" % guide.get("motif")})
            return maillage
        fichiers = (((guide.get("mesures") or {}).get("essais") or {}).get(str(nombre)) or {}).get("fichiers") or []
        if len(fichiers) < 2:
            audit.append({**etape, "ok": False, "motif": "guide PartCrafter à %d pièce(s) : rien à découper"
                          % len(fichiers)})
            return maillage
        report = gpp.reporter_pieces_sur_maillage(maillage, fichiers, dossier / "report")
        etape["report"] = {k: (report.get("mesures") or {}).get(k) for k in ("recalage", "ecart_fin_vs_pieces")}
        if not report.get("ok"):
            audit.append({**etape, "ok": False, "motif": "étiquetage : %s" % report.get("motif")})
            return maillage
        etiquettes = np.load(dossier / "report" / "etiquettes.npy")
        if len(np.unique(etiquettes)) < 2:
            audit.append({**etape, "ok": True, "motif": "toutes les faces vont à la même pièce : rien à découper"})
            return maillage
        print("PROGRESS:pieces:complétion HoloPart des pièces", flush=True)
        completion = gpp.completer_pieces(dossier / "report" / "entree_holopart.glb", dossier / "holopart", **moteur)
        if not completion.get("ok"):
            audit.append({**etape, "ok": False, "motif": "complétion HoloPart : %s — fermeture des pièces non "
                          "mesurable, maillage d'un seul tenant gardé" % completion.get("motif")})
            return maillage
        verification = (completion.get("mesures") or {}).get("verification") or {}
        verdict = juger_les_pieces(maillage, verification, dossier / "report" / "entree_holopart.glb")
        etape.update(verdict=verdict, completees=(verification.get("mesures") or {}).get("fichiers_verifies"))
        if not verdict["sain"]:
            audit.append({**etape, "ok": True, "motif": "découpage écarté par la mesure : %s"
                          % "; ".join(verdict["raisons"])})
            print("PROGRESS:pieces:maillage d'un seul tenant gardé — %s" % verdict["raisons"][0], flush=True)
            return maillage
        ecrit = ecrire_pieces_texturees(maillage, etiquettes, dossier / ("%s_pieces.glb" % run_id))
        if not ecrit.get("ok"):
            audit.append({**etape, "ok": False, "motif": "écriture des pièces : %s" % ecrit.get("motif")})
            return maillage
        audit.append({**etape, "ok": True, "adopte": True, "motif": "%d pièces saines" % len(ecrit["faces_par_piece"]),
                      "maillage": ecrit["fichier"], "faces_par_piece": ecrit["faces_par_piece"]})
        print("PROGRESS:pieces:%d pièces séparées adoptées" % len(ecrit["faces_par_piece"]), flush=True)
        return ecrit["fichier"]
    except Exception as exc:  # noqa: BLE001 — dite, jamais avalée ; la génération continue sur l'original
        audit.append({**etape, "ok": False, "motif": "panne : %r" % (exc,)})
        return maillage


def _reparer_les_faces_retournees(maillage, *, run_id: str, output_dir: Path, audit: list):
    """`faces_retournees.reparer` sur le maillage texturé. AURORA_FACES_RETOURNEES=0 coupe l'étape. Une panne
    est dite dans l'audit et la génération continue sur le maillage d'origine."""
    if os.environ.get("AURORA_FACES_RETOURNEES", "1") == "0":
        audit.append({"stage": "faces_retournees", "ok": True, "applique": False, "motif": "porte coupée"})
        return maillage
    try:
        if not (maillage and str(maillage).lower().endswith(".glb") and _a_une_texture_image(str(maillage))):
            audit.append({"stage": "faces_retournees", "ok": True, "applique": False,
                          "motif": "pas de GLB texturé"})
            return maillage
        import faces_retournees
        dossier = _racine_du_run(output_dir, run_id) / "faces_retournees"
        dossier.mkdir(parents=True, exist_ok=True)
        sortie = dossier / (Path(str(maillage)).stem + "_endroit.glb")
        print("PROGRESS:texture:faces vues par l'envers — recherche et réparation", flush=True)
        r = faces_retournees.reparer(maillage, sortie)
        (dossier / "rapport.json").write_text(json.dumps(r, ensure_ascii=False, indent=1))
        applique = bool(r.get("ecrit"))
        audit.append({"stage": "faces_retournees", "ok": not r.get("pannes"), "applique": applique,
                      "part_aire_vue_retournee": r.get("part_aire_vue_retournee"),
                      "ecart_couleur_delta_e": r.get("ecart_couleur_delta_e"),
                      "rapport": str(dossier / "rapport.json"), "maillage": str(sortie) if applique else None})
        print("PROGRESS:texture:%s" % ("%.1f %% de la surface visible réparée" % (
            100 * (r.get("part_aire_vue_retournee") or 0)) if applique else r.get("motif", "rien à réparer")),
            flush=True)
        return str(sortie) if applique else maillage
    except Exception as exc:  # noqa: BLE001 — dite, jamais avalée ; la génération continue sur l'original
        audit.append({"stage": "faces_retournees", "ok": False, "applique": False, "motif": "panne : %r" % (exc,)})
        return maillage


def _juger_la_livraison_mesuree(livraison: dict | None, statique, anime, reference, *, run_id: str, output_dir: Path,
                                audit: list, etre_vivant: bool, sujet_unique: bool, mouvement_demande: bool,
                                kind: str | None, cote_m: dict | None = None, usages: list | None = None) -> dict | None:
    """Juge mesuré des fichiers livrés (`juge_livraison`). Rend son rapport, ou None s'il est coupé.

    AURORA_JUGE_MESURE : « decide » (défaut) — le verdict décide de la livraison ; « avis » — il est mesuré et
    consigné sans décider ; « 0 » — rien n'est mesuré. Une panne du juge est écrite dans l'audit et ne passe
    jamais pour une acceptation : le rapport dit « refuse » avec la panne pour motif.
    """
    mode = os.environ.get("AURORA_JUGE_MESURE", "decide")
    if mode == "0":
        return None
    racine = output_dir.parent if output_dir.name in {"models", "work"} and output_dir.parent.name == run_id else output_dir
    livraison = livraison if isinstance(livraison, dict) else {}
    f_statique = livraison.get("modele_couleurs") or (str(statique) if statique else None)
    f_anime = livraison.get("mouvement_couleurs") or (str(anime) if anime else None)
    if not anime:
        f_anime = None
    try:
        import juge_livraison
        # Forme attendue : un être vivant a un corps ; sinon la lecture de la référence faite à l'étape du
        # volume ; sans raison de croire le sujet mince, un volume fermé est attendu.
        attente = "volume" if etre_vivant else next(
            ((e.get("attente") or {}).get("forme") for e in reversed(audit)
             if e.get("stage") == "volume_mesure" and e.get("attente")), "inconnue")
        # La référence a été rangée dans la livraison : c'est là qu'elle se trouve, plus à son chemin de travail.
        _candidates_ref = [livraison.get("reference_face"), racine / "reference" / "face.png", reference]
        _ref_livree = next((str(c) for c in _candidates_ref if c and Path(str(c)).is_file()), None)
        detouree, _motif_ref = juge_livraison.reference_detouree(_ref_livree, racine / "reference" / "face_detouree.png")
        if _motif_ref:
            # Une fidélité qu'on ne peut pas mesurer est dite : elle n'est ni tenue ni passée sous silence.
            print("PROGRESS:juge:fidélité à la référence non jugée — %s" % _motif_ref, flush=True)
            audit.append({"stage": "juge_reference", "ok": False, "motif": _motif_ref})
        exigences, contexte = juge_livraison.exigences_de_la_demande(
            sujet_unique=sujet_unique, forme_attendue="volume" if attente in ("volume", "inconnue") else attente,
            texture=bool(f_statique and _a_de_la_couleur(f_statique)), reference=detouree,
            fichier_anime=bool(f_anime), mouvement_demande=mouvement_demande,
            squelette_attendu="humanoide" if kind == "humanoid" else None, cote_m=cote_m, usages=usages)
        print("PROGRESS:juge:mesure de la livraison (%s)" % ", ".join(exigences), flush=True)
        rapport = juge_livraison.juger_la_livraison(
            f_statique, f_anime, exigences, contexte, journal=racine / "journal" / "verdict_mesure.json",
            dire=lambda _m: print("PROGRESS:juge:%s" % _m, flush=True))
    except Exception as _exc_juge:  # noqa: BLE001
        rapport = {"verdict": "refuse", "resume": "panne du juge mesuré : %r" % (_exc_juge,), "manques": [],
                   "non_jugees": [], "regenerable": False, "controles_manques": None, "panne": True}
    rapport["mode"] = mode
    # Une exigence « non jugée » (instrument pas encore écrit) rend le verdict incomplet : il ne refuse pas.
    rapport["decide"] = mode == "decide" and not rapport.get("panne")
    audit.append({"stage": "juge_mesure", "ok": rapport["verdict"] != "refuse", **{
        k: rapport.get(k) for k in ("verdict", "resume", "exigences", "etats", "avis", "reparations", "regenerable",
                                    "controles_manques", "mode", "journal")}})
    print("PROGRESS:juge:%s — %s" % (rapport["verdict"].upper(), str(rapport.get("resume"))[:300]), flush=True)
    return rapport


def dry_run_prompt_preview(prompt: str, *, motion_prompt: str | None = None,
                           subject_kind_hint: str | None = None,
                           lecture: dict | None = None,
                           animation: str = "auto",
                           interroger_modele=None) -> dict:
    """Exercise the REAL CLI prompt-build path without any GPU stage.

    Runs the exact Stage 0 (extract_kind) + enhance_flux_prompt the live
    pipeline uses, then returns the composed FLUX prompt + faithful-scene facet
    analysis. Lets us verify end-to-end that every requested element of a
    compound prompt survives into what FLUX would receive — testable offline,
    aligned with the tunnel/UI behavior.

    Avec `lecture` (contrat de lecture_demande) et `animation` (auto|on|off), le chemin est celui du run réel :
    `reference_selon_animation` choisit ce que la référence montre, puis la voie du contrat compose le prompt ;
    `interroger_modele` remplace le modèle de langage (vérification hors ligne).
    """
    _lue = isinstance(lecture, dict) and lecture.get("source") == "llm"
    choix = (reference_selon_animation(lecture, prompt, str(animation or "auto").lower(), motion_prompt,
                                       subject_kind_hint) if _lue else None)
    prompt_ref = choix["prompt"] if choix else prompt
    mouvement_ref = choix["mouvement_reference"] if choix else motion_prompt
    extraction = extract_kind(prompt_ref)
    kind = subject_kind_hint or extraction["kind"]
    kind_rescued = False
    if not subject_kind_hint and refine_subject_kind is not None:
        refine = refine_subject_kind(prompt_ref, kind, mouvement_ref)
        if refine.get("changed"):
            kind = refine["kind"]
            kind_rescued = True
    flux_prompt = enhance_flux_prompt(
        prompt_ref, motion_prompt=mouvement_ref, subject_kind=kind,
        corps_articule=choix["corps_articule"] if choix else None,
        style_demande=lecture.get("style") if _lue else None,
        lecture=lecture if _lue else None, interroger_modele=interroger_modele,
    )
    if _lue:
        return {
            "ok": True, "schema": "aurora.pipeline_dryrun.v1", "mode": "dry_run_prompt",
            "prompt": prompt, "prompt_reference_montre": prompt_ref, "animation": animation,
            "kind": kind, "extracted_kind": extraction["kind"], "kind_rescued": kind_rescued,
            "motion_prompt": mouvement_ref, "flux_prompt": flux_prompt,
            "flux_prompt_changed": flux_prompt != prompt.strip(),
            "composition": lecture.get("prompt_reference"),
        }
    analysis = None
    if compose_faithful_prompt is not None:
        analysis = compose_faithful_prompt(
            prompt, subject_kind=kind, motion_prompt=motion_prompt,
        )["analysis"]
    return {
        "ok": True,
        "schema": "aurora.pipeline_dryrun.v1",
        "mode": "dry_run_prompt",
        "prompt": prompt,
        "kind": kind,
        "extracted_kind": extraction["kind"],
        "kind_rescued": kind_rescued,
        "kind_alternatives": extraction.get("alternatives"),
        "motion_prompt": motion_prompt,
        "flux_prompt": flux_prompt,
        "flux_prompt_changed": flux_prompt != prompt.strip(),
        "faithful_scene": analysis,
    }


def render_pretty(result: dict) -> str:
    from pipeline_delivery import lignes_du_verdict
    if not result.get("ok"):
        return "\n".join([f"FAIL: {result.get('error')}", *lignes_du_verdict(result)]) + "\n"
    pipeline = result.get("pipeline") or "ai_generation"
    lines = [
        f"Aurora 3D pipeline — run_id: {result['run_id']}",
        f"  prompt:        {result['prompt'][:80]}",
        f"  kind:          {result.get('kind')}",
        f"  pipeline:      {pipeline}"
        + (f" ({result.get('procedural_template')})" if result.get('procedural_template') else ""),
    ]
    if pipeline == "ai_generation":
        lines += [
            f"  multi_view:    {result.get('multi_view')}",
            f"  ref:           {result.get('front_reference')}",
            f"  raw mesh:      {result.get('raw_mesh')}",
            f"  final mesh:    {result.get('final_mesh')}",
            f"  score:         {result.get('initial_score')} -> {result.get('final_score')}  "
            f"(delta {result.get('score_delta', 0):+})",
        ]
    else:
        lines += [
            f"  final mesh:    {result.get('final_mesh')}",
            f"  size:          {result.get('size_bytes', 0)} bytes",
        ]
    lines += [
        f"  total elapsed: {result['elapsed_s']}s",
        *("  " + ligne for ligne in lignes_du_verdict(result)),
        "",
        "Audit:",
    ]
    for entry in result["audit_trail"]:
        stage = entry.get("stage", "?")
        if entry.get("skipped"):
            lines.append(f"  - {stage:<22} (skipped: {entry.get('reason', '?')})")
        elif entry.get("ok"):
            extras = {k: v for k, v in entry.items()
                      if k not in ("stage", "ok") and not isinstance(v, list)}
            lines.append(f"  - {stage:<22} ok    {extras}")
        else:
            lines.append(f"  - {stage:<22} {entry}")
    return "\n".join(lines) + "\n"


def imprimable_demande(option: str | None, usage: str | None, environnement: str | None) -> str | None:
    """Réglage AURORA_IMPRIMABLE à poser, ou None pour laisser l'environnement tel quel.

    L'option explicite (--imprimable on|off) l'emporte toujours, puis un réglage d'environnement déjà posé.
    Sinon, l'usage lu dans la demande décide : un prototype imprimable (`--purpose printable_prototype`, rendu par
    l'intention de l'interface ou du pont) demande le solide fermé à côté du GLB d'affichage. L'usage est une
    catégorie de la demande, jamais un nom de sujet.
    """
    if option in ("on", "off"):
        return "1" if option == "on" else "0"
    if environnement in ("0", "1"):
        return None
    if (usage or "").strip() == "printable_prototype":
        return "1"
    return None


def main() -> int:
    try:  # un seul Blender pour toutes les etapes (bureau compris), exporte aux sous-processus
        from blender_locator import ensure_env as _ensure_blender
        _ensure_blender()
    except Exception:  # noqa: BLE001
        pass
    parser = argparse.ArgumentParser(description="Aurora 3D end-to-end pipeline")
    parser.add_argument("--prompt")
    parser.add_argument("--run-id", dest="run_id")
    parser.add_argument("--check-runtime", action="store_true", dest="check_runtime",
                        help="Inspect neural engine imports and CUDA without loading weights or generating; no prompt/run-id required")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), dest="output_dir")
    grp = parser.add_mutually_exclusive_group()
    grp.add_argument("--multi-view", action="store_true",
                     help="Force multi-view FLUX synth")
    grp.add_argument("--auto-multiview", action="store_true",
                     help="Use automatic multi-view policy (default)")
    grp.add_argument("--single-view", action="store_true",
                     help="Force single-view FLUX synth")
    parser.add_argument("--no-scene", action="store_true", help="Desactive scene orchestrator pour eviter la recursion")
    parser.add_argument("--force", action="store_true",
                        help="Re-run all stages even when intermediate files exist")
    parser.add_argument("--defer-motion", action="store_true", help="Keep reconstruction static; caller owns subsequent articulation")
    parser.add_argument("--defer-matter", action="store_true", help="Return the matter contract for composition after caller-side editing")
    parser.add_argument("--contrat", default=None, dest="contrat",
                        help="contrat de demande v2 (lecture_demande.py --sortie) : une seule lecture pour tout le run")
    parser.add_argument("--animation", choices=["auto", "on", "off"], default="auto",
                        help="Bouton Animation de l'interface. on : référence au repos, avant le mouvement "
                             "(pose neutre pour un corps qui s'anime) ; off : résultat statique, la pose "
                             "ou l'action demandée est conservée ; auto : la lecture de la demande décide.")
    parser.add_argument("--motion-prompt", default=None, dest="motion_prompt",
                        help="Optional motion description (e.g. 'le perso marche', "
                             "'engrenages tournent'). When provided, runs motion_parser "
                             "+ rigify_autorig at the end of the pipeline.")
    parser.add_argument("--purpose", default="visual_preview",
                        help="ThreeDPurpose hint (visual_preview, character, "
                             "product, game_asset, ...). Routes to DreamGaussian for character.")
    parser.add_argument("--subject-kind", default=None, dest="subject_kind",
                        help="Optional subject kind override (character, creature, "
                             "vehicle, product, ...). Used by router; defaults to extract_kind() result.")
    parser.add_argument("--image", action="append", dest="images", default=[],
                        help="Reference image path (repeatable). >=8 -> photogrammetry; "
                             ">=4 + 'photogrammetry'/'scan' keyword -> photogrammetry.")
    parser.add_argument("--synthetic-reference", action="store_true",
                        dest="synthetic_reference",
                        help="Marque la/les --image comme generees par le pipeline "
                             "lui-meme (FLUX) a partir du TEXTE, et non comme des "
                             "photos fournies par l'utilisateur. Une reference "
                             "synthetisee n'interdit donc PAS la scene multi-objets : "
                             "une photo reelle reste un sujet unique, une image de "
                             "synthese qui n'en montre qu'un seul ne doit pas ecraser "
                             "les autres objets demandes par le texte.")
    parser.add_argument("--max-precision", action="store_true", dest="max_precision",
                        help="Qualite maximale: TRELLIS.2 1536_cascade avec allocateur "
                             "manage (spill RAM) + passe vision materiaux + MV-Adapter "
                             "UV-aware re-texturing pour reproductions hard-surface (produit, "
                             "vehicule, PC, gadget) — brise le plafond de precision atlas TRELLIS.")
    parser.add_argument("--confirm-ref", action="store_true", dest="confirm_ref",
                        help="Mode interactif (UI): pause pour validation vert/rouge de "
                             "la reference puis du lot de vues derivees (protocole "
                             "fichier request/answer + PROGRESS:confirm_req).")
    parser.add_argument("--dry-run-prompt", action="store_true", dest="dry_run_prompt",
                        help="Build and print the FLUX prompt (extract_kind + "
                             "enhance_flux_prompt + faithful-scene contract) WITHOUT "
                             "running FLUX/Hunyuan3D. Verifies prompt fidelity offline.")
    parser.add_argument("--engine", choices=["auto", "hunyuan3d", "trellis"], default="auto",
                        help="Select 3D neural generation engine: hunyuan3d (ideal for electronics, hardware, detailed relief, complex textures), trellis (single-image organic/character), or auto (intelligent routing)")
    parser.add_argument("--raffinage-forme", choices=["on", "off"], default=None, dest="raffinage_forme",
                        help="Porte de raffinage de forme (raffinage_geometrie) : off la coupe "
                             "(AURORA_RAFFINAGE_FORME=0), on la rouvre ; absent, l'environnement décide.")
    parser.add_argument("--raffinage-moteurs", default=None, dest="raffinage_moteurs",
                        help="Moteurs candidats de la porte de forme, séparés par des virgules "
                             "(AURORA_RAFFINAGE_MOTEURS, ex. direct3d_v3,ultrashape).")
    parser.add_argument("--imprimable", choices=["on", "off"], default=None, dest="imprimable",
                        help="Export imprimable : on écrit, à côté du GLB d'affichage, un solide fermé coloré "
                             "(<modèle>.imprimable.stl/.glb) s'il est accepté par juge_3d.impression "
                             "(AURORA_IMPRIMABLE=1 ; ~650 s, ~15 Go) ; off : rien ; absent : oui si --purpose printable_prototype.")
    parser.add_argument("--suite-imprimable", default=None, dest="suite_imprimable", metavar="JOURNAL",
                        help="Tâche de suite (lancée par le pipeline lui-même) : exporte le solide imprimable décrit "
                             "par le journal « en_cours » et y écrit l'état final.")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()
    if args.suite_imprimable:
        import export_imprimable
        final = export_imprimable.suite(args.suite_imprimable)
        sys.stdout.write(json.dumps(final.get("resume"), ensure_ascii=False) + "\n")
        return 0 if final.get("present") else 2
    # Mêmes réglages que les interrupteurs d'environnement de raffinage_geometrie : l'option explicite l'emporte.
    if args.raffinage_forme:
        os.environ["AURORA_RAFFINAGE_FORME"] = "1" if args.raffinage_forme == "on" else "0"
    if args.raffinage_moteurs:
        os.environ["AURORA_RAFFINAGE_MOTEURS"] = args.raffinage_moteurs
    reglage = imprimable_demande(args.imprimable, args.purpose, os.environ.get("AURORA_IMPRIMABLE"))
    if reglage is not None:
        os.environ["AURORA_IMPRIMABLE"] = reglage
    if args.check_runtime:
        sys.stdout.write(json.dumps(check_neural_runtime(args.engine), ensure_ascii=True) + "\n")
        # This inspector executed successfully even when the engines are down.
        # Consumers must inspect JSON ok, as for the doctor command.
        return 0
    if not args.prompt or not args.run_id:
        parser.error("--prompt and --run-id are required for generation")
    # ANTI-GEL applies to generation, never to the read-only runtime inspector.
    _reexec_under_mem_scope()
    _freeze_sentinel()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass
    if args.confirm_ref:
        os.environ["AURORA_REF_CONFIRM"] = "1"
    if args.synthetic_reference and args.images:
        # Enregistre les references synthetisees: run_pipeline les ignore pour
        # la decision "scenes ou objet unique" (voir plus haut). Le separateur
        # "::" evite toute collision avec un chemin reel.
        os.environ["AURORA_SYNTHETIC_REFERENCES"] = "::".join(str(p) for p in args.images)
        print("PROGRESS:scene:reference(s) marquee(s) synthetisee(s) — la scene "
              "multi-objets reste eligible au decoupage", flush=True)
    if args.max_precision:
        # Un seul profil pour l'interface, la ligne de commande et la route du tunnel (profil_qualite_3d).
        import profil_qualite_3d
        profil_qualite_3d.appliquer(os.environ)

    if args.dry_run_prompt:
        preview = dry_run_prompt_preview(
            args.prompt, motion_prompt=args.motion_prompt,
            subject_kind_hint=args.subject_kind,
        )
        if args.pretty:
            fs = preview.get("faithful_scene") or {}
            sys.stdout.write(f"kind:        {preview['kind']} "
                             f"(extracted {preview['extracted_kind']}, "
                             f"alts {preview.get('kind_alternatives')})\n")
            sys.stdout.write(f"compound:    {fs.get('compound')}\n")
            sys.stdout.write(f"identity:    {fs.get('identity')}\n")
            sys.stdout.write(f"families:    {fs.get('families')}\n\n")
            sys.stdout.write("FLUX prompt that the pipeline would send:\n")
            sys.stdout.write(preview["flux_prompt"] + "\n")
        else:
            sys.stdout.write(json.dumps(preview, indent=2, ensure_ascii=True) + "\n")
        return 0

    if args.multi_view:
        mv: bool | None = True
    elif args.auto_multiview:
        mv = None
    elif args.single_view:
        mv = False
    else:
        mv = None  # auto

    if args.defer_motion:
        os.environ["AURORA_MOTION_LOCALE"] = "0"
    _essais_max = int(os.environ.get("AURORA_PERFECTION_ESSAIS", "4"))
    if args.motion_prompt:
        os.environ.setdefault("AURORA_MOTION_ORIGINAL", args.motion_prompt)
    if args.prompt:
        os.environ.setdefault("AURORA_PROMPT_ORIGINAL", args.prompt)

    # Persist the terminal result before stdout: the consumer may disconnect,
    # time out, or lose its final output buffer after the engine has finished.
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from agi_core.operation_receipts import sha256_file, write_receipt
    from pipeline_delivery import receipt_artifacts
    _producer_sha256 = sha256_file(Path(__file__))

    _contrat_cli = None
    if args.contrat:
        try:
            _contrat_cli = json.loads(Path(args.contrat).read_text(encoding="utf-8"))
        except (OSError, ValueError) as _ce:
            print("PROGRESS:comprehension:contrat illisible (%s) — le pipeline relit la demande" % _ce, flush=True)
    _essais_gardes: list[dict] = []
    _dossier_des_essais = Path(args.output_dir) / args.run_id
    for _essai in range(1, _essais_max + 1):
        os.environ["AURORA_PERFECTION_TIRAGE"] = str(_essai)
        result = run_pipeline(
            args.prompt, args.run_id,
            output_dir=Path(args.output_dir),
            multi_view=mv, force=(args.force or _essai > 1),
            motion_prompt=args.motion_prompt,
            images=args.images or None,
            purpose=args.purpose,
            subject_kind_hint=args.subject_kind,
            engine=args.engine, allow_scene=not args.no_scene,
            animation=args.animation,
            contrat=_contrat_cli,
            defer_matter=args.defer_matter,
        )
        _err = str(result.get("error") or "")
        # Un refus du juge mesuré ne vaut un autre tirage que si tout ce qui manque dépend du tirage : un
        # défaut du système (un rig qui déchire) reviendrait à l'identique.
        _refus = (not result.get("ok")) and (
            _err.startswith("perfection_gate:")
            or "final acceptance rejected" in _err
            or (_err.startswith("juge_mesure:") and bool(result.get("regenerable"))))
        if _refus and _err.startswith("juge_mesure:") and "score" not in _err:
            _err += " score %s" % (result.get("controles_manques") if result.get("controles_manques") is not None else "xx")
        # le score du refus voyage dans _err pour l'archivage
        if _refus and "score" not in _err:
            for _e2 in (result.get("audit_trail") or [])[::-1]:
                if _e2.get("stage") == "perfection_gate":
                    _err += " score %s" % _e2.get("score")
                    break
        if not _refus or _essai >= _essais_max:
            break
        print("PROGRESS:perfection:REFUS essai %d/%d — purge et regeneration "
              "(%s)" % (_essai, _essais_max, _err[:120]), flush=True)
        try:
            import re as _re
            import shutil as _shu
            # `args.output_dir` est la RACINE DU MODULE (output/3d), pas le
            # dossier de ce run. Le critere « le dossier CONTIENT le run-id »
            # (30/07) y etait donc toujours vrai, et la purge faisait
            # `rm -rf output/3d`: TOUS les projets du module partaient avec
            # l'essai refuse. Paye le 26/08 — une scene de 463 Mo et deux
            # sous-projets detruits par le refus d'un run sans rapport.
            # On ne purge que le dossier DE CE RUN, jamais la racine.
            _racine = Path(args.output_dir)
            _rd = _racine / args.run_id
            if not _rd.is_dir():
                _rd = next((d for d in _racine.iterdir()
                            if d.is_dir() and args.run_id in d.name), None)
            if (_rd is not None and _rd.is_dir()
                    and _rd.resolve() != _racine.resolve()
                    and _racine.resolve() in _rd.resolve().parents):
                # L'essai refusé est mis de côté ENTIER (renommage du dossier, rien n'est supprimé) avec le
                # nombre de contrôles qu'il manque : si aucun essai n'est accepté, le meilleur reprendra sa place.
                # Avant le 21/11/2026 seuls les GLB de la racine étaient copiés et le DERNIER essai était livré,
                # même pire que les précédents.
                import essais_generation as _eg
                _fiche = _eg.archiver(_rd, _essai, result)
                if _fiche:
                    _essais_gardes.append(_fiche)
                    _dossier_des_essais = _rd
        except Exception as _pe:  # noqa: BLE001
            print("PROGRESS:perfection:purge impossible (%r)" % (_pe,), flush=True)
    if not result.get("ok") and _essais_gardes:
        # Aucun essai accepté : celui qui manque le moins de contrôles reprend la place du dossier du run.
        try:
            import essais_generation as _eg
            _retenu = _eg.restaurer(_dossier_des_essais, _essai, result, _essais_gardes)
            if _retenu is not result:
                print("PROGRESS:perfection:meilleur essai gardé — essai %s (%s contrôle(s) manqué(s)) au lieu du dernier (%s)"
                      % (_retenu["essai_retenu"]["numero"], _retenu["essai_retenu"]["controles_manques"],
                         _retenu["essai_retenu"]["dernier_essai"]["controles_manques"]), flush=True)
                result = _retenu
        except Exception as _exc_eg:  # noqa: BLE001
            print("PROGRESS:perfection:meilleur essai non restauré (%r) — dernier essai gardé" % (_exc_eg,), flush=True)
    if not result.get("ok"):
        from pipeline_delivery import preserve_failed_mesh
        _pf_dir = Path(args.output_dir) / args.run_id if Path(args.output_dir).name in {"conversations", "3d", "output"} else Path(args.output_dir)
        result = preserve_failed_mesh(result, _pf_dir, args.run_id)
    try:
        _receipt_root = Path(args.output_dir)
        if _receipt_root.name in {'work','models'} and _receipt_root.parent.name == args.run_id:
            _receipt_root = _receipt_root.parent
        write_receipt(_receipt_root, args.run_id, args.prompt, _producer_sha256,
                      result, receipt_artifacts(result))
    except (OSError, ValueError, TypeError) as exc:
        print("PROGRESS:livraison:recu durable non ecrit (%s) — la reprise devra verifier les sorties" % exc, flush=True)
    if args.pretty:
        sys.stdout.write(render_pretty(result))
    else:
        sys.stdout.write(json.dumps(result, ensure_ascii=True) + "\n")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
